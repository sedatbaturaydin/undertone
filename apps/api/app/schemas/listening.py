"""Dinleme verisi modelleri.

`Snapshot` ve `SnapshotItem` repository sınırındaki tipler: ORM nesnesi bu katmanın
dışına çıkmaz. API request/response modelleri de burada.

`item_metadata` adı bilinçli: `metadata` Pydantic'te sorun çıkarmasa da SQLAlchemy
`Base.metadata` ile karışıyor ve iki katman arasında gidip gelen bir alan için
okunabilirliği düşürüyor.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.metadata import EnrichmentStatus, TasteTag
from app.services.music.models import TimeRange


class SnapshotType(StrEnum):
    top_tracks = "top_tracks"
    top_artists = "top_artists"
    recently_played = "recently_played"


class SnapshotItem(BaseModel):
    rank: int
    provider_track_id: str | None = None
    provider_artist_id: str | None = None
    weight: float
    played_at: datetime | None = None
    item_metadata: dict[str, Any] = Field(default_factory=dict)


class Snapshot(BaseModel):
    snapshot_type: SnapshotType
    time_range: TimeRange | None = None
    captured_at: datetime
    items: list[SnapshotItem] = Field(default_factory=list)


class SnapshotSummary(BaseModel):
    snapshot_type: SnapshotType
    time_range: TimeRange | None = None
    item_count: int
    ok: bool


class SyncResult(BaseModel):
    synced: bool
    skipped: bool
    last_synced_at: datetime | None = None
    snapshots: list[SnapshotSummary] = Field(default_factory=list)


class OverviewArtist(BaseModel):
    provider_artist_id: str
    name: str
    rank: int
    image_url: str | None = None


class OverviewTrack(BaseModel):
    provider_track_id: str
    name: str
    artist_name: str | None = None
    rank: int


class ListeningOverview(BaseModel):
    last_synced_at: datetime | None = None
    top_artists: list[OverviewArtist] = Field(default_factory=list)
    top_tracks: list[OverviewTrack] = Field(default_factory=list)
    recently_played_count: int = 0
    # Faz 2C: zenginleştirme durumu ve gösterim amaçlı zevk profili.
    enrichment: EnrichmentStatus = Field(default_factory=EnrichmentStatus)
    taste_tags: list[TasteTag] = Field(default_factory=list)
