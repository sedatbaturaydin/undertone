# LLM Playlist Üretimi V2 — Tasarım

**Öncesi:** `2026-08-22-llm-playlist-uretimi-design.md` (V1). Bu doküman onu
değiştirmiyor, üstüne biniyor. V1'in kararları (skorlama motoru devre dışı, intent
yorumlayıcısı bu yolda çağrılmaz, sıra LLM'in, `explanation` yok) geçerli.

**Girdi dokümanı:** `UNDERTONE_LLM_FIRST_PLAYLIST_V2.md` (kullanıcı, 2026-08-23).
Bu tasarım onun analizidir: hangi maddesi olduğu gibi alınıyor, hangisi
değiştiriliyor, hangisi kapsam dışına çıkıyor — her biri gerekçesiyle.

---

## 1. Problem

V1 canlıda çalışıyor ve skorlama motorundan iyi. Kalan şikâyet kalite tavanı, ve
girdi dokümanı sebepleri doğru sıralıyor:

- dinleme geçmişi "zevk bağlamı" değil "tekrar edilecek liste" gibi yorumlanıyor
- tanıdık parça oranı kontrolsüz
- çeşitlilik kuralı hiç yok (V1 bunu bilinçli kaldırdı)
- referans sanatçı davranışı tanımsız
- aday üretimi ile kürasyon aynı çağrıda
- playlist bütünlüğü için ikinci bir bakış yok

**Ama bir şey daha var ve önce o düzeltilmeli.** V1 planının son adımı (Task 8
Step 8: "ölç ve spec §10 tablosuyla karşılaştır") **hâlâ işaretsiz**. Yani bugün
elimizde şu üç sayının hiçbiri yok:

| Ölçüm | V1 tahmini | Gerçek |
|---|---|---|
| Uçtan uca gecikme | ~15-16 sn | **?** |
| Çözülmezlik oranı | < %20 | **?** |
| Tanıdık parça oranı | ölçülecek | **?** |

Girdi dokümanı bu boşluğun üstüne 8-10 yeni sabit koyuyor: `%25 known tracks`,
`%50 known artists`, `40 candidates`, `MIN_RESOLVED_FOR_CURATOR = 30`,
`TARGET_RESOLVED = 35`. Bunların hepsi ölçülmemiş bir tabana göre tahmin. Örneğin
`MIN_RESOLVED_FOR_CURATOR = 30` (40 adayın %75'i) gerçek çözülme oranı %70 çıkarsa
kürator her istekte atlanır ve iki-pass mimarisi hiç koşmaz — sessizce.

**Bu yüzden V2 üç fazlı:** önce ölç (Faz 0-1), sonra havuzu ve kotaları kur (Faz 2),
sonra kürator (Faz 3). Fazlar arası her sabit ölçüme bağlanır.

---

## 2. Karar özeti

Bu oturumda alınan kararlar; girdi dokümanından **sapan** yerler işaretli:

| Konu | Karar | Gerekçe |
|---|---|---|
| Model kademesi | **Her iki pass `gpt-4.1-mini`** | Mimarinin kendi kazancı ölçülmeden model kademesi harcanmaz. Güçlü model ikinci kaldıraç. |
| Maliyet tavanı | ~$6/1000 üretim kabul | Kredi bazlı üretim geliyor; maliyet bağlayıcı kısıt değil. |
| Aday üretimi | **SAPMA: tek 40-aday çağrısı yerine 4 paralel × 20 mercek** | Aynı para, yarı gecikme, iki kat havuz. §7. |
| §9 per-track `reason` | **SAPMA: kapsam dışı** | ~1.400 çıktı token ≈ +35 sn. V1 aynı gerekçeyle `explanation` ve `familiar` alanlarını öldürdü. §10. |
| §10 `estimated_intensity` | **SAPMA: kapsam dışı** | Bu yolda tüketicisi yok; `sequencing.py` LLM yolunda koşmuyor. Okuyucusu olmayan alan ödenmiş token. |
| §10 `role` | Enum olarak kalıyor | ~5 token/parça, kürator girdisi olarak okunuyor. |
| §19 `exactly 25 tracks` | **SAPMA: yumuşak** | Mevcut kabul edilmiş davranış: kısa liste meşru, `kisa_kaldi` ile loglanıyor. Sert doğrulama çözülmezlik dalgalanmasını 502'ye çevirir. |
| Kredi sistemi | Ayrı spec | V2 krediden yalnızca "maliyet bütçesi gevşek" varsayımını alıyor; ledger/IAP/paketleme ortogonal. |
| Asenkron akış | Ayrı spec, Faz 3'ün ön koşulu | §10'daki gecikme bütçesi senkron akışta 21 sn'ye oturuyor. |

---

## 3. Faz 0 — ölçüm (kod: yalnızca loglama)

Girdi dokümanı §21 tam listeyi veriyor. Bugün hesaplanabilir olan alt kümesi
ölçülür; kalanı (fan-out ve kürator sayaçları) ilgili fazda eklenir.

Faz 0'da eklenen alanlar:

```text
istenen, donen, cozulen, kisa_kaldi          (V1'de var)
tanidik, tanidik_orani                       (V1'de var)
tanidik_sanatci, tanidik_sanatci_orani       (yeni, §5)
tekil_sanatci, tekil_album                   (yeni)
uretim_ms, cozumleme_ms, katalog_ms          (yeni)
```

Bu alanlar `generations.py::_LOGGED_METADATA_KEYS` beyaz listesinden geçer. Beyaz
listenin gizlilik amacı korunuyor: hepsi sayısal, kullanıcı metni yok.

**Ölçüm turu.** Girdi dokümanı §23'ün yedi promptu, aynı hesapla, sırayla koşulur.
Sonuç bu dokümanın §13 tablosuna yazılır.

**Tuzak: çözümleme cache'i.** `catalog_matches` ikinci turda ısınmış olur, yani
`cozumleme_ms` turlar arası kıyaslanamaz. Faz 0 ile Faz 1 karşılaştırması
**yalnızca `uretim_ms` ve kalite üzerinden** yapılır; gecikme kıyaslaması için
`uretim_ms` izole edilir.

---

## 4. Faz 1 — bölümlü zevk profili

Girdi dokümanı §3 olduğu gibi alınıyor. Bugün `build_taste_profile` altı snapshot'ı
(top_artists × 3 + top_tracks × 3 + recently_played) düzleştirip tek listeye
indiriyor ve zaman aralığı bilgisini atıyor. Snapshot'lar zaten ayrı geliyor
(`_PROFILE_SNAPSHOTS`), yani bölümleme yeni veri gerektirmiyor.

Bölümler ve limitler:

| Bölüm | Kaynak | Limit |
|---|---|---|
| CORE ARTISTS | `top_artists` long + medium | 30 |
| CURRENT ROTATION | `top_artists` short | 20 |
| CORE TRACKS | `top_tracks` long + medium | 30 |
| RECENT TRACKS | `top_tracks` short + `recently_played` | 30 |

**Token etkisi ölçülü bir kazanç.** V1 profili 1.539 token (123 sanatçı + 100
parça). Bölümlü profil ~50 sanatçı + ~60 parça ≈ **~900 token**, yani girdi ~600
token küçülüyor. Amaç token tasarrufu değil sinyal/gürültü oranı; tasarruf yan ürün.

**Kritik kısıt: kesme yalnızca istem bloğunu etkiler, ölçüm kümelerini etkilemez.**
`known_track_ids` V1'de zaten kesilmiyor; aynı ilke `known_artist_ids`'e de
uygulanır. Aksi hâlde `known_artist ≤ %50` hedefi 123 sanatçı yerine 50 sanatçıya
bakar ve keşif olduğundan yüksek görünür — kendi ölçüm aracını yanıltan bir hedef.

---

## 5. Tanıdıklık ölçümü

Girdi dokümanı §18'i alıyoruz, ölçüm yöntemini keskinleştiriyoruz.

**`known_artist` bugün tam olarak yapılabilir.** Gerekli veri zaten snapshot'ta:
`sync.py::_track_metadata` her parçaya `artist_provider_ids` yazıyor,
`top_artists` öğeleri `provider_artist_id` taşıyor, çözülmüş `ProviderTrack` da
`artist_provider_ids` taşıyor. Yani **isimle değil kimlikle** eşleştirilir.

**`known_track` yalnızca `provider_track_id` ile ölçülürse yanılır.** Aynı kaydın
single sürümü ile albüm sürümü farklı ID'ye sahip; kullanıcının dinlediği parça
"yeni keşif" olarak sayılır. Snapshot metadata'sında `isrc` zaten var
(`_track_metadata`), o yüzden eşleşme üç anahtarın **birleşimi**:

```text
known_track = provider_track_id in bilinen_kimlikler
            or isrc in bilinen_isrcler
            or (casefold(ad), casefold(sanatci)) in bilinen_adlar
```

Ad eşleşmesi son sırada ve yalnızca birleşimi genişletiyor: yanlış pozitif riski
(başka sanatçının aynı adlı parçası) sanatçı adı da eşleştiği için düşük.

---

## 6. İstem V2

Girdi dokümanı §3 (kural metni), §7 (aesthetic anchor) ve §11 (istem kuralları)
olduğu gibi alınıyor. Tek uyarlama **dil**: mevcut sistem istemi Türkçe
(`llm_playlist._SYSTEM`), kurallar Türkçeye çevrilir. Tek istemde iki dil
karıştırmak modelin çıktı dilini de oynatıyor.

Eklenen kurallar, özet:

1. Dinleme geçmişi zevk **bağlamıdır**, tekrar edilecek liste değildir.
2. Açıkça istenmedikçe keşif tanıdıktan önce gelir.
3. Referans sanatçı **estetik çapadır**; kendi şarkılarıyla liste doldurulmaz,
   listede hiç görünmek zorunda değildir.
4. Tür komşuluğuna göre sanatçı sıralamak yeterli değil; duygu, atmosfer ve doku
   eşleşmesi aranır.
5. Kullanıcının en çok dinlediği sanatçılar aşırı kullanılmaz; tanıdık parçalar
   çapa, çoğunluk değil.
6. Tek tek makul şarkılar listesi değil, bütün olarak tutarlı bir playlist.

**Familiarity hedefi nasıl belirlenir.** Girdi dokümanı §4/§18 hedefin prompt'a
göre dinamik değişmesini istiyor ama mekanizma vermiyor. Üçüncü bir LLM çağrısı ya
da regex sınıflandırıcı gerekmiyor: hedef **pass 1'in kendi çıktısında**
(`playlist_plan.familiarity_target`) gelir, sunucu `[0,05 - 0,60]` aralığına
kelepçeler. Model isteği zaten okuyor; ayrıca sormak bedava değil.

**`playlist_plan` kalıyor** (girdi dokümanı §8): ~60-80 token, kürator girdisi ve
teşhis değeri var. Kullanıcıya gösterilmiyor.

---

## 7. Faz 2 — fan-out aday üretimi

**Girdi dokümanından sapılan en büyük yer.** §13/§26 tek çağrıda 40 aday istiyor.
Bunun yerine **4 paralel çağrı × 20 aday**, her biri farklı mercekle:

| Mercek | Talimat özü |
|---|---|
| `taste_adjacent` | Kullanıcının çekirdek sanatçılarının estetik komşuluğu |
| `prompt_atmosphere` | İsteğin duygusu/dokusu; kullanıcı geçmişine az bakar |
| `pure_discovery` | Kullanıcının hiç dinlemediği, az bilinen kayıtlar |
| `reference_anchor` | İstekte sanatçı/sahne referansı varsa onun etrafı; yoksa boş döner |

Neden bu daha iyi:

1. **Gecikme.** Çıktı token'ı paralel üretiliyor. Tek 40-aday çağrısı ~18 sn
   (720 token / 40 tok/sn), dört 20-aday çağrısı ~8,5 sn.
2. **Havuz.** ~80 aday → ~64 çözülen. Kotaların gerçek manevra payı olur (§8).
3. **Çeşitlilik.** Tek örnekleme modelin tek koridorunda kalıyor; "genel indie
   eşleşmesi" şikâyetinin bir kısmı bu. Dört talimat dört koridor açıyor.
4. **Dayanıklılık.** Bir çağrı düşerse kalanla devam edilir. Tek çağrıda o hata 502.

Uygulama kısıtları:

- **Önek kararlılığı.** Sistem istemi + zevk profili dört çağrıda **birebir aynı
  önek** olmalı, mercek talimatı sona eklenmeli. OpenAI'ın otomatik prompt cache'i
  1024 token ve üstü öneği yakalıyor; sıralama bozulursa girdi maliyeti dört katına
  çıkar.
- **Tekilleştirme fan-out sonrası.** Dört mercek aynı parçayı önerebilir;
  `(casefold ad, casefold sanatçı)` ile tekilleştirilir (V1'in `to_suggested_tracks`
  mantığı, listeler birleştirildikten sonra).
- **Kısmi başarı politikası:** en az 2 mercek dönerse üretime devam, kaçının
  düştüğü loglanır. 0-1 mercek dönerse `PlaylistGenerationFailed`.
- **`RESOLVE_CONCURRENCY` 5 → 8.** 80 ref × concurrency 5 = 16 dalga ≈ 5 sn;
  8'de ~3 sn. Spotify'ın limiti kayan 30 sn penceresi, token bucket gerekmiyor
  (`resolver.py`'nin kendi gerekçesi).
- **`get_tracks` toplu çağrıya geçmeli.** Bugün ID başına bir `/v1/tracks/{id}`
  isteği var (`catalog.py`, `Semaphore(5)`); V2 tüm havuzun metadata'sını
  istediği için bu 25'ten ~64'e çıkıyor. `/v1/tracks?ids=` 50'ye kadar tek çağrı
  alıyor, yani 64 ID = 2 çağrı ≈ 1 sn (bugünkü hâliyle ~13 dalga ≈ 4 sn).
  `llm_pipeline.py`'deki "Tek toplu çağrı" yorumu bugün yanlış; bu değişiklikle
  doğru hâle geliyor.
- **`album_provider_id` eklenmeli.** `max 1/albüm` kotası albüm kimliği istiyor;
  `ProviderTrack` bugün yalnızca `album_name` taşıyor. `normalize.to_track`'e
  `album.get("id")` eklemek tek satır. Adla eşleştirme "Deluxe"/"Remastered"
  sürümlerini ayrı albüm sayar, yani kota sessizce eksik uygulanır.

---

## 8. Deterministik kalite kontrolü ve gevşeme merdiveni

Girdi dokümanı §6/§19'un kuralları alınıyor:

```text
MAX_TRACKS_PER_ARTIST = 2
MAX_TRACKS_PER_ALBUM  = 1
NO_CONSECUTIVE_SAME_ARTIST = true
known_track orani <= sert maksimum
```

**Ama sırasız uygulanamazlar.** Girdi dokümanının kendi sayılarıyla: 40 aday → ~32
çözülen → 25 final = **7 atma payı**. Dört kısıtın toplamı bu payı düzenli olarak
tüketir ve dolgu sürekli ateşlenir; yani kürasyon sırası deterministik dolgu
tarafından bozulur — V2'nin iyileştirmeye çalıştığı şeyin ta kendisi.

Bu tam olarak eski motorun `source_cap_relaxed=10` hatası: kısıt gevşiyor, kalite
iddiası geçersizleşiyor, log olmadan kimse görmüyor. İki önlem:

1. **Havuzu büyüt.** Fan-out ~64 çözülen veriyor: pay 7 → 39.
2. **Öncelik merdiveni + gevşeme logu.** Kısıtlar şu sırayla uygulanır ve 25'e
   ulaşılamıyorsa sondan başlayarak gevşetilir:

```text
1. provider_track_id tekillestirmesi   (asla gevsemez)
2. MAX_TRACKS_PER_ALBUM = 1            (gevserse 2)
3. MAX_TRACKS_PER_ARTIST = 2           (gevserse 3)
4. known_track orani tavani            (gevserse hedef -> tavan -> sinirsiz)
5. NO_CONSECUTIVE_SAME_ARTIST          (yalnizca siralama, en son gevser)
```

Her gevşeme adımı ayrı sayaçla loglanır (`album_kotasi_gevsedi`,
`sanatci_kotasi_gevsedi`, `tanidik_tavani_gevsedi`, `komsuluk_gevsedi`). Gevşeme
görünmezse kalite iddiası doğrulanamaz.

**Dolgu pozisyonlanır, sona eklenmez.** Kürator sırası bir akış (`arc`); atılan
parçanın yerine gelen aday **aynı pozisyona** girer. Sona eklemek akışı bozar ve
kürasyonun amacını siler.

---

## 9. Faz 3 — kürator

Girdi dokümanı §13-§19 olduğu gibi alınıyor. Kritik doğru karar: kürator **yalnızca
aday havuzundan ID seçer** (§16), böylece ikinci çözümleme ve halüsinasyon riski
yok. Adaylar sunucuda `candidate_03` gibi etiketlenir; çıktıdaki her ID havuza
karşı doğrulanır, tanınmayan ID atılır.

Kürator girdisi (§15): istek metni, `playlist_plan`, aday listesi (ad, sanatçı,
albüm, `role`, `known_track`, `known_artist`). Dinleme geçmişi **tekrar
gönderilmez** — zaten pass 1'in seçimine yansıdı.

**Girdi dokümanında olmayan ve zorunlu olan: kürator hata politikası.** İki çağrı,
hata yüzeyini ikiye katlıyor. Kürator düşerse (zaman aşımı, şema ihlali, boş yanıt)
üretim **502 olmaz**: pass 1 sırası + §8 deterministik filtreleriyle devam eder ve
`kurator_dustu=true` loglanır. Kürator bir kalite katmanı, bir bağımlılık değil.

**Ayrı zaman aşımı sabitleri zorunlu.** Bu repo paylaşılan zaman aşımından bir kez
yandı: `_build_client` tek değeri yorumlayıcıyla paylaşınca betimleyici canlıda hiç
çalışmadı (commit 4607ae9). Pass 1 ve pass 2'nin gecikme kısıtı farklı:
`CANDIDATE_TIMEOUT_SECONDS` (mercek başına, kısa) ve `CURATOR_TIMEOUT_SECONDS`.

**`MIN_RESOLVED_FOR_CURATOR` eşiği ölçümden sonra konur** (§3). Eşiğin altındaki
davranış: kürator atlanır, deterministik filtrelerle devam edilir, loglanır —
düşme yok.

---

## 10. Gecikme ve maliyet bütçesi

Çıpa V1'in kendi ölçümleri: **40 tok/sn** çıktı hızı, **~16 token/parça**
(ad+sanatçı), tek `familiar` boolean alanının 30 parçada **180 token** tuttuğu
gözlemi.

| Kurgu | Havuz | LLM duvar saati | Uçtan uca | $/1000 |
|---|---|---|---|---|
| V1 bugün (30, tek çağrı) | ~24 çözülen | ~12 sn | ~15 sn (ölçülmedi) | ~$1,8 |
| Girdi dokümanı §26 (tek 40 + kürator) | ~32 | 18 + 6,5 sn | ~30 sn | ~$2,7 |
| **V2 (fan-out 4×20 + kürator)** | **~64** | **8,5 + 6,5 sn** | **~21 sn** | **~$5,8** |
| Girdi dokümanı §9+§10 dahil (reason+intensity) | ~32 | ~62 sn | ~70 sn | ~$6,5 |

Son satır neden kapsam dışı: `PLAYLIST_TIMEOUT_SECONDS=40`'ı da aşıyor ve kullanıcı
tavanını dört katlıyor. V1'in `familiar` ölçümü (bir boolean = 4,5 sn) üç alanlı
`reason`'ın maliyetini doğrudan veriyor.

Fiyatlar `gpt-4.1-mini` ($0,40/M girdi, $1,60/M çıktı — projenin kendi doldurma
faturasıyla doğrulanmış). Fan-out girdiyi çoğaltıyor ama girdi ucuz ve prompt
cache öneki yakalıyor; artışın çoğu çıktı token sayısından (80 aday vs 40).

**21 sn hâlâ 15 sn'lik kullanıcı tavanının üstünde.** Bu bilinçli: kredi harcayan
bir üretimde "hazırlanıyor" durumu kabul edilebilir bir sözleşme. Ama bu, asenkron
akışı Faz 3'ün ön koşulu yapıyor — ayrı spec.

---

## 11. Bayrak ve A/B

`PLAYLIST_ENGINE` bugün `Literal["llm", "scoring"]`. Üçüncü değer eklenir:

```text
PLAYLIST_ENGINE=llm      # V1: tek cagri, kotasiz (geri donus)
PLAYLIST_ENGINE=llm_v2   # V2: fan-out + kotalar + kurator
PLAYLIST_ENGINE=scoring  # eski skorlama motoru (geri donus)
```

`Literal` kalıyor: `str` iken yazım hatası sessizce `scoring`e düşüyordu (V1 final
inceleme Bulgu 5), pydantic boot anında reddediyor.

Faz 1'in prompt/profil değişiklikleri bayrak ARKASINDA DEĞİL — `llm` yolunu da
iyileştiriyorlar ve ölçüm A/B'si zaman içinde (öncesi/sonrası) yapılıyor. Faz 2-3
`llm_v2` altında.

---

## 12. Test

V1'in ilkesi sürüyor: saf katman DB'siz ve ağsız test edilir, testler gerçek ağa
çıkmaz (2C ve 2D'de aynı sınıf hata iki kez yaşandı).

- Bölümlü profil: bölüm limitleri, bölümler arası tekilleştirme, kesme yalnızca
  istem bloğunu etkiliyor (ölçüm kümeleri tam).
- Tanıdıklık: ID ile eşleşme, ISRC ile eşleşme, ad+sanatçı ile eşleşme, üçünün
  birleşimi, `known_artist` kimlikle.
- Fan-out: dört merceğin paralel çağrıldığı, kısmi başarı (2/4 dönen), tam
  başarısızlık, birleştirme sonrası tekilleştirme.
- Kotalar: her kısıtın tek başına, merdivenin sırayla gevşemesi, gevşeme
  sayaçlarının doğru arttığı, dolgunun pozisyonlandığı.
- Kürator: tanınmayan ID atılıyor, eksik ID sayısı dolduruluyor, kürator
  düştüğünde pass 1 sırasına dönülüyor.
- Canlı prob `OPENAI_LIVE=1` altında, mevcut golden deseniyle.

---

## 13. Başarı ölçütü

Faz 0 turu bu tabloyu dolduracak; Faz 1 ve Faz 2-3 turları aynı tabloyu tekrar
dolduracak.

| Ölçüm | V1 taban | Faz 1 | Faz 2-3 | Hedef |
|---|---|---|---|---|
| `uretim_ms` | ? | ? | ? | < 12.000 |
| Uçtan uca | ? | ? | ? | < 22.000 ms |
| Çözülmezlik | ? | ? | ? | < %20 |
| Tanıdık parça oranı | ? | ? | ? | %25 ± 10 |
| Tanıdık sanatçı oranı | ? | ? | ? | <= %50 |
| Tekil sanatçı (25 parçada) | ? | ? | ? | >= 13 |
| Gevşeme sayaçları | — | — | ? | 0 olmalı |

**Asıl ölçüt sayısal değil** (V1 ile aynı): kullanıcı listeyi dinleyip "bana hitap
ediyor" diyecek mi. Girdi dokümanı §24'ün yedi boyutlu 1-5 skalası bunun için var;
7 prompt × 2 sürüm × 7 boyut = 98 puanlama tek kullanıcı için ağır, o yüzden
**kör ikili karşılaştırma** (A/B, hangisi daha iyi + tek satır sebep) yeterli.
`surprise_without_randomness` sebep satırında aranır.

---

## 14. Kapsam dışı

- Per-track `reason` ve `estimated_intensity` (§2, gerekçe §10)
- Kredi sistemi: ledger, rezerve→kesinleştir/iade, idempotency key, IAP ekonomisi
  — ayrı spec, V2'yi bloklamıyor
- Asenkron üretim akışı — ayrı spec, Faz 3'ün ön koşulu
- Güçlü model kademesi (pass 1 için) — ikinci kaldıraç, mimari kazanç ölçüldükten
  sonra
- Parça düzeyi etiketleme (V1 §1'in asıl kök nedeni; bu tasarım da atlıyor)
- Skorlama motorunun silinmesi, `wildcard` sıfır verimi, etiket bolluğu artefaktı
