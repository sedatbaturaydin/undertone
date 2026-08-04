"""Katalog çözümleme cache'inin davranışı.

Bellek içi ve SQL implementasyonları aynı Protocol'ü karşılamak zorunda; beklentiler
burada bir kez tanımlanıyor.

Kritik nokta: `catalog_track_matches` kullanıcıya bağlı değil, yani kullanıcı silinince
**silinmiyor** (spec §3.3). Negatif cache de ayrıca doğrulanıyor — olmazsa her export
aynı çözümsüz parçalar için yeniden arama yapar.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.repositories.memory import (
    InMemoryCatalogMatchRepository,
    InMemoryGenerationRepository,
    InMemoryPlaylistRepository,
)
from app.repositories.sql import (
    SqlCatalogMatchRepository,
    SqlGenerationRepository,
    SqlPlaylistRepository,
    SqlUserRepository,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
from app.services.catalog.models import CatalogMatch, CatalogMatchMethod

USER_A = str(uuid.uuid4())

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)


def hit(
    lookup_key: str = "name:phoebe bridgers|motion sickness",
    provider_track_id: str = "sp-track-1",
    method: CatalogMatchMethod = CatalogMatchMethod.search,
    confidence: float | None = 0.93,
) -> CatalogMatch:
    return CatalogMatch(
        lookup_key=lookup_key,
        provider_track_id=provider_track_id,
        match_method=method,
        confidence=confidence,
        isrc="USQX91702183",
        duration_ms=240_000,
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
    )


def miss(lookup_key: str = "name:yok|boyle bir parca") -> CatalogMatch:
    """Negatif cache satırı: reddedilen en iyi puan `confidence`'ta taşınıyor."""
    return CatalogMatch(
        lookup_key=lookup_key,
        provider_track_id=None,
        match_method=CatalogMatchMethod.none,
        confidence=0.41,
    )


# --- Bellek içi --------------------------------------------------------------------


@pytest.fixture
def matches() -> InMemoryCatalogMatchRepository:
    return InMemoryCatalogMatchRepository()


async def test_saved_match_is_returned(matches) -> None:
    await matches.save("spotify", [hit()])

    found = await matches.get_many("spotify", [hit().lookup_key])

    assert found[hit().lookup_key].provider_track_id == "sp-track-1"
    assert found[hit().lookup_key].match_method is CatalogMatchMethod.search


async def test_unknown_key_is_absent(matches) -> None:
    assert await matches.get_many("spotify", ["name:hic|yok"]) == {}


async def test_negative_cache_is_a_hit_not_a_miss(matches) -> None:
    """Aksi halde her export aynı çözümsüz parçayı yeniden arar."""
    await matches.save("spotify", [miss()])

    found = await matches.get_many("spotify", [miss().lookup_key])

    assert miss().lookup_key in found
    assert found[miss().lookup_key].provider_track_id is None
    assert found[miss().lookup_key].confidence == pytest.approx(0.41)


async def test_save_is_upsert(matches) -> None:
    await matches.save("spotify", [miss("name:a|b")])
    await matches.save("spotify", [hit("name:a|b", "sp-track-9")])

    found = await matches.get_many("spotify", ["name:a|b"])

    assert found["name:a|b"].provider_track_id == "sp-track-9"
    assert found["name:a|b"].match_method is CatalogMatchMethod.search


async def test_provider_scopes_the_key(matches) -> None:
    await matches.save("spotify", [hit()])

    assert await matches.get_many("apple", [hit().lookup_key]) == {}


async def test_empty_inputs_are_no_ops(matches) -> None:
    await matches.save("spotify", [])

    assert await matches.get_many("spotify", []) == {}


# --- SQL ---------------------------------------------------------------------------


@pytest.fixture
async def sql_matches(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlCatalogMatchRepository]]:
    """Her test temiz tablolarla başlar.

    `TRUNCATE users CASCADE` `catalog_track_matches`'e dokunmuyor — tam olarak bu
    tasarımın istediği şey — o yüzden ayrıca temizleniyor.
    """
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.execute(text("TRUNCATE TABLE catalog_track_matches"))
        await session.commit()
        yield SqlUserRepository(session), SqlCatalogMatchRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_roundtrip(sql_matches) -> None:
    _, matches = sql_matches
    await matches.save("spotify", [hit()])

    found = await matches.get_many("spotify", [hit().lookup_key])

    assert found[hit().lookup_key].provider_track_id == "sp-track-1"
    assert found[hit().lookup_key].confidence == pytest.approx(0.93)
    assert found[hit().lookup_key].track_name == "Motion Sickness"


@requires_db
async def test_sql_negative_cache_roundtrip(sql_matches) -> None:
    _, matches = sql_matches
    await matches.save("spotify", [miss()])

    found = await matches.get_many("spotify", [miss().lookup_key])

    assert found[miss().lookup_key].provider_track_id is None
    assert found[miss().lookup_key].match_method is CatalogMatchMethod.none


@requires_db
async def test_sql_bulk_save_upserts_without_conflict_error(sql_matches) -> None:
    """Tek çağrıda birden çok satır ve tekrar yazım: `ON CONFLICT` yolu."""
    _, matches = sql_matches
    await matches.save("spotify", [hit("name:a|b", "sp-1"), hit("name:c|d", "sp-2")])
    await matches.save("spotify", [hit("name:a|b", "sp-99"), miss("name:e|f")])

    found = await matches.get_many("spotify", ["name:a|b", "name:c|d", "name:e|f"])

    assert found["name:a|b"].provider_track_id == "sp-99"
    assert found["name:c|d"].provider_track_id == "sp-2"
    assert found["name:e|f"].provider_track_id is None


@requires_db
async def test_sql_matches_survive_user_deletion(sql_matches) -> None:
    """Cache kullanıcı verisi değil; silinirse her yeni kullanıcı kotayı baştan yakar."""
    users, matches = sql_matches
    await users.ensure_user(USER_A, "a@example.com")
    await matches.save("spotify", [hit()])

    assert await users.delete_user(USER_A) is True

    found = await matches.get_many("spotify", [hit().lookup_key])
    assert hit().lookup_key in found


@requires_db
async def test_sql_empty_save_makes_no_statement(sql_matches) -> None:
    _, matches = sql_matches
    await matches.save("spotify", [])

    assert await matches.get_many("spotify", ["name:a|b"]) == {}


# --- Playlist deposu ---------------------------------------------------------------

PLAYLIST_ID = str(uuid.uuid4())


def make_generation(generation_id: str | None = None) -> Generation:
    return Generation(
        id=generation_id or str(uuid.uuid4()),
        status=GenerationStatus.completed,
        prompt="gece yürüyüşü",
        created_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
        playlist=Playlist(
            id=PLAYLIST_ID,
            title="Gece Yürüyüşü",
            description="test",
            items=[
                PlaylistItem(
                    position=1, track_name="Motion Sickness", artist_name="Phoebe Bridgers"
                ),
                PlaylistItem(position=2, track_name="Kyoto", artist_name="Phoebe Bridgers"),
            ],
        ),
    )


@pytest.fixture
def playlists() -> tuple[InMemoryGenerationRepository, InMemoryPlaylistRepository]:
    generations = InMemoryGenerationRepository()
    return generations, InMemoryPlaylistRepository(generations)


async def test_playlist_is_found_by_id(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    found = await repo.get(USER_A, PLAYLIST_ID)

    assert found is not None
    assert found.title == "Gece Yürüyüşü"
    assert len(found.items) == 2


async def test_other_users_playlist_is_not_found(playlists) -> None:
    """404 döndürmek için: varlığı sızdırmamak adına 403 değil None."""
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    assert await repo.get(str(uuid.uuid4()), PLAYLIST_ID) is None


async def test_unknown_playlist_is_not_found(playlists) -> None:
    _, repo = playlists

    assert await repo.get(USER_A, str(uuid.uuid4())) is None


async def test_save_resolutions_writes_provider_track_ids(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    await repo.save_resolutions(PLAYLIST_ID, {1: "sp-1", 2: "sp-2"})

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert [i.provider_track_id for i in found.items] == ["sp-1", "sp-2"]


async def test_save_resolutions_leaves_unlisted_positions_alone(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    await repo.save_resolutions(PLAYLIST_ID, {2: "sp-2"})

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert [i.provider_track_id for i in found.items] == [None, "sp-2"]


async def test_set_provider_playlist_id(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    await repo.set_provider_playlist_id(PLAYLIST_ID, "sp-playlist-1")

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert found.provider_playlist_id == "sp-playlist-1"


@pytest.fixture
async def sql_playlists(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlGenerationRepository, SqlPlaylistRepository]]:
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
        yield (
            SqlUserRepository(session),
            SqlGenerationRepository(session),
            SqlPlaylistRepository(session),
        )
    await engine.dispose()


@requires_db
async def test_sql_playlist_roundtrip(sql_playlists) -> None:
    users, generations, repo = sql_playlists
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    await repo.save_resolutions(PLAYLIST_ID, {1: "sp-1"})
    await repo.set_provider_playlist_id(PLAYLIST_ID, "sp-playlist-1")

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert found.provider_playlist_id == "sp-playlist-1"
    assert [i.provider_track_id for i in found.items] == ["sp-1", None]


@requires_db
async def test_sql_playlist_is_user_scoped(sql_playlists) -> None:
    users, generations, repo = sql_playlists
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    other = str(uuid.uuid4())
    await users.ensure_user(other, "b@example.com")

    assert await repo.get(other, PLAYLIST_ID) is None
