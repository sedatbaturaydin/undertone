"""Repository implementasyonlarının davranış testleri.

Bellek içi ve SQL implementasyonları aynı Protocol'ü karşılamak zorunda, bu yüzden
davranış beklentileri tek dosyada toplanıyor.

SQL testleri `TEST_DATABASE_URL` ayarlı değilse atlanır; CI bu değişkeni verir.
"""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models import User
from app.repositories.memory import InMemoryGenerationRepository, InMemoryUserRepository
from app.repositories.sql import SqlGenerationRepository, SqlUserRepository
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem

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
                    relevance_score=0.95,
                    explanation="test",
                )
            ],
        ),
        is_stub=True,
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


# --- SQL implementasyonu ---------------------------------------------------------


@pytest.fixture(scope="session")
def _migrated_database() -> Iterator[str]:
    """Alembic migration'larını test veritabanına uygular.

    `create_all` yerine gerçek migration çalıştırılıyor çünkü doğrulanmak istenen şey
    migration'ların kendisi (bkz. docs/TECH_STACK.md §12 "migration validation").

    Ayrı bir thread'de koşuyor: env.py `asyncio.run` çağırıyor ve pytest-asyncio'nun
    çalışan event loop'u içinde bu hata verir.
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
async def test_sql_rejects_unknown_user(sql_repos) -> None:
    """FK ihlali sessizce yutulmamalı — kullanıcı kaydı yoksa üretim yazılamaz."""
    _, generations = sql_repos
    with pytest.raises(IntegrityError):
        await generations.create(str(uuid.uuid4()), make_generation())
