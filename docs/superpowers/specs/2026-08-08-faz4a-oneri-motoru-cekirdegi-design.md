# Faz 4A — Öneri motoru çekirdeği (tasarım)

Tarih: 2026-08-08
Durum: onaylandı (skor modeli ve Faz 4'ün ikiye bölünmesi kullanıcıyla konuşuldu)
İlgili: `docs/MVP.md §8.5-8.9`, `docs/DESIGN_NOTES.md §1`, `docs/TECH_STACK.md §5`

## 1. Amaç ve kapsam

Aday parçaları kullanıcı profiline ve prompt intent'ine göre puanlayan, çeşitlendiren
ve sıralayan **saf Python paketi**. HTTP, veritabanı ve FastAPI bilmez; girdi alır,
çıktı verir (`TECH_STACK §5.3`).

**Faz 4 neden ikiye bölündü.** Tek spec'e sığmayacak kadar büyük ve iki parçanın risk
profili farklı:

- **4A (bu belge):** saf çekirdek. Ağ yok, deterministik, fixture'larla tam test
  edilebilir. **Aday sözleşmesini bu tanımlar.**
- **4B (sonraki):** Spotify katalog okumalarıyla aday üretimi, gerçek üretim akışına
  bağlama, `stub_generator`'ın emekliye ayrılması.

Önce 4A: motor hangi aday şeklini istediğini söylemeden katalog okumalarını yazmak
spekülatif olur — 2D'de aday okumalarını bilerek ertelememizin gerekçesi buydu.

### Kapsam dışı (bilinçli)

- **Aday üretimi** — 4B. 4A'nın testleri fixture aday listeleri kullanır.
- **`user_feedback`** — Faz 5.
- **`AudioMetadataProvider`** (`TECH_STACK §5.7`) — MVP'de null implementation bile
  gerekmiyor; Spotify audio feature'ları zaten kapalı ve sıralama semantic intensity'ye
  dayanıyor. Arayüz gerçek bir sağlayıcı çıkarsa tanımlanır.
- **Yeni kütüphane** — kullanıcı kararı (2026-08-08): NumPy/pandas/scikit-learn/SciPy
  **eklenmiyor**. Hesap küçük (53 boyutlu seyrek vektörler, birkaç yüz aday); düz
  Python dict/liste yeterli ve okunaklı. `TECH_STACK §5.2`'den kasıtlı sapma.

## 2. Ölçülen gerçeklik — üç bileşen veri kaybetti

Tasarım, canlı ölçümle (2026-08-08) doğrulanmış veriye oturuyor; `DESIGN_NOTES §1`
yazıldığından beri üç varsayım geçersizleşti:

| Varsayım | Gerçek |
|---|---|
| `popularity_fit` Spotify `popularity` alanını kullanır | **Alan kaldırılmış.** `/me/top/tracks` ve `/tracks/{id}` yanıtlarında `popularity` **yok** |
| `similar_artist_proximity` Last.fm benzerlik grafiğinden gelir | Last.fm 2C'de lisans nedeniyle elendi; yerine konacak graf hiç yazılmadı |
| Aday üretimi `artists/{id}/top-tracks` ile | Uç Şubat 2026'da **karşılıksız kaldırıldı** (canlı: 403). 4B'nin sorunu; `albums` → `album tracks` yolu 200 veriyor |

**Ayrıca (4A dışı ama kayda değer):** Spotify artist nesnesinden `genres` alanını da
kaldırmış. 2C'nin confidence çapraz kontrolü (`enrichment_jobs.genres_hint`) artık hep
boş geliyor — sessizce ölü kod. ROADMAP'e not düşülecek.

**Elimizde gerçekten olan** (dev veritabanı, 2026-08-08): 69 farklı sanatçının 59'u
zenginleştirilmiş (%86 kapsam), ontology etiketleri **93 gözlenmiş (wikidata) + 178
türetilmiş (genre_priors)**, 7 snapshot ve rank ağırlıkları, ISRC'ler, süreler.

Etiketlerin üçte ikisinin **türetilmiş** olması skorlamayı doğrudan etkiliyor:
`tag_cosine` ağırlıklı olarak çıkarım üzerinden çalışıyor. Bu bir kusur değil, ölçülmüş
bir gerçek — ve `confidence` çarpanının neden gerekli olduğunun kanıtı.

## 3. Skor modeli

`popularity_fit` **kaldırıldı** (veri yok; uydurma bir vekil skoru gürültüye çevirirdi).
Payı `prompt_similarity`'ye verildi: kullanıcının açıkça yazdığı istek, kaldırılan pasif
sinyalden değerli.

```
taste_similarity   0.35
prompt_similarity  0.30      ← 0.25'ten (popularity_fit'in 0.05'i)
artist_affinity    0.15
recency_relevance  0.10
discovery_fit      0.10
```

Ağırlıklar `packages/domain-data/scoring_config.v1.json`'da; kodda sabit değil
(`DESIGN_NOTES §1.7` kalibrasyonu şart koşuyor).

### 3.1 taste_similarity (0.35)

```
taste_similarity = 0.65 * tag_cosine(user_taste_vector, track_tags)
                 + 0.35 * nearest_artist_similarity(candidate_artist, user_top_artists)
```

**`similar_artist_proximity` yerine `nearest_artist_similarity`.** İlk öneri kullanıcının
kendi dinleme verisinden bir co-occurrence grafiği kurmaktı; tasarım sırasında bunun
**dejenere** olduğu görüldü: kullanıcının top sanatçıları zaten aynı snapshot'ta
birlikte geçtiği için graf neredeyse tam bağlı, ve asıl amaç olan "listede **olmayan**
adayı sevdiklerine yakınlığından ödüllendirmek" hiç çalışmıyor — listede olmayan
sanatçının grafta kenarı yok, skor her zaman 0.

Yerine: adayın sanatçı etiket vektörü ile kullanıcının top sanatçılarının vektörleri
arasındaki **en yüksek** kosinüs. `tag_cosine`'dan anlamlı biçimde farklı — o adayı
kullanıcının *ortalamasıyla*, bu *en yakın tek sanatçısıyla* karşılaştırıyor: "sevdiğin
bir şeye çok yakın" ile "genel zevkine belli belirsiz uyuyor" ayrımını yapıyor.

Aday sanatçı kullanıcının listesindeyse bu bileşen **0 döner** (`DESIGN_NOTES §1.1`'in
çift sayım yasağı; o durum `artist_affinity`'nin işi).

### 3.2 prompt_similarity (0.30)

`intent.semantic_tags` ile `track_tags` arasında confidence ağırlıklı kosinüs.
`preferred_genres` prompt vektörüne `preferred_genre_weight` (config, varsayılan 0.5)
ile eklenir — aksi halde Faz 3'ün çıkardığı bu alan ölü kalırdı.

Parçanın etiketi yoksa `neutral_prompt_similarity` (config, 0.50). `DESIGN_NOTES §1.7`
çifte cezaya dikkat çekiyor: etiketsiz parça hem nötr alıyor hem confidence çarpanı
yiyor. Nötr değer bu yüzden config'te, sabit değil.

### 3.3 artist_affinity (0.15)

```
artist_affinity = user_profile.artist_affinity.get(candidate.artist_id, 0.0)
```

Profil kurulurken hesaplanıyor: sanatçının tüm snapshot'lardaki rank ağırlıklarının
**maksimumu** (`top_artists` rank'ı ya da `recently_played` zaman ağırlığı). Hiç
dinlenmemiş sanatçı → 0.

### 3.4 recency_relevance (0.10)

```
recency_relevance = clamp(recent_weight / (all_time_weight + EPS), 0, 1)
```

`recent_weight`: `short_term` snapshot'larındaki ağırlık. `all_time_weight`:
`long_term`. İkisi de yoksa **0.5** (nötr) — 0 vermek bilinmeyen parçayı cezalandırırdı
ve `discovery_fit` zaten o işi yapıyor.

### 3.5 discovery_fit (0.10)

```
track_novelty   = 0.0  parça kullanıcının snapshot'larındaysa
                = 0.5  parça yok ama sanatçı tanıdıksa
                = 1.0  ikisi de yok
discovery_fit   = 1 - abs(intent.discovery_ratio - track_novelty)
```

Üç kademe, `DESIGN_NOTES §1.5`'in ikili "familiarity" tanımının elimizdeki veriyle
karşılığı: parça düzeyi tanıdıklık snapshot üyeliğinden, sanatçı düzeyi ondan zayıf bir
sinyal olarak geliyor.

### 3.6 Confidence cezası ve sert filtreler

```
final    = Σ weight_i * component_i
adjusted = final * (confidence_floor + (1 - confidence_floor) * track_confidence)
```

`confidence_floor` config'te (0.70). `track_confidence`, 2C'nin sanatçı metadata
confidence'ı; etiketsiz parçada 0.

**Sert filtreler** (puanlamadan **önce**, aday listeden çıkarılır):

- `intent.excluded_artists` — normalize ad eşleşmesi (2D'nin `matching.normalize`'ı
  yeniden kullanılıyor, kopya yok)
- `intent.excluded_genres` — parçanın etiketleri arasında geçen genre

Faz 3 bu alanları çıkarıyor ve golden testte doğrulandı ("no metal please" →
`excluded_genres=[metal]`); tüketilmezse ölü kalırlar.

## 4. Sınırlar ve veri modeli

Paket: `app/services/recommendation/` — dört dosya, her biri tek sorumluluk.

| Dosya | Sorumluluk |
|---|---|
| `models.py` | `CandidateTrack`, `UserProfile`, `ScoredTrack`, `RecommendationResult` |
| `profile.py` | Snapshot'lar + sanatçı etiketleri → `UserProfile` |
| `scoring.py` | Beş bileşen, sert filtreler, confidence cezası |
| `diversity.py` | MMR seçimi + sanatçı başına parça kotası |
| `sequencing.py` | Intensity eğrisine göre dizilim + sanatçı aralığı |
| `config.py` | `scoring_config.v1.json` yükleme (`lru_cache`) |
| `engine.py` | `generate_playlist(request) -> RecommendationResult` — dört adımı birleştirir |

```python
@dataclass(frozen=True)
class CandidateTrack:
    provider_track_id: str
    name: str
    artist_id: str
    artist_name: str
    album_name: str | None
    duration_ms: int | None
    isrc: str | None
    tags: dict[str, float]      # kanonik ontology etiketi -> ağırlık
    tag_confidence: float       # 2C'nin sanatçı metadata confidence'ı; etiketsizde 0
```

**Etiketler sanatçı düzeyinde.** 2C'nin bilinçli sınırı: aynı sanatçının sakin ve sert
parçası **aynı** semantik vektörü taşıyor. Gerçek bir hassasiyet kaybı; telafisi
`artist_affinity`, `discovery_fit` ve `recency_relevance`'ın parça düzeyinde çalışması.

```python
@dataclass(frozen=True)
class UserProfile:
    taste_vector: dict[str, float]              # normalize, maks = 1
    artist_affinity: dict[str, float]           # artist_id -> [0,1]
    artist_tag_vectors: dict[str, dict[str, float]]  # nearest_artist_similarity için
    recent_artist_weight: dict[str, float]      # short_term
    all_time_artist_weight: dict[str, float]    # long_term
    known_track_ids: frozenset[str]
    known_artist_ids: frozenset[str]
    
@dataclass(frozen=True)
class ScoredTrack:
    track: CandidateTrack
    score: float                                # confidence cezası uygulanmış
    components: dict[str, float]                # beş bileşen, açıklama ve hata ayıklama için
```

`engine.generate_playlist` girdisi `RecommendationRequest(user_profile, prompt_intent,
candidates, playlist_length)`; çıktısı `RecommendationResult(tracks: list[ScoredTrack],
metadata: dict)`. `metadata` şeffaflık için: elenen aday sayısı, sert filtre sayıları,
ortalama confidence, MMR sonrası çeşitlilik ölçüsü.

## 5. Çeşitlilik ve sıralama — ayrı sorumluluklar

Yaygın hata bunları karıştırmak; ayrı tutuluyorlar:

**`diversity.py` — seçim.** MMR: her adımda `λ * score - (1-λ) * max_similarity(seçilenler)`
en yükseği seçilir. `mmr_lambda` config'te (0.72). Benzerlik, etiket vektörleri
arasındaki kosinüs. Sert kısıt: `max_tracks_per_artist` (2) — kotası dolan sanatçının
kalan parçaları elenir.

**`sequencing.py` — dizilim.** Seçilen küme `intent.intensity_curve`'e göre sıralanır:

1. Her parçanın intensity'si `intensity_map.v1.json`'dan (etiketlerinin ağırlıklı
   ortalaması; haritada olmayan etiket atlanır, hiçbiri yoksa `default_intensity` 0.5).
2. Pozisyon `i` için hedef intensity, eğri şeklinden hesaplanır:
   - `flat` → `start`
   - `gradual_rise` / `gradual_fall` → `start`→`end` doğrusal
   - `peak_middle` → ortada `max(start,end)`'e çıkıp geri iner
   - `wave` → `start`→`end` doğrusalının üstüne bir tam sinüs dönemi
3. Her pozisyona, hedefe en yakın intensity'ye sahip **kullanılmamış** parça atanır;
   `min_artist_gap` (4) ihlal edilecekse o parça atlanır. Hiçbir aday kalmazsa kısıt
   gevşetilir (parça düşürmek sıralama kusurundan kötü) ve `metadata`'ya yazılır.

## 6. Hata durumları ve sınır koşulları

Motor **istisna fırlatmaz**; her durumda bir sonuç döner (`MVP §8.10` duruşu):

| Durum | Davranış |
|---|---|
| Aday listesi boş | Boş `tracks`, `metadata.reason = "no_candidates"` |
| Sert filtreler her adayı eledi | Boş `tracks`, `metadata.reason = "all_filtered"` |
| Aday sayısı < `playlist_length` | Eldeki kadarını döndürür, `metadata.short_by` |
| Hiçbir adayın etiketi yok | Skorlar nötr + confidence tabanı; yine sıralanır |
| `intent.source == "fallback"` | `semantic_tags` boş → `prompt_similarity` nötr; diğer dört bileşen normal çalışır |
| Tüm skorlar eşit | `provider_track_id`'ye göre deterministik sıra |

## 7. Test stratejisi

`TECH_STACK §5.8`'in on senaryosu, hepsi fixture'larla ve **deterministik**:

| Katman | Kapsam |
|---|---|
| `profile.py` | Rank ağırlıkları, taste vektörü normalizasyonu, `short_term`/`long_term` ayrımı, etiketsiz sanatçının atlanması |
| `scoring.py` | Beş bileşenin her biri izole; çift sayım yasağı (listedeki sanatçıda `nearest_artist_similarity=0`); sert filtreler; confidence cezası; nötr yollar |
| `diversity.py` | MMR aynı sanatçıyı kotadan fazla seçmiyor; λ=1'de saf skor sırası; λ=0'da maksimum çeşitlilik |
| `sequencing.py` | Beş eğri şeklinin her biri; `min_artist_gap` uygulanıyor; gevşetme yolu ve `metadata` kaydı |
| `engine.py` | Boş aday, yetersiz aday, tümü filtrelenmiş, tümü etiketsiz, `fallback` intent, determinizm (aynı girdi → aynı çıktı, iki koşum) |

**Golden dataset testi** (`TECH_STACK §5.8`): elle kurulmuş 20 adaylık bir fixture ve
üç prompt intent'i (sakin/sert/keşif) için beklenen ilk-5 parça kimlikleri. Skor
modelinde kasıtsız bir kayma olursa bu test yakalar; ağırlık değişikliği bilinçliyse
beklenen liste güncellenir.

## 8. Riskler ve açık noktalar

- **Etiketlerin %66'sı türetilmiş.** `tag_cosine` ağırlıklı olarak çıkarım üzerinden
  çalışıyor. Ölçüldü, gizlenmiyor; `confidence` çarpanı bunu kısmen dengeliyor ama
  kalibrasyon Faz 6'ya ait.
- **Sanatçı düzeyi etiketler** parça içi çeşitliliği görünmez kılıyor (2C'nin sınırı).
  MMR aynı sanatçının iki parçasını "birbirine çok benzer" görüp ikincisini eleyebilir —
  `max_tracks_per_artist` zaten 2, yani pratikte etkisi sınırlı.
- **`nearest_artist_similarity` yeni bir fikir**, `DESIGN_NOTES`'ta yok. Gerekçesi §3.1'de;
  golden dataset testinde davranışı sabitleniyor. Faz 6 kalibrasyonunda 0.65/0.35
  bölüşümü ölçülmeli.
- **`intensity_map.v1.json` ontology'nin yalnızca 28/53 etiketini kapsıyor** (ölçüldü,
  2026-08-08; haritada ontology dışı etiket yok — o yönde tutarlı). Kapsanmayanlar
  arasında `dark`, `dream_pop`, `art_rock`, `blues`, `country`, `classical` ve tüm
  `context` etiketleri var. Bunlar `default_intensity` (0.5) alıyor, yani sıralamada
  nötr kalıyorlar — zararsız ama `dark` gibi güçlü bir mood etiketinin nötr sayılması
  sıralama kalitesini düşürebilir. Haritanın genişletilmesi 4A'nın kapsamında **değil**
  (ölçmeden etiket ağırlığı uydurmak, kalibre edilmemiş sabit eklemek olurdu); golden
  dataset testinde etkisi görülürse Faz 6 kalibrasyonunda ele alınır.
- **4B'ye devreden sözleşme:** `CandidateTrack` alanlarının hepsi 4B tarafından
  doldurulabilmeli. `tags` ve `tag_confidence` 2C'nin `artist_metadata`'sından,
  gerisi Spotify katalog okumalarından gelecek.
