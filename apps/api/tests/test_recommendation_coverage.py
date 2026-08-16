"""Playlist-level coverage ölçümü (V2 spec §21).

Tek tek iyi parçalar bütün olarak istenen hissiyatı vermeyebilir: istek üç
nitelik taşıyorsa ve liste ikisini kapsıyorsa üçüncüsü ölçülebilir biçimde
eksiktir. Bu modül o eksikliği sayıya çevirir; takas kararı Task 2'nin işi.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.config import scoring_config
from app.services.recommendation.coverage import (
    apply_coverage_swaps,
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


def item(
    track_id: str,
    tags: dict[str, float],
    score: float = 0.5,
    artist: str | None = None,
    album: str | None = None,
    source_type: str = "unknown",
) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id, name=track_id,
            artist_id=artist or f"a-{track_id}", artist_name=artist or f"A {track_id}",
            album_name=album, tags=tags, tag_confidence=1.0, source_type=source_type,
        ),
        score=score, components={},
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


def test_swap_replaces_weakest_track_with_coverage_gainer() -> None:
    """V2 spec §22: eksik nitelik (intimate) taşıyan aday, o niteliği taşımayan
    EN DÜŞÜK skorlu parçayla yer değişir; uzunluk korunur."""
    playlist = [
        item("iyi", {"melancholic": 1.0}, score=0.80),
        item("zayif", {"melancholic": 0.9}, score=0.60),
    ]
    pool = [item("kapsayan", {"melancholic": 0.8, "intimate": 1.0}, score=0.58)]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 1
    assert [i.track.provider_track_id for i in result] == ["iyi", "kapsayan"]


def test_swap_is_rejected_when_relevance_drop_is_too_large() -> None:
    """Spec §22 madde 4: toplam relevance ciddi düşüyorsa takas yapılmaz."""
    playlist = [item("iyi", {"melancholic": 1.0}, score=0.80),
                item("zayif", {"melancholic": 0.9}, score=0.60)]
    pool = [item("ucuz", {"melancholic": 0.8, "intimate": 1.0}, score=0.20)]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0
    assert [i.track.provider_track_id for i in result] == ["iyi", "zayif"]


def test_swap_respects_artist_and_album_quotas() -> None:
    """Spec §22 madde 5: takas sonrası çeşitlilik kısıtları yeniden doğrulanır —
    kotayı bozacak aday, kapsamayı artırsa bile alınmaz."""
    playlist = [
        item("a1", {"melancholic": 1.0}, score=0.80, artist="sanatci1", album="X"),
        item("a2", {"melancholic": 0.9}, score=0.70, artist="sanatci1", album="Y"),
        item("b1", {"melancholic": 0.9}, score=0.60, artist="sanatci2", album="Z"),
    ]
    # Kotayı bozar (sanatci1'in 3. parçası) — kapsama kazandırsa da reddedilmeli.
    pool = [item("a3", {"melancholic": 0.8, "intimate": 1.0}, score=0.59,
                 artist="sanatci1", album="W")]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0
    assert "a3" not in [i.track.provider_track_id for i in result]


def test_swaps_are_capped() -> None:
    """MAX_COVERAGE_SWAPS = 3: havuz daha fazlasını mümkün kılsa da durulur."""
    playlist = [item(f"z{i}", {"melancholic": 0.9}, score=0.60 - i * 0.001) for i in range(6)]
    pool = [
        item(f"k{i}", {"melancholic": 0.9, "intimate": 1.0, "atmospheric": 1.0},
             score=0.59, artist=f"ka{i}")
        for i in range(6)
    ]

    _, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == scoring_config()["coverage"]["max_swaps"]


def test_no_swap_when_coverage_is_already_good() -> None:
    playlist = [item("t1", {"melancholic": 0.9, "intimate": 0.8, "atmospheric": 0.7})]
    pool = [item("p1", {"melancholic": 1.0, "intimate": 1.0, "atmospheric": 1.0}, score=0.9)]

    _, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0


def test_swap_pass_is_deterministic() -> None:
    playlist = [item("z1", {"melancholic": 0.9}, score=0.6),
                item("z2", {"melancholic": 0.9}, score=0.6)]
    pool = [item("k1", {"melancholic": 0.9, "intimate": 1.0}, score=0.58),
            item("k2", {"melancholic": 0.9, "intimate": 1.0}, score=0.58)]

    first = apply_coverage_swaps(playlist, pool, intent())
    second = apply_coverage_swaps(playlist, pool, intent())

    assert [i.track.provider_track_id for i in first[0]] == [
        i.track.provider_track_id for i in second[0]
    ]


def test_swap_rejected_when_it_would_breach_source_cap() -> None:
    """Fix 1: kaynak tavanı monotonik — takas zaten tavanda/üstünde olan bir
    kaynağın sayısını ARTIRAMAZ. 5'lik listede cap = ceil(5*0.6) = 3; listede
    zaten 3 taste_neighbor var. Kurban (wildcard) bir taste_neighbor adayla
    değişirse taste_neighbor sayısı 4'e çıkar — reddedilmeli, kapsama kazandırsa
    ve skor eşiğini geçse bile."""
    only_intimate = intent(semantic_tags={"intimate": 1.0})
    playlist = [
        item("tn1", {"intimate": 0.5}, score=0.6, artist="tn1", source_type="taste_neighbor"),
        item("tn2", {"intimate": 0.5}, score=0.6, artist="tn2", source_type="taste_neighbor"),
        item("tn3", {"intimate": 0.5}, score=0.6, artist="tn3", source_type="taste_neighbor"),
        item("wc1", {"intimate": 0.0}, score=0.5, artist="wc1", source_type="wildcard"),
        item("wc2", {"intimate": 0.0}, score=0.5, artist="wc2", source_type="wildcard"),
    ]
    # Eksiklik etiketini fazlasıyla taşıyan ve skor eşiğini geçen aday — kaynak
    # tavanı olmasa kabul edilirdi.
    pool = [
        item("tn4", {"intimate": 0.9}, score=0.45, artist="tn4", source_type="taste_neighbor"),
    ]

    result, swaps = apply_coverage_swaps(playlist, pool, only_intimate)

    assert swaps == 0
    assert "tn4" not in [i.track.provider_track_id for i in result]
    assert "wc1" in [i.track.provider_track_id for i in result]


def test_swap_allowed_when_same_source_as_victim_even_at_cap() -> None:
    """Companion: aynı kaynaktan takas nötrdür (sayıyı artırmaz) — monotonik
    kural bunu ENGELLEMEMELİ. Kurban da taste_neighbor olduğunda, aday
    taste_neighbor olsa bile tavan sayısı değişmez, takas kabul edilir."""
    only_intimate = intent(semantic_tags={"intimate": 1.0})
    playlist = [
        item("tn1", {"intimate": 0.0}, score=0.55, artist="tn1", source_type="taste_neighbor"),
        item("tn2", {"intimate": 0.5}, score=0.6, artist="tn2", source_type="taste_neighbor"),
        item("tn3", {"intimate": 0.5}, score=0.6, artist="tn3", source_type="taste_neighbor"),
        item("wc1", {"intimate": 0.5}, score=0.5, artist="wc1", source_type="wildcard"),
        item("wc2", {"intimate": 0.5}, score=0.5, artist="wc2", source_type="wildcard"),
    ]
    pool = [
        item("tn4", {"intimate": 0.9}, score=0.52, artist="tn4", source_type="taste_neighbor"),
    ]

    result, swaps = apply_coverage_swaps(playlist, pool, only_intimate)

    assert swaps == 1
    assert "tn4" in [i.track.provider_track_id for i in result]
    assert "tn1" not in [i.track.provider_track_id for i in result]


def test_swap_rejected_when_it_worsens_total_deficit() -> None:
    """Post-review fix: hedef etiketi artıran aday BAŞKA bir istenen etiketi
    çökertirse toplam eksiklik yükselir — spec §22 "coverage'ı artıran track
    ara" der, kabul ölçütü TEK etiket değil TOPLAMdır. Aday `intimate`'i
    0.0 -> 0.5'e çıkarır (hedef etiket koşulunu ve skor eşiğini geçer) ama
    `melancholic` ve `atmospheric`'i sıfırlar; toplam eksiklik düşmek yerine
    ciddi artar, bu yüzden takas reddedilmeli."""
    playlist = [
        item("victim", {"melancholic": 0.8, "intimate": 0.0, "atmospheric": 0.8}, score=0.5),
    ]
    pool = [
        item("aday", {"melancholic": 0.0, "intimate": 0.5, "atmospheric": 0.0}, score=0.48),
    ]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0
    assert [i.track.provider_track_id for i in result] == ["victim"]


def test_weakest_coverage_triggers_at_exact_threshold() -> None:
    """Fix 3b: eşitlik dahil (>=) — eksiklik tam min_deficit'e eşitse de takas
    tetiklenmeli, yalnızca eşiği KESİN AŞANLARDA değil."""
    tagged = intent(semantic_tags={"solo_tag": 1.0})
    # Rapor 0.85 -> eksiklik tam 0.15 (min_deficit ile eşit).
    playlist = [item("t1", {"solo_tag": 0.85})]

    assert weakest_coverage(playlist, tagged, min_deficit=0.15) == "solo_tag"


def test_quota_rejects_album_match_when_artist_is_under_quota() -> None:
    """Fix 3c: sanatçı kotası MÜSAİT olsa da aynı (artist_id, album_name)
    çifti listede varsa aday reddedilmeli — albüm kotası ayrı bir kısıt."""
    playlist = [
        item("a1", {"melancholic": 1.0}, score=0.80, artist="sanatci1", album="X"),
        item("b1", {"melancholic": 0.9}, score=0.60, artist="sanatci2", album="Z"),
    ]
    # sanatci1 listede yalnızca 1 kez var (kota 2) — sanatçı kontrolü GEÇER,
    # ama albüm "X" zaten sanatci1 altında var — albüm kotası reddetmeli.
    pool = [
        item("a2", {"melancholic": 0.8, "intimate": 1.0}, score=0.59,
             artist="sanatci1", album="X"),
    ]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0
    assert "a2" not in [i.track.provider_track_id for i in result]
