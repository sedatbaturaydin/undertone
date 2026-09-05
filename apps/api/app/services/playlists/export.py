"""Playlist export orkestrasyonu.

Spotify'ı bilmez: `PlaylistExporter`, `TrackResolver`, `PlaylistRepository` ve nötr
`TargetPlaylistMissing` üzerinden çalışıyor.

Adım sırası bir tasarım kararı: playlist **çözümlemeden sonra** açılıyor. Tersi olsaydı
hiçbir parça bulunamadığında kullanıcının Spotify hesabında boş bir playlist kalırdı.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.core.i18n import DEFAULT_LOCALE, Locale, Msg, translate
from app.repositories.protocols import PlaylistRepository
from app.schemas.generation import Playlist
from app.services.catalog.errors import TargetPlaylistMissing
from app.services.catalog.models import TrackRef
from app.services.catalog.protocols import PlaylistExporter
from app.services.catalog.resolver import TrackResolver
from app.services.playlists.errors import NoTracksResolved, PlaylistNotFound

logger = logging.getLogger(__name__)

# Spotify'ın playlist açıklaması tavanı.
DESCRIPTION_LIMIT = 300

ATTRIBUTION = "Undertone · "
# Yedek açıklama artık sözlükte (`Msg.SPOTIFY_PLAYLIST_FALLBACK`): bu metin
# Spotify'a yazılıyor, yani uygulamadan DIŞARI çıkıyor ve kullanıcının dilinde
# olmak zorunda (spec 2026-09-05-yerellestirme §7).


@dataclass(frozen=True)
class ExportedTrackResult:
    position: int
    track_name: str
    artist_name: str
    provider_track_id: str


@dataclass(frozen=True)
class SkippedTrackResult:
    position: int
    track_name: str
    artist_name: str
    reason: str
    best_score: float | None = None


@dataclass(frozen=True)
class ExportOutcome:
    provider_playlist_id: str
    created: bool
    exported: list[ExportedTrackResult]
    skipped: list[SkippedTrackResult]


def build_description(playlist: Playlist, locale: Locale = DEFAULT_LOCALE) -> str:
    """Atıf öneki + playlist açıklaması, Spotify tavanına kırpılmış.

    Prompt metni ayrıca taşınmıyor: üretici zaten prompt'u açıklamaya koyuyor ve iki
    kaynak ayrışırdı.

    `locale` YALNIZCA yedek metin için: saklanan açıklama üretim anında zaten
    kullanıcının dilinde yazıldı (bkz. `_run_generation`), yani onu burada
    yeniden çevirmek yanlış olurdu. Boş açıklama ise eski kayıtlarda görülüyor
    ve o cümle burada, dışa aktarma anında kuruluyor.
    """
    if not playlist.description.strip():
        return translate(locale, Msg.SPOTIFY_PLAYLIST_FALLBACK)
    return f"{ATTRIBUTION}{playlist.description}"[:DESCRIPTION_LIMIT]


class PlaylistExportService:
    def __init__(
        self,
        resolver: TrackResolver,
        exporter: PlaylistExporter,
        playlists: PlaylistRepository,
    ) -> None:
        self._resolver = resolver
        self._exporter = exporter
        self._playlists = playlists

    async def run(
        self,
        user_id: str,
        playlist_id: str,
        *,
        public: bool = False,
        locale: Locale = DEFAULT_LOCALE,
    ) -> ExportOutcome:
        playlist = await self._playlists.get(user_id, playlist_id)
        if playlist is None:
            raise PlaylistNotFound(playlist_id)

        exported, skipped, new_resolutions = await self._resolve_items(playlist)
        if not exported:
            # Spotify'da hiçbir şey açılmadı: sıralama tam bu yüzden böyle.
            raise NoTracksResolved(playlist_id)

        if new_resolutions:
            await self._playlists.save_resolutions(playlist_id, new_resolutions)

        track_ids = [t.provider_track_id for t in exported]
        provider_playlist_id, created = await self._write(
            playlist, playlist_id, track_ids, public, locale
        )

        return ExportOutcome(
            provider_playlist_id=provider_playlist_id,
            created=created,
            exported=exported,
            skipped=skipped,
        )

    async def _resolve_items(
        self, playlist: Playlist
    ) -> tuple[list[ExportedTrackResult], list[SkippedTrackResult], dict[int, str]]:
        exported: list[ExportedTrackResult] = []
        pending_positions: list[int] = []
        refs: list[TrackRef] = []

        for item in playlist.items:
            if item.provider_track_id:
                exported.append(
                    ExportedTrackResult(
                        position=item.position,
                        track_name=item.track_name,
                        artist_name=item.artist_name,
                        provider_track_id=item.provider_track_id,
                    )
                )
                continue
            pending_positions.append(item.position)
            refs.append(TrackRef(track_name=item.track_name, artist_name=item.artist_name))

        skipped: list[SkippedTrackResult] = []
        new_resolutions: dict[int, str] = {}
        if refs:
            by_position = {item.position: item for item in playlist.items}
            resolutions = await self._resolver.resolve(refs)
            for position, resolution in zip(pending_positions, resolutions, strict=True):
                item = by_position[position]
                if resolution.provider_track_id is None:
                    skipped.append(
                        SkippedTrackResult(
                            position=position,
                            track_name=item.track_name,
                            artist_name=item.artist_name,
                            reason=resolution.reason or "no_match",
                            best_score=resolution.confidence,
                        )
                    )
                    continue
                new_resolutions[position] = resolution.provider_track_id
                exported.append(
                    ExportedTrackResult(
                        position=position,
                        track_name=item.track_name,
                        artist_name=item.artist_name,
                        provider_track_id=resolution.provider_track_id,
                    )
                )

        # Playlist sırası korunuyor: çözümleme eşzamanlı olduğu için sonuçlar karışabilir.
        exported.sort(key=lambda t: t.position)
        skipped.sort(key=lambda t: t.position)
        return exported, skipped, new_resolutions

    async def _write(
        self,
        playlist: Playlist,
        playlist_id: str,
        track_ids: list[str],
        public: bool,
        locale: Locale,
    ) -> tuple[str, bool]:
        description = build_description(playlist, locale)

        if playlist.provider_playlist_id is None:
            provider_playlist_id = await self._exporter.create_playlist(
                playlist.title, description, public=public
            )
            await self._playlists.set_provider_playlist_id(playlist_id, provider_playlist_id)
            await self._exporter.replace_tracks(provider_playlist_id, track_ids)
            return provider_playlist_id, True

        try:
            await self._exporter.replace_tracks(playlist.provider_playlist_id, track_ids)
        except TargetPlaylistMissing:
            # Kullanıcı playlist'i Spotify'da silmiş. Doğru tepki hata değil, yenisini
            # açmak ve saklanan kimliği güncellemek.
            logger.info("Hedef playlist sağlayıcıda yok; yenisi açılıyor")
            provider_playlist_id = await self._exporter.create_playlist(
                playlist.title, description, public=public
            )
            await self._playlists.set_provider_playlist_id(playlist_id, provider_playlist_id)
            await self._exporter.replace_tracks(provider_playlist_id, track_ids)
            return provider_playlist_id, True

        return playlist.provider_playlist_id, False
