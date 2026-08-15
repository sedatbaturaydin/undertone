"""Dinleme senkronu.

Servis yalnızca MusicProvider'ı görüyor; testler sahte bir provider veriyor ve hiç
Spotify'a çıkmıyor. Kısmi hata davranışı ayrıca test ediliyor: MVP §8.10 sağlayıcı
sorununun akışı tamamen düşürmemesini istiyor.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.repositories.memory import InMemoryListeningSnapshotRepository
from app.schemas.listening import SnapshotType
from app.services.listening.errors import ListeningSyncFailed
from app.services.listening.sync import ListeningSync
from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange

USER = str(uuid.uuid4())
NOW = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)

ALL_KEYS = {
    "top_tracks:short_term",
    "top_tracks:medium_term",
    "top_tracks:long_term",
    "top_artists:short_term",
    "top_artists:medium_term",
    "top_artists:long_term",
    "recently_played",
}


def track(n: int) -> ProviderTrack:
    return ProviderTrack(
        provider_id=f"track-{n}",
        name=f"Şarkı {n}",
        artist_names=["Phoebe Bridgers"],
        artist_provider_ids=["artist-1"],
        album_name="Albüm",
        isrc=f"USQX9170218{n}",
        duration_ms=200000,
        popularity=60,
    )


def artist(n: int) -> ProviderArtist:
    return ProviderArtist(
        provider_id=f"artist-{n}",
        name=f"Sanatçı {n}",
        genres=["indie folk"],
        popularity=70,
        image_url="https://img/small.jpg",
    )


class FakeProvider:
    """Çağrı sayılarını ölçer ve istenen çağrılarda hata fırlatır."""

    def __init__(
        self,
        track_count: int = 3,
        artist_count: int = 2,
        play_count: int = 4,
        fail_on: set[str] | None = None,
    ) -> None:
        self.track_count = track_count
        self.artist_count = artist_count
        self.play_count = play_count
        self.fail_on = fail_on or set()
        self.calls: list[str] = []

    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]:
        key = f"top_tracks:{time_range.value}"
        self.calls.append(key)
        if key in self.fail_on:
            raise RuntimeError("provider hatası")
        return [track(i + 1) for i in range(self.track_count)]

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]:
        key = f"top_artists:{time_range.value}"
        self.calls.append(key)
        if key in self.fail_on:
            raise RuntimeError("provider hatası")
        return [artist(i + 1) for i in range(self.artist_count)]

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        key = "recently_played"
        self.calls.append(key)
        if key in self.fail_on:
            raise RuntimeError("provider hatası")
        return [
            PlayEvent(track=track(i + 1), played_at=NOW - timedelta(hours=i + 1))
            for i in range(self.play_count)
        ]


@pytest.fixture
def snapshots() -> InMemoryListeningSnapshotRepository:
    return InMemoryListeningSnapshotRepository()


async def test_writes_seven_snapshots(snapshots) -> None:
    provider = FakeProvider()

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert outcome.synced is True
    assert outcome.skipped is False
    assert len(outcome.results) == 7
    assert all(r.ok for r in outcome.results)
    assert sorted(provider.calls) == sorted(ALL_KEYS)


async def test_track_snapshot_content(snapshots) -> None:
    await ListeningSync(FakeProvider(), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(USER, "spotify", SnapshotType.top_tracks, TimeRange.medium_term)
    assert snapshot is not None
    assert snapshot.captured_at == NOW
    assert [i.rank for i in snapshot.items] == [1, 2, 3]
    assert snapshot.items[0].provider_track_id == "track-1"
    assert snapshot.items[0].provider_artist_id is None
    assert snapshot.items[0].item_metadata["isrc"] == "USQX91702181"
    assert snapshot.items[0].item_metadata["name"] == "Şarkı 1"
    assert snapshot.items[0].item_metadata["artist_names"] == ["Phoebe Bridgers"]


async def test_weight_is_rank_derived(snapshots) -> None:
    """1 − (rank−1)/n: ilk sıra 1.0, son sıra 1/n; hiçbiri tam 0 olmaz."""
    await ListeningSync(FakeProvider(track_count=4), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(USER, "spotify", SnapshotType.top_tracks, TimeRange.short_term)
    assert snapshot is not None
    assert [round(i.weight, 3) for i in snapshot.items] == [1.0, 0.75, 0.5, 0.25]


async def test_recently_played_stores_played_at_and_weight_one(snapshots) -> None:
    await ListeningSync(FakeProvider(), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(USER, "spotify", SnapshotType.recently_played, None)
    assert snapshot is not None
    assert all(i.weight == 1.0 for i in snapshot.items)
    assert snapshot.items[0].played_at == NOW - timedelta(hours=1)


async def test_artist_snapshot_stores_image_and_genres(snapshots) -> None:
    await ListeningSync(FakeProvider(), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(
        USER, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert snapshot is not None
    assert snapshot.items[0].provider_artist_id == "artist-1"
    assert snapshot.items[0].item_metadata["image_url"] == "https://img/small.jpg"
    assert snapshot.items[0].item_metadata["genres"] == ["indie folk"]


async def test_freshness_guard_skips(snapshots) -> None:
    provider = FakeProvider()
    await ListeningSync(provider, snapshots).run(USER, now=NOW)
    provider.calls.clear()

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW + timedelta(minutes=30))

    assert outcome.skipped is True
    assert outcome.synced is False
    assert outcome.last_synced_at == NOW
    assert provider.calls == []


async def test_force_bypasses_freshness_guard(snapshots) -> None:
    provider = FakeProvider()
    await ListeningSync(provider, snapshots).run(USER, now=NOW)
    provider.calls.clear()

    outcome = await ListeningSync(provider, snapshots).run(
        USER, force=True, now=NOW + timedelta(minutes=30)
    )

    assert outcome.synced is True
    assert len(provider.calls) == 7


async def test_guard_expires_after_window(snapshots) -> None:
    provider = FakeProvider()
    await ListeningSync(provider, snapshots).run(USER, now=NOW)
    provider.calls.clear()

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW + timedelta(hours=2))

    assert outcome.synced is True
    assert len(provider.calls) == 7


async def test_partial_failure_keeps_successes(snapshots) -> None:
    provider = FakeProvider(fail_on={"top_tracks:long_term", "recently_played"})

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert outcome.synced is True
    assert len([r for r in outcome.results if not r.ok]) == 2
    assert (
        await snapshots.get(USER, "spotify", SnapshotType.top_tracks, TimeRange.short_term)
        is not None
    )
    assert await snapshots.get(USER, "spotify", SnapshotType.recently_played, None) is None


async def test_all_failures_raise(snapshots) -> None:
    provider = FakeProvider(fail_on=ALL_KEYS)

    with pytest.raises(ListeningSyncFailed):
        await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert await snapshots.last_captured_at(USER, "spotify") is None


async def test_empty_data_is_not_an_error(snapshots) -> None:
    """Yeni Spotify hesabında top listeler boş gelir."""
    provider = FakeProvider(track_count=0, artist_count=0, play_count=0)

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert outcome.synced is True
    assert all(r.item_count == 0 for r in outcome.results)
    snapshot = await snapshots.get(USER, "spotify", SnapshotType.top_tracks, TimeRange.short_term)
    assert snapshot is not None
    assert snapshot.items == []


class FakeCatalog:
    """Yalnızca `get_tracks` kullanılıyor; `search_tracks` çağrılırsa test kırılmalı."""

    def __init__(
        self, tracks: dict[str, ProviderTrack] | None = None, *, fail: bool = False
    ) -> None:
        self._tracks = tracks or {}
        self._fail = fail
        self.calls: list[list[str]] = []

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        self.calls.append(list(provider_ids))
        if self._fail:
            raise RuntimeError("katalog patladı")
        return {i: self._tracks[i] for i in provider_ids if i in self._tracks}

    async def search_tracks(self, query, limit: int, *, offset: int = 0) -> list[ProviderTrack]:
        raise AssertionError("backfill arama yapmamalı")


def track_without_isrc(n: int) -> ProviderTrack:
    """2B'nin bulgusu: `recently_played` sadeleştirilmiş track nesnesi döndürüyor.

    `external_ids`, `duration_ms` ve `popularity` gelmiyor; gerçek veride 332 öğenin
    50'si böyle.
    """
    base = track(n)
    return ProviderTrack(
        provider_id=base.provider_id,
        name=base.name,
        artist_names=base.artist_names,
        artist_provider_ids=base.artist_provider_ids,
        album_name=base.album_name,
        isrc=None,
        duration_ms=None,
        popularity=None,
    )


class BareRecentProvider(FakeProvider):
    """`recently_played`'i ISRC'siz döndürür; top listeler değişmez.

    Alt sınıf: `FakeProvider`'a dokunmak ona bağlı mevcut testleri kırardı.
    """

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        self.calls.append("recently_played")
        return [
            PlayEvent(track=track_without_isrc(i + 1), played_at=NOW - timedelta(hours=i + 1))
            for i in range(self.play_count)
        ]


async def recent_items(snapshots: InMemoryListeningSnapshotRepository) -> list:
    stored = await snapshots.get(USER, "spotify", SnapshotType.recently_played, None)
    assert stored is not None
    return stored.items


async def test_backfill_fills_missing_isrc(snapshots) -> None:
    """`recently_played` ISRC vermiyor; skorlama için toplu okumayla dolduruluyor."""
    catalog = FakeCatalog(tracks={f"track-{n}": track(n) for n in range(1, 5)})

    await ListeningSync(BareRecentProvider(), snapshots, catalog=catalog).run(USER)

    items = await recent_items(snapshots)
    assert [i.item_metadata["isrc"] for i in items] == [
        "USQX91702181",
        "USQX91702182",
        "USQX91702183",
        "USQX91702184",
    ]
    # `duration_ms` ve `popularity` da doluyor: ikisi de sadeleştirilmiş nesnede yok.
    assert items[0].item_metadata["duration_ms"] == 200000
    assert items[0].item_metadata["popularity"] == 60
    # Tek çağrı, tekilleştirilmiş: aynı parça hem top_tracks'te hem recently_played'de.
    assert catalog.calls == [["track-1", "track-2", "track-3", "track-4"]]


async def test_backfill_is_skipped_when_no_catalog_given(snapshots) -> None:
    """2B davranışı korunuyor: `catalog` verilmezse tek ek çağrı bile yapılmıyor."""
    outcome = await ListeningSync(BareRecentProvider(), snapshots).run(USER)

    assert outcome.synced is True
    items = await recent_items(snapshots)
    assert all(i.item_metadata["isrc"] is None for i in items)


async def test_backfill_does_not_ask_for_tracks_that_already_have_isrc(snapshots) -> None:
    """`top_tracks` ISRC taşıyor; kotayı boşa yakmamalı."""
    catalog = FakeCatalog()

    await ListeningSync(FakeProvider(), snapshots, catalog=catalog).run(USER)

    assert catalog.calls == []


async def test_backfill_failure_does_not_fail_the_sync(snapshots) -> None:
    """ISRC eksikliği 2C'yi düşürmüyor (MusicBrainz'e ad ile gidiyor); senkron sürmeli."""
    catalog = FakeCatalog(fail=True)

    outcome = await ListeningSync(BareRecentProvider(), snapshots, catalog=catalog).run(USER)

    assert outcome.synced is True
    items = await recent_items(snapshots)
    assert all(i.item_metadata["isrc"] is None for i in items)
