"""LLM betimleme doldurma turu.

Orkestrasyon: hedefleri seç → tek çağrıda betimlet → birleştir → damgala.
Karar mantığı `describe.py`'de (saf), depo erişimi protokol üzerinden; burada
yalnızca sıra var.

Günlük tavan LLM çağrısından ÖNCE kontrol edilir: tavan dolduysa hiç çıkılmaz.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.repositories.protocols import ArtistMetadataRepository
from app.services.metadata.describe import ArtistDescription, merge_tags
from app.services.metadata.models import DescribeTarget

logger = logging.getLogger(__name__)


class ArtistDescriber(Protocol):
    """`OpenAIArtistDescriber`'ın bu modülün kullandığı yüzeyi (test sahte verebilsin)."""

    async def describe(self, targets: list[DescribeTarget]) -> list[ArtistDescription]: ...


async def run_describe_round(
    describer: ArtistDescriber,
    artists: ArtistMetadataRepository,
    *,
    batch_size: int,
    min_distinct: int,
    daily_limit: int,
    now: datetime | None = None,
) -> int:
    """Bir tur. Dönüş: ETİKET YAZILAN sanatçı sayısı (0 = iş yoktu ya da tavan doldu)."""
    moment = now or datetime.now(UTC)
    day_start = moment - timedelta(days=1)

    attempts = await artists.llm_attempts_since(day_start)
    remaining = daily_limit - attempts
    if remaining <= 0:
        return 0

    targets = await artists.low_resolution_artists(
        limit=min(batch_size, remaining), min_distinct=min_distinct
    )
    if not targets:
        return 0

    descriptions = await describer.describe(targets)
    by_mbid = {d.mbid: d for d in descriptions}
    existing = {t.mbid: t.tags for t in targets}

    written = 0
    for target in targets:
        description = by_mbid.get(target.mbid)
        if description is None:
            # Model bu sanatçıyı hiç döndürmedi: damgalama, bir sonraki turda dener.
            # (Sistematik bir eksiklikse log üzerinden görünür.)
            continue
        merged = merge_tags(existing[target.mbid], description.tags)
        await artists.save_llm_description(
            target.mbid,
            tags=merged if description.tags else [],
            descriptors=description.raw,
            familiarity=description.familiarity,
        )
        if description.tags:
            written += 1

    logger.info(
        "Betimleme turu: hedef=%d yanıt=%d yazılan=%d",
        len(targets),
        len(descriptions),
        written,
    )
    return written
