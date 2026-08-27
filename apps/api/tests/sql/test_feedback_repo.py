"""`user_feedback` şemasının kendi garantileri ve SQL repo'nun davranışı.

Bu iddiaların bir kısmı uygulama kodunda DEĞİL şemada duruyor: kısmi tekil
indeksler ve CHECK'ler, repo'da bir hata olsa bile ikinci kayıt ya da tutarsız
satır oluşmasını engelliyor. Bellek içi repo aynı davranışı sözlükle taklit
ediyor; taklidin doğru olduğunu ancak gerçek Postgres gösterir.

`tests/sql/test_credits_concurrency.py` ile aynı desen: `TEST_DATABASE_URL` yoksa
dosya atlanıyor, `_migrated_database` (conftest) şemayı migration'lardan kuruyor.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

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
    """Her test temiz `users`/`generated_playlists`/`user_feedback` ile başlar.

    Üçü de `users.id`ye CASCADE FK'li (doğrudan ya da playlist üzerinden), yani
    `users`ı temizlemek hepsini boşaltıyor.
    """
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
    yield maker
    await engine.dispose()


async def _seed_playlist(session: AsyncSession) -> tuple[str, str, str]:
    """Bir kullanıcı, bir playlist ve bir parça yazar; `(user_id, playlist_id, item_id)`."""
    user_id, request_id = str(uuid.uuid4()), str(uuid.uuid4())
    playlist_id, item_id = str(uuid.uuid4()), str(uuid.uuid4())
    await session.execute(
        text("INSERT INTO users (id, email) VALUES (:id, :email)"),
        {"id": user_id, "email": f"{user_id}@example.com"},
    )
    await session.execute(
        text(
            "INSERT INTO generation_requests (id, user_id, raw_prompt, status)"
            " VALUES (:id, :user_id, 'test', 'completed')"
        ),
        {"id": request_id, "user_id": user_id},
    )
    await session.execute(
        text(
            "INSERT INTO generated_playlists (id, generation_request_id, user_id, title)"
            " VALUES (:id, :request_id, :user_id, 'liste')"
        ),
        {"id": playlist_id, "request_id": request_id, "user_id": user_id},
    )
    await session.execute(
        text(
            "INSERT INTO generated_playlist_items"
            " (id, playlist_id, position, track_name, artist_name)"
            " VALUES (:id, :playlist_id, 1, 'parca', 'Boards of Canada')"
        ),
        {"id": item_id, "playlist_id": playlist_id},
    )
    await session.commit()
    return user_id, playlist_id, item_id


# --- Şema garantileri --------------------------------------------------------------


async def test_playlist_level_feedback_is_unique_per_user(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Kısmi indeks olmadan aynı kullanıcı aynı listeye sınırsız satır yazabilirdi."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        insert = text(
            "INSERT INTO user_feedback (id, user_id, playlist_id, feedback_type)"
            " VALUES (:id, :user_id, :playlist_id, 'up')"
        )
        params = {"id": str(uuid.uuid4()), "user_id": user_id, "playlist_id": playlist_id}
        await session.execute(insert, params)
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(insert, {**params, "id": str(uuid.uuid4())})
            await session.commit()


async def test_item_level_feedback_is_unique_per_user(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, item_id = await _seed_playlist(session)
        insert = text(
            "INSERT INTO user_feedback"
            " (id, user_id, playlist_id, playlist_item_id, feedback_type)"
            " VALUES (:id, :user_id, :playlist_id, :item_id, 'down')"
        )
        params = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "playlist_id": playlist_id,
            "item_id": item_id,
        }
        await session.execute(insert, params)
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(insert, {**params, "id": str(uuid.uuid4())})
            await session.commit()


async def test_less_artist_without_item_is_rejected(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Playlist düzeyinde "bu sanatçıdan daha az" anlamsız: hangi sanatçı?"""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO user_feedback"
                    " (id, user_id, playlist_id, feedback_type, artist_key)"
                    " VALUES (:id, :user_id, :playlist_id, 'less_artist', 'x')"
                ),
                {"id": str(uuid.uuid4()), "user_id": user_id, "playlist_id": playlist_id},
            )
            await session.commit()


async def test_up_row_cannot_carry_artist_key(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """`less_artist` → `down` geçişinde bayat `artist_key` kalmasın."""
    async with sessionmaker() as session:
        user_id, playlist_id, item_id = await _seed_playlist(session)
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO user_feedback"
                    " (id, user_id, playlist_id, playlist_item_id, feedback_type, artist_key)"
                    " VALUES (:id, :user_id, :playlist_id, :item_id, 'up', 'bayat')"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "user_id": user_id,
                    "playlist_id": playlist_id,
                    "item_id": item_id,
                },
            )
            await session.commit()


async def test_unknown_feedback_type_is_rejected(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO user_feedback (id, user_id, playlist_id, feedback_type)"
                    " VALUES (:id, :user_id, :playlist_id, 'harika')"
                ),
                {"id": str(uuid.uuid4()), "user_id": user_id, "playlist_id": playlist_id},
            )
            await session.commit()


async def test_rows_die_with_the_user(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Hesap silme (`DELETE /api/v1/me`) geri bildirimi de götürmeli."""
    async with sessionmaker() as session:
        user_id, playlist_id, item_id = await _seed_playlist(session)
        await session.execute(
            text(
                "INSERT INTO user_feedback"
                " (id, user_id, playlist_id, playlist_item_id, feedback_type)"
                " VALUES (:id, :user_id, :playlist_id, :item_id, 'up')"
            ),
            {
                "id": str(uuid.uuid4()),
                "user_id": user_id,
                "playlist_id": playlist_id,
                "item_id": item_id,
            },
        )
        await session.commit()
        await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        await session.commit()
        remaining = await session.execute(
            text("SELECT count(*) FROM user_feedback WHERE user_id = :id"), {"id": user_id}
        )
        assert remaining.scalar() == 0
