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


class RetryVariant(StrEnum):
    """Yeniden üretme seçenekleri (MVP §4.5, spec 2026-08-29).

    Motor kolları `services/generation/steering.py`'de; burada tanımlı olmasının
    sebebi bunun bir API sözleşmesi olması (istek gövdesi ve `Generation` yanıtı
    aynı enum'u taşıyor). Şema katmanında durması ayrıca `steering` ile
    `schemas.generation` arasındaki import döngüsünü de kesiyor.
    """

    familiar = "familiar"
    discovery = "discovery"
    energetic = "energetic"
    darker = "darker"


class GenerationCreate(BaseModel):
    prompt: str = Field(min_length=1, max_length=1000)
    playlist_length: int = Field(default=25, ge=10, le=50)


class GenerationRetry(BaseModel):
    """Yeniden üretme isteği.

    Prompt YOK ve olmamalı: kaynak üretimden okunuyor. İstemcinin prompt
    gönderebilmesi bunu "yeniden üretme" değil, kaynağa iliştirilmiş gizli bir
    yeni üretim yapardı (spec §4).
    """

    variant: RetryVariant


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
    # Yeniden üretme (spec 2026-08-29 §7). İkisi de `None` = bu normal bir üretim;
    # 0013 öncesi bütün satırlar böyle okunuyor. `retry_of` kaynak SİLİNİRSE
    # `None`a düşer (FK `ON DELETE SET NULL`) ama `retry_variant` kalır: "bu bir
    # yeniden üretimdi" bilgisi kaynağın ömrüne bağlı değil ve MVP §11'in
    # "yeniden üretme oranı" metriği onu sayıyor.
    retry_of: str | None = None
    retry_variant: RetryVariant | None = None
