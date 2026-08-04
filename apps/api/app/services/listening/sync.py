"""Dinleme verisi senkronu.

Bu modül Spotify'ı bilmez: yalnızca `MusicProvider` arayüzünü ve nötr modelleri görür
(docs/TECH_STACK.md §15.23). Böylece ileride Apple Music eklendiğinde değişmez.

Yedi çağrı paralel yapılıyor. Sıralı olsaydı yavaş DNS çözümlemesi olan makinelerde
her çağrı ayrı ayrı gecikirdi (bkz. docs/ROADMAP.md "Ortam notu").
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.repositories.protocols import ListeningSnapshotRepository
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.catalog.protocols import CatalogProvider
from app.services.listening.errors import ListeningSyncFailed
from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange
from app.services.music.protocols import MusicProvider

logger = logging.getLogger(__name__)

# Yenile düğmesine art arda basmak Spotify kotasını yakmasın.
FRESHNESS_WINDOW = timedelta(hours=1)

# Spotify'ın top items ve recently played uçlarındaki üst sınır.
ITEM_LIMIT = 50

# Spotify'ın `GET /v1/tracks` uçundaki üst sınır. 2B'nin ISRC boşluğu tipik olarak tek
# çağrıyla kapanıyor (50 recently_played öğesi).
ISRC_BACKFILL_BATCH = 50

PROVIDER = "spotify"


@dataclass(frozen=True)
class SnapshotResult:
    snapshot_type: SnapshotType
    time_range: TimeRange | None
    item_count: int
    ok: bool


@dataclass(frozen=True)
class SyncOutcome:
    synced: bool
    skipped: bool
    last_synced_at: datetime | None
    results: list[SnapshotResult]


Plan = tuple[SnapshotType, TimeRange | None, Callable[[], Awaitable[object]]]


def _rank_weight(rank: int, total: int) -> float:
    """1 − (rank−1)/n. Rank 1 → 1.0, son sıra → 1/n; hiçbir öğe tam 0 almaz.

    Zaman sönümü burada uygulanmıyor: hesaplandığı ana çakılı kalırdı. Faz 4 skorlama
    anında played_at'ten hesaplar (docs/DESIGN_NOTES.md §8.2).
    """
    if total <= 0:
        return 0.0
    return 1.0 - (rank - 1) / total


def _track_metadata(track: ProviderTrack) -> dict[str, object]:
    return {
        "name": track.name,
        "artist_names": track.artist_names,
        "artist_provider_ids": track.artist_provider_ids,
        "album_name": track.album_name,
        "isrc": track.isrc,
        "duration_ms": track.duration_ms,
        "popularity": track.popularity,
    }


def _artist_metadata(artist: ProviderArtist) -> dict[str, object]:
    return {
        "name": artist.name,
        "genres": artist.genres,
        "popularity": artist.popularity,
        "image_url": artist.image_url,
    }


def _build_plans(provider: MusicProvider) -> list[Plan]:
    plans: list[Plan] = []
    for time_range in TimeRange:
        # Varsayılan argüman: lambda döngü değişkenini yakalarsa yedi çağrı da son
        # aralıkla yapılırdı.
        plans.append(
            (
                SnapshotType.top_tracks,
                time_range,
                lambda tr=time_range: provider.get_top_tracks(tr, ITEM_LIMIT),
            )
        )
        plans.append(
            (
                SnapshotType.top_artists,
                time_range,
                lambda tr=time_range: provider.get_top_artists(tr, ITEM_LIMIT),
            )
        )
    plans.append(
        (SnapshotType.recently_played, None, lambda: provider.get_recently_played(ITEM_LIMIT))
    )
    return plans


def _to_items(snapshot_type: SnapshotType, payload: object) -> list[SnapshotItem]:
    rows = list(payload) if isinstance(payload, list) else []
    total = len(rows)

    if snapshot_type is SnapshotType.top_tracks:
        return [
            SnapshotItem(
                rank=i + 1,
                provider_track_id=t.provider_id,
                weight=_rank_weight(i + 1, total),
                item_metadata=_track_metadata(t),
            )
            for i, t in enumerate(rows)
            if isinstance(t, ProviderTrack)
        ]

    if snapshot_type is SnapshotType.top_artists:
        return [
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=a.provider_id,
                weight=_rank_weight(i + 1, total),
                item_metadata=_artist_metadata(a),
            )
            for i, a in enumerate(rows)
            if isinstance(a, ProviderArtist)
        ]

    return [
        SnapshotItem(
            rank=i + 1,
            provider_track_id=e.track.provider_id,
            # Play olaylarında sıralama ağırlığı anlamsız; zaman ağırlığı played_at'ten
            # Faz 4'te hesaplanacak.
            weight=1.0,
            played_at=e.played_at,
            item_metadata=_track_metadata(e.track),
        )
        for i, e in enumerate(rows)
        if isinstance(e, PlayEvent)
    ]


class ListeningSync:
    def __init__(
        self,
        provider: MusicProvider,
        snapshots: ListeningSnapshotRepository,
        provider_name: str = PROVIDER,
        catalog: CatalogProvider | None = None,
    ) -> None:
        self._provider = provider
        self._snapshots = snapshots
        self._provider_name = provider_name
        # Opsiyonel: verilmezse 2B davranışı bit bit aynı kalıyor ve mevcut testler
        # değişmiyor.
        self._catalog = catalog

    async def run(
        self, user_id: str, *, force: bool = False, now: datetime | None = None
    ) -> SyncOutcome:
        moment = now or datetime.now(UTC)
        last = await self._snapshots.last_captured_at(user_id, self._provider_name)

        if not force and last is not None and moment - last < FRESHNESS_WINDOW:
            return SyncOutcome(synced=False, skipped=True, last_synced_at=last, results=[])

        plans = _build_plans(self._provider)
        outcomes = await asyncio.gather(*(fetch() for _, _, fetch in plans), return_exceptions=True)

        snapshots: list[Snapshot] = []
        results: list[SnapshotResult] = []
        for (snapshot_type, time_range, _), outcome in zip(plans, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                # Sağlayıcı sorunu tüm senkronu düşürmemeli (docs/MVP.md §8.10).
                logger.warning(
                    "Dinleme senkronu kısmi hata: type=%s range=%s", snapshot_type, time_range
                )
                results.append(SnapshotResult(snapshot_type, time_range, 0, ok=False))
                continue
            items = _to_items(snapshot_type, outcome)
            snapshots.append(
                Snapshot(
                    snapshot_type=snapshot_type,
                    time_range=time_range,
                    captured_at=moment,
                    items=items,
                )
            )
            results.append(SnapshotResult(snapshot_type, time_range, len(items), ok=True))

        if not snapshots:
            raise ListeningSyncFailed("Spotify'dan hiçbir dinleme verisi alınamadı")

        await self._backfill_isrc(snapshots)
        await self._snapshots.replace(user_id, self._provider_name, snapshots)
        return SyncOutcome(synced=True, skipped=False, last_synced_at=moment, results=results)

    async def _backfill_isrc(self, snapshots: list[Snapshot]) -> None:
        """ISRC'si eksik parçaları toplu katalog okumasıyla doldurur.

        2B'nin bulgusu: Spotify `recently_played` uçunda sadeleştirilmiş track nesnesi
        döndürüyor, `external_ids` hiç gelmiyor. `DESIGN_NOTES §2.2`'nin ISRC öncelikli
        kimlik stratejisi o parçalar için çalışmazdı.

        Hata yutuluyor: ISRC eksikliği 2C'yi düşürmüyor (MusicBrainz'e ad ile gidiyor),
        o yüzden senkronu düşürmesi yanlış olur. Senkronun `return_exceptions=True`
        duruşuyla tutarlı.
        """
        if self._catalog is None:
            return

        missing = [
            item.provider_track_id
            for snapshot in snapshots
            for item in snapshot.items
            if item.provider_track_id and not item.item_metadata.get("isrc")
        ]
        if not missing:
            return

        # Sıra korunarak tekilleştiriliyor: aynı parça hem top_tracks'te hem
        # recently_played'de olabilir.
        unique = list(dict.fromkeys(missing))
        fetched: dict[str, ProviderTrack] = {}
        for start in range(0, len(unique), ISRC_BACKFILL_BATCH):
            batch = unique[start : start + ISRC_BACKFILL_BATCH]
            try:
                fetched.update(await self._catalog.get_tracks(batch))
            except Exception:  # noqa: BLE001
                logger.warning("ISRC backfill başarısız; null ISRC ile devam ediliyor")
                return

        for snapshot in snapshots:
            for item in snapshot.items:
                if not item.provider_track_id or item.item_metadata.get("isrc"):
                    continue
                track = fetched.get(item.provider_track_id)
                if track is None:
                    continue
                # Pydantic modeli değil sözlük değiştiriliyor: `item_metadata` yerinde
                # güncellenebilir.
                item.item_metadata["isrc"] = track.isrc
                if track.duration_ms is not None:
                    item.item_metadata["duration_ms"] = track.duration_ms
                if track.popularity is not None:
                    item.item_metadata["popularity"] = track.popularity
