# Undertone — Recommendation Engine V2

## 1. Amaç

Bu doküman, Undertone'un mevcut recommendation engine'ini tamamen yeniden yazmadan daha doğru, daha açıklanabilir ve daha dengeli hale getirmek için önerilen V2 tasarımını tanımlar.

V2'nin temel amacı:

- Artist-level metadata ile track-level metadata arasındaki farkı açıkça modellemek
- Aynı semantic sinyalin candidate generation ve ranking'de tekrar tekrar ödüllendirilmesini önlemek
- Prompt, taste, reference artist ve discovery kavramlarını birbirinden ayırmak
- Discovery oranını sadece final score içinde değil, aday havuzunun nasıl üretileceğini belirleyen bir politika haline getirmek
- Metadata eksikliğini "kötü aday" olarak değil, "belirsizlik" olarak modellemek
- Playlist'i sadece tek tek şarkı skorlarıyla değil, playlist-level coverage ile optimize etmek
- Mevcut Spotify/Wikidata/MusicBrainz mimarisini koruyarak kademeli geçiş yapmak

## 2. Mevcut V1'in Ana Problemleri

### 2.1 Track skorlaması gerçekte artist skorlamasına fazla yakın

Şu anda `prompt_similarity`, `taste_similarity` ve benzer sanatçı üretiminin büyük bölümü aynı artist semantic vector'ünden türetiliyor.

Bu nedenle aynı sanatçının farklı hissiyattaki parçaları yeterince ayrışamıyor.

V2'de şu ayrım zorunlu olacaktır:

```text
ArtistSemanticProfile
TrackSemanticProfile
```

Track-level bilgi yoksa sistem bunu bilinmeyen olarak tutacaktır.

### 2.2 Mood → genre inference fazla agresif

LLM'nin `aggressive → punk/metal`, `sad → indie folk`, `dreamy → dream pop` gibi doğrudan genre çıkarması kaldırılacaktır.

Mood ve genre ayrı eksenlerdir.

> **Kod gerçeği (2026-08-16):** Bu çıkarım 2026-08-15'te bilinçli eklendi (`llm/schema.py` sistem prompt'u) çünkü genre araması aday havuzunu prompt'a bağlayan tek kaldıraçtı. Genre araması sonradan kaldırıldı (commit 98103b9) ve problem benzer-sanatçı tohumları + JIT etiketleme ile çözüldü — çıkarımın asıl gerekçesi ortadan kalktı. Ancak çıkarılan genre'lar hâlâ iki yerde tüketiliyor: `scoring.py`'de prompt vektörüne 0.5 ağırlıkla enjeksiyon ve `pipeline.py`'de tohum filtre etiketleri. Kaldırma, golden testlere "iki zıt prompt aynı listeyi üretmemeli" regresyon senaryosu eklenmeden yapılmamalıdır.

Kullanıcı açıkça genre belirtmediyse:

```json
{
  "preferred_genres": []
}
```

kalmalıdır.

### 2.3 Prompt, taste ve reference artist fazla erken birleşiyor

Reference artist semantic vector'ü prompt vector'e karıştırılmayacaktır.

Örneğin:

```text
"BCNR gibi ama daha sakin"
```

şu iki bağımsız koşula ayrılır:

```text
reference_fit → BCNR proximity
prompt_fit    → calm/intimate proximity
```

> **Kod gerçeği:** Merge bugün `pipeline.py`'de `merged[tag] = max(mevcut, weight × 0.8)` olarak yapılıyor. Fark edilmemiş bir yan etkisi var: cache'te 0.9 ağırlıklı bir referans etiketi (0.9 × 0.8 = 0.72) `strong_intent_min_weight = 0.7` eşiğini aşıp, kullanıcı zayıf bir prompt yazmış olsa bile strong-intent ağırlık setini tetikleyebiliyor. Bu nedenle reference_fit ayrımı migration sırasında öne alınmıştır (bkz. §29, §34).

### 2.4 Candidate generation ve ranking aynı sinyalleri tekrar kullanıyor

Wikidata genre tabanlı semantic vector'ün taste profile, candidate similarity ve prompt similarity aşamalarında tekrar kullanılması feedback loop yaratıyor.

V2'de candidate generation farklı kaynaklardan aday üretmeli ve ranking bu adayları bağımsız skorlamalıdır.

### 2.5 Discovery yalnızca ranking feature olmamalı

`discovery_ratio`, öncelikle candidate generation budget'ını belirleyecektir.

---

## 3. V2 Temel Mimari

```text
Spotify history
      ↓
User Core Taste
User Current Taste
      ↓
Seed Selection
      ↓
Candidate Generation
      ↓
Track Metadata / Eligibility
      ↓
Independent Scoring
      ↓
Uncertainty Penalty
      ↓
MMR
      ↓
Playlist-Level Coverage Optimization
      ↓
Sequencing
      ↓
Spotify Playlist
```

Prompt akışı:

```text
User Prompt
    ↓
LLM Intent Parser
    ↓
Explicit Semantics
Inferred Semantics
Negative Semantics
Reference Artists
Discovery Policy
Intensity / Trajectory
```

---

## 4. Prompt Intent V2

### 4.1 Explicit ve inferred semantic ayrımı

Örnek:

```json
{
  "semantic_tags": [
    {
      "tag": "melancholic",
      "weight": 0.9,
      "source": "explicit"
    },
    {
      "tag": "atmospheric",
      "weight": 0.35,
      "source": "inferred"
    }
  ]
}
```

Scoring:

```text
explicit semantic weight × 1.00
inferred semantic weight × 0.35
```

Başlangıç katsayısı:

```text
INFERRED_SEMANTIC_MULTIPLIER = 0.35
```

### 4.2 Genre yalnızca explicit

Kural:

```text
Kullanıcı genre söylediyse:
    preferred_genres doldur

Kullanıcı genre söylemediyse:
    preferred_genres boş bırak
```

Reference artist genre bilgisi `reference_fit` içinde kullanılabilir; `preferred_genres` içine otomatik yazılmaz.

### 4.3 Positive ve negative semantic intent

Örnek:

```text
"Melankolik ama dramatik olmasın."
```

Intent:

```json
{
  "positive_semantics": {
    "melancholic": 0.8
  },
  "negative_semantics": {
    "dramatic": 0.7
  }
}
```

Semantic fit:

```text
semantic_fit =
    positive_similarity
  - negative_similarity × negative_strength
```

### 4.4 Hard exclusion ve soft negative ayrımı

Hard exclusion:

```text
excluded_artists
excluded_genres
excluded_tracks
explicit_content_filter
```

Soft negatives:

```text
too_dramatic
too_aggressive
too_mainstream
too_sleepy
too_polished
```

### 4.5 Ölü alanların temizliği

`familiarity_ratio` ve `contexts` bugün parse ediliyor ama motorda hiç tüketilmiyor. V2 intent şeması:

- `familiarity_ratio` atılır — `discovery_ratio`'nun tersi, gereksiz kopya
- `contexts` ya bir skor bileşenine bağlanır ya da şemadan çıkarılır

---

## 5. Prompt Strength

Sert `>= 0.7` threshold kaldırılacaktır.

```text
prompt_strength =
    max(explicit semantic weights)
```

Başlangıç:

```text
prompt_weight =
    0.30 + 0.20 × prompt_strength

taste_weight =
    0.40 - 0.20 × prompt_strength
```

Weak prompt'ta taste, strong prompt'ta prompt daha baskın olur.

---

## 6. User Taste V2

### Core taste

Kaynaklar:

```text
medium-term top artists
long-term top artists
medium-term top tracks
long-term top tracks
saved tracks
kalıcı playlist sinyalleri
```

### Current taste

Kaynaklar:

```text
short-term top artists
short-term top tracks
recently played
son dönem tekrarları
```

### Recency final ranking'den çıkarılacak

Recency, `current taste` içinde temsil edilir.

### Artist affinity final score'dan çıkarılacak

Affinity final relevance yerine seed/candidate generation budget'ını etkiler.

---

## 7. Artist Semantic Profile ve Track Semantic Profile

### Artist semantic profile

Artist-level veri:

```text
genre
artist-level mood inference
era
known collaborations
user affinity
user co-occurrence
Wikidata P136
```

### Track semantic profile

Track-level veri yalnızca gerçekten track'e ait olan bilgilerden oluşur:

```text
live
remix
demo
acoustic
instrumental
release year
soundtrack
compilation
featured artists
version type
```

Örnek:

```json
{
  "track_id": "track-x",
  "artist_id": "artist-x",
  "version_features": {
    "live": false,
    "remix": false,
    "demo": false,
    "acoustic": null,
    "instrumental": null
  },
  "release_year": 2022,
  "track_semantics": null,
  "semantic_confidence": 0.31
}
```

Kural:

```text
track mood bilinmiyorsa:
artist mood'u track mood gibi kopyalama
```

> **Kod gerçeği:** `version_features` sıfırdan yazılmayacak — `extract_version_signals` + `apply_version_modifiers` (`track_semantics.py`, `track_modifiers.v1.json`) sürüm sinyallerini zaten çıkarıp artist vektörünü düzeltiyor ve `confidence_penalty` uyguluyor. TrackSemanticProfile bu mekanizmanın üstüne kurulur. Gerçek boşluk sürüm sinyali değil, **track mood kaynağının hiç olmaması**; bu kaynak (ör. LLM tabanlı parça etiketleme) tanımlanana kadar `track_semantics = null` kalır ve §21-22'deki coverage optimizasyonunun etkisi sınırlı olur.

---

## 8. Candidate Generation V2

Her candidate şu `source_type` alanıyla gelir.

V2 çekirdeği (verisi bugün mevcut):

```text
USER_ARTIST_DEEP_CUT
USER_SAVED_NEIGHBOR
REFERENCE_ARTIST
REFERENCE_NEIGHBOR
GENRE_NEIGHBOR
DISCOVERY_ARTIST
WILDCARD
```

Ertelendi (veri kaynağı henüz yok — bkz. §10):

```text
COLLABORATOR   (MusicBrainz relationship ingestion gerekiyor)
ERA_NEIGHBOR   (artist cache'te era alanı yok)
USER_GRAPH     (çok kullanıcılı co-occurrence verisi yok)
```

---

## 9. Candidate Budget

### Balanced discovery

```text
25% core artist deep cuts
20% direct taste neighbors
20% reference neighbors
20% discovery artists
15% wildcard
```

### Düşük discovery (`discovery_ratio = 0.2`)

```text
45% known artist / deep cuts
30% close neighbors
20% second-degree neighbors
5% wildcard
```

### Yüksek discovery (`discovery_ratio = 0.9`)

```text
10% known artists
20% close neighbors
40% second-degree discovery
30% wildcard
```

Bu oranlar final playlist oranları değil, candidate generation budget'ıdır.

> **Birim düzeltmesi:** Bu yüzdeler hedef **aday sayısı** üzerinden tanımlanır, Spotify çağrı sayısı üzerinden değil. Mevcut bütçe çağrı bütçesidir (`max_spotify_calls = 59`) ve kaynakların çağrı-başına-aday verimi çok farklıdır (katalog: sanatçı başına 4 çağrı ≈ 30-50 parça; arama: 1 çağrı = 10 parça). Uygulama, oranları hedef aday sayısına çevirip her kaynağın çağrı payını kendi veriminden türetmelidir.

---

## 10. Candidate Source Detayları

### USER_ARTIST_DEEP_CUT

Kullanıcının yüksek affinity'li sanatçılarından:

```text
albüm parçaları
daha az dinlediği parçalar
saved olmayan parçalar
```

üretilir.

### REFERENCE_ARTIST

Reference artist bağımsız source olarak aday üretir ve seed budget kesintisine uğramaz.

### COLLABORATOR

MusicBrainz CC0 core içindeki:

```text
artist credit
featured artists
collaboration relationships
recording relationships
```

kullanılır.

> **Ertelendi:** MusicBrainz bugün yalnızca kimlik çözümü için kullanılıyor (`metadata/enrichment.py`); relationship ingestion yazılmadan bu kaynak açılamaz.

### GENRE_NEIGHBOR

Wikidata P136 artist-level discovery sinyali olarak kullanılabilir; dominant source olmamalıdır.

### USER_GRAPH

Undertone veri biriktirdikçe co-occurrence graph oluşturulur.

> **Ertelendi:** Tek kullanıcılı mevcut veriyle co-occurrence graph kurulamaz.

### WILDCARD

Kullanıcının dominant taste cluster'ına aşırı yakın olmayan ama prompta makul şekilde uyan adaylar üretir.

Mekanizma (related-artists API'si Şubat 2026'da kalktığı ve genre araması kaldırıldığı için): küresel sanatçı cache'inden `artists_matching_tags` ile prompt etiketleriyle eşleşen sanatçılar çekilir, taste vektörüne kosinüsü **düşük** olanlar seçilir (ters çapa — `select_similar_seeds`'in tersi) ve parçaları mevcut arama kaynağıyla getirilir.

---

## 11. Artist Similarity V2

Salt cosine yerine composite similarity:

```text
artist_similarity =
    genre_similarity      × 0.40
  + era_similarity        × 0.10
  + collaboration_graph   × 0.15
  + user_cooccurrence     × 0.25
  + diversity_prior       × 0.10
```

`user_cooccurrence` henüz yoksa ağırlıklar kalan feature'lara normalize edilir.

> **Kod gerçeği:** Bugün yalnızca `genre_similarity` (Wikidata etiket vektörleri) ve `diversity_prior` hesaplanabilir; era, collaboration ve co-occurrence verisi yok. V2 çekirdeğinde formül fiilen bu ikisine iner (normalize: 0.80 / 0.20); diğer terimler veri kaynakları hazır olduğunda aynı normalize kuralıyla eklenir.

---

## 12. Independent Track Scoring

V2 relevance bileşenleri:

```text
prompt_fit
taste_fit
reference_fit
novelty_fit
```

Artist affinity ve recency burada bulunmaz.

### Reference varsa

```text
relevance =
    prompt_fit      × 0.40
  + taste_fit       × 0.30
  + reference_fit   × 0.20
  + novelty_fit     × 0.10
```

### Reference yoksa

```text
relevance =
    prompt_fit      × 0.50
  + taste_fit       × 0.40
  + novelty_fit     × 0.10
```

---

## 13. Prompt Fit

İki seviye:

```text
artist_prompt_fit
track_prompt_fit
```

Track-level semantic bilgi varsa:

```text
prompt_fit =
    artist_prompt_fit × 0.65
  + track_prompt_fit  × 0.35
```

Track-level bilgi yoksa:

```text
prompt_fit = artist_prompt_fit
```

ama confidence düşer.

---

## 14. Taste Fit

Taste cluster aktifse:

```text
taste_fit =
    max(
        cosine(candidate_vector, taste_cluster_centroid)
    )
```

Cluster ağırlığı doğrudan score çarpanı olmayacaktır.

> **Ertelendi:** Profil bugün tek `taste_vector` taşıyor; cluster'lama yazılmamış yeni bir alt sistem. V2 çekirdeği tek vektörlü `taste_fit = cosine(candidate, taste_vector)` ile (mevcut nearest-artist bileşenini koruyarak) başlar; cluster tabanlı sürüm sonraki faza kalır.

---

## 15. Reference Fit

Reference artist bağımsız skorlanır:

```text
reference_fit =
    similarity(candidate, reference_artist)
```

Prompt vector'e karıştırılmaz.

---

## 16. Novelty Fit

Başlangıç novelty değerleri:

```text
saved track                           = 0.00
çok dinlediği track                  = 0.05
sevdiği artistin bilinmeyen track'i = 0.30
close-neighbor artist                = 0.55
second-degree discovery             = 0.75
wildcard artist                     = 0.90
```

```text
novelty_fit =
    1 - abs(candidate_novelty - discovery_ratio)
```

---

## 17. Metadata Confidence V2

Global çarpan kaldırılır.

Mevcut V1 formülü (çıplak çarpan değil, tabanlı — `confidence_floor = 0.7`):

```text
final_score =
    relevance × (0.7 + 0.3 × metadata_confidence)
```

Azami ceza çarpımsal %30'dur ve yüksek skorlu adayı mutlak değerde daha çok cezalandırır.

Yeni yaklaşım:

```text
score =
    relevance
  - uncertainty_penalty
```

Başlangıç:

```text
MAX_UNCERTAINTY_PENALTY = 0.08
```

> **Kalibrasyon notu:** 0.08 additif tavan, mevcut %30 çarpımsal tavandan çok daha yumuşaktır. Yapısal değişiklik (çarpan → additif) doğru ve breakdown'da daha okunur; 0.08 ise golden dataset üzerinde mevcut cezayla karşılaştırılmadan sabitlenmemelidir.

---

## 18. Feature-Level Confidence

Örnek:

```json
{
  "genre_similarity": {
    "value": 0.8,
    "confidence": 0.9
  },
  "track_mood_similarity": {
    "value": null,
    "confidence": 0.0
  },
  "era_similarity": {
    "value": 0.7,
    "confidence": 1.0
  }
}
```

Weighted average yalnızca bilinen feature'lar üzerinden hesaplanır.

---

## 19. MMR V2

Başlangıçta:

```text
MMR_LAMBDA = 0.72
```

Composite redundancy:

```text
redundancy =
    semantic_similarity × 0.50
  + same_artist         × 0.30
  + same_cluster        × 0.10
  + same_era_bucket     × 0.10
```

> **Kod gerçeği:** `same_cluster` (cluster alt sistemi yok, bkz. §14) ve `same_era_bucket` (era verisi yok) ertelendi. Başlangıç: `redundancy = semantic_similarity × 0.65 + same_artist × 0.35`; diğer terimler veri geldiğinde eklenir.

```text
MMR(track) =
    lambda × relevance
  - (1 - lambda) × redundancy
```

---

## 20. Diversity Rules

```text
aynı sanatçıdan maksimum 2 track
aynı albümden maksimum 1 track
arka arkaya aynı sanatçı yok
aynı source_type aşırı dominant olamaz
aynı taste cluster playlist'in tamamını kaplayamaz
```

---

## 21. Playlist-Level Coverage Optimization

MMR sonrası playlist direkt final değildir.

Requested intent:

```text
melancholic = 0.8
intimate = 0.7
atmospheric = 0.6
```

Playlist aggregate:

```text
melancholic = 0.74
intimate = 0.31
atmospheric = 0.57
```

Burada `intimate` under-covered kabul edilir.

---

## 22. Coverage Swap Pass

```text
1. under-covered semantic'i bul
2. playlist'teki en az değerli track'i belirle
3. candidate pool'dan coverage'ı artıran track ara
4. total relevance ciddi düşmüyorsa swap yap
5. diversity constraints'i yeniden kontrol et
```

Başlangıç:

```text
MAX_COVERAGE_SWAPS = 3
```

---

## 23. Playlist-Level Objective

İleride:

```text
playlist_score =
    mean_track_relevance
  + intent_coverage
  + diversity_score
  + discovery_alignment
  - repetition_penalties
```

MVP V2 için basit swap pass yeterlidir.

---

## 24. Sequencing V2

Selection ve sequencing ayrıdır.

Trajectory:

```text
flat
rising
falling
wave
slow_burn
high_to_low
chaotic
```

Mevcut beş şekil (`flat / gradual_rise / gradual_fall / peak_middle / wave`) ilk dördünü zaten karşılıyor; `slow_burn` ve `high_to_low` gradual varyantların parametreli halidir, gerçekten yeni olan yalnızca `chaotic`tir.

Spotify Audio Features olmadığı için semantic intensity kullanılır.

Her track:

```text
intensity_value
intensity_confidence
```

taşır.

---

## 25. Veri Modelleri

Önerilen modeller:

```text
PromptIntentV2
ArtistSemanticProfile
TrackSemanticProfile
Candidate
CandidateSource
ScoreBreakdown
MetadataConfidence
TasteProfile
TasteCluster
PlaylistCoverage
RecommendationResult
```

---

## 26. Candidate Model

Örnek:

```python
class Candidate:
    track_id: str
    artist_id: str
    source_type: str

    artist_semantics: dict[str, float]
    track_semantics: dict[str, float] | None

    novelty: float
    metadata_confidence: float

    prompt_fit: float | None
    taste_fit: float | None
    reference_fit: float | None
    novelty_fit: float | None

    relevance_score: float | None
```

---

## 27. Score Breakdown

Her candidate için debug breakdown saklanmalıdır:

```json
{
  "track_id": "...",
  "scores": {
    "prompt_fit": 0.81,
    "taste_fit": 0.67,
    "reference_fit": 0.74,
    "novelty_fit": 0.62,
    "relevance": 0.73,
    "uncertainty_penalty": 0.03,
    "final_before_mmr": 0.70
  },
  "source_type": "REFERENCE_NEIGHBOR"
}
```

---

## 28. Recommendation Debug Log

Her run için:

```text
prompt intent
prompt strength
candidate count
candidate source dağılımı
filtered candidate sayısı
score distribution
MMR eliminations
coverage swaps
final source distribution
final artist distribution
final novelty distribution
```

loglanmalıdır.

---

## 29. V1 → V2 Migration Sırası

### Aşama 1 — Intent temizliği

1. Reference similarity'yi prompt vector'den ayır (öne alındı — strong-intent tetikleme yan etkisi, bkz. §2.3)
2. Mood → genre inference kapat (golden regresyon testiyle birlikte: iki zıt prompt aynı listeyi üretmemeli)
3. Explicit/inferred semantic ayrımı ekle
4. Negative semantics ekle
5. Strong prompt threshold'u kaldır
6. `familiarity_ratio` ve `contexts` ölü alanlarını temizle (§4.5)

### Aşama 2 — Ranking sadeleştirme

1. Artist affinity'yi final score'dan çıkar
2. Recency'yi final score'dan çıkar
3. Yeni 4 bileşenli scorer'a geç

### Aşama 3 — Candidate generation policy

1. `source_type` ekle
2. Discovery ratio'yu candidate budget'a bağla
3. Wildcard source ekle
4. Reference candidate budget'ını garanti et
5. Artist affinity'yi seed budget'a taşı

### Aşama 4 — Artist/Track semantic ayrımı

1. ArtistSemanticProfile oluştur
2. TrackSemanticProfile oluştur
3. Unknown semantic'i açıkça modelle
4. Feature-level confidence ekle
5. Global metadata multiplier'ı kaldır

### Aşama 5 — Selection V2

1. Composite redundancy
2. Source diversity
3. Cluster diversity
4. MMR yeniden ayarla

### Aşama 6 — Playlist coverage

1. Aggregate intent coverage hesapla
2. Under-covered semantic'leri bul
3. Maksimum 3 swap yap
4. Final playlist objective logla

---

## 30. A/B Test Planı

Test prompt tipleri:

```text
1. Sadece mood
2. Mood + negative
3. Reference artist
4. Reference artist + contrast
5. High discovery
6. Low discovery
7. Explicit genre
8. Genre belirtmeden mood
9. Trajectory prompt
10. Very vague prompt
```

Örnekler:

```text
"Melankolik ama dramatik olmayan bir şeyler."

"BCNR gibi ama çok daha sakin ve sıcak."

"Son zamanlarda dinlediklerime yakın ama %80 yeni şeyler."

"Agresif bir playlist istiyorum ama metal istemiyorum."

"Gece yürürken dinlenecek, başta sakin olup sonlara doğru yükselen bir şey."
```

---

## 31. Offline Evaluation

Loglanacak metrikler:

```text
mean_prompt_fit
mean_taste_fit
mean_reference_fit
mean_novelty_fit

artist_diversity
source_diversity
taste_cluster_diversity

intent_coverage
metadata_confidence

known_track_ratio
known_artist_ratio
```

---

## 32. User Feedback Signals

```text
playlist accepted
playlist regenerated
track removed
track replaced
track saved
playlist saved to Spotify
artist excluded
track skipped in UI
manual "more like this"
manual "less like this"
```

Bunlar recommendation run ve candidate ID ile ilişkilendirilmelidir.

---

## 33. İlk Öğrenilecek Model

Yeterli feedback oluştuğunda ilk model:

```text
score(user, track, prompt)
```

olmalıdır.

İlk learning-to-rank feature'ları:

```text
prompt_fit
taste_fit
reference_fit
novelty
candidate_source
artist_affinity
current_taste_similarity
core_taste_similarity
metadata_confidence
same_artist_recently_recommended
```

---

## 34. İlk Uygulanacak Beş Değişiklik

```text
1. Reference similarity'yi bağımsız skor yap (strong-intent tetikleme yan etkisini de kapatır)
2. Mood → genre inference kaldır (+ golden regresyon testi)
3. Artist affinity ve recency'yi final scorer'dan çıkar
4. Discovery ratio'yu candidate budget'a taşı
5. Artist semantic ve track semantic'i veri modelinde ayır (mevcut track_semantics mekanizmasının üstüne)
```

---

## 35. V2 Başlangıç Parametreleri

```text
INFERRED_SEMANTIC_MULTIPLIER = 0.35

REFERENCE_PRESENT:
prompt_fit     = 0.40
taste_fit      = 0.30
reference_fit  = 0.20
novelty_fit    = 0.10

NO_REFERENCE:
prompt_fit     = 0.50
taste_fit      = 0.40
novelty_fit    = 0.10

MMR_LAMBDA = 0.72

MAX_UNCERTAINTY_PENALTY = 0.08

MAX_TRACKS_PER_ARTIST = 2
MAX_TRACKS_PER_ALBUM = 1

MAX_COVERAGE_SWAPS = 3
```

---

## 36. Nihai V2 Akışı

```text
Spotify Listening Data
        ↓
Core Taste + Current Taste
        ↓
Seed Selection
        ↓
Candidate Generation Policy
        ├── Deep Cuts
        ├── Taste Neighbors
        ├── Reference Neighbors
        ├── Collaborators
        ├── Discovery
        └── Wildcards
        ↓
Candidate Metadata
        ↓
Independent Scoring
        ├── Prompt Fit
        ├── Taste Fit
        ├── Reference Fit
        └── Novelty Fit
        ↓
Uncertainty Penalty
        ↓
MMR + Diversity Constraints
        ↓
Playlist-Level Intent Coverage
        ↓
Coverage Swap Pass
        ↓
Semantic Intensity Sequencing
        ↓
Spotify Playlist
```

---

## 37. V2 Tasarım İlkeleri

1. Bilinmeyen veriyi biliniyormuş gibi modelleme.
2. Aynı sinyali candidate generation ve ranking'de gereksiz yere tekrar ödüllendirme.
3. Prompt, taste ve reference artist'i ayrı kavramlar olarak tut.
4. Discovery'yi ranking parametresi değil, arama politikası olarak ele al.
5. LLM yalnızca kullanıcının söylediğini normalize etsin; genre veya mood icat etmesin.
6. Metadata eksikliğini sert ceza yerine uncertainty olarak modelle.
7. Tek tek iyi şarkılar değil, bütün olarak iyi playlist üret.
8. Her skorun neden oluştuğu debug edilebilir olsun.
9. Kullanıcı feedback'i gelecekteki learning-to-rank modeline bağlanabilecek şekilde saklansın.
10. Track-level semantic veri oluşana kadar artist-level tahminlerin sınırları açıkça kabul edilsin.
