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
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def candidate(
    track_id: str, artist_id: str, tags: dict[str, float] | None = None
) -> CandidateTrack:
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
    assert result.metadata["filtered"]["excluded_genre"] == 1  # type: ignore[index]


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
            provider_track_id="t1",
            name="a",
            artist_id="a1",
            artist_name="A",
            tags={"calm": 1.0},
            tag_confidence=1.0,
        ),
        CandidateTrack(
            provider_track_id="t2",
            name="b",
            artist_id="a2",
            artist_name="B",
            tags={"calm": 1.0},
            tag_confidence=0.0,
        ),
    ]

    result = generate_playlist(request(candidates, length=2))

    assert result.metadata["average_confidence"] == 0.5


def test_components_survive_to_the_result() -> None:
    """Skorun neden o olduğu görünmezse kalibrasyon yapılamaz."""
    result = generate_playlist(request([candidate("t1", "a1")], length=1))

    assert set(result.tracks[0].components) == {
        "taste_fit", "prompt_fit", "novelty_fit", "uncertainty_penalty",
    }


def test_engine_reports_coverage_swaps() -> None:
    """Motor metadata'sı takas sayısını taşımalı (spec §28 gözlemlenebilirlik)."""
    candidates = [candidate(f"t{i}", f"a{i}") for i in range(10)]

    result = generate_playlist(request(candidates, length=5))

    assert "coverage_swaps" in result.metadata
    assert isinstance(result.metadata["coverage_swaps"], int)


def test_engine_reports_coverage_deficit_before_and_after() -> None:
    """Fix 2: sayaç tek başına takasın işe yarayıp yaramadığını söylemiyor —
    havuz tükenip eksiklik açık kalmış olabilir. Takas öncesi/sonrası toplam
    eksiklik farkı etkinin gerçek ölçüsüdür (V2 spec §28/§29-6.4). Takas listeyi
    ASLA kötüleştirmemeli: after <= before."""
    candidates = [candidate(f"t{i}", f"a{i}") for i in range(10)]

    result = generate_playlist(request(candidates, length=5))

    assert "coverage_deficit_before" in result.metadata
    assert "coverage_deficit_after" in result.metadata
    assert isinstance(result.metadata["coverage_deficit_before"], float)
    assert isinstance(result.metadata["coverage_deficit_after"], float)
    assert result.metadata["coverage_deficit_after"] <= result.metadata["coverage_deficit_before"]
