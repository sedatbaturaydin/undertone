"""LLM betimleme doldurma turu.

Orkestrasyon: hedefleri seç → tek çağrıda betimlet → birleştir → damgala.
Karar mantığı `describe.py`'de (saf), depo erişimi protokol üzerinden; burada
yalnızca sıra var.

Günlük tavan LLM çağrısından ÖNCE kontrol edilir: tavan dolduysa hiç çıkılmaz.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.repositories.protocols import ArtistMetadataRepository
from app.services.metadata.describe import ArtistDescription, merge_tags
from app.services.metadata.models import DescribeTarget

logger = logging.getLogger(__name__)


class ArtistDescriber(Protocol):
    """`OpenAIArtistDescriber`'ın bu modülün kullandığı yüzeyi (test sahte verebilsin)."""

    async def describe(self, targets: list[DescribeTarget]) -> list[ArtistDescription]: ...


@dataclass(frozen=True)
class DescribeRoundResult:
    """`run_describe_round`'un dönüşü.

    `written`: ETİKET YAZILAN sanatçı sayısı — worker'ın idle-hook `True`/`False`
    sözleşmesi bunu kullanır (`written > 0`).

    `unproductive`: tur describer'ı ÇAĞIRDI ama hiçbir hedefi DAMGALAMADI (bkz.
    modül docstring'i: damgalama ile çağrı ayrı şeyler — `DescribeCircuitBreaker`
    bu alanı sayar, `written`'ı değil). Hedef yoksa ya da günlük tavan turu daha
    describer'a çıkmadan durdurduysa `False`'tur: bunlar "yapacak iş yoktu"
    demektir, "iş denendi de başarısız oldu" değil. "unknown" gibi etiketsiz ama
    damgalanan bir sonuç da `unproductive=False`'tur — negatif önbellek ilerlemedir.
    """

    written: int
    unproductive: bool


async def run_describe_round(
    describer: ArtistDescriber,
    artists: ArtistMetadataRepository,
    *,
    batch_size: int,
    min_distinct: int,
    daily_limit: int,
    now: datetime | None = None,
) -> DescribeRoundResult:
    """Bir tur çalıştırır ve sonucu döndürür (bkz. `DescribeRoundResult`)."""
    moment = now or datetime.now(UTC)
    # Kasıtlı sapma: spec takvim günü (>= current_date) diyor, biz yuvarlanan 24 saat
    # kullanıyoruz. Yuvarlanan pencere eşit ya da daha sıkı (gece yarısı sıfırlamasının
    # verebileceği "günde 2x tavan" açığını kapatır) — bu yüzden geri "düzeltilmesin".
    day_start = moment - timedelta(days=1)

    attempts = await artists.llm_attempts_since(day_start)
    remaining = daily_limit - attempts
    if remaining <= 0:
        return DescribeRoundResult(written=0, unproductive=False)

    targets = await artists.low_resolution_artists(
        limit=min(batch_size, remaining), min_distinct=min_distinct
    )
    if not targets:
        return DescribeRoundResult(written=0, unproductive=False)

    descriptions = await describer.describe(targets)
    by_mbid = {d.mbid: d for d in descriptions}
    existing = {t.mbid: t.tags for t in targets}

    written = 0
    stamped = 0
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
        stamped += 1
        if description.tags:
            written += 1

    logger.info(
        "Betimleme turu: hedef=%d yanıt=%d yazılan=%d",
        len(targets),
        len(descriptions),
        written,
    )
    # stamped == 0: hedef vardı, describer çağrıldı, ama tek bir kişi bile
    # damgalanmadı — modelin sistematik olarak hiçbir şey döndürmediği (ya da hata
    # verdiği) anlamına gelir. Bkz. `DescribeCircuitBreaker`.
    return DescribeRoundResult(written=written, unproductive=stamped == 0)


class DescribeCircuitBreaker:
    """Ardışık verimsiz betimleme turlarını keser.

    Neden gerekli: günlük tavan (`LLM_DESCRIBE_DAILY_LIMIT`) DAMGALANAN hedefleri
    sayar (`llm_attempts_since` → `llm_attempted_at`), ÇAĞRILANI değil — yanıtsız
    kalan bir hedef kasıtlı olarak damgalanmıyor ki bir sonraki turda yeniden
    denensin (bkz. `run_describe_round`). Bu, tavanın kendisini bir güvenlik ağı
    olmaktan çıkarabilir: model sistematik olarak hiçbir hedefi döndürmezse (kuyruğun
    kuyruğunda kalan zor hedefler, bozuk API anahtarı, tükenmiş kota → sürekli hata)
    hiçbir damga basılmaz, tavan hiç dolmaz — ve işçinin 5 saniyelik boşta-kalma
    döngüsü (`IDLE_SLEEP_SECONDS`) OpenAI'yi sonsuza dek, faturalanarak çağırır.

    Bu sınıf `run_describe_round`'u sarmalar: ardışık `max_idle_rounds` verimsiz
    turdan sonra `cooldown_seconds` boyunca describer'ı hiç çağırmaz, süre dolunca
    tek bir deneme daha yapar. Herhangi bir verimli tur sayacı sıfırlar. Durum
    yalnızca bellekte tutulur (şema değişikliği gerekmez); süreç yeniden başlarsa
    sayaç haklı olarak sıfırlanır.
    """

    def __init__(
        self,
        *,
        max_idle_rounds: int,
        cooldown_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_idle_rounds = max_idle_rounds
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._consecutive_unproductive = 0
        self._cooldown_until: float | None = None

    async def run(
        self,
        describer: ArtistDescriber,
        artists: ArtistMetadataRepository,
        *,
        batch_size: int,
        min_distinct: int,
        daily_limit: int,
        now: datetime | None = None,
    ) -> int:
        """`run_describe_round`'u koşullu çalıştırır. Dönüş: yazılan etiket sayısı."""
        moment = self._clock()
        if self._cooldown_until is not None:
            if moment < self._cooldown_until:
                return 0
            # Soğuma bitti: devre kapandı, bir deneme daha hakkı doğdu.
            self._cooldown_until = None

        result = await run_describe_round(
            describer,
            artists,
            batch_size=batch_size,
            min_distinct=min_distinct,
            daily_limit=daily_limit,
            now=now,
        )
        if result.unproductive:
            self._consecutive_unproductive += 1
            if self._consecutive_unproductive >= self._max_idle_rounds:
                logger.warning(
                    "Betimleme devre kesicisi tetiklendi: %d ardışık verimsiz tur, "
                    "%.0f sn soğumaya giriyor",
                    self._consecutive_unproductive,
                    self._cooldown_seconds,
                )
                self._cooldown_until = self._clock() + self._cooldown_seconds
                self._consecutive_unproductive = 0
        else:
            self._consecutive_unproductive = 0
        return result.written
