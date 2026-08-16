# Recommendation Engine V2 — Aşama 2 (Ranking Sadeleştirme: 4 Bileşenli Scorer) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** V2 spec §29 Aşama 2: artist affinity ve recency final skordan çıkar; scorer spec §12'nin dört bileşenine (prompt_fit, taste_fit, reference_fit, novelty_fit) geçer.

**Architecture:** Aşama 1'in mekanizmaları (sürekli strength karışımı, reference pay yeniden dağıtımı) aynen korunur; yalnızca bileşen kümesi ve ağırlık setleri değişir. Bileşen/fonksiyon adları spec §12 sözlüğüne geçer (`taste_similarity→taste_fit`, `prompt_similarity→prompt_fit`, `discovery_fit→novelty_fit`). Ölü kalan profil alanları (`recent_artist_weight`, `all_time_artist_weight`) ve config anahtarları (`neutral_recency`, `epsilon`) ikinci görevde temizlenir.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, pytest, pyright. NumPy YOK; vektörler seyrek dict.

**Spec:** `docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md` (§5, §6, §12, §29 Aşama 2, §35)

## Global Constraints

- Ağırlıklar/eşikler kodda sabit DEĞİL — `packages/domain-data/scoring_config.v1.json`'da yaşar.
- Motor deterministik (eşit skorda tie-break `provider_track_id`), istisna fırlatmaz, `recommendation/` saf kalır; bileşenler [0,1].
- Aşama 1 arayüzleri korunur: `score_track(track, profile, intent, reference_vector=None)`, `score_all(..., reference_vector=None)`, `RecommendationRequest.reference_vector`, reference pay mekanizması (`(1-pay)×ağırlıklar + pay×reference_fit`, pay `config["reference"]["fit_share"] = 0.2`), sürekli strength karışımı.
- `UserProfile.artist_affinity` alanı KALIR — aday üretimi (`candidates.py:229,415`) ve tohum seçimi tüketiyor; yalnızca skor bileşeni gider.
- Yorum/docstring dili Türkçe; commit mesajları ASCII Türkçe repo geleneğinde.
- Her task sonunda: `apps/api` içinden `.venv\Scripts\python.exe -m pytest tests -q` tümü yeşil; pyright'ta YENİ hata yok (baseline: ~140 ortam kaynaklı import hatası).

## Plan kararları (spec'in çözmediği noktalar — uygulayıcı bunları veri kabul etsin)

1. **Ağırlık setleri (spec defekti çözümü):** Spec §5 formülü (`prompt 0.30+0.20s`, `taste 0.40−0.20s`) novelty 0.10 ile toplamı 1 etmiyor; §35 statik setleri ise strength modülasyonunu yok sayıyor. Karar: Aşama 1'in lerp mekanizması korunur; uçlar, canlı A/B ile kalibre edilmiş V1 setlerinin affinity+recency çıkarılıp yeniden normalize edilmiş halidir:
   - taban (V1 `taste .35 / prompt .30 / novelty .10` ÷ 0.75): `taste_fit 0.45, prompt_fit 0.40, novelty_fit 0.15`
   - strong (V1 `taste .20 / prompt .50 / novelty .15` ÷ 0.85): `taste_fit 0.25, prompt_fit 0.60, novelty_fit 0.15`
   - Orta nokta (`s=0.5` → prompt .50 / taste .35 / novelty .15) spec §35'in NO_REFERENCE setine (.50/.40/.10) yakındır; sapma config açıklamasına yazılır.
2. **taste_fit'teki bilinen-sanatçı koruması kalkar:** Eski dış koruma (`if track.artist_id not in profile.artist_affinity: nearest'i hesapla`) yalnızca affinity bileşeniyle çift sayımı önlemek içindi (DESIGN_NOTES §1.1). Affinity skordan çıkınca koruma, bilinen sanatçıyı cezalandıran gizli bir önyargıya dönüşür. Karar: dış koruma silinir; içteki kendini-atlama (`if artist_id == track.artist_id: continue`) kalır — sanatçı kendi vektörüyle eşleşip beleş 1.0 alamaz, ama zevkteki BAŞKA sanatçılara benzerliğinden puan alır.
3. **novelty_fit şimdilik 3 kademeli kalır:** Spec §16'nın 6 kademeli novelty'si `source_type` (Aşama 3) ve dinlenme sayısı verisi istiyor; bu aşamada yalnızca ad değişir.

---

### Task 1: Dört bileşenli scorer + spec sözlüğüne geçiş

**Files:**
- Modify: `packages/domain-data/scoring_config.v1.json` (weights, weights_strong_intent, description)
- Modify: `apps/api/app/services/recommendation/scoring.py`
- Modify: `apps/api/app/services/generation/pipeline.py:42-52` (`_COMPONENT_LABELS` + üstündeki yorum)
- Test: `apps/api/tests/test_recommendation_scoring.py`, `apps/api/tests/test_recommendation_engine.py:180-187`, `apps/api/tests/test_recommendation_golden.py`

**Interfaces:**
- Consumes: Aşama 1'in `score_track/score_all/reference_fit/_weights_for` yapısı (mevcut `scoring.py`)
- Produces (Task 2 ve sonraki aşamalar bunlara güvenir):
  - `taste_fit(track: CandidateTrack, profile: UserProfile) -> float`
  - `prompt_fit(track: CandidateTrack, intent: PromptIntent) -> float`
  - `novelty_fit(track: CandidateTrack, profile: UserProfile, intent: PromptIntent) -> float`
  - `reference_fit` değişmez; `artist_affinity` ve `recency_relevance` fonksiyonları SİLİNİR
  - `ScoredTrack.components` anahtarları: `{"taste_fit", "prompt_fit", "novelty_fit"}` (+ referans varsa `"reference_fit"`)
  - Config: `weights` ve `weights_strong_intent` yeni üç anahtarla; `metadata.neutral_recency` ve `epsilon` Task 2'ye kadar dokunulmadan kalır (bu görevde tüketicisi silinir ama anahtar temizliği Task 2'nin işi)

- [ ] **Step 1: Failing testleri yaz**

`tests/test_recommendation_scoring.py` — aşağıdaki DEĞİŞİKLİKLERİ yap (dosyada eski adlara 50+ referans var; bu adımda önce davranışı sabitleyen yeni/yeniden yazılmış testleri ekle, eski affinity/recency testlerini sil, kalan tüm `taste_similarity`/`prompt_similarity`/`discovery_fit` referanslarını yeni adlara çevir):

1. Import satırını güncelle:

```python
from app.services.recommendation.scoring import (
    filter_reason,
    novelty_fit,
    prompt_fit,
    score_all,
    score_track,
    taste_fit,
)
```

2. ŞU TESTLERİ SİL: `test_artist_affinity_reads_profile`, `test_recency_prefers_currently_played_artists`, `test_recency_is_low_for_old_favourites`, `test_recency_is_neutral_for_unknown_artist`.

3. `test_nearest_artist_component_is_zero_for_known_artist` testini ŞUNUNLA DEĞİŞTİR (plan kararı 2'nin kanıtı):

```python
def test_known_artist_keeps_nearest_artist_signal() -> None:
    """Affinity skordan çıkınca eski dış koruma bilinen sanatçıyı cezalandırırdı
    (V2 spec §12 + plan kararı 2): artık bilinen ve yabancı sanatçı, zevkteki
    DİĞER sanatçılara benzerliğiyle simetrik ölçülür. Kendini-atlama durur —
    sanatçı kendi vektörüyle eşleşip beleş 1.0 alamaz.
    """
    profile = UserProfile(
        taste_vector={"melancholic": 1.0},
        artist_affinity={"a1": 1.0, "a3": 0.8},
        artist_tag_vectors={"a1": {"melancholic": 1.0}, "a3": {"melancholic": 1.0}},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset({"a1", "a3"}),
    )
    tanidik = track(artist_id="a1", tags={"melancholic": 1.0})
    yabanci = track(artist_id="yeni", tags={"melancholic": 1.0})

    # tanidik a3 ile, yabanci a1/a3 ile eşleşir -> ikisi de aynı nearest'ı alır.
    assert taste_fit(tanidik, profile) == pytest.approx(taste_fit(yabanci, profile))


def test_nearest_artist_skips_self() -> None:
    """Tek sanatçılı profilde o sanatçının kendi parçası nearest'tan puan alamaz."""
    profile = UserProfile(
        taste_vector={"melancholic": 1.0},
        artist_affinity={"a1": 1.0},
        artist_tag_vectors={"a1": {"melancholic": 1.0}},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset({"a1"}),
    )
    kendi = track(artist_id="a1", tags={"melancholic": 1.0})
    yabanci = track(artist_id="yeni", tags={"melancholic": 1.0})

    assert taste_fit(kendi, profile) < taste_fit(yabanci, profile)
```

(NOT: `UserProfile` kurulumunda `recent_artist_weight`/`all_time_artist_weight` alanları Task 1'de hâlâ mevcut ve opsiyonel — yeni testlerde geçme; mevcut `PROFILE` sabitindeki bu iki satır Task 2'de silinecek, bu görevde bırak.)

4. `test_score_track_reports_all_components` testini şununla değiştir:

```python
def test_score_track_reports_four_component_vocabulary() -> None:
    """V2 spec §12: relevance = prompt_fit + taste_fit (+ reference_fit) + novelty_fit.
    Affinity ve recency burada BULUNMAZ (canlı A/B 2026-08-15: 17/25 profil çekirdeği)."""
    referanssiz = score_track(track(), PROFILE, intent())
    referansli = score_track(track(), PROFILE, intent(), reference_vector={"punk": 1.0})

    assert set(referanssiz.components) == {"taste_fit", "prompt_fit", "novelty_fit"}
    assert set(referansli.components) == {
        "taste_fit", "prompt_fit", "novelty_fit", "reference_fit",
    }
    assert 0.0 <= referanssiz.score <= 1.0
```

5. `test_strong_intent_uses_prompt_heavy_weights` testini şununla değiştir (eski kurgu affinity+recency'ye yaslanıyordu):

```python
def test_weight_blend_shifts_between_taste_and_prompt() -> None:
    """Zayıf istekte (0.1) zevk tarafı, tam güçte (1.0) prompt tarafı kazanmalı.
    Elle doğrulanmış (plan kararı 1'in setleriyle): s=0.1'de taste adayı ~0.43 vs
    prompt adayı ~0.37; s=1.0'da ~0.31 vs ~0.50."""
    profile = UserProfile(
        taste_vector={"slowcore": 1.0},
        artist_tag_vectors={},
        artist_affinity={"tanidik": 1.0},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset({"tanidik"}),
    )
    prompt_track = CandidateTrack(
        provider_track_id="p1", name="Sert", artist_id="yeni", artist_name="Yeni",
        tags={"aggressive": 1.0, "metal": 1.0}, tag_confidence=1.0,
    )
    taste_track = CandidateTrack(
        provider_track_id="t1", name="Sakin", artist_id="tanidik", artist_name="Tanıdık",
        tags={"slowcore": 1.0}, tag_confidence=1.0,
    )

    weak = intent(semantic_tags={"aggressive": 0.1})
    strong = intent(semantic_tags={"aggressive": 1.0})

    assert (
        score_track(taste_track, profile, weak).score
        > score_track(prompt_track, profile, weak).score
    ), "zayıf istekte zevk kazanmalı"
    assert (
        score_track(prompt_track, profile, strong).score
        > score_track(taste_track, profile, strong).score
    ), "güçlü istekte prompt kazanmalı"
```

6. Kalan tüm testlerde mekanik ad değişimi: `prompt_similarity(` → `prompt_fit(`, `taste_similarity(` → `taste_fit(`, `discovery_fit(` → `novelty_fit(`; docstring'lerdeki bileşen adlarını da güncelle. Bölüm başlığı yorumlarını (`# --- prompt_similarity ---` vb.) yeni adlara çevir. `test_discovery_fit_three_tiers` → `test_novelty_fit_three_tiers`.

`tests/test_recommendation_engine.py:180-187` — components kümesi iddiasını güncelle:

```python
    assert set(scored.components) == {"taste_fit", "prompt_fit", "novelty_fit"}
```

(çevresindeki test neyse ona uygun biçimde; dosyada 6 eski-ad referansının tamamını çevir.)

`tests/test_recommendation_golden.py` — 4 eski-ad referansını güncelle: `test_discovery_ratio_shifts_the_balance_toward_novel_tracks` içindeki `from app.services.recommendation.scoring import score_track` kalır; docstring'deki "discovery_fit ağırlığı 0.10 (DESIGN_NOTES §1.5)" cümlesini "novelty_fit ağırlığı 0.15 (V2 spec §12 + plan kararı 1)" yap; diğer ad geçişlerini çevir.

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_scoring.py -q`
Expected: FAIL — `ImportError: cannot import name 'taste_fit'` (eski modülde yeni adlar yok).

- [ ] **Step 3: Config'i güncelle**

`packages/domain-data/scoring_config.v1.json`:

```json
  "weights": {
    "taste_fit": 0.45,
    "prompt_fit": 0.4,
    "novelty_fit": 0.15
  },
```

```json
  "weights_strong_intent": {
    "taste_fit": 0.25,
    "prompt_fit": 0.6,
    "novelty_fit": 0.15
  },
```

`changes_from_design_notes` alanına ekle: `"Asama 2 (2026-08-16, V2 spec §12/§29): artist_affinity ve recency_relevance final skordan cikti (canli A/B 2026-08-15: guclu istekte 17/25 profil cekirdegi kaldi; affinity zaten aday uretimini yonetiyor). Yeni setler eski kalibre setlerin yeniden normalize hali (taban /0.75, strong /0.85). Spec §35 statik setlerinden sapma bilincli: §5 formulu toplam 1 etmiyor (spec defekti), lerp mekanizmasi korundu; orta nokta (~prompt .50 / taste .35 / novelty .15) §35'e yakin."`

- [ ] **Step 4: scoring.py'yi dört bileşene geçir**

1. Modül docstring'ini güncelle:

```python
"""Dört skor bileşeni (V2 spec §12): prompt_fit, taste_fit, reference_fit, novelty_fit.

Her bileşen ayrı fonksiyon: izole test edilebilsin ve Faz 6 kalibrasyonunda hangisinin
kaydığı görülebilsin. Hepsi [0,1] üretir.

`artist_affinity` ve `recency_relevance` YOK (Aşama 2): canlı A/B (2026-08-15) pasif
sinyallerin listeyi profil çekirdeğine kilitlediğini gösterdi (17/25). Affinity aday
üretiminde yaşamaya devam ediyor (candidates._top_artist_ids); recency ileride current
taste kavramına taşınacak (spec §6). `popularity_fit` de YOK: Spotify `popularity`
alanını kaldırdı (canlı ölçüm 2026-08-08), veri kaynağı yok.
"""
```

2. `taste_similarity` → `taste_fit`; dış korumayı kaldır, kendini-atlama kalsın:

```python
def taste_fit(track: CandidateTrack, profile: UserProfile) -> float:
    config = scoring_config()["taste"]
    tag_part = cosine(profile.taste_vector, track.tags)

    # Eski "bilinen sanatçıda nearest=0" koruması affinity bileşeniyle çift sayımı
    # önlemek içindi (DESIGN_NOTES §1.1). Affinity skordan çıkınca (Aşama 2) koruma,
    # bilinen sanatçıyı cezalandıran gizli önyargıya dönüşüyordu — kalktı. Kendini
    # atlama duruyor: sanatçı kendi vektörüyle eşleşip beleş 1.0 alamaz.
    nearest = 0.0
    for artist_id, vector in profile.artist_tag_vectors.items():
        if artist_id == track.artist_id:
            continue
        nearest = max(nearest, cosine(vector, track.tags))

    return config["tag_cosine_weight"] * tag_part + config["nearest_artist_weight"] * nearest
```

3. `prompt_similarity` → `prompt_fit` (gövde aynen; yalnızca ad ve iç yorumlardaki ad geçişleri).
4. `artist_affinity` ve `recency_relevance` fonksiyonlarını SİL.
5. `discovery_fit` → `novelty_fit` (gövde aynen).
6. `score_track` components sözlüğünü güncelle:

```python
    components = {
        "taste_fit": taste_fit(track, profile),
        "prompt_fit": prompt_fit(track, intent),
        "novelty_fit": novelty_fit(track, profile, intent),
    }
```

(reference bloğu, confidence çarpanı, `score_all`, `_weights_for`, `reference_fit` DEĞİŞMEZ.)

7. `taste_fit` çağıran başka üretim kodu yok; yine de doğrula: `grep -rn "taste_similarity\|prompt_similarity\|discovery_fit\|recency_relevance" apps/api/app --include=*.py` → yalnızca beklenen kalıntılar (aşağıdaki pipeline düzeltmesinden önce `_COMPONENT_LABELS`).

- [ ] **Step 5: pipeline etiketlerini güncelle**

`apps/api/app/services/generation/pipeline.py:42-52`:

```python
# Açıklamada gösterilecek bileşen sayısı. Dördünün tamamı kullanıcıya gürültü;
# en güçlü ikisi "neden bu parça" sorusunu cevaplıyor.
EXPLANATION_COMPONENTS = 2

_COMPONENT_LABELS = {
    "taste_fit": "zevkine yakın",
    "prompt_fit": "isteğine uygun",
    "novelty_fit": "keşif dengesine uygun",
    "reference_fit": "referansına benzer",
}
```

- [ ] **Step 6: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright`
Expected: tümü yeşil (golden testler dahil), pyright'ta yeni hata yok. Golden'da özellikle `test_untagged_tracks_do_not_dominate`, `test_calm_prompt_prefers_calm_catalog`, `test_artist_quota_holds_on_real_shaped_data` yeni ağırlıklarla da geçmeli — geçmiyorsa değerleri değil kurulumu incele ve DONE_WITH_CONCERNS raporla (ağırlık değerleri plan kararı 1'dir, testlere uydurulamaz).

- [ ] **Step 7: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation/scoring.py apps/api/app/services/generation/pipeline.py apps/api/tests
git commit -m "feat(api): 4 bilesenli scorer - affinity ve recency final skordan cikti

V2 spec §12/§29 Asama 2: bilesenler prompt_fit/taste_fit/reference_fit/
novelty_fit. Yeni agirlik setleri eski kalibre setlerin renormalizasyonu.
taste_fit'teki bilinen-sanatci korumasi kalkti (affinity'siz cift sayim
kalmadi), kendini-atlama duruyor.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Ölü profil alanları ve config anahtarlarının temizliği

**Files:**
- Modify: `apps/api/app/services/recommendation/models.py` (UserProfile + CandidateTrack docstring)
- Modify: `apps/api/app/services/recommendation/profile.py`
- Modify: `packages/domain-data/scoring_config.v1.json` (`metadata.neutral_recency`, `epsilon` silinir)
- Test: `apps/api/tests/test_recommendation_profile.py`, `apps/api/tests/test_recommendation_scoring.py`, `apps/api/tests/test_recommendation_golden.py`, `apps/api/tests/test_recommendation_engine.py`, `apps/api/tests/test_generation_candidates.py`, `apps/api/tests/test_generation_pipeline.py` (UserProfile kuran her yer)

**Interfaces:**
- Consumes: Task 1 sonrası `scoring.py` (recency tüketicisi yok)
- Produces: `UserProfile` alanları: `taste_vector, artist_affinity, artist_tag_vectors, known_track_ids, known_artist_ids` — `recent_artist_weight` ve `all_time_artist_weight` YOK. `build_profile` imzası değişmez.

- [ ] **Step 1: Tüketici olmadığını doğrula**

Run: `grep -rn "recent_artist_weight\|all_time_artist_weight\|neutral_recency\|config\[.epsilon.\]" apps/api/app --include=*.py`
Expected: yalnızca `models.py` (alan tanımı) ve `profile.py` (doldurma) — scoring tüketicisi Task 1'de silindi. Başka tüketici çıkarsa DUR, BLOCKED raporla.

- [ ] **Step 2: Failing test yaz** — `tests/test_recommendation_profile.py`'de recency ayrışması testini (docstring'i "recency_relevance bu ikisinin oranı..." olan, `short_term`/`long_term` ağırlıklarını ayrı ayrı doğrulayan test, ~:96-110) ŞUNUNLA değiştir:

```python
def test_profile_has_no_dead_recency_fields() -> None:
    """Aşama 2 (V2 spec §12): recency skordan çıktı; alanlar da ölü kalmasın.
    Recency ileride current-taste kavramıyla dönecek (spec §6) — o gün yeniden
    tasarlanır, bugün taşınmaz."""
    profile = build_profile([], {}, {})

    assert not hasattr(profile, "recent_artist_weight")
    assert not hasattr(profile, "all_time_artist_weight")
```

- [ ] **Step 3: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_profile.py -q`
Expected: FAIL — alanlar bugün mevcut (`hasattr` True).

- [ ] **Step 4: Alanları ve anahtarları kaldır**

1. `models.py` — `UserProfile`'dan `recent_artist_weight` ve `all_time_artist_weight` satırlarını sil. `CandidateTrack` docstring'indeki (satır ~17-20) "telafisi artist_affinity / discovery_fit / recency_relevance'ın parça düzeyinde çalışması" cümlesini şuna çevir: "telafisi novelty_fit'in parça düzeyinde, affinity'nin ise aday üretiminde çalışması (spec §4)."
2. `profile.py` — `recent`/`all_time` sözlüklerini, `short_term`/`long_term` dallanmasını ve `UserProfile(...)` kurulumundaki iki alanı sil. Modül docstring'indeki "Dönemsellik `short_term`/`long_term` ayrımıyla yakalanıyor — recency_relevance'ın tanımı da bu (DESIGN_NOTES §1.4)." cümlesini şuna çevir: "Recency skor bileşeni Aşama 2'de kaldırıldı; dönemsellik ileride current-taste kavramına taşınacak (V2 spec §6)." (DİKKAT: `snapshot.time_range` importu/`TimeRange` kullanımı başka yerde kalmıyorsa importu da temizle.)
3. `scoring_config.v1.json` — `metadata.neutral_recency` ve kök `epsilon` anahtarlarını sil (tek tüketicileri silinen `recency_relevance`'tı); `changes_from_design_notes`'a ekle: `"neutral_recency ve epsilon kaldirildi (Asama 2): tek tuketicileri recency_relevance idi."`
4. Test süpürmesi: `grep -rn "recent_artist_weight\|all_time_artist_weight\|neutral_recency" apps/api/tests` çıktısındaki her `UserProfile(...)` kurulumundan iki kwarg'ı sil (bilinen yerler: `test_recommendation_scoring.py` PROFILE + `test_weight_blend...` profili değil (orada yok), `test_recommendation_golden.py` PROFILE, `test_recommendation_engine.py:49` civarı fixture, `test_generation_candidates.py` ve `test_generation_pipeline.py` profil fixtures — grep ne bulursa). `test_recommendation_profile.py:3` docstring'indeki "taste_similarity 0.35" ifadesini "taste_fit 0.45 (taban)" yap.

- [ ] **Step 5: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright`
Expected: tümü yeşil; `grep -rn "recent_artist_weight\|all_time_artist_weight\|neutral_recency\|\"epsilon\"" apps/api --include=*.py packages/domain-data/scoring_config.v1.json` → yalnızca yeni compat testinin `hasattr` literalleri.

- [ ] **Step 6: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation apps/api/tests
git commit -m "refactor(api): olu recency alanlari ve config anahtarlari temizlendi

recent_artist_weight/all_time_artist_weight, neutral_recency ve epsilon'un
tek tuketicisi kaldirilan recency_relevance idi. Recency ileride current
taste kavramiyla donecek (V2 spec §6).

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Kapsam dışı (sonraki planlar)

- Aşama 3: `source_type`, discovery→candidate budget, WILDCARD, affinity'nin seed budget'a resmî taşınması.
- Aşama 4+: TrackSemanticProfile, feature-level confidence, uncertainty penalty (çarpan→additif), coverage swap, core/current taste ayrımı (§6) ve 6 kademeli novelty (§16).
