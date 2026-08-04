"""Playlist export request/response modelleri.

`skipped` listesi kalıcı değil: sebepler geçici ve yeniden türetilebilir, kolona
yazılsaydı geçersiz kılma sorunu doğardı (spec §4).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PlaylistExportRequest(BaseModel):
    # Varsayılan private: otomatik üretilmiş taslağı kullanıcının herkese açık
    # profiline koymak sürpriz olur. İki scope da 2A'da alındı, yani bu bir toggle.
    public: bool = False


class ExportedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    provider_track_id: str


class SkippedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    # "no_match" | "low_confidence" | "deadline" | "provider_error"
    reason: str
    # Ulaşılan en iyi puan; `low_confidence` dışında genelde boş.
    best_score: float | None = None


class PlaylistExportResult(BaseModel):
    provider_playlist_id: str
    provider_playlist_url: str
    # Yeni mi açıldı, mevcut mu güncellendi. Mobil mesajı buna göre yazıyor.
    created: bool
    exported: list[ExportedTrack] = Field(default_factory=list)
    skipped: list[SkippedTrack] = Field(default_factory=list)
