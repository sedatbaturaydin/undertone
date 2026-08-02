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
