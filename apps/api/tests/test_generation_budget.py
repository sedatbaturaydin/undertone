"""Discovery-güdümlü bütçe tahsisi: saf, deterministik, tavana sadık.

Beklenen değerler elle hesaplandı (config: total 59, saved 1, per_artist 4,
anchors plan kararı 3). Tahsis, keşif isteğini havuz kompozisyonuna çevirir —
V2 spec §2.5/§9: discovery yalnızca ranking sinyali olamaz.
"""

from __future__ import annotations

from app.services.generation.budget import source_budget
from app.services.generation.candidates import candidate_config


def alloc(discovery: float, refs: int = 0) -> dict[str, int]:
    return source_budget(discovery, reference_count=refs, config=candidate_config())


def test_balanced_discovery_without_reference() -> None:
    result = alloc(0.5)

    assert result == {
        "saved": 1,
        "reference_artist": 0,
        "deep_cut": 20,       # int(58*.35)=20 -> 5 sanatçı
        "reference_neighbor": 0,
        "taste_neighbor": 23, # kalan
        "wildcard": 15,       # int(58*.25+0.5)
    }
    assert sum(result.values()) == candidate_config()["max_spotify_calls"]


def test_low_discovery_favours_deep_cuts() -> None:
    result = alloc(0.2)

    assert result["deep_cut"] == 28   # f=.50 -> int(29)//4=7 sanatçı
    assert result["wildcard"] == 9    # f=.16 -> int(9.28+0.5)
    assert result["taste_neighbor"] == 21
    assert sum(result.values()) == 59


def test_high_discovery_favours_wildcard() -> None:
    result = alloc(0.9)

    assert result["deep_cut"] == 8    # f=.15 -> 2 sanatçı
    assert result["wildcard"] == 24   # f=.41
    assert result["taste_neighbor"] == 26
    assert result["deep_cut"] < result["wildcard"]


def test_reference_reserve_survives_every_regime() -> None:
    """Spec §10 REFERENCE_ARTIST: referans bütçesi rejimden bağımsız garanti."""
    for discovery in (0.0, 0.5, 1.0):
        result = alloc(discovery, refs=1)
        assert result["reference_artist"] == 4, f"discovery={discovery}"
        assert result["reference_neighbor"] > 0
        assert sum(result.values()) == 59


def test_reference_split_at_balanced() -> None:
    result = alloc(0.5, refs=1)

    assert result == {
        "saved": 1,
        "reference_artist": 4,
        "deep_cut": 16,       # kalan 54: int(18.9)//4=4 sanatçı
        "reference_neighbor": 12,  # komşu 24'ün yarısı
        "taste_neighbor": 12,
        "wildcard": 14,       # int(13.5+0.5)
    }


def test_reference_count_is_capped() -> None:
    """reference_artist_max=2: kullanıcı 10 sanatçı ansa da rezerv 2×4=8'i aşmaz."""
    assert alloc(0.5, refs=10)["reference_artist"] == 8


def test_deep_cut_is_whole_artist_multiple_and_ratio_is_clamped() -> None:
    for discovery in (-0.3, 0.0, 0.37, 0.5, 0.73, 1.0, 1.4):
        result = alloc(discovery)
        assert result["deep_cut"] % 4 == 0, f"discovery={discovery}"
        assert all(value >= 0 for value in result.values())
        assert sum(result.values()) == 59


def test_allocation_is_deterministic() -> None:
    assert alloc(0.42, refs=1) == alloc(0.42, refs=1)


def test_negative_reference_count_is_floored() -> None:
    """Savunma: hatalı çağıran -1 geçse bile hiçbir tahsis negatif olamaz."""
    result = alloc(0.5, refs=-1)

    assert result == alloc(0.5, refs=0)
    assert all(value >= 0 for value in result.values())
