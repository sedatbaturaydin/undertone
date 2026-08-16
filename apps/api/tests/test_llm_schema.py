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
            {"tag": "melancholic", "weight": 0.85, "source": "explicit"},
            {"tag": "slowcore", "weight": 0.6, "source": "explicit"},
        ],
        "intensity_curve": {"start": 0.2, "end": 0.55, "shape": "gradual_rise"},
        "discovery_ratio": 0.4,
        "preferred_genres": ["slowcore"],
        "excluded_genres": [],
        "reference_artists": ["Phoebe Bridgers"],
        "excluded_artists": [],
        "playlist_length": None,
        "negative_semantics": [],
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


def test_genre_enums_come_from_dimensions() -> None:
    schema = intent_json_schema()
    dims = load_ontology().dimensions

    assert set(schema["properties"]["preferred_genres"]["items"]["enum"]) == set(dims["genre"])
    assert set(schema["properties"]["excluded_genres"]["items"]["enum"]) == set(dims["genre"])


def test_playlist_length_is_nullable() -> None:
    """Strict mod tüm alanları zorunlu kılar; opsiyonellik integer|null ile ifade edilir."""
    prop = intent_json_schema()["properties"]["playlist_length"]

    assert prop == {"type": ["integer", "null"]}


def test_system_prompt_mentions_both_languages() -> None:
    assert "Turkish" in SYSTEM_PROMPT and "English" in SYSTEM_PROMPT


def test_system_prompt_forbids_genre_inference() -> None:
    """V2 spec §2.2/§4.2: genre yalnızca explicit. CI gerçek LLM'i çağıramadığı için
    tripwire metin iddiası — çıkarım talimatı geri gelirse bu test kırılsın.

    Çıkarım 2026-08-15'te genre aramasını beslemek için eklenmişti; o kaynak kalktı
    (98103b9) ve boşluğu benzer-sanatçı tohumları + JIT etiketleme dolduruyor.
    Motor tarafındaki regresyon bekçisi: test_calm_and_aggressive_prompts_differ.

    İki yasak da ayrı ayrı sabitleniyor: canlı golden (2026-08-16) ilk sürümün
    yalnızca mood/enerji çıkarımını yasakladığını, modelin ise referans
    SANATÇIDAN genre türettiğini gösterdi ("bcnr" -> alternative, indie_rock).
    Spec §4.2 referansın genre'ını reference_fit'e bırakıyor."""
    assert "ONLY genres the user literally typed as a genre word" in SYSTEM_PROMPT
    assert "not from mood or energy" in SYSTEM_PROMPT
    assert "not from a referenced artist or song" in SYSTEM_PROMPT
    assert "infer up to 3 genres" not in SYSTEM_PROMPT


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
    )

    intent = to_prompt_intent(raw, default_length=25)

    assert intent.semantic_tags == {"calm": 1.0}
    assert intent.discovery_ratio == 0.0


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


# --- Semantic tag source ayrımı (V2 spec §4.1) -----------------------------------------------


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


# --- Negative semantics (V2 spec §4.3) ---------------------------------------------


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
