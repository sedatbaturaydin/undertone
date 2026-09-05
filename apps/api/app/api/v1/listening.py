"""Saklanan dinleme verisinin özeti.

Sağlayıcıdan bağımsız: veritabanını okuyor, Spotify'a çıkmıyor. Bu yüzden
`integrations` router'ının altında değil, kendi yolunda.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.dependencies import (
    ArtistMetadataRepoDep,
    CurrentUser,
    EnrichmentJobRepoDep,
    ListeningReportRepoDep,
    ListeningSnapshotRepoDep,
    ReportWriterDep,
    StreamingConnectionRepoDep,
)
from app.core.errors import AppError
from app.core.i18n import Msg
from app.schemas.listening import (
    ListeningOverview,
    OverviewArtist,
    OverviewTrack,
    Snapshot,
    SnapshotType,
)
from app.schemas.metadata import EnrichmentStatus
from app.schemas.report import ListeningReport
from app.services.metadata.collect import collect_artist_refs, taste_tags
from app.services.music.models import TimeRange
from app.services.report.service import build_report

router = APIRouter(prefix="/listening", tags=["listening"])

PROVIDER = "spotify"

# Ekranda 5 gösteriliyor; sayfalama gerektiren bir görünüm yok, sabit üst sınır yeterli.
OVERVIEW_LIMIT = 10

# Son ~6 ay: kullanıcının güncel zevkini en iyi temsil eden aralık.
OVERVIEW_RANGE = TimeRange.medium_term

# Zevk profilinde gösterilecek etiket sayısı.
TASTE_TAG_LIMIT = 8


@router.get("", response_model=ListeningOverview)
async def read_overview(
    user: CurrentUser,
    snapshots: ListeningSnapshotRepoDep,
    artists_repo: ArtistMetadataRepoDep,
    jobs: EnrichmentJobRepoDep,
) -> ListeningOverview:
    artists = await snapshots.get(user.id, PROVIDER, SnapshotType.top_artists, OVERVIEW_RANGE)
    tracks = await snapshots.get(user.id, PROVIDER, SnapshotType.top_tracks, OVERVIEW_RANGE)
    recent = await snapshots.get(user.id, PROVIDER, SnapshotType.recently_played, None)

    stamps = [s.captured_at for s in (artists, tracks, recent) if s is not None]

    # Zenginleştirme durumu üç snapshot'ın tamamındaki sanatçılara göre hesaplanıyor:
    # kuyruğa alınan küme de bu, yani sayılar kullanıcının gördüğü işle örtüşüyor.
    refs = collect_artist_refs([artists, tracks, recent], PROVIDER)
    all_ids = [r.provider_artist_id for r in refs]
    tags_by_id = await artists_repo.tags_by_provider_id(PROVIDER, all_ids)
    counts = await jobs.status_counts(PROVIDER, all_ids)

    return ListeningOverview(
        last_synced_at=max(stamps) if stamps else None,
        top_artists=_to_artists(artists),
        top_tracks=_to_tracks(tracks),
        recently_played_count=len(recent.items) if recent else 0,
        enrichment=EnrichmentStatus(
            total=len(all_ids),
            enriched=len(tags_by_id),
            pending=counts.get("pending", 0) + counts.get("running", 0),
            failed=counts.get("failed", 0),
        ),
        # Zevk profili yalnızca top_artists'ten: parçalardan gelen sanatçıların rank
        # ağırlığı yok ve profili gürültülendirirdi.
        taste_tags=taste_tags(artists, tags_by_id, limit=TASTE_TAG_LIMIT),
    )


@router.get("/report", response_model=ListeningReport)
async def read_report(
    user: CurrentUser,
    snapshots: ListeningSnapshotRepoDep,
    artists_repo: ArtistMetadataRepoDep,
    reports: ListeningReportRepoDep,
    connections: StreamingConnectionRepoDep,
    writer: ReportWriterDep,
) -> ListeningReport:
    """Son dört haftanın dinleme raporu (spec 2026-08-30).

    Kredi harcamıyor ve `Idempotency-Key` kabul etmiyor. **Yeni bir rate limit
    kovası da yok**: LLM'e çıkmanın tek yolu parmak izinin değişmesi, o da anlık
    görüntünün değişmesine bağlı ve `sync` saatte bir tazeleniyor. Sayaç eklemek
    var olan bir kapıya ikinci kilit takmak olurdu.

    Bağlantı kontrolü BU uçta var ama `GET /listening`te yok: özet saklanan
    veriyi okuyor ve bağlantısız kullanıcı için boş bir özet anlamlı; rapor ise
    hiç dolmayacak bir ekran açardı. 409 ona "bekle" değil "bağlan" diyor.
    """
    connection = await connections.get(user.id, PROVIDER)
    if connection is None or not connection.is_active:
        raise AppError(status.HTTP_409_CONFLICT, Msg.SPOTIFY_NOT_CONNECTED)

    return await build_report(
        user_id=user.id,
        snapshots=snapshots,
        artists_repo=artists_repo,
        reports=reports,
        writer=writer,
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
