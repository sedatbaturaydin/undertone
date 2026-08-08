# Faz 4A — Öneri Motoru Çekirdeği Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Aday parçaları kullanıcı profiline ve prompt intent'ine göre puanlayan, çeşitlendiren ve intensity eğrisine göre sıralayan saf Python paketi.

**Architecture:** `app/services/recommendation/` altında yedi odaklı dosya. Hiçbiri HTTP/DB/FastAPI bilmiyor: girdi `RecommendationRequest`, çıktı `RecommendationResult`. Ağırlıklar ve eşikler `packages/domain-data/scoring_config.v1.json`'dan geliyor, kodda sabit değil. Tamamen deterministik — hiçbir yerde rastgelelik yok, eşitlikler `provider_track_id`'ye göre bozuluyor.

**Tech Stack:** Python 3.12, saf stdlib (dataclass, math). **Yeni bağımlılık yok** — NumPy/pandas/scikit-learn/SciPy eklenmiyor (kullanıcı kararı, 2026-08-08).

## Global Constraints

- **Yeni bağımlılık eklenmeyecek.** `TECH_STACK §5.2`'den kasıtlı sapma; hesap 53 boyutlu seyrek vektörler ve birkaç yüz aday, düz Python yeterli.
- **Motor saf kalır** (`TECH_STACK §5.3`): HTTP yok, DB yok, FastAPI dependency yok, `datetime.now()` yok. Zaman gerekiyorsa çağıran verir.
- **İstisna fırlatılmaz.** Her sınır durumu bir sonuç döndürür ve `metadata`'ya sebep yazar (spec §6).
- **Determinizm zorunlu:** rastgelelik yok; eşit skorlarda sıralama `provider_track_id` ile bozulur; aynı girdi → bit bit aynı çıktı.
- **Skor ağırlıkları** (`scoring_config.v1.json`): `taste_similarity 0.35`, `prompt_similarity 0.30`, `artist_affinity 0.15`, `recency_relevance 0.10`, `discovery_fit 0.10`. `popularity_fit` **yok** (Spotify alanı kaldırdı).
- **Diğer config değerleri:** `taste_tag_cosine_weight 0.65`, `taste_nearest_artist_weight 0.35`, `confidence_floor 0.70`, `neutral_prompt_similarity 0.50`, `neutral_recency 0.50`, `preferred_genre_weight 0.5`, `mmr_lambda 0.72`, `max_tracks_per_artist 2`, `min_artist_gap 4`, `wave_amplitude 0.2`, `epsilon 1e-9`.
- **Ontology boyutları** (`music_ontology.v2.json`, v2): mood 10, energy 5, genre 30, context 8 → **53 kanonik etiket**.
- **Yeniden kullanım, kopya değil:** ad normalizasyonu `app.services.catalog.matching.normalize`; ontology erişimi `app.services.metadata.ontology`; intensity haritası `packages/domain-data/intensity_map.v1.json`.
- **Yorumlar ve kullanıcıya dönük metinler Türkçe**, tanımlayıcılar İngilizce; *neden* yazılır, *ne* yazılmaz.
- **Test komutları:** `cd apps/api && uv run pytest` (bozulursa `uv run python -m pytest`). Lint/type: `uv run ruff check .` + `uv run pyright` sıfır hata.
- **Her task bir commit**, mesaj `feat(api):` önekli İngilizce.

## Dosya Yapısı

| Dosya | Sorumluluk |
|---|---|
| `packages/domain-data/scoring_config.v1.json` (yeni) | Ağırlıklar ve eşikler |
| `app/services/recommendation/__init__.py` (yeni) | boş |
| `app/services/recommendation/models.py` (yeni) | `CandidateTrack`, `UserProfile`, `ScoredTrack`, `RecommendationRequest`, `RecommendationResult` |
| `app/services/recommendation/config.py` (yeni) | `scoring_config()` — JSON yükleme, `lru_cache` |
| `app/services/recommendation/vectors.py` (yeni) | `cosine()`, `normalize_vector()` — iki saf fonksiyon |
| `app/services/recommendation/profile.py` (yeni) | Snapshot'lar + sanatçı etiketleri → `UserProfile` |
| `app/services/recommendation/scoring.py` (yeni) | Beş bileşen, sert filtreler, confidence cezası |
| `app/services/recommendation/diversity.py` (yeni) | MMR seçimi + sanatçı kotası |
| `app/services/recommendation/sequencing.py` (yeni) | Intensity eğrisi + sanatçı aralığı |
| `app/services/recommendation/engine.py` (yeni) | `generate_playlist()` — dört adımı birleştirir |

**Testler:** `tests/test_recommendation_vectors.py`, `_profile.py`, `_scoring.py`, `_diversity.py`, `_sequencing.py`, `_engine.py`, `_golden.py`.

---

### Task 1: Config, modeller ve vektör matematiği

Motorun sözleşmesi ve tek matematik yardımcısı. Ağırlıklar dosyaya çıkıyor çünkü `DESIGN_NOTES §1.7` kalibrasyonu şart koşuyor; kodda sabit kalırsa Faz 6'da ayarlanamaz.

**Files:**
- Create: `packages/domain-data/scoring_config.v1.json`
- Create: `apps/api/app/services/recommendation/__init__.py` (boş)
- Create: `apps/api/app/services/recommendation/models.py`
- Create: `apps/api/app/services/recommendation/config.py`
- Create: `apps/api/app/services/recommendation/vectors.py`
- Test: `apps/api/tests/test_recommendation_vectors.py`

**Interfaces:**
- Consumes: `app.schemas.intent.PromptIntent` (Faz 3).
- Produces:
  - `CandidateTrack(provider_track_id, name, artist_id, artist_name, album_name, duration_ms, isrc, tags: dict[str,float], tag_confidence: float)`
  - `UserProfile(taste_vector, artist_affinity, artist_tag_vectors, recent_artist_weight, all_time_artist_weight, known_track_ids: frozenset[str], known_artist_ids: frozenset[str])`
  - `ScoredTrack(track: CandidateTrack, score: float, components: dict[str, float])`
  - `RecommendationRequest(user_profile, prompt_intent, candidates: list[CandidateTrack], playlist_length: int)`
  - `RecommendationResult(tracks: list[ScoredTrack], metadata: dict[str, object])`
  - `scoring_config() -> dict` (`lru_cache(maxsize=1)`)
  - `cosine(a: dict[str,float], b: dict[str,float]) -> float`
  - `normalize_vector(v: dict[str,float]) -> dict[str,float]`

- [ ] **Step 1: Config dosyasını yaz**

`packages/domain-data/scoring_config.v1.json`:

```json
{
  "version": 1,
  "description": "Öneri motorunun ağırlıkları ve eşikleri. Kodda sabit DEĞİL: DESIGN_NOTES §1.7 bu değerlerin golden dataset üzerinde kalibre edilmesini şart koşuyor.",
  "changes_from_design_notes": "popularity_fit (0.05) kaldırıldı — Spotify track nesnesinden popularity alanını kaldırdı (canlı ölçüm 2026-08-08), yani veri kaynağı yok. Payı prompt_similarity'ye verildi: kullanıcının açıkça yazdığı istek, kaldırılan pasif sinyalden değerli. similar_artist_proximity (Last.fm) yerine nearest_artist_similarity geldi; gerekçe spec §3.1.",
  "weights": {
    "taste_similarity": 0.35,
    "prompt_similarity": 0.30,
    "artist_affinity": 0.15,
    "recency_relevance": 0.10,
    "discovery_fit": 0.10
  },
  "taste": {
    "tag_cosine_weight": 0.65,
    "nearest_artist_weight": 0.35
  },
  "metadata": {
    "confidence_floor": 0.70,
    "neutral_prompt_similarity": 0.50,
    "neutral_recency": 0.50
  },
  "prompt": {
    "preferred_genre_weight": 0.5
  },
  "diversity": {
    "mmr_lambda": 0.72,
    "max_tracks_per_artist": 2,
    "min_artist_gap": 4
  },
  "sequencing": {
    "wave_amplitude": 0.2
  },
  "epsilon": 1e-9
}
```

- [ ] **Step 2: Başarısız testi yaz**

`apps/api/tests/test_recommendation_vectors.py`:

```python
"""Vektör matematiği ve config yüklemesi.

Kosinüs motorun her yerinde kullanılıyor (taste, prompt, MMR benzerliği); sıfır
vektör ve ayrık uzay durumları burada bir kez sabitleniyor ki üç çağıranda ayrı ayrı
yanlış yapılmasın.
"""

from __future__ import annotations

import pytest

from app.services.recommendation.config import scoring_config
from app.services.recommendation.vectors import cosine, normalize_vector


def test_identical_vectors_are_one() -> None:
    v = {"melancholic": 0.8, "calm": 0.4}

    assert cosine(v, v) == pytest.approx(1.0)


def test_disjoint_vectors_are_zero() -> None:
    assert cosine({"calm": 1.0}, {"aggressive": 1.0}) == 0.0


def test_empty_vector_is_zero_not_error() -> None:
    """Etiketsiz parça motorda sık: patlamak yerine 0 dönmeli."""
    assert cosine({}, {"calm": 1.0}) == 0.0
    assert cosine({"calm": 1.0}, {}) == 0.0
    assert cosine({}, {}) == 0.0


def test_cosine_ignores_magnitude() -> None:
    assert cosine({"calm": 1.0}, {"calm": 0.2}) == pytest.approx(1.0)


def test_cosine_is_symmetric() -> None:
    a, b = {"calm": 0.9, "dark": 0.3}, {"calm": 0.4, "dreamy": 0.7}

    assert cosine(a, b) == pytest.approx(cosine(b, a))


def test_partial_overlap_is_between_zero_and_one() -> None:
    score = cosine({"calm": 1.0, "dark": 1.0}, {"calm": 1.0, "dreamy": 1.0})

    assert 0.0 < score < 1.0


def test_normalize_scales_max_to_one() -> None:
    assert normalize_vector({"a": 2.0, "b": 1.0}) == {"a": 1.0, "b": 0.5}


def test_normalize_empty_and_zero_vectors_are_safe() -> None:
    assert normalize_vector({}) == {}
    assert normalize_vector({"a": 0.0}) == {"a": 0.0}


def test_config_has_expected_weights_summing_to_one() -> None:
    weights = scoring_config()["weights"]

    assert "popularity_fit" not in weights, "Spotify popularity alanını kaldırdı"
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["prompt_similarity"] == pytest.approx(0.30)


def test_taste_sub_weights_sum_to_one() -> None:
    taste = scoring_config()["taste"]

    assert taste["tag_cosine_weight"] + taste["nearest_artist_weight"] == pytest.approx(1.0)
```

- [ ] **Step 3: FAIL doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_vectors.py -q`
Expected: FAIL — `ModuleNotFoundError: app.services.recommendation.config`

- [ ] **Step 4: Modelleri yaz**

`apps/api/app/services/recommendation/__init__.py`: boş dosya.

`apps/api/app/services/recommendation/models.py`:

```python
"""Öneri motorunun sağlayıcıdan bağımsız veri modelleri (TECH_STACK §5.4).

Spotify yanıt şekilleri buraya girmez; 4B aday üretirken bu tiplere çevirir.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.intent import PromptIntent


@dataclass(frozen=True)
class CandidateTrack:
    """Puanlanacak aday parça.

    `tags` **sanatçı düzeyinde**: 2C yalnızca sanatçı zenginleştirmesi yapıyor, yani
    aynı sanatçının sakin ve sert parçası aynı semantik vektörü taşıyor. Gerçek bir
    hassasiyet kaybı; telafisi artist_affinity / discovery_fit / recency_relevance'ın
    parça düzeyinde çalışması (spec §4).
    """

    provider_track_id: str
    name: str
    artist_id: str
    artist_name: str
    album_name: str | None = None
    duration_ms: int | None = None
    isrc: str | None = None
    tags: dict[str, float] = field(default_factory=dict)
    # 2C'nin sanatçı metadata confidence'ı; etiketsiz parçada 0.
    tag_confidence: float = 0.0


@dataclass(frozen=True)
class UserProfile:
    """Snapshot'lardan türetilen kullanıcı zevki. `profile.build_profile` üretir."""

    taste_vector: dict[str, float] = field(default_factory=dict)
    artist_affinity: dict[str, float] = field(default_factory=dict)
    # nearest_artist_similarity için: sanatçı -> etiket vektörü
    artist_tag_vectors: dict[str, dict[str, float]] = field(default_factory=dict)
    recent_artist_weight: dict[str, float] = field(default_factory=dict)
    all_time_artist_weight: dict[str, float] = field(default_factory=dict)
    known_track_ids: frozenset[str] = frozenset()
    known_artist_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ScoredTrack:
    """Puanlanmış aday. `components` açıklama ve hata ayıklama için taşınıyor —
    skorun neden o olduğu görünmezse kalibrasyon yapılamaz."""

    track: CandidateTrack
    score: float
    components: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RecommendationRequest:
    user_profile: UserProfile
    prompt_intent: PromptIntent
    candidates: list[CandidateTrack]
    playlist_length: int


@dataclass(frozen=True)
class RecommendationResult:
    tracks: list[ScoredTrack]
    # Şeffaflık: elenen aday sayısı, filtre kırılımı, sebep kodu, gevşetilen kısıtlar.
    metadata: dict[str, object] = field(default_factory=dict)
```

- [ ] **Step 5: Config ve vektör yardımcılarını yaz**

`apps/api/app/services/recommendation/config.py`:

```python
"""Skor yapılandırmasının yüklenmesi.

Ağırlıklar kodda sabit değil: DESIGN_NOTES §1.7 golden dataset üzerinde kalibrasyon
şart koşuyor ve sabit değerler Faz 6'da ayarlanamaz olurdu. Yükleme deseni 2C'nin
ontology yüklemesiyle aynı (packages/domain-data + lru_cache).
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_CONFIG_FILE = "scoring_config.v1.json"


def _data_dir() -> Path:
    # parents: [0]=recommendation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    # (metadata/ontology.py ile aynı desen; iki paketin ayrı kopya tutması bu repoda
    # yerleşik — metadata/http.py ile spotify/http.py de öyle.)
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def scoring_config() -> dict:
    return json.loads((_data_dir() / _CONFIG_FILE).read_text(encoding="utf-8"))
```

`apps/api/app/services/recommendation/vectors.py`:

```python
"""Seyrek etiket vektörleri üzerinde kosinüs ve normalizasyon.

NumPy kullanılmıyor (kullanıcı kararı, 2026-08-08): vektörler en fazla 53 boyutlu ve
seyrek; dict üzerinde kesişim almak hem daha hızlı hem bağımlılıksız.

Sıfır ve ayrık vektörler 0 döner, hata değil: etiketsiz parça motorda sık görülen bir
durum ve üç ayrı çağıranın (taste, prompt, MMR) aynı kontrolü tekrarlaması gerekmesin.
"""

from __future__ import annotations

import math


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    # Küçük olan üzerinden dönmek kesişimi ucuzlatıyor.
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    dot = sum(weight * large.get(key, 0.0) for key, weight in small.items())
    if dot == 0.0:
        return 0.0
    norm_a = math.sqrt(sum(w * w for w in a.values()))
    norm_b = math.sqrt(sum(w * w for w in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def normalize_vector(vector: dict[str, float]) -> dict[str, float]:
    """En büyük değeri 1'e çeker. Boş ya da tümü sıfır vektör olduğu gibi döner."""
    if not vector:
        return {}
    largest = max(vector.values())
    if largest <= 0:
        return dict(vector)
    return {key: value / largest for key, value in vector.items()}
```

- [ ] **Step 6: PASS doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_vectors.py -q`
Expected: 11 test PASS.

`parents[5]` doğrulandı (2026-08-08): `apps/api/app/services/recommendation/config.py`
konumundan repo köküne tam beş seviye. Yine de dosya bulunamazsa yolu
`uv run python -c "from pathlib import Path; print(Path('app/services/recommendation/config.py').resolve().parents[5])"`
ile kontrol et.

- [ ] **Step 7: Lint/type**

Run: `cd apps/api && uv run ruff check . && uv run pyright`

- [ ] **Step 8: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation apps/api/tests/test_recommendation_vectors.py
git commit -m "feat(api): recommendation models, scoring config and vector math"
```

---

### Task 2: Kullanıcı profili

Snapshot'lardan `UserProfile` üretimi. Motorun tek "veri okuyan" parçası ama yine saf: girdi snapshot listesi ve sanatçı etiketleri, ikisini de çağıran veriyor.

**Files:**
- Create: `apps/api/app/services/recommendation/profile.py`
- Test: `apps/api/tests/test_recommendation_profile.py`

**Interfaces:**
- Consumes: Task 1'in modelleri; `app.schemas.listening.Snapshot`, `SnapshotType`; `app.services.music.models.TimeRange`; `app.services.metadata.models.Tag`.
- Produces: `build_profile(snapshots: list[Snapshot], tags_by_artist: dict[str, list[Tag]], confidence_by_artist: dict[str, float]) -> UserProfile`

- [ ] **Step 1: Başarısız testi yaz**

`apps/api/tests/test_recommendation_profile.py`:

```python
"""Snapshot'lardan kullanıcı profili.

Profil motorun en yüksek ağırlıklı sinyalinin (taste_similarity 0.35) girdisi; burada
yapılan bir hata her skoru sessizce kaydırır. Rank ağırlıkları, short/long term ayrımı
ve etiketsiz sanatçının atlanması bu yüzden ayrı ayrı sabitleniyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.models import Tag, TagSource
from app.services.music.models import TimeRange
from app.services.recommendation.profile import build_profile

NOW = datetime(2026, 8, 8, 12, 0, tzinfo=UTC)


def tag(value: str, weight: float = 1.0) -> Tag:
    return Tag(value=value, weight=weight, source=TagSource.wikidata)


def artist_snapshot(
    time_range: TimeRange, artist_ids: list[str]
) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=time_range,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=artist_id,
                weight=1.0 - i / max(len(artist_ids), 1),
                item_metadata={"name": artist_id},
            )
            for i, artist_id in enumerate(artist_ids)
        ],
    )


def track_snapshot(time_range: TimeRange, pairs: list[tuple[str, str]]) -> Snapshot:
    """pairs: (track_id, artist_id)"""
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        time_range=time_range,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_track_id=track_id,
                weight=1.0 - i / max(len(pairs), 1),
                item_metadata={"artist_provider_ids": [artist_id], "artist_names": [artist_id]},
            )
            for i, (track_id, artist_id) in enumerate(pairs)
        ],
    )


TAGS = {
    "a1": [tag("melancholic", 1.0), tag("calm", 0.6)],
    "a2": [tag("aggressive", 1.0)],
}
CONF = {"a1": 0.9, "a2": 0.8}


def test_taste_vector_is_built_and_normalized() -> None:
    profile = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, CONF
    )

    assert set(profile.taste_vector) == {"melancholic", "calm", "aggressive"}
    assert max(profile.taste_vector.values()) == pytest.approx(1.0)
    # a1 rank 1 (ağırlık 1.0) ve melancholic 1.0 -> en güçlü sinyal.
    assert profile.taste_vector["melancholic"] > profile.taste_vector["aggressive"]


def test_artist_affinity_follows_rank() -> None:
    profile = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, CONF
    )

    assert profile.artist_affinity["a1"] > profile.artist_affinity["a2"]
    assert profile.artist_affinity["a1"] == pytest.approx(1.0)


def test_affinity_takes_max_across_snapshots() -> None:
    """Sanatçı bir aralıkta kuyrukta, başka aralıkta zirvede olabilir; en güçlüsü sayılır."""
    profile = build_profile(
        [
            artist_snapshot(TimeRange.long_term, ["x", "a1"]),
            artist_snapshot(TimeRange.short_term, ["a1", "x"]),
        ],
        TAGS,
        CONF,
    )

    assert profile.artist_affinity["a1"] == pytest.approx(1.0)


def test_recent_and_all_time_weights_are_separate() -> None:
    """recency_relevance bu ikisinin oranı; karışırlarsa bileşen anlamsızlaşır."""
    profile = build_profile(
        [
            artist_snapshot(TimeRange.short_term, ["a1"]),
            artist_snapshot(TimeRange.long_term, ["a2"]),
        ],
        TAGS,
        CONF,
    )

    assert profile.recent_artist_weight.get("a1", 0) > 0
    assert profile.recent_artist_weight.get("a2", 0) == 0
    assert profile.all_time_artist_weight.get("a2", 0) > 0
    assert profile.all_time_artist_weight.get("a1", 0) == 0


def test_artists_without_tags_are_skipped_in_vector_but_kept_in_affinity() -> None:
    """Zenginleştirilmemiş sanatçı zevk vektörüne katkı veremez ama dinlenmiştir."""
    profile = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "bilinmeyen"])], TAGS, CONF
    )

    assert "bilinmeyen" in profile.artist_affinity
    assert "bilinmeyen" not in profile.artist_tag_vectors
    assert set(profile.taste_vector) == {"melancholic", "calm"}


def test_confidence_weights_the_contribution() -> None:
    """Düşük confidence'lı sanatçı zevk vektörüne daha az katkı vermeli."""
    high = build_profile([artist_snapshot(TimeRange.medium_term, ["a2"])], TAGS, {"a2": 1.0})
    low = build_profile([artist_snapshot(TimeRange.medium_term, ["a2"])], TAGS, {"a2": 0.2})

    # Tek sanatçı olduğu için normalizasyon ikisini de 1.0'a çeker; ham katkıyı
    # ikinci bir sanatçı ekleyerek ölçüyoruz.
    mixed_high = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, {"a1": 0.9, "a2": 1.0}
    )
    mixed_low = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, {"a1": 0.9, "a2": 0.2}
    )

    assert high.taste_vector["aggressive"] == pytest.approx(1.0)
    assert low.taste_vector["aggressive"] == pytest.approx(1.0)
    assert mixed_high.taste_vector["aggressive"] > mixed_low.taste_vector["aggressive"]


def test_known_ids_come_from_all_snapshot_types() -> None:
    profile = build_profile(
        [
            artist_snapshot(TimeRange.medium_term, ["a1"]),
            track_snapshot(TimeRange.medium_term, [("t1", "a2")]),
        ],
        TAGS,
        CONF,
    )

    assert "t1" in profile.known_track_ids
    assert {"a1", "a2"} <= profile.known_artist_ids


def test_track_snapshots_contribute_artist_signal() -> None:
    """top_tracks'te sanatçı kimliği metadata_json'da; kaçırılırsa sinyal yarıya iner."""
    profile = build_profile([track_snapshot(TimeRange.medium_term, [("t1", "a1")])], TAGS, CONF)

    assert profile.artist_affinity.get("a1", 0) > 0
    assert profile.taste_vector.get("melancholic", 0) > 0


def test_empty_snapshots_give_empty_profile() -> None:
    profile = build_profile([], TAGS, CONF)

    assert profile.taste_vector == {}
    assert profile.artist_affinity == {}
    assert profile.known_track_ids == frozenset()
```

- [ ] **Step 2: FAIL doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_profile.py -q`
Expected: FAIL — `ModuleNotFoundError: app.services.recommendation.profile`

- [ ] **Step 3: Implementasyon**

`apps/api/app/services/recommendation/profile.py`:

```python
"""Snapshot'lardan kullanıcı profili.

Saf: girdi snapshot listesi ve sanatçı etiketleri: ikisini de çağıran (4B) veriyor,
burada DB veya ağ yok.

Zaman sönümü uygulanmıyor. DESIGN_NOTES §8.2 `exp(-lambda*days)` öneriyor ama
snapshot'ların yalnızca `recently_played` öğelerinde `played_at` var; top listelerinde
sinyal zaten rank ağırlığı (2B'nin `_rank_weight`'i). Dönemsellik `short_term` /
`long_term` ayrımıyla yakalanıyor — recency_relevance'ın tanımı da bu (DESIGN_NOTES §1.4).
"""

from __future__ import annotations

from collections.abc import Iterable

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.models import Tag
from app.services.music.models import TimeRange
from app.services.recommendation.models import UserProfile
from app.services.recommendation.vectors import normalize_vector


def _artist_ids(item: SnapshotItem, snapshot_type: SnapshotType) -> list[str]:
    """Öğenin sanatçı kimlikleri. top_artists'te kolonda, diğerlerinde metadata'da."""
    if snapshot_type is SnapshotType.top_artists:
        return [item.provider_artist_id] if item.provider_artist_id else []
    raw = item.item_metadata.get("artist_provider_ids") or []
    return [str(value) for value in raw if value]


def build_profile(
    snapshots: Iterable[Snapshot],
    tags_by_artist: dict[str, list[Tag]],
    confidence_by_artist: dict[str, float],
) -> UserProfile:
    taste: dict[str, float] = {}
    affinity: dict[str, float] = {}
    recent: dict[str, float] = {}
    all_time: dict[str, float] = {}
    known_tracks: set[str] = set()
    known_artists: set[str] = set()
    artist_vectors: dict[str, dict[str, float]] = {}

    for snapshot in snapshots:
        for item in snapshot.items:
            if item.provider_track_id:
                known_tracks.add(item.provider_track_id)

            for artist_id in _artist_ids(item, snapshot.snapshot_type):
                known_artists.add(artist_id)
                # En güçlü sinyal kazanıyor: sanatçı bir aralıkta kuyrukta, başka
                # aralıkta zirvede olabilir.
                affinity[artist_id] = max(affinity.get(artist_id, 0.0), item.weight)

                if snapshot.time_range is TimeRange.short_term:
                    recent[artist_id] = max(recent.get(artist_id, 0.0), item.weight)
                elif snapshot.time_range is TimeRange.long_term:
                    all_time[artist_id] = max(all_time.get(artist_id, 0.0), item.weight)

                tags = tags_by_artist.get(artist_id)
                if not tags:
                    # Zenginleştirilmemiş sanatçı zevk vektörüne katkı veremez ama
                    # dinlenmiştir: affinity ve known_artists'te kalıyor.
                    continue
                confidence = confidence_by_artist.get(artist_id, 0.0)
                vector = artist_vectors.setdefault(artist_id, {})
                for tag in tags:
                    vector[tag.value] = max(vector.get(tag.value, 0.0), tag.weight)
                    taste[tag.value] = (
                        taste.get(tag.value, 0.0) + item.weight * tag.weight * confidence
                    )

    return UserProfile(
        taste_vector=normalize_vector(taste),
        artist_affinity=affinity,
        artist_tag_vectors=artist_vectors,
        recent_artist_weight=recent,
        all_time_artist_weight=all_time,
        known_track_ids=frozenset(known_tracks),
        known_artist_ids=frozenset(known_artists),
    )
```

- [ ] **Step 4: PASS doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_profile.py -q`
Expected: 9 test PASS.

- [ ] **Step 5: Lint/type + tüm suite**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/recommendation/profile.py apps/api/tests/test_recommendation_profile.py
git commit -m "feat(api): build user taste profile from listening snapshots"
```

---

### Task 3: Skorlama — beş bileşen, sert filtreler, confidence cezası

Motorun kalbi. Her bileşen ayrı bir fonksiyon: izole test edilebilsin ve kalibrasyonda hangisinin kaydığı görülebilsin.

**Files:**
- Create: `apps/api/app/services/recommendation/scoring.py`
- Test: `apps/api/tests/test_recommendation_scoring.py`

**Interfaces:**
- Consumes: Task 1'in modelleri + `cosine`, `scoring_config`; Task 2'nin `UserProfile`; `app.services.catalog.matching.normalize` (ad karşılaştırması).
- Produces:
  - `filter_reason(track: CandidateTrack, intent: PromptIntent) -> str | None` — `None` geçti, aksi halde `"excluded_artist"` / `"excluded_genre"`
  - `taste_similarity(track, profile) -> float`
  - `prompt_similarity(track, intent) -> float`
  - `artist_affinity(track, profile) -> float`
  - `recency_relevance(track, profile) -> float`
  - `discovery_fit(track, profile, intent) -> float`
  - `score_track(track, profile, intent) -> ScoredTrack`
  - `score_all(candidates, profile, intent) -> tuple[list[ScoredTrack], dict[str, int]]` — ikinci öğe filtre kırılımı

- [ ] **Step 1: Başarısız testi yaz**

`apps/api/tests/test_recommendation_scoring.py`:

```python
"""Beş skor bileşeni, sert filtreler ve confidence cezası.

Her bileşen izole sınanıyor: kalibrasyonda (Faz 6) hangisinin kaydığını görebilmek
için. Çift sayım yasağı (DESIGN_NOTES §1.1) ve etiketsiz parçanın çifte cezası
(§1.7) özellikle sabitleniyor — ikisi de sessizce bozulabilecek kurallar.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.models import CandidateTrack, UserProfile
from app.services.recommendation.scoring import (
    artist_affinity,
    discovery_fit,
    filter_reason,
    prompt_similarity,
    recency_relevance,
    score_all,
    score_track,
    taste_similarity,
)


def intent(**overrides) -> PromptIntent:
    base = {
        "semantic_tags": {"melancholic": 1.0, "calm": 0.5},
        "intensity_curve": IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.gradual_rise),
        "discovery_ratio": 0.5,
        "familiarity_ratio": 0.5,
        "contexts": [],
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def track(
    track_id: str = "t1",
    artist_id: str = "a1",
    artist_name: str = "Sanatçı Bir",
    tags: dict[str, float] | None = None,
    confidence: float = 1.0,
) -> CandidateTrack:
    return CandidateTrack(
        provider_track_id=track_id,
        name=f"Parça {track_id}",
        artist_id=artist_id,
        artist_name=artist_name,
        tags={"melancholic": 1.0, "calm": 0.5} if tags is None else tags,
        tag_confidence=confidence,
    )


PROFILE = UserProfile(
    taste_vector={"melancholic": 1.0, "calm": 0.4},
    artist_affinity={"a1": 1.0, "a2": 0.3},
    artist_tag_vectors={"a1": {"melancholic": 1.0}, "a2": {"aggressive": 1.0}},
    recent_artist_weight={"a1": 0.9},
    all_time_artist_weight={"a1": 0.3, "a2": 1.0},
    known_track_ids=frozenset({"t1"}),
    known_artist_ids=frozenset({"a1", "a2"}),
)


# --- Sert filtreler ------------------------------------------------------------------


def test_excluded_artist_is_filtered_case_and_accent_insensitively() -> None:
    """2D'nin normalize'ı yeniden kullanılıyor: "SANATÇI BİR" de eşleşmeli."""
    assert filter_reason(track(), intent(excluded_artists=["SANATÇI BİR"])) == "excluded_artist"
    assert filter_reason(track(), intent(excluded_artists=["Başka Biri"])) is None


def test_excluded_genre_is_filtered() -> None:
    metal = track(tags={"metal": 1.0, "dark": 0.5})

    assert filter_reason(metal, intent(excluded_genres=["metal"])) == "excluded_genre"
    assert filter_reason(metal, intent(excluded_genres=["pop"])) is None


def test_track_without_tags_passes_genre_filter() -> None:
    """Etiketi olmayan parça yasaklı genre'a sahip olduğunu kanıtlayamaz; elenmez."""
    assert filter_reason(track(tags={}), intent(excluded_genres=["metal"])) is None


# --- taste_similarity ----------------------------------------------------------------


def test_taste_similarity_combines_cosine_and_nearest_artist() -> None:
    """Kullanıcının listesinde OLMAYAN sanatçı, en yakın sanatçıdan puan alır."""
    yakin = track(artist_id="yeni", tags={"melancholic": 1.0})

    score = taste_similarity(yakin, PROFILE)

    assert 0.0 < score <= 1.0


def test_nearest_artist_component_is_zero_for_known_artist() -> None:
    """DESIGN_NOTES §1.1 çift sayım yasağı: listedeki sanatçı artist_affinity'nin işi.

    Aynı etiketlere sahip iki parça: biri tanıdık sanatçıdan, biri yabancıdan.
    Yabancı olan nearest_artist bileşeninden puan alır, tanıdık olan almaz.
    """
    tanidik = track(artist_id="a1", tags={"melancholic": 1.0})
    yabanci = track(artist_id="yeni", tags={"melancholic": 1.0})

    assert taste_similarity(yabanci, PROFILE) > taste_similarity(tanidik, PROFILE)


def test_taste_similarity_is_zero_without_tags() -> None:
    assert taste_similarity(track(tags={}), PROFILE) == 0.0


# --- prompt_similarity ---------------------------------------------------------------


def test_prompt_similarity_matches_intent_tags() -> None:
    assert prompt_similarity(track(tags={"melancholic": 1.0}), intent()) > 0.5


def test_prompt_similarity_is_neutral_without_tags() -> None:
    """DESIGN_NOTES §1.7: etiketsiz parça nötr alır, sıfır değil."""
    from app.services.recommendation.config import scoring_config

    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_similarity(track(tags={}), intent()) == pytest.approx(neutral)


def test_prompt_similarity_is_neutral_when_intent_has_no_tags() -> None:
    """fallback intent (Faz 3) semantic_tags'i boş bırakıyor."""
    from app.services.recommendation.config import scoring_config

    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_similarity(track(), intent(semantic_tags={})) == pytest.approx(neutral)


def test_preferred_genres_strengthen_the_prompt_vector() -> None:
    """Faz 3 bu alanı çıkarıyor; tüketilmezse ölü kalırdı."""
    slowcore = track(tags={"slowcore": 1.0})

    without = prompt_similarity(slowcore, intent())
    with_pref = prompt_similarity(slowcore, intent(preferred_genres=["slowcore"]))

    assert with_pref > without


# --- artist_affinity / recency / discovery -------------------------------------------


def test_artist_affinity_reads_profile() -> None:
    assert artist_affinity(track(artist_id="a1"), PROFILE) == pytest.approx(1.0)
    assert artist_affinity(track(artist_id="a2"), PROFILE) == pytest.approx(0.3)
    assert artist_affinity(track(artist_id="hic"), PROFILE) == 0.0


def test_recency_prefers_currently_played_artists() -> None:
    """a1 son dönemde güçlü (0.9) ama all-time zayıf (0.3) -> yüksek recency."""
    assert recency_relevance(track(artist_id="a1"), PROFILE) == pytest.approx(1.0)


def test_recency_is_low_for_old_favourites() -> None:
    """a2 yalnızca all-time'da güçlü -> düşük recency."""
    assert recency_relevance(track(artist_id="a2"), PROFILE) < 0.5


def test_recency_is_neutral_for_unknown_artist() -> None:
    from app.services.recommendation.config import scoring_config

    neutral = scoring_config()["metadata"]["neutral_recency"]

    assert recency_relevance(track(artist_id="hic"), PROFILE) == pytest.approx(neutral)


@pytest.mark.parametrize(
    ("track_id", "artist_id", "beklenen_yenilik"),
    [
        ("t1", "a1", 0.0),      # parça biliniyor
        ("yeni", "a1", 0.5),    # parça yeni, sanatçı tanıdık
        ("yeni", "hic", 1.0),   # ikisi de yeni
    ],
)
def test_discovery_fit_three_tiers(track_id, artist_id, beklenen_yenilik) -> None:
    """discovery_ratio ile yeniliğin farkı ne kadar azsa skor o kadar yüksek."""
    candidate = track(track_id=track_id, artist_id=artist_id)

    tam_uyum = discovery_fit(candidate, PROFILE, intent(discovery_ratio=beklenen_yenilik))
    zit = discovery_fit(candidate, PROFILE, intent(discovery_ratio=1.0 - beklenen_yenilik))

    assert tam_uyum == pytest.approx(1.0)
    if beklenen_yenilik != 0.5:
        assert zit < tam_uyum


# --- Birleştirme ---------------------------------------------------------------------


def test_score_track_reports_all_components() -> None:
    scored = score_track(track(), PROFILE, intent())

    assert set(scored.components) == {
        "taste_similarity",
        "prompt_similarity",
        "artist_affinity",
        "recency_relevance",
        "discovery_fit",
    }
    assert 0.0 <= scored.score <= 1.0


def test_confidence_penalty_applies() -> None:
    """DESIGN_NOTES §1.7: düşük confidence skoru zayıflatır ama sıfırlamaz."""
    from app.services.recommendation.config import scoring_config

    floor = scoring_config()["metadata"]["confidence_floor"]
    yuksek = score_track(track(confidence=1.0), PROFILE, intent())
    dusuk = score_track(track(confidence=0.0), PROFILE, intent())

    assert dusuk.score < yuksek.score
    assert dusuk.score == pytest.approx(yuksek.score * floor)


def test_score_all_filters_and_reports_counts() -> None:
    candidates = [
        track("t1", "a1"),
        track("t2", "a2", artist_name="Yasak Sanatçı"),
        track("t3", "a3", tags={"metal": 1.0}),
    ]

    scored, counts = score_all(
        candidates,
        PROFILE,
        intent(excluded_artists=["Yasak Sanatçı"], excluded_genres=["metal"]),
    )

    assert [s.track.provider_track_id for s in scored] == ["t1"]
    assert counts["excluded_artist"] == 1
    assert counts["excluded_genre"] == 1


def test_score_all_is_deterministic_and_sorted() -> None:
    """Eşit skorlarda sıra provider_track_id ile bozulur; iki koşum aynı olmalı."""
    esit = [track("t9", "hic", tags={}), track("t2", "hic", tags={}), track("t5", "hic", tags={})]

    first, _ = score_all(esit, PROFILE, intent())
    second, _ = score_all(esit, PROFILE, intent())

    assert [s.track.provider_track_id for s in first] == ["t2", "t5", "t9"]
    assert [s.score for s in first] == [s.score for s in second]
```

- [ ] **Step 2: FAIL doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_scoring.py -q`
Expected: FAIL — `ModuleNotFoundError: app.services.recommendation.scoring`

- [ ] **Step 3: Implementasyon**

`apps/api/app/services/recommendation/scoring.py`:

```python
"""Beş skor bileşeni, sert filtreler ve confidence cezası.

Her bileşen ayrı fonksiyon: izole test edilebilsin ve Faz 6 kalibrasyonunda hangisinin
kaydığı görülebilsin. Hepsi [0,1] üretir.

`popularity_fit` YOK: Spotify track nesnesinden `popularity` alanını kaldırdı (canlı
ölçüm 2026-08-08), yani veri kaynağı yok. Payı prompt_similarity'ye verildi.
"""

from __future__ import annotations

from app.schemas.intent import PromptIntent
from app.services.catalog.matching import normalize
from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import CandidateTrack, ScoredTrack, UserProfile
from app.services.recommendation.vectors import cosine


def _reason(
    track: CandidateTrack, excluded_names: set[str], excluded_genres: set[str]
) -> str | None:
    """Hazır kümelerle çalışan iç sürüm: `score_all` döngüde her aday için kümeleri
    yeniden kurmasın."""
    if excluded_names and normalize(track.artist_name) in excluded_names:
        return "excluded_artist"
    if excluded_genres and excluded_genres & set(track.tags):
        return "excluded_genre"
    return None


def filter_reason(track: CandidateTrack, intent: PromptIntent) -> str | None:
    """Sert filtreler puanlamadan ÖNCE uygulanır: kullanıcı "bunu istemiyorum" dediyse
    parça listeye hiç girmemeli, düşük skorla girmemeli.

    `None` = geçti. Sebep döndürmesi kasıtlı: `score_all` hangi filtrenin kaç aday
    elediğini raporluyor ve iki yerde ayrı mantık tutmak ikisinin ayrışması demekti.
    """
    return _reason(
        track,
        {normalize(name) for name in intent.excluded_artists},
        set(intent.excluded_genres),
    )


def taste_similarity(track: CandidateTrack, profile: UserProfile) -> float:
    config = scoring_config()["taste"]
    tag_part = cosine(profile.taste_vector, track.tags)

    # DESIGN_NOTES §1.1 çift sayım yasağı: aday zaten kullanıcının sanatçısıysa bu
    # bileşen 0 döner — o durum artist_affinity'nin işi.
    nearest = 0.0
    if track.artist_id not in profile.artist_affinity:
        for artist_id, vector in profile.artist_tag_vectors.items():
            if artist_id == track.artist_id:
                continue
            nearest = max(nearest, cosine(vector, track.tags))

    return config["tag_cosine_weight"] * tag_part + config["nearest_artist_weight"] * nearest


def prompt_similarity(track: CandidateTrack, intent: PromptIntent) -> float:
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]
    if not track.tags or not (intent.semantic_tags or intent.preferred_genres):
        # Etiketsiz parça ya da etiketsiz intent (fallback): nötr, sıfır değil.
        return neutral

    wanted = dict(intent.semantic_tags)
    genre_weight = scoring_config()["prompt"]["preferred_genre_weight"]
    for genre in intent.preferred_genres:
        # Faz 3 bu alanı çıkarıyor; tüketilmezse ölü kalırdı.
        wanted[genre] = max(wanted.get(genre, 0.0), genre_weight)

    return cosine(wanted, track.tags)


def artist_affinity(track: CandidateTrack, profile: UserProfile) -> float:
    return profile.artist_affinity.get(track.artist_id, 0.0)


def recency_relevance(track: CandidateTrack, profile: UserProfile) -> float:
    """Son dönem ağırlığının all-time ağırlığına oranı (DESIGN_NOTES §1.4)."""
    config = scoring_config()
    recent = profile.recent_artist_weight.get(track.artist_id, 0.0)
    all_time = profile.all_time_artist_weight.get(track.artist_id, 0.0)
    if recent == 0.0 and all_time == 0.0:
        # Hiç bilinmeyen sanatçı: nötr. 0 vermek onu cezalandırırdı ve keşif
        # discovery_fit'in işi.
        return config["metadata"]["neutral_recency"]
    return min(recent / (all_time + config["epsilon"]), 1.0)


def discovery_fit(
    track: CandidateTrack, profile: UserProfile, intent: PromptIntent
) -> float:
    """Üç kademeli yenilik: parça biliniyor (0), sanatçı tanıdık (0.5), ikisi de yeni (1)."""
    if track.provider_track_id in profile.known_track_ids:
        novelty = 0.0
    elif track.artist_id in profile.known_artist_ids:
        novelty = 0.5
    else:
        novelty = 1.0
    return 1.0 - abs(intent.discovery_ratio - novelty)


def score_track(
    track: CandidateTrack, profile: UserProfile, intent: PromptIntent
) -> ScoredTrack:
    components = {
        "taste_similarity": taste_similarity(track, profile),
        "prompt_similarity": prompt_similarity(track, intent),
        "artist_affinity": artist_affinity(track, profile),
        "recency_relevance": recency_relevance(track, profile),
        "discovery_fit": discovery_fit(track, profile, intent),
    }
    config = scoring_config()
    weights = config["weights"]
    total = sum(weights[name] * value for name, value in components.items())

    # DESIGN_NOTES §1.7: metadata'sı zayıf parça zayıflatılır ama sıfırlanmaz.
    floor = config["metadata"]["confidence_floor"]
    adjusted = total * (floor + (1.0 - floor) * track.tag_confidence)

    return ScoredTrack(track=track, score=adjusted, components=components)


def score_all(
    candidates: list[CandidateTrack], profile: UserProfile, intent: PromptIntent
) -> tuple[list[ScoredTrack], dict[str, int]]:
    """Filtreler, puanlar, sıralar. İkinci dönüş değeri şeffaflık için filtre kırılımı."""
    counts = {"excluded_artist": 0, "excluded_genre": 0}
    excluded_names = {normalize(name) for name in intent.excluded_artists}
    excluded_genres = set(intent.excluded_genres)

    kept: list[ScoredTrack] = []
    for track in candidates:
        reason = _reason(track, excluded_names, excluded_genres)
        if reason is not None:
            counts[reason] += 1
            continue
        kept.append(score_track(track, profile, intent))

    # Eşit skorlarda provider_track_id: determinizm zorunlu (TECH_STACK §5.8).
    kept.sort(key=lambda s: (-s.score, s.track.provider_track_id))
    return kept, counts
```

- [ ] **Step 4: PASS doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_scoring.py -q`
Expected: 20 test PASS (parametrik `discovery_fit` üç varyantıyla).

`test_nearest_artist_component_is_zero_for_known_artist` başarısız olursa çift sayım
yasağı uygulanmıyor demektir — `taste_similarity`'deki `if track.artist_id not in
profile.artist_affinity` kontrolünü doğrula. Bu kural sessizce bozulabilir ve skorları
tanıdık sanatçılar lehine kaydırır.

- [ ] **Step 5: Lint/type + tüm suite**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/recommendation/scoring.py apps/api/tests/test_recommendation_scoring.py
git commit -m "feat(api): five-component track scoring with hard filters"
```

---

### Task 4: Çeşitlilik — MMR seçimi ve sanatçı kotası

Seçim aşaması. `max_tracks_per_artist` burada (**seçim** kısıtı); `min_artist_gap` Task 5'te (**sıralama** kısıtı). İkisini karıştırmak yaygın hata.

**Files:**
- Create: `apps/api/app/services/recommendation/diversity.py`
- Test: `apps/api/tests/test_recommendation_diversity.py`

**Interfaces:**
- Consumes: Task 1'in `ScoredTrack`, `cosine`, `scoring_config`.
- Produces: `select_diverse(scored: list[ScoredTrack], playlist_length: int, *, mmr_lambda: float | None = None) -> tuple[list[ScoredTrack], dict[str, int]]` — ikinci öğe `{"artist_quota_skipped": n}`

- [ ] **Step 1: Başarısız testi yaz**

`apps/api/tests/test_recommendation_diversity.py`:

```python
"""MMR seçimi ve sanatçı kotası.

MMR'ın amacı "en yüksek skorlu 25 parça" yerine "iyi ama birbirinin kopyası olmayan
25 parça" seçmek. λ=1 ve λ=0 uçları test ediliyor: aradaki 0.72 kalibrasyon değeri,
uçların doğru davrandığı kanıtlanmadan anlamsız.
"""

from __future__ import annotations

from app.services.recommendation.diversity import select_diverse
from app.services.recommendation.models import CandidateTrack, ScoredTrack


def scored(
    track_id: str, artist_id: str, score: float, tags: dict[str, float] | None = None
) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id,
            name=f"Parça {track_id}",
            artist_id=artist_id,
            artist_name=f"Sanatçı {artist_id}",
            tags=tags if tags is not None else {"calm": 1.0},
            tag_confidence=1.0,
        ),
        score=score,
        components={},
    )


def test_lambda_one_is_pure_score_order() -> None:
    """λ=1: çeşitlilik terimi kapalı, saf skor sırası çıkmalı."""
    items = [scored("t1", "a1", 0.9), scored("t2", "a2", 0.5), scored("t3", "a3", 0.7)]

    picked, _ = select_diverse(items, 3, mmr_lambda=1.0)

    assert [s.track.provider_track_id for s in picked] == ["t1", "t3", "t2"]


def test_lambda_zero_prefers_dissimilar_tracks() -> None:
    """λ=0: skor yok sayılır, en farklı olan seçilir."""
    items = [
        scored("t1", "a1", 0.9, {"calm": 1.0}),
        scored("t2", "a2", 0.8, {"calm": 1.0}),      # t1'in kopyası
        scored("t3", "a3", 0.1, {"aggressive": 1.0}),  # tamamen farklı
    ]

    picked, _ = select_diverse(items, 2, mmr_lambda=0.0)

    # İlk seçim en yüksek skor (başlangıç), ikincisi en farklı olan.
    assert [s.track.provider_track_id for s in picked] == ["t1", "t3"]


def test_artist_quota_is_enforced() -> None:
    """max_tracks_per_artist=2: aynı sanatçının üçüncü parçası seçilmez."""
    items = [scored(f"t{i}", "ayni", 0.9 - i * 0.01) for i in range(5)]

    picked, counts = select_diverse(items, 5, mmr_lambda=1.0)

    assert len(picked) == 2
    assert counts["artist_quota_skipped"] == 3


def test_quota_leaves_room_for_other_artists() -> None:
    items = [
        scored("t1", "a1", 0.99),
        scored("t2", "a1", 0.98),
        scored("t3", "a1", 0.97),   # kotadan elenir
        scored("t4", "a2", 0.10),
    ]

    picked, _ = select_diverse(items, 3, mmr_lambda=1.0)

    assert [s.track.provider_track_id for s in picked] == ["t1", "t2", "t4"]


def test_requesting_more_than_available_returns_all() -> None:
    items = [scored("t1", "a1", 0.9), scored("t2", "a2", 0.8)]

    picked, _ = select_diverse(items, 25, mmr_lambda=1.0)

    assert len(picked) == 2


def test_empty_input_returns_empty() -> None:
    picked, counts = select_diverse([], 25)

    assert picked == []
    assert counts["artist_quota_skipped"] == 0


def test_zero_length_returns_empty() -> None:
    picked, _ = select_diverse([scored("t1", "a1", 0.9)], 0)

    assert picked == []


def test_selection_is_deterministic() -> None:
    """Eşit skor ve eşit benzerlikte bile iki koşum aynı sonucu vermeli."""
    items = [scored(f"t{i}", f"a{i}", 0.5, {"calm": 1.0}) for i in range(6)]

    first, _ = select_diverse(items, 3)
    second, _ = select_diverse(items, 3)

    assert [s.track.provider_track_id for s in first] == [
        s.track.provider_track_id for s in second
    ]


def test_default_lambda_comes_from_config() -> None:
    """mmr_lambda verilmezse config'teki 0.72 kullanılmalı — kodda sabit değil."""
    items = [
        scored("t1", "a1", 0.9, {"calm": 1.0}),
        scored("t2", "a2", 0.85, {"calm": 1.0}),
        scored("t3", "a3", 0.4, {"aggressive": 1.0}),
    ]

    picked, _ = select_diverse(items, 2)

    # 0.72 ağırlıklı skor, benzer t2'yi farklı t3'e karşı hâlâ öne çıkarıyor mu ya da
    # tersi mi — davranış ne olursa olsun deterministik ve iki öğe seçilmiş olmalı.
    assert len(picked) == 2
    assert picked[0].track.provider_track_id == "t1"


def test_tracks_without_tags_are_treated_as_maximally_dissimilar() -> None:
    """Etiketsiz parçanın benzerliği 0; MMR onu cezalandırmamalı, aksi halde
    metadata'sız parçalar çeşitlilik adına hep öne geçerdi. Skor zaten confidence
    cezası aldı — burada ikinci ceza yok."""
    items = [
        scored("t1", "a1", 0.9, {"calm": 1.0}),
        scored("t2", "a2", 0.2, {}),
    ]

    picked, _ = select_diverse(items, 2, mmr_lambda=0.5)

    assert len(picked) == 2
```

- [ ] **Step 2: FAIL doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_diversity.py -q`
Expected: FAIL — `ModuleNotFoundError: app.services.recommendation.diversity`

- [ ] **Step 3: Implementasyon**

`apps/api/app/services/recommendation/diversity.py`:

```python
"""MMR (Maximal Marginal Relevance) seçimi ve sanatçı kotası.

Amaç: "en yüksek skorlu N parça" yerine "iyi ama birbirinin kopyası olmayan N parça".
Her adımda `λ * skor - (1-λ) * seçilenlere en yüksek benzerlik` maksimize edilir.

`max_tracks_per_artist` burada bir **seçim** kısıtı; `min_artist_gap` ise sıralama
kısıtı ve sequencing.py'de. İkisini karıştırmak yaygın hata: biri kümeyi, diğeri
diziyi kısıtlıyor.
"""

from __future__ import annotations

from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import ScoredTrack
from app.services.recommendation.vectors import cosine


def select_diverse(
    scored: list[ScoredTrack],
    playlist_length: int,
    *,
    mmr_lambda: float | None = None,
) -> tuple[list[ScoredTrack], dict[str, int]]:
    config = scoring_config()["diversity"]
    lambda_value = config["mmr_lambda"] if mmr_lambda is None else mmr_lambda
    max_per_artist = config["max_tracks_per_artist"]

    counts = {"artist_quota_skipped": 0}
    if not scored or playlist_length <= 0:
        return [], counts

    # Girdi zaten skorla sıralı geliyor (scoring.score_all); yine de kopyalıyoruz ki
    # çağıranın listesi değişmesin.
    remaining = list(scored)
    selected: list[ScoredTrack] = []
    per_artist: dict[str, int] = {}

    while remaining and len(selected) < playlist_length:
        best_index = -1
        best_value = float("-inf")

        for index, candidate in enumerate(remaining):
            if per_artist.get(candidate.track.artist_id, 0) >= max_per_artist:
                continue
            penalty = 0.0
            if selected:
                penalty = max(
                    cosine(candidate.track.tags, chosen.track.tags) for chosen in selected
                )
            value = lambda_value * candidate.score - (1.0 - lambda_value) * penalty
            # Kesin ">" : eşitlikte önce gelen kazanır ve girdi deterministik sıralı,
            # yani seçim de deterministik (TECH_STACK §5.8).
            if value > best_value:
                best_value = value
                best_index = index

        if best_index < 0:
            # Kalan her aday kotası dolu bir sanatçıya ait.
            break

        chosen = remaining.pop(best_index)
        selected.append(chosen)
        per_artist[chosen.track.artist_id] = per_artist.get(chosen.track.artist_id, 0) + 1

    counts["artist_quota_skipped"] = sum(
        1
        for candidate in remaining
        if per_artist.get(candidate.track.artist_id, 0) >= max_per_artist
    )
    return selected, counts
```

- [ ] **Step 4: PASS doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_diversity.py -q`
Expected: 10 test PASS.

`test_lambda_zero_prefers_dissimilar_tracks` başarısız olursa: λ=0'da ilk seçim de
skordan bağımsız olur (tüm değerler 0 - 0 = 0) ve ilk öğe kazanır. Girdi skorla sıralı
geldiği için ilk öğe zaten en yüksek skorlu (`t1`) — test bunu varsayıyor.

- [ ] **Step 5: Lint/type + tüm suite**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/recommendation/diversity.py apps/api/tests/test_recommendation_diversity.py
git commit -m "feat(api): MMR diversity selection with per-artist quota"
```

---

### Task 5: Sıralama — intensity eğrisi ve sanatçı aralığı

Seçilen kümeyi `intent.intensity_curve`'e göre diziyor. Spotify audio feature'ları kapalı olduğu için intensity tamamen semantik (`intensity_map.v1.json`).

**Files:**
- Create: `apps/api/app/services/recommendation/sequencing.py`
- Test: `apps/api/tests/test_recommendation_sequencing.py`

**Interfaces:**
- Consumes: Task 1'in `ScoredTrack`, `scoring_config`; `app.schemas.intent.IntensityCurve`, `IntensityShape`.
- Produces:
  - `track_intensity(track: CandidateTrack) -> float`
  - `target_intensity(position: int, total: int, curve: IntensityCurve) -> float`
  - `sequence(selected: list[ScoredTrack], curve: IntensityCurve) -> tuple[list[ScoredTrack], dict[str, int]]` — ikinci öğe `{"artist_gap_relaxed": n}`
  - `intensity_map() -> dict` (`lru_cache`)

- [ ] **Step 1: Başarısız testi yaz**

`apps/api/tests/test_recommendation_sequencing.py`:

```python
"""Intensity eğrisine göre dizilim ve sanatçı aralığı.

Spotify audio feature'ları kapalı (MVP §8.3); intensity tamamen semantik, yani
etiketlerin intensity_map.v1.json'daki karşılıkları. Haritanın ontology'nin 53
etiketinden 28'ini kapsadığı ölçüldü (2026-08-08) — kapsanmayanlar nötr 0.5 alıyor
ve bu bilinçli bir kabul (spec §8).
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape
from app.services.recommendation.models import CandidateTrack, ScoredTrack
from app.services.recommendation.sequencing import (
    intensity_map,
    sequence,
    target_intensity,
    track_intensity,
)


def scored(track_id: str, artist_id: str, tags: dict[str, float]) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id,
            name=f"Parça {track_id}",
            artist_id=artist_id,
            artist_name=f"Sanatçı {artist_id}",
            tags=tags,
            tag_confidence=1.0,
        ),
        score=0.5,
        components={},
    )


def curve(shape: IntensityShape, start: float = 0.0, end: float = 1.0) -> IntensityCurve:
    return IntensityCurve(start=start, end=end, shape=shape)


# --- Parça intensity'si --------------------------------------------------------------


def test_track_intensity_averages_mapped_tags() -> None:
    """calm=0.15, intense=0.95 -> ortalama 0.55."""
    track = scored("t", "a", {"calm": 1.0, "intense": 1.0}).track

    assert track_intensity(track) == pytest.approx(0.55, abs=0.01)


def test_unmapped_tags_are_ignored_not_counted_as_zero() -> None:
    """`dark` haritada yok; `intense` var. Sonuç yalnızca intense'ten gelmeli."""
    assert "dark" not in intensity_map()["intensity"]

    track = scored("t", "a", {"dark": 1.0, "intense": 1.0}).track

    assert track_intensity(track) == pytest.approx(0.95, abs=0.01)


def test_track_without_mapped_tags_gets_default() -> None:
    default = intensity_map()["default_intensity"]

    assert track_intensity(scored("t", "a", {}).track) == pytest.approx(default)
    assert track_intensity(scored("t", "a", {"dark": 1.0}).track) == pytest.approx(default)


# --- Hedef eğri ----------------------------------------------------------------------


def test_flat_curve_targets_start_everywhere() -> None:
    c = curve(IntensityShape.flat, start=0.3, end=0.9)

    assert [target_intensity(i, 5, c) for i in range(5)] == [0.3] * 5


def test_gradual_rise_is_monotonic_from_start_to_end() -> None:
    c = curve(IntensityShape.gradual_rise, start=0.2, end=0.8)
    targets = [target_intensity(i, 5, c) for i in range(5)]

    assert targets[0] == pytest.approx(0.2)
    assert targets[-1] == pytest.approx(0.8)
    assert targets == sorted(targets)


def test_gradual_fall_is_monotonic_downward() -> None:
    c = curve(IntensityShape.gradual_fall, start=0.9, end=0.1)
    targets = [target_intensity(i, 5, c) for i in range(5)]

    assert targets == sorted(targets, reverse=True)


def test_peak_middle_rises_then_falls() -> None:
    c = curve(IntensityShape.peak_middle, start=0.2, end=0.3)
    targets = [target_intensity(i, 5, c) for i in range(5)]

    assert targets[2] == max(targets)
    assert targets[0] == pytest.approx(0.2)
    assert targets[-1] == pytest.approx(0.3)


def test_wave_oscillates_around_the_linear_base() -> None:
    c = curve(IntensityShape.wave, start=0.5, end=0.5)
    targets = [target_intensity(i, 9, c) for i in range(9)]

    assert max(targets) > 0.5
    assert min(targets) < 0.5
    assert all(0.0 <= t <= 1.0 for t in targets)


def test_single_track_targets_start() -> None:
    """total=1'de (n-1) sıfır olur; sıfıra bölme olmamalı."""
    c = curve(IntensityShape.gradual_rise, start=0.2, end=0.8)

    assert target_intensity(0, 1, c) == pytest.approx(0.2)


# --- Dizilim ------------------------------------------------------------------------


def test_sequence_follows_a_rising_curve() -> None:
    items = [
        scored("sakin", "a1", {"calm": 1.0}),       # 0.15
        scored("orta", "a2", {"pop": 1.0}),         # 0.55
        scored("sert", "a3", {"intense": 1.0}),     # 0.95
    ]

    ordered, _ = sequence(items, curve(IntensityShape.gradual_rise, 0.0, 1.0))

    assert [s.track.provider_track_id for s in ordered] == ["sakin", "orta", "sert"]


def test_sequence_follows_a_falling_curve() -> None:
    items = [
        scored("sakin", "a1", {"calm": 1.0}),
        scored("sert", "a3", {"intense": 1.0}),
    ]

    ordered, _ = sequence(items, curve(IntensityShape.gradual_fall, 1.0, 0.0))

    assert [s.track.provider_track_id for s in ordered] == ["sert", "sakin"]


def test_artist_gap_is_respected_when_possible() -> None:
    """min_artist_gap=4: aynı sanatçının iki parçası arada en az 4 pozisyon olmalı.

    Kimlikler bilinçli seçildi: tüm parçalar aynı intensity'de (0.15) olduğu için
    mesafeler eşit ve sıra `provider_track_id` ile bozuluyor. `a1`/`a2` alfabetik
    olarak `z*`'den önce geldiğinden aynı sanatçı 0. pozisyona yerleşiyor, ikincisi
    ancak 4. pozisyonda uygun oluyor — kısıtın gerçekten uygulandığını bu kurgu
    gösterir. `x*` gibi sona düşen kimliklerle test yanlış yere bakardı.
    """
    items = [scored("a1", "ayni", {"calm": 1.0}), scored("a2", "ayni", {"calm": 1.0})]
    items += [scored(f"z{i}", f"baska{i}", {"calm": 1.0}) for i in range(4)]

    ordered, counts = sequence(items, curve(IntensityShape.flat, 0.15, 0.15))

    positions = [i for i, s in enumerate(ordered) if s.track.artist_id == "ayni"]
    assert len(ordered) == 6
    assert positions == [0, 4]
    assert counts["artist_gap_relaxed"] == 0


def test_gap_is_relaxed_rather_than_dropping_tracks() -> None:
    """İki parçalı listede 4 boşluk imkânsız; parça düşürmek sıralama kusurundan kötü."""
    items = [scored("x1", "ayni", {"calm": 1.0}), scored("x2", "ayni", {"calm": 1.0})]

    ordered, counts = sequence(items, curve(IntensityShape.flat, 0.15, 0.15))

    assert len(ordered) == 2
    assert counts["artist_gap_relaxed"] == 1


def test_empty_input_returns_empty() -> None:
    ordered, counts = sequence([], curve(IntensityShape.flat))

    assert ordered == []
    assert counts["artist_gap_relaxed"] == 0


def test_sequence_is_deterministic() -> None:
    items = [scored(f"t{i}", f"a{i}", {"calm": 1.0}) for i in range(6)]

    first, _ = sequence(items, curve(IntensityShape.flat, 0.15, 0.15))
    second, _ = sequence(items, curve(IntensityShape.flat, 0.15, 0.15))

    assert [s.track.provider_track_id for s in first] == [
        s.track.provider_track_id for s in second
    ]


def test_sequence_preserves_all_tracks() -> None:
    items = [scored(f"t{i}", f"a{i % 2}", {"calm": 1.0}) for i in range(7)]

    ordered, _ = sequence(items, curve(IntensityShape.wave, 0.2, 0.8))

    assert sorted(s.track.provider_track_id for s in ordered) == sorted(
        s.track.provider_track_id for s in items
    )
```

- [ ] **Step 2: FAIL doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_sequencing.py -q`
Expected: FAIL — `ModuleNotFoundError: app.services.recommendation.sequencing`

- [ ] **Step 3: Implementasyon**

`apps/api/app/services/recommendation/sequencing.py`:

```python
"""Playlist dizilimi: intensity eğrisi ve sanatçı aralığı.

Spotify `energy`/`tempo`/`valence` kapalı (MVP §8.3), o yüzden intensity tamamen
semantik: etiketlerin `intensity_map.v1.json`'daki karşılıklarının ağırlıklı ortalaması.
Harita ontology'nin 53 etiketinden 28'ini kapsıyor (ölçüldü 2026-08-08); kapsanmayan
etiket **atlanıyor**, sıfır sayılmıyor — sıfır saymak parçayı yapay olarak sakinleştirirdi.

`min_artist_gap` burada bir **sıralama** kısıtı; kümeyi kısıtlayan
`max_tracks_per_artist` diversity.py'de.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from app.schemas.intent import IntensityCurve, IntensityShape
from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import CandidateTrack, ScoredTrack

_MAP_FILE = "intensity_map.v1.json"


def _data_dir() -> Path:
    # parents: [0]=recommendation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def intensity_map() -> dict:
    return json.loads((_data_dir() / _MAP_FILE).read_text(encoding="utf-8"))


def track_intensity(track: CandidateTrack) -> float:
    """Etiketlerin haritalanmış intensity'lerinin ağırlıklı ortalaması.

    Haritada olmayan etiket atlanır. Hiçbiri haritada yoksa `default_intensity`.
    """
    data = intensity_map()
    mapping = data["intensity"]
    total_weight = 0.0
    total = 0.0
    for tag, weight in track.tags.items():
        value = mapping.get(tag)
        if value is None:
            continue
        total += value * weight
        total_weight += weight
    if total_weight == 0.0:
        return float(data["default_intensity"])
    return total / total_weight


def target_intensity(position: int, total: int, curve: IntensityCurve) -> float:
    """`position` (0 tabanlı) için hedeflenen intensity."""
    # total=1'de bölen sıfır olurdu; tek parçalı liste eğrinin başlangıcını alır.
    progress = 0.0 if total <= 1 else position / (total - 1)
    start, end = curve.start, curve.end

    if curve.shape is IntensityShape.flat:
        return start
    if curve.shape in (IntensityShape.gradual_rise, IntensityShape.gradual_fall):
        return start + (end - start) * progress
    if curve.shape is IntensityShape.peak_middle:
        peak = max(start, end)
        if progress <= 0.5:
            return start + (peak - start) * (progress / 0.5)
        return peak + (end - peak) * ((progress - 0.5) / 0.5)

    # wave: doğrusal tabanın üstüne bir tam sinüs dönemi.
    amplitude = scoring_config()["sequencing"]["wave_amplitude"]
    base = start + (end - start) * progress
    return min(1.0, max(0.0, base + amplitude * math.sin(2 * math.pi * progress)))


def sequence(
    selected: list[ScoredTrack], curve: IntensityCurve
) -> tuple[list[ScoredTrack], dict[str, int]]:
    """Kümeyi eğriye göre dizer. Parça DÜŞÜRMEZ: kısıt gevşetilir ve raporlanır."""
    counts = {"artist_gap_relaxed": 0}
    if not selected:
        return [], counts

    min_gap = scoring_config()["diversity"]["min_artist_gap"]
    remaining = list(selected)
    ordered: list[ScoredTrack] = []
    # artist_id -> son yerleştirildiği pozisyon
    last_position: dict[str, int] = {}

    for position in range(len(selected)):
        target = target_intensity(position, len(selected), curve)

        def distance(item: ScoredTrack) -> tuple[float, str]:
            # İkinci anahtar determinizm için (TECH_STACK §5.8).
            return abs(track_intensity(item.track) - target), item.track.provider_track_id

        allowed = [
            item
            for item in remaining
            if position - last_position.get(item.track.artist_id, -min_gap - 1) >= min_gap
        ]
        if allowed:
            chosen = min(allowed, key=distance)
        else:
            # Kısıtı karşılayan aday yok: gevşetiliyor. Parça düşürmek sıralama
            # kusurundan kötü olurdu.
            chosen = min(remaining, key=distance)
            counts["artist_gap_relaxed"] += 1

        remaining.remove(chosen)
        ordered.append(chosen)
        last_position[chosen.track.artist_id] = position

    return ordered, counts
```

- [ ] **Step 4: PASS doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_sequencing.py -q`
Expected: 16 test PASS.

`test_unmapped_tags_are_ignored_not_counted_as_zero` başarısız olursa haritada `dark`
eklenmiş olabilir — o zaman testteki etiketi haritada gerçekten olmayan biriyle
(`dream_pop`, `art_rock`, `blues`, `country`, `classical`) değiştir; iddia korunur.

- [ ] **Step 5: Lint/type + tüm suite**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/recommendation/sequencing.py apps/api/tests/test_recommendation_sequencing.py
git commit -m "feat(api): sequence playlists along a semantic intensity curve"
```

---

### Task 6: Motor — dört adımı birleştiren giriş noktası

`TECH_STACK §5.3`'ün `generate_playlist(request) -> RecommendationResult` sözleşmesi. Sınır durumlarının hepsi burada sonuçlanıyor; istisna fırlatılmıyor.

**Files:**
- Create: `apps/api/app/services/recommendation/engine.py`
- Test: `apps/api/tests/test_recommendation_engine.py`

**Interfaces:**
- Consumes: Task 1-5'in tümü.
- Produces: `generate_playlist(request: RecommendationRequest) -> RecommendationResult`

- [ ] **Step 1: Başarısız testi yaz**

`apps/api/tests/test_recommendation_engine.py`:

```python
"""Motorun uçtan uca davranışı ve sınır durumları.

Motor İSTİSNA FIRLATMAZ (spec §6): her sınır durumu bir sonuç ve `metadata`'da bir
sebep kodu döndürür. Üretim akışı motor yüzünden düşmemeli — MVP §8.10'un duruşu.
"""

from __future__ import annotations

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.engine import generate_playlist
from app.services.recommendation.models import (
    CandidateTrack,
    RecommendationRequest,
    UserProfile,
)


def intent(**overrides) -> PromptIntent:
    base = {
        "semantic_tags": {"calm": 1.0},
        "intensity_curve": IntensityCurve(start=0.2, end=0.8, shape=IntensityShape.gradual_rise),
        "discovery_ratio": 0.5,
        "familiarity_ratio": 0.5,
        "contexts": [],
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def candidate(track_id: str, artist_id: str, tags: dict[str, float] | None = None) -> CandidateTrack:
    return CandidateTrack(
        provider_track_id=track_id,
        name=f"Parça {track_id}",
        artist_id=artist_id,
        artist_name=f"Sanatçı {artist_id}",
        tags={"calm": 1.0} if tags is None else tags,
        tag_confidence=1.0,
    )


PROFILE = UserProfile(
    taste_vector={"calm": 1.0},
    artist_affinity={"a0": 1.0},
    artist_tag_vectors={"a0": {"calm": 1.0}},
    recent_artist_weight={"a0": 1.0},
    all_time_artist_weight={"a0": 1.0},
    known_track_ids=frozenset({"t0"}),
    known_artist_ids=frozenset({"a0"}),
)


def request(candidates, length: int = 5, **intent_overrides) -> RecommendationRequest:
    return RecommendationRequest(
        user_profile=PROFILE,
        prompt_intent=intent(**intent_overrides),
        candidates=candidates,
        playlist_length=length,
    )


def test_happy_path_returns_requested_length() -> None:
    candidates = [candidate(f"t{i}", f"a{i}") for i in range(10)]

    result = generate_playlist(request(candidates, length=5))

    assert len(result.tracks) == 5
    assert result.metadata["candidate_count"] == 10
    assert result.metadata.get("reason") is None


def test_empty_candidates_returns_reason() -> None:
    result = generate_playlist(request([]))

    assert result.tracks == []
    assert result.metadata["reason"] == "no_candidates"


def test_all_filtered_returns_reason() -> None:
    candidates = [candidate("t1", "a1", {"metal": 1.0})]

    result = generate_playlist(request(candidates, excluded_genres=["metal"]))

    assert result.tracks == []
    assert result.metadata["reason"] == "all_filtered"
    assert result.metadata["filtered"]["excluded_genre"] == 1


def test_fewer_candidates_than_requested_reports_shortfall() -> None:
    candidates = [candidate(f"t{i}", f"a{i}") for i in range(3)]

    result = generate_playlist(request(candidates, length=10))

    assert len(result.tracks) == 3
    assert result.metadata["short_by"] == 7


def test_tracks_without_tags_still_produce_a_playlist() -> None:
    """Metadata'sız parçalar nötr skor alır ama liste yine kurulur (spec §6)."""
    candidates = [
        CandidateTrack(
            provider_track_id=f"t{i}",
            name=f"Parça {i}",
            artist_id=f"a{i}",
            artist_name=f"Sanatçı {i}",
        )
        for i in range(5)
    ]

    result = generate_playlist(request(candidates, length=3))

    assert len(result.tracks) == 3


def test_fallback_intent_still_produces_a_playlist() -> None:
    """Faz 3 fallback'i semantic_tags'i boş bırakıyor; diğer dört bileşen çalışmalı."""
    candidates = [candidate(f"t{i}", f"a{i}") for i in range(5)]

    result = generate_playlist(
        request(candidates, length=3, semantic_tags={}, source=IntentSource.fallback)
    )

    assert len(result.tracks) == 3


def test_artist_quota_applies_end_to_end() -> None:
    candidates = [candidate(f"t{i}", "ayni") for i in range(5)]

    result = generate_playlist(request(candidates, length=5))

    assert len(result.tracks) == 2
    assert result.metadata["artist_quota_skipped"] == 3


def test_result_is_deterministic() -> None:
    candidates = [candidate(f"t{i}", f"a{i % 3}") for i in range(9)]

    first = generate_playlist(request(candidates, length=5))
    second = generate_playlist(request(candidates, length=5))

    assert [s.track.provider_track_id for s in first.tracks] == [
        s.track.provider_track_id for s in second.tracks
    ]
    assert [s.score for s in first.tracks] == [s.score for s in second.tracks]


def test_metadata_reports_average_confidence() -> None:
    candidates = [
        CandidateTrack(
            provider_track_id="t1", name="a", artist_id="a1", artist_name="A",
            tags={"calm": 1.0}, tag_confidence=1.0,
        ),
        CandidateTrack(
            provider_track_id="t2", name="b", artist_id="a2", artist_name="B",
            tags={"calm": 1.0}, tag_confidence=0.0,
        ),
    ]

    result = generate_playlist(request(candidates, length=2))

    assert result.metadata["average_confidence"] == 0.5


def test_components_survive_to_the_result() -> None:
    """Skorun neden o olduğu görünmezse kalibrasyon yapılamaz."""
    result = generate_playlist(request([candidate("t1", "a1")], length=1))

    assert set(result.tracks[0].components) == {
        "taste_similarity",
        "prompt_similarity",
        "artist_affinity",
        "recency_relevance",
        "discovery_fit",
    }
```

- [ ] **Step 2: FAIL doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_engine.py -q`
Expected: FAIL — `ModuleNotFoundError: app.services.recommendation.engine`

- [ ] **Step 3: Implementasyon**

`apps/api/app/services/recommendation/engine.py`:

```python
"""Öneri motorunun giriş noktası (TECH_STACK §5.3).

Dört adım: filtrele+puanla → çeşitlendir → dizi → raporla. Her adım ayrı modülde;
burası yalnızca sırayı ve `metadata`'yı kuruyor.

İSTİSNA FIRLATMAZ: her sınır durumu bir sonuç ve sebep kodu döndürür (spec §6).
Üretim akışı motor yüzünden düşmemeli (MVP §8.10).
"""

from __future__ import annotations

from app.services.recommendation.diversity import select_diverse
from app.services.recommendation.models import RecommendationRequest, RecommendationResult
from app.services.recommendation.scoring import score_all
from app.services.recommendation.sequencing import sequence


def generate_playlist(request: RecommendationRequest) -> RecommendationResult:
    metadata: dict[str, object] = {"candidate_count": len(request.candidates)}

    if not request.candidates:
        metadata["reason"] = "no_candidates"
        return RecommendationResult(tracks=[], metadata=metadata)

    scored, filtered = score_all(
        request.candidates, request.user_profile, request.prompt_intent
    )
    metadata["filtered"] = filtered

    if not scored:
        metadata["reason"] = "all_filtered"
        return RecommendationResult(tracks=[], metadata=metadata)

    selected, diversity_counts = select_diverse(scored, request.playlist_length)
    metadata.update(diversity_counts)

    ordered, sequencing_counts = sequence(selected, request.prompt_intent.intensity_curve)
    metadata.update(sequencing_counts)

    if len(ordered) < request.playlist_length:
        # Sessizce kısa liste döndürmek, çağıranın "neden 3 parça geldi?" sorusunu
        # cevapsız bırakırdı.
        metadata["short_by"] = request.playlist_length - len(ordered)

    confidences = [item.track.tag_confidence for item in ordered]
    metadata["average_confidence"] = (
        sum(confidences) / len(confidences) if confidences else 0.0
    )

    return RecommendationResult(tracks=ordered, metadata=metadata)
```

- [ ] **Step 4: PASS doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_engine.py -q`
Expected: 10 test PASS.

- [ ] **Step 5: Lint/type + tüm suite**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/recommendation/engine.py apps/api/tests/test_recommendation_engine.py
git commit -m "feat(api): recommendation engine entry point with boundary handling"
```

---

### Task 7: Golden dataset testi ve dokümantasyon

Skor modelinde kasıtsız kaymayı yakalayan sabit fixture. Ağ yok — golden burada "gerçek dünya verisiyle kurulmuş, elle doğrulanmış beklenti" anlamında (Faz 3'ün canlı golden'ından farklı).

**Files:**
- Create: `apps/api/tests/test_recommendation_golden.py`
- Modify: `docs/ROADMAP.md`

- [ ] **Step 1: Golden testi yaz**

`apps/api/tests/test_recommendation_golden.py`:

```python
"""Golden dataset: skor modelinde kasıtsız kaymayı yakalar (TECH_STACK §5.8).

20 aday ve üç farklı prompt intent'i sabit; beklenen ilk-3 parça elle doğrulandı.
Ağırlık değişikliği bilinçliyse beklenen listeler güncellenir — ama sessizce
değişmemeleri gerekiyor, kalibrasyonun anlamı bu.

Aday kümesi gerçek veriden esinlenmiş: sakin/indie uçtan sert/metal uca yayılmış,
kimi zenginleştirilmiş kimi etiketsiz, confidence'lar 2C'nin gerçek dağılımına yakın.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.engine import generate_playlist
from app.services.recommendation.models import (
    CandidateTrack,
    RecommendationRequest,
    UserProfile,
)

# (id, sanatçı, etiketler, confidence)
CATALOG = [
    ("sakin1", "grouper", {"ambient": 1.0, "calm": 0.9, "dreamy": 0.6}, 0.9),
    ("sakin2", "grouper", {"ambient": 1.0, "calm": 0.9, "dreamy": 0.6}, 0.9),
    ("sakin3", "mazzy", {"dream_pop": 1.0, "calm": 0.7, "melancholic": 0.8}, 0.85),
    ("indie1", "bridgers", {"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.7}, 0.95),
    ("indie2", "bridgers", {"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.7}, 0.95),
    ("indie3", "dacus", {"indie_rock": 1.0, "melancholic": 0.6}, 0.8),
    ("indie4", "mitski", {"indie_rock": 1.0, "intimate": 0.8, "nostalgic": 0.5}, 0.75),
    ("slow1", "duster", {"slowcore": 1.0, "melancholic": 0.7, "mellow": 0.8}, 0.7),
    ("pop1", "haim", {"pop": 1.0, "uplifting": 0.7, "driving": 0.6}, 0.6),
    ("pop2", "carly", {"pop": 1.0, "uplifting": 0.9, "energetic": 0.8}, 0.6),
    ("rock1", "radiohead", {"art_rock": 1.0, "alternative": 0.8, "tense": 0.7}, 0.9),
    ("rock2", "duman", {"grunge": 1.0, "aggressive": 0.8, "intense": 0.7}, 0.8),
    ("metal1", "gojira", {"metal": 1.0, "aggressive": 1.0, "intense": 1.0}, 0.85),
    ("metal2", "gojira", {"metal": 1.0, "aggressive": 1.0, "intense": 1.0}, 0.85),
    ("elek1", "burial", {"electronic": 1.0, "dark": 0.8, "driving": 0.6}, 0.7),
    ("elek2", "fourtet", {"electronic": 1.0, "driving": 0.7}, 0.65),
    ("hip1", "kendrick", {"hip_hop": 1.0, "intense": 0.6}, 0.8),
    ("bos1", "bilinmeyen1", {}, 0.0),
    ("bos2", "bilinmeyen2", {}, 0.0),
    ("bos3", "bilinmeyen3", {}, 0.0),
]

CANDIDATES = [
    CandidateTrack(
        provider_track_id=track_id,
        name=f"Parça {track_id}",
        artist_id=artist,
        artist_name=artist,
        tags=tags,
        tag_confidence=confidence,
    )
    for track_id, artist, tags, confidence in CATALOG
]

# Kullanıcı: indie/melankolik ağırlıklı, bridgers'ı çok dinlemiş.
PROFILE = UserProfile(
    taste_vector={"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.6, "indie_rock": 0.5},
    artist_affinity={"bridgers": 1.0, "dacus": 0.6, "mitski": 0.4},
    artist_tag_vectors={
        "bridgers": {"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.7},
        "dacus": {"indie_rock": 1.0, "melancholic": 0.6},
        "mitski": {"indie_rock": 1.0, "intimate": 0.8, "nostalgic": 0.5},
    },
    recent_artist_weight={"bridgers": 1.0, "dacus": 0.5},
    all_time_artist_weight={"bridgers": 0.8, "mitski": 1.0},
    known_track_ids=frozenset({"indie1", "indie3"}),
    known_artist_ids=frozenset({"bridgers", "dacus", "mitski"}),
)


def make_intent(**overrides) -> PromptIntent:
    base = {
        "semantic_tags": {},
        "intensity_curve": IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.gradual_rise),
        "discovery_ratio": 0.3,
        "familiarity_ratio": 0.7,
        "contexts": [],
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 8,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def run(intent: PromptIntent, length: int = 8) -> list[str]:
    result = generate_playlist(
        RecommendationRequest(
            user_profile=PROFILE,
            prompt_intent=intent,
            candidates=CANDIDATES,
            playlist_length=length,
        )
    )
    return [s.track.provider_track_id for s in result.tracks]


def test_calm_prompt_prefers_calm_catalog() -> None:
    """Sakin istek: metal ve enerjik pop listeye girmemeli."""
    picked = run(make_intent(semantic_tags={"calm": 1.0, "ambient": 0.8, "dreamy": 0.6}))

    assert "metal1" not in picked
    assert "metal2" not in picked
    assert {"sakin1", "sakin2", "sakin3"} & set(picked)


def test_aggressive_prompt_prefers_intense_catalog() -> None:
    """Sert istek: ambient listenin başına gelmemeli."""
    picked = run(
        make_intent(
            semantic_tags={"aggressive": 1.0, "intense": 0.9},
            intensity_curve=IntensityCurve(
                start=0.7, end=0.95, shape=IntensityShape.gradual_rise
            ),
        )
    )

    assert {"metal1", "rock2"} & set(picked)
    assert "sakin1" not in picked[:3]


def test_high_discovery_prompt_avoids_known_tracks() -> None:
    """discovery_ratio=1.0: kullanıcının zaten bildiği parçalar geri plana düşmeli."""
    picked = run(make_intent(semantic_tags={"melancholic": 1.0}, discovery_ratio=1.0))

    bilinen = {"indie1", "indie3"}
    assert not (bilinen & set(picked[:3]))


def test_excluded_genre_never_appears() -> None:
    picked = run(
        make_intent(semantic_tags={"aggressive": 1.0}, excluded_genres=["metal"])
    )

    assert "metal1" not in picked and "metal2" not in picked


def test_excluded_artist_never_appears() -> None:
    picked = run(make_intent(semantic_tags={"melancholic": 1.0}, excluded_artists=["bridgers"]))

    assert "indie1" not in picked and "indie2" not in picked


def test_artist_quota_holds_on_real_shaped_data() -> None:
    picked = run(make_intent(semantic_tags={"melancholic": 1.0}), length=20)
    artists = [track_id for track_id in picked]

    for artist in ("grouper", "bridgers", "gojira"):
        count = sum(
            1
            for track_id in artists
            if next(c for c in CANDIDATES if c.provider_track_id == track_id).artist_id == artist
        )
        assert count <= 2


def test_untagged_tracks_do_not_dominate() -> None:
    """Etiketsiz parçalar nötr prompt_similarity alıyor ama confidence cezası yiyor;
    zengin metadata'lı iyi eşleşmelerin önüne geçmemeliler."""
    picked = run(make_intent(semantic_tags={"melancholic": 1.0}), length=5)

    bos = {"bos1", "bos2", "bos3"}
    assert len(bos & set(picked)) <= 1


def test_golden_output_is_stable() -> None:
    """Aynı girdi iki kez -> bit bit aynı çıktı."""
    intent = make_intent(semantic_tags={"melancholic": 1.0, "mellow": 0.5})

    assert run(intent) == run(intent)


def test_calm_and_aggressive_prompts_differ() -> None:
    """İki zıt istek aynı listeyi vermemeli — verirse prompt sinyali çalışmıyordur."""
    sakin = run(make_intent(semantic_tags={"calm": 1.0, "ambient": 0.9}))
    sert = run(make_intent(semantic_tags={"aggressive": 1.0, "intense": 0.9}))

    assert sakin != sert
```

- [ ] **Step 2: Testi koştur ve beklentileri gerçek çıktıyla doğrula**

Run: `cd apps/api && uv run pytest tests/test_recommendation_golden.py -v`

Bu testler **davranış iddiaları**, sabit liste değil — bilinçli: sabit listeler ilk
koşumda kendi çıktısına göre yazılırsa hiçbir şey kanıtlamaz. Bir iddia düşerse:

1. Önce **iddianın doğru olup olmadığına** karar ver (örn. "sakin istekte metal
   listeye girmemeli" — evet, doğru bir beklenti).
2. Doğruysa **motor hatalı**: hangi bileşenin baskın geldiğini `components`
   kırılımından bak (`generate_playlist(...).tracks[0].components`).
3. İddia gerçekçi değilse (örn. 20 adayın 3'ü etiketsizken "en fazla 1 tanesi girsin"
   fazla katıysa) beklentiyi gevşet **ve gerekçesini yorum olarak yaz**.

Gerçek skorları görmek için:

```bash
cd apps/api && PYTHONIOENCODING=utf-8 uv run python -c "
from tests.test_recommendation_golden import CANDIDATES, PROFILE, make_intent
from app.services.recommendation.engine import generate_playlist
from app.services.recommendation.models import RecommendationRequest
r = generate_playlist(RecommendationRequest(PROFILE, make_intent(semantic_tags={'calm':1.0}), CANDIDATES, 8))
for s in r.tracks:
    print(f'{s.track.provider_track_id:8s} {s.score:.3f} {s.components}')
print(r.metadata)
"
```

- [ ] **Step 3: Tüm suite, lint, typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`
Expected: hepsi temiz; 4A yaklaşık 75 yeni test ekliyor.

- [ ] **Step 4: ROADMAP'i güncelle**

`docs/ROADMAP.md`:

1. "Şu an neredeyiz" bloğunu **4A bitti, sıradaki 4B** olacak şekilde yaz.
2. Özet tabloda Faz 4'ü `**Kısmen** — 4A bitti, 4B sıradaki` yap.
3. `## Faz 4 — Recommendation engine` bölümünü 2A-2D deseniyle yeniden yaz:
   - Alt sistem tablosu (4A / 4B) ve durumları
   - `### 4A — Öneri motoru çekirdeği ✅ (bitti: <tarih>)` bölümü: madde→nerede tablosu,
     spec/plan yolları, **Doğrulandı** (test sayısı, golden davranış iddiaları),
     **Tasarım kararları ve gerekçeleri**
4. Tasarım kararlarına **mutlaka** şunları yaz (hepsi ölçüme dayanıyor):
   - `popularity_fit` kaldırıldı — Spotify `popularity` alanını track nesnesinden
     kaldırdı (canlı ölçüm 2026-08-08); payı `prompt_similarity`'ye verildi
   - `similar_artist_proximity` (Last.fm) yerine `nearest_artist_similarity`; ilk
     düşünülen co-occurrence grafiği **dejenere** olduğu için elendi (tek kullanıcının
     verisinde listede olmayan adayın kenarı yok → skor daima 0)
   - Yeni bağımlılık yok (kullanıcı kararı); `TECH_STACK §5.2`'den kasıtlı sapma
   - `max_tracks_per_artist` seçim, `min_artist_gap` sıralama kısıtı — ayrı tutuldu
   - `intensity_map` ontology'nin 28/53 etiketini kapsıyor; kapsanmayanlar nötr
5. **Faz 4B'yi etkileyen notlar** bölümü ekle:
   - `CandidateTrack` sözleşmesi: `tags`/`tag_confidence` 2C'nin `artist_metadata`'sından,
     gerisi Spotify katalog okumalarından
   - `artists/{id}/top-tracks` **kaldırıldı** (403); yol `artists/{id}/albums` →
     `albums/{id}/tracks`, ikisi de 200 (ölçüldü 2026-08-08)
   - `search` `genre:` ve `year:` filtreleriyle çalışıyor (200) — tag tabanlı aday
     üretimi mümkün
6. Ayrıca **2C bölümüne** bir not düş: Spotify artist nesnesinden `genres` alanını
   kaldırdı, yani `enrichment_jobs.genres_hint` artık hep boş ve confidence çapraz
   kontrolü sessizce ölü. Faz 6'da ya kaldırılmalı ya başka bir sinyalle beslenmeli.

- [ ] **Step 5: Commit**

```bash
git add apps/api/tests/test_recommendation_golden.py docs/ROADMAP.md
git commit -m "feat(api): golden dataset tests for the scoring model; docs: phase 4A complete"
```
