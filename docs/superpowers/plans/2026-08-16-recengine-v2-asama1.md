# Recommendation Engine V2 — Aşama 1 (Intent Temizliği + reference_fit) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** V2 spec'inin Aşama 1'ini uygular: reference artist'i prompt vektöründen ayırıp bağımsız `reference_fit` skoru yapmak, mood→genre çıkarımını kapatmak, explicit/inferred semantic ayrımı ve negative semantics eklemek, 0.7'lik sert strong-intent eşiğini sürekli karışımla değiştirmek, ölü intent alanlarını temizlemek.

**Architecture:** Saf karar katmanı (`app/services/recommendation/`) ile I/O katmanı (`app/services/generation/`, `app/services/llm/`) ayrımı korunur. Referans vektörü pipeline'da (I/O) çözülür, `RecommendationRequest.reference_vector` ile saf katmana taşınır. Intent tarafındaki değişiklikler LLM JSON şemasında + `to_prompt_intent` dönüşümünde yapılır; `PromptIntent` düz `dict[str, float]` kalır (inferred iskontosu parse'ta uygulanır).

**Tech Stack:** Python 3.12+, FastAPI, Pydantic v2, pytest (asyncio), pyright. NumPy YOK (kullanıcı kararı 2026-08-08); vektörler seyrek dict.

**Spec:** `docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md` (özellikle §2.2, §2.3, §4.1-4.4, §5, §15, §29 Aşama 1, §35)

## Global Constraints

- Ağırlıklar/eşikler kodda sabit DEĞİL — `packages/domain-data/scoring_config.v1.json`'da yaşar (DESIGN_NOTES §1.7 kalibrasyon şartı).
- Motor deterministik olmalı: eşit skorlarda tie-break `provider_track_id` (TECH_STACK §5.8).
- Motor istisna fırlatmaz; sınır durumları sonuç + `metadata` sebep kodu.
- `app/services/recommendation/` saf kalır: ağ yok, DB yok.
- Skor bileşenleri [0,1] üretir.
- Yorum/docstring dili Türkçe, commit mesajları repo geleneğinde ASCII Türkçe (ör. `feat(api): reference_fit bagimsiz skor bileseni`).
- Her task sonunda tam test paketi: `apps/api` içinden `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright` temiz olmalı.
- V2 spec başlangıç parametreleri: `INFERRED_SEMANTIC_MULTIPLIER = 0.35`, reference payı `0.20`.

## Görev sırası ve gerekçe

1. reference_fit (merge'ün kaldırılması strong-intent yan etkisini de kapatır — spec §2.3)
2. Sürekli prompt_strength (aynı `_weights_for` fonksiyonuna dokunur, 1'den sonra)
3. Mood→genre çıkarımını kapat (bağımsız, LLM prompt)
4. Explicit/inferred ayrımı (LLM şema + dönüşüm)
5. Negative semantics (LLM şema + dönüşüm + scoring)
6. Ölü alan temizliği (`familiarity_ratio`, `contexts` — en geniş mekanik değişiklik, en sona)

---

### Task 1: reference_fit bağımsız skor bileşeni; prompt-vektör merge'ünün kaldırılması

**Files:**
- Modify: `packages/domain-data/scoring_config.v1.json`
- Modify: `apps/api/app/services/recommendation/models.py` (RecommendationRequest)
- Modify: `apps/api/app/services/recommendation/scoring.py`
- Modify: `apps/api/app/services/recommendation/engine.py:25`
- Modify: `apps/api/app/services/generation/pipeline.py:120-176, 229-242` (merge bloğu + `_COMPONENT_LABELS`)
- Test: `apps/api/tests/test_recommendation_scoring.py`, `apps/api/tests/test_recommendation_golden.py`, `apps/api/tests/test_generation_pipeline.py:337-344` (yalnızca docstring)

**Interfaces:**
- Consumes: `cosine(a: dict[str, float], b: dict[str, float]) -> float` (`recommendation/vectors.py`)
- Produces:
  - `RecommendationRequest.reference_vector: dict[str, float]` (default boş dict)
  - `reference_fit(track: CandidateTrack, reference_vector: dict[str, float]) -> float`
  - `score_track(track, profile, intent, reference_vector: dict[str, float] | None = None) -> ScoredTrack`
  - `score_all(candidates, profile, intent, reference_vector: dict[str, float] | None = None) -> tuple[list[ScoredTrack], dict[str, int]]`
  - Config anahtarı: `scoring_config()["reference"]["fit_share"]` = 0.2

- [ ] **Step 1: Failing testleri yaz** — `tests/test_recommendation_scoring.py` sonuna ekle:

```python
# --- reference_fit --------------------------------------------------------------------


def test_reference_fit_scores_similarity_to_reference_vector() -> None:
    """Referans vektörüne yakın aday, uzak adaydan yüksek reference_fit almalı."""
    ref = {"punk": 1.0, "intense": 0.8}
    yakin = score_track(track(tags={"punk": 1.0}), PROFILE, intent(), reference_vector=ref)
    uzak = score_track(track(tags={"ambient": 1.0}), PROFILE, intent(), reference_vector=ref)

    assert yakin.components["reference_fit"] > uzak.components["reference_fit"]


def test_reference_absent_keeps_v1_components() -> None:
    """Referanssız istekte skor V1 ile bit bit aynı kalmalı; yeni bileşen görünmemeli."""
    scored = score_track(track(), PROFILE, intent())

    assert "reference_fit" not in scored.components


def test_reference_share_blends_into_total() -> None:
    """Referans varken pay yeniden dağıtılır: yeni_toplam = (1-pay)*eski + pay*reference_fit.

    Aday etiketleri referans vektörünün birebir aynısı -> reference_fit = 1.0,
    confidence = 1.0 olduğundan formül doğrudan doğrulanabilir."""
    share = scoring_config()["reference"]["fit_share"]
    ref = dict(track().tags)

    base = score_track(track(), PROFILE, intent())
    with_ref = score_track(track(), PROFILE, intent(), reference_vector=ref)

    assert with_ref.score == pytest.approx((1.0 - share) * base.score + share * 1.0)


def test_reference_cannot_alter_the_intent_weight_blend() -> None:
    """V2 spec §2.3 yan etki regresyonu: referans vektörü ağırlık setine DOKUNAMAZ.

    Referansa dik adayda (reference_fit = 0) skor tam olarak (1-pay)×referanssız skor
    olmalı — yani referansın tek etkisi kendi payı. Eski merge'de 0.9'luk referans
    etiketi (×0.8 = 0.72 >= 0.7) strong seti tetikler, prompt_similarity'yi de
    değiştirir ve bu eşitlik bozulurdu. İddia _weights_for'un iç haline (eşik ya da
    karışım) bağımlı değil; Task 2'den sonra da geçerli kalır."""
    share = scoring_config()["reference"]["fit_share"]
    weak = intent(semantic_tags={"aggressive": 0.5})
    ref = {"punk": 0.9}  # aday etiketleriyle kesişmiyor -> reference_fit = 0
    cand = track(tags={"melancholic": 1.0})

    base = score_track(cand, PROFILE, weak)
    with_ref = score_track(cand, PROFILE, weak, reference_vector=ref)

    assert with_ref.components["reference_fit"] == 0.0
    assert with_ref.score == pytest.approx((1.0 - share) * base.score)
```

`tests/test_recommendation_golden.py`'de `run` yardımcıya parametre ekle ve test ekle:

```python
def run(intent: PromptIntent, length: int = 8, reference_vector: dict | None = None) -> list[str]:
    result = generate_playlist(
        RecommendationRequest(
            user_profile=PROFILE,
            prompt_intent=intent,
            candidates=CANDIDATES,
            playlist_length=length,
            reference_vector=reference_vector or {},
        )
    )
    return [s.track.provider_track_id for s in result.tracks]


def test_reference_vector_pulls_reference_like_tracks() -> None:
    """Gojira-referanslı istek: metal/sert parçalar referanssız koşuma göre listeye girmeli."""
    ref = {"metal": 1.0, "aggressive": 1.0, "intense": 1.0}
    without = run(make_intent(semantic_tags={"melancholic": 0.4}))
    with_ref = run(make_intent(semantic_tags={"melancholic": 0.4}), reference_vector=ref)

    assert {"metal1", "metal2", "rock2"} & set(with_ref)
    assert with_ref != without
```

- [ ] **Step 2: Testlerin FAIL ettiğini doğrula**

Run: `apps/api` içinden `.venv\Scripts\python.exe -m pytest tests/test_recommendation_scoring.py tests/test_recommendation_golden.py -q`
Expected: FAIL — `score_track() got an unexpected keyword argument 'reference_vector'` / `RecommendationRequest.__init__() got an unexpected keyword argument`

- [ ] **Step 3: Config + modeller + scoring**

`packages/domain-data/scoring_config.v1.json`'a (kök seviyeye) ekle:

```json
  "reference": {
    "fit_share": 0.2
  },
```

`description` alanına şu cümleyi ekle: `"reference.fit_share (2026-08-16, V2 spec §15): referans sanatçı vektörü artık prompt'a karıştırılmıyor; bağımsız reference_fit bileşeni toplam ağırlığın bu payını alır, kalan bileşenler (1-pay) ile ölçeklenir."`

`app/services/recommendation/models.py` — `RecommendationRequest`'e alan ekle:

```python
@dataclass(frozen=True)
class RecommendationRequest:
    user_profile: UserProfile
    prompt_intent: PromptIntent
    candidates: list[CandidateTrack]
    playlist_length: int
    # V2 spec §15: referans sanatçı vektörü prompt'a KARIŞMAZ, bağımsız skorlanır.
    # Boş dict = referanssız istek; pipeline cache'ten çözer, saf katman yalnızca okur.
    reference_vector: dict[str, float] = field(default_factory=dict)
```

`app/services/recommendation/scoring.py` — yeni bileşen + `score_track`/`score_all` imza değişikliği:

```python
def reference_fit(track: CandidateTrack, reference_vector: dict[str, float]) -> float:
    """Adayın referans sanatçı vektörüne benzerliği (V2 spec §15).

    Prompt'tan bağımsız: "BCNR gibi ama daha sakin" isteğinde sakinlik prompt_similarity'nin,
    BCNR yakınlığı bu bileşenin işi. Eski çözüm (vektörü prompt'a %80 ile karıştırmak)
    ikisini aynı eksende yarıştırıyor ve strong-intent eşiğini yanlışlıkla tetikliyordu.
    """
    return cosine(reference_vector, track.tags)


def score_track(
    track: CandidateTrack,
    profile: UserProfile,
    intent: PromptIntent,
    reference_vector: dict[str, float] | None = None,
) -> ScoredTrack:
    components = {
        "taste_similarity": taste_similarity(track, profile),
        "prompt_similarity": prompt_similarity(track, intent),
        "artist_affinity": artist_affinity(track, profile),
        "recency_relevance": recency_relevance(track, profile),
        "discovery_fit": discovery_fit(track, profile, intent),
    }
    config = scoring_config()
    weights = dict(_weights_for(intent, config))
    if reference_vector:
        # Pay yeniden dağıtımı: mevcut kalibre edilmiş set bozulmaz, yalnızca
        # (1-pay) ile ölçeklenir — toplam 1 kalır.
        share = float(config["reference"]["fit_share"])
        weights = {name: value * (1.0 - share) for name, value in weights.items()}
        weights["reference_fit"] = share
        components["reference_fit"] = reference_fit(track, reference_vector)
    total = sum(weights[name] * value for name, value in components.items())

    # DESIGN_NOTES §1.7: metadata'sı zayıf parça zayıflatılır ama sıfırlanmaz.
    floor = config["metadata"]["confidence_floor"]
    adjusted = total * (floor + (1.0 - floor) * track.tag_confidence)

    return ScoredTrack(track=track, score=adjusted, components=components)
```

`score_all` imzasına `reference_vector: dict[str, float] | None = None` ekle ve döngüde `score_track(track, profile, intent, reference_vector)` çağır.

`app/services/recommendation/engine.py:25` — çağrıyı güncelle:

```python
    scored, filtered = score_all(
        request.candidates,
        request.user_profile,
        request.prompt_intent,
        request.reference_vector or None,
    )
```

- [ ] **Step 4: Pipeline'daki merge'ü kaldır**

`app/services/generation/pipeline.py`:

1. `:120-141` bloğunu şu hale getir (merge gitti, `effective_intent` gitti; vektör ve id'ler kaldı):

```python
    # Referans sanatçılar (V2 spec §15): "BCNR gibi" diyen kullanıcının referansı üç
    # yerde iş görür — (1) bağımsız reference_fit skoru, (2) benzer-sanatçı
    # tohumlarının çapası, (3) profildeyse kataloğu bütçe kesmesine kurban gitmez.
    # Vektör prompt'a KARIŞMAZ: eski %80 merge hem "X gibi ama sakin" isteğini tek
    # eksene indiriyor hem de strong-intent eşiğini yanlışlıkla tetikliyordu (§2.3).
    config = candidate_config()
    reference_vector: dict[str, float] = {}
    reference_ids: list[str] = []
    if artists is not None and intent.reference_artists:
        references = await artists.cached_artists_by_name(provider, intent.reference_artists)
        if references:
            reference_ids = sorted({a.provider_artist_id for a in references.values()})
            for artist in references.values():
                for tag, weight in artist.tags.items():
                    reference_vector[tag] = max(reference_vector.get(tag, 0.0), weight)
```

2. Aynı dosyada kalan `effective_intent` kullanımlarını `intent` yap (`:151` filter_tags, `:238` RecommendationRequest).
3. `RecommendationRequest` kurulumuna `reference_vector=reference_vector` ekle.
4. `_COMPONENT_LABELS`'a ekle: `"reference_fit": "referansına benzer",`
5. `tests/test_generation_pipeline.py:337-344` docstring'ini güncelle: "referansın vektörü prompt'a karışır" cümlesini "referans bağımsız reference_fit olarak skorlanır ve tohum çapası referansa kayar" yap (assert değişmiyor).

- [ ] **Step 5: Testlerin PASS ettiğini doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright`
Expected: tümü PASS, pyright temiz. Özellikle `test_reference_artist_steers_intent_and_seeds` hâlâ geçmeli (tohum çapası korunuyor).

- [ ] **Step 6: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation apps/api/app/services/generation/pipeline.py apps/api/tests
git commit -m "feat(api): reference_fit bagimsiz skor bileseni - prompt merge kaldirildi

Referans vektoru artik prompt'a %80 ile karismiyor; toplam agirligin
0.2 payini alan bagimsiz bilesen oldu. Merge'un yan etkisi de kapandi:
0.9 agirlikli referans etiketi strong-intent esigini tetikleyebiliyordu.
V2 spec: docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md §15

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Sert strong-intent eşiği yerine sürekli ağırlık karışımı

**Files:**
- Modify: `apps/api/app/services/recommendation/scoring.py:103-118` (`_weights_for`)
- Modify: `packages/domain-data/scoring_config.v1.json` (`strong_intent_min_weight` kaldır, açıklama güncelle)
- Test: `apps/api/tests/test_recommendation_scoring.py`

**Interfaces:**
- Consumes: `scoring_config()["weights"]`, `scoring_config()["weights_strong_intent"]` (ikisi de aynı 5 anahtarı taşır)
- Produces: `_weights_for(intent, config) -> dict` — davranış değişir: ikili anahtar yerine `strength = max(semantic_tags.values())` ile taban↔strong doğrusal karışım. İmza aynı.

- [ ] **Step 1: Failing test yaz** — `tests/test_recommendation_scoring.py`:

```python
def test_prompt_weights_scale_continuously_with_strength() -> None:
    """V2 spec §5: 0.7 eşiği kalktı. 0.69 ve 0.71 ağırlıklı iki istek neredeyse aynı
    skoru üretmeli — eski ikili anahtar burada 0.30->0.50'lik prompt sıçraması yapardı.

    Tek etiketli wanted vektöründe kosinüs ağırlıktan bağımsız 1.0; skor farkı yalnızca
    ağırlık setinden gelir, bu yüzden iddia doğrudan süreksizliği ölçer."""
    prompt_track = track(artist_id="yeni", tags={"aggressive": 1.0})

    just_below = score_track(prompt_track, PROFILE, intent(semantic_tags={"aggressive": 0.69}))
    just_above = score_track(prompt_track, PROFILE, intent(semantic_tags={"aggressive": 0.71}))

    assert abs(just_above.score - just_below.score) < 0.02


def test_full_strength_intent_reaches_strong_weight_set() -> None:
    """strength=1.0 karışımın strong ucudur: kalibre edilmiş uç değerler korunur."""
    prompt_track = track(artist_id="yeni", tags={"aggressive": 1.0, "metal": 1.0})
    taste_track = track(artist_id="a1", tags={"melancholic": 1.0, "calm": 0.5})

    strong = intent(semantic_tags={"aggressive": 1.0})

    assert (
        score_track(prompt_track, PROFILE, strong).score
        > score_track(taste_track, PROFILE, strong).score
    )
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_scoring.py::test_prompt_weights_scale_continuously_with_strength -q`
Expected: FAIL — eski kodda 0.71 strong seti tetikler, fark > 0.02 çıkar.

- [ ] **Step 3: `_weights_for`'u karışıma çevir**

```python
def _weights_for(intent: PromptIntent, config: dict) -> dict:
    """Prompt gücüyle taban ve strong setleri arasında sürekli karışım (V2 spec §5).

    Eski >= 0.7 anahtarı kaldırıldı: 0.69 ile 0.71 arasında ağırlık setinin sıçraması
    kalibre edilemez bir süreksizlikti ve merge edilmiş referans etiketleri onu
    yanlışlıkla tetikleyebiliyordu. Güç = en yüksek semantic tag ağırlığı; iki uç
    (taban, strong) canlı A/B ile kalibre edilmiş değerler olarak korunuyor.
    """
    strong = config.get("weights_strong_intent")
    base = config["weights"]
    if not strong or not intent.semantic_tags:
        return base
    strength = max(intent.semantic_tags.values())
    return {name: value + strength * (strong[name] - value) for name, value in base.items()}
```

`scoring_config.v1.json`'dan `"strong_intent_min_weight": 0.7` satırını sil; `changes_from_design_notes` alanına ekle: `"strong_intent_min_weight kaldirildi (2026-08-16, V2 spec §5): ikili anahtar yerine strength = max(tag agirligi) ile taban-strong dogrusal karisim."`

`scoring.py:115`'teki `config.get("strong_intent_min_weight", 0.7)` referansı bu değişiklikle zaten siliniyor; başka tüketici olmadığını doğrula: `grep -r strong_intent_min_weight apps/api --include=*.py`

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright`
Expected: tümü PASS. `test_strong_intent_uses_prompt_heavy_weights` de geçmeli: strength=1.0 ucu strong setin aynısı, 0.5'lik zayıf dalda ise karışım orta noktası zevk tarafını korur (elle doğrulanmış: taste adayı ~0.50, prompt adayı ~0.38).

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation/scoring.py apps/api/tests/test_recommendation_scoring.py
git commit -m "feat(api): strong-intent esigi yerine surekli agirlik karisimi

0.69/0.71 arasindaki prompt-agirlik sicramasi kalkti; guc = en yuksek
semantic tag agirligi, taban ve strong setleri arasinda dogrusal karisim.
V2 spec §5.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: Mood → genre çıkarımını kapat

**Files:**
- Modify: `apps/api/app/services/llm/schema.py:33-41` (SYSTEM_PROMPT)
- Test: `apps/api/tests/test_llm_schema.py`

**Interfaces:**
- Consumes: `SYSTEM_PROMPT` (modül sabiti)
- Produces: değişen SYSTEM_PROMPT metni; kod/şema değişmiyor. `preferred_genres` alanı kalır (explicit genre hâlâ geçerli) ve `scoring.py:69-71` tüketimi aynen durur.

- [ ] **Step 1: Failing test yaz** — `tests/test_llm_schema.py`:

```python
def test_system_prompt_forbids_genre_inference() -> None:
    """V2 spec §2.2/§4.2: genre yalnızca explicit. CI gerçek LLM'i çağıramadığı için
    tripwire metin iddiası — çıkarım talimatı geri gelirse bu test kırılsın.

    Çıkarım 2026-08-15'te genre aramasını beslemek için eklenmişti; o kaynak kalktı
    (98103b9) ve boşluğu benzer-sanatçı tohumları + JIT etiketleme dolduruyor.
    Motor tarafındaki regresyon bekçisi: test_calm_and_aggressive_prompts_differ."""
    assert "only genres the user explicitly named" in SYSTEM_PROMPT
    assert "infer up to 3 genres" not in SYSTEM_PROMPT
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_llm_schema.py::test_system_prompt_forbids_genre_inference -q`
Expected: FAIL — mevcut prompt "infer up to 3 genres" içeriyor.

- [ ] **Step 3: SYSTEM_PROMPT'u değiştir**

`schema.py:33-41`'deki yorum + `preferred_genres` satırını şununla değiştir:

```python
    # 2026-08-16 (V2 spec §2.2): mood -> genre cikarimi kaldirildi. 2026-08-15'te
    # genre aramasini beslemek icin eklenmisti; o kaynak kalkti (98103b9) ve boslugu
    # benzer-sanatci tohumlari + JIT etiketleme dolduruyor. Cikarim "agresif ama
    # metal istemiyorum" gibi isteklere yanlis genre enjekte ediyordu.
    "- preferred_genres: only genres the user explicitly named. Do NOT infer "
    "genres from mood or energy; a mood word (aggressive, calm, dreamy) is not "
    "a genre. Leave the list empty when the user names no genre.\n"
```

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q`
Expected: tümü PASS. Özellikle motor regresyonu `test_calm_and_aggressive_prompts_differ` yeşil kalmalı.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/llm/schema.py apps/api/tests/test_llm_schema.py
git commit -m "feat(api): mood->genre cikarimi kapatildi - genre yalnizca explicit

Cikarimin gerekcesi (genre aramasini beslemek) 98103b9 ile ortadan
kalkmisti; kalan etkisi yanlis genre enjeksiyonuydu. V2 spec §2.2/§4.2.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: Explicit / inferred semantic ayrımı

**Files:**
- Modify: `packages/domain-data/scoring_config.v1.json` (`prompt.inferred_semantic_multiplier`)
- Modify: `apps/api/app/services/llm/schema.py` (JSON şema + SYSTEM_PROMPT + `_tags_to_dict`)
- Test: `apps/api/tests/test_llm_schema.py`

**Interfaces:**
- Consumes: `scoring_config()` (`app.services.recommendation.config` — llm katmanından import edilecek; `metadata.ontology` importu emsal)
- Produces:
  - LLM şemasında `semantic_tags` item'ları: `{tag, weight, source}` — `source` enum `["explicit", "inferred"]`, required
  - `_tags_to_dict` inferred ağırlığı `prompt.inferred_semantic_multiplier` (0.35) ile çarpar; alan yoksa explicit varsayılır
  - `PromptIntent.semantic_tags` düz `dict[str, float]` KALIR — iskonto parse'ta uygulanır, motor source ayrımı taşımaz

- [ ] **Step 1: Failing testleri yaz** — `tests/test_llm_schema.py`. Önce `valid_raw` yardımcısındaki tag'lere `"source": "explicit"` ekle (mevcut iddialar değişmez), sonra:

```python
def test_semantic_tag_schema_requires_source() -> None:
    item = intent_json_schema()["properties"]["semantic_tags"]["items"]

    assert item["properties"]["source"]["enum"] == ["explicit", "inferred"]
    assert "source" in item["required"]


def test_inferred_tag_weight_is_discounted() -> None:
    """V2 spec §4.1: model'in eklediği çağrışım, kullanıcının yazdığıyla aynı güçte
    olamaz. İskonto parse'ta: PromptIntent düz dict kalır, motor source taşımaz."""
    from app.services.recommendation.config import scoring_config

    multiplier = scoring_config()["prompt"]["inferred_semantic_multiplier"]
    raw = valid_raw(
        semantic_tags=[
            {"tag": "melancholic", "weight": 0.9, "source": "explicit"},
            {"tag": "dreamy", "weight": 0.8, "source": "inferred"},
        ]
    )

    intent = to_prompt_intent(raw, default_length=25)

    assert intent.semantic_tags["melancholic"] == pytest.approx(0.9)
    assert intent.semantic_tags["dreamy"] == pytest.approx(0.8 * multiplier)


def test_missing_source_defaults_to_explicit() -> None:
    """Savunma: eski kayıtlı yanıtlarda source yok; explicit varsaymak bugünkü
    davranışı (tam ağırlık) korur."""
    raw = valid_raw(semantic_tags=[{"tag": "calm", "weight": 0.8}])

    assert to_prompt_intent(raw, default_length=25).semantic_tags == {"calm": 0.8}


def test_duplicate_tag_keeps_max_after_discount() -> None:
    """Yinelenen etikette max, iskonto SONRASI ağırlıkla seçilir: inferred 1.0 (->0.35)
    explicit 0.5'e yenilmeli."""
    raw = valid_raw(
        semantic_tags=[
            {"tag": "calm", "weight": 1.0, "source": "inferred"},
            {"tag": "calm", "weight": 0.5, "source": "explicit"},
        ]
    )

    assert to_prompt_intent(raw, default_length=25).semantic_tags == {"calm": 0.5}
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_llm_schema.py -q`
Expected: yeni 4 test FAIL (`source` şemada yok / iskonto uygulanmıyor).

- [ ] **Step 3: Config + şema + dönüşüm**

`scoring_config.v1.json` `prompt` bölümüne ekle:

```json
  "prompt": {
    "preferred_genre_weight": 0.5,
    "inferred_semantic_multiplier": 0.35
  },
```

`schema.py` — `intent_json_schema`'daki `semantic_tags.items`'ı güncelle:

```python
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "tag": {"type": "string", "enum": sorted(canonical_tags())},
                        "weight": {"type": "number"},
                        # V2 spec §4.1: kullanıcının yazdığı ile modelin eklediği
                        # çağrışım ayrışsın diye zorunlu alan.
                        "source": {"type": "string", "enum": ["explicit", "inferred"]},
                    },
                    "required": ["tag", "weight", "source"],
                },
```

SYSTEM_PROMPT'a (semantic_tags kuralının hemen altına) ekle:

```python
    "- Each semantic tag carries source: 'explicit' when the user literally "
    "expressed that quality, 'inferred' when you are adding an association. "
    "Inferred tags are discounted downstream, so do not inflate their weights.\n"
```

`_tags_to_dict`'i güncelle (import: `from app.services.recommendation.config import scoring_config`):

```python
def _tags_to_dict(items: object) -> dict[str, float]:
    multiplier = float(scoring_config()["prompt"]["inferred_semantic_multiplier"])
    tags: dict[str, float] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        raw_tag = str(item.get("tag", ""))
        canonical = _canonical_tag(raw_tag)
        if canonical is None:
            # Sessiz 'other' yok: ontology dosyasının kendi ilkesi. Eşlenemeyen etiket
            # görünür kalmalı ki alias tablosuna eklenmesi gerektiği anlaşılsın.
            logger.warning("Ontology dışı etiket atıldı: %s", raw_tag)
            continue
        weight = _clamp(item.get("weight"))
        # İskonto parse'ta (V2 spec §4.1): PromptIntent düz dict kalır. Alan yoksa
        # explicit varsayılır — eski kayıtların davranışı değişmesin.
        if item.get("source") == "inferred":
            weight *= multiplier
        # Yinelenen etikette en yüksek ağırlık kazanır (spec §4 sapma 3).
        tags[canonical] = max(tags.get(canonical, 0.0), weight)
    return tags
```

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright`
Expected: tümü PASS. `test_schema_is_strict_compatible` yeni `source` alanıyla da geçmeli (properties == required korunuyor).

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/llm/schema.py apps/api/tests/test_llm_schema.py
git commit -m "feat(api): explicit/inferred semantic ayrimi - inferred 0.35 iskonto

Modelin ekledigi cagrisim kullanicinin yazdigiyla ayni guce sahip olamaz;
iskonto parse'ta uygulanir, PromptIntent duz dict kalir. V2 spec §4.1.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 5: Negative semantics

**Files:**
- Modify: `apps/api/app/schemas/intent.py` (`negative_semantics` alanı)
- Modify: `apps/api/app/services/llm/schema.py` (JSON şema + SYSTEM_PROMPT + dönüşüm)
- Modify: `apps/api/app/services/llm/fallback.py`
- Modify: `apps/api/app/services/recommendation/scoring.py` (`prompt_similarity`)
- Modify: `packages/domain-data/scoring_config.v1.json` (`prompt.negative_semantic_multiplier`)
- Test: `apps/api/tests/test_llm_schema.py`, `apps/api/tests/test_recommendation_scoring.py`, `apps/api/tests/test_recommendation_golden.py`

**Interfaces:**
- Consumes: `_tags_to_dict` (Task 4'teki hali — source alanı olmayan item'ları explicit sayar, negatifler için de aynen kullanılır)
- Produces:
  - `PromptIntent.negative_semantics: dict[str, float]` (default boş — eski DB kayıtları alansız parse olur)
  - LLM şemasında `negative_semantics`: `{tag, weight}` dizisi (source yok), required listesinde
  - `prompt_similarity` yeni formül: `max(0, positive - multiplier × cosine(negative_semantics, tags))`
  - Config: `prompt.negative_semantic_multiplier` = 1.0

- [ ] **Step 1: Failing testleri yaz**

`tests/test_llm_schema.py` — `valid_raw`'a `"negative_semantics": []` ekle, sonra:

```python
def test_negative_semantics_convert_to_dict() -> None:
    """V2 spec §4.3: "melankolik ama dramatik olmasın" -> pozitif + negatif ayrı."""
    raw = valid_raw(negative_semantics=[{"tag": "intense", "weight": 0.7}])

    intent = to_prompt_intent(raw, default_length=25)

    assert intent.negative_semantics == {"intense": 0.7}


def test_negative_semantics_default_to_empty() -> None:
    """Eski parsed_intent_json kayıtları alanı taşımıyor; model default'la parse olmalı."""
    from app.schemas.intent import PromptIntent

    old = to_prompt_intent(valid_raw(), default_length=25).model_dump()
    del old["negative_semantics"]

    assert PromptIntent.model_validate(old).negative_semantics == {}
```

`tests/test_recommendation_scoring.py`:

```python
# --- negative semantics ---------------------------------------------------------------


def test_negative_semantics_demote_matching_tracks() -> None:
    """V2 spec §4.3: soft negatif, eşleşen adayı düşürür ama listeden atmaz."""
    yogun = track(tags={"intense": 1.0, "melancholic": 0.6})
    sade = track(tags={"melancholic": 1.0})
    neg = intent(semantic_tags={"melancholic": 0.8}, negative_semantics={"intense": 0.7})

    assert prompt_similarity(yogun, neg) < prompt_similarity(sade, neg)


def test_negative_only_intent_starts_from_neutral() -> None:
    """Pozitifsiz istek ("X olmasın"): taban nötr, negatif oradan düşer ve 0'da kırpılır."""
    hedef = track(tags={"intense": 1.0})
    temiz = track(tags={"calm": 1.0})
    neg = intent(semantic_tags={}, negative_semantics={"intense": 1.0})
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_similarity(hedef, neg) == 0.0
    assert prompt_similarity(temiz, neg) == pytest.approx(neutral)


def test_negative_semantics_do_not_hard_filter() -> None:
    """Negatif yumuşaktır: sert filtre yalnızca excluded_artists/excluded_genres."""
    hedef = track(tags={"intense": 1.0})

    assert filter_reason(hedef, intent(negative_semantics={"intense": 1.0})) is None
```

`tests/test_recommendation_golden.py`:

```python
def test_negative_semantics_change_ranking_in_engine() -> None:
    """Sert istek + "metal olmasın": metal parçalar listenin önünden çekilmeli."""
    base = run(make_intent(semantic_tags={"aggressive": 0.8}))
    negated = run(
        make_intent(semantic_tags={"aggressive": 0.8}, negative_semantics={"metal": 1.0})
    )

    assert {"metal1", "metal2"} & set(base)
    assert not ({"metal1", "metal2"} & set(negated[:4]))
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_llm_schema.py tests/test_recommendation_scoring.py tests/test_recommendation_golden.py -q`
Expected: FAIL — `PromptIntent`'te `negative_semantics` alanı yok (`ValidationError` / `TypeError`).

- [ ] **Step 3: Şema + model + dönüşüm + fallback**

`app/schemas/intent.py` — `PromptIntent`'e `semantic_tags`'in altına ekle:

```python
    # V2 spec §4.3 soft negatif: "ama dramatik olmasın". Sert dışlamanın
    # (excluded_*) aksine adayı elemez, prompt_similarity'den düşer. Default boş:
    # eski parsed_intent_json kayıtları alansız parse olmalı.
    negative_semantics: dict[str, float] = Field(default_factory=dict)
```

`scoring_config.v1.json` `prompt` bölümüne ekle: `"negative_semantic_multiplier": 1.0`

`app/services/llm/schema.py`:

1. `intent_json_schema` properties'e ekle (semantic_tags'in altına) ve `"negative_semantics"`'i required listesine ekle:

```python
            "negative_semantics": {
                # semantic_tags ile aynı {tag, weight} şekli; source yok — negatif
                # tanım gereği explicit'tir, model negatif icat edemez.
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "tag": {"type": "string", "enum": sorted(canonical_tags())},
                        "weight": {"type": "number"},
                    },
                    "required": ["tag", "weight"],
                },
            },
```

2. SYSTEM_PROMPT'a ekle:

```python
    "- negative_semantics: qualities the user explicitly does NOT want "
    "('ama dramatik olmasin' -> a negative tag). Never invent negatives. These "
    "soften the score; use excluded_genres/excluded_artists only for outright bans.\n"
```

3. `to_prompt_intent`'te `PromptIntent(...)` kurulumuna ekle: `negative_semantics=_tags_to_dict(raw.get("negative_semantics", [])),` — `raw[...]` DEĞİL `raw.get`: eski kayıtlı yanıtlar (ör. `tests/golden_prompts.jsonl`) alanı taşımıyor ve KeyError tüm yanıtı `LLMResponseInvalid`'e düşürürdü. Source alanı yok → `_tags_to_dict` explicit sayar, iskonto uygulanmaz — istenen bu.

`app/services/llm/fallback.py` — `fallback_intent`'e `negative_semantics={},` ekle.

`app/services/recommendation/scoring.py` — `prompt_similarity`'yi değiştir:

```python
def prompt_similarity(track: CandidateTrack, intent: PromptIntent) -> float:
    """Pozitif eşleşme eksi soft-negatif ceza (V2 spec §4.3), [0,1]'e kırpılır."""
    config = scoring_config()
    neutral = config["metadata"]["neutral_prompt_similarity"]
    if not track.tags:
        # Etiketsiz parça: nötr, sıfır değil (DESIGN_NOTES §1.7). Negatif de
        # uygulanmaz — parçanın negatif taşıdığı kanıtlanamaz.
        return neutral

    if intent.semantic_tags or intent.preferred_genres:
        wanted = dict(intent.semantic_tags)
        genre_weight = config["prompt"]["preferred_genre_weight"]
        for genre in intent.preferred_genres:
            wanted[genre] = max(wanted.get(genre, 0.0), genre_weight)
        positive = cosine(wanted, track.tags)
    else:
        # Pozitifsiz istek (fallback ya da yalnızca "X olmasın"): taban nötr.
        positive = neutral

    if not intent.negative_semantics:
        return positive
    multiplier = config["prompt"]["negative_semantic_multiplier"]
    return max(0.0, positive - multiplier * cosine(intent.negative_semantics, track.tags))
```

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright`
Expected: tümü PASS. Davranış paritesi: negatifsiz istekte fonksiyon eski değerleri döndürmeli (mevcut prompt_similarity testleri değişmeden geçer).

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/schemas/intent.py apps/api/app/services/llm apps/api/app/services/recommendation/scoring.py apps/api/tests
git commit -m "feat(api): negative semantics - 'ama X olmasin' artik ifade edilebiliyor

Soft negatif prompt_similarity'den duser, aday elemez; sert dislama
excluded_* alanlarinda kaldi. V2 spec §4.3/§4.4.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 6: Ölü intent alanlarının temizliği (`familiarity_ratio`, `contexts`)

**Files:**
- Modify: `apps/api/app/schemas/intent.py`
- Modify: `apps/api/app/services/llm/schema.py` (properties, required, SYSTEM_PROMPT, `to_prompt_intent`)
- Modify: `apps/api/app/services/llm/fallback.py`
- Test (mekanik süpürme): `apps/api/tests/test_llm_schema.py`, `test_intent_schema.py`, `test_llm_openai.py`, `test_recommendation_scoring.py`, `test_recommendation_golden.py`, `test_recommendation_engine.py`, `test_generation_pipeline.py`, `test_generation_candidates.py`, `test_generations.py` (+ `tests/golden_prompts.jsonl` varsa)

**Interfaces:**
- Consumes: Pydantic v2 default `extra='ignore'` — eski `parsed_intent_json` kayıtları fazla alanla parse olmaya devam eder
- Produces: `PromptIntent` şemasından `familiarity_ratio` ve `contexts` kalkar; LLM şeması ve fallback aynı şekilde daralır. API yanıtındaki `parsed_intent` de daralır (mobil tüketici yok — Step 1'de doğrulanacak).

- [ ] **Step 1: Mobil tarafta tüketici olmadığını doğrula**

Run: `grep -rn "familiarity_ratio\|contexts" apps/mobile/ --include=*.ts --include=*.tsx`
Expected: eşleşme yok (varsa DUR ve kullanıcıya sor — API sözleşmesi kırılır).

- [ ] **Step 2: Failing test yaz** — `tests/test_intent_schema.py`'ye ekle:

```python
def test_old_persisted_intent_json_still_parses() -> None:
    """parsed_intent_json'daki eski kayıtlar familiarity_ratio/contexts taşıyor;
    pydantic default extra='ignore' ile alanlar sessizce atlanmalı."""
    old = {
        "semantic_tags": {"calm": 0.5},
        "intensity_curve": {"start": 0.3, "end": 0.6, "shape": "gradual_rise"},
        "discovery_ratio": 0.3,
        "familiarity_ratio": 0.7,
        "contexts": ["walking"],
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": "openai",
    }

    intent = PromptIntent.model_validate(old)

    assert intent.discovery_ratio == 0.3
    assert not hasattr(intent, "familiarity_ratio")
```

- [ ] **Step 3: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_intent_schema.py -q`
Expected: FAIL — `hasattr(intent, "familiarity_ratio")` bugün True.

- [ ] **Step 4: Alanları kaldır**

1. `app/schemas/intent.py` — `PromptIntent`'ten `familiarity_ratio` ve `contexts` satırlarını sil. Docstring'e not düş: `"familiarity_ratio ve contexts kaldırıldı (2026-08-16, V2 spec §4.5): parse ediliyor ama hiç tüketilmiyorlardı; eski kayıtlar extra='ignore' ile parse olmaya devam eder."`
2. `app/services/llm/schema.py`:
   - `intent_json_schema` properties'ten `"familiarity_ratio"` ve `"contexts"` girdilerini ve required listesindeki karşılıklarını sil.
   - SYSTEM_PROMPT'taki son kuralı şuna indir: `"- discovery_ratio is how much the user wants unfamiliar music."`
   - `to_prompt_intent`'ten `familiarity_ratio=...` ve `contexts=...` satırlarını sil (`dims` değişkeni genre'lar için kalır).
3. `app/services/llm/fallback.py` — iki satırı sil.
4. Test süpürmesi: `grep -rn "familiarity_ratio\|\"contexts\"\|contexts=" apps/api/tests/` çıktısındaki HER satırı temizle:
   - Constructor dict'lerinden `"familiarity_ratio": ...` ve `"contexts": [...]` anahtarlarını sil.
   - `test_llm_schema.py`: `valid_raw`'dan iki anahtarı sil; `test_genre_and_context_enums_come_from_dimensions` testini genre-only yap (adını `test_genre_enums_come_from_dimensions` olarak değiştir, contexts satırını sil); `test_weights_and_ratios_are_clamped`'ten `familiarity_ratio` girdisini ve iddiasını sil.
   - `tests/golden_prompts.jsonl` içinde alanlar geçiyorsa satırlardan sil (tüketen test hangi alanları okuyorsa ona göre — `test_llm_golden.py`'yi oku ve uyumlu bırak).

- [ ] **Step 5: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright`
Expected: tümü PASS, pyright temiz. `grep -rn "familiarity_ratio" apps/api --include=*.py` boş dönmeli.

- [ ] **Step 6: Commit**

```bash
git add apps/api packages/domain-data
git commit -m "refactor(api): olu intent alanlari kaldirildi - familiarity_ratio, contexts

Ikisi de parse edilip hic tuketilmiyordu; eski parsed_intent_json
kayitlari extra='ignore' ile parse olmaya devam ediyor. V2 spec §4.5.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Kapsam dışı (sonraki plan)

- Aşama 2: affinity/recency'nin final skordan çıkarılması, 4 bileşenli scorer (spec §12) — bu plan bilinçli olarak V1'in 5 bileşenini koruyup reference payını üstüne bindiriyor; V2 ağırlık formülü (§5'teki 0.30+0.20s) 4 bileşenli scorer'a aittir.
- Aşama 3: `source_type`, discovery→candidate budget, WILDCARD kaynağı.
- Aşama 4+: TrackSemanticProfile, feature-level confidence, uncertainty penalty, coverage swap.
