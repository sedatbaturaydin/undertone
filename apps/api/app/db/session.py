"""Async veritabanı engine ve session yönetimi.

Engine modül seviyesinde değil, `lru_cache` ile tembel kurulur: DATABASE_URL yokken
uygulama boot edebilmeli (app/core/config.py'ın felsefesi) ve import zamanında ağ
bağlantısı denenmemeli.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine | None:
    """DATABASE_URL ayarlı değilse None döner — çağıran bellek içi depoya düşer."""
    settings = get_settings()
    if not settings.database_url:
        return None
    # pool_pre_ping: Supabase pooler boşta kalan bağlantıları kapatıyor; bu, ölü
    # bağlantının ilk sorguda hata vermesini engeller.
    return create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=5)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession] | None:
    engine = get_engine()
    if engine is None:
        return None
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Tek bir iş birimi; başarıda commit, hatada rollback."""
    maker = get_sessionmaker()
    if maker is None:
        raise RuntimeError("DATABASE_URL ayarlı değil; session açılamaz.")
    async with maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
