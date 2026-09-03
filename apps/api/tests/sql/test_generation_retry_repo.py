"""Yeniden üretme kolonlarının şema garantileri (migration 0013).

Bu iddiaların ikisi uygulama kodunda DEĞİL şemada duruyor:

- `retry_of_id` FK'si `ON DELETE SET NULL`: kaynak silinince yeniden üretim
  ölmemeli. Bellek içi repo bunu ELLE taklit ediyor (`InMemoryGenerationRepository.
  delete`); taklidin doğru olduğunu ancak gerçek Postgres gösterir.
- `retry_variant` CHECK'i: repo'da bir hata olsa bile tanınmayan bir varyant
  satıra yazılamamalı.

`tests/sql/test_feedback_repo.py` ile aynı desen: `TEST_DATABASE_URL` yoksa dosya
atlanıyor, `_migrated_database` (conftest) şemayı migration'lardan kuruyor.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.repositories.sql import SqlGenerationRepository
from app.schemas.generation import (
    Generation,
    GenerationStatus,
    Playlist,
    PlaylistItem,
    RetryVariant,
)

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)
pytestmark = requires_db


@pytest.fixture
async def sessionmaker(
    _migrated_database: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
    yield maker
    await engine.dispose()


async def _seed_user(session: AsyncSession) -> str:
    user_id = str(uuid.uuid4())
    await session.execute(
        text("INSERT INTO users (id, email) VALUES (:id, :email)"),
        {"id": user_id, "email": f"{user_id}@example.com"},
    )
    await session.commit()
    return user_id


def _generation(
    *,
    retry_of: str | None = None,
    retry_variant: RetryVariant | None = None,
) -> Generation:
    generation_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    return Generation(
        id=generation_id,
        status=GenerationStatus.completed,
        prompt="gece yürüyüşü",
        created_at=now,
        completed_at=now,
        playlist=Playlist(
            id=str(uuid.uuid4()),
            title="liste",
            description="açıklama",
            items=[PlaylistItem(position=1, track_name="Night Shift", artist_name="Lucy Dacus")],
        ),
        retry_of=retry_of,
        retry_variant=retry_variant,
    )


async def test_retry_alanlari_gidip_geliyor(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Yazma/okuma turu. Bellek içi repo nesneyi olduğu gibi sakladığı için bu
    iddiayı hiç sınamıyor — kolon eşlemesi ancak gerçek şemada doğrulanır."""
    async with sessionmaker() as session:
        user_id = await _seed_user(session)
        repo = SqlGenerationRepository(session)
        kaynak = await repo.create(user_id, _generation())

        yeniden = await repo.create(
            user_id,
            _generation(retry_of=kaynak.id, retry_variant=RetryVariant.darker),
        )

        okunan = await repo.get(user_id, yeniden.id)
        assert okunan is not None
        assert okunan.retry_of == kaynak.id
        assert okunan.retry_variant is RetryVariant.darker


async def test_duz_uretimde_iki_alan_da_bos(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """0013 öncesi satırlar da böyle okunuyor."""
    async with sessionmaker() as session:
        user_id = await _seed_user(session)
        repo = SqlGenerationRepository(session)

        okunan = await repo.get(user_id, (await repo.create(user_id, _generation())).id)

        assert okunan is not None
        assert okunan.retry_of is None
        assert okunan.retry_variant is None


async def test_kaynak_silinince_yeniden_uretim_YASIYOR(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """FK `ON DELETE SET NULL`'ın asıl gerekçesi.

    CASCADE olsaydı kaynağı silen kullanıcı, farkında olmadan ondan türeyen
    playlist'i de siler ve bu sessiz bir veri kaybı olurdu. `retry_variant`
    KALIYOR: "bu bir yeniden üretimdi" bilgisi kaynağın ömrüne bağlı değil ve
    MVP §11'in "yeniden üretme oranı" metriği onu sayıyor.
    """
    async with sessionmaker() as session:
        user_id = await _seed_user(session)
        repo = SqlGenerationRepository(session)
        kaynak = await repo.create(user_id, _generation())
        yeniden = await repo.create(
            user_id,
            _generation(retry_of=kaynak.id, retry_variant=RetryVariant.familiar),
        )

        assert await repo.delete(user_id, kaynak.id) is True

        okunan = await repo.get(user_id, yeniden.id)
        assert okunan is not None, "yeniden üretim kaynakla birlikte silinmiş"
        assert okunan.retry_of is None
        assert okunan.retry_variant is RetryVariant.familiar


async def test_taninmayan_varyant_sema_tarafindan_reddediliyor(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """CHECK kısıtı: repo'da bir hata olsa bile bozuk satır yazılamaz."""
    async with sessionmaker() as session:
        user_id = await _seed_user(session)
        request_id = str(uuid.uuid4())

        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO generation_requests "
                    "(id, user_id, raw_prompt, status, retry_variant) "
                    "VALUES (:id, :user_id, 'p', 'completed', 'daha_iyi')"
                ),
                {"id": request_id, "user_id": user_id},
            )
            await session.commit()


# --- Teşhis metadata'sı (migration 0016) ------------------------------------------


async def test_metadata_satira_yazilip_SQL_le_okunabiliyor(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Kolonun var oluş sebebi bu sorgu (spec 2026-09-03 §7): sebep kodlarını
    üretimin koşullarıyla eşleştirmek. Bellek içi repo sözlüğü olduğu gibi
    tuttuğu için kolon eşlemesini hiç sınamıyor."""
    async with sessionmaker() as session:
        user_id = await _seed_user(session)
        repo = SqlGenerationRepository(session)

        created = await repo.create(
            user_id,
            _generation(),
            {"tanidiklik": "mixed", "dolgu": 4, "sanatci_baskin": 1},
        )

        okunan = await session.execute(
            text(
                "SELECT metadata_json ->> 'tanidiklik' AS t,"
                " (metadata_json ->> 'dolgu')::int AS d"
                " FROM generation_requests WHERE id = :id"
            ),
            {"id": created.id},
        )
        row = okunan.mappings().one()

    assert row["t"] == "mixed"
    assert row["d"] == 4


async def test_metadata_API_YANITINA_girmiyor(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """`Generation` şeması API yanıtı; motorun iç sayaçları istemcinin
    sözleşmesi değil. Şemaya alan eklemek onları sızdırırdı."""
    async with sessionmaker() as session:
        user_id = await _seed_user(session)
        repo = SqlGenerationRepository(session)

        created = await repo.create(user_id, _generation(), {"tanidiklik": "mixed"})
        okunan = await repo.get(user_id, created.id)

    assert okunan is not None
    assert "metadata" not in okunan.model_dump()
    assert "tanidiklik" not in okunan.model_dump_json()


async def test_metadata_verilmezse_kolon_NULL(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """0016 öncesi satırlar da böyle duruyor; ölçüm scripti onları `?` sayıyor."""
    async with sessionmaker() as session:
        user_id = await _seed_user(session)
        created = await SqlGenerationRepository(session).create(user_id, _generation())

        bos = await session.scalar(
            text("SELECT metadata_json IS NULL FROM generation_requests WHERE id = :id"),
            {"id": created.id},
        )

    assert bos is True
