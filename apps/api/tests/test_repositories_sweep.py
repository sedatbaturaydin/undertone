"""Süpürme durumu deposu: tek satır, oluştur-oku-güncelle."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.repositories.memory import InMemorySweepStateRepository
from app.repositories.sql import SqlSweepStateRepository
from app.services.metadata.models import SweepState

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)


# --- Bellek içi --------------------------------------------------------------------


async def test_get_creates_default_row() -> None:
    repo = InMemorySweepStateRepository()

    state = await repo.get()

    assert state == SweepState(last_completed_at=None, current_slice=None, rows_upserted=0)


async def test_save_then_get_roundtrip() -> None:
    repo = InMemorySweepStateRepository()
    moment = datetime(2026, 8, 15, tzinfo=UTC)

    await repo.save(SweepState(last_completed_at=moment, current_slice=17, rows_upserted=1234))

    assert await repo.get() == SweepState(
        last_completed_at=moment, current_slice=17, rows_upserted=1234
    )


# --- SQL -----------------------------------------------------------------------------


@pytest.fixture
async def sql_sweep_state(_migrated_database: str) -> AsyncIterator[SqlSweepStateRepository]:
    """Her test temiz tabloyla başlar."""
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE wikidata_sweep_state"))
        await session.commit()
        yield SqlSweepStateRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_get_creates_default_row(sql_sweep_state: SqlSweepStateRepository) -> None:
    state = await sql_sweep_state.get()

    assert state == SweepState(last_completed_at=None, current_slice=None, rows_upserted=0)


@requires_db
async def test_sql_save_then_get_roundtrip(sql_sweep_state: SqlSweepStateRepository) -> None:
    """`save()` yalnızca UPDATE yaptığı için satırın önce `get()` ile var edilmesi gerekir
    (Task 8'in gerçek kullanım sırası: önce durumu oku, sonra güncelle)."""
    moment = datetime(2026, 8, 15, tzinfo=UTC)
    await sql_sweep_state.get()

    await sql_sweep_state.save(
        SweepState(last_completed_at=moment, current_slice=17, rows_upserted=1234)
    )

    assert await sql_sweep_state.get() == SweepState(
        last_completed_at=moment, current_slice=17, rows_upserted=1234
    )
