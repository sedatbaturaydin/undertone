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
    extract_version_signals,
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


# --- 4B: sürüm sinyali çıkarma ---


def test_extract_signals_from_dash_suffix() -> None:
    assert extract_version_signals("Wonderwall - Acoustic Version") == frozenset({"acoustic"})


def test_extract_signals_from_parentheses() -> None:
    assert extract_version_signals("Karma Police (Live)") == frozenset({"live"})


def test_extract_signals_ignores_title_words_outside_version_region() -> None:
    """ "Live and Let Die" canlı kayıt değil; sinyal yalnızca sürüm eki bölgesinde aranır."""
    assert extract_version_signals("Live and Let Die") == frozenset()


def test_extract_signals_from_album_name() -> None:
    assert extract_version_signals("Layla", "MTV Unplugged") == frozenset({"acoustic"})


def test_extract_signals_live_album_requires_locational_form() -> None:
    assert extract_version_signals("Hey Jude", "Live at Wembley") == frozenset({"live"})
    assert extract_version_signals("Hey Jude", "Live and Let Die") == frozenset()


def test_extract_signals_live_album_with_at_sign_either_spacing() -> None:
    """`@` sözcük karakteri değil: sondaki `\\b` boşluklu yazımda sinyali düşürüyordu."""
    assert extract_version_signals("Hey Jude", "Live @ Wembley") == frozenset({"live"})
    assert extract_version_signals("Hey Jude", "Live @Wembley") == frozenset({"live"})


def test_extract_signals_multiple() -> None:
    assert extract_version_signals("Song (Acoustic) - Live at Home") == frozenset(
        {"acoustic", "live"}
    )


def test_neutral_version_suffixes_produce_no_signal() -> None:
    """Remaster, deluxe, radio edit semantik olarak nötr (spec §4.3)."""
    for title in (
        "Bohemian Rhapsody - Remastered 2011",
        "Song (Deluxe Edition)",
        "Song - Radio Edit",
        "Song - Mono Version",
        "Song (Bonus Track)",
    ):
        assert extract_version_signals(title) == frozenset(), title


def test_extract_signals_remix_and_instrumental_and_demo() -> None:
    assert extract_version_signals("Song - Extended Mix") == frozenset({"remix"})
    assert extract_version_signals("Song (Instrumental)") == frozenset({"instrumental"})
    assert extract_version_signals("Song - Demo") == frozenset({"demo"})


def test_strip_version_suffix_behaviour_unchanged() -> None:
    """2D'nin katalog eşleştirmesi buna dayanıyor; yeni fonksiyon onu değiştirmemeli."""
    assert strip_version_suffix("Bohemian Rhapsody - Remastered 2011") == "Bohemian Rhapsody"
    assert strip_version_suffix("(Live)") == "(Live)"


def test_strip_version_suffix_respects_word_boundaries() -> None:
    """Sürüm kelimesi bir başka kelimenin içinde geçiyorsa sürüm eki değildir.

    Kelime sınırı olmadan `demo` "Demons"u, `edit` "Editorial"ı yiyordu ve başlık
    normalizasyonu sessizce bozuluyordu (2D katalog eşleştirmesi buna dayanıyor).
    """
    assert strip_version_suffix("Imagine Dragons - Demons") == "Imagine Dragons - Demons"
    assert strip_version_suffix("Song (Democracy Now)") == "Song (Democracy Now)"
    assert strip_version_suffix("The Police - Demolition Man") == "The Police - Demolition Man"
    assert strip_version_suffix("Song (Editorial Comment)") == "Song (Editorial Comment)"


def test_strip_version_suffix_still_strips_feat() -> None:
    """`feat\\.?` noktayla bitiyor; sınır düzeltmesi onu kırmamalı."""
    assert strip_version_suffix("Song (feat. Artist)") == "Song"
    assert strip_version_suffix("Song (featuring Artist)") == "Song"


def test_extract_signals_from_album_version_region() -> None:
    """Albümün parantez bölgesi de taranıyor, sadece adın tamamı değil."""
    assert extract_version_signals("Song", "Punisher (Instrumental Edition)") == frozenset(
        {"instrumental"}
    )


def test_oturum_kayitlari_surum_eki_sayiliyor() -> None:
    """2026-08-29: "Mahogany Session" ve "LA Sessions" listeye sızdı ve
    yakalanmadı. "Outdoor Acoustic Session" yalnızca "acoustic" sayesinde
    tutuluyordu — yani oturum kayıtları tesadüfen yakalanıyordu."""
    assert strip_version_suffix("Changes - LA Sessions") == "Changes"
    assert strip_version_suffix("I Know A Place - Mahogany Session") == "I Know A Place"


def test_session_kelimesi_baslikta_gecerse_atilmiyor() -> None:
    """Ek yalnızca ayraçtan SONRA aranıyor; adı gerçekten "Session Man" olan
    parça kaybolmamalı."""
    assert strip_version_suffix("Session Man") == "Session Man"
    assert strip_version_suffix("Sessions") == "Sessions"
