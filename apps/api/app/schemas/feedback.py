"""Geri bildirim API modelleri.

`items` anahtarı `position`: parça, listedeki sırasıyla adresleniyor (spec §4.2).
`provider_track_id` null olabiliyor ve item UUID'si API şemasında hiç açık değil;
`position` ise `uq_playlist_position` ile kararlı ve yanıtta zaten var. Böylece
`Playlist` şeması ve okuma yolu bu işte hiç değişmiyor.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# Parça düzeyinde üç seçenek TEK EKSENDE: menüde de birbirini dışlıyorlar (spec §3.5).
FeedbackValue = Literal["up", "down", "less_artist"]
# Playlist düzeyinde `less_artist` anlamsız: hangi sanatçı?
PlaylistVerdict = Literal["up", "down"]


class PlaylistFeedback(BaseModel):
    """Bir listenin bütün geri bildirimi; üç ucun da döndürdüğü gövde."""

    playlist: PlaylistVerdict | None = None
    items: dict[int, FeedbackValue] = Field(default_factory=dict)


class PlaylistFeedbackWrite(BaseModel):
    # `None` = geri bildirimi kaldır. Toggle İSTEMCİDE: PUT saf "bu değere ayarla"
    # kalıyor, aksi hâlde ağ tekrarı geri bildirimi sessizce silerdi (spec §3.2).
    value: PlaylistVerdict | None = None


class ItemFeedbackWrite(BaseModel):
    value: FeedbackValue | None = None
