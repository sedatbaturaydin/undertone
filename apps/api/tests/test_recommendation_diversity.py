"""MMR seçimi ve sanatçı kotası.

MMR'ın amacı "en yüksek skorlu 25 parça" yerine "iyi ama birbirinin kopyası olmayan
25 parça" seçmek. λ=1 ve λ=0 uçları test ediliyor: aradaki 0.72 kalibrasyon değeri,
uçların doğru davrandığı kanıtlanmadan anlamsız.
"""

from __future__ import annotations

from app.services.recommendation.diversity import select_diverse
from app.services.recommendation.models import CandidateTrack, ScoredTrack


def scored(
    track_id: str,
    artist_id: str,
    score: float,
    tags: dict[str, float] | None = None,
    album: str | None = None,
    source: str = "unknown",
) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id,
            name=f"Parça {track_id}",
            artist_id=artist_id,
            artist_name=f"Sanatçı {artist_id}",
            album_name=album,
            tags=tags if tags is not None else {"calm": 1.0},
            tag_confidence=1.0,
            source_type=source,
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


def test_same_artist_redundancy_penalizes_second_pick() -> None:
    """V2 spec §19: fazlalık yalnızca etiket benzerliği değil — aynı sanatçının
    ETIKETI FARKLI ikinci parçası da ceza yer. Eski salt-kosinüs formülünde A1b
    (cos=0, ceza 0) B'yi geçiyordu; kompozitte same_artist terimi (0.35) onu
    B'nin altına iter. Elle: A1b = .72×.89 − .28×.35 = .5428 < B = .72×.76 = .5472."""
    a1a = scored("a1a", "sanatci1", 0.90, {"slowcore": 1.0})
    a1b = scored("a1b", "sanatci1", 0.89, {"metal": 1.0})
    b = scored("b", "sanatci2", 0.76, {"ambient": 1.0})

    selected, _ = select_diverse([a1a, a1b, b], 2)

    assert [s.track.provider_track_id for s in selected] == ["a1a", "b"]


def test_album_quota_allows_one_track_per_album() -> None:
    """V2 spec §20: aynı albümden en fazla 1 parça. Sanatçı kotası (2) izin verse de
    aynı albümün ikinci parçası elenir; farklı albümden olan girer."""
    x1 = scored("x1", "sanatci1", 0.90, {"slowcore": 1.0}, album="Albüm X")
    x2 = scored("x2", "sanatci1", 0.89, {"ambient": 1.0}, album="Albüm X")
    y1 = scored("y1", "sanatci1", 0.50, {"metal": 1.0}, album="Albüm Y")

    selected, counts = select_diverse([x1, x2, y1], 2)

    assert [s.track.provider_track_id for s in selected] == ["x1", "y1"]
    assert counts["album_quota_skipped"] == 1


def test_album_quota_is_scoped_to_artist() -> None:
    """Plan kararı 2: albüm kimliği (artist_id, album_name) — derleme adı çakışan
    iki farklı sanatçı birbirini bloklamaz."""
    a = scored("a", "sanatci1", 0.9, {"slowcore": 1.0}, album="Greatest Hits")
    b = scored("b", "sanatci2", 0.8, {"ambient": 1.0}, album="Greatest Hits")

    selected, _ = select_diverse([a, b], 2)

    assert len(selected) == 2


def test_albumless_tracks_are_exempt_from_album_quota() -> None:
    """album_name=None kota-muaf: kimlik kanıtlanamaz, parça cezalandırılmaz."""
    a = scored("a", "sanatci1", 0.9, {"slowcore": 1.0})
    b = scored("b", "sanatci1", 0.8, {"ambient": 1.0})

    selected, _ = select_diverse([a, b], 2)

    assert len(selected) == 2


def test_source_cap_limits_dominant_source() -> None:
    """V2 spec §20: aynı source_type aşırı dominant olamaz. length=5, tavan
    ceil(5×0.6)=3: en yüksek skorlu 5 aday taste_neighbor olsa da en fazla 3'ü
    girer, kalan slotları wildcard alır."""
    komsu = [
        scored(f"k{i}", f"ka{i}", 0.9 - i * 0.01, {f"tag{i}": 1.0}, source="taste_neighbor")
        for i in range(5)
    ]
    yaban = [
        scored(f"w{i}", f"wa{i}", 0.5 - i * 0.01, {f"wtag{i}": 1.0}, source="wildcard")
        for i in range(2)
    ]

    selected, counts = select_diverse([*komsu, *yaban], 5)

    kaynaklar = [s.track.source_type for s in selected]
    assert kaynaklar.count("taste_neighbor") == 3
    assert kaynaklar.count("wildcard") == 2
    assert counts["source_cap_relaxed"] == 0


def test_source_cap_relaxes_instead_of_shortening() -> None:
    """Tek kaynaklı havuzda tavan listeyi KISALTMAZ: ikinci geçiş tavansız doldurur
    ve gevşetme sayılır."""
    komsu = [
        scored(f"k{i}", f"ka{i}", 0.9 - i * 0.01, {f"tag{i}": 1.0}, source="taste_neighbor")
        for i in range(6)
    ]

    selected, counts = select_diverse(komsu, 5)

    assert len(selected) == 5
    assert counts["source_cap_relaxed"] == 2  # tavan 3, kalan 2 gevşetmeyle girdi


def test_unknown_source_is_exempt_from_cap() -> None:
    """Plan kararı 3: etiketsiz kaynak ("unknown" — eski yol/test kurulumları) tavana
    tabi değil; davranış Aşama 5 öncesiyle birebir."""
    adaylar = [
        scored(f"u{i}", f"ua{i}", 0.9 - i * 0.01, {f"tag{i}": 1.0})
        for i in range(5)
    ]

    selected, counts = select_diverse(adaylar, 5)

    assert len(selected) == 5
    assert counts["source_cap_relaxed"] == 0


def test_pool_expansion_accounts_for_album_quota() -> None:
    """Task 1 review bulgusu: havuz genişletme ön-kontrolü yalnızca sanatçı kotasını
    sayıyordu. Albüm kotası da sert kısıt olduğundan, havuz penceresindeki adaylar
    aynı (sanatçı, albüm) çiftinde yığılırsa saf sanatçı-bazlı kapasite sayımı
    fazla iyimser kalır ve liste playlist_length'e ulaşmadan kısalır. playlist_length=3,
    mmr_pool_factor=2 → havuz penceresi ilk 6 aday: bunların hepsi aynı sanatçı VE aynı
    albümden (albüm kotası=1 olduğundan kapasitesi gerçekte 1, sanatçı kotası=2 sanırdı).
    Havuz dışında 3 farklı sanatçı/albümden aday var — bunlar devreye girmezse liste
    3'e tamamlanamaz."""
    pencere = [
        scored(f"p{i}", "ortakSanatci", 0.9 - i * 0.01, {f"tag{i}": 1.0}, album="Ortak Albüm")
        for i in range(6)
    ]
    kalan = [
        scored(f"d{i}", f"farkli{i}", 0.5 - i * 0.01, {f"dtag{i}": 1.0}, album=f"Albüm{i}")
        for i in range(3)
    ]

    selected, _ = select_diverse([*pencere, *kalan], 3)

    assert len(selected) == 3
