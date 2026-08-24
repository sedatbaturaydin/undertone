from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from datetime import UTC, datetime

# `app.main` import edildiği anda lifespan'in okuduğu ayarlar `lru_cache`'e giriyor;
# bu yüzden bayrak import'lardan ÖNCE veriliyor. Aksi halde .env'inde
# MUSICBRAINZ_CONTACT_EMAIL dolu olan bir makinede TestClient gerçek bir zenginleştirme
# işçisi başlatır ve test suite MusicBrainz'e ağ çağrısı yapar.
os.environ.setdefault("METADATA_WORKER_ENABLED", "false")
# Aynı gerekçe: JIT zenginleştirme açıkken get_wikidata_lookup gerçek bir
# WikidataSpotifyProvider döner ve endpoint testleri ağa çıkar.
os.environ.setdefault("JIT_ENRICHMENT_ENABLED", "false")
# Aynı sınıf hata üçüncü kez: geliştirici makinesinde export edilmiş gerçek bir
# OPENAI_API_KEY varsa, varsayılan PLAYLIST_ENGINE=llm ile get_playlist_generator
# gerçek bir OpenAIPlaylistGenerator döner. Üretim testleri o zaman istek başına
# ~2,5k token'lık ücretli bir çağrı yapar, 15 sn yerine 40 sn'lik playlist zaman
# aşımına takılır ve gerçek ağa çıktığı için sahte transport yerine sert 502 alır
# (spec: llm-playlist-uretimi §9, final inceleme Bulgu 6).
os.environ.setdefault("OPENAI_API_KEY", "")

import jwt  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.dependencies import (  # noqa: E402
    get_artist_metadata_repository,
    get_catalog_match_repository,
    get_credit_service,
    get_enrichment_job_repository,
    get_generation_repository,
    get_listening_repository,
    get_playlist_repository,
    get_streaming_repository,
    get_user_repository,
)
from app.core.config import Settings, get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.memory import (  # noqa: E402
    InMemoryArtistMetadataRepository,
    InMemoryCatalogMatchRepository,
    InMemoryCreditRepository,
    InMemoryEnrichmentJobRepository,
    InMemoryGenerationRepository,
    InMemoryListeningSnapshotRepository,
    InMemoryPlaylistRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryUserRepository,
)
from app.services.credits import CreditService  # noqa: E402

# Supabase her zaman UUID formatında `sub` üretir; testler de bunu taklit ediyor çünkü
# users.id bir UUID kolonu ve get_current_user formatı doğruluyor.
TEST_USER_ID = "3f1b9c4e-8a2d-4c7f-9e51-2b6d0a7c1e84"
TEST_USER_EMAIL = "test@example.com"

Repos = tuple[
    InMemoryUserRepository,
    InMemoryGenerationRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryListeningSnapshotRepository,
]


@pytest.fixture
def repos() -> Repos:
    """Her test için taze bellek içi depo — testler arası veri sızıntısı olmaz."""
    users = InMemoryUserRepository()
    generations = InMemoryGenerationRepository()
    connections = InMemoryStreamingConnectionRepository()
    snapshots = InMemoryListeningSnapshotRepository()
    users.bind_generations(generations)
    users.bind_connections(connections)
    users.bind_snapshots(snapshots)
    return users, generations, connections, snapshots


MetadataRepos = tuple[InMemoryArtistMetadataRepository, InMemoryEnrichmentJobRepository]


@pytest.fixture
def metadata_repos() -> MetadataRepos:
    """Ayrı fixture: `repos` demetini genişletmek onu açan mevcut testleri kırardı."""
    return InMemoryArtistMetadataRepository(), InMemoryEnrichmentJobRepository()


CatalogRepos = tuple[InMemoryPlaylistRepository, InMemoryCatalogMatchRepository]


@pytest.fixture
def catalog_repos(repos: Repos) -> CatalogRepos:
    """Playlist deposu `repos`'un üretim deposunu görmek zorunda: ayrı bir örnek
    olsa export "playlist bulunamadı" derdi. Ayrı fixture, `metadata_repos` ile aynı
    gerekçe — `Repos` demetini genişletmek onu açan mevcut testleri kırardı."""
    _, generations, _, _ = repos
    return InMemoryPlaylistRepository(generations), InMemoryCatalogMatchRepository()


@pytest.fixture
def client(
    repos: Repos, metadata_repos: MetadataRepos, catalog_repos: CatalogRepos
) -> Iterator[TestClient]:
    users, generations, connections, snapshots = repos
    artists, jobs = metadata_repos
    playlists, catalog_matches = catalog_repos
    # Endpoint testleri auth modundan bağımsız olmalı: .env'de SUPABASE_URL dolu olduğunda
    # JWKS modu devreye girer, gerçek ağ çağrısı yapar ve testlerin imzasız token'ı
    # reddedilir. Auth modlarının kendisi test_security.py'de ayrıca test ediliyor.
    # monkeypatch yerine dependency_overrides: Depends(get_settings) fonksiyon nesnesini
    # import anında yakalar, modül attribute'unu değiştirmek etkisiz kalır.
    test_settings = Settings(_env_file=None, app_env="development")  # type: ignore[call-arg]
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_generation_repository] = lambda: generations
    app.dependency_overrides[get_streaming_repository] = lambda: connections
    app.dependency_overrides[get_listening_repository] = lambda: snapshots
    app.dependency_overrides[get_artist_metadata_repository] = lambda: artists
    app.dependency_overrides[get_enrichment_job_repository] = lambda: jobs
    app.dependency_overrides[get_playlist_repository] = lambda: playlists
    app.dependency_overrides[get_catalog_match_repository] = lambda: catalog_matches
    # Taze depo + taze CreditService, her testte: gerçek `get_credit_service`'in bellek içi
    # yolu modül seviyesi bir singleton kullanıyor ve bu dosyadaki her test aynı
    # TEST_USER_ID'yi paylaşıyor, o yüzden paylaşılan bir depo bakiyeyi testler arasında
    # sızdırır ve sonuç test SIRASINA bağlı hâle gelir (`_fresh_generation_limiter` ile
    # aynı sınıf hata). İkinci gerekçe: `asyncio.Lock` ilk kullanıldığı event loop'a
    # bağlanıyor; depo testler arasında paylaşılsa her testin kendi event loop'unda
    # "bound to a different event loop" hatası alınır.
    credits = CreditService(
        InMemoryCreditRepository(),
        welcome_amount=test_settings.credits_welcome_amount,
        monthly_amount=test_settings.credits_monthly_amount,
        now=lambda: datetime.now(UTC),
    )
    app.dependency_overrides[get_credit_service] = lambda: credits
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_token(sub: str = TEST_USER_ID, email: str = TEST_USER_EMAIL) -> str:
    """Dev-mode auth için imza doğrulaması yapılmadan çözülebilen bir token üretir."""
    return jwt.encode(
        {"sub": sub, "email": email},
        "dev-secret-key-at-least-32-bytes-long!!",
        algorithm="HS256",
    )


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token()}"}


@pytest.fixture(autouse=True)
def _fresh_generation_limiter() -> None:
    """Modül seviyesi limiter süreç ömürlü; her test temiz pencereyle başlar.

    Testler aynı TEST_USER_ID'yi paylaşıyor — sıfırlanmazsa oturumdaki 6.
    `POST /generations` (hangisi olursa) 429 alır ve alakasız bir test sıraya
    bağlı kırılır.
    """
    from app.api.v1 import generations as generations_module
    from app.core.ratelimit import SlidingWindowLimiter

    generations_module._limiter = SlidingWindowLimiter(limit=5, window_seconds=60.0)


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def _migrated_database() -> Iterator[str]:
    """Alembic migration'larını test veritabanına uygular.

    `create_all` yerine gerçek migration çalıştırılıyor çünkü doğrulanmak istenen şey
    migration'ların kendisi (bkz. docs/TECH_STACK.md §12 "migration validation").

    Ayrı bir thread'de koşuyor: env.py `asyncio.run` çağırıyor ve pytest-asyncio'nun
    çalışan event loop'u içinde bu hata verir.

    conftest'te duruyor çünkü iki ayrı test dosyası SQL entegrasyon testi içeriyor ve
    şemayı iki kez sıfırlayan iki oturum fixture'ı birbirini bozardı.
    """
    assert TEST_DATABASE_URL is not None
    from alembic import command
    from alembic.config import Config

    # Yerel değişkene alınıyor: closure içinde modül seviyesi str | None daralması kaybolur.
    url = TEST_DATABASE_URL
    failure: list[BaseException] = []

    def run() -> None:
        try:
            config = Config("alembic.ini")
            config.set_main_option("sqlalchemy.url", url)
            command.downgrade(config, "base")
            command.upgrade(config, "head")
        except BaseException as exc:  # noqa: BLE001
            failure.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    if failure:
        raise failure[0]

    yield TEST_DATABASE_URL
