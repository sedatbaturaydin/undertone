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
        scored("sakin", "a1", {"calm": 1.0}),        # 0.15
        scored("orta", "a2", {"pop": 1.0}),          # 0.55
        scored("sert", "a3", {"intense": 1.0}),      # 0.95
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
