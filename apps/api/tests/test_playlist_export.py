"""Playlist export orkestrasyonu.

Sıralamanın kendisi bir iddia: playlist **çözümlemeden sonra** açılıyor. Aksi halde
hiçbir parça bulunamadığında kullanıcının Spotify hesabında boş bir playlist kalırdı —
`test_no_resolved_tracks_creates_nothing` bunu sabitliyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.repositories.memory import (
    InMemoryCatalogMatchRepository,
    InMemoryGenerationRepository,
    InMemoryPlaylistRepository,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
from app.services.catalog.errors import TargetPlaylistMissing
from app.services.catalog.resolver import TrackResolver
from app.services.music.models import ProviderTrack
from app.services.playlists.errors import NoTracksResolved, PlaylistNotFound
from app.services.playlists.export import PlaylistExportService, build_description

USER = "11111111-1111-4111-8111-111111111111"
PLAYLIST_ID = "22222222-2222-4222-8222-222222222222"


def track(provider_id: str, name: str, artist: str = "Phoebe Bridgers") -> ProviderTrack:
    return ProviderTrack(
        provider_id=provider_id,
        name=name,
        artist_names=[artist],
        artist_provider_ids=["sp-a1"],
        duration_ms=240_000,
    )


class FakeCatalog:
    def __init__(self, searches: dict[str, list[ProviderTrack]] | None = None) -> None:
        self._searches = searches or {}

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        return {}

    async def search_tracks(self, query, limit: int, *, offset: int = 0) -> list[ProviderTrack]:
        key = f"{query.artist_name}|{query.track_name}"
        return self._searches.get(key, [])[:limit]


class FakeExporter:
    def __init__(self, *, missing_on_replace: bool = False) -> None:
        self.created: list[tuple[str, str, bool]] = []
        self.replaced: list[tuple[str, list[str]]] = []
        self._missing_on_replace = missing_on_replace
        self._next_id = 0

    async def create_playlist(self, title: str, description: str, *, public: bool) -> str:
        self._next_id += 1
        self.created.append((title, description, public))
        return f"sp-playlist-{self._next_id}"

    async def replace_tracks(self, playlist_id: str, provider_track_ids: list[str]) -> None:
        if self._missing_on_replace and not self.created:
            # Yalnızca *mevcut* kimliğe yazmaya çalışırken 404: kullanıcı silmiş.
            raise TargetPlaylistMissing(playlist_id)
        self.replaced.append((playlist_id, list(provider_track_ids)))


def make_playlist(
    items: list[PlaylistItem] | None = None, provider_playlist_id: str | None = None
) -> Playlist:
    return Playlist(
        id=PLAYLIST_ID,
        title="Gece Yürüyüşü",
        description='"gece yürüyüşü" isteğinden üretilen örnek playlist.',
        provider_playlist_id=provider_playlist_id,
        items=items
        or [
            PlaylistItem(position=1, track_name="Motion Sickness", artist_name="Phoebe Bridgers"),
            PlaylistItem(position=2, track_name="Kyoto", artist_name="Phoebe Bridgers"),
        ],
    )


async def seed(playlist: Playlist) -> InMemoryPlaylistRepository:
    generations = InMemoryGenerationRepository()
    playlists = InMemoryPlaylistRepository(generations)
    await generations.create(
        USER,
        Generation(
            id="33333333-3333-4333-8333-333333333333",
            status=GenerationStatus.completed,
            prompt="gece yürüyüşü",
            created_at=datetime.now(UTC),
            playlist=playlist,
        ),
    )
    return playlists


def make_service(
    playlists: InMemoryPlaylistRepository,
    catalog: FakeCatalog,
    exporter: FakeExporter,
) -> PlaylistExportService:
    resolver = TrackResolver(catalog, InMemoryCatalogMatchRepository())
    return PlaylistExportService(resolver, exporter, playlists)


ALL_FOUND = FakeCatalog(
    searches={
        "Phoebe Bridgers|Motion Sickness": [track("sp-1", "Motion Sickness")],
        "Phoebe Bridgers|Kyoto": [track("sp-2", "Kyoto")],
    }
)


async def test_creates_playlist_and_writes_tracks() -> None:
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    outcome = await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID)

    assert outcome.created is True
    assert outcome.provider_playlist_id == "sp-playlist-1"
    assert [t.provider_track_id for t in outcome.exported] == ["sp-1", "sp-2"]
    assert outcome.skipped == []
    assert exporter.replaced == [("sp-playlist-1", ["sp-1", "sp-2"])]
    assert exporter.created[0][0] == "Gece Yürüyüşü"
    assert exporter.created[0][2] is False


async def test_public_flag_is_forwarded() -> None:
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID, public=True)

    assert exporter.created[0][2] is True


async def test_resolutions_are_persisted() -> None:
    """İkinci export anında olsun ve UI hangi parçanın eşleştiğini gösterebilsin."""
    playlists = await seed(make_playlist())

    await make_service(playlists, ALL_FOUND, FakeExporter()).run(USER, PLAYLIST_ID)

    stored = await playlists.get(USER, PLAYLIST_ID)
    assert stored is not None
    assert [i.provider_track_id for i in stored.items] == ["sp-1", "sp-2"]
    assert stored.provider_playlist_id == "sp-playlist-1"


async def test_already_resolved_items_are_not_resolved_again() -> None:
    playlist = make_playlist(
        items=[
            PlaylistItem(
                position=1,
                track_name="Motion Sickness",
                artist_name="Phoebe Bridgers",
                provider_track_id="sp-existing",
            )
        ]
    )
    playlists = await seed(playlist)
    exporter = FakeExporter()

    outcome = await make_service(playlists, FakeCatalog(), exporter).run(USER, PLAYLIST_ID)

    assert [t.provider_track_id for t in outcome.exported] == ["sp-existing"]
    assert outcome.skipped == []


async def test_unresolved_tracks_are_skipped_not_fatal() -> None:
    catalog = FakeCatalog(
        searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1", "Motion Sickness")]}
    )
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    outcome = await make_service(playlists, catalog, exporter).run(USER, PLAYLIST_ID)

    assert [t.provider_track_id for t in outcome.exported] == ["sp-1"]
    assert [s.position for s in outcome.skipped] == [2]
    assert outcome.skipped[0].reason == "no_match"
    assert outcome.skipped[0].track_name == "Kyoto"
    assert exporter.replaced == [("sp-playlist-1", ["sp-1"])]


async def test_no_resolved_tracks_creates_nothing() -> None:
    """422 ve Spotify'da **boş playlist bırakılmıyor** — create çözümlemeden sonra."""
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    with pytest.raises(NoTracksResolved):
        await make_service(playlists, FakeCatalog(), exporter).run(USER, PLAYLIST_ID)

    assert exporter.created == []
    assert exporter.replaced == []


async def test_reexport_reuses_existing_playlist() -> None:
    """Butona ikinci basış hesabı kopyalarla doldurmamalı."""
    playlists = await seed(make_playlist(provider_playlist_id="sp-existing-playlist"))
    exporter = FakeExporter()

    outcome = await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID)

    assert outcome.created is False
    assert outcome.provider_playlist_id == "sp-existing-playlist"
    assert exporter.created == []
    assert exporter.replaced == [("sp-existing-playlist", ["sp-1", "sp-2"])]


async def test_reexport_recreates_when_provider_playlist_is_gone() -> None:
    """Kullanıcı Spotify'da silmişse hata değil, yenisi açılır ve kimlik güncellenir."""
    playlists = await seed(make_playlist(provider_playlist_id="sp-deleted"))
    exporter = FakeExporter(missing_on_replace=True)

    outcome = await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID)

    assert outcome.created is True
    assert outcome.provider_playlist_id == "sp-playlist-1"
    assert exporter.replaced == [("sp-playlist-1", ["sp-1", "sp-2"])]

    stored = await playlists.get(USER, PLAYLIST_ID)
    assert stored is not None
    assert stored.provider_playlist_id == "sp-playlist-1"


async def test_missing_playlist_raises_not_found() -> None:
    playlists = await seed(make_playlist())

    with pytest.raises(PlaylistNotFound):
        await make_service(playlists, ALL_FOUND, FakeExporter()).run(
            USER, "44444444-4444-4444-8444-444444444444"
        )


async def test_other_users_playlist_raises_not_found() -> None:
    playlists = await seed(make_playlist())

    with pytest.raises(PlaylistNotFound):
        await make_service(playlists, ALL_FOUND, FakeExporter()).run(
            "99999999-9999-4999-8999-999999999999", PLAYLIST_ID
        )


def test_description_carries_attribution_and_is_capped() -> None:
    assert build_description(make_playlist()).startswith("Undertone · ")

    long_playlist = make_playlist()
    long_playlist.description = "x" * 500
    assert len(build_description(long_playlist)) == 300

    empty = make_playlist()
    empty.description = ""
    assert build_description(empty) == "Undertone tarafından üretildi."


def test_description_fallback_isteğin_dilinde() -> None:
    """Yedek açıklama Spotify'a yazılıyor, yani kullanıcının dilinde olmalı.

    Saklanan açıklama ÇEVRİLMİYOR: o metin üretim anında kullanıcının dilinde
    yazıldı ve dışa aktarma anında yeniden çevirmek yanlış olurdu (spec
    2026-09-05-yerellestirme §7).
    """
    empty = make_playlist()
    empty.description = ""
    assert build_description(empty, "en") == "Generated by Undertone."

    stored = make_playlist()
    assert build_description(stored, "en").startswith("Undertone · ")
    assert "gece yürüyüşü" in build_description(stored, "en")
