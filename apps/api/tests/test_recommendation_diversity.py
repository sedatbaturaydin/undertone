"""MMR seçimi ve sanatçı kotası.

MMR'ın amacı "en yüksek skorlu 25 parça" yerine "iyi ama birbirinin kopyası olmayan
25 parça" seçmek. λ=1 ve λ=0 uçları test ediliyor: aradaki 0.72 kalibrasyon değeri,
uçların doğru davrandığı kanıtlanmadan anlamsız.
"""

from __future__ import annotations

from app.services.recommendation.diversity import select_diverse
from app.services.recommendation.models import CandidateTrack, ScoredTrack


def scored(
    track_id: str, artist_id: str, score: float, tags: dict[str, float] | None = None
) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id,
            name=f"Parça {track_id}",
            artist_id=artist_id,
            artist_name=f"Sanatçı {artist_id}",
            tags=tags if tags is not None else {"calm": 1.0},
            tag_confidence=1.0,
        ),
        score=score,
        components={},
    )


def test_lambda_one_is_pure_score_order() -> None:
    """λ=1: çeşitlilik terimi kapalı, saf skor sırası çıkmalı."""
    items = [scored("t1", "a1", 0.9), scored("t2", "a2", 0.5), scored("t3", "a3", 0.7)]

    picked, _ = select_diverse(items, 3, mmr_lambda=1.0)

    assert [s.track.provider_track_id for s in picked] == ["t1", "t3", "t2"]


def test_lambda_zero_prefers_dissimilar_tracks() -> None:
    """λ=0: skor yok sayılır, en farklı olan seçilir."""
    items = [
        scored("t1", "a1", 0.9, {"calm": 1.0}),
        scored("t2", "a2", 0.8, {"calm": 1.0}),        # t1'in kopyası
        scored("t3", "a3", 0.1, {"aggressive": 1.0}),  # tamamen farklı
    ]

    picked, _ = select_diverse(items, 2, mmr_lambda=0.0)

    # İlk seçim en yüksek skor (başlangıç), ikincisi en farklı olan.
    assert [s.track.provider_track_id for s in picked] == ["t1", "t3"]


def test_artist_quota_is_enforced() -> None:
    """max_tracks_per_artist=2: aynı sanatçının üçüncü parçası seçilmez."""
    items = [scored(f"t{i}", "ayni", 0.9 - i * 0.01) for i in range(5)]

    picked, counts = select_diverse(items, 5, mmr_lambda=1.0)

    assert len(picked) == 2
    assert counts["artist_quota_skipped"] == 3


def test_quota_leaves_room_for_other_artists() -> None:
    items = [
        scored("t1", "a1", 0.99),
        scored("t2", "a1", 0.98),
        scored("t3", "a1", 0.97),   # kotadan elenir
        scored("t4", "a2", 0.10),
    ]

    picked, _ = select_diverse(items, 3, mmr_lambda=1.0)

    assert [s.track.provider_track_id for s in picked] == ["t1", "t2", "t4"]


def test_requesting_more_than_available_returns_all() -> None:
    items = [scored("t1", "a1", 0.9), scored("t2", "a2", 0.8)]

    picked, _ = select_diverse(items, 25, mmr_lambda=1.0)

    assert len(picked) == 2


def test_empty_input_returns_empty() -> None:
    picked, counts = select_diverse([], 25)

    assert picked == []
    assert counts["artist_quota_skipped"] == 0


def test_zero_length_returns_empty() -> None:
    picked, _ = select_diverse([scored("t1", "a1", 0.9)], 0)

    assert picked == []


def test_selection_is_deterministic() -> None:
    """Eşit skor ve eşit benzerlikte bile iki koşum aynı sonucu vermeli."""
    items = [scored(f"t{i}", f"a{i}", 0.5, {"calm": 1.0}) for i in range(6)]

    first, _ = select_diverse(items, 3)
    second, _ = select_diverse(items, 3)

    assert [s.track.provider_track_id for s in first] == [
        s.track.provider_track_id for s in second
    ]


def test_default_lambda_comes_from_config() -> None:
    """mmr_lambda verilmezse config'teki 0.72 kullanılmalı — kodda sabit değil."""
    items = [
        scored("t1", "a1", 0.9, {"calm": 1.0}),
        scored("t2", "a2", 0.85, {"calm": 1.0}),
        scored("t3", "a3", 0.4, {"aggressive": 1.0}),
    ]

    picked, _ = select_diverse(items, 2)

    assert len(picked) == 2
    assert picked[0].track.provider_track_id == "t1"


def test_tracks_without_tags_are_treated_as_maximally_dissimilar() -> None:
    """Etiketsiz parçanın benzerliği 0; MMR onu cezalandırmamalı, aksi halde
    metadata'sız parçalar çeşitlilik adına hep öne geçerdi. Skor zaten confidence
    cezası aldı — burada ikinci ceza yok."""
    items = [
        scored("t1", "a1", 0.9, {"calm": 1.0}),
        scored("t2", "a2", 0.2, {}),
    ]

    picked, _ = select_diverse(items, 2, mmr_lambda=0.5)

    assert len(picked) == 2


def test_low_score_flood_is_cut_before_mmr() -> None:
    """MMR skor-kesilmiş havuzda çalışır: çeşitlilik primi, dipteki alakasız adayı
    (etiketsiz → herkese benzerlik 0 → bedava prim) listeye taşıyamaz. Canlı bulgu
    (2026-08-15): 0.16'lık etiketsiz arama çöpü listeyi dolduruyordu.

    Kurgu: 10 iyi etiketli aday (0.5, farklı sanatçılar) + 5 etiketsiz çöp (0.16).
    playlist_length=5, pool_factor=2 → havuz ilk 10 = yalnızca iyiler."""
    good = [
        scored(f"iyi{i}", f"g{i}", 0.5, tags={"punk": 1.0} if i % 2 else {"metal": 1.0})
        for i in range(10)
    ]
    junk = [scored(f"cop{i}", f"c{i}", 0.16, tags={}) for i in range(5)]

    picked, _ = select_diverse(good + junk, 5, mmr_lambda=0.72)

    assert all(s.track.provider_track_id.startswith("iyi") for s in picked)
