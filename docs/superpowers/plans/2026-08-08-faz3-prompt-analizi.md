# Faz 3 — Prompt Analizi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kullanıcının serbest metnini OpenAI structured output ile kontrollü bir `PromptIntent`'e çevirip `generation_requests.parsed_intent_json`'a yazmak; hata/anahtarsızlık durumunda deterministik fallback ile üretimi ayakta tutmak.

**Architecture:** Yeni `app/services/llm/` paketi mevcut sağlayıcı desenini izler: endpoint yalnızca `PromptInterpreter` Protocol'ünü bilir, `OpenAIPromptInterpreter` düz httpx ile konuşur, OpenAI'nin yanıt şekli sınırın dışına çıkmaz. LLM'e giden JSON Schema çalışma anında `music_ontology.v2.json`'dan kurulur (53 etiketlik enum — model ontology dışı etiket üretemez). Rate limit LLM çağrısından önce, süreç içi kayan pencereyle.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, httpx (yeni bağımlılık YOK), OpenAI chat completions + strict json_schema, model `gpt-4.1-mini` (config).

## Global Constraints

- **Yeni bağımlılık eklenmeyecek** — `openai` SDK kullanılmıyor, düz httpx (kullanıcı kararı, 2026-08-08).
- **Model:** `LLM_MODEL` boşsa kod varsayılanı `gpt-4.1-mini` (kullanıcı kararı). `.env.example`'a `LLM_MODEL=gpt-4.1-mini` yazılır.
- **LLM'e giden tek metin kullanıcının kendi prompt'u.** Dinleme verisinden sanatçı/parça adı asla gitmez (Spotify ToS §IV.2.1.a). Ham prompt loglanmaz.
- **`interpret` hata fırlatmaz:** her hata yolu `source="fallback"` intent'e düşer (spec §2, §6). Endpoint'te LLM'e özgü `except` yok.
- **Sabitler:** `LLM_TIMEOUT_SECONDS = 15.0`, retry: 429/5xx'te **tek** deneme (`Retry-After`'a saygı, tavan 10 sn), `RATE_LIMIT = 5` istek / `WINDOW = 60.0` sn, sanatçı listesi ≤ 10 öğe, öğe ≤ 100 karakter, `playlist_length` kıskacı `[10, 50]`, intensity shape enum: `flat|gradual_rise|gradual_fall|peak_middle|wave`.
- **Yorumlar/kullanıcı metinleri Türkçe**, tanımlayıcılar İngilizce; *neden* yazılır, *ne* yazılmaz.
- **Test komutları:** `cd apps/api && uv run pytest` (bozulursa `uv run python -m pytest`). Lint/type: `uv run ruff check .` + `uv run pyright` sıfır hata.
- **Her task bir commit**, mesajlar `feat(api):`/`docs:` önekli İngilizce.
- Golden canlı test `OPENAI_LIVE=1` olmadan **her zaman skip** — normal suite ağa çıkmaz (2C/2D dersleri).

## Dosya Yapısı

| Dosya | Sorumluluk |
|---|---|
| `app/schemas/intent.py` (yeni) | `IntentSource`, `IntensityShape`, `IntensityCurve`, `PromptIntent` |
| `app/services/llm/__init__.py` (yeni) | boş |
| `app/services/llm/protocols.py` (yeni) | `PromptInterpreter` |
| `app/services/llm/fallback.py` (yeni) | `fallback_intent(playlist_length)` |
| `app/services/llm/schema.py` (yeni) | `intent_json_schema()`, `to_prompt_intent()`, `SYSTEM_PROMPT` |
| `app/services/llm/errors.py` (yeni) | `LLMResponseInvalid` |
| `app/services/llm/openai.py` (yeni) | `OpenAIPromptInterpreter` |
| `app/core/ratelimit.py` (yeni) | `SlidingWindowLimiter` |
| `app/schemas/generation.py` (değişir) | `Generation.parsed_intent` |
| `app/repositories/sql.py` (değişir) | `parsed_intent_json` yaz/oku |
| `app/api/dependencies.py` (değişir) | `get_prompt_interpreter`, `PromptInterpreterDep` |
| `app/api/v1/generations.py` (değişir) | rate limit + interpret + intent'li stub |
| `app/core/config.py` (değişir) | LLM blok yorumu "Faz 4" → "Faz 3" |
| `apps/api/.env.example` (değişir) | `LLM_MODEL=gpt-4.1-mini` |
| Testler | `tests/test_intent_schema.py`, `test_llm_schema.py`, `test_llm_openai.py`, `test_ratelimit.py`, `test_generations.py` (genişler), `test_repositories.py` (genişler), `tests/golden_prompts.jsonl` + `test_llm_golden.py` |

---

### Task 1: `PromptIntent` şeması ve deterministik fallback

**Files:**
- Create: `apps/api/app/schemas/intent.py`
- Create: `apps/api/app/services/llm/__init__.py` (boş)
- Create: `apps/api/app/services/llm/fallback.py`
- Test: `apps/api/tests/test_intent_schema.py`

**Interfaces:**
- Produces:
  - `IntentSource` StrEnum: `openai`, `fallback`
  - `IntensityShape` StrEnum: `flat`, `gradual_rise`, `gradual_fall`, `peak_middle`, `wave`
  - `IntensityCurve(start: float, end: float, shape: IntensityShape)` — start/end `ge=0, le=1`
  - `PromptIntent(semantic_tags: dict[str,float], intensity_curve, discovery_ratio, familiarity_ratio, contexts: list[str], preferred_genres: list[str], excluded_genres: list[str], reference_artists: list[str], excluded_artists: list[str], playlist_length: int, source: IntentSource)`
  - `fallback_intent(playlist_length: int) -> PromptIntent`

- [ ] **Step 1: Başarısız testi yaz** — `apps/api/tests/test_intent_schema.py`:

```python
"""PromptIntent şeması ve deterministik fallback.

Fallback'in şekli bir sözleşme: `semantic_tags` boş kalmalı ki `prompt_similarity`
nötr skora düşsün (MVP §8.6), ve `source` işareti olmadan MVP §11'in "LLM parse hata
oranı" metriği ölçülemez.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.llm.fallback import fallback_intent


def test_fallback_is_neutral_and_marked() -> None:
    intent = fallback_intent(25)

    assert intent.source is IntentSource.fallback
    assert intent.semantic_tags == {}
    assert intent.intensity_curve.shape is IntensityShape.flat
    assert intent.intensity_curve.start == intent.intensity_curve.end == 0.5
    assert intent.discovery_ratio == pytest.approx(0.3)
    assert intent.familiarity_ratio == pytest.approx(0.7)
    assert intent.contexts == []
    assert intent.preferred_genres == []
    assert intent.reference_artists == []
    assert intent.playlist_length == 25


def test_fallback_clamps_playlist_length() -> None:
    """İstek katmanı 10-50 doğruluyor ama fallback tek başına da güvenli olmalı."""
    assert fallback_intent(3).playlist_length == 10
    assert fallback_intent(500).playlist_length == 50


def test_intensity_bounds_are_enforced() -> None:
    with pytest.raises(ValidationError):
        IntensityCurve(start=-0.1, end=0.5, shape=IntensityShape.flat)
    with pytest.raises(ValidationError):
        IntensityCurve(start=0.5, end=1.1, shape=IntensityShape.flat)


def test_intent_roundtrips_through_json() -> None:
    """`parsed_intent_json` kolonuna yazılıp geri okunacak; kayıpsız olmalı."""
    intent = fallback_intent(30)

    again = PromptIntent.model_validate(intent.model_dump(mode="json"))

    assert again == intent
```

- [ ] **Step 2: FAIL doğrula** — `cd apps/api && uv run pytest tests/test_intent_schema.py -q` → `ModuleNotFoundError: app.schemas.intent`

- [ ] **Step 3: Implementasyon** — `apps/api/app/schemas/intent.py`:

```python
"""Prompt analizi çıktısının şeması.

`TECH_STACK §6.4`'ün şeması, spec'te gerekçelenen sapmalarla: `source` alanı (LLM'li
üretimle fallback'i ayırt etmeden MVP §11 metrikleri ölçülemez) ve `shape`'in enum
olması (tüketicisi Faz 4'ün sıralaması; serbest string orada eşlenemezdi).

Bu model hem API yanıtında (`Generation.parsed_intent`) hem `parsed_intent_json`
kolonunda yaşıyor; LLM'e giden şema BU DEĞİL — o, strict modun kısıtlarına göre
`app/services/llm/schema.py`'de ayrıca kurulur.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class IntentSource(StrEnum):
    openai = "openai"
    fallback = "fallback"


class IntensityShape(StrEnum):
    flat = "flat"
    gradual_rise = "gradual_rise"
    gradual_fall = "gradual_fall"
    peak_middle = "peak_middle"
    wave = "wave"


class IntensityCurve(BaseModel):
    start: float = Field(ge=0, le=1)
    end: float = Field(ge=0, le=1)
    shape: IntensityShape


class PromptIntent(BaseModel):
    # Kanonik ontology etiketi -> [0,1] ağırlık. Anahtarlar yalnızca
    # music_ontology.v2.json'daki 53 etiketten gelebilir; bunu üretim tarafında
    # LLM şemasının enum'u, savunma olarak da schema.py'nin dönüşümü garanti eder.
    semantic_tags: dict[str, float]
    intensity_curve: IntensityCurve
    discovery_ratio: float = Field(ge=0, le=1)
    familiarity_ratio: float = Field(ge=0, le=1)
    contexts: list[str]
    preferred_genres: list[str]
    excluded_genres: list[str]
    reference_artists: list[str]
    excluded_artists: list[str]
    playlist_length: int = Field(ge=10, le=50)
    source: IntentSource
```

`apps/api/app/services/llm/__init__.py`: boş dosya.

`apps/api/app/services/llm/fallback.py`:

```python
"""Deterministik fallback intent.

Üç yol buraya düşer: sağlayıcı hatası/zaman aşımı (retry sonrası), şema ihlali,
anahtar yokluğu. Üretim akışı LLM yüzünden düşmez (MVP §8.10): nötr intent'le devam
eder. `semantic_tags` bilinçli boş — prompt_similarity nötr skora düşsün (MVP §8.6).
"""

from __future__ import annotations

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent


def fallback_intent(playlist_length: int) -> PromptIntent:
    return PromptIntent(
        semantic_tags={},
        intensity_curve=IntensityCurve(start=0.5, end=0.5, shape=IntensityShape.flat),
        discovery_ratio=0.3,
        familiarity_ratio=0.7,
        contexts=[],
        preferred_genres=[],
        excluded_genres=[],
        reference_artists=[],
        excluded_artists=[],
        playlist_length=max(10, min(playlist_length, 50)),
        source=IntentSource.fallback,
    )
```

- [ ] **Step 4: PASS doğrula** — `uv run pytest tests/test_intent_schema.py -q`
- [ ] **Step 5: Lint/type** — `uv run ruff check . && uv run pyright`
- [ ] **Step 6: Commit** — `git add apps/api/app/schemas/intent.py apps/api/app/services/llm apps/api/tests/test_intent_schema.py && git commit -m "feat(api): PromptIntent schema and deterministic fallback"`

---

### Task 2: Ontology'den LLM şeması ve yanıt dönüşümü

**Files:**
- Create: `apps/api/app/services/llm/schema.py`
- Test: `apps/api/tests/test_llm_schema.py`

**Interfaces:**
- Consumes: Task 1'in tipleri; `app.services.metadata.ontology.load_ontology()` (`.dimensions: dict[str, list[str]]`, `.aliases: dict[str, str]`), `canonical_tags() -> frozenset[str]`, `normalize(raw: str) -> str`.
- Produces:
  - `intent_json_schema() -> dict` — strict uyumlu tam şema (`@lru_cache(maxsize=1)`)
  - `to_prompt_intent(raw: dict, *, default_length: int) -> PromptIntent` — doğrular, kıskaçlar, `source="openai"` işaretler; kurtarılamaz bozuklukta `LLMResponseInvalid` fırlatır
  - `SYSTEM_PROMPT: str`
  - `LLMResponseInvalid` (`app/services/llm/errors.py` içinde, bu task'ta yaratılır)

- [ ] **Step 1: Başarısız testi yaz** — `apps/api/tests/test_llm_schema.py`:

```python
"""LLM şeması ontology'den kurulur ve yanıt dönüşümü savunmalıdır.

Şemanın enum'ları koda gömülü DEĞİL: ontology değişince şema kendiliğinden değişmeli
(spec §3 — iki kopya ayrışamaz). Dönüşüm katmanı, "model şemaya uydu" varsayımına
güvenmez: 2D'nin dersi, dış sistemin sözleşmesinin bizim varsayımımız olmadığı.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntentSource
from app.services.llm.errors import LLMResponseInvalid
from app.services.llm.schema import SYSTEM_PROMPT, intent_json_schema, to_prompt_intent
from app.services.metadata.ontology import canonical_tags, load_ontology


def valid_raw(**overrides) -> dict:
    raw = {
        "semantic_tags": [
            {"tag": "melancholic", "weight": 0.85},
            {"tag": "slowcore", "weight": 0.6},
        ],
        "intensity_curve": {"start": 0.2, "end": 0.55, "shape": "gradual_rise"},
        "discovery_ratio": 0.4,
        "familiarity_ratio": 0.6,
        "contexts": ["walking"],
        "preferred_genres": ["slowcore"],
        "excluded_genres": [],
        "reference_artists": ["Phoebe Bridgers"],
        "excluded_artists": [],
        "playlist_length": None,
    }
    raw.update(overrides)
    return raw


# --- Şema üretimi ------------------------------------------------------------------


def test_schema_is_strict_compatible() -> None:
    """Strict mod: her nesnede additionalProperties=false ve tüm alanlar required."""

    def walk(node: dict) -> None:
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for child in node["properties"].values():
                walk(child)
        for child in node.get("anyOf", []):
            walk(child)
        if "items" in node:
            walk(node["items"])

    walk(intent_json_schema())


def test_tag_enum_comes_from_ontology() -> None:
    schema = intent_json_schema()
    tag_enum = schema["properties"]["semantic_tags"]["items"]["properties"]["tag"]["enum"]

    assert set(tag_enum) == set(canonical_tags())
    assert len(tag_enum) == len(set(tag_enum))


def test_genre_and_context_enums_come_from_dimensions() -> None:
    schema = intent_json_schema()
    dims = load_ontology().dimensions

    assert set(schema["properties"]["preferred_genres"]["items"]["enum"]) == set(dims["genre"])
    assert set(schema["properties"]["excluded_genres"]["items"]["enum"]) == set(dims["genre"])
    assert set(schema["properties"]["contexts"]["items"]["enum"]) == set(dims["context"])


def test_playlist_length_is_nullable() -> None:
    """Strict mod tüm alanları zorunlu kılar; opsiyonellik integer|null ile ifade edilir."""
    prop = intent_json_schema()["properties"]["playlist_length"]

    assert prop == {"type": ["integer", "null"]}


def test_system_prompt_mentions_both_languages() -> None:
    assert "Turkish" in SYSTEM_PROMPT and "English" in SYSTEM_PROMPT


# --- Dönüşüm ve savunma --------------------------------------------------------------


def test_valid_raw_converts_and_is_marked_openai() -> None:
    intent = to_prompt_intent(valid_raw(), default_length=25)

    assert intent.source is IntentSource.openai
    assert intent.semantic_tags == {"melancholic": 0.85, "slowcore": 0.6}
    assert intent.intensity_curve.shape.value == "gradual_rise"
    assert intent.reference_artists == ["Phoebe Bridgers"]
    assert intent.playlist_length == 25  # null -> istekteki değer


def test_explicit_playlist_length_wins_and_is_clamped() -> None:
    assert to_prompt_intent(valid_raw(playlist_length=40), default_length=25).playlist_length == 40
    assert to_prompt_intent(valid_raw(playlist_length=99), default_length=25).playlist_length == 50


def test_duplicate_tag_keeps_max_weight() -> None:
    raw = valid_raw(
        semantic_tags=[{"tag": "calm", "weight": 0.3}, {"tag": "calm", "weight": 0.9}]
    )

    assert to_prompt_intent(raw, default_length=25).semantic_tags == {"calm": 0.9}


def test_unknown_tag_falls_to_alias_then_dropped() -> None:
    """Enum sayesinde normalde ölü yol; savunma olarak alias -> at-ve-logla sırası."""
    raw = valid_raw(
        semantic_tags=[
            {"tag": "melancholy", "weight": 0.8},   # alias: melancholic
            {"tag": "vaporwave", "weight": 0.5},    # eşleşmez: atılır
        ]
    )

    intent = to_prompt_intent(raw, default_length=25)

    assert intent.semantic_tags == {"melancholic": 0.8}


def test_weights_and_ratios_are_clamped() -> None:
    raw = valid_raw(
        semantic_tags=[{"tag": "calm", "weight": 1.7}],
        discovery_ratio=-0.2,
        familiarity_ratio=1.4,
    )

    intent = to_prompt_intent(raw, default_length=25)

    assert intent.semantic_tags == {"calm": 1.0}
    assert intent.discovery_ratio == 0.0
    assert intent.familiarity_ratio == 1.0


def test_artist_lists_are_sanitized() -> None:
    raw = valid_raw(reference_artists=["", "  ", "x" * 300] + [f"a{i}" for i in range(20)])

    artists = to_prompt_intent(raw, default_length=25).reference_artists

    assert len(artists) == 10
    assert all(0 < len(a) <= 100 for a in artists)
    assert artists[0] == "x" * 100  # kırpılmış ama atılmamış


def test_unknown_shape_falls_back_to_flat() -> None:
    raw = valid_raw(intensity_curve={"start": 0.2, "end": 0.5, "shape": "zigzag"})

    assert to_prompt_intent(raw, default_length=25).intensity_curve.shape.value == "flat"


def test_missing_required_field_raises_invalid() -> None:
    raw = valid_raw()
    del raw["intensity_curve"]

    with pytest.raises(LLMResponseInvalid):
        to_prompt_intent(raw, default_length=25)


def test_non_dict_raises_invalid() -> None:
    with pytest.raises(LLMResponseInvalid):
        to_prompt_intent(["liste"], default_length=25)  # type: ignore[arg-type]
```

- [ ] **Step 2: FAIL doğrula** — `uv run pytest tests/test_llm_schema.py -q` → import hatası

- [ ] **Step 3: Implementasyon** — önce `apps/api/app/services/llm/errors.py`:

```python
"""LLM katmanının iç hataları. Protocol sınırının dışına çıkmazlar:
`interpret` bunları yakalayıp fallback intent'e çevirir."""

from __future__ import annotations


class LLMResponseInvalid(Exception):
    """Yanıt JSON'u şemaya uydurulamıyor; kurtarma yok, fallback var."""
```

Sonra `apps/api/app/services/llm/schema.py`:

```python
"""LLM'e giden JSON Schema ve yanıtın PromptIntent'e dönüşümü.

Şemanın enum'ları çalışma anında music_ontology.v2.json'dan kurulur — ontology
değişince şema kendiliğinden değişir, iki kopya ayrışamaz (spec §3).

Strict modun iki kısıtı şekli belirliyor: serbest sözlük yasak (additionalProperties
false zorunlu) → semantic_tags {tag, weight} dizisi; tüm alanlar zorunlu → opsiyonel
playlist_length "integer | null". Sayısal min/max strict modda ZORLANMAZ; kıskaçlama
bu yüzden dönüşümde yapılır.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.llm.errors import LLMResponseInvalid
from app.services.metadata.ontology import canonical_tags, load_ontology, normalize

logger = logging.getLogger(__name__)

MAX_ARTISTS = 10
MAX_ARTIST_CHARS = 100

SYSTEM_PROMPT = (
    "You turn a music playlist request into a structured intent object.\n"
    "The request may be in Turkish or English.\n"
    "Rules:\n"
    "- Extract only what the user actually expressed; never invent artists, "
    "genres or constraints they did not mention.\n"
    "- semantic_tags weights are in [0,1] and mean how central that quality is "
    "to the request.\n"
    "- reference_artists / excluded_artists only if the user named them.\n"
    "- playlist_length only if the user asked for a specific track count, "
    "otherwise null.\n"
    "- intensity_curve describes how the playlist's energy should move from "
    "start to end.\n"
    "- discovery_ratio is how much the user wants unfamiliar music; "
    "familiarity_ratio how much they want familiar music."
)


def _enum_array(values: list[str]) -> dict:
    return {"type": "array", "items": {"type": "string", "enum": list(values)}}


@lru_cache(maxsize=1)
def intent_json_schema() -> dict:
    dims = load_ontology().dimensions
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "semantic_tags": {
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
            "intensity_curve": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "shape": {
                        "type": "string",
                        "enum": [shape.value for shape in IntensityShape],
                    },
                },
                "required": ["start", "end", "shape"],
            },
            "discovery_ratio": {"type": "number"},
            "familiarity_ratio": {"type": "number"},
            "contexts": _enum_array(dims["context"]),
            "preferred_genres": _enum_array(dims["genre"]),
            "excluded_genres": _enum_array(dims["genre"]),
            "reference_artists": {"type": "array", "items": {"type": "string"}},
            "excluded_artists": {"type": "array", "items": {"type": "string"}},
            "playlist_length": {"type": ["integer", "null"]},
        },
        "required": [
            "semantic_tags",
            "intensity_curve",
            "discovery_ratio",
            "familiarity_ratio",
            "contexts",
            "preferred_genres",
            "excluded_genres",
            "reference_artists",
            "excluded_artists",
            "playlist_length",
        ],
    }


def _clamp(value: object, lo: float = 0.0, hi: float = 1.0) -> float:
    try:
        return max(lo, min(float(value), hi))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return lo


def _canonical_tag(raw_tag: str) -> str | None:
    """Kanonik ise aynen; değilse alias'tan; o da yoksa None (çağıran atar-loglar)."""
    if raw_tag in canonical_tags():
        return raw_tag
    return load_ontology().aliases.get(normalize(raw_tag))


def _tags_to_dict(items: object) -> dict[str, float]:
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
        # Yinelenen etikette en yüksek ağırlık kazanır (spec §4 sapma 3).
        tags[canonical] = max(tags.get(canonical, 0.0), weight)
    return tags


def _clean_artists(items: object) -> list[str]:
    cleaned: list[str] = []
    for item in items if isinstance(items, list) else []:
        name = str(item).strip()[:MAX_ARTIST_CHARS]
        if name:
            cleaned.append(name)
        if len(cleaned) >= MAX_ARTISTS:
            break
    return cleaned


def _known_values(items: object, allowed: list[str]) -> list[str]:
    seen: list[str] = []
    for item in items if isinstance(items, list) else []:
        if item in allowed and item not in seen:
            seen.append(item)
    return seen


def to_prompt_intent(raw: dict, *, default_length: int) -> PromptIntent:
    """LLM yanıtını doğrular ve `PromptIntent`'e çevirir.

    Enum'lu şema sayesinde çoğu dal normalde ölü; yine de uygulanır çünkü "model
    şemaya uydu" varsayımı dış sisteme ait (2D'nin dersi).
    """
    if not isinstance(raw, dict):
        raise LLMResponseInvalid("yanıt bir JSON nesnesi değil")

    try:
        curve_raw = raw["intensity_curve"]
        shape_raw = str(curve_raw.get("shape", ""))
        try:
            shape = IntensityShape(shape_raw)
        except ValueError:
            logger.warning("Bilinmeyen intensity shape, flat'e düşüldü: %s", shape_raw)
            shape = IntensityShape.flat

        length_raw = raw.get("playlist_length")
        length = int(length_raw) if length_raw is not None else default_length
        dims = load_ontology().dimensions

        return PromptIntent(
            semantic_tags=_tags_to_dict(raw["semantic_tags"]),
            intensity_curve=IntensityCurve(
                start=_clamp(curve_raw.get("start")),
                end=_clamp(curve_raw.get("end")),
                shape=shape,
            ),
            discovery_ratio=_clamp(raw["discovery_ratio"]),
            familiarity_ratio=_clamp(raw["familiarity_ratio"]),
            contexts=_known_values(raw["contexts"], dims["context"]),
            preferred_genres=_known_values(raw["preferred_genres"], dims["genre"]),
            excluded_genres=_known_values(raw["excluded_genres"], dims["genre"]),
            reference_artists=_clean_artists(raw["reference_artists"]),
            excluded_artists=_clean_artists(raw["excluded_artists"]),
            playlist_length=max(10, min(length, 50)),
            source=IntentSource.openai,
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise LLMResponseInvalid(f"yanıt şemaya uydurulamadı: {exc}") from exc
```

- [ ] **Step 4: PASS doğrula** — `uv run pytest tests/test_llm_schema.py -q`
- [ ] **Step 5: Lint/type + tüm suite** — `uv run pytest -q && uv run ruff check . && uv run pyright`
- [ ] **Step 6: Commit** — `git add apps/api/app/services/llm apps/api/tests/test_llm_schema.py && git commit -m "feat(api): ontology-driven LLM schema and defensive intent conversion"`

---

### Task 3: `OpenAIPromptInterpreter` (httpx)

**Files:**
- Create: `apps/api/app/services/llm/protocols.py`
- Create: `apps/api/app/services/llm/openai.py`
- Test: `apps/api/tests/test_llm_openai.py`

**Interfaces:**
- Consumes: Task 1-2'nin tümü.
- Produces:
  - `PromptInterpreter` Protocol: `async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent`
  - `OpenAIPromptInterpreter(api_key: str, model: str, *, prefer_ipv4: bool = False, transport: httpx.AsyncBaseTransport | None = None)`
  - Sabitler: `LLM_TIMEOUT_SECONDS = 15.0`, `API_URL = "https://api.openai.com/v1/chat/completions"`

- [ ] **Step 1: Başarısız testi yaz** — `apps/api/tests/test_llm_openai.py`:

```python
"""OpenAI yorumlayıcısının sözleşmesi: hata fırlatmaz, fallback'e düşer.

Bu testler MockTransport ile OpenAI'nin sözleşmesini DEĞİL bizim davranışımızı
kanıtlar (2D'nin dersi); sözleşme golden canlı testte (`test_llm_golden.py`) ölçülür.
"""

from __future__ import annotations

import json

import httpx

from app.schemas.intent import IntentSource
from app.services.llm.openai import OpenAIPromptInterpreter

RAW_OK = {
    "semantic_tags": [{"tag": "melancholic", "weight": 0.8}],
    "intensity_curve": {"start": 0.2, "end": 0.5, "shape": "gradual_rise"},
    "discovery_ratio": 0.4,
    "familiarity_ratio": 0.6,
    "contexts": ["late_night"],
    "preferred_genres": [],
    "excluded_genres": [],
    "reference_artists": [],
    "excluded_artists": [],
    "playlist_length": None,
}


def completion(payload: dict) -> dict:
    return {
        "choices": [{"message": {"content": json.dumps(payload)}}],
        "usage": {"prompt_tokens": 900, "completion_tokens": 120},
    }


def make(handler) -> OpenAIPromptInterpreter:
    return OpenAIPromptInterpreter(
        "sk-test", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )


async def test_success_builds_openai_intent() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode()))
        return httpx.Response(200, json=completion(RAW_OK))

    intent = await make(handler).interpret("hüzünlü gece yürüyüşü", playlist_length=25)

    assert intent.source is IntentSource.openai
    assert intent.semantic_tags == {"melancholic": 0.8}

    body = seen[0]
    assert body["model"] == "gpt-4.1-mini"
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    # Kullanıcı metni yalnızca user mesajında; sistem talimatı ayrı.
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user"]
    assert body["messages"][1]["content"] == "hüzünlü gece yürüyüşü"


async def test_provider_500_falls_back_after_single_retry() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={})

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.fallback
    assert intent.playlist_length == 25
    assert calls == 2  # ilk deneme + tek retry


async def test_429_retries_once_with_retry_after() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json=completion(RAW_OK))

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.openai
    assert calls == 2


async def test_network_error_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    intent = await make(handler).interpret("x", playlist_length=30)

    assert intent.source is IntentSource.fallback
    assert intent.playlist_length == 30


async def test_malformed_json_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "bu json değil {"}}], "usage": {}},
        )

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.fallback


async def test_schema_violation_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=completion({"yanlis": "sekil"}))

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.fallback
```

- [ ] **Step 2: FAIL doğrula** — `uv run pytest tests/test_llm_openai.py -q`

- [ ] **Step 3: Implementasyon** — `apps/api/app/services/llm/protocols.py`:

```python
"""Prompt yorumlama arayüzü (TECH_STACK §6.2).

Endpoint'ler yalnızca bu Protocol'ü bilir; sağlayıcının yanıt şekli sınırın dışına
çıkmaz. `AnthropicPromptInterpreter`/Gemini eklenirse aynı imzayla gelir ve geçiş
golden set ölçümüyle yapılır (§6.3).
"""

from __future__ import annotations

from typing import Protocol

from app.schemas.intent import PromptIntent


class PromptInterpreter(Protocol):
    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        """Serbest metni intent'e çevirir.

        Hata fırlatmaz: sağlayıcı hatası / zaman aşımı / şema ihlalinde
        `source="fallback"` işaretli deterministik intent döner — üretim akışı LLM
        yüzünden düşmez (MVP §8.10).
        """
        ...
```

`apps/api/app/services/llm/openai.py`:

```python
"""OpenAI chat completions üzerinden prompt yorumlama.

Düz httpx (kullanıcı kararı, 2026-08-08): yeni bağımlılık yok, Spotify/MusicBrainz/
Wikidata istemcileriyle aynı zaman aşımı/IPv4/test deseni. İstemci kurulumu
spotify/http.py'dekiyle aynı gerekçeyle yerel: paketler arası import sınırı korunuyor
(metadata/http.py de aynı nedenle kendi kopyasını taşıyor).

Loglanan şey user metni DEĞİL (TECH_STACK §6.5): model, token sayıları, süre, sonuç.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx

from app.schemas.intent import PromptIntent
from app.services.llm.errors import LLMResponseInvalid
from app.services.llm.fallback import fallback_intent
from app.services.llm.schema import SYSTEM_PROMPT, intent_json_schema, to_prompt_intent

logger = logging.getLogger(__name__)

API_URL = "https://api.openai.com/v1/chat/completions"

# p50 ≤ 5 sn bütçesini LLM domine ediyor (DESIGN_NOTES §2.1); 15 sn sert tavan,
# aşımı fallback'e düşer, kullanıcıyı süresiz bekletmez.
LLM_TIMEOUT_SECONDS = 15.0

# 429'daki Retry-After tavanı: kullanıcı senkron bekliyor, daha fazlası bekletilemez.
_MAX_RETRY_AFTER_SECONDS = 10.0


class OpenAIPromptInterpreter:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        timeout = httpx.Timeout(LLM_TIMEOUT_SECONDS)
        if self._transport is not None:
            return httpx.AsyncClient(timeout=timeout, headers=headers, transport=self._transport)
        if not self._prefer_ipv4:
            return httpx.AsyncClient(timeout=timeout, headers=headers)
        # AF_INET'e indirger; AAAA zaman aşımı beklenmez (ROADMAP "Ortam notu").
        return httpx.AsyncClient(
            timeout=timeout,
            headers=headers,
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )

    def _body(self, prompt: str) -> dict:
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "prompt_intent",
                    "strict": True,
                    "schema": intent_json_schema(),
                },
            },
        }

    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        started = time.monotonic()
        try:
            payload = await self._call_with_single_retry(prompt)
            raw = json.loads(payload["choices"][0]["message"]["content"])
            intent = to_prompt_intent(raw, default_length=playlist_length)
        except (httpx.HTTPError, LLMResponseInvalid, KeyError, IndexError,
                TypeError, json.JSONDecodeError) as exc:
            logger.warning(
                "LLM intent üretilemedi, fallback: %s (%.1f sn)",
                type(exc).__name__,
                time.monotonic() - started,
            )
            return fallback_intent(playlist_length)

        usage = payload.get("usage") or {}
        logger.info(
            "llm intent: model=%s girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return intent

    async def _call_with_single_retry(self, prompt: str) -> dict:
        """429/5xx'te tek deneme daha; ikinci başarısızlıkta hata çağırana çıkar
        (interpret fallback'e çevirir)."""
        body = self._body(prompt)
        for attempt in (0, 1):
            async with self._client() as client:
                response = await client.post(API_URL, json=body)
            if response.status_code == httpx.codes.OK:
                return response.json()
            retryable = response.status_code == 429 or response.status_code >= 500
            if attempt == 1 or not retryable:
                raise httpx.HTTPStatusError(
                    f"OpenAI {response.status_code} döndü",
                    request=response.request,
                    response=response,
                )
            if response.status_code == 429:
                raw = response.headers.get("Retry-After", "1")
                try:
                    delay = float(raw)
                except ValueError:
                    delay = 1.0
                await asyncio.sleep(min(max(delay, 0.0), _MAX_RETRY_AFTER_SECONDS))
        raise AssertionError("erişilemez")  # for döngüsü her yolda return/raise eder
```

- [ ] **Step 4: PASS doğrula** — `uv run pytest tests/test_llm_openai.py -q`
- [ ] **Step 5: Lint/type + tüm suite** — `uv run pytest -q && uv run ruff check . && uv run pyright`
- [ ] **Step 6: Commit** — `git add apps/api/app/services/llm apps/api/tests/test_llm_openai.py && git commit -m "feat(api): OpenAI prompt interpreter over httpx with fallback"`

---

### Task 4: Kayan pencereli rate limiter

**Files:**
- Create: `apps/api/app/core/ratelimit.py`
- Test: `apps/api/tests/test_ratelimit.py`

**Interfaces:**
- Produces: `SlidingWindowLimiter(limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic)`, `allow(key: str) -> bool`

- [ ] **Step 1: Başarısız testi yaz** — `apps/api/tests/test_ratelimit.py`:

```python
"""Kayan pencereli, süreç içi rate limiter.

LLM maliyet sigortası (TECH_STACK §6.5). Süreç içi olması bilinçli: dev-mode tek
süreç; gerçek dağıtık limit Faz 6'nın işi. Saat enjekte edilir — testler uyumaz.
"""

from __future__ import annotations

from app.core.ratelimit import SlidingWindowLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make() -> tuple[SlidingWindowLimiter, FakeClock]:
    clock = FakeClock()
    return SlidingWindowLimiter(limit=5, window_seconds=60.0, clock=clock), clock


def test_allows_up_to_limit_then_blocks() -> None:
    limiter, _ = make()

    assert [limiter.allow("u1") for _ in range(6)] == [True] * 5 + [False]


def test_window_slides() -> None:
    limiter, clock = make()
    for _ in range(5):
        limiter.allow("u1")
    assert limiter.allow("u1") is False

    clock.now += 61.0

    assert limiter.allow("u1") is True


def test_partial_expiry_frees_partial_budget() -> None:
    limiter, clock = make()
    limiter.allow("u1")            # t=1000
    clock.now += 30.0
    for _ in range(4):
        limiter.allow("u1")        # t=1030, pencere dolu
    assert limiter.allow("u1") is False

    clock.now += 31.0              # t=1061: yalnızca ilk kayıt düştü

    assert limiter.allow("u1") is True
    assert limiter.allow("u1") is False


def test_users_are_isolated() -> None:
    limiter, _ = make()
    for _ in range(5):
        limiter.allow("u1")

    assert limiter.allow("u2") is True


def test_blocked_attempt_does_not_consume_budget() -> None:
    """Reddedilen istek pencereye yazılmaz; yoksa spam kullanıcı süresiz kilitlenir."""
    limiter, clock = make()
    for _ in range(5):
        limiter.allow("u1")
    for _ in range(100):
        limiter.allow("u1")        # hepsi red; pencereye girmemeli

    clock.now += 61.0

    assert limiter.allow("u1") is True
```

- [ ] **Step 2: FAIL doğrula** — `uv run pytest tests/test_ratelimit.py -q`

- [ ] **Step 3: Implementasyon** — `apps/api/app/core/ratelimit.py`:

```python
"""Süreç içi, kullanıcı başına kayan pencereli sınırlayıcı.

LLM çağrısının maliyet sigortası (TECH_STACK §6.5). Süreç içi olması bilinçli:
dev-mode tek süreçte koşuyor, ≤25 kullanıcı var; yeniden başlatmada sıfırlanması
kabul edilebilir. Çok süreçli gerçek rate limiting Faz 6'nın işi.

Saat enjekte edilebilir: testler uyumadan pencere kaydırır (2C'nin token bucket
testleriyle aynı yaklaşım).
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(
        self,
        limit: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._events: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        """Bütçe varsa kaydeder ve True döner; yoksa KAYDETMEDEN False.

        Reddedilen istek pencereye yazılmaz — yazılsaydı sürekli deneyen kullanıcı
        bütçesi hiç boşalmadan süresiz kilitlenirdi.
        """
        now = self._clock()
        events = self._events.setdefault(key, deque())
        while events and now - events[0] >= self._window:
            events.popleft()
        if len(events) >= self._limit:
            return False
        events.append(now)
        return True
```

- [ ] **Step 4: PASS doğrula** — `uv run pytest tests/test_ratelimit.py -q`
- [ ] **Step 5: Lint/type** — `uv run ruff check . && uv run pyright`
- [ ] **Step 6: Commit** — `git add apps/api/app/core/ratelimit.py apps/api/tests/test_ratelimit.py && git commit -m "feat(api): per-user sliding window rate limiter"`

---

### Task 5: Intent kalıcılığı — `Generation.parsed_intent`

**Files:**
- Modify: `apps/api/app/schemas/generation.py` (`Generation`'a alan)
- Modify: `apps/api/app/repositories/sql.py` (`create` yazar, `_to_schema` okur)
- Test: `apps/api/tests/test_repositories.py` (mevcut dosyaya eklenir)

**Interfaces:**
- Consumes: Task 1'in `PromptIntent`, `fallback_intent`.
- Produces: `Generation.parsed_intent: PromptIntent | None = None` — bellek içi repo nesneyle taşır (değişiklik gerekmez), SQL repo `parsed_intent_json` kolonuna `model_dump(mode="json")` yazar, okurken `model_validate` eder.

- [ ] **Step 1: Başarısız testi yaz** — `tests/test_repositories.py`'ye ekle (dosyanın mevcut import ve fixture'larını kullan; `TEST_DATABASE_URL` yoksa SQL testi `requires_db` ile atlanır — dosyadaki mevcut desen):

Dosyanın mevcut yardımcıları kullanılıyor — adları doğrulandı: `USER_A` (satır 40),
`make_generation(prompt=...)` (satır 51), bellek içi `repos` fixture'ı
`(users, generations)` döndürür (satır 83), SQL fixture'ı `sql_repos`
`(SqlUserRepository, SqlGenerationRepository)` döndürür (satır 380). Yeni fixture yazma.

```python
async def test_parsed_intent_survives_memory_roundtrip(repos) -> None:
    from app.services.llm.fallback import fallback_intent

    _, generations = repos
    generation = make_generation()
    generation.parsed_intent = fallback_intent(25)

    await generations.create(USER_A, generation)
    found = await generations.get(USER_A, generation.id)

    assert found is not None
    assert found.parsed_intent is not None
    assert found.parsed_intent.source.value == "fallback"


@requires_db
async def test_parsed_intent_survives_sql_roundtrip(sql_repos) -> None:
    """JSONB kolonuna yazılıp Pydantic'e geri yükleniyor — tip kaybı yok."""
    from app.services.llm.fallback import fallback_intent

    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    generation = make_generation()
    generation.parsed_intent = fallback_intent(30)

    await generations.create(USER_A, generation)
    found = await generations.get(USER_A, generation.id)

    assert found is not None
    assert found.parsed_intent == generation.parsed_intent
```

- [ ] **Step 2: FAIL doğrula** — `uv run pytest tests/test_repositories.py -q` → `parsed_intent` alanı yok hatası

- [ ] **Step 3: Implementasyon** — `app/schemas/generation.py`: import bloğuna `from app.schemas.intent import PromptIntent` ekle; `Generation` sınıfına (`is_stub` alanından önce):

```python
    # Faz 3: LLM'in (ya da fallback'in) çıkardığı intent. Faz 4 bunu okuyacak;
    # API yanıtında da taşınıyor ki uçtan uca doğrulama tarayıcıdan yapılabilsin.
    parsed_intent: PromptIntent | None = None
```

`app/repositories/sql.py` — `SqlGenerationRepository.create` içinde `GenerationRequest(...)` kurulumuna alan ekle:

```python
            parsed_intent_json=(
                generation.parsed_intent.model_dump(mode="json")
                if generation.parsed_intent is not None
                else None
            ),
```

`_to_schema` içinde `Generation(...)` kurulumuna:

```python
        parsed_intent=(
            PromptIntent.model_validate(row.parsed_intent_json)
            if row.parsed_intent_json
            else None
        ),
```

ve dosyanın import'una `from app.schemas.intent import PromptIntent`.

- [ ] **Step 4: PASS doğrula** — `uv run pytest tests/test_repositories.py tests/test_generations.py -q`
- [ ] **Step 5: Lint/type + tüm suite** — `uv run pytest -q && uv run ruff check . && uv run pyright`
- [ ] **Step 6: Commit** — `git add apps/api/app/schemas/generation.py apps/api/app/repositories/sql.py apps/api/tests/test_repositories.py && git commit -m "feat(api): persist parsed intent on generations"`

---

### Task 6: Endpoint bağlama — rate limit + interpret + config

**Files:**
- Modify: `apps/api/app/api/dependencies.py` (`get_prompt_interpreter`, `PromptInterpreterDep`)
- Modify: `apps/api/app/api/v1/generations.py`
- Modify: `apps/api/app/core/config.py` (LLM blok yorumu "Faz 4" → "Faz 3")
- Modify: `apps/api/.env.example` (`LLM_MODEL=gpt-4.1-mini`)
- Modify: `apps/api/tests/conftest.py` (autouse limiter sıfırlama — Step 1'in sonunda)
- Test: `apps/api/tests/test_generations.py` (mevcut dosyaya eklenir)

**Interfaces:**
- Consumes: Task 1-5'in tümü.
- Produces:
  - `get_prompt_interpreter(settings) -> PromptInterpreter | None` — `openai_api_key` boşsa `None`
  - `PromptInterpreterDep = Annotated[PromptInterpreter | None, Depends(get_prompt_interpreter)]`
  - `DEFAULT_LLM_MODEL = "gpt-4.1-mini"` (dependencies.py'de)
  - `generations.py`'de modül seviyesi `_limiter = SlidingWindowLimiter(limit=5, window_seconds=60.0)`

- [ ] **Step 1: Başarısız testleri yaz** — `tests/test_generations.py`'ye ekle (mevcut `client`/`auth_headers` fixture'ları; `app.dependency_overrides` deseni conftest'teki gibi):

```python
# --- Faz 3: intent ve rate limit ---------------------------------------------------


def test_generation_without_key_gets_fallback_intent(client, auth_headers) -> None:
    """Anahtarsız `pnpm api:dev` çalışmaya devam eder (Faz 1'den beri süren ilke):
    interpreter None -> fallback intent, üretim yine 201."""
    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "hüzünlü bir şey"}
    )

    assert response.status_code == 201
    intent = response.json()["parsed_intent"]
    assert intent is not None
    assert intent["source"] == "fallback"
    assert intent["playlist_length"] == 25


def test_generation_with_interpreter_stores_llm_intent(client, auth_headers) -> None:
    from app.api.dependencies import get_prompt_interpreter
    from app.main import app
    from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent

    class FakeInterpreter:
        async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
            return PromptIntent(
                semantic_tags={"melancholic": 0.9},
                intensity_curve=IntensityCurve(
                    start=0.2, end=0.6, shape=IntensityShape.gradual_rise
                ),
                discovery_ratio=0.5,
                familiarity_ratio=0.5,
                contexts=["late_night"],
                preferred_genres=[],
                excluded_genres=[],
                reference_artists=[],
                excluded_artists=[],
                playlist_length=12,
                source=IntentSource.openai,
            )

    app.dependency_overrides[get_prompt_interpreter] = lambda: FakeInterpreter()
    try:
        response = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "gece"}
        )
    finally:
        app.dependency_overrides.pop(get_prompt_interpreter, None)

    assert response.status_code == 201
    body = response.json()
    assert body["parsed_intent"]["source"] == "openai"
    assert body["parsed_intent"]["semantic_tags"] == {"melancholic": 0.9}
    # Intent'in uzunluğu stub'a da geçiyor (kullanıcı prompt'ta sayı verdiyse kazanır).
    assert len(body["playlist"]["items"]) == 12


def test_sixth_generation_in_a_minute_is_rate_limited(client, auth_headers) -> None:
    """LLM çağrısından ÖNCE kesilir: korunan şey maliyet."""
    for _ in range(5):
        ok = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "x"}
        )
        assert ok.status_code == 201

    blocked = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "x"}
    )

    assert blocked.status_code == 429
    assert "dakika" in blocked.json()["detail"]
```

Ayrıca `tests/conftest.py`'ye **zorunlu** autouse fixture (bu task'ta): modül seviyesi
limiter süreç ömürlü, yani **tüm test oturumu boyunca** yaşar. Testler aynı
`TEST_USER_ID`'yi paylaşıyor; sıfırlanmazsa oturumdaki 6. `POST /generations`
(hangisi olursa) 429 alır ve alakasız bir test sıraya bağlı kırılır:

```python
@pytest.fixture(autouse=True)
def _fresh_generation_limiter() -> None:
    """Modül seviyesi limiter süreç ömürlü; her test temiz pencereyle başlar."""
    from app.api.v1 import generations as generations_module
    from app.core.ratelimit import SlidingWindowLimiter

    generations_module._limiter = SlidingWindowLimiter(limit=5, window_seconds=60.0)
```

- [ ] **Step 2: FAIL doğrula** — `uv run pytest tests/test_generations.py -q`

- [ ] **Step 3: Implementasyon** — `app/api/dependencies.py`'ye (import'lar: `PromptInterpreter` protocols'tan, `OpenAIPromptInterpreter` openai'den):

```python
# LLM_MODEL boşken kullanılacak model. Kullanıcı kararı (2026-08-08): reasoning'siz,
# öngörülebilir fatura. Değiştirmek .env'de tek satır.
DEFAULT_LLM_MODEL = "gpt-4.1-mini"


def get_prompt_interpreter(settings: SettingsDep) -> PromptInterpreter | None:
    """Anahtar yoksa None; endpoint fallback intent üretir (anahtarsız dev çalışır)."""
    if not settings.openai_api_key:
        return None
    return OpenAIPromptInterpreter(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


PromptInterpreterDep = Annotated[PromptInterpreter | None, Depends(get_prompt_interpreter)]
```

`app/api/v1/generations.py` — yeni hali (dosya küçük, tamamı):

```python
"""Playlist üretimi endpoint'leri.

Faz 3: prompt önce intent'e çevriliyor (`parsed_intent_json` doluyor); playlist
üretimi stub kalıyor, intent'i Faz 4'ün öneri motoru tüketecek.

Rate limit LLM çağrısından ÖNCE: korunan şey maliyet (TECH_STACK §6.5). Limiter
süreç içi ve modül seviyesinde — istekler arasında yaşamalı; dev-mode tek süreç
için yeterli, gerçek dağıtık limit Faz 6'nın işi.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import CurrentUser, GenerationRepoDep, PromptInterpreterDep
from app.core.ratelimit import SlidingWindowLimiter
from app.schemas.generation import Generation, GenerationCreate
from app.services.llm.fallback import fallback_intent
from app.services.playlists.stub_generator import generate_stub

router = APIRouter(prefix="/generations", tags=["generations"])

_limiter = SlidingWindowLimiter(limit=5, window_seconds=60.0)


@router.post("", response_model=Generation, status_code=status.HTTP_201_CREATED)
async def create_generation(
    payload: GenerationCreate,
    user: CurrentUser,
    generations: GenerationRepoDep,
    interpreter: PromptInterpreterDep,
) -> Generation:
    if not _limiter.allow(user.id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Çok sık üretim isteği: bir dakika içinde en fazla 5 playlist üretebilirsin",
        )

    if interpreter is None:
        # Anahtarsız kurulum: dev akışı LLM'siz de çalışır (Faz 1'den beri süren ilke).
        intent = fallback_intent(payload.playlist_length)
    else:
        intent = await interpreter.interpret(
            payload.prompt, playlist_length=payload.playlist_length
        )

    generation_id = str(uuid.uuid4())
    # Kullanıcı prompt'ta açıkça sayı verdiyse intent'inki kazanır (spec §4).
    generation = generate_stub(generation_id, payload.prompt, intent.playlist_length)
    generation.parsed_intent = intent
    return await generations.create(user.id, generation)


@router.get("", response_model=list[Generation])
async def list_generations(user: CurrentUser, generations: GenerationRepoDep) -> list[Generation]:
    return await generations.list_for_user(user.id)


@router.get("/{generation_id}", response_model=Generation)
async def get_generation(
    generation_id: str, user: CurrentUser, generations: GenerationRepoDep
) -> Generation:
    generation = await generations.get(user.id, generation_id)
    if generation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Üretim bulunamadı")
    return generation
```

`app/core/config.py`: `# --- LLM (opsiyonel; Faz 4) ---` yorumunu `# --- LLM (Faz 3: prompt analizi) ---` yap.

`apps/api/.env.example`: `LLM_MODEL=` satırını `LLM_MODEL=gpt-4.1-mini` yap.

- [ ] **Step 4: PASS doğrula** — `uv run pytest tests/test_generations.py tests/test_account_deletion.py -q` (ikincisi de `POST /generations` yapıyor; autouse sıfırlama onu da korumalı), sonra tüm suite.
- [ ] **Step 5: Lint/type + tüm suite** — `uv run pytest -q && uv run ruff check . && uv run pyright`
- [ ] **Step 6: Commit** — `git add apps/api/app/api apps/api/app/core/config.py apps/api/.env.example apps/api/tests/test_generations.py && git commit -m "feat(api): interpret prompts on generation with rate limiting"`

---

### Task 7: Golden canlı test + dokümantasyon + canlı doğrulama

**Files:**
- Create: `apps/api/tests/golden_prompts.jsonl`
- Create: `apps/api/tests/test_llm_golden.py`
- Modify: `docs/ROADMAP.md`

- [ ] **Step 1: Golden set** — `apps/api/tests/golden_prompts.jsonl` (8 satır; `expected_any` = bu etiketlerden en az biri `semantic_tags`'te olmalı, `forbidden` = bunlar olmamalı):

```jsonl
{"prompt": "gece yürüyüşü için hüzünlü ama tamamen karanlık olmayan bir şey", "expected_any": ["melancholic", "nostalgic"], "forbidden": ["aggressive", "energetic"]}
{"prompt": "spor salonunda beni gaza getirecek sert şeyler", "expected_any": ["aggressive", "energetic", "intense"], "forbidden": ["calm", "mellow"]}
{"prompt": "40 şarkılık, çalışırken arkada dönecek sakin enstrümantal liste", "expected_any": ["calm", "mellow"], "forbidden": ["aggressive"], "expected_length": 40}
{"prompt": "Phoebe Bridgers gibi ama daha umutlu şeyler", "expected_any": ["hopeful"], "expected_reference_artists": ["Phoebe Bridgers"]}
{"prompt": "melancholic slowcore for a rainy late night drive", "expected_any": ["melancholic", "slowcore"], "forbidden": ["uplifting"]}
{"prompt": "upbeat indie pop for a summer road trip with friends", "expected_any": ["uplifting", "energetic"], "forbidden": ["dark", "melancholic"]}
{"prompt": "something dreamy and ambient to fall asleep to, no metal please", "expected_any": ["dreamy", "calm"], "expected_excluded_genres": ["metal"]}
{"prompt": "nostalgic 90s alternative rock, nothing too heavy", "expected_any": ["nostalgic"], "forbidden": ["intense"]}
```

- [ ] **Step 2: Golden testi yaz** — `apps/api/tests/test_llm_golden.py`:

```python
"""Golden canlı test — OpenAI'nin GERÇEK sözleşmesini ve kalitesini ölçer.

`OPENAI_LIVE=1` olmadan her zaman atlanır: normal suite ağa çıkmaz (2C/2D dersleri).
`TECH_STACK §6.3` kriterlerinin ölçüm yeri: schema adherence (fallback'e düşmeme),
ontology dışı etiket oranı (enum sayesinde 0 beklenir), TR/EN tutarlılığı.

Çalıştırma: OPENAI_LIVE=1 uv run pytest tests/test_llm_golden.py -v
Maliyet: 8 çağrı × ~$0.002 ≈ $0.02.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.schemas.intent import IntentSource
from app.services.llm.openai import OpenAIPromptInterpreter
from app.services.metadata.ontology import canonical_tags

pytestmark = pytest.mark.skipif(
    os.environ.get("OPENAI_LIVE") != "1",
    reason="Canlı OpenAI testi; OPENAI_LIVE=1 ile açılır",
)

CASES = [
    json.loads(line)
    for line in (Path(__file__).parent / "golden_prompts.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    if line.strip()
]


def make_interpreter() -> OpenAIPromptInterpreter:
    settings = get_settings()
    assert settings.openai_api_key, "OPENAI_API_KEY gerekli"
    return OpenAIPromptInterpreter(
        settings.openai_api_key,
        settings.llm_model or "gpt-4.1-mini",
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


@pytest.mark.parametrize("case", CASES, ids=[c["prompt"][:40] for c in CASES])
async def test_golden_prompt(case: dict) -> None:
    intent = await make_interpreter().interpret(case["prompt"], playlist_length=25)

    # Schema adherence: fallback'e düşmek başarısızlıktır.
    assert intent.source is IntentSource.openai, "sağlayıcı/şema hatası: fallback'e düştü"

    # Ontology dışı etiket: enum sayesinde 0 beklenir.
    assert set(intent.semantic_tags) <= set(canonical_tags())

    if expected := case.get("expected_any"):
        assert set(intent.semantic_tags) & set(expected), (
            f"beklenen etiketlerden hiçbiri yok: {expected} ∉ {sorted(intent.semantic_tags)}"
        )
    for tag in case.get("forbidden", []):
        assert tag not in intent.semantic_tags, f"yasak etiket üretildi: {tag}"
    if length := case.get("expected_length"):
        assert intent.playlist_length == length
    for artist in case.get("expected_reference_artists", []):
        assert artist in intent.reference_artists
    for genre in case.get("expected_excluded_genres", []):
        assert genre in intent.excluded_genres
```

- [ ] **Step 3: Skip doğrula** — `uv run pytest tests/test_llm_golden.py -q` → tümü `skipped` (ağsız suite korunuyor)
- [ ] **Step 4: CANLI koşum (zorunlu — 2D dersi)** — `OPENAI_LIVE=1 uv run pytest tests/test_llm_golden.py -v`. Beklenti: 8/8 geçer. Bir vaka kalite sebebiyle (yanlış etiket) düşerse: önce sistem prompt'unu netleştir, hâlâ düşüyorsa vakayı gerçekçi bir beklentiyle güncelle ve ROADMAP'e not düş — **testi silme**. `source=fallback` görülürse şema/istek hatası var demektir: `logger.warning` çıktısındaki hata tipine bak, `_body`'yi düzelt.
- [ ] **Step 5: Uçtan uca kontrol** — API'yi başlat (`uv run python -m uvicorn app.main:app --port 8000`), tarayıcıdan (127.0.0.1:8081) bir prompt gönder, yanıttaki `parsed_intent.source == "openai"` ve etiketlerin makul olduğunu gör; `generation_requests.parsed_intent_json` kolonunun dolduğunu SQL ile doğrula.
- [ ] **Step 6: ROADMAP güncelle** — "Şu an neredeyiz" bloğunu Faz 4'e kaydır; Faz 3 bölümünü ✅ + tarih + "Doğrulandı" (test sayısı, golden sonucu, gerçek token/maliyet ölçümü, uçtan uca kanıt) + tasarım kararları özetiyle doldur (2C/2D bölümlerinin yapısı). Özet tabloda Faz 3 → Tamamlandı.
- [ ] **Step 7: Commit** — `git add apps/api/tests/golden_prompts.jsonl apps/api/tests/test_llm_golden.py docs/ROADMAP.md && git commit -m "feat(api): golden prompt live evaluation; docs: phase 3 complete"`
