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


async def test_sebep_yaziliyor_ve_geri_donuyor() -> None:
    repo = InMemoryFeedbackRepository()

    await repo.set_item(USER, "p1", 3, "down", None, "wrong_track")

    state = await repo.get_for_playlist(USER, "p1")
    assert state.items[3] == "down"
    assert state.item_reasons[3] == "wrong_track"


async def test_sebepsiz_down_sozlukte_YER_TUTMUYOR() -> None:
    """Atlama oranı ölçülebilsin diye NULL; boş string değil."""
    repo = InMemoryFeedbackRepository()

    await repo.set_item(USER, "p1", 3, "down", None, None)

    state = await repo.get_for_playlist(USER, "p1")
    assert state.items[3] == "down"
    assert 3 not in state.item_reasons


async def test_down_dan_up_a_gecis_sebebi_TEMIZLIYOR() -> None:
    """`reason_only_for_down` CHECK'inin koruduğu şey: bayat sebep kalmamalı."""
    repo = InMemoryFeedbackRepository()
    await repo.set_item(USER, "p1", 3, "down", None, "too_random")

    await repo.set_item(USER, "p1", 3, "up", None, None)

    state = await repo.get_for_playlist(USER, "p1")
    assert state.items[3] == "up"
    assert 3 not in state.item_reasons


async def test_kaldirma_sebebi_de_siliyor() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_item(USER, "p1", 3, "down", None, "not_for_me")

    await repo.set_item(USER, "p1", 3, None, None, None)

    state = await repo.get_for_playlist(USER, "p1")
    assert state.items == {}
    assert state.item_reasons == {}


async def test_playlist_duzeyi_sebep_tasiyor() -> None:
    repo = InMemoryFeedbackRepository()

    await repo.set_playlist(USER, "p1", "down", "too_familiar")

    state = await repo.get_for_playlist(USER, "p1")
    assert state.playlist == "down"
    assert state.playlist_reason == "too_familiar"


async def test_playlist_duzeyinde_down_dan_up_a_gecis_sebebi_temizliyor() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_playlist(USER, "p1", "down", "too_random")

    await repo.set_playlist(USER, "p1", "up", None)

    state = await repo.get_for_playlist(USER, "p1")
    assert state.playlist == "up"
    assert state.playlist_reason is None
