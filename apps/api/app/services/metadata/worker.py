"""Zenginleştirme işçisi — lifespan'de yaşayan tek asyncio görevi.

**Neden `BackgroundTasks` değil:** FastAPI 0.106'dan beri `yield`'li dependency'ler
background task'lardan önce kapatılıyor, yani arka plan işi istek session'ını
kullanamıyor (2B'de bulundu). Zenginleştirme dakikalar sürebildiği için istek yolunda da
yeri yok; `DESIGN_NOTES §2.3` bu iş için kalıcı bir job tablosu öngörüyordu.

Dayanıklılık kuyruğun kendisinden geliyor: süreç ölse bile işler tabloda duruyor ve
yeniden başlarken `running`de kalmış olanlar kurtarılıyor.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.core.config import Settings
from app.db.session import get_sessionmaker
from app.repositories.sql import (
    SqlArtistMetadataRepository,
    SqlEnrichmentJobRepository,
    SqlSweepStateRepository,
)
from app.services.llm.openai import OpenAIArtistDescriber
from app.services.metadata.backfill import DescribeCircuitBreaker
from app.services.metadata.enrichment import ArtistEnricher, enrich_via_spotify, run_round
from app.services.metadata.models import ArtistRef
from app.services.metadata.musicbrainz import MusicBrainzIdentityProvider
from app.services.metadata.ratelimit import TokenBucket
from app.services.metadata.sweep import WikidataSweeper
from app.services.metadata.wikidata import WikidataGenreProvider, WikidataSpotifyProvider

logger = logging.getLogger(__name__)

# MusicBrainz IP başına 1 istek/sn uyguluyor (docs/DESIGN_NOTES.md §2.2 ilke 5).
MUSICBRAINZ_RATE_PER_SECOND = 1.0

# Bu süredir `running` olan iş, süreç tur ortasında ölmüş demektir.
STALE_AFTER_SECONDS = 300.0

# Kuyruk boşken tur atma aralığı. Kısa tutmanın faydası yok: işler senkron sonrası
# geliyor ve kullanıcı sonucu anında beklemiyor.
IDLE_SLEEP_SECONDS = 5.0

RoundRunner = Callable[[], Awaitable[int]]
StaleRecovery = Callable[..., Awaitable[int]]
Sleeper = Callable[[float], Awaitable[None]]


class EnrichmentWorker:
    """Kuyruğu tüketen döngü.

    Turun ne yaptığını bilmiyor: `run_round` ve `recover_stale` enjekte ediliyor, böylece
    döngü davranışı veritabanı olmadan test edilebiliyor.
    """

    def __init__(
        self,
        *,
        run_round: RoundRunner,
        recover_stale: StaleRecovery,
        idle_sleep: float = IDLE_SLEEP_SECONDS,
        sleeper: Sleeper | None = None,
        idle_hook: Callable[[], Awaitable[bool]] | None = None,
    ) -> None:
        self._run_round = run_round
        self._recover_stale = recover_stale
        self._idle_sleep = idle_sleep
        self._sleep = sleeper or asyncio.sleep
        # Kuyruk boşta kaldığında çağrılır (örn. Wikidata süpürmesi); döngü işçisini
        # sürücü türünden bağımsız tutmak için enjekte ediliyor (bkz. sınıf docstring'i).
        self._idle_hook = idle_hook

    async def run_forever(self, stop: asyncio.Event) -> None:
        if stop.is_set():
            return

        try:
            recovered = await self._recover_stale(older_than_seconds=STALE_AFTER_SECONDS)
            if recovered:
                logger.info("Yarım kalmış zenginleştirme işi kurtarıldı: %s", recovered)
        except Exception:  # noqa: BLE001
            # Kurtarma başarısız olsa da döngü başlamalı; işler zaman aşımıyla yine döner.
            logger.exception("Stale iş kurtarma başarısız")

        while not stop.is_set():
            try:
                handled = await self._run_round()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                # Beklenmeyen hata işçiyi sessizce durdurursa kuyruk sonsuza kadar dolu
                # kalır ve kimse fark etmez.
                logger.exception("Zenginleştirme turu hata verdi")
                handled = 0

            if handled == 0 and not stop.is_set():
                worked = False
                if self._idle_hook is not None:
                    try:
                        worked = await self._idle_hook()
                    except asyncio.CancelledError:
                        raise
                    except Exception:  # noqa: BLE001
                        # Süpürme hatası kuyruk işçisini durduramaz.
                        logger.exception("Boşta kalma görevi hata verdi")
                if not worked:
                    await self._sleep(self._idle_sleep)


def build_worker(settings: Settings) -> EnrichmentWorker | None:
    """Yapılandırma uygunsa işçiyi kurar, değilse `None`.

    Üç kapı var ve hiçbiri hata değil:

    * `DATABASE_URL` yok → bellek içi depo modunda kalıcı kuyruk kavramı yok ve
      anahtarsız `pnpm api:dev` bozulmamalı.
    * `MUSICBRAINZ_CONTACT_EMAIL` yok → MusicBrainz tanımsız istemcileri kısıtlıyor;
      kimliksiz çağrı yapmak sözleşmeyi ihlal eder.
    * `METADATA_WORKER_ENABLED=false` → testler ve CI için açık kapatma.
    """
    if not settings.metadata_worker_enabled:
        return None
    if not settings.has_database:
        logger.info("Zenginleştirme işçisi kapalı: DATABASE_URL yok")
        return None
    if not settings.musicbrainz_contact_email:
        logger.warning(
            "Zenginleştirme işçisi kapalı: MUSICBRAINZ_CONTACT_EMAIL boş. "
            "MusicBrainz tanımlanabilir bir User-Agent bekliyor."
        )
        return None

    contact = settings.musicbrainz_contact_email
    batch_size = settings.metadata_batch_size
    prefer_ipv4 = settings.prefer_ipv4_egress
    # Bucket işçi ömrü boyunca paylaşılıyor: sınır IP başına, tur başına değil.
    bucket = TokenBucket(MUSICBRAINZ_RATE_PER_SECOND)
    # Hızlı yol sağlayıcısı işçi ömrü boyunca paylaşılıyor (bucket ile aynı gerekçe).
    spotify_lookup = WikidataSpotifyProvider(batch_size=batch_size, prefer_ipv4=prefer_ipv4)

    async def one_round() -> int:
        maker = get_sessionmaker()
        if maker is None:
            return 0
        # Session tur başına açılıyor: işçi ömrü boyunca tek session tutmak uzun ömürlü
        # bir bağlantı ve gereksiz bir transaction penceresi demek olurdu.
        async with maker() as session:
            artists_repo = SqlArtistMetadataRepository(session)
            enricher = ArtistEnricher(
                MusicBrainzIdentityProvider(contact, bucket=bucket, prefer_ipv4=prefer_ipv4),
                WikidataGenreProvider(batch_size=batch_size, prefer_ipv4=prefer_ipv4),
                artists_repo,
            )

            async def fast(refs: list[ArtistRef]) -> set[str]:
                return await enrich_via_spotify(spotify_lookup, artists_repo, refs)

            result = await run_round(
                SqlEnrichmentJobRepository(session),
                enricher,
                batch_size=batch_size,
                fast_path=fast,
            )
            return result.claimed

    async def recover(*, older_than_seconds: float) -> int:
        maker = get_sessionmaker()
        if maker is None:
            return 0
        async with maker() as session:
            return await SqlEnrichmentJobRepository(session).recover_stale(
                older_than_seconds=older_than_seconds
            )

    # Süpürme, işçinin boşta kaldığı anlara (kuyruk boş) bağlanıyor: ayrı bir görev
    # açmak yerine mevcut tur döngüsünü kullanıyor, böylece ikinci bir asyncio görevi
    # ve onun lifespan'i yönetilmiyor. Sağlayıcı hızlı yolla (`spotify_lookup`)
    # paylaşılıyor: ikisi de aynı Wikidata endpoint'ini vuruyor, ayrı örnek açmanın
    # kazancı yok.
    sweeper: WikidataSweeper | None = None
    if settings.wikidata_sweep_enabled:
        sweeper = WikidataSweeper(
            spotify_lookup,
            interval_days=settings.wikidata_sweep_interval_days,
            query_interval_seconds=settings.wikidata_sweep_query_interval_seconds,
            max_artists=settings.wikidata_sweep_max_artists,
        )

    # Betimleyici üç kapıdan geçerse kurulur: bayrak açık, API anahtarı var, model
    # belli. Süpürmeyle aynı desen — yapılandırma eksikse sessizce devre dışı.
    # `circuit`, işçi ömrü boyunca paylaşılan tek örnek: ardışık verimsiz tur
    # sayacının anlamlı olması için idle_tick çağrıları arasında hayatta kalmalı
    # (bkz. `DescribeCircuitBreaker` docstring'i — stamp-vs-call açığı).
    describer: OpenAIArtistDescriber | None = None
    circuit: DescribeCircuitBreaker | None = None
    if settings.llm_describe_enabled and settings.openai_api_key:
        describer = OpenAIArtistDescriber(
            settings.openai_api_key,
            settings.llm_model or "gpt-4.1-mini",
            prefer_ipv4=prefer_ipv4,
        )
        circuit = DescribeCircuitBreaker(
            max_idle_rounds=settings.llm_describe_max_idle_rounds,
            cooldown_seconds=settings.llm_describe_cooldown_seconds,
        )
    elif settings.llm_describe_enabled:
        logger.warning("LLM betimlemesi kapalı: OPENAI_API_KEY boş")

    async def idle_tick() -> bool:
        """Boşta kalma zinciri: önce süpürme, o iş bulamazsa betimleme.

        İlk iş bulan `True` döner ve tur biter — iki ağ işini aynı turda
        koşturmak boşta kalma anının amacına (ucuz olmak) aykırı olurdu.
        """
        maker = get_sessionmaker()
        if maker is None:
            return False
        if sweeper is not None:
            async with maker() as session:
                if await sweeper.advance_if_due(
                    SqlSweepStateRepository(session), SqlArtistMetadataRepository(session)
                ):
                    return True
        if describer is not None and circuit is not None:
            async with maker() as session:
                written = await circuit.run(
                    describer,
                    SqlArtistMetadataRepository(session),
                    batch_size=settings.llm_describe_batch_size,
                    min_distinct=settings.llm_describe_min_distinct_tags,
                    daily_limit=settings.llm_describe_daily_limit,
                )
                return written > 0
        return False

    return EnrichmentWorker(
        run_round=one_round,
        recover_stale=recover,
        idle_hook=idle_tick if (sweeper is not None or describer is not None) else None,
    )
