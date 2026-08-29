# Öneri Motoru — Skorlama Yolu (canlı DEĞİL)

> ⚠️ **Bu belge canlı motoru anlatmıyor.** Anlattığı skorlama motoru
> (`services/recommendation/`, intent + etiket + skor) kodda duruyor ama
> `PLAYLIST_ENGINE` varsayılanı `llm_v2` olduğu için üretimde koşmuyor.
>
> Canlı yol için: [`ONERI_MOTORU_LLM_V2.md`](./ONERI_MOTORU_LLM_V2.md)
>
> Belge 2026-08-22'de donduruldu ve tarihsel kayıt olarak duruyor: buradaki
> ölçümler ve süpürme olayı hâlâ geçerli birer kayıt, ama "motor bugün nasıl
> çalışıyor" başlığı artık geçerli değil.

> Yaşayan belge. Motorun **bugün ne yaptığını**, hangi ölçümlere dayandığını ve
> neyin beklediğini tek yerde tutar. Tasarım gerekçeleri spec'lerde, adım adım
> uygulama planlarda; burası ikisinin arasındaki "şu an neredeyiz" katmanı.
>
> Son güncelleme: 2026-08-22 (süpürme olayı sonrası)

## 1. Bir bakışta

| | |
|---|---|
| V2 migrasyonu | Aşama 1-6 tamamlandı, main'de |
| LLM sanatçı betimlemesi | Doldurma 2026-08-22 06:05'te bitti; aynı gün süpürme sildi, **onarıldı** (§4.2) — farklı vektör **3.895** |
| Test paketi | 739 geçiyor, 63 atlanıyor (`@requires_db` ve canlı problar) |
| Tip denetimi | `uv run pyright` → 0 hata |
| Bekleyen en büyük iş | Etiket bolluğu artefaktı (§5) — doldurma bunu çözmüyor |

**İlgili belgeler**
- `docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md` — V2 tasarımı
- `docs/superpowers/specs/2026-08-16-llm-sanatci-betimlemesi-design.md` — betimleme tasarımı
- `docs/superpowers/plans/2026-08-16-recengine-v2-asama{1..6}.md` — aşama planları
- `docs/superpowers/plans/2026-08-16-llm-sanatci-betimlemesi.md` — betimleme planı
- `docs/ROADMAP.md` → "Kalibrasyon listesi" — Faz 6'ya bırakılan ayarlar

## 2. Motor bugün nasıl çalışıyor

### 2.1 İstek anlama (LLM intent)

- **Genre yalnızca explicit.** Kullanıcı bir genre adı yazmadıysa `preferred_genres`
  boş kalır. Ne mood/enerjiden ne de referans sanatçıdan genre çıkarılır — ikincisi
  canlı golden koşusunda yakalandı: "bcnr sunglasses" isteğinde model
  `[alternative, indie_rock]` uydurmuştu.
- **Explicit / inferred ayrımı.** Modelin eklediği çağrışımlar parse anında 0.35 ile
  iskontolanır; `PromptIntent.semantic_tags` düz `dict[str, float]` kalır.
- **Negative semantics.** "ama dramatik olmasın" ifade edilebilir; ceza
  `prompt_fit`'ten düşer (sert filtre değil) ve en güçlü negatif ağırlıkla ölçeklenir.
- Ölü alanlar (`familiarity_ratio`, `contexts`) kaldırıldı; eski DB kayıtları
  `extra='ignore'` ile parse olmaya devam eder.

### 2.2 Aday havuzu

`discovery_ratio` artık yalnızca sıralama sinyali değil, **havuzun kompozisyonunu**
belirler. Saf bir bütçe hesaplayıcı (`generation/budget.py::source_budget`) 59 Spotify
çağrısını altı kaynağa dağıtır:

| Kaynak | Ne getirir |
|---|---|
| `user_artist_deep_cut` | Kullanıcının sanatçılarının albüm parçaları |
| `user_saved` | Kayıtlı şarkılar |
| `reference_artist` | Prompt'ta adı geçen sanatçının kataloğu (her rejimde rezervli, max 2 sanatçı) |
| `reference_neighbor` | Referansa en yakın cache sanatçıları |
| `taste_neighbor` | Zevk vektörüne en yakın cache sanatçıları |
| `wildcard` | Prompt süzgecinden geçmiş ama zevke **en uzak** sanatçılar |

Paylar `candidate_config.v1.json`'daki üç anchor arasında parçalı-doğrusal
interpolasyonla hesaplanır (d=0: deep .60/komşu .30/wildcard .10; d=0.5:
.35/.40/.25; d=1: .10/.45/.45). Her aday `source_type` etiketi taşır.

### 2.3 Skorlama

Dört bileşen (`recommendation/scoring.py`):

```
relevance = taste_fit + prompt_fit + novelty_fit  (+ reference_fit varsa)
score     = max(0, relevance − uncertainty_penalty)
```

- **Ağırlıklar prompt gücüyle sürekli kayar** (sert eşik yok): taban
  `taste .45 / prompt .40 / novelty .15`, güçlü uç `.25 / .60 / .15`; aradaki her
  değer doğrusal karışım.
- **`reference_fit` bağımsız** (pay 0.20, kalan bileşenler `(1−pay)` ile ölçeklenir).
  Referans vektörü prompt'a **karışmaz** — "X gibi ama daha sakin" iki ayrı eksende
  ifade edilebilsin diye.
- **`artist_affinity` ve `recency` skorda YOK.** Affinity aday üretimini yönetmeye
  devam ediyor; recency ileride current-taste kavramına taşınacak.
- **Belirsizlik cezası additif**: `0.10 × (1 − tag_confidence)`, skordan çıkarılır ve
  breakdown'da görünür.
- **`novelty_fit` kaynak-farkındalıklı**: bilinen parça 0.0 → bilinen sanatçı 0.3 →
  kaynak (`saved` 0.0, `deep_cut`/`reference_artist` 0.3, komşular 0.55,
  `wildcard` 0.9) → etiketsiz kaynak 1.0.

### 2.4 Seçim ve sıralama

- **Kompozit MMR fazlalığı**: `0.65 × etiket benzerliği + 0.35 × aynı sanatçı`.
- **Kotalar**: sanatçı başına 2, albüm başına 1 (kimlik `(artist_id, album_name)`,
  `None` muaf).
- **Kaynak tavanı**: tek `source_type` listenin `ceil(N × 0.6)`'sını aşamaz;
  havuz tek kaynaklıysa tavan gevşetilir (liste kısalmaz) ve `source_cap_relaxed`
  sayılır. `"unknown"` muaf.
- **Kapsama takası**: eksik kalan nitelik en fazla 3 takasla kapatılır. Bir takas
  ancak hedef etiketi artırıyor, skor kaybı ≤ 0.05, kotalar ve kaynak tavanı
  korunuyor **ve toplam kapsama kötüleşmiyorsa** kabul edilir.
- Sıralama (intensity eğrisi) seçimden ayrı; takas sıralama öncesi çalışır.

### 2.5 Gözlemlenebilirlik

Üretim logu şu alanları taşır: `allocations`, `final_source_distribution`,
`coverage_swaps`, `coverage_deficit_before/after`, `artist_quota_skipped`,
`album_quota_skipped`, `source_cap_relaxed`, `tagged_candidate_ratio`,
`average_confidence`, `short_by`, `budget_exhausted`, `quota_exhausted`.

## 3. Ölçümler (2026-08-16 canlı koşumu)

Bu sayılar tahmin değil, gerçek veriden alındı.

### 3.1 Cache çözünürlüğü — motorun asıl darboğazı

| Ölçüm | Değer |
|---|---|
| Sanatçı | 22.354 |
| **Farklı vektör** | **1.155** (vektör başına 19,4) |
| Hiç etiketi olmayan | ~%23 |
| Ayırt edici etiketi < 3 olan | 20.731 (%92,7) |

Ayırt edici etiket sayısı dağılımı: 0 → 5.118, 1 → 13.087, 2 → 2.526, 3 → 974,
4 → 397, 5+ → 252.

**Sonuç:** Snail Mail, Slow Pulp, boygenius, Greenskeepers, Delta Sleep,
Mecca Normal ve daha fazlası **birebir aynı vektöre** sahipti:
`['indie_rock', 'driving', 'melancholic']`. Sebep `genre_priors.v1.json`:
`"indie_rock": {"driving": 0.5, "melancholic": 0.3}` — mood etiketleri sanatçıdan
değil **türden** türetiliyor. Motor bu sanatçıları ayırt edemiyordu; kullanıcının
"alakasız şarkılar geliyor" şikâyetinin kök nedeni buydu.

Yanlışlanan hipotez (kayda geçsin): "katalog genre konuşuyor, prompt mood konuşuyor"
sanılmıştı — ölçüldü, yanlış. Etiketlerin %35'i mood ve sanatçıların %67'sinde en az
bir mood etiketi var. Sorun kelime dağarcığı değil, **çözünürlük**.

### 3.2 Bir üretimin anatomisi

`clairo sis hissiyatlı şarkılar` isteğinde (467 aday, 59/59 çağrı, hata yok):

| Kaynak | Toplanan | Listeye giren |
|---|---|---|
| `deep_cut` | 105 | **0** |
| `wildcard` | 139 | **0** |
| `reference_neighbor` | 88 | 11 |
| `taste_neighbor` | 98 | 9 |
| `user_saved` | 41 | 3 |
| `reference_artist` | 34 | 2 |

**Havuzun %52'si listeye hiç girmedi.** `wildcard` tanımı gereği zevke en uzak
sanatçıları seçiyor, sonra `taste_fit` onları eliyor — kendi kendini yiyen bir kaynak.
Kapsama takası tavanına dayandı (3 takas) ama eksiklik yalnızca 0.714 → 0.677'ye indi.

Bu iki bulgu henüz **düzeltilmedi** (bkz. §5).

## 4. LLM betimleme doldurması — tamamlandı (2026-08-22)

Mekanizma main'de; dev ortamında koşuldu ve **bitti** (sonuçlar §4.1). Açılırken
gereken adımlar:

1. Prod veritabanına `alembic upgrade head` (migration 0008)
2. `.env`: `LLM_DESCRIBE_ENABLED=true`
3. **Kontrol et:** `MUSICBRAINZ_CONTACT_EMAIL` boşsa işçi hiç kurulmaz ve verdiği
   uyarı betimlemeden söz etmez — sessizce hiçbir şey olmaz. `METADATA_WORKER_ENABLED`
   ve `DATABASE_URL` de gerekli.

Hedef 20.731 sanatçı, 20'lik gruplar, günlük 2.000 tavanı → ~11 gün, ~$2-3.

**İlk koşu (2026-08-20) — bir hata bulup düzeltti.** Migration 0008 dev'de zaten
uygulanmıştı, ama bayrak açıldığında her tur `hedef=20 yanıt=0 yazılan=0` döndü:
`ReadTimeout` (15,2 sn). `_build_client` zaman aşımını prompt yorumlayıcısıyla
ORTAK tutuyordu ve 15 sn tavanı kullanıcı senkron beklediği için konmuştu; 20'lik
grup ise ölçümde **29,0 sn** sürüyor (956 prompt + 1172 completion token, darboğaz
completion üretimi). Canlı prob bunu kaçırmıştı — 4 sanatçıyla koşuyor. Düzeltme
`DESCRIBE_TIMEOUT_SECONDS = 120` (commit 4607ae9). Sonrasında tur
`hedef=20 yanıt=19 yazılan=11` verdi; etiketler artık türden değil sanatçıdan
geliyor (Thulcandra `dark/aggressive`, Laura Gibson `intimate/calm`, DJ Food
`calm/dreamy`). Verim ~%57: kalanı `low`/`unknown` bilinirlikle damgalanıp negatif
cache'e giriyor, bir daha sorulmuyor.

Dikkat: boşta kalma zinciri **önce süpürmeyi** deniyor, betimleme ancak süpürme iş
bulamazsa çalışıyor. Süpürme turu 2026-08-15'te kapandı ve aralık 7 gün, yani
2026-08-22'den itibaren ikisi boşta kalma yuvası için yarışıyor — doldurmanın son
koşusu boyunca süpürme bu yüzden geçici olarak kapatıldı, bitince geri açıldı.

**Korumalar:** bilinirlik eşiği (model bilmiyorsa `low`/`unknown` der, etiket
yazılmaz, negatif cache'e girer ve bir daha sorulmaz); boş-etiket koruması (kötü
cevap iyi vektörü ezemez); günlük tavan; verimsiz-tur devre kesicisi (3 ardışık
sonuçsuz tur → 900 sn soğuma — günlük tavan *damga* saydığı için yanıtsız turlar
tavana yazılmıyordu, bu boşluğu kapatıyor).

**Başarı ölçütü:** doldurma sonrası `apps/api/scripts/measure_resolution.py` tekrar
koşulur. Hedef: farklı vektör sayısı 1.155'ten en az 3 katına çıksın; Snail Mail ile
Greenskeepers'ın kosinüsü 1.0 olmaktan çıksın (canlı prob bunu şimdiden doğruladı:
Snail Mail `familiarity=high`, kosinüs 0.0).

### 4.1 Sonuç (2026-08-22) — ölçüt tutturuldu

Koşu iki parçada yapıldı: 2026-08-20 18:59-21:45 arası (internet kesintisiyle 5.344
damgada öldü) ve 2026-08-22 00:52-06:05 arası (kalan 14.001 hedef, 779 tur).

| Ölçüm | Doldurma öncesi (08-16) | Sonrası (08-22) |
|---|---|---|
| Sanatçı | 22.354 | 22.362 |
| **Farklı vektör** | **1.155** | **3.890** (3,37 kat — hedef ≥3.465) |
| Vektör başına | 19,4 | 5,7 |
| Hiç etiketi olmayan | %23 → %20,2 (ara) | **%12,3** (2.755) |
| En az 1 LLM etiketi taşıyan | 0 | 10.653 (%47,6) |

Toplam 20.738 sanatçı damgalandı; bunların yarısına yakını etiket aldı, kalanı
`low`/`unknown` bilinirlikle negatif cache'e girdi (tasarım gereği — bir daha
sorulmuyor). İkinci parçanın maliyeti ~752k girdi + ~1,13M çıktı token ≈ **$2,1**
(gpt-4.1-mini); iki parça toplamı ~$2,8, öngörülen $2-3 bandında. Tek arıza: bir
turda `ReadTimeout` (120,1 sn), sonraki turda kendiliğinden toparlandı.

**Çözülmeyen:** en kalabalık vektörler hâlâ tür-türevi kümeler
(`['energetic','pop','uplifting']` 1.589 sanatçı, `['driving','energetic','rock']`
795). Doldurma çözünürlüğü açtı ama §5'teki **etiket bolluğu artefaktını
çözmüyor** — o hâlâ açık ve motorun en büyük işi.

### 4.2 Süpürme doldurmayı sildi — 2026-08-22, bulundu ve kapatıldı

Doldurmanın kazanımı **13 saat yaşadı.** Wikidata süpürmesinin haftalık turu aynı gün
19:05'te koştu ve `tags_json`'ı tür türevi vektörle yeniden yazdı.

| Ölçüm | Doldurma sonrası (06:05) | Süpürme sonrası (19:19) | Onarım sonrası |
|---|---|---|---|
| Farklı vektör | 3.890 | **1.249** | **3.895** |
| LLM etiketi taşıyan | 10.653 (%47,6) | **114 (%0,5)** | 10.653 (%47,5) |
| Etiketsiz | %12,3 | %22,7 | %12,3 |

1.249, doldurma *öncesindeki* 1.155'in yanı başı — kazanım tamamen gitmişti.

**Kök neden.** `SqlArtistMetadataRepository.save_metadata_bulk` çakışmada
`tags_json = excluded.tags_json` yazıyordu; süpürmenin verdiği vektör ise yalnızca
`map_genres(row.genres)`'ten geliyor, LLM'den haberi yok. Aynı satıra iki yazar
dokunuyor ve `tags_json` tek alan olduğu için son yazan kazanıyordu. Tekil
`save_metadata` de aynı hatayı taşıyordu (JIT/zenginleştirme yolu).

**Nasıl yakalandı.** Kullanıcı 19:32'de canlı bir üretim denedi. 25 parçalık listenin
**12'si bayt bayt aynı skorda** (0.4051) ve 13-25 arası tüm kuyruk o bloktu — yani
listenin yarısının sırası keyfiydi. Aynı isimler §5'te 08-20'de not düşülen kümeydi.

**Neden onarım LLM'siz mümkün oldu.** `llm_descriptors_json`, `llm_familiarity` ve
`llm_attempted_at` `set_` listesinde değildi; süpürme onlara dokunmadı. Ham yanıtlar
satırda durduğu için etiketler yerelde yeniden türetildi — sıfır maliyet, yeni çağrı yok.

**Düzeltme.** `describe.py::merge_stored_llm_tags` — yazma anında saklanan ham
betimlemeyi yeniden uygular. Kritik ayrıntı: ham yanıt bilinirlik faktörü uygulanmamış
haldedir, bu yüzden yeniden üretim `to_artist_descriptions`'tan geçmek zorunda; aksi
halde `low`/`unknown` bilinirlikteki öneriler yazılır ve uydurmaya karşı koruma delinir.
Bu tam olarak ilk kuru koşumda yapılan hataydı (4.358 çıkmıştı — %12 şişkin), nöbet
testi bu yüzden var.

**Onarım betiği.** `apps/api/scripts/repair_llm_tags.py` (kuru koşum varsayılan,
`--apply` ile yazar). 10.539 satır güncellendi.

**Ders — aynı satıra iki yazar, tek alan.** Süpürme ile betimleyici birbirlerinden
habersiz aynı kolona yazıyordu. Belgede 08-22'deki çakışma **zamanlama** sorunu olarak
not edilmişti ("ikisi boşta kalma yuvası için yarışıyor"); gerçek risk zamanlama değil
**veri sahipliğiydi**. Yeni bir yazar eklenirken sorulacak soru: bu alanın başka yazarı
var mı, varsa birleştirme nerede yaşıyor?

## 5. Açık işler

**Motor tarafı (düzeltilmedi, ölçüldü):**
- `wildcard` sıfır verim veriyor — 139 aday, ~14 çağrı, listeye 0 parça. Ya
  `novelty_fit` ağırlığı yetersiz ya da bu kaynak `discovery_ratio=0.5`'te
  fonlanmamalı. **2026-08-22 koşumunda aynen tekrarlandı**: 109 aday → 0 parça
  (`discovery_ratio` 0.3). `deep_cut` 168 aday → 2 parça. Yani bu iki bulgu
  çözünürlükten bağımsız, ayrı bir iş.
- `deep_cut` de sıfır verdi (105 aday) — sebebi ayrıca incelenmeli.
- Kapsama takası tavanına dayanıp eksikliği %5 kapatabildi; takas sayısı ya da
  aday seçimi yeniden değerlendirilmeli.
- **Etiket bolluğu artefaktı** (2026-08-20, taze hesapla canlı koşum): boru hattı
  Wikidata'da çok genre'si olan sanatçıyı yapısal olarak ödüllendiriyor. `LP`'nin 4
  Wikidata genre'sinden `genre_priors` 7 mood türetiyor (11 etiketli vektör), bu da
  geniş vektör = **her prompt'a makul benzerlik** demek. "taze bir stil" gibi anlamca
  boş bir prompt'ta (`semantic_tags`: alternative .245 / energetic .175 /
  indie_rock .175, `discovery_ratio` 0.7) LP listeye iki kez girdi — zevk eşleşmesi
  değil, etiket sayısı yüzünden. `energetic` etiketi olan az sayıda sanatçıdan biri
  olması da `rock`'tan türemesinden. Olası karşılık: vektör normalizasyonu ya da
  etiket sayısına göre ağırlık düşürmesi. **LLM betimleme doldurması bunu çözmez** —
  LP'nin Wikidata genre'leri yerinde kalır.
- Aynı koşumda çözünürlük çöküşü canlı olarak da doğrulandı: 25 parçalık listede
  yalnızca 7 farklı skor; `Mecca Normal / The Soft Boys / Farewell Dear Ghost /
  Kapelle Petra / Astrosoniq / Greenskeepers` altısı bayt bayt aynı vektöre
  (`indie_rock:1.0, driving:0.30, melancholic:0.18`) ve aynı skora (0.663) sahip —
  listeye hangisinin girdiği fiilen keyfi. `Heavy Lungs / Starsailor /
  Rosario Bléfari` üçlüsü de aynı (0.820).

**Doğrulama:**
- Taze hesapla uçtan uca canlı A/B — **hâlâ bekliyor.** 2026-08-22 19:32'de bir koşum
  yapıldı ama A/B olarak geçersiz: o an cache süpürme tarafından silinmiş haldeydi
  (§4.2). Koşum boşa gitmedi, hatayı o yakaladı. Onarım sonrası tekrarlanmalı.
- ~~Wikidata süpürmesinin gözetimli ilk koşusu~~ — **kapandı**: `wikidata_sweep_state`
  2026-08-15 15:37'de turu tamamlamış, 22.663 satır upsert edilmiş
  (`current_slice=None`). Aralık 7 gün olduğu için sıradaki tur 2026-08-22'de.
- Deploy öncesi `OPENAI_LIVE=1` golden koşusu — LLM sözleşmesi değişti

**Faz 6 kalibrasyonu** (ROADMAP'teki listeye ek):
- `uncertainty.max_penalty = 0.10` **sıfır marjda**: 0.09 golden değişmezini kırıyor,
  0.10 tam sınırda geçiyor. `mmr_pool_factor` gibi bir ayar oynarsa golden kırılır.
- Novelty merdiveni değerleri, ağırlık setleri (renormalize edilip yuvarlandı; tam
  değerler `scoring_config.v1.json` changelog'unda), `coverage.min_deficit 0.15`,
  `max_relevance_drop 0.05`, `diversity.max_source_share 0.6`
- `metadata.neutral_prompt_similarity` anahtar adı eski kökte (`_similarity`)

**Ertelenen (veri yok):**
- Parça düzeyi semantik veri — coverage ölçümü ve novelty'nin ince kademeleri buna
  bağlı; `Artist/TrackSemanticProfile` model sınıfları ve feature-level confidence de
  bu gelene kadar bekliyor
- `COLLABORATOR` / `ERA_NEIGHBOR` / `USER_GRAPH` aday kaynakları
- Taste cluster alt sistemi (spec §14) ve ona bağlı cluster-diversity kuralı

## 6. Süreç notları

- **Paylaşılan zaman aşımı iki farklı gecikme kısıtını taşıyamaz.** `_build_client`
  "IPv4/timeout/test-transport iki sınıfta ayrışmasın" gerekçesiyle zaman aşımını da
  ortak tutuyordu. Ama prompt yorumlayıcısında kullanıcı senkron bekliyor (15 sn sert
  tavan doğru), betimleyici ise arka planda grup işliyor — kısıtlar zıt. Paylaşım
  doğru olan şey (IPv4, retry, test transport) ile yanlış olan şeyi (zaman aşımı) aynı
  fonksiyonda birleştirmişti ve özellik canlıda hiç çalışmadı.
- **Canlı probun grup büyüklüğü gerçeği yansıtmalı.** `test_llm_describe_live.py`
  4 sanatçıyla koşuyor, üretim 20 ile. Prob "ayrışma oluyor mu" sorusunu doğru
  cevaplıyordu ama gecikme sorusunu hiç sormamış oldu; zaman aşımı hatası bu boşluktan
  geçti. Prob bir gün 20'lik grupla da koşulmalı.
- **Tip denetimi `uv run pyright` ile yapılır.** `.venv\Scripts\python.exe -m pyright`
  venv'i çözemiyor ve ~141 hayalet hata üretiyor; bir oturum boyunca bu "baseline"
  sanıldı. Doğru komut sıfır hata veriyor.
- **Uygulama logları 2026-08-16'ya kadar hiçbir yere yazılmıyordu.** Projede logging
  yapılandırması yoktu; uvicorn yalnızca kendi logger'larını kuruyor, kök logger
  handler'sız kalıyordu. Yani Aşama 3-6 boyunca eklenen tüm teşhis çıktısı ölüydü.
  `app/main.py::_configure_logging` bunu düzeltti.
- **`@requires_db` testleri bu makinede atlanıyor** (`TEST_DATABASE_URL` yok) ama
  CI'da koşuyor. Mevcut fixture `alembic downgrade base` çalıştırdığı için paylaşılan
  dev veritabanına **yönlendirilmemeli** — 22 bin satırı yok eder.
