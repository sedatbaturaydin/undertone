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
| §10 `role` | **Faz 2'de düştü** | Bu karar pass 1'in PARÇA ürettiği tasarıma aitti. §7 düzeltmesinden sonra pass 1 sanatçı üretiyor; rol atanacak bir parça yok. Kürator akışı `plan` + kendi sıralamasıyla kuruyor. |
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

> **DÜZELTME (Faz 1 turu, 2026-08-23 — §13.2).** Aşağıdaki fan-out tasarımı LLM'in
> **parça** ürettiğini varsayıyor. Ölçüm bunu çürüttü: model keşfe itildiğinde
> gerçek sanatçılara var olmayan parça adları uyduruyor, çözülmezlik %60'a çıkıyor
> ve fan-out aritmetiği bunu kurtaramıyor (%35 çözülmede 25 parça için ~170 aday).
>
> **Düzeltilmiş Faz 2 mimarisi — aday üretimi katalogdan, seçim LLM'de:**
>
> ```text
> pass 1 (fan-out, 4 mercek)  ->  SANATÇI + niyet listesi, parça DEĞİL
>         |                        (modelin güvenilir olduğu düzey)
>         v
> Spotify katalog okuması     ->  her sanatçının gerçek parçaları
>         |                        (top tracks + albüm deep cut)
>         v
> known/new bayrakları + deterministik ön filtreler
>         |
>         v
> pass 2 kürator              ->  gerçek havuzdan 25 parça + sıra
> ```
>
> Uydurma inşa gereği sıfırlanıyor: listeye giren her parça Spotify'dan okundu.
> LLM hâlâ ana karar verici (hangi sanatçılar, hangi parçalar, hangi sıra), ama
> **var olmayan bir şey öneremiyor**.
>
> Bu, eski skorlama motorunun aday TOPLAMA katmanını (`candidates.py`, `budget.py`
> — sanatçı kataloğu okuma, çağrı bütçesi) yeniden kullanılabilir kılıyor;
> geri gelmeyen şey **skorlama/vektör** katmanı (V1 spec §1'in kök nedeni).
> Getirilen şey aday toplama, geri getirilen şey öneri algoritması değil.
>
> Ölçülmesi gereken yeni kısıt: sanatçı kataloğu okumanın Spotify çağrı bütçesi ve
> gecikmesi. Eski motor bunu `max_spotify_calls` ile yönetiyordu ve uçtan uca 13,4
> sn ölçülmüştü — bugünkü 8,2 sn'nin üstüne çıkabilir.
>
> **Alternatif kaldıraç (ölçülmedi): pass 1 için güçlü model.** Uydurma bir
> hatırlama problemi; `gpt-4.1` sınıfı bir model oranı düşürür ama sıfırlamaz,
> çünkü garanti veremez. Katalog temelli mimari garanti verir. İkisi dik: güçlü
> model katalog temelli mimaride de sanatçı seçimini iyileştirir.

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

> **DÜZELTME (Faz 0 turu, 2026-08-23).** Aşağıdaki tablo V1'in **tahminlerine**
> dayanıyordu ve tahmin kötümser çıktı. Ölçülen gerçek değerler:
>
> | | V1 tahmini | Ölçülen |
> |---|---|---|
> | Çıktı hızı | 40 tok/sn | **~73 tok/sn** |
> | Girdi token | 2.459 | **1.590** |
> | Çıktı token | 482 | **365** |
> | LLM süresi | ~12 sn | **~5,0 sn** |
> | Uçtan uca | ~15-16 sn | **8,2 sn** |
> | Maliyet | $1,76/1000 | **$1,22/1000** |
>
> Bunun iki sonucu var:
>
> 1. **Fan-out'un gerekçesi değişiyor, kendisi değişmiyor.** Gerekçe artık gecikme
>    değil (tek 40-aday çağrısı da ~7 sn), **havuz büyüklüğü ve çeşitlilik**:
>    §13.1 Bulgu 5 kotaların zorunlu olduğunu, Bulgu 1-3 tek örneklemenin tek
>    koridorda kaldığını gösterdi. Fan-out yine doğru hamle, çünkü 64 çözülen aday
>    kotalara pay veriyor ve dört mercek dört koridor açıyor.
> 2. **Asenkron akış artık Faz 3'ün ön koşulu DEĞİL.** Yeniden hesap: fan-out
>    4×20 paralel (~3,5 sn) + çözümleme 80 ref (~3,5 sn) + toplu `get_tracks`
>    (~0,5 sn) + kürator (~2,7 sn) ≈ **10-11 sn**. Senkron akış 15 sn tavanın
>    altında kalıyor. Asenkron akış iyi bir fikir olarak duruyor ama V2'yi
>    bloklamıyor.
> 3. **§9'un `reason` alanı yine kapsam dışı.** 73 tok/sn'de bile üç alanlı reason
>    40 adayda ~1.400 ek token = ~19 sn; tek başına gecikmeyi üçe katlıyor.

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

| Ölçüm | V1 taban (medyan) | Faz 1 (medyan) | Faz 2 (medyan) | Hedef |
|---|---|---|---|---|
| LLM süresi | **5.094** | **5.921** | **6.235** (pass1+pass2) | < 8.000 |
| Uçtan uca | **8.202 ms** | **9.202 ms** | **9.686 ms** | < 15.000 ms |
| Çözülmezlik | **< %14 / %40** | **%60** | **%0** | < %20 |
| Tanıdık parça oranı | **1,00** | **0,091** | **0,20** | %25 ± 10 |
| Tanıdık sanatçı oranı | **1,00** | **0,40** | **0,68** | <= %50 |
| Tekil sanatçı (25 parçada) | **15** | **12** | **19** | >= 13 |
| Tekil albüm (25 parçada) | **19** | — | **25** | — |
| Kota gevşemesi | — | — | **0** | 0 olmalı |
| $/1000 üretim | **1,22** | **1,22** | **2,43** | — |

### 13.1 Faz 0 turu — ölçüm (2026-08-23)

Yedi prompt, `sedatbaturaydin@gmail.com` hesabı (81 sanatçı / 100 parça profil),
`gpt-4.1-mini`, `scripts/measure_llm_playlist.py`. Ham çıktı ve yedi playlist
script logunda.

| # | dönen | çözülen | tanıdık | tanıdık sanatçı | tekil sanatçı | tekil albüm | uretim_ms | toplam_ms |
|---|---|---|---|---|---|---|---|---|
| 1 Clairo sis | 29 | 25 | **1,00** | 1,00 | 12 | 16 | 5.547 | 8.812 |
| 2 BCNR sakin | 29 | 17 | 0,765 | 0,882 | 14 | 14 | 5.171 | 8.546 |
| 3 yakın+yeni | 30 | 25 | **1,00** | 1,00 | 15 | 20 | 5.015 | 7.953 |
| 4 gece yürüyüş | 29 | 24 | 0,875 | 0,875 | 17 | 21 | 4.750 | 7.734 |
| 5 melankolik | 28 | 25 | **1,00** | 1,00 | 13 | 19 | 4.609 | 7.030 |
| 6 hiç bilmediğim | 30 | 18 | 0,222 | 0,333 | 18 | 18 | 5.094 | 8.813 |
| 7 genel zevk | 29 | 25 | **1,00** | 1,00 | 18 | 22 | 5.219 | 8.202 |

**Bulgu 1 — tanıdıklık felaket, §1'in tahmininden kötü.** Yedi promptun **beşi
%100 tanıdık parça** döndürdü. Model profili zevk bağlamı olarak değil, kopyalanacak
liste olarak okuyor. Yalnızca açıkça keşif isteyen prompt (#6) bunu kırıyor, o da
%22'ye — yani "keşif" kelimesi geçmedikçe kullanıcı kendi kütüphanesini geri alıyor.

**Bulgu 2 — referans sanatçı çapa değil, dolgu.** "Clairo sis temalı" isteğinde
25 parçanın **10'u Clairo'nun kendi şarkısı**, 23'ü kullanıcının bildiği parça.
§7'nin aesthetic anchor kuralı bu vakayı hedefliyor ve gerekliliği kanıtlandı.

**Bulgu 3 — keşif istendiğinde bile sonuç kanonik.** #6'nın "hiç bilmediğim"
listesi *In the Aeroplane Over the Sea*, *Mystery of Love*, *The New Year* gibi
tür kanonundan çıkıyor; crate digging değil, popüler indie. Ayrıca listede
kullanıcının çekirdek sanatçısından bir parça var (*Bags* — Clairo). §11'in
"popülerlikten çok anlamlı estetik bağ" kuralı bunu hedefliyor.

**Bulgu 4 — çözülmezlik keşifle birlikte patlıyor.** Zevk çapalı promptlarda
çözülmezlik < %14, keşif promptlarında **%40-41** (#2: 17/29, #6: 18/30). Faz 2'nin
`pure_discovery` merceği bu oranla çalışacak; over-request mercek başına eşit
olamaz ve `MIN_RESOLVED_FOR_CURATOR` bu asimetriyi hesaplamalı.

**Ölçüm sınırı:** `cozulen` 25'te sansürlü — hat hedefe ulaşınca çözümlemeyi
bırakıyor, yani 25 dönen promptlarda gerçek çözülme oranı "≥ %86" olarak okunur,
tam değeri bilinmiyor. Faz 2'nin büyük havuzu bunu kendiliğinden açacak.

**Bulgu 5 — çeşitlilik zaten düşük.** 25 parça medyan 15 tekil sanatçıdan geliyor;
#1'de 12. `MAX_TRACKS_PER_ARTIST = 2` bugünkü çıktının üçte birini keserdi. Kota
opsiyonel değil.

**Bulgu 6 — gecikme sorun DEĞİL, V1'in tahmini 2,4 kat kötümserdi.** Ölçülen çıktı
hızı **~73 token/sn** (365 token / 5,0 sn), V1'in vardığı 40 token/sn değil. Uçtan
uca medyan **8,2 sn** — 15 sn'lik kullanıcı tavanının rahatça altında. Bu, §10'un
bütçesini ve Faz 3'ün asenkron ön koşulunu geçersiz kılıyor (bkz. §10 düzeltmesi).

### 13.2 Faz 1 turu — istem V2 tanıdıklığı çözdü, çözümlemeyi kırdı (2026-08-23)

Aynı yedi prompt, aynı hesap, bölümlü profil (istem bloğu 4.319 → 2.745 karakter)
ve V2 istem kuralları.

| # | dönen | çözülen | kısa kaldı | tanıdık | tanıdık sanatçı | tekil sanatçı |
|---|---|---|---|---|---|---|
| 1 Clairo sis | 28 | 18 | 7 | 0,167 | 0,50 | 15 |
| 2 BCNR sakin | 30 | 11 | 14 | 0,091 | 0,091 | 10 |
| 3 yakın+yeni | 30 | 12 | 13 | **0,00** | 0,25 | 12 |
| 4 gece yürüyüş | 30 | 25 | 0 | **1,00** | 1,00 | 17 |
| 5 melankolik | 30 | 19 | 6 | 0,053 | 0,263 | 17 |
| 6 hiç bilmediğim | 30 | 10 | 15 | 0,00 | 0,40 | 10 |
| 7 genel zevk | 25 | **4** | 21 | 0,25 | 1,00 | 3 |

**İstem çalıştı.** Tanıdık parça oranı medyan **1,00 → 0,091**. "Clairo sis temalı"
artık Clairo dolu değil (0,167). §6'nın kuralları hedefi vurdu.

**Ama çözümleme çöktü.** Çözülmezlik medyan %0 → **%60**; #7 yalnızca **4 parça**
döndürdü. Liste kullanılamaz hâle geldi, yani Faz 1 tek başına net bir iyileşme
DEĞİL — bir başarısızlığı başkasıyla değiştirdi.

**Teşhis (yapıldı, tahmin değil).** `catalog_track_matches`'teki 142 negatif
girdinin **141'i "hiç aday çıkmadı"** (`confidence IS NULL`), yalnızca 1'i eşik
altı. Yani çözümleyicinin puanlama eşiği suçlu değil, Spotify aramaları sıfır
sonuç döndürüyor. Çözülemeyen 14 adı filtresiz serbest metin aramasıyla yeniden
sorguladık:

| Sonuç | Sayı |
|---|---|
| İstenen parça bulundu | **0 / 14** |
| Aynı sanatçının BAŞKA bir parçası döndü | 6 / 14 |
| Alakasız sonuç ya da sıfır sonuç | 8 / 14 |

Örnekler: `Slow Pulp — Television Song` → "Falling Apart — Slow Pulp";
`Phoebe Bridgers — Saint Elmo's Fire` → "Motion Sickness — Phoebe Bridgers";
`This Is Lorelei — I See You` → "You're Over You — This Is Lorelei".

**Sonuç: model sanatçıyı biliyor, parça adını UYDURUYOR.** Keşfe itildiğinde
ezberindeki güvenli kümeden çıkıyor ve gerçek sanatçılara var olmayan şarkı adları
yakıştırıyor. Tanıdıklık ile çözülebilirlik `gpt-4.1-mini`'de aynı eksene bağlı:
%100 tanıdık = %100 çözülür, %9 tanıdık = %40 çözülür.

**Bu, aday üretiminin mimarisini değiştiriyor (bkz. §7 düzeltmesi).** Fan-out
aritmetiği bu oranı kurtarmaz: %35 çözülme oranında 25 parça için ~170 aday
gerekir. Kalıcı çözüm, pass 1'in **parça değil sanatçı/sahne** üretmesi — modelin
güvenilir olduğu düzey o — ve parçaların sağlayıcının gerçek kataloğundan
gelmesidir. Bu, kodun kendi ilkesiyle de aynı hizada (§27.7: "Spotify final track
metadata kaynağıdır") ve uydurmayı inşa gereği sıfırlar.

**Yan bulgu — negatif cache kalıcı.** Ad araması sıfır sonuç verince
`CatalogMatch(provider_track_id=None)` yazılıyor ve bir daha denenmiyor. Uydurma
adlar için doğru davranış (bedava), ama geçici bir arama hatası da kalıcı olarak
"bulunamaz" damgası yiyor. V2'de bu yol hiç koşmuyor (çözümleyici devrede değil),
yani sorun `PLAYLIST_ENGINE=llm` geri dönüş yoluyla sınırlı kaldı.

### 13.4 Kapanan açık işler ve yeni bulgu (2026-08-23, ikinci oturum)

Girdi dokümanının üç açık maddesi kapatıldı:

| § | İş | Sonuç |
|---|---|---|
| 22 | Red kırılımı | `atilan_tekrar` / `atilan_album_kotasi` / `atilan_sanatci_kotasi` / `atilan_tanidik_tavani`. Kırılım yalnızca küratörün seçtiklerini sayıyor — yedek taranırken oluşan redler uygulama detayı, aynı yedek her yuvada yeniden sayılırdı. |
| 20 | Havuz son tarihi | Çağrı başı 2,5 sn, tur için 6 sn. `arama_ms` 2,3-8,0 -> 1,7-1,8 sn. |
| 21 | Token metadata'sı | `llm_girdi_token` / `llm_cikti_token`, iki pass'in toplamı. **Maliyet kodda hesaplanmıyor:** fiyat tablosu sessizce eskir, hesap fiyatın yaşadığı yerde (kredi sistemi) yapılacak. |

**Yeni bulgu — Spotify rate limit.** Üretim başına 24 arama yapılıyor ve hiçbiri
cache'lenmiyordu. Dört ölçüm turu art arda koşunca Spotify **429 döndürmeye
başladı** (28 kez) ve bir turda havuzun tamamı boş kalıp üretim 502'ye düştü.
Kullanıcı başına dakikada 5 üretim izni = dakikada 120 arama, Spotify'ın kayan
pencere sınırına yakın.

Çözüm `ArtistTrackCache` (süreç ömürlü, TTL 24 saat, 2.000 sanatçı tavanı): aynı
kullanıcının zevk komşuluğu üretimler arası büyük ölçüde tekrar ettiği için vuruş
oranı yüksek olmak zorunda. Boş sonuç da yazılıyor — "bu sanatçı Spotify'da yok"
bilgisi de bir çağrıya mal oldu.

**Doğrulanamayan kısım, dürüstlük notu:** cache'in canlı etkisi ölçülemedi, çünkü
ölçüm turları Spotify'ın ceza penceresini doldurdu ve sonraki tur soğuk cache ile
ilk promptta 429 aldı. Son tarihin etkisi ölçüldü (yukarıda), cache'in etkisi
**ölçülmedi** — pencere açıldığında bir tur daha koşulmalı. Kalıcı çözüm gerekirse
(süreçler arası paylaşılan, yeniden başlatmada sıcak) tablo + migration ayrı iş.

**Açık iş — çağrı sayısını düşürmek.** Cache steady-state'i kurtarıyor ama soğuk
başlangıçta hâlâ 24 çağrı var. `TARGET_ARTISTS` 24'ten 16'ya inse havuz ~100
parçaya düşer (25'lik liste için hâlâ fazlasıyla yeterli) ve çağrı %33 azalır.
Ölçmeden değiştirmedim.

### 13.3 Faz 2 turu — katalog temelli hat (2026-08-23)

Aynı yedi prompt, aynı hesap, `PLAYLIST_ENGINE=llm_v2`: pass 1 sanatçı seçer,
havuz Spotify'dan okunur, pass 2 kürasyon yapar, kota merdiveni uygulanır.

| # | havuz | çözülen | tanıdık | tanıdık sanatçı | tekil sanatçı | dolgu | toplam ms |
|---|---|---|---|---|---|---|---|
| 1 Clairo sis | 135 | **25** | 0,32 | 1,00 | 20 | 2 | 9.405 |
| 2 BCNR sakin | 144 | **25** | 0,12 | 0,52 | 18 | 6 | 9.547 |
| 3 yakın+yeni | 130 | **25** | 0,20 | 0,80 | 19 | 7 | 9.686 |
| 4 gece yürüyüş | 153 | **25** | 0,20 | 0,68 | 17 | 3 | 8.500 |
| 5 melankolik | 121 | **25** | 0,04 | 0,48 | 19 | 5 | 9.875 |
| 6 hiç bilmediğim | 130 | **25** | 0,00 | 0,20 | 18 | 3 | 14.375 |
| 7 genel zevk | 133 | **25** | 0,32 | 0,72 | 22 | 0 | 15.969 |

**Bulgu 1 — çözülmezlik sıfırlandı, inşa gereği.** Yedi promptun yedisi tam 25
parça döndürdü (`kisa_kaldi=0`). Havuz 121-153 gerçek parça; uydurma diye bir
kategori kalmadı. Faz 1'in %60'lık çözülmezliği tek bir mimari değişiklikle yok
oldu.

**Bulgu 2 — tanıdıklık hedefte ve prompt'a duyarlı.** Medyan 0,20 (hedef %25±10).
Uçlar doğru yerde: "hiç bilmediğim" → 0,00, "genel müzik zevkime göre" → 0,32.
Faz 1'in 0,091'i fazla düşüktü (liste tümüyle yabancıydı), V1'in 1,00'i kullanıcının
kendi kütüphanesiydi.

**Bulgu 3 — çeşitlilik kotalar sayesinde tavan yaptı.** Tekil albüm 25/25 (her
parça ayrı albümden), tekil sanatçı medyan 19 (V1: 15, Faz 1: 12). **Kota gevşemesi
sıfır** — havuz 121+ olduğu için merdiven hiç devreye girmedi; yalnızca komşuluk
kuralı 7 turun 2'sinde gevşedi ve loglandı.

**Bulgu 4 — maliyet ve gecikme kabul edilebilir.** Üretim başına pass 1 (1.450
girdi / 215 çıktı) + pass 2 (3.450 girdi / 79 çıktı) = **$2,43/1000**, V1'in iki
katı ve kabul edilen bandın (~$6) altında. Uçtan uca medyan 9,7 sn.

**Açık iş 1 — gecikme kuyruğu. KAPANDI (2026-08-23).** #6 ve #7 14,4 ve 16,0 sn
sürdü; ikisinde de darboğaz `arama_ms` (8,0 ve 6,4 sn). Kök sebep: Spotify
istemcisinin kendi tavanı 20 sn, yani TEK yavaş arama bütün turu bekletiyor.
Çözüm çağrı başı 2,5 sn + tur için 6 sn son tarih (`catalog_pool.py`); aşan
sanatçı atlanıp sayılıyor. Ölçülen etki: `arama_ms` 2,3-8,0 sn -> **1,7-1,8 sn**.

**Açık iş 2 — tanıdık SANATÇI oranı hedefin üstünde** (0,68 vs ≤0,50). Pass 1'in
"en fazla 3 tanıdık sanatçı" kuralı zayıf uygulanıyor: model kullanıcının 82
tanıdık sanatçısının yalnızca 49'unu istemde görüyor, gerisini bilemiyor.
**Bilinçli olarak deterministik bir tavan KOYMADIM:** tanıdık PARÇA oranı hedefte
(0,20), yani 0,68 "bildiğim sanatçıların bilmediğim şarkıları" demek — bu keşfin
bir başarısızlığı değil, bir türü. Hedefin kendisi ölçmeden konmuştu; dinleme
testi hangisinin doğru olduğunu söyleyecek.

**Düzeltilen hata.** İlk Faz 2 turunda prompt 1'de "Night Shift" ve "Night Shift -
Live" aynı listede çıktı. `catalog/dedup.py` canlı sürümü bilinçli olarak ayrı aday
tutuyor (farklı dinleme deneyimi) ama tek bir 25'likte aynı şarkıdır; kota
merdiveninin asla gevşemeyen ilk adımına şarkı kimliği tekilleştirmesi eklendi
(commit c959042) ve tur tekrarlandı. Yukarıdaki tablo düzeltme sonrası.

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
