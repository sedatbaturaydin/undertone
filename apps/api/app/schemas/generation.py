"""Playlist üretimi için API request/response modelleri.

Faz 1'de üretim sahtedir (stub); yapı, gerçek öneri motoru geldiğinde (Faz 5)
değişmeyecek şekilde tasarlanmıştır.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, computed_field

from app.schemas.intent import PromptIntent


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
    # 0009 öncesi üretimlerde None; arayüz o durumda süreyi gizliyor.
    duration_ms: int | None = None
    # 0010 öncesi üretimlerde None; arayüz o durumda renk karesine düşüyor.
    album_image_url: str | None = None
    relevance_score: float | None = None
    explanation: str | None = None


class Playlist(BaseModel):
    id: str
    title: str
    description: str
    items: list[PlaylistItem]
    provider_playlist_id: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def provider_playlist_url(self) -> str | None:
        """Spotify derin bağlantısı. Kolon değil: `provider_playlist_id`'den türüyor.

        Saklamak, senkronize tutulacak ikinci bir alan yaratırdı.
        """
        if self.provider_playlist_id is None:
            return None
        return f"https://open.spotify.com/playlist/{self.provider_playlist_id}"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def resolved_count(self) -> int:
        """Katalogda eşleşmiş parça sayısı; mobil "N/M aktarılabilir" gösteriyor."""
        return sum(1 for item in self.items if item.provider_track_id is not None)


class Generation(BaseModel):
    id: str
    status: GenerationStatus
    prompt: str
    created_at: datetime
    completed_at: datetime | None = None
    playlist: Playlist | None = None
    # Faz 3: LLM'in (ya da fallback'in) çıkardığı intent. Faz 4 bunu okuyacak;
    # API yanıtında da taşınıyor ki uçtan uca doğrulama tarayıcıdan yapılabilsin.
    parsed_intent: PromptIntent | None = None
    # Faz 1 uyarısı: sahte veri; gerçek metadata/skorlama Faz 3-5'te gelir.
    is_stub: bool = False
