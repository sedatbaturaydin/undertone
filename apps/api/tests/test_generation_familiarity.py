"""Tanıdıklık ölçümü: çözülmüş parça kullanıcının geçmişinde var mı (V2 spec §5).

Saf ve DB'siz. LLM'e sorulmuyor, sunucuda ölçülüyor — modelin kendi beyanından
güvenilir ve bedava (V1 spec §3.2, `familiar` alanı bu gerekçeyle şemadan çıktı).
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.familiarity import (
    build_known_set,
    is_known_artist,
    is_known_track,
)
from app.services.music.models import ProviderTrack


def _track_snapshot(items: list[SnapshotItem]) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        captured_at=datetime.now(UTC),
        items=items,
    )


def _track_item(
    track_id: str, name: str, artist: str, artist_id: str, isrc: str | None
) -> SnapshotItem:
    """`sync.py::_track_metadata`'nın yazdığı şekli taklit eder."""
    return SnapshotItem(
        rank=1,
        provider_track_id=track_id,
        weight=1.0,
        item_metadata={
            "name": name,
            "artist_names": [artist],
            "artist_provider_ids": [artist_id],
            "isrc": isrc,
        },
    )


def _resolved(
    pid: str, name: str, artist: str, artist_id: str, isrc: str | None
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=pid,
        name=name,
        artist_names=[artist],
        artist_provider_ids=[artist_id],
        isrc=isrc,
    )


def test_matches_by_provider_track_id() -> None:
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", "USX1")])]
    )

    assert is_known_track(_resolved("t1", "Farkli Ad", "Farkli", "a9", None), known)


def test_matches_by_isrc_when_id_differs() -> None:
    """Aynı kaydın single ve albüm sürümü farklı ID taşıyor; ISRC aynı kalıyor.
    Yalnızca kimliğe bakan ölçüm dinlenmiş parçayı 'yeni keşif' sayardı."""
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", "USX1")])]
    )

    assert is_known_track(_resolved("t2", "Tempest", "Ethel Cain", "a1", "usx1"), known)


def test_matches_by_name_and_artist_when_isrc_missing() -> None:
    """`recently_played` sadeleştirilmiş nesnede ISRC gelmiyor (2B bulgusu)."""
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", None)])]
    )

    assert is_known_track(_resolved("t2", "TEMPEST", "ethel cain", "a1", None), known)


def test_same_title_by_another_artist_is_not_known() -> None:
    """Ad eşleşmesi sanatçıyla birlikte yapılıyor; yalnızca başlığa bakmak farklı
    sanatçıların aynı adlı parçalarını tanıdık sayardı."""
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", None)])]
    )

    assert not is_known_track(_resolved("t2", "Tempest", "Bob Dylan", "a9", None), known)


def test_unknown_track_stays_unknown() -> None:
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", "USX1")])]
    )

    assert not is_known_track(
        _resolved("t9", "Pristine", "Snail Mail", "a9", "USZ9"), known
    )


def test_known_artist_matches_by_id_not_name() -> None:
    """Ad eşleşmesi aynı adlı farklı sanatçıları birleştirir; kimlik birleştirmez."""
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", None)])]
    )

    assert is_known_artist(_resolved("t9", "Thoroughfare", "Ethel Cain", "a1", None), known)
    assert not is_known_artist(_resolved("t9", "Baska", "Ethel Cain", "a-baska", None), known)


def test_top_artists_snapshot_contributes_artist_ids_only() -> None:
    """`top_artists` öğelerinde `artist_provider_ids` yok; kimlik kolonda
    (`provider_artist_id`) — `sync.py::_to_items` böyle yazıyor. `name` alanı da
    sanatçı adı, parça adı değil: parça anahtarlarına girmemeli."""
    snapshot = Snapshot(
        snapshot_type=SnapshotType.top_artists,
        captured_at=datetime.now(UTC),
        items=[
            SnapshotItem(
                rank=1,
                provider_artist_id="a1",
                weight=1.0,
                item_metadata={"name": "Ethel Cain", "genres": [], "popularity": 50},
            )
        ],
    )

    known = build_known_set([snapshot])

    assert known.artist_ids == frozenset({"a1"})
    assert known.track_names == frozenset()
    assert known.track_ids == frozenset()


def test_known_sets_are_not_truncated() -> None:
    """Bölüm limitleri istem bloğunu kısaltır; ölçüm kümeleri tam kalmalı
    (spec §4). Aksi hâlde tanıdıklık oranı kendi ölçüm aracını yanıltır."""
    items = [
        _track_item(f"t{i}", f"Sarki {i}", f"Sanatci {i}", f"a{i}", None)
        for i in range(200)
    ]

    known = build_known_set([_track_snapshot(items)])

    assert len(known.track_ids) == 200
    assert len(known.artist_ids) == 200


def test_item_without_metadata_still_contributes_its_id() -> None:
    """`recently_played` sadeleştirilmiş nesne döndürebiliyor: ad yok ama kimlik
    var, o kimlik ölçüme girmeli."""
    bare = SnapshotItem(rank=1, provider_track_id="t9", weight=1.0, item_metadata={})

    known = build_known_set([_track_snapshot([bare])])

    assert known.track_ids == frozenset({"t9"})
    assert known.track_names == frozenset()


def test_empty_snapshots_give_empty_sets() -> None:
    known = build_known_set([])

    assert known.track_ids == frozenset()
    assert known.isrcs == frozenset()
    assert known.track_names == frozenset()
    assert known.artist_ids == frozenset()
