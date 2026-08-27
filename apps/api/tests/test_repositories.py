"""Repository implementasyonlarının davranış testleri.

Bellek içi ve SQL implementasyonları aynı Protocol'ü karşılamak zorunda, bu yüzden
davranış beklentileri tek dosyada toplanıyor.

SQL testleri `TEST_DATABASE_URL` ayarlı değilse atlanır; CI bu değişkeni verir.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models import ListeningSnapshot, StreamingConnection, User
from app.repositories.memory import (
    InMemoryFeedbackRepository,
    InMemoryGenerationRepository,
    InMemoryListeningSnapshotRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryUserRepository,
)
from app.repositories.sql import (
    SqlGenerationRepository,
    SqlListeningSnapshotRepository,
    SqlStreamingConnectionRepository,
    SqlUserRepository,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
from app.schemas.integration import ProviderConnection
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.music.models import TimeRange

USER_A = str(uuid.uuid4())
USER_B = str(uuid.uuid4())

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)


def make_generation(prompt: str = "test prompt") -> Generation:
    generation_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    return Generation(
        id=generation_id,
        status=GenerationStatus.completed,
        prompt=prompt,
        created_at=now,
        completed_at=now,
        playlist=Playlist(
            id=str(uuid.uuid4()),
            title="Test Playlist",
            description="açıklama",
            items=[
                PlaylistItem(
                    position=1,
                    track_name="Motion Sickness",
                    artist_name="Phoebe Bridgers",
                    album_name="Stranger in the Alps",
                    duration_ms=239_000,
                    relevance_score=0.95,
                    explanation="test",
                )
            ],
        ),
        # `is_stub` bilerek verilmiyor: şema varsayılanı `False` ve endpoint de onu
        # kuruyor. Faz 1'den kalan `True`, SQL deposunun sabit `True` döndürmesini
        # maskeliyordu.
    )


# --- Bellek içi implementasyon ---------------------------------------------------


@pytest.fixture
def repos() -> tuple[InMemoryUserRepository, InMemoryGenerationRepository]:
    users = InMemoryUserRepository()
    generations = InMemoryGenerationRepository()
    # Bellek içi implementasyonda cascade'i veritabanı yapmıyor; silme sırasında
    # üretimlerin de gitmesi için depolar birbirine bağlanır.
    users.bind_generations(generations)
    return users, generations


async def test_create_then_get(repos) -> None:
    _, generations = repos
    generation = make_generation()
    await generations.create(USER_A, generation)

    fetched = await generations.get(USER_A, generation.id)
    assert fetched is not None
    assert fetched.id == generation.id
    assert fetched.playlist is not None
    assert fetched.playlist.items[0].track_name == "Motion Sickness"


async def test_playlist_item_keeps_album_image_url(repos) -> None:
    """Kapak URL'si yuvarlak turda korunuyor. `duration_ms` emsali: nullable,
    eski üretimlerde None."""
    _, generations = repos
    generation = make_generation()
    assert generation.playlist is not None
    generation.playlist.items = [
        PlaylistItem(
            position=1,
            track_name="Tempest",
            artist_name="Ethel Cain",
            album_image_url="https://i/64",
        ),
        PlaylistItem(position=2, track_name="Bobby", artist_name="Alex G"),
    ]

    created = await generations.create(USER_A, generation)
    fetched = await generations.get(USER_A, created.id)

    assert fetched is not None
    assert fetched.playlist is not None
    assert fetched.playlist.items[0].album_image_url == "https://i/64"
    assert fetched.playlist.items[1].album_image_url is None


async def test_get_is_scoped_to_user(repos) -> None:
    _, generations = repos
    generation = make_generation()
    await generations.create(USER_A, generation)

    assert await generations.get(USER_B, generation.id) is None


async def test_list_returns_newest_first(repos) -> None:
    _, generations = repos
    first = make_generation("ilk")
    first.created_at = datetime(2026, 1, 1, tzinfo=UTC)
    second = make_generation("ikinci")
    second.created_at = datetime(2026, 6, 1, tzinfo=UTC)
    await generations.create(USER_A, first)
    await generations.create(USER_A, second)

    listed = await generations.list_for_user(USER_A)
    assert [g.prompt for g in listed] == ["ikinci", "ilk"]


async def test_delete_removes_generation(repos) -> None:
    _, generations = repos
    generation = make_generation()
    await generations.create(USER_A, generation)

    assert await generations.delete(USER_A, generation.id) is True
    assert await generations.get(USER_A, generation.id) is None
    assert await generations.list_for_user(USER_A) == []


async def test_delete_foreign_or_missing_returns_false(repos) -> None:
    """Başkasının kaydı ile hiç olmayan kayıt aynı sonucu verir: False, kayıt durur."""
    _, generations = repos
    generation = make_generation()
    await generations.create(USER_A, generation)

    assert await generations.delete(USER_B, generation.id) is False
    assert await generations.delete(USER_A, str(uuid.uuid4())) is False
    assert await generations.get(USER_A, generation.id) is not None


async def test_ensure_user_is_idempotent(repos) -> None:
    users, _ = repos
    await users.ensure_user(USER_A, "a@example.com")
    await users.ensure_user(USER_A, "yeni@example.com")

    assert users.emails[USER_A] == "yeni@example.com"


async def test_delete_user_removes_generations(repos) -> None:
    users, generations = repos
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    assert await users.delete_user(USER_A) is True
    assert await generations.list_for_user(USER_A) == []
    assert await users.delete_user(USER_A) is False


# --- Bağlantı deposu -------------------------------------------------------------


def make_connection(
    provider_user_id: str = "spotify-user-1",
    disconnected: bool = False,
) -> ProviderConnection:
    now = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)
    return ProviderConnection(
        provider="spotify",
        provider_user_id=provider_user_id,
        encrypted_refresh_token="gAAAAA-sifreli-refresh",
        encrypted_access_token="gAAAAA-sifreli-access",
        access_token_expires_at=now + timedelta(hours=1),
        scopes=["user-read-email", "user-top-read"],
        scope_version=1,
        capabilities={"top_artists": {"allowed": True, "status": 200}},
        connected_at=now,
        disconnected_at=now if disconnected else None,
    )


@pytest.fixture
def connections(repos) -> InMemoryStreamingConnectionRepository:
    users, _ = repos
    store = InMemoryStreamingConnectionRepository()
    users.bind_connections(store)
    return store


async def test_upsert_then_get(connections) -> None:
    await connections.upsert(USER_A, make_connection())

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.provider_user_id == "spotify-user-1"
    assert fetched.scopes == ["user-read-email", "user-top-read"]
    assert fetched.is_active is True


async def test_connection_get_is_scoped_to_user(connections) -> None:
    await connections.upsert(USER_A, make_connection())

    assert await connections.get(USER_B, "spotify") is None


async def test_upsert_replaces_existing(connections) -> None:
    """Yeniden bağlanma yeni satır açmaz, mevcut satırı günceller."""
    await connections.upsert(USER_A, make_connection("eski"))
    await connections.upsert(USER_A, make_connection("yeni"))

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.provider_user_id == "yeni"


async def test_store_access_token_keeps_refresh_token(connections) -> None:
    await connections.upsert(USER_A, make_connection())
    later = datetime(2026, 8, 2, 14, 0, tzinfo=UTC)

    await connections.store_access_token(USER_A, "spotify", "gAAAAA-yeni-access", later)

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.encrypted_access_token == "gAAAAA-yeni-access"
    assert fetched.access_token_expires_at == later
    assert fetched.encrypted_refresh_token == "gAAAAA-sifreli-refresh"


async def test_mark_disconnected_clears_tokens(connections) -> None:
    await connections.upsert(USER_A, make_connection())

    assert await connections.mark_disconnected(USER_A, "spotify") is True

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.is_active is False
    assert fetched.encrypted_refresh_token is None
    assert fetched.encrypted_access_token is None


async def test_mark_disconnected_without_record(connections) -> None:
    assert await connections.mark_disconnected(USER_A, "spotify") is False


async def test_reconnect_after_disconnect_clears_disconnected_at(connections) -> None:
    await connections.upsert(USER_A, make_connection())
    await connections.mark_disconnected(USER_A, "spotify")

    await connections.upsert(USER_A, make_connection("yeniden"))

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.is_active is True


async def test_delete_user_removes_connection(repos, connections) -> None:
    users, _ = repos
    await users.ensure_user(USER_A, "a@example.com")
    await connections.upsert(USER_A, make_connection())

    await users.delete_user(USER_A)

    assert await connections.get(USER_A, "spotify") is None


# --- Snapshot deposu -------------------------------------------------------------


def make_snapshot(
    snapshot_type: SnapshotType = SnapshotType.top_artists,
    time_range: TimeRange | None = TimeRange.medium_term,
    names: tuple[str, ...] = ("Phoebe Bridgers", "Big Thief"),
    captured_at: datetime | None = None,
) -> Snapshot:
    return Snapshot(
        snapshot_type=snapshot_type,
        time_range=time_range,
        captured_at=captured_at or datetime(2026, 8, 2, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=f"artist-{i + 1}",
                weight=1.0 - i / len(names),
                item_metadata={"name": name},
            )
            for i, name in enumerate(names)
        ],
    )


@pytest.fixture
def snapshots(repos) -> InMemoryListeningSnapshotRepository:
    users, _ = repos
    store = InMemoryListeningSnapshotRepository()
    users.bind_snapshots(store)
    return store


async def test_replace_then_get(snapshots) -> None:
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    fetched = await snapshots.get(
        USER_A, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert fetched is not None
    assert [i.item_metadata["name"] for i in fetched.items] == ["Phoebe Bridgers", "Big Thief"]


async def test_replace_overwrites_same_key(snapshots) -> None:
    """İkinci senkron aynı anahtarı değiştirir, yenisini eklemez."""
    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Eski",))])
    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Yeni",))])

    fetched = await snapshots.get(
        USER_A, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert fetched is not None
    assert [i.item_metadata["name"] for i in fetched.items] == ["Yeni"]


async def test_different_time_ranges_coexist(snapshots) -> None:
    await snapshots.replace(
        USER_A,
        "spotify",
        [
            make_snapshot(time_range=TimeRange.short_term, names=("Kısa",)),
            make_snapshot(time_range=TimeRange.long_term, names=("Uzun",)),
        ],
    )

    short = await snapshots.get(USER_A, "spotify", SnapshotType.top_artists, TimeRange.short_term)
    long = await snapshots.get(USER_A, "spotify", SnapshotType.top_artists, TimeRange.long_term)
    assert short is not None and long is not None
    assert short.items[0].item_metadata["name"] == "Kısa"
    assert long.items[0].item_metadata["name"] == "Uzun"


async def test_recently_played_has_null_time_range(snapshots) -> None:
    await snapshots.replace(
        USER_A,
        "spotify",
        [make_snapshot(snapshot_type=SnapshotType.recently_played, time_range=None)],
    )

    fetched = await snapshots.get(USER_A, "spotify", SnapshotType.recently_played, None)
    assert fetched is not None
    assert fetched.time_range is None


async def test_snapshot_get_is_scoped_to_user(snapshots) -> None:
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    assert (
        await snapshots.get(USER_B, "spotify", SnapshotType.top_artists, TimeRange.medium_term)
        is None
    )


async def test_last_captured_at_returns_newest(snapshots) -> None:
    await snapshots.replace(
        USER_A,
        "spotify",
        [
            make_snapshot(
                time_range=TimeRange.short_term, captured_at=datetime(2026, 8, 1, tzinfo=UTC)
            ),
            make_snapshot(
                time_range=TimeRange.long_term, captured_at=datetime(2026, 8, 2, tzinfo=UTC)
            ),
        ],
    )

    assert await snapshots.last_captured_at(USER_A, "spotify") == datetime(2026, 8, 2, tzinfo=UTC)


async def test_last_captured_at_without_data(snapshots) -> None:
    assert await snapshots.last_captured_at(USER_A, "spotify") is None


async def test_delete_user_removes_snapshots(repos, snapshots) -> None:
    users, _ = repos
    await users.ensure_user(USER_A, "a@example.com")
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    await users.delete_user(USER_A)

    assert await snapshots.last_captured_at(USER_A, "spotify") is None


# --- SQL implementasyonu ---------------------------------------------------------
#
# `_migrated_database` fixture'ı conftest.py'de: 2C ile ikinci bir SQL test dosyası
# geldi ve şemayı iki kez sıfırlayan iki oturum fixture'ı birbirini bozardı.


@pytest.fixture
async def sql_repos(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlGenerationRepository]]:
    """Her test temiz tablolarla başlar.

    Repository'ler kendi içinde commit ettiği için transaction ile izolasyon mümkün
    değil; bunun yerine her testin başında tablolar boşaltılıyor. TRUNCATE ... CASCADE,
    users'a referans veren tüm tabloları da temizler.
    """
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
        yield SqlUserRepository(session), SqlGenerationRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_create_then_get(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    generation = make_generation()
    await generations.create(USER_A, generation)

    fetched = await generations.get(USER_A, generation.id)
    assert fetched is not None
    assert fetched.prompt == generation.prompt
    assert fetched.playlist is not None
    assert fetched.playlist.items[0].artist_name == "Phoebe Bridgers"
    # 0009 kolonu: süre yazılıp geri okunmalı, aksi halde arayüz "1 sa 34 dk"yı
    # hiçbir zaman gösteremez (spec: arayuz-yenileme §6).
    assert fetched.playlist.items[0].duration_ms == 239_000


@requires_db
async def test_sql_duration_stays_null_for_legacy_items(sql_repos) -> None:
    """Süresi olmayan öğe `None` olarak kalır; 0 ya da hata değil."""
    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    generation = make_generation()
    assert generation.playlist is not None
    generation.playlist.items[0].duration_ms = None
    await generations.create(USER_A, generation)

    fetched = await generations.get(USER_A, generation.id)
    assert fetched is not None and fetched.playlist is not None
    assert fetched.playlist.items[0].duration_ms is None


@requires_db
async def test_sql_playlist_item_keeps_album_image_url(sql_repos) -> None:
    """Kapak URL'si yuvarlak turda korunuyor. `duration_ms` emsali: nullable,
    eski üretimlerde None."""
    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    generation = make_generation()
    assert generation.playlist is not None
    generation.playlist.items = [
        PlaylistItem(
            position=1,
            track_name="Tempest",
            artist_name="Ethel Cain",
            album_image_url="https://i/64",
        ),
        PlaylistItem(position=2, track_name="Bobby", artist_name="Alex G"),
    ]
    await generations.create(USER_A, generation)

    fetched = await generations.get(USER_A, generation.id)
    assert fetched is not None
    assert fetched.playlist is not None
    assert fetched.playlist.items[0].album_image_url == "https://i/64"
    assert fetched.playlist.items[1].album_image_url is None


@requires_db
async def test_sql_get_is_scoped_to_user(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, None)
    await users.ensure_user(USER_B, None)
    generation = make_generation()
    await generations.create(USER_A, generation)

    assert await generations.get(USER_B, generation.id) is None


@requires_db
async def test_sql_list_returns_newest_first(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, None)
    older = make_generation("ilk")
    older.created_at = datetime(2026, 1, 1, tzinfo=UTC)
    newer = make_generation("ikinci")
    newer.created_at = datetime(2026, 6, 1, tzinfo=UTC)
    await generations.create(USER_A, older)
    await generations.create(USER_A, newer)

    listed = await generations.list_for_user(USER_A)
    assert [g.prompt for g in listed] == ["ikinci", "ilk"]


@requires_db
async def test_sql_ensure_user_is_idempotent(sql_repos) -> None:
    users, _ = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    await users.ensure_user(USER_A, "yeni@example.com")

    result = await users.session.execute(select(User).where(User.id == uuid.UUID(USER_A)))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].email == "yeni@example.com"


@requires_db
async def test_sql_delete_user_cascades(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    assert await users.delete_user(USER_A) is True
    assert await generations.list_for_user(USER_A) == []
    assert await users.delete_user(USER_A) is False


@requires_db
async def test_sql_delete_removes_generation_and_cascade(sql_repos) -> None:
    """Silme, cascade ile playlist item'larını da götürür (FK'ler 0001'de)."""
    users, generations = sql_repos
    await users.ensure_user(USER_A, None)
    generation = await generations.create(USER_A, make_generation())

    assert await generations.delete(USER_A, generation.id) is True
    assert await generations.get(USER_A, generation.id) is None
    result = await generations.session.execute(
        text("SELECT count(*) FROM generated_playlist_items")
    )
    assert result.scalar_one() == 0


@requires_db
async def test_sql_delete_foreign_or_missing_returns_false(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, None)
    await users.ensure_user(USER_B, None)
    generation = await generations.create(USER_A, make_generation())

    assert await generations.delete(USER_B, generation.id) is False
    assert await generations.delete(USER_A, "gecersiz-id") is False
    assert await generations.get(USER_A, generation.id) is not None


@requires_db
async def test_sql_rejects_unknown_user(sql_repos) -> None:
    """FK ihlali sessizce yutulmamalı — kullanıcı kaydı yoksa üretim yazılamaz."""
    _, generations = sql_repos
    with pytest.raises(IntegrityError):
        await generations.create(str(uuid.uuid4()), make_generation())


# --- SQL bağlantı deposu ---------------------------------------------------------


@pytest.fixture
async def sql_connections(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlStreamingConnectionRepository]]:
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
        yield SqlUserRepository(session), SqlStreamingConnectionRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_upsert_then_get(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, "a@example.com")

    await connections.upsert(USER_A, make_connection())

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.provider_user_id == "spotify-user-1"
    assert fetched.scopes == ["user-read-email", "user-top-read"]
    assert fetched.capabilities == {"top_artists": {"allowed": True, "status": 200}}


@requires_db
async def test_sql_upsert_keeps_single_row(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, None)

    await connections.upsert(USER_A, make_connection("eski"))
    await connections.upsert(USER_A, make_connection("yeni"))

    result = await connections.session.execute(select(StreamingConnection))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].provider_user_id == "yeni"


@requires_db
async def test_sql_mark_disconnected_clears_tokens(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, None)
    await connections.upsert(USER_A, make_connection())

    assert await connections.mark_disconnected(USER_A, "spotify") is True

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.is_active is False
    assert fetched.encrypted_refresh_token is None


@requires_db
async def test_sql_delete_user_cascades_to_connection(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, None)
    await connections.upsert(USER_A, make_connection())

    await users.delete_user(USER_A)

    assert await connections.get(USER_A, "spotify") is None


# --- SQL snapshot deposu ---------------------------------------------------------


@pytest.fixture
async def sql_snapshots(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlListeningSnapshotRepository]]:
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
        yield SqlUserRepository(session), SqlListeningSnapshotRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_replace_then_get(sql_snapshots) -> None:
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)

    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    fetched = await snapshots.get(
        USER_A, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert fetched is not None
    assert [i.item_metadata["name"] for i in fetched.items] == ["Phoebe Bridgers", "Big Thief"]
    assert fetched.items[0].weight == 1.0


@requires_db
async def test_sql_replace_keeps_single_row(sql_snapshots) -> None:
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)

    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Eski",))])
    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Yeni",))])

    result = await snapshots.session.execute(select(ListeningSnapshot))
    assert len(result.scalars().all()) == 1


@requires_db
async def test_sql_recently_played_stays_unique(sql_snapshots) -> None:
    """Partial unique index olmadan NULL time_range satırları birikirdi."""
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)
    recent = make_snapshot(snapshot_type=SnapshotType.recently_played, time_range=None)

    await snapshots.replace(USER_A, "spotify", [recent])
    await snapshots.replace(USER_A, "spotify", [recent])

    result = await snapshots.session.execute(select(ListeningSnapshot))
    assert len(result.scalars().all()) == 1


@requires_db
async def test_sql_rejects_time_range_type_mismatch(sql_snapshots) -> None:
    """Şemadaki CHECK: recently_played'in aralığı olmaz, top listelerin olmak zorunda."""
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)
    bozuk = make_snapshot(
        snapshot_type=SnapshotType.recently_played, time_range=TimeRange.short_term
    )

    with pytest.raises(IntegrityError):
        await snapshots.replace(USER_A, "spotify", [bozuk])


@requires_db
async def test_sql_delete_user_cascades_to_snapshots(sql_snapshots) -> None:
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    await users.delete_user(USER_A)

    assert await snapshots.last_captured_at(USER_A, "spotify") is None


# --- Faz 3: parsed_intent kalıcılığı -------------------------------------------------


async def test_parsed_intent_survives_memory_roundtrip(repos) -> None:
    from app.services.llm.fallback import fallback_intent

    _, generations = repos
    generation = make_generation()
    generation.parsed_intent = fallback_intent(25)

    await generations.create(USER_A, generation)
    found = await generations.get(USER_A, generation.id)

    assert found is not None
    assert found.parsed_intent is not None
    assert found.parsed_intent.source.value == "fallback"


async def test_memory_roundtrip_keeps_is_stub_false(repos) -> None:
    """Bellek içi depo referansı: SQL deposu bununla aynı değeri döndürmek zorunda."""
    _, generations = repos
    generation = make_generation()
    assert generation.is_stub is False

    await generations.create(USER_A, generation)
    fetched = await generations.get(USER_A, generation.id)

    assert fetched is not None
    assert fetched.is_stub is False
    listed = await generations.list_for_user(USER_A)
    assert [g.is_stub for g in listed] == [False]


@requires_db
async def test_migrations_do_not_disable_application_loggers(_migrated_database: str) -> None:
    """Alembic'in `fileConfig`'i varsayılanda mevcut logger'ları devre dışı bırakıyor.

    `alembic.ini` yalnızca root/sqlalchemy/alembic'i tanımlıyor; `disable_existing_loggers`
    varsayılan True ile çalıştırılırsa listede olmayan HER logger susuyor — `app.*` dahil.
    Süreç içinde migration çalıştıran her bağlamı vuruyor.

    Bu test yalnızca CI'da anlamlı (yerelde `TEST_DATABASE_URL` yok, fixture hiç
    çalışmıyor) ve CI 2026-08-09'da kusuru tam da bu yolla yakaladı: SQL testleri
    Alembic'i çağırdıktan sonra endpoint'in log satırı hiç görünmedi.
    """
    name = "app.api.v1.generations"
    # Vakum iddia koruması: logger fixture'dan ÖNCE var olmalı, yoksa `getLogger`
    # tertemiz (etkin) bir tane üretir ve test hiçbir şey kanıtlamaz.
    assert name in logging.Logger.manager.loggerDict

    assert logging.getLogger(name).disabled is False


@requires_db
async def test_sql_roundtrip_keeps_is_stub_false(sql_repos) -> None:
    """`_to_schema` Faz 1'den kalma sabit `True` döndürüyordu: üretimde mobil "sahte"
    rozeti görüyordu. Testler bellek deposu kullandığı için yeşil kalmıştı."""
    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    generation = make_generation()

    created = await generations.create(USER_A, generation)
    fetched = await generations.get(USER_A, generation.id)
    listed = await generations.list_for_user(USER_A)

    assert created.is_stub is False
    assert fetched is not None and fetched.is_stub is False
    assert [g.is_stub for g in listed] == [False]


@requires_db
async def test_parsed_intent_survives_sql_roundtrip(sql_repos) -> None:
    """JSONB kolonuna yazılıp Pydantic'e geri yükleniyor — tip kaybı yok."""
    from app.services.llm.fallback import fallback_intent

    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    generation = make_generation()
    generation.parsed_intent = fallback_intent(30)

    await generations.create(USER_A, generation)
    found = await generations.get(USER_A, generation.id)

    assert found is not None
    assert found.parsed_intent == generation.parsed_intent


# --- Geri bildirim (bellek içi) -----------------------------------------------------
#
# SQL karşılıkları `tests/sql/test_feedback_repo.py`de: şemanın kısmi tekil indeksleri
# gerçek Postgres istiyor. Buradaki testler taklidin aynı davranışı verdiğini
# doğruluyor — uç testleri bellek içi repo ile koşuyor, taklit yanlışsa o testler
# şemanın izin vermediği bir dünyayı doğrulamış olur.


async def test_memory_feedback_keeps_one_row_per_target() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_playlist(USER_A, "p1", "up")
    await repo.set_playlist(USER_A, "p1", "down")
    await repo.set_item(USER_A, "p1", 3, "down", None)
    await repo.set_item(USER_A, "p1", 3, "less_artist", ("boards of canada", "Boards of Canada"))

    state = await repo.get_for_playlist(USER_A, "p1")
    assert state.playlist == "down"
    assert state.items == {3: "less_artist"}


async def test_memory_feedback_none_removes_the_row() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_playlist(USER_A, "p1", "up")
    await repo.set_playlist(USER_A, "p1", None)
    await repo.set_item(USER_A, "p1", 1, "up", None)
    await repo.set_item(USER_A, "p1", 1, None, None)

    state = await repo.get_for_playlist(USER_A, "p1")
    assert state.playlist is None
    assert state.items == {}


async def test_memory_feedback_is_scoped_to_the_user() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_playlist(USER_A, "p1", "up")
    await repo.set_item(USER_A, "p1", 1, "down", None)

    state = await repo.get_for_playlist(USER_B, "p1")
    assert state.playlist is None
    assert state.items == {}


async def test_memory_feedback_is_scoped_to_the_playlist() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_item(USER_A, "p1", 1, "down", None)

    assert (await repo.get_for_playlist(USER_A, "p2")).items == {}


async def test_memory_avoided_artists_dedupes() -> None:
    """Aynı sanatçı iki kez işaretlendiyse isteme iki kez yazılmamalı."""
    repo = InMemoryFeedbackRepository()
    await repo.set_item(USER_A, "p1", 1, "less_artist", ("boards of canada", "Boards of Canada"))
    await repo.set_item(USER_A, "p2", 1, "less_artist", ("aphex twin", "Aphex Twin"))
    await repo.set_item(USER_A, "p3", 1, "less_artist", ("boards of canada", "Boards of Canada"))

    assert sorted(await repo.avoided_artists(USER_A)) == ["Aphex Twin", "Boards of Canada"]


async def test_memory_avoided_artists_puts_the_newest_first() -> None:
    """Sıra `limit` yüzünden önemli: tavana takılınca DÜŞEN, en eski işaret olmalı.

    Tekrarlanan bir sanatçıyla test edilemez -- o durumda ileri ve geri sıralama
    aynı sonucu verir ve test `reversed`i silsen bile yeşil kalır (ilk yazımında
    tam olarak bu oldu).
    """
    repo = InMemoryFeedbackRepository()
    await repo.set_item(USER_A, "p1", 1, "less_artist", ("aphex twin", "Aphex Twin"))
    await repo.set_item(USER_A, "p2", 1, "less_artist", ("boards of canada", "Boards of Canada"))

    assert await repo.avoided_artists(USER_A) == ["Boards of Canada", "Aphex Twin"]
    assert await repo.avoided_artists(USER_A, limit=1) == ["Boards of Canada"]


async def test_memory_avoided_artists_drops_the_artist_when_value_changes() -> None:
    """`less_artist` → `down` geçişi sanatçıyı kaçınma listesinden düşürmeli."""
    repo = InMemoryFeedbackRepository()
    await repo.set_item(USER_A, "p1", 1, "less_artist", ("aphex twin", "Aphex Twin"))
    await repo.set_item(USER_A, "p1", 1, "down", None)

    assert await repo.avoided_artists(USER_A) == []


async def test_memory_avoided_artists_is_scoped_and_limited() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_item(USER_A, "p1", 1, "less_artist", ("aphex twin", "Aphex Twin"))
    await repo.set_item(USER_B, "p2", 1, "less_artist", ("slowdive", "Slowdive"))

    assert await repo.avoided_artists(USER_A) == ["Aphex Twin"]
    assert await repo.avoided_artists(USER_A, limit=0) == []
