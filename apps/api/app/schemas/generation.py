"""Playlist üretimi için API request/response modelleri.

Faz 1'de üretim sahtedir (stub); yapı, gerçek öneri motoru geldiğinde (Faz 5)
değişmeyecek şekilde tasarlanmıştır.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class GenerationStatus(StrEnum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class GenerationCreate(BaseModel):
    prompt: str = Field(min_length=1, max_length=1000)
    playlist_length: int = Field(default=25, ge=10, le=50)


class PlaylistItem(BaseModel):
    position: int
    track_name: str
    artist_name: str
    album_name: str | None = None
    provider_track_id: str | None = None
    relevance_score: float | None = None
    explanation: str | None = None


class Playlist(BaseModel):
    id: str
    title: str
    description: str
    items: list[PlaylistItem]
    provider_playlist_id: str | None = None


class Generation(BaseModel):
    id: str
    status: GenerationStatus
    prompt: str
    created_at: datetime
    completed_at: datetime | None = None
    playlist: Playlist | None = None
    # Faz 1 uyarısı: sahte veri; gerçek metadata/skorlama Faz 3-5'te gelir.
    is_stub: bool = False
