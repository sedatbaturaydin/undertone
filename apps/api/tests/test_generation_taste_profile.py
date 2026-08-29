"""Bölümlü zevk profili: snapshot'lardan LLM istemine giden blok (V2 spec §4).

Saf ve DB'siz — `describe.py` ile aynı ilke: pahalı kısım (LLM) ile ucuz kısım
(biçimlendirme) ayrı test edilebilsin.

Neden bölümlü: V1 altı snapshot'ı düzleştirip zaman aralığı bilgisini atıyordu,
modelin elinde "yıllardır dinliyor" ile "bu hafta keşfetti" ayrımı yoktu.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.taste_profile import (
    MAX_CORE_ARTISTS,
    MAX_CORE_TRACKS,
    MAX_CURRENT_ARTISTS,
    MAX_RECENT_TRACKS,
    build_taste_profile,
)
from app.services.music.models import TimeRange


def _item(rank: int, track_id: str, name: str, artist: str) -> SnapshotItem:
    return SnapshotItem(
        rank=rank,
        provider_track_id=track_id,
        weight=1.0,
        item_metadata={"name": name, "artist_names": [artist]},
    )


def _tracks_snapshot(items: list[SnapshotItem], time_range: TimeRange | None) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        time_range=time_range,
        captured_at=datetime.now(UTC),
        items=items,
    )


def _artists_snapshot(names: list[str], time_range: TimeRange) -> Snapshot:
    """`sync.py::_artist_metadata` yalnızca `name`/`genres`/`popularity`/`image_url`
    yazar — `artist_names` YOK. Gerçek `top_artists` snapshot'ını taklit eder."""
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=time_range,
        captured_at=datetime.now(UTC),
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=f"a{i + 1}",
                weight=1.0,
                item_metadata={"name": name, "genres": [], "popularity": 50},
            )
            for i, name in enumerate(names)
        ],
    )


def test_splits_artists_into_core_and_current() -> None:
    profile = build_taste_profile(
        [
            _artists_snapshot(["Ethel Cain"], TimeRange.long_term),
            _artists_snapshot(["Snail Mail"], TimeRange.short_term),
        ]
    )

    assert profile.core_artists == ["Ethel Cain"]
    assert profile.current_artists == ["Snail Mail"]


def test_medium_term_artists_count_as_core() -> None:
    profile = build_taste_profile([_artists_snapshot(["Alex G"], TimeRange.medium_term)])

    assert profile.core_artists == ["Alex G"]
    assert profile.current_artists == []


def test_current_excludes_artists_already_in_core() -> None:
    """Çekirdekte olan sanatçıyı ikinci kez listelemek token harcar, yeni bilgi
    vermez. CURRENT ROTATION'ın taşıdığı sinyal 'şu ana özgü olan'."""
    profile = build_taste_profile(
        [
            _artists_snapshot(["Ethel Cain"], TimeRange.long_term),
            _artists_snapshot(["Ethel Cain", "Snail Mail"], TimeRange.short_term),
        ]
    )

    assert profile.core_artists == ["Ethel Cain"]
    assert profile.current_artists == ["Snail Mail"]


def test_splits_tracks_into_core_and_recent() -> None:
    profile = build_taste_profile(
        [
            _tracks_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")], TimeRange.long_term),
            _tracks_snapshot([_item(1, "t2", "Pristine", "Snail Mail")], TimeRange.short_term),
        ]
    )

    assert profile.core_tracks == [("Tempest", "Ethel Cain")]
    assert profile.recent_tracks == [("Pristine", "Snail Mail")]


def test_recently_played_feeds_recent_tracks() -> None:
    """`recently_played` snapshot'ının `time_range`'i None; çekirdeğe değil son
    dinlenenlere düşmeli."""
    played = Snapshot(
        snapshot_type=SnapshotType.recently_played,
        captured_at=datetime.now(UTC),
        items=[_item(1, "t3", "Bobby", "Alex G")],
    )

    profile = build_taste_profile([played])

    assert profile.recent_tracks == [("Bobby", "Alex G")]
    assert profile.core_tracks == []


def test_recent_excludes_tracks_already_in_core() -> None:
    profile = build_taste_profile(
        [
            _tracks_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")], TimeRange.long_term),
            _tracks_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")], TimeRange.short_term),
        ]
    )

    assert profile.core_tracks == [("Tempest", "Ethel Cain")]
    assert profile.recent_tracks == []


def test_section_limits_are_independent() -> None:
    core_items = [_item(i, f"c{i}", f"Core {i}", f"Sanatci {i}") for i in range(1, 40)]
    recent_items = [_item(i, f"r{i}", f"Recent {i}", f"Baska {i}") for i in range(1, 40)]

    profile = build_taste_profile(
        [
            _tracks_snapshot(core_items, TimeRange.long_term),
            _tracks_snapshot(recent_items, TimeRange.short_term),
        ]
    )

    assert len(profile.core_tracks) == MAX_CORE_TRACKS
    assert len(profile.recent_tracks) == MAX_RECENT_TRACKS


def test_artist_section_limits() -> None:
    profile = build_taste_profile(
        [
            _artists_snapshot([f"Core {i}" for i in range(40)], TimeRange.long_term),
            _artists_snapshot([f"Current {i}" for i in range(40)], TimeRange.short_term),
        ]
    )

    assert len(profile.core_artists) == MAX_CORE_ARTISTS
    assert len(profile.current_artists) == MAX_CURRENT_ARTISTS


def test_known_sets_stay_full_when_sections_truncate() -> None:
    """Spec §4'ün kritik kısıtı: kesme yalnızca istem bloğunu etkiler. Ölçüm
    kümesi kesilirse tanıdıklık oranı kendi ölçüm aracını yanıltır."""
    items = [_item(i, f"t{i}", f"Sarki {i}", f"Sanatci {i}") for i in range(1, 60)]

    profile = build_taste_profile([_tracks_snapshot(items, TimeRange.long_term)])

    assert len(profile.core_tracks) == MAX_CORE_TRACKS
    assert len(profile.known.track_ids) == 59


def test_falls_back_to_track_artists_when_no_artist_snapshots() -> None:
    """Taze hesapta `top_artists` senkronu eksik olabilir; sanatçı bölümü boş
    kalırsa model zevki yalnızca parça listesinden okumak zorunda kalır."""
    profile = build_taste_profile(
        [
            _tracks_snapshot(
                [
                    _item(1, "t1", "Tempest", "Ethel Cain"),
                    _item(2, "t2", "Bobby", "Alex G"),
                ],
                TimeRange.long_term,
            )
        ]
    )

    assert profile.core_artists == ["Ethel Cain", "Alex G"]


def test_artist_snapshots_suppress_the_track_artist_fallback() -> None:
    """Yedek yalnızca sanatçı bölümü BOŞKEN devreye girer; yoksa parça sanatçıları
    çekirdek sanatçı sıralamasını bozar."""
    profile = build_taste_profile(
        [
            _artists_snapshot(["Ethel Cain"], TimeRange.long_term),
            _tracks_snapshot([_item(1, "t2", "Bobby", "Alex G")], TimeRange.long_term),
        ]
    )

    assert profile.core_artists == ["Ethel Cain"]
    assert profile.core_tracks == [("Bobby", "Alex G")]


def test_skips_items_without_metadata() -> None:
    """`recently_played` sadeleştirilmiş nesne döndürebiliyor; ad yoksa satır
    atlanır ama kimliği ölçüme girer."""
    bad = SnapshotItem(rank=1, provider_track_id="t9", weight=1.0, item_metadata={})

    profile = build_taste_profile([_tracks_snapshot([bad], TimeRange.long_term)])

    assert profile.core_tracks == []
    assert profile.known.track_ids == frozenset({"t9"})


def test_prompt_block_labels_all_four_sections() -> None:
    profile = build_taste_profile(
        [
            _artists_snapshot(["Ethel Cain"], TimeRange.long_term),
            _artists_snapshot(["Snail Mail"], TimeRange.short_term),
            _tracks_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")], TimeRange.long_term),
            _tracks_snapshot([_item(1, "t2", "Pristine", "Snail Mail")], TimeRange.short_term),
        ]
    )

    block = profile.as_prompt_block()

    assert "ÇEKİRDEK SANATÇILAR" in block
    assert "ŞU ARALIK DİNLEDİKLERİ" in block
    assert "ÇEKİRDEK PARÇALAR" in block
    assert "SON DİNLEDİĞİ PARÇALAR" in block
    assert "Tempest — Ethel Cain" in block
    # Sıra: sanatçılar önce, parçalar sonra; çekirdek güncelden önce.
    assert block.index("ÇEKİRDEK SANATÇILAR") < block.index("ŞU ARALIK DİNLEDİKLERİ")
    assert block.index("ŞU ARALIK DİNLEDİKLERİ") < block.index("ÇEKİRDEK PARÇALAR")


def test_empty_sections_are_omitted_from_prompt_block() -> None:
    """Boş başlık modele 'burada veri yok' değil 'bu boyut önemsiz' diye okunuyor;
    satır da bedava değil."""
    profile = build_taste_profile([_artists_snapshot(["Ethel Cain"], TimeRange.long_term)])

    block = profile.as_prompt_block()

    assert "ÇEKİRDEK SANATÇILAR" in block
    assert "SON DİNLEDİĞİ PARÇALAR" not in block


def test_empty_snapshots_give_empty_profile() -> None:
    profile = build_taste_profile([])

    assert profile.core_artists == []
    assert profile.current_artists == []
    assert profile.core_tracks == []
    assert profile.recent_tracks == []
    assert profile.as_prompt_block() == ""


# --- Kaçınılan sanatçılar (geri bildirim) -------------------------------------------


def test_avoided_artists_appear_in_the_prompt_block() -> None:
    """Kullanıcının "daha az öner" dediği sanatçılar isteme GÖSTERİM adıyla giriyor.

    Normalize anahtar (`boards of canada`) yazmak modele bozuk bir ad göstermek
    olurdu; eşleştirme anahtarının işi ayrı (spec §3.3).
    """
    profile = replace(
        build_taste_profile([_artists_snapshot(["Ethel Cain"], TimeRange.long_term)]),
        avoided_artists=["Boards of Canada", "Aphex Twin"],
    )

    block = profile.as_prompt_block()

    assert "KAÇINILACAK SANATÇILAR" in block
    assert "- Boards of Canada" in block
    assert "- Aphex Twin" in block
    # En sonda: modelin son okuduğu kısıt olsun ve zevk bölümlerini bölmesin.
    assert block.index("ÇEKİRDEK SANATÇILAR") < block.index("KAÇINILACAK SANATÇILAR")


def test_no_avoided_artists_means_no_section() -> None:
    """Boş başlık hem token israfı hem modele gürültü (diğer bölümlerle aynı kural)."""
    profile = build_taste_profile([_artists_snapshot(["Ethel Cain"], TimeRange.long_term)])

    assert "KAÇINILACAK" not in profile.as_prompt_block()


def test_avoided_artists_default_to_empty() -> None:
    """Geri bildirim vermemiş kullanıcı için alan boş: `build_taste_profile`
    imzası değişmiyor, veriyi çağıran ekliyor (modül saf kalıyor)."""
    assert build_taste_profile([]).avoided_artists == []
