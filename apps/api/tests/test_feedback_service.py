"""Geri bildirim servisi: doğrulama, `artist_key` türetme, durum birleştirme.

DB yok, HTTP yok: `artist_key`in nasıl türediği (spec §3.3) ve olmayan sıranın
nasıl karşılandığı bu katmanda test edilebilmeli.
"""

from __future__ import annotations

import pytest

from app.repositories.memory import InMemoryFeedbackRepository
from app.schemas.generation import Playlist, PlaylistItem
from app.services.feedback.service import FeedbackService, UnknownPosition

USER = "11111111-1111-4111-8111-111111111111"


def _playlist() -> Playlist:
    return Playlist(
        id="p1",
        title="liste",
        description="",
        items=[
            PlaylistItem(position=1, track_name="parca", artist_name="Boards of Canada"),
            PlaylistItem(position=2, track_name="baska", artist_name="Aphex Twin"),
        ],
    )


async def test_less_artist_stores_the_display_name() -> None:
    repo = InMemoryFeedbackRepository()
    await FeedbackService(repo).set_item(USER, _playlist(), 1, "less_artist")
    assert await repo.avoided_artists(USER) == ["Boards of Canada"]


async def test_artist_key_is_normalized() -> None:
    """Anahtar yazma anında türüyor: motor okurken normalize etmek zorunda kalmasın.

    Aksanlı/büyük harfli yazım aynı anahtara inmeli, yoksa aynı sanatçı iki kez
    kaçınma listesine girer ve `limit` boşuna dolar.
    """
    repo = InMemoryFeedbackRepository()
    playlist = Playlist(
        id="p1",
        title="liste",
        description="",
        items=[
            PlaylistItem(position=1, track_name="a", artist_name="Sigur Rós"),
            PlaylistItem(position=2, track_name="b", artist_name="SIGUR ROS"),
        ],
    )
    service = FeedbackService(repo)
    await service.set_item(USER, playlist, 1, "less_artist")
    await service.set_item(USER, playlist, 2, "less_artist")

    assert await repo.avoided_artists(USER) == ["SIGUR ROS"]


async def test_up_does_not_store_an_artist() -> None:
    repo = InMemoryFeedbackRepository()
    await FeedbackService(repo).set_item(USER, _playlist(), 1, "up")
    assert await repo.avoided_artists(USER) == []


async def test_unknown_position_raises() -> None:
    service = FeedbackService(InMemoryFeedbackRepository())
    with pytest.raises(UnknownPosition):
        await service.set_item(USER, _playlist(), 99, "up")


async def test_set_item_returns_the_full_state() -> None:
    """İstemci yazdıktan sonra ikinci bir GET atmıyor (spec §4.1)."""
    service = FeedbackService(InMemoryFeedbackRepository())
    await service.set_playlist(USER, "p1", "up")
    state = await service.set_item(USER, _playlist(), 2, "down")

    assert state.playlist == "up"
    assert state.items == {2: "down"}
