"""Katalog eşleştirmesinin metin ve puanlama mantığı.

Puanlama neden tek başına yetmiyor: iki sert eleme kuralı burada sabitleniyor. Yanlış
sanatçının aynı adlı parçası ve doğru sanatçının başka parçası ağırlıklı toplamda eşiği
geçiyor; kurallar olmadan export yanlış parça aktarır.
"""

from __future__ import annotations

import pytest

from app.services.catalog.matching import (
    ACCEPT_THRESHOLD,
    duration_score,
    isrc_key,
    name_key,
    normalize,
    score_candidate,
    strip_version_suffix,
)
from app.services.catalog.models import TrackRef
from app.services.music.models import ProviderTrack


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Motion Sickness", "motion sickness"),
        ("MOTION  SICKNESS", "motion sickness"),
        ("Şebnem Ferah", "sebnem ferah"),
        ("Gaye Su Akyol", "gaye su akyol"),
        # Türkçe İ/ı NFKD ile `i`ye inmiyor; elle eşlenmezse bu üçü eşleşmez.
        ("İstanbul", "istanbul"),
        ("ISTANBUL", "istanbul"),
        ("Istanbul'a", "istanbul a"),
        ("Björk", "bjork"),
        ("Don't Look Back", "don t look back"),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Space Song", "Space Song"),
        ("Space Song - Remastered", "Space Song"),
        ("Bohemian Rhapsody - Remastered 2011", "Bohemian Rhapsody"),
        ("Kyoto - Radio Edit", "Kyoto"),
        ("Nara (feat. Someone)", "Nara"),
        ("Nara (Live)", "Nara"),
        ("Punisher [Remastered]", "Punisher"),
        # Adı gerçekten sürüm sözcüğünden oluşan parça kaybolmamalı.
        ("(Live)", "(Live)"),
        # Sürüm sözcüğü içermeyen kısa çizgi korunur: parçanın gerçek adı olabilir.
        ("Hey Jude - Take 2", "Hey Jude - Take 2"),
    ],
)
def test_strip_version_suffix(raw: str, expected: str) -> None:
    assert strip_version_suffix(raw) == expected


@pytest.mark.parametrize(
    ("candidate_ms", "reference_ms", "expected"),
    [
        (240_000, 240_000, 1.0),
        (240_000, 242_999, 1.0),
        (240_000, None, 0.5),
        (None, 240_000, 0.5),
        (240_000, 250_000, 0.0),
        (240_000, 260_000, 0.0),
    ],
)
def test_duration_score_boundaries(
    candidate_ms: int | None, reference_ms: int | None, expected: float
) -> None:
    assert duration_score(candidate_ms, reference_ms) == pytest.approx(expected)


def test_duration_score_decays_linearly_between_bounds() -> None:
    # 6500 ms fark: 3000-10000 aralığının tam ortası.
    assert duration_score(240_000, 246_500) == pytest.approx(0.5)


def make_candidate(
    name: str, artists: list[str], duration_ms: int | None = 240_000
) -> ProviderTrack:
    return ProviderTrack(
        provider_id="spotify-track-1",
        name=name,
        artist_names=artists,
        artist_provider_ids=["spotify-artist-1"] * len(artists),
        album_name="Stranger in the Alps",
        isrc="USQX91702183",
        duration_ms=duration_ms,
    )


REF = TrackRef(
    track_name="Motion Sickness",
    artist_name="Phoebe Bridgers",
    duration_ms=240_000,
)


def test_exact_match_scores_near_one_and_is_accepted() -> None:
    result = score_candidate(REF, make_candidate("Motion Sickness", ["Phoebe Bridgers"]))
    assert not result.eliminated
    assert result.score == pytest.approx(1.0)
    assert result.score >= ACCEPT_THRESHOLD


def test_remastered_suffix_still_matches() -> None:
    result = score_candidate(
        REF, make_candidate("Motion Sickness - Remastered 2019", ["Phoebe Bridgers"])
    )
    assert not result.eliminated
    assert result.score >= ACCEPT_THRESHOLD


def test_featured_artist_in_second_position_matches() -> None:
    ref = TrackRef(track_name="Nara", artist_name="Phoebe Bridgers", duration_ms=240_000)
    result = score_candidate(ref, make_candidate("Nara", ["alt-J", "Phoebe Bridgers"]))
    assert not result.eliminated
    assert result.artist_ratio == pytest.approx(1.0)


def test_wrong_artist_same_title_is_eliminated() -> None:
    """Ağırlıklı toplam 0.685 verir ve eşiği geçerdi; sert kural olmadan yanlış aktarım."""
    result = score_candidate(REF, make_candidate("Motion Sickness", ["Some Cover Band"]))
    assert result.title_ratio == pytest.approx(1.0)
    assert result.eliminated
    assert result.score == 0.0


def test_same_artist_different_title_is_eliminated() -> None:
    """Doğru sanatçının başka parçası 0.65 verir; bu kural olmadan da eşiği geçerdi."""
    result = score_candidate(REF, make_candidate("Smoke Signals", ["Phoebe Bridgers"]))
    assert result.artist_ratio == pytest.approx(1.0)
    assert result.eliminated
    assert result.score == 0.0


def test_missing_duration_does_not_eliminate() -> None:
    ref = TrackRef(track_name="Motion Sickness", artist_name="Phoebe Bridgers")
    result = score_candidate(ref, make_candidate("Motion Sickness", ["Phoebe Bridgers"], None))
    assert not result.eliminated
    assert result.duration_ratio == pytest.approx(0.5)
    assert result.score >= ACCEPT_THRESHOLD


def test_lookup_keys_are_prefixed_and_normalized() -> None:
    assert isrc_key(" usqx91702183 ") == "isrc:USQX91702183"
    assert name_key("Phoebe Bridgers", "Motion Sickness - Remastered") == (
        "name:phoebe bridgers|motion sickness"
    )
