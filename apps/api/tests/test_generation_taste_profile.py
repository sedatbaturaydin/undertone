"""Zevk profili: snapshot'lardan LLM istemine giden blok.

Saf ve DB'siz — `describe.py` ile aynı ilke: pahalı kısım (LLM) ile ucuz kısım
(biçimlendirme) ayrı test edilebilsin.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.taste_profile import build_taste_profile


def _item(rank: int, track_id: str, name: str, artist: str) -> SnapshotItem:
    return SnapshotItem(
        rank=rank,
        provider_track_id=track_id,
        weight=1.0,
        item_metadata={"name": name, "artist_names": [artist]},
    )


def _snapshot(items: list[SnapshotItem]) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        captured_at=datetime.now(UTC),
        items=items,
    )


def test_collects_tracks_and_artists() -> None:
    profile = build_taste_profile([_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")])])

    assert profile.tracks == [("Tempest", "Ethel Cain")]
    assert profile.artist_names == ["Ethel Cain"]
    assert profile.known_track_ids == frozenset({"t1"})


def test_deduplicates_across_snapshots_keeping_first() -> None:
    """Aynı parça birden çok snapshot'ta (short/medium/long term) görünüyor."""
    one = _snapshot([_item(1, "t1", "Tempest", "Ethel Cain")])
    two = _snapshot([_item(1, "t1", "Tempest", "Ethel Cain"), _item(2, "t2", "Bobby", "Alex G")])

    profile = build_taste_profile([one, two])

    assert profile.tracks == [("Tempest", "Ethel Cain"), ("Bobby", "Alex G")]


def test_respects_max_tracks_but_keeps_all_artists() -> None:
    """Parça listesi token bütçesi için kesiliyor; sanatçı adları ucuz olduğu için
    kesilmiyor (ölçüm: 123 sanatçı 630 token, 100 parça 909 token)."""
    items = [_item(i, f"t{i}", f"Sarki {i}", f"Sanatci {i}") for i in range(1, 6)]

    profile = build_taste_profile([_snapshot(items)], max_tracks=2)

    assert len(profile.tracks) == 2
    assert len(profile.artist_names) == 5


def test_skips_items_without_metadata() -> None:
    """`recently_played` sadeleştirilmiş nesne döndürebiliyor; ad yoksa satır atlanır."""
    bad = SnapshotItem(rank=1, provider_track_id="t9", weight=1.0, item_metadata={})

    profile = build_taste_profile([_snapshot([bad])])

    assert profile.tracks == []
    assert profile.known_track_ids == frozenset({"t9"})


def test_prompt_block_lists_artists_then_tracks() -> None:
    profile = build_taste_profile([_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")])])

    block = profile.as_prompt_block()

    assert "Ethel Cain" in block
    assert "Tempest — Ethel Cain" in block
