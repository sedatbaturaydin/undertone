# LLM Playlist Üretimi — Tasarım

## 1. Problem

Skorlama motoru canlı kullanımda başarısız. Kullanıcının kendi ifadesiyle: "belki bazı
parçalar benlik, 1 ya da 2 falan. ama hiç ya da hiç bana hitap etmiyor. umutlu huzurlu
olabilecek sevdiğim birçok parça sayarım hiçbiri bunlardan değil."

Bu bir kalibrasyon şikâyeti değil; ölçüldü ve yapısal.

**Somut vaka (2026-08-22 22:41, `5768e0f9`).** İstek: "sonunda kendi enerjime geldim,
umutlu bir havadayım".

| Ölçüm | Değer |
|---|---|
| `final_source_distribution` | `{"taste_neighbor": 25}` — **listenin tamamı tek kaynaktan** |
| Kullanıcının kendi kataloğundan giren | **0 parça** (168 `deep_cut` + 41 `saved` aday toplanmıştı) |
| `source_cap_relaxed` | 10 |

Kaynak tavanı (`ceil(25 × 0.6) = 15`) bunu engelleyemedi: MMR havuzu skorla kesilmiş üst
50 aday, kullanıcının sanatçıları o 50'ye hiç giremedi, havuz tek kaynaklı kaldı ve tavan
tasarım gereği gevşedi. Tavan çalıştı; iş görecek malzeme yoktu.

**Kök sebep — sanatçı düzeyi etiketleme.** İstek tek etikete indi (`{"hopeful": 0.8}`).
Kullanıcının 123 çözülmüş sanatçısından yalnızca **3'ü** (%2,4) `hopeful` taşıyor:

| Etiket | Kullanıcının sanatçılarında |
|---|---|
| `hopeful` | 3 (%2,4) |
| `uplifting` | 28 (%22,8) |
| `energetic` | 46 (%37,4) |
| `melancholic` | 46 (%37,4) |

Vektör sanatçıya ait, parçaya değil. Ağırlıklı olarak melankolik bir sanatçının umutlu
şarkısı motor için görünmez. Kullanıcı "umutlu huzurlu sevdiğim birçok parça sayarım"
derken tam olarak bu parçaları kastediyor ve motorun onları bulması **mimari olarak
imkânsız**.

İkinci bulgu: promptun enerji yarısı (`intensity_curve` 0.6 → 0.8) yalnızca sıralamaya
gitti, eşleştirmeye hiç girmedi (ÖNERI_MOTORU_DURUM §2.4: "Sıralama seçimden ayrı"). Yani
isteğin yarısı hangi parçaların gireceğine hiç karışmadı.

**Karar.** Parça düzeyi etiketleme bu boşluğu kapatırdı ama katalog büyüklüğünde ikinci
bir doldurma demek; sanatçı doldurması 12 gün sürmüştü. Kullanıcı kararı: mevcut veriyle
motoru kurtarmak gereksiz, seçimi LLM yapsın.

## 2. Çözüm

Tek LLM çağrısı playlist'i doğrudan üretir. Skorlama motoru devre dışı kalır ama silinmez.

```
istek metni + zevk profili
        |
        v
   tek LLM çağrısı  -->  30 parça (yalnızca ad + sanatçı)
        |
        v
   Spotify'da çöz (mevcut 2D katalog çözümleyicisi)
        |
        v
   çözülen ilk 25  -->  GeneratedPlaylist
```

**Intent yorumlayıcısı bu yolda çağrılmaz.** `PromptIntent`'in tek müşterisi skorlamaydı:
`semantic_tags`, `discovery_ratio`, `preferred_genres`, `intensity_curve` hepsi skorlamayı
ya da sıralamayı besliyordu. Seçimi LLM yapınca bunları üretmek 3-4 sn ve bir çağrı bedeli
karşılığında hiçbir yere gitmez. Modül **silinmiyor** — golden testleri ve eski yol duruyor.

**Motor silinmiyor.** `pipeline.py` ve `recommendation/` altındaki ~1.200 satır olduğu gibi
kalır, bayrakla seçilir.

## 3. LLM sözleşmesi

### 3.1 Girdi (ölçüldü: 2.459 token)

| Parça | Token |
|---|---|
| Sistem istemi | ~900 |
| Zevk profili: 123 sanatçı adı + en çok dinlenen 100 parça | 1.539 |
| İstek metni | ~20 |

Parça listesi şart: kullanıcı listede tanıdık parçalar istiyor ("karışık olsun"), LLM hangi
*şarkıları* sevdiğini bilmeden tanıdık çapa seçemez. 100 sayısı ölçümle seçildi — 50'de
profil zayıf, 150'de kazanç token artışını karşılamıyor (415 parçanın tamamı 4.284 token).

Profil, kullanıcının dinleme snapshot'larından türer. Snapshot yoksa (Spotify bağlı değil)
bu yol çalışamaz; mevcut akışın verdiği hata korunur.

### 3.2 Çıktı

30 öğe, her biri yalnızca:

```json
{"title": "...", "artist": "..."}
```

Gerekçe alanı **yok**. `explanation` şemada duruyor ama hiçbir ekranda gösterilmiyor
(`types.ts`'te tanımlı, render eden yer yok), yani üretmenin bedeli var karşılığı yok.

Çıktı biçimi gecikmeyi doğrudan belirlediği için ölçüldü:

| Biçim | Token | @40 token/sn |
|---|---|---|
| 30 parça + `familiar` alanı | 662 | 16,6 sn |
| **30 parça, ad + sanatçı** | **482** | **12,1 sn** |
| 30 parça, `"sanatçı - ad"` string dizisi | 273 | 6,8 sn |

**`familiar` alanı LLM'den istenmiyor.** Tek başına 180 token, yani ~4,5 sn — ve gereksiz:
bir parçanın tanıdık olup olmadığı dinleme geçmişine bakılarak **sunucuda** hesaplanır.
Bedava, ve LLM'in kendi beyanından daha güvenilir.

**String dizisi biçimi elendi.** Kullanıcının kendi verisinde `"Up Song - Live at Bush
Hall"`, `"Brazil - Acoustic"`, `"Lovesong - triple j Like A Version"` gibi başlıklar var;
`" - "` ile ayırmak bunları bozar. 209 token tasarrufu bu riski karşılamıyor.

### 3.3 Karışım kuralı

İstem, profildeki parçalardan bir bölümünü seçmeye ve gerisini yeni önermeye yönlendirir.
**Kesin oran sabitlenmiyor** — ilk koşumlarda ölçülüp kalibre edilecek. Oranı şimdiden
çakmak ölçmeden kalibrasyon olurdu.

Ölçüm sunucuda: çözülen her parça, kullanıcının dinleme snapshot'larındaki
`provider_track_id` kümesine karşı işaretlenir ve oran loglanır.

### 3.4 Sıralama

Sıra LLM'in verdiği sıradır. `sequencing.py`'nin intensity eğrisi bu yolda koşmaz — eğri
`PromptIntent`'ten geliyordu. İstem LLM'den bir akış kurmasını ister.

## 4. Maliyet ve gecikme

Fiyatlar gpt-4.1-mini ($0,40/M girdi, $1,60/M çıktı). Bu fiyatlar projenin kendi doldurma
faturasıyla doğrulandı: 752k girdi + 1,13M çıktı = $2,1.

| Senaryo | Girdi | Çıktı | $/1000 istek |
|---|---|---|---|
| Bugünkü (yalnız intent) | 1.214 | 128 | $0,69 |
| **Bu tasarım** | 2.459 | 482 | **$1,76** |

Maliyet bu kararın belirleyicisi değil.

**Gecikme — tasarımın en dar yeri ve en zayıf tahmini.** 482 token / 40 token/sn = ~12,1 sn,
+ ~1 sn ek yük, + çözümleme ~2-3 sn = **~15-16 sn**. Kullanıcıya bakan tavan 15 sn.

Yani tasarım tavana **oturuyor ya da az aşıyor.** Bunu gizlemiyorum: ilk iş gerçek gecikmeyi
ölçmek, tavanı ona göre ayarlamak. Elde üç kaldıraç var, ucuzdan pahalıya: parça sayısını
30'dan 28'e indirmek (~30 token), tavanı 20-25 sn'ye çıkarmak (tek satır), asenkron akışa
geçmek (§11, kapsam dışı).

Bugünkü uçtan uca süre ölçüldü: **13,4 sn**. Yani yaklaşık başa baş — LLM çağrısı uzuyor
ama 59 Spotify aday çağrısı tamamen kalkıyor.

40 token/sn projenin kendi ölçümünden (1.172 token / 29,0 sn). Küçük çağrılarda gözlenen
31 token/sn sabit ek yükü içeriyor. **Bu bir tahmin ve ilk iş doğrulanacak.** Tutmazsa
tavanı yükseltmek tek satır; asenkron akış bu tasarımın kapsamı dışında (§11).

## 5. Çözümleme ve eksik parça

30 `(ad, sanatçı)` çifti mevcut katalog çözümleyicisinden geçer (`Semaphore(5)`). Çözülen
ilk 25 listeye girer; 5 fazlalık çözülmezliğe karşı %20 pay demektir.

Çözülen < 25 ise liste kısa çıkar ve **sessiz kalmaz**: `resolved_count` şemada zaten var,
üretim logu `istenen=30 çözülen=N kısa_kaldı=M` yazar. 2D'nin "sessizce kesilen playlist'in
teşhisi zor" dersi bunu gerektiriyor.

Aynı parçanın iki kez gelmesi (LLM tekrarı) çözümleme sonrası `provider_track_id` üzerinden
tekilleştirilir; tekilleştirme 25'e saymadan önce yapılır.

## 6. Kapak görselleri

LLM işinden bağımsız dikey dilim; tek başına da gönderilebilir.

Bugün parça/albüm kapağı hiçbir katmanda taşınmıyor — mobilin gösterdiği boş renk bu.
Sanatçı görselleri çalışıyor (`ProviderArtist.image_url`), emsal orada.

1. `normalize.to_track` zaten `album` nesnesini okuyor; `album.images` eklenir ve
   `ProviderTrack.album_image_url` gelir. `provider.py` ile `catalog.py` aynı `to_track`'i
   paylaştığı için tek yerde değişiklik.
2. `generated_playlist_items.album_image_url` (nullable, migration 0010). `duration_ms`
   emsali: eski üretimlerde `null`, geriye dönük doldurmak sağlayıcıya çıkmayı gerektirir.
3. `PlaylistItem` şeması + `types.ts`; mobil `null` durumunda bugünkü renk bloğunu korur.

Görsel seçimi: Spotify görselleri en büyükten sıralar. Liste öğesi küçük olduğu için
`to_artist`'in yaptığı gibi **en küçüğü** alınır.

**Bilinen sınır:** `albums/{id}/tracks` sadeleştirilmiş nesne döndürür ve albüm alanları
orada boş gelir, yani eski motorun `deep_cut` kaynağında kapaklar eksik kalabilir. Yeni yol
arama üzerinden çözdüğü için tam nesne alır. Eski yol geri dönüş amaçlı durduğundan kabul
edilebilir.

## 7. Mimari

| Modül | Sorumluluk |
|---|---|
| `generation/llm_playlist.py` (yeni) | İstem kurulumu, şema doğrulama, ham yanıt -> parça listesi. **Ağ yok, saf** — `describe.py` ile aynı ilke. |
| Çağrı katmanı | Mevcut `_build_client` (IPv4, retry, test transport). Zaman aşımı **ayrı sabit**. |
| Katalog çözümleyici | Mevcut, değişmiyor. |
| `pipeline.py`, `recommendation/` | Değişmiyor, bayrakla devre dışı. |

**Zaman aşımı neden ayrı sabit:** `_build_client` zaman aşımını prompt yorumlayıcısıyla
ortak tutuyordu ve betimleyici bu yüzden canlıda hiç çalışmadı (commit 4607ae9). Paylaşılan
zaman aşımı iki farklı gecikme kısıtını taşıyamaz.

## 8. Bayrak ve geri dönüş

`.env`: `PLAYLIST_ENGINE=llm|scoring`, bu dalda varsayılan `llm`.

Dal main'e alınsa bile bayrak kapatılarak eski davranışa dönülür; geri dönüş için dala
ihtiyaç kalmaz. Dal adı: `feat/llm-playlist-uretimi`.

## 9. Test

- `llm_playlist.py` saf olduğu için DB'siz: şema doğrulama, bozuk/eksik yanıt davranışı,
  istenmeyen fazla alan, tekrar eden parça, ad içinde `" - "` geçen başlık.
- Tanıdıklık işaretlemesi saf fonksiyon: çözülen parça kümesi + geçmiş kümesi -> oran.
- Çözümleme ve kısa liste davranışı sahte çözümleyiciyle.
- Kapak dilimi: `to_track` görselsiz albümde `None` döndürmeli; migration 0010 için
  `@requires_db` yuvarlak tur.
- Canlı prob `OPENAI_LIVE=1` altında, mevcut golden deseniyle.

Testler gerçek ağa çıkmamalı: 2C ve 2D'de aynı sınıf hata iki kez yaşandı
(`MUSICBRAINZ_CONTACT_EMAIL`, `_build_catalog`). Yeni yolun sahtelenmesi `conftest`'te
açıkça kurulur.

## 10. Başarı ölçütü

İlk koşumda üçü de loglanır ve tasarımdaki tahminle karşılaştırılır:

| Ölçüm | Tasarım tahmini |
|---|---|
| Uçtan uca gecikme | ~15-16 sn — **tavana oturuyor, en kırılgan tahmin** |
| Çözülmezlik oranı | < %20 (liste 25'te kalsın) |
| Tanıdık parça oranı | ölçülecek, hedef sonra konacak |

Asıl ölçüt sayısal değil: kullanıcı listeyi dinleyip "bana hitap ediyor" diyecek mi. Bu
tasarımın var oluş sebebi o.

## 11. Kapsam dışı

- Motoru veya intent yorumlayıcısını silmek
- Eski listeleri kapakla geriye dönük doldurmak
- Parça düzeyi etiketleme (§1'deki asıl kök neden — bu tasarım onu çözmüyor, atlıyor)
- Asenkron üretim akışı
- `wildcard` sıfır verimi ve etiket bolluğu artefaktı (eski motorun açık işleri, bayrak
  `scoring`'e alınırsa hâlâ orada)
