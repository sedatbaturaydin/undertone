"""Zenginleştirmenin API yüzeyi.

İki davranış: `POST /sync` sonrası sanatçıların kuyruğa alınması ve `GET /listening`
yanıtındaki zenginleştirme durumu + zevk profili.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    MatchMethod,
    ResolvedArtist,
    Tag,
    TagSource,
)
from app.services.music.models import TimeRange
from tests.conftest import TEST_USER_ID

MBID_A = "aaaaaaaa-1111-1111-1111-111111111111"
MBID_B = "bbbbbbbb-1111-1111-1111-111111111111"


def artist_item(rank: int, provider_artist_id: str, name: str, genres=None) -> SnapshotItem:
    return SnapshotItem(
        rank=rank,
        provider_artist_id=provider_artist_id,
        weight=1.0 - (rank - 1) / 10,
        item_metadata={"name": name, "genres": genres or []},
    )


def track_item(rank: int, artist_ids: list[str], artist_names: list[str]) -> SnapshotItem:
    return SnapshotItem(
        rank=rank,
        provider_track_id=f"tr-{rank}",
        weight=1.0,
        item_metadata={
            "name": f"Şarkı {rank}",
            "artist_provider_ids": artist_ids,
            "artist_names": artist_names,
        },
    )


async def seed_snapshots(snapshots, *, with_tracks: bool = True) -> None:
    stored = [
        Snapshot(
            snapshot_type=SnapshotType.top_artists,
            time_range=TimeRange.medium_term,
            captured_at=datetime.now(UTC),
            items=[
                artist_item(1, "sp-a", "Radiohead", ["art rock"]),
                artist_item(2, "sp-b", "Duman"),
            ],
        )
    ]
    if with_tracks:
        stored.append(
            Snapshot(
                snapshot_type=SnapshotType.recently_played,
                time_range=None,
                captured_at=datetime.now(UTC),
                items=[track_item(1, ["sp-c"], ["Ezhel"])],
            )
        )
    await snapshots.replace(TEST_USER_ID, "spotify", stored)


# --- GET /listening ---------------------------------------------------------------


async def test_overview_reports_zero_enrichment_when_nothing_is_done(
    client, auth_headers, repos
) -> None:
    _, _, _, snapshots = repos
    await seed_snapshots(snapshots)

    body = client.get("/api/v1/listening", headers=auth_headers).json()

    assert body["enrichment"] == {"total": 3, "enriched": 0, "pending": 0, "failed": 0}
    assert body["taste_tags"] == []


async def test_overview_counts_enriched_artists(
    client, auth_headers, repos, metadata_repos
) -> None:
    _, _, _, snapshots = repos
    artists, _ = metadata_repos
    await seed_snapshots(snapshots)
    await artists.save_identity(
        ArtistRef("spotify", "sp-a", "Radiohead"),
        ResolvedArtist(MBID_A, "Radiohead", MatchMethod.exact, 0.95),
    )
    await artists.save_metadata(
        ArtistMetadata(
            mbid=MBID_A,
            name="Radiohead",
            tags=[Tag("art_rock", 1.0, TagSource.wikidata)],
            raw_genres=["art rock"],
            confidence=0.95,
            sources=["musicbrainz", "wikidata"],
            mapping_version=1,
        )
    )

    body = client.get("/api/v1/listening", headers=auth_headers).json()

    assert body["enrichment"]["total"] == 3
    assert body["enrichment"]["enriched"] == 1
    assert [t["value"] for t in body["taste_tags"]] == ["art_rock"]
    assert body["taste_tags"][0]["weight"] == 1.0


async def test_overview_reports_pending_and_failed(
    client, auth_headers, repos, metadata_repos
) -> None:
    _, _, _, snapshots = repos
    _, jobs = metadata_repos
    await seed_snapshots(snapshots)
    await jobs.enqueue([ArtistRef("spotify", "sp-a", "Radiohead")])
    claimed = await jobs.claim(limit=1)
    await jobs.fail(claimed[0].id, "üç deneme bitti")
    await jobs.enqueue([ArtistRef("spotify", "sp-b", "Duman")])

    body = client.get("/api/v1/listening", headers=auth_headers).json()

    assert body["enrichment"]["failed"] == 1
    assert body["enrichment"]["pending"] == 1


async def test_running_jobs_count_as_pending(
    client, auth_headers, repos, metadata_repos
) -> None:
    """Kullanıcı için 'işleniyor' ile 'sırada' arasında bir fark yok."""
    _, _, _, snapshots = repos
    _, jobs = metadata_repos
    await seed_snapshots(snapshots)
    await jobs.enqueue([ArtistRef("spotify", "sp-a", "Radiohead")])
    await jobs.claim(limit=1)

    body = client.get("/api/v1/listening", headers=auth_headers).json()

    assert body["enrichment"]["pending"] == 1


async def test_taste_tags_are_limited_and_sorted(
    client, auth_headers, repos, metadata_repos
) -> None:
    _, _, _, snapshots = repos
    artists, _ = metadata_repos
    await seed_snapshots(snapshots, with_tracks=False)
    for provider_artist_id, mbid, tag in (
        ("sp-a", MBID_A, "art_rock"),
        ("sp-b", MBID_B, "grunge"),
    ):
        await artists.save_identity(
            ArtistRef("spotify", provider_artist_id, "X"),
            ResolvedArtist(mbid, "X", MatchMethod.exact, 0.95),
        )
        await artists.save_metadata(
            ArtistMetadata(
                mbid=mbid,
                name="X",
                tags=[Tag(tag, 1.0, TagSource.wikidata)],
                raw_genres=[tag],
                confidence=0.9,
                sources=["musicbrainz", "wikidata"],
                mapping_version=1,
            )
        )

    body = client.get("/api/v1/listening", headers=auth_headers).json()

    values = [t["value"] for t in body["taste_tags"]]
    assert values == ["art_rock", "grunge"]
    assert body["taste_tags"][0]["weight"] >= body["taste_tags"][1]["weight"]


async def test_overview_without_any_sync(client, auth_headers) -> None:
    body = client.get("/api/v1/listening", headers=auth_headers).json()

    assert body["enrichment"] == {"total": 0, "enriched": 0, "pending": 0, "failed": 0}
    assert body["taste_tags"] == []


# --- POST /sync sonrası kuyruğa alma ---------------------------------------------


@pytest.fixture
def synced(monkeypatch, client, repos, metadata_repos):
    """`POST /sync`'i gerçek Spotify'a çıkmadan çalıştırır."""
    from app.api.v1 import integrations
    from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack

    class FakeProvider:
        async def get_top_tracks(self, time_range, limit):
            return [
                ProviderTrack(
                    provider_id="tr-1",
                    name="Creep",
                    artist_names=["Radiohead"],
                    artist_provider_ids=["sp-a"],
                )
            ]

        async def get_top_artists(self, time_range, limit):
            return [
                ProviderArtist(provider_id="sp-a", name="Radiohead", genres=["art rock"]),
                ProviderArtist(provider_id="sp-b", name="Duman", genres=["anatolian rock"]),
            ]

        async def get_recently_played(self, limit):
            return [
                PlayEvent(
                    track=ProviderTrack(
                        provider_id="tr-2",
                        name="Geceler",
                        artist_names=["Ezhel"],
                        artist_provider_ids=["sp-c"],
                    ),
                    played_at=datetime.now(UTC),
                )
            ]

    class FakeCatalog:
        """ISRC backfill'in (Faz 2D) gerçek Spotify'a çıkmasını engelliyor.

        Bu sahte **zorunlu**: yukarıdaki parçalar ISRC taşımıyor, yani backfill
        tetikleniyor. `_build_catalog` sahtelenmezse gerçek istemci kurulur ve hata
        yutulduğu için test yine geçer — sessizce ağa çıkan bir test suite'i olurdu
        (2C'de aynı sınıf hata yaşandı, bkz. ROADMAP).
        """

        def __init__(self) -> None:
            self.called = False

        async def get_tracks(self, provider_ids):
            self.called = True
            return {}

        async def search_tracks(self, query, limit, *, offset=0):
            raise AssertionError("senkron katalog araması yapmamalı")

    class FakeTokens:
        async def get_access_token(self, user_id):
            return "access-token"

    catalog = FakeCatalog()
    monkeypatch.setattr(integrations, "_build_provider", lambda *a, **k: FakeProvider())
    monkeypatch.setattr(integrations, "_build_catalog", lambda *a, **k: catalog)
    from app.api.dependencies import get_spotify_token_manager
    from app.main import app

    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokens()
    yield client
    app.dependency_overrides.pop(get_spotify_token_manager, None)


async def test_sync_enqueues_artists_from_all_three_snapshot_types(
    synced, auth_headers, metadata_repos
) -> None:
    """`recently_played`'in de dahil olması 2B'nin ISRC boşluğunu alakasız kılıyor."""
    _, jobs = metadata_repos

    response = synced.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert response.status_code == 200
    claimed = await jobs.claim(limit=50)
    assert {j.provider_entity_id for j in claimed} == {"sp-a", "sp-b", "sp-c"}


async def test_sync_carries_provider_genres_into_the_job(
    synced, auth_headers, metadata_repos
) -> None:
    """Çapraz kontrol ancak genre ipucu işe girerse üretimde çalışır."""
    _, jobs = metadata_repos

    synced.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    by_id = {j.provider_entity_id: j for j in await jobs.claim(limit=50)}
    assert by_id["sp-a"].provider_genres == ["art rock"]
    # Parçadan keşfedilen sanatçı genre taşımıyor.
    assert by_id["sp-c"].provider_genres == []


async def test_sync_skips_artists_whose_identity_was_already_attempted(
    synced, auth_headers, metadata_repos
) -> None:
    """Negatif cache dahil: 'arandı, bulunamadı' da bir sonuç."""
    artists, jobs = metadata_repos
    await artists.save_identity(
        ArtistRef("spotify", "sp-a", "Radiohead"),
        ResolvedArtist(MBID_A, "Radiohead", MatchMethod.exact, 0.95),
    )
    await artists.save_identity(
        ArtistRef("spotify", "sp-c", "Ezhel"),
        ResolvedArtist(None, "Ezhel", MatchMethod.none, 0.0),
    )

    synced.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    claimed = await jobs.claim(limit=50)
    assert {j.provider_entity_id for j in claimed} == {"sp-b"}


async def test_second_sync_creates_no_duplicate_jobs(
    synced, auth_headers, metadata_repos
) -> None:
    _, jobs = metadata_repos

    synced.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
    synced.post("/api/v1/integrations/spotify/sync?force=true", headers=auth_headers)

    claimed = await jobs.claim(limit=50)
    assert len(claimed) == 3


async def test_skipped_sync_does_not_touch_the_queue(
    synced, auth_headers, metadata_repos
) -> None:
    """Tazelik koruması senkronu atladıysa snapshot'lar değişmemiştir."""
    _, jobs = metadata_repos
    synced.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
    await jobs.claim(limit=50)  # kuyruğu boşalt

    body = synced.post("/api/v1/integrations/spotify/sync", headers=auth_headers).json()

    assert body["skipped"] is True
    assert await jobs.claim(limit=50) == []
