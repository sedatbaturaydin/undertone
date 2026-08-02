"""Streaming sağlayıcı arayüzü.

`TECH_STACK §7.4` bu metotları `user_id` alacak şekilde gösteriyor; burada access
token ile kurulan bir nesne tercih edildi, çünkü aksi halde provider token deposuna
bağımlı olurdu. Kullanıcıyı token'a çeviren tek yer `app/services/spotify/tokens.py`.
"""

from __future__ import annotations

from typing import Protocol

from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange


class MusicProvider(Protocol):
    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]: ...

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]: ...

    async def get_recently_played(self, limit: int) -> list[PlayEvent]: ...
