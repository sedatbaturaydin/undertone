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

from app.repositories.sql import SqlFeedbackRepository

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


# --- SQL repo ----------------------------------------------------------------------


async def test_sql_repo_upserts_instead_of_duplicating(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_playlist(user_id, playlist_id, "up")
        await repo.set_playlist(user_id, playlist_id, "down")

        state = await repo.get_for_playlist(user_id, playlist_id)
        assert state.playlist == "down"
        rows = await session.execute(
            text("SELECT count(*) FROM user_feedback WHERE user_id = :id"), {"id": user_id}
        )
        assert rows.scalar() == 1


async def test_sql_repo_item_upsert_keeps_one_row(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "up", None)
        await repo.set_item(user_id, playlist_id, 1, "down", None)

        assert (await repo.get_for_playlist(user_id, playlist_id)).items == {1: "down"}
        rows = await session.execute(
            text("SELECT count(*) FROM user_feedback WHERE user_id = :id"), {"id": user_id}
        )
        assert rows.scalar() == 1


async def test_sql_repo_clears_artist_key_when_value_changes(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """`less_artist` → `down` geçişi CHECK'i tetiklerse yazma patlar; temizlik şart."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(
            user_id, playlist_id, 1, "less_artist", ("boards of canada", "Boards of Canada")
        )
        await repo.set_item(user_id, playlist_id, 1, "down", None)

        assert (await repo.get_for_playlist(user_id, playlist_id)).items == {1: "down"}
        assert await repo.avoided_artists(user_id) == []


async def test_sql_repo_removes_the_row_on_none(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "up", None)
        await repo.set_item(user_id, playlist_id, 1, None, None)
        assert (await repo.get_for_playlist(user_id, playlist_id)).items == {}


async def test_sql_repo_ignores_unknown_position(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Olmayan sıra sessizce yok sayılıyor; uç zaten 404 veriyor."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 99, "up", None)
        assert (await repo.get_for_playlist(user_id, playlist_id)).items == {}


async def test_sql_avoided_artists_dedupes_across_items(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Aynı sanatçı iki kez işaretlendiyse isteme iki kez yazılmamalı."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        await session.execute(
            text(
                "INSERT INTO generated_playlist_items"
                " (id, playlist_id, position, track_name, artist_name)"
                " VALUES (:id, :playlist_id, 2, 'baska parca', 'Boards of Canada')"
            ),
            {"id": str(uuid.uuid4()), "playlist_id": playlist_id},
        )
        await session.commit()

        repo = SqlFeedbackRepository(session)
        await repo.set_item(
            user_id, playlist_id, 1, "less_artist", ("boards of canada", "Boards of Canada")
        )
        await repo.set_item(
            user_id, playlist_id, 2, "less_artist", ("boards of canada", "Boards of Canada")
        )

        assert await repo.avoided_artists(user_id) == ["Boards of Canada"]


async def test_sql_avoided_artists_is_scoped_and_limited(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        first_user, first_playlist, _ = await _seed_playlist(session)
        other_user, other_playlist, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(
            first_user, first_playlist, 1, "less_artist", ("aphex twin", "Aphex Twin")
        )
        await repo.set_item(
            other_user, other_playlist, 1, "less_artist", ("boards of canada", "Boards of Canada")
        )

        assert await repo.avoided_artists(first_user) == ["Aphex Twin"]
        assert await repo.avoided_artists(first_user, limit=0) == []


async def test_sql_repo_reads_only_the_owner_rows(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """İki kullanıcı aynı listeye geri bildirim veremez (sahiplik uçta), ama repo
    yine de `user_id` filtrelemeli: filtre düşerse başkasının işareti sızardı."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        other_user, _, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_playlist(user_id, playlist_id, "up")

        assert (await repo.get_for_playlist(other_user, playlist_id)).playlist is None


async def test_sql_avoided_artists_puts_the_newest_first(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Bellek içi repoyla aynı sıra: tavana takılınca DÜŞEN, en eski işaret olmalı."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        await session.execute(
            text(
                "INSERT INTO generated_playlist_items"
                " (id, playlist_id, position, track_name, artist_name)"
                " VALUES (:id, :playlist_id, 2, 'baska parca', 'Aphex Twin')"
            ),
            {"id": str(uuid.uuid4()), "playlist_id": playlist_id},
        )
        await session.commit()

        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 2, "less_artist", ("aphex twin", "Aphex Twin"))
        await repo.set_item(
            user_id, playlist_id, 1, "less_artist", ("boards of canada", "Boards of Canada")
        )

        assert await repo.avoided_artists(user_id) == ["Boards of Canada", "Aphex Twin"]
        assert await repo.avoided_artists(user_id, limit=1) == ["Boards of Canada"]


# --- Sebep kodları (spec 2026-09-03) ----------------------------------------------


async def test_reason_only_for_down_CHECK_up_satirini_REDDEDIYOR(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Bu garanti uygulama kodunda DEĞİL şemada: repo'da bir hata olsa bile
    tutarsız satır oluşmuyor."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO user_feedback (id, user_id, playlist_id, feedback_type, reason)"
                    " VALUES (:id, :user_id, :playlist_id, 'up', 'wrong_stance')"
                ),
                {"id": str(uuid.uuid4()), "user_id": user_id, "playlist_id": playlist_id},
            )
            await session.commit()


async def test_reason_valid_CHECK_bilinmeyen_kodu_REDDEDIYOR(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO user_feedback (id, user_id, playlist_id, feedback_type, reason)"
                    " VALUES (:id, :user_id, :playlist_id, 'down', 'uydurma_kod')"
                ),
                {"id": str(uuid.uuid4()), "user_id": user_id, "playlist_id": playlist_id},
            )
            await session.commit()


async def test_sebep_gercek_postgreste_yazilip_okunuyor(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "down", None, "wrong_track")
        await repo.set_playlist(user_id, playlist_id, "down", "too_familiar")

        state = await repo.get_for_playlist(user_id, playlist_id)

    assert state.item_reasons[1] == "wrong_track"
    assert state.playlist_reason == "too_familiar"


async def test_down_dan_up_a_gecis_sebebi_temizliyor_SQL(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Repo silip yeniden yazıyor; CHECK aksi hâlde `up` satırını reddederdi."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "down", None, "too_random")

        await repo.set_item(user_id, playlist_id, 1, "up", None, None)

        state = await repo.get_for_playlist(user_id, playlist_id)

    assert state.items[1] == "up"
    assert 1 not in state.item_reasons


async def test_sebepsiz_down_SQL_de_yer_tutmuyor(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "down", None, None)

        state = await repo.get_for_playlist(user_id, playlist_id)

    assert state.items[1] == "down"
    assert state.item_reasons == {}
