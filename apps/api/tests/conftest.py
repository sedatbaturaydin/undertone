from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import urlsplit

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
    get_artist_picker,
    get_catalog_match_repository,
    get_credit_service,
    get_enrichment_job_repository,
    get_feedback_repository,
    get_generation_repository,
    get_listening_repository,
    get_playlist_repository,
    get_spotify_token_manager,
    get_streaming_repository,
    get_user_repository,
)
from app.api.v1 import generations as generations_module  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.memory import (  # noqa: E402
    InMemoryArtistMetadataRepository,
    InMemoryCatalogMatchRepository,
    InMemoryCreditRepository,
    InMemoryEnrichmentJobRepository,
    InMemoryFeedbackRepository,
    InMemoryGenerationRepository,
    InMemoryListeningSnapshotRepository,
    InMemoryPlaylistRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryUserRepository,
)
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType  # noqa: E402
from app.services.credits import CreditService  # noqa: E402
from app.services.generation.llm_artists import ArtistPick, PickedArtist  # noqa: E402
from app.services.llm.errors import PlaylistGenerationFailed  # noqa: E402
from app.services.music.models import ProviderAlbum, ProviderTrack, TimeRange  # noqa: E402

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
def credit_repo() -> InMemoryCreditRepository:
    """`credit_service`'in sardığı HAM depo, ayrı tutuluyor (`test_credits_service.py`
    ile aynı desen: `make_service` de depoyu ayrı kurup servise veriyor).

    Kontrolör bulgusu: bir testin "para hareketi gerçekten oldu mu" iddiası
    (`refund` ledger satırı VAR MI, `credits_enforced=False` iken HİÇ satır
    YAZILMADI MI) bakiye eşitliğinden ayırt edilemez -- "hiç dokunulmadı" ile
    "harcanıp iade edildi" ikisi de net bakiyeyi değiştirmez. `CreditService`
    bunu `ledger_totals` gibi toplamlarla değil tek tek satırlarla ancak somut
    depo üzerinden doğrulanabilir kılıyor; bu yüzden testler ihtiyaç duyduğunda
    depoya doğrudan erişebiliyor.
    """
    return InMemoryCreditRepository()


@pytest.fixture
def credit_service(credit_repo: InMemoryCreditRepository) -> CreditService:
    """Uygulamanın `get_credit_service` override'ına verdiğiyle AYNI örnek (Task 7).

    Ayrı bir fixture olmasının sebebi: `test_credits_api.py`'deki bazı testler bir
    üretim isteğinden ÖNCE bu servisle doğrudan `spend`/`grant` çağırıp hesabı
    hazırlamak zorunda (ör. "25 kredinin tamamını yak") -- `client` fixture'ı
    kendi içine gömülü bir `CreditService` kursaydı testin göremediği ayrı bir
    depoya yazardı. Taze depo + taze servis, her testte: gerçek
    `get_credit_service`'in bellek içi yolu modül seviyesi bir singleton kullanıyor
    ve bu dosyadaki her test aynı TEST_USER_ID'yi paylaşıyor, o yüzden paylaşılan
    bir depo bakiyeyi testler arasında sızdırır ve sonuç test SIRASINA bağlı hâle
    gelir (`_fresh_generation_limiter` ile aynı sınıf hata). İkinci gerekçe:
    `asyncio.Lock` ilk kullanıldığı event loop'a bağlanıyor; depo testler arasında
    paylaşılsa her testin kendi event loop'unda "bound to a different event loop"
    hatası alınır.
    """
    defaults = Settings(_env_file=None, app_env="development")  # type: ignore[call-arg]
    return CreditService(
        credit_repo,
        welcome_amount=defaults.credits_welcome_amount,
        monthly_amount=defaults.credits_monthly_amount,
        now=lambda: datetime.now(UTC),
    )


@pytest.fixture
def client(
    repos: Repos,
    metadata_repos: MetadataRepos,
    catalog_repos: CatalogRepos,
    credit_service: CreditService,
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
    app.dependency_overrides[get_credit_service] = lambda: credit_service
    # Taze repo: modül seviyesindeki `_memory_feedback` tekili testler arasında
    # sızardı ve bir testin yazdığı geri bildirim diğerinde görünürdü.
    feedback_repo = InMemoryFeedbackRepository()
    app.dependency_overrides[get_feedback_repository] = lambda: feedback_repo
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


# --- Task 7: `POST /generations` kredi zorlaması testlerinin fixture'ları ----------


class _CreditTestTokenManager:
    """`test_generations.FakeTokenManager` ile aynı iş, ayrı sınıf: bu dosyanın
    kendi modülünde tutulması, `test_generations.py`'nin sınıflarına bağımlılık
    kurmadan (import döngüsü/bağlılık riski olmadan) kredi testlerini bağımsız
    tutuyor."""

    async def get_access_token(self, user_id: str) -> str:
        return "fake-access-token"


class _CreditTestCatalog:
    """Kredi testleri playlist KALİTESİNİ değil kredi HAREKETLERİNİ doğruluyor;
    bu yüzden `test_generations.FakeCatalog`'un sanatçı/albüm/kota zenginliğine
    gerek yok -- tek sanatçı, tek albüm, tek parça motoru (hangisi seçilirse
    seçilsin) 201'e ulaştırmaya yetiyor."""

    async def get_artist_albums(self, artist_id: str, *, limit: int = 20) -> list[ProviderAlbum]:
        return [ProviderAlbum(provider_id=f"al-{artist_id}", name="Albüm", album_type="album")]

    async def get_album_tracks(self, album: ProviderAlbum) -> list[ProviderTrack]:
        return [
            ProviderTrack(
                provider_id="t-1",
                name="Parça",
                artist_names=["Sanatçı"],
                artist_provider_ids=["a1"],
                album_name=album.name,
                album_type=album.album_type,
                duration_ms=200_000,
            )
        ]

    async def get_saved_tracks(self, limit: int = 50) -> list[ProviderTrack]:
        return []

    async def search_tracks(
        self, query: object, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        return []


_CREDIT_TEST_SNAPSHOT = Snapshot(
    snapshot_type=SnapshotType.top_artists,
    time_range=TimeRange.medium_term,
    captured_at=datetime(2026, 8, 8, tzinfo=UTC),
    items=[
        SnapshotItem(
            rank=1, weight=1.0, provider_artist_id="a1", item_metadata={"name": "Sanatçı a1"}
        )
    ],
)


@pytest.fixture
def spotify_ready(monkeypatch: pytest.MonkeyPatch, repos: Repos) -> Iterator[None]:
    """Kredi testlerinin ihtiyaç duyduğu minimal "Spotify bağlı + dinleme verisi
    var" kurgusu. `test_generations.py` kendi (daha zengin) `spotify_ready`
    fixture'ını tanımlıyor; pytest fixture çözümü önce testi barındıran modülün
    kendi tanımına bakar, bu yüzden aynı isim burada çakışmıyor -- her dosya
    kendi sürümünü kullanmaya devam ediyor."""
    _, _, _, snapshots = repos
    asyncio.run(snapshots.replace(TEST_USER_ID, "spotify", [_CREDIT_TEST_SNAPSHOT]))

    app.dependency_overrides[get_spotify_token_manager] = lambda: _CreditTestTokenManager()
    monkeypatch.setattr(
        generations_module,
        "SpotifyCatalogProvider",
        lambda access_token, **kw: _CreditTestCatalog(),
    )
    yield
    app.dependency_overrides.pop(get_spotify_token_manager, None)


class _SpyArtistPicker:
    """V2 pass 1 sahtesi: çağrı SAYISINI tutuyor (`test_generations._StubPicker`
    yalnızca bir `called` booleanı tutuyor, kredi testinin ihtiyacı olan
    "hiç çağrılmadı" iddiası için sayaç yeterli VE daha açık)."""

    def __init__(self) -> None:
        self.call_count = 0

    async def pick(self, prompt: str, profile: object, *, count: int) -> ArtistPick:
        self.call_count += 1
        return ArtistPick(artists=[PickedArtist(name="Sanatçı")], plan="yol")


@pytest.fixture
def spy_picker() -> Iterator[_SpyArtistPicker]:
    """Kredi kontrolünün LLM'den ÖNCE kestiğini kanıtlamak için: kredisi olmayan
    kullanıcının isteği bu sahteye hiç ulaşmamalı (call_count == 0)."""
    picker = _SpyArtistPicker()
    app.dependency_overrides[get_artist_picker] = lambda: picker
    yield picker
    app.dependency_overrides.pop(get_artist_picker, None)


@pytest.fixture
def failing_pipeline(spotify_ready: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`run_llm_pipeline_v2`'yi (varsayılan motor `llm_v2`) `PlaylistGenerationFailed`
    fırlatacak şekilde sahteler -- iade testinin ihtiyacı olan 502 yolu bu.

    `ArtistPicker`'ı da sahteliyoruz: test ortamında gerçek OPENAI_API_KEY boş
    olduğu için gerçek `get_artist_picker` None döner ve motor sessizce skorlama
    yoluna düşer -- o zaman `run_llm_pipeline_v2` hiç çağrılmaz, hata da hiç
    fırlamaz ve test yanlış sebeple (motor seçimi) değil kredi mantığıyla ilgisiz
    bir sebeple başarısız/başarılı olurdu.
    """

    class _Picker:
        async def pick(self, prompt: str, profile: object, *, count: int) -> ArtistPick:
            return ArtistPick(artists=[PickedArtist(name="Sanatçı")], plan="yol")

    app.dependency_overrides[get_artist_picker] = lambda: _Picker()

    async def _explode(*args: object, **kwargs: object) -> object:
        raise PlaylistGenerationFailed("test: havuz boş")

    monkeypatch.setattr(generations_module, "run_llm_pipeline_v2", _explode)
    yield
    app.dependency_overrides.pop(get_artist_picker, None)


@pytest.fixture
def credits_disabled(client: TestClient) -> Iterator[None]:
    """Kredi zorlaması KAPALI (`credits_enforced=False`): 402 atılmıyor ama
    `spend`/`settle`/`refund` gene çağrılıyor (Task 7 düzeltmesi 1 -- bayrak
    BLOKLAMAYI kaldırıyor, ÖLÇÜMÜ değil). `client`'ı parametre olarak istiyoruz ki
    onun kurduğu `get_settings` override'ından SONRA çalışsın, yoksa `client`
    kendi `test_settings`'ini yazıp bunu ezerdi."""
    disabled_settings = Settings(_env_file=None, app_env="development", credits_enforced=False)  # type: ignore[call-arg]
    app.dependency_overrides[get_settings] = lambda: disabled_settings
    yield
    # `client` fixture'ı teardown'da zaten `dependency_overrides.clear()` çağırıyor.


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


@pytest.fixture(autouse=True)
def _fresh_artist_track_cache() -> None:
    """Sanatçı parça cache'i de süreç ömürlü (`dependencies._artist_track_cache`).

    `_fresh_generation_limiter` ile AYNI sınıf hata: sıfırlanmazsa bir testin
    katalog sahtesinden gelen parçalar başka bir testin havuzuna sızıyor ve
    kırılan test sıraya bağlı oluyor. 2026-08-29'da yeniden üretme testleri
    eklenince canlı olarak görüldü — o zamana kadar bütün V2 testleri aynı
    katalog sahtesini kullandığı için sızıntı görünmüyordu.
    """
    from app.api import dependencies
    from app.services.generation.catalog_pool import ArtistTrackCache

    dependencies._artist_track_cache = ArtistTrackCache()


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def _database_name(url: str) -> str:
    """URL'deki veritabanı adı (`postgresql+asyncpg://u:p@host:5432/undertone` -> `undertone`)."""
    return urlsplit(url).path.lstrip("/").split("?")[0]


def _target(url: str) -> tuple[str, int | None, str]:
    """Karşılaştırma anahtarı: (host, port, db adı).

    Ham string eşitliği YETMEZ: aynı veritabanına `postgresql://` ve
    `postgresql+asyncpg://` ile, ya da farklı kullanıcı/parola ile işaret eden iki
    URL karakter karakter farklıdır ama AYNI dosyaları siler.
    """
    parts = urlsplit(url)
    return (parts.hostname or "", parts.port, _database_name(url))


def _refuse_destructive_database(url: str) -> None:
    """Test veritabanı gerçekten bir TEST veritabanı mı -- değilse `pytest.fail`.

    Bu fixture veritabanını `alembic downgrade base` ile BOŞALTIYOR (ve
    `tests/sql/test_credits_concurrency.py` `users`'ı TRUNCATE ediyor). Bu projeden
    erişilebilen tek Postgres, geliştirme veritabanının kendisi: `TEST_DATABASE_URL`
    yanlışlıkla ona ayarlanırsa (kopyala-yapıştır, `.env`den export, CI'da tek
    değişkenin unutulması) bütün geliştirme verisi -- kullanıcılar, üretimler,
    22 bin satırlık sanatçı metadata cache'i, kredi ledger'ı dahil -- geri
    dönüşsüz gider. Yıkıcı adımdan ÖNCE, tek değişkenlik uzaklıktaki bu kazayı
    ismiyle reddediyoruz.

    İki kural: (1) `DATABASE_URL` ile aynı hedefi (host+port+db adı) göstermeyecek;
    (2) veritabanı adı `test` işaretini taşıyacak. İkincisi olmadan birincisi tek
    başına yetersiz: geliştirme makinesinde `DATABASE_URL` env'de hiç tanımlı
    olmayabilir (`.env` dosyasından okunuyor) ve karşılaştırılacak bir şey kalmaz.
    """
    database = _database_name(url)
    if not database:
        pytest.fail(
            "TEST_DATABASE_URL bir veritabanı adı içermiyor; şema sıfırlanacağı için "
            "hedefin ne olduğu belirsizken devam edilmiyor.",
            pytrace=False,
        )

    dev_url = os.environ.get("DATABASE_URL") or _settings_database_url()
    if dev_url and _target(dev_url) == _target(url):
        pytest.fail(
            "TEST_DATABASE_URL, DATABASE_URL ile AYNI veritabanını gösteriyor "
            f"({database}). Bu fixture `alembic downgrade base` çalıştırıyor -- "
            "devam edilseydi geliştirme veritabanı silinirdi. Ayrı bir test "
            "veritabanı kur (adında 'test' geçmeli) ve TEST_DATABASE_URL'i ona ayarla.",
            pytrace=False,
        )

    if "test" not in database.lower():
        pytest.fail(
            f"TEST_DATABASE_URL'in veritabanı adı ({database}) 'test' işareti "
            "taşımıyor. Bu fixture `alembic downgrade base` ile şemayı SİLİYOR; "
            "adı test olduğu doğrulanamayan bir veritabanında çalıştırmıyoruz.",
            pytrace=False,
        )


def _settings_database_url() -> str | None:
    """`.env`den okunan `DATABASE_URL` (env'de export edilmemiş olabilir).

    Ayarların okunması başarısız olursa karşılaştırma sessizce atlanıyor: bu
    yalnızca ikinci savunma hattı, `test` adı kuralı her hâlükârda uygulanıyor.
    """
    try:
        return Settings().database_url  # type: ignore[call-arg]
    except Exception:  # noqa: BLE001 -- eksik/bozuk .env burada testi düşürmemeli
        return None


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
    # Yıkıcı adımdan (downgrade base) ÖNCE: hedef gerçekten bir test veritabanı mı.
    _refuse_destructive_database(TEST_DATABASE_URL)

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
