"""Ortak FastAPI dependency'leri."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.crypto import TokenCipher, build_token_cipher
from app.core.i18n import Locale, parse_accept_language
from app.core.security import AuthError, decode_supabase_jwt
from app.db.session import get_sessionmaker
from app.repositories.memory import (
    InMemoryArtistMetadataRepository,
    InMemoryCatalogMatchRepository,
    InMemoryCreditRepository,
    InMemoryEnrichmentJobRepository,
    InMemoryFeedbackRepository,
    InMemoryGenerationRepository,
    InMemoryListeningReportRepository,
    InMemoryListeningSnapshotRepository,
    InMemoryPlaylistRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryUserRepository,
)
from app.repositories.protocols import (
    ArtistMetadataRepository,
    CatalogMatchRepository,
    EnrichmentJobRepository,
    FeedbackRepository,
    GenerationRepository,
    ListeningReportRepository,
    ListeningSnapshotRepository,
    PlaylistRepository,
    StreamingConnectionRepository,
    UserRepository,
)
from app.repositories.sql import (
    SqlArtistMetadataRepository,
    SqlCatalogMatchRepository,
    SqlCreditRepository,
    SqlEnrichmentJobRepository,
    SqlFeedbackRepository,
    SqlGenerationRepository,
    SqlListeningReportRepository,
    SqlListeningSnapshotRepository,
    SqlPlaylistRepository,
    SqlStreamingConnectionRepository,
    SqlUserRepository,
)
from app.schemas.user import User
from app.services.auth.admin import SupabaseAdminClient
from app.services.credits import CreditService
from app.services.generation.catalog_pool import ArtistTrackCache
from app.services.llm.openai import (
    OpenAIArtistPicker,
    OpenAIAuditor,
    OpenAICurator,
    OpenAIFamiliarityReader,
    OpenAIPlaylistGenerator,
    OpenAIPromptInterpreter,
    OpenAIReportWriter,
)
from app.services.llm.protocols import (
    ArtistPicker,
    FamiliarityReader,
    PlaylistCurator,
    PlaylistGenerator,
    PromptInterpreter,
    ReportWriter,
    SelectionAuditor,
)
from app.services.metadata.wikidata import WikidataSpotifyProvider
from app.services.spotify.oauth import SpotifyOAuthClient
from app.services.spotify.tokens import SpotifyTokenManager

_bearer = HTTPBearer(auto_error=False)

SettingsDep = Annotated[Settings, Depends(get_settings)]

# Süreç ömürlü bellek içi depolar: DATABASE_URL yokken kullanılır. Modül seviyesinde
# tutuluyor ki istekler arasında veri korunsun.
_memory_users = InMemoryUserRepository()
_memory_generations = InMemoryGenerationRepository()
_memory_connections = InMemoryStreamingConnectionRepository()
_memory_snapshots = InMemoryListeningSnapshotRepository()
_memory_users.bind_generations(_memory_generations)
_memory_users.bind_connections(_memory_connections)
_memory_users.bind_snapshots(_memory_snapshots)
# Metadata depoları `bind_*` edilmiyor: kullanıcı silinince temizlenmemeleri gerekiyor,
# global cache oldukları için (spec §5).
_memory_artists = InMemoryArtistMetadataRepository()
_memory_jobs = InMemoryEnrichmentJobRepository()
# Katalog cache'i de aynı gerekçeyle global: bağlanmazsa anahtarsız `pnpm api:dev` her
# export'ta Spotify'a yeniden gider.
_memory_catalog_matches = InMemoryCatalogMatchRepository()
# Playlist deposu üretim deposunun üzerinde duruyor ve **aynı** örneği görmek zorunda:
# ayrı bir örnek olsa bellek içi modda export "playlist bulunamadı" derdi.
_memory_playlists = InMemoryPlaylistRepository(_memory_generations)
# Kredi deposu da süreç ömürlü: bakiye istekler arasında korunmalı (diğerleriyle aynı
# gerekçe). Kullanıcı başına `asyncio.Lock` içerdiğinden test ortamında TEK bir örneği
# testler arası paylaşmak yerine `conftest.py` her testte taze bir tane enjekte ediyor.
_memory_credits = InMemoryCreditRepository()
_memory_feedback = InMemoryFeedbackRepository()
# Aylık rapor deposu: süreç ömürlü, diğerleriyle aynı gerekçe -- rapor istekler
# arasında korunmalı, yoksa parmak izi kontrolü her istekte yeniden üretirdi.
_memory_reports = InMemoryListeningReportRepository()

# V2 havuzunun sanatçı arama cache'i. Süreç seviyesinde ve kullanıcıdan bağımsız:
# sanatçı kataloğu herkes için aynı, ve asıl kazanç ÜRETİMLER ARASI tekrar
# (aynı kullanıcının zevk komşuluğu her üretimde büyük ölçüde aynı sanatçılar).
# Cache'siz koşuldu ve Spotify 429 döndürdü (canlı bulgu 2026-08-23, 28 kez).
_artist_track_cache = ArtistTrackCache()


async def get_user_repository(settings: SettingsDep) -> AsyncIterator[UserRepository]:
    """DATABASE_URL varsa SQL, yoksa bellek içi depo."""
    if not settings.has_database:
        yield _memory_users
        return
    maker = get_sessionmaker()
    assert maker is not None  # has_database True ise sessionmaker da vardır
    async with maker() as session:
        yield SqlUserRepository(session)


async def get_generation_repository(
    settings: SettingsDep,
) -> AsyncIterator[GenerationRepository]:
    if not settings.has_database:
        yield _memory_generations
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlGenerationRepository(session)


async def get_streaming_repository(
    settings: SettingsDep,
) -> AsyncIterator[StreamingConnectionRepository]:
    if not settings.has_database:
        yield _memory_connections
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlStreamingConnectionRepository(session)


async def get_artist_metadata_repository(
    settings: SettingsDep,
) -> AsyncIterator[ArtistMetadataRepository]:
    if not settings.has_database:
        yield _memory_artists
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlArtistMetadataRepository(session)


async def get_enrichment_job_repository(
    settings: SettingsDep,
) -> AsyncIterator[EnrichmentJobRepository]:
    if not settings.has_database:
        yield _memory_jobs
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlEnrichmentJobRepository(session)


async def get_catalog_match_repository(
    settings: SettingsDep,
) -> AsyncIterator[CatalogMatchRepository]:
    if not settings.has_database:
        yield _memory_catalog_matches
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlCatalogMatchRepository(session)


async def get_feedback_repository(settings: SettingsDep) -> AsyncIterator[FeedbackRepository]:
    if not settings.has_database:
        yield _memory_feedback
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlFeedbackRepository(session)


async def get_listening_report_repository(
    settings: SettingsDep,
) -> AsyncIterator[ListeningReportRepository]:
    if not settings.has_database:
        yield _memory_reports
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlListeningReportRepository(session)


async def get_playlist_repository(settings: SettingsDep) -> AsyncIterator[PlaylistRepository]:
    if not settings.has_database:
        yield _memory_playlists
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlPlaylistRepository(session)


UserRepoDep = Annotated[UserRepository, Depends(get_user_repository)]
GenerationRepoDep = Annotated[GenerationRepository, Depends(get_generation_repository)]
StreamingConnectionRepoDep = Annotated[
    StreamingConnectionRepository, Depends(get_streaming_repository)
]
ArtistMetadataRepoDep = Annotated[
    ArtistMetadataRepository, Depends(get_artist_metadata_repository)
]
EnrichmentJobRepoDep = Annotated[
    EnrichmentJobRepository, Depends(get_enrichment_job_repository)
]
CatalogMatchRepoDep = Annotated[
    CatalogMatchRepository, Depends(get_catalog_match_repository)
]
PlaylistRepoDep = Annotated[PlaylistRepository, Depends(get_playlist_repository)]
FeedbackRepoDep = Annotated[FeedbackRepository, Depends(get_feedback_repository)]
ListeningReportRepoDep = Annotated[
    ListeningReportRepository, Depends(get_listening_report_repository)
]


# LLM_MODEL boşken kullanılacak model. Kullanıcı kararı (2026-08-08): reasoning'siz,
# öngörülebilir fatura. Değiştirmek .env'de tek satır.
DEFAULT_LLM_MODEL = "gpt-4.1-mini"


def get_prompt_interpreter(settings: SettingsDep) -> PromptInterpreter | None:
    """Anahtar yoksa None; endpoint fallback intent üretir (anahtarsız dev çalışır)."""
    if not settings.openai_api_key:
        return None
    return OpenAIPromptInterpreter(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


PromptInterpreterDep = Annotated[PromptInterpreter | None, Depends(get_prompt_interpreter)]


def get_playlist_generator(settings: SettingsDep) -> PlaylistGenerator | None:
    """Anahtar yoksa None; endpoint skorlama yoluna düşer (anahtarsız dev çalışır)."""
    if not settings.openai_api_key:
        return None
    return OpenAIPlaylistGenerator(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


PlaylistGeneratorDep = Annotated[PlaylistGenerator | None, Depends(get_playlist_generator)]


def get_wikidata_lookup(settings: SettingsDep) -> WikidataSpotifyProvider | None:
    # Test suite'i bayrağı kapatıyor (conftest): ağa sessizce çıkan test olmasın.
    if not settings.jit_enrichment_enabled:
        return None
    return WikidataSpotifyProvider(prefer_ipv4=settings.prefer_ipv4_egress)


WikidataLookupDep = Annotated[WikidataSpotifyProvider | None, Depends(get_wikidata_lookup)]


def get_token_cipher(settings: SettingsDep) -> TokenCipher | None:
    """Anahtar yoksa None; çağıran endpoint 503 döner."""
    return build_token_cipher(settings)


TokenCipherDep = Annotated[TokenCipher | None, Depends(get_token_cipher)]


def get_spotify_oauth(settings: SettingsDep) -> SpotifyOAuthClient | None:
    """Spotify yapılandırılmamışsa None; çağıran endpoint 503 döner."""
    if not settings.has_spotify:
        return None
    assert settings.spotify_client_id is not None
    assert settings.spotify_client_secret is not None
    return SpotifyOAuthClient(
        settings.spotify_client_id,
        settings.spotify_client_secret,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


SpotifyOAuthDep = Annotated[SpotifyOAuthClient | None, Depends(get_spotify_oauth)]


async def get_listening_repository(
    settings: SettingsDep,
) -> AsyncIterator[ListeningSnapshotRepository]:
    if not settings.has_database:
        yield _memory_snapshots
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlListeningSnapshotRepository(session)


ListeningSnapshotRepoDep = Annotated[
    ListeningSnapshotRepository, Depends(get_listening_repository)
]


def get_spotify_token_manager(
    oauth: SpotifyOAuthDep,
    cipher: TokenCipherDep,
    connections: StreamingConnectionRepoDep,
) -> SpotifyTokenManager | None:
    """Spotify veya şifreleme yapılandırılmamışsa None; çağıran endpoint 503 döner."""
    if oauth is None or cipher is None:
        return None
    return SpotifyTokenManager(connections, cipher, oauth)


SpotifyTokenManagerDep = Annotated[SpotifyTokenManager | None, Depends(get_spotify_token_manager)]


async def get_current_user(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    users: UserRepoDep,
) -> User:
    if credentials is None:
        raise AuthError("Authorization header eksik")

    claims = decode_supabase_jwt(credentials.credentials, settings)
    user_id = claims.get("sub")
    if not user_id:
        raise AuthError("Token 'sub' claim'i içermiyor")

    try:
        # Supabase daima UUID sub üretir. Format doğrulaması, UUID kolonuna geçersiz
        # değer gitmesini engeller ve 500 yerine 401 döndürmemizi sağlar.
        uuid.UUID(str(user_id))
    except ValueError as exc:
        raise AuthError("Token 'sub' claim'i geçerli bir UUID değil") from exc

    user = User(id=str(user_id), email=claims.get("email"))
    # Kullanıcı kaydı ilk kimlikli istekte oluşturulur (JIT provisioning): trigger
    # kurmaya veya auth.users'a FK bağlamaya gerek kalmaz.
    await users.ensure_user(user.id, user.email)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_admin_client(settings: SettingsDep) -> SupabaseAdminClient | None:
    """Service role key yapılandırılmamışsa None — yerel geliştirmede silme yarım çalışır."""
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return None
    return SupabaseAdminClient(
        settings.supabase_url,
        settings.supabase_service_role_key,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


AdminClientDep = Annotated[SupabaseAdminClient | None, Depends(get_admin_client)]


def get_report_writer(settings: SettingsDep) -> ReportWriter | None:
    """Aylık raporun ifadeleri. Anahtar yoksa None — rapor ifadesiz üretilir
    (kalite katmanı, bağımlılık değil)."""
    if not settings.openai_api_key:
        return None
    return OpenAIReportWriter(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


ReportWriterDep = Annotated[ReportWriter | None, Depends(get_report_writer)]


def get_familiarity_reader(settings: SettingsDep) -> FamiliarityReader | None:
    """V2 pass 0: isteğin tanıdıklık talebi. Anahtar yoksa None — hat okumasız
    çalışır ve motor varsayılan kolunda kalır (kalite katmanı, bağımlılık değil).
    """
    if not settings.openai_api_key:
        return None
    return OpenAIFamiliarityReader(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


FamiliarityReaderDep = Annotated[
    FamiliarityReader | None, Depends(get_familiarity_reader)
]


def get_artist_picker(settings: SettingsDep) -> ArtistPicker | None:
    """V2 pass 1. Anahtar yoksa None; endpoint V1/skorlama yoluna düşer."""
    if not settings.openai_api_key:
        return None
    return OpenAIArtistPicker(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


ArtistPickerDep = Annotated[ArtistPicker | None, Depends(get_artist_picker)]


def get_playlist_curator(settings: SettingsDep) -> PlaylistCurator | None:
    """V2 pass 2. Anahtar yoksa None — hat kürasyonsuz da çalışır (havuz sırası),
    ama `llm_v2` yolu zaten anahtar gerektiriyor."""
    if not settings.openai_api_key:
        return None
    return OpenAICurator(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


PlaylistCuratorDep = Annotated[PlaylistCurator | None, Depends(get_playlist_curator)]


def get_selection_auditor(settings: SettingsDep) -> SelectionAuditor | None:
    """V2 pass 3: duruş denetimi. Anahtar yoksa None — hat denetimsiz çalışır ve
    küratörün seçimi olduğu gibi kalır (kalite katmanı, bağımlılık değil)."""
    if not settings.openai_api_key:
        return None
    return OpenAIAuditor(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


SelectionAuditorDep = Annotated[SelectionAuditor | None, Depends(get_selection_auditor)]


def get_artist_track_cache() -> ArtistTrackCache:
    """Süreç ömürlü tek örnek: istekler arasında yaşamalı, yoksa hiçbir şey
    cache'lenmiş olmaz (`_memory_catalog_matches` ile aynı gerekçe)."""
    return _artist_track_cache


ArtistTrackCacheDep = Annotated[ArtistTrackCache, Depends(get_artist_track_cache)]


async def get_credit_service(settings: SettingsDep) -> AsyncIterator[CreditService]:
    def now() -> datetime:
        return datetime.now(UTC)

    if not settings.has_database:
        yield CreditService(
            _memory_credits,
            welcome_amount=settings.credits_welcome_amount,
            monthly_amount=settings.credits_monthly_amount,
            now=now,
        )
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield CreditService(
            SqlCreditRepository(session),
            welcome_amount=settings.credits_welcome_amount,
            monthly_amount=settings.credits_monthly_amount,
            now=now,
        )


CreditServiceDep = Annotated[CreditService, Depends(get_credit_service)]


def get_locale(accept_language: Annotated[str | None, Header()] = None) -> Locale:
    """İsteğin dili (spec: 2026-09-05-yerellestirme §7).

    Hata metinleri buna İHTİYAÇ DUYMUYOR: onlar anahtar olarak fırlatılıyor ve
    `app/main.py`teki işleyici başlığı kendisi okuyor. Bu bağımlılık, dilin
    gövde içinde gerektiği tek yer için var: Spotify'a yazılan playlist
    açıklaması, yani uygulamadan DIŞARI çıkan metin.
    """
    return parse_accept_language(accept_language)


LocaleDep = Annotated[Locale, Depends(get_locale)]
