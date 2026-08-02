"""Saklanan dinleme verisinin özeti.

Sağlayıcıdan bağımsız: veritabanını okuyor, Spotify'a çıkmıyor. Bu yüzden
`integrations` router'ının altında değil, kendi yolunda.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies import CurrentUser, ListeningSnapshotRepoDep
from app.schemas.listening import (
    ListeningOverview,
    OverviewArtist,
    OverviewTrack,
    Snapshot,
    SnapshotType,
)
from app.services.music.models import TimeRange

router = APIRouter(prefix="/listening", tags=["listening"])

PROVIDER = "spotify"

# Ekranda 5 gösteriliyor; sayfalama gerektiren bir görünüm yok, sabit üst sınır yeterli.
OVERVIEW_LIMIT = 10

# Son ~6 ay: kullanıcının güncel zevkini en iyi temsil eden aralık.
OVERVIEW_RANGE = TimeRange.medium_term


@router.get("", response_model=ListeningOverview)
async def read_overview(
    user: CurrentUser, snapshots: ListeningSnapshotRepoDep
) -> ListeningOverview:
    artists = await snapshots.get(user.id, PROVIDER, SnapshotType.top_artists, OVERVIEW_RANGE)
    tracks = await snapshots.get(user.id, PROVIDER, SnapshotType.top_tracks, OVERVIEW_RANGE)
    recent = await snapshots.get(user.id, PROVIDER, SnapshotType.recently_played, None)

    stamps = [s.captured_at for s in (artists, tracks, recent) if s is not None]

    return ListeningOverview(
        last_synced_at=max(stamps) if stamps else None,
        top_artists=_to_artists(artists),
        top_tracks=_to_tracks(tracks),
        recently_played_count=len(recent.items) if recent else 0,
    )


def _to_artists(snapshot: Snapshot | None) -> list[OverviewArtist]:
    if snapshot is None:
        return []
    return [
        OverviewArtist(
            provider_artist_id=item.provider_artist_id or "",
            name=str(item.item_metadata.get("name") or ""),
            rank=item.rank,
            image_url=item.item_metadata.get("image_url"),
        )
        for item in snapshot.items[:OVERVIEW_LIMIT]
    ]


def _to_tracks(snapshot: Snapshot | None) -> list[OverviewTrack]:
    if snapshot is None:
        return []
    tracks: list[OverviewTrack] = []
    for item in snapshot.items[:OVERVIEW_LIMIT]:
        names = item.item_metadata.get("artist_names") or []
        tracks.append(
            OverviewTrack(
                provider_track_id=item.provider_track_id or "",
                name=str(item.item_metadata.get("name") or ""),
                artist_name=names[0] if names else None,
                rank=item.rank,
            )
        )
    return tracks
