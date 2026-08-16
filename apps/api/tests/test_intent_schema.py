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
