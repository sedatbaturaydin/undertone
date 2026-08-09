"""Alembic runtime yapılandırması.

URL çözümleme sırası: alembic.ini'ye programatik olarak yazılan değer (entegrasyon test
fixture'ı bunu kullanır) → settings.database_url. Böylece hem `alembic upgrade head`
hem de testler aynı env.py'yi paylaşır.
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.db.base import Base
from app.models import *  # noqa: F401,F403  (Base.metadata'yı doldurur)

config = context.config

if config.config_file_name is not None:
    # `disable_existing_loggers=False` ŞART. fileConfig'in varsayılanı True ve
    # alembic.ini yalnızca root/sqlalchemy/alembic logger'larını tanımlıyor: varsayılanla
    # çalıştırıldığında o üçü dışındaki HER logger susuyor — `app.*` dahil. Bu, süreç
    # içinde migration çalıştıran her bağlamı vuruyor (entegrasyon test fixture'ı ve
    # başlangıçta migrate eden bir dağıtım). CI 2026-08-09'da tam bunu yakaladı:
    # SQL testleri Alembic'i çağırdıktan sonra endpoint'in log satırı hiç görünmedi.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    from_ini = config.get_main_option("sqlalchemy.url", "")
    if from_ini:
        return from_ini
    url = get_settings().database_url
    if not url:
        raise RuntimeError(
            "DATABASE_URL ayarlı değil; migration çalıştırılamaz. "
            "apps/api/.env dosyasını kontrol et."
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # set_main_option, '%' karakterlerini kendisi kaçırır; şifrede geçerse bozulmaz.
    config.set_main_option("sqlalchemy.url", _database_url())
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
