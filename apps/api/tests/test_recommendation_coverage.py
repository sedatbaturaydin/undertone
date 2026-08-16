"""Playlist-level coverage ölçümü (V2 spec §21).

Tek tek iyi parçalar bütün olarak istenen hissiyatı vermeyebilir: istek üç
nitelik taşıyorsa ve liste ikisini kapsıyorsa üçüncüsü ölçülebilir biçimde
eksiktir. Bu modül o eksikliği sayıya çevirir; takas kararı Task 2'nin işi.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.coverage import (
    coverage_deficits,
    coverage_report,
    weakest_coverage,
)
from app.services.recommendation.models import CandidateTrack, ScoredTrack


def intent(**overrides) -> PromptIntent:
    base = {
        "semantic_tags": {"melancholic": 0.8, "intimate": 0.7, "atmospheric": 0.6},
        "negative_semantics": {},
        "intensity_curve": IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.flat),
        "discovery_ratio": 0.5,
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def item(track_id: str, tags: dict[str, float], score: float = 0.5) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id, name=track_id, artist_id=f"a-{track_id}",
            artist_name=f"A {track_id}", tags=tags, tag_confidence=1.0,
        ),
        score=score,
        components={},
    )


def test_coverage_report_averages_requested_tags_only() -> None:
    """Agrega = istenen etiketin listedeki ortalaması; istenmeyen etiketler raporda yok."""
    playlist = [
        item("t1", {"melancholic": 1.0, "loud": 1.0}),
        item("t2", {"melancholic": 0.5}),
    ]

    report = coverage_report(playlist, intent())

    assert report["melancholic"] == pytest.approx(0.75)
    assert report["intimate"] == 0.0
    assert "loud" not in report


def test_deficits_are_clamped_at_zero() -> None:
    """Fazla kapsama eksiklik değildir: istenenin üstü 0 döner."""
    playlist = [item("t1", {"melancholic": 1.0, "intimate": 0.7, "atmospheric": 0.6})]

    deficits = coverage_deficits(playlist, intent())

    assert deficits["melancholic"] == 0.0
    assert deficits["intimate"] == pytest.approx(0.0)
    assert deficits["atmospheric"] == pytest.approx(0.0)


def test_weakest_coverage_picks_largest_deficit() -> None:
    """Spec §21 örneği: melancholic 0.74, intimate 0.31, atmospheric 0.57 →
    en zayıf intimate (eksik 0.39)."""
    playlist = [item("t1", {"melancholic": 0.74, "intimate": 0.31, "atmospheric": 0.57})]

    assert weakest_coverage(playlist, intent(), min_deficit=0.15) == "intimate"


def test_weakest_coverage_returns_none_below_threshold() -> None:
    """Gürültü için liste bozulmaz: eşiğin altındaki eksiklik takas tetiklemez."""
    playlist = [item("t1", {"melancholic": 0.75, "intimate": 0.65, "atmospheric": 0.55})]

    assert weakest_coverage(playlist, intent(), min_deficit=0.15) is None


def test_weakest_coverage_is_deterministic_on_ties() -> None:
    """Eşit eksiklikte etiket adı kazanır (alfabetik) — determinizm zorunlu."""
    tied = intent(semantic_tags={"zephyr": 0.8, "amber": 0.8})
    playlist = [item("t1", {})]

    assert weakest_coverage(playlist, tied, min_deficit=0.15) == "amber"


def test_empty_inputs_are_safe() -> None:
    """Boş liste ya da etiketsiz intent: rapor boş, takas tetiklenmez (motor çökmez)."""
    assert coverage_report([], intent()) == {}
    assert coverage_report([item("t1", {"melancholic": 1.0})], intent(semantic_tags={})) == {}
    assert weakest_coverage([], intent(), min_deficit=0.15) is None
