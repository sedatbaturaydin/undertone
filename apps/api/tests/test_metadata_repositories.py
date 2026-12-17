"""Metadata cache ve zenginleştirme kuyruğu depolarının davranışı.

Bellek içi ve SQL implementasyonları aynı Protocol'ü karşılamak zorunda; beklentiler
burada bir kez tanımlanıyor.

Kritik nokta bu dosyada iki kez doğrulanıyor: `artist_*` tabloları kullanıcıya bağlı
değil, yani kullanıcı silinince **silinmiyorlar** (spec §5).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.repositories.memory import (
    InMemoryArtistMetadataRepository,
    InMemoryEnrichmentJobRepository,
)
from app.repositories.sql import (
    SqlArtistMetadataRepository,
    SqlEnrichmentJobRepository,
    SqlUserRepository,
)
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    MatchMethod,
    ResolvedArtist,
    Tag,
    TagSource,
)

USER_A = str(uuid.uuid4())

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)


def make_ref(
    provider_artist_id: str = "sp-1",
    name: str = "Radiohead",
    genres: list[str] | None = None,
) -> ArtistRef:
    return ArtistRef(
        provider="spotify",
        provider_artist_id=provider_artist_id,
        name=name,
        provider_genres=genres or [],
    )


def make_resolved(
    mbid: str | None = None,
    method: MatchMethod = MatchMethod.exact,
    name: str = "Radiohead",
) -> ResolvedArtist:
    return ResolvedArtist(
        mbid=mbid or str(uuid.uuid4()),
        name=name,
        match_method=method,
        confidence=0.95,
    )


def no_match(name: str = "Yok Böyle Biri") -> ResolvedArtist:
    return ResolvedArtist(mbid=None, name=name, match_method=MatchMethod.none, confidence=0.0)


def make_metadata(mbid: str, tags: list[Tag] | None = None) -> ArtistMetadata:
    return ArtistMetadata(
        mbid=mbid,
        name="Radiohead",
        tags=tags or [Tag(value="alternative", weight=1.0, source=TagSource.wikidata)],
        raw_genres=["alternative rock"],
        confidence=0.9,
        sources=["musicbrainz", "wikidata"],
        mapping_version=1,
    )


# --- Bellek içi: kimlik ve metadata ------------------------------------------------


@pytest.fixture
def artists() -> InMemoryArtistMetadataRepository:
    return InMemoryArtistMetadataRepository()


@pytest.fixture
def jobs() -> InMemoryEnrichmentJobRepository:
    return InMemoryEnrichmentJobRepository()


async def test_saved_identity_becomes_known(artists) -> None:
    await artists.save_identity(make_ref(), make_resolved())

    assert await artists.known_provider_ids("spotify", ["sp-1"]) == {"sp-1"}


async def test_unsaved_ids_are_not_known(artists) -> None:
    assert await artists.known_provider_ids("spotify", ["sp-1", "sp-2"]) == set()


async def test_negative_cache_counts_as_known(artists) -> None:
    """'Arandı, bulunamadı' saklanmazsa her senkron aynı sanatçıyı yeniden arar."""
    await artists.save_identity(make_ref("sp-9"), no_match())

    assert await artists.known_provider_ids("spotify", ["sp-9"]) == {"sp-9"}


async def test_identity_is_scoped_to_provider(artists) -> None:
    await artists.save_identity(make_ref(), make_resolved())

    assert await artists.known_provider_ids("applemusic", ["sp-1"]) == set()


async def test_save_identity_replaces_previous_attempt(artists) -> None:
    """Yeniden zenginleştirme eski sonucu güncellemeli, ikinci satır bırakmamalı."""
    await artists.save_identity(make_ref(), no_match("Radiohead"))
    mbid = str(uuid.uuid4())
    await artists.save_identity(make_ref(), make_resolved(mbid))
    await artists.save_metadata(make_metadata(mbid))

    tags = await artists.tags_by_provider_id("spotify", ["sp-1"])
    assert [t.value for t in tags["sp-1"]] == ["alternative"]


async def test_save_and_get_metadata(artists) -> None:
    mbid = str(uuid.uuid4())
    await artists.save_metadata(make_metadata(mbid))

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert fetched.raw_genres == ["alternative rock"]
    assert fetched.sources == ["musicbrainz", "wikidata"]
    assert fetched.mapping_version == 1
    assert fetched.tags[0].source is TagSource.wikidata


async def test_save_metadata_is_idempotent(artists) -> None:
    mbid = str(uuid.uuid4())
    await artists.save_metadata(make_metadata(mbid))
    await artists.save_metadata(
        make_metadata(mbid, tags=[Tag("ambient", 1.0, TagSource.wikidata)])
    )

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert [t.value for t in fetched.tags] == ["ambient"]


async def test_bulk_save_preserves_llm_tags(artists) -> None:
    """Toplu upsert LLM betimlemesini ezmemeli.

    Wikidata süpürmesi haftalık turunda aynı sanatçıyı tür türevi vektörle yeniden
    yazıyor. 2026-08-22'de bu, 12 günlük doldurmanın sonucunu sildi: farklı vektör
    3.890 → 1.249, LLM etiketi taşıyan sanatçı 10.653 → 114. Betimleyiciler satırda
    duruyordu; ezilen yalnızca `tags_json`'dı.
    """
    mbid = str(uuid.uuid4())
    derived = [
        Tag("indie_rock", 1.0, TagSource.wikidata),
        Tag("driving", 0.3, TagSource.derived),
    ]
    await artists.save_metadata(make_metadata(mbid, tags=derived))
    await artists.save_llm_description(
        mbid,
        tags=[
            Tag("indie_rock", 1.0, TagSource.wikidata),
            Tag("melancholic", 0.49, TagSource.llm),
        ],
        descriptors={
            "mbid": mbid,
            "familiarity": "medium",
            "tags": [{"tag": "melancholic", "weight": 0.7}],
        },
        familiarity="medium",
    )

    # Süpürme turu: elinde yalnızca Wikidata genre'leri var, LLM'den haberi yok.
    await artists.save_metadata_bulk([make_metadata(mbid, tags=derived)])

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert [t.value for t in fetched.tags if t.source is TagSource.llm] == ["melancholic"]


async def test_bulk_save_ignores_low_familiarity_descriptors(artists) -> None:
    """Nöbet testi: yeniden birleştirme bilinirlik eşiğini atlamamalı.

    `llm_descriptors_json` HAM yanıtı tutuyor — `low`/`unknown` bilinirlikte model
    yine de etiket önermiş olabilir, ama politika bunları yazmıyor (uydurmaya karşı
    koruma, spec §3). Betimleyicileri doğrudan okuyan naif bir yeniden birleştirme
    bu eşiği sessizce delerdi.
    """
    mbid = str(uuid.uuid4())
    derived = [
        Tag("indie_rock", 1.0, TagSource.wikidata),
        Tag("driving", 0.3, TagSource.derived),
    ]
    await artists.save_metadata(make_metadata(mbid, tags=derived))
    await artists.save_llm_description(
        mbid,
        tags=[],
        descriptors={
            "mbid": mbid,
            "familiarity": "low",
            "tags": [{"tag": "melancholic", "weight": 0.7}],
        },
        familiarity="low",
    )

    await artists.save_metadata_bulk([make_metadata(mbid, tags=derived)])

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert [t.value for t in fetched.tags] == ["indie_rock", "driving"]


async def test_get_metadata_missing_returns_none(artists) -> None:
    assert await artists.get_metadata(str(uuid.uuid4())) is None


async def test_tags_by_provider_id_joins_identity_and_metadata(artists) -> None:
    mbid = str(uuid.uuid4())
    await artists.save_identity(make_ref(), make_resolved(mbid))
    await artists.save_metadata(make_metadata(mbid))

    tags = await artists.tags_by_provider_id("spotify", ["sp-1"])

    assert [(t.value, t.source) for t in tags["sp-1"]] == [("alternative", TagSource.wikidata)]


async def test_tags_omit_artists_without_metadata(artists) -> None:
    """Kimliği çözülmüş ama metadata'sı henüz yazılmamış sanatçı sonuçta yer almaz."""
    await artists.save_identity(make_ref(), make_resolved())

    assert await artists.tags_by_provider_id("spotify", ["sp-1"]) == {}


async def test_tags_omit_negative_cached_artists(artists) -> None:
    await artists.save_identity(make_ref("sp-9"), no_match())

    assert await artists.tags_by_provider_id("spotify", ["sp-9"]) == {}


async def test_tags_for_empty_input(artists) -> None:
    assert await artists.tags_by_provider_id("spotify", []) == {}


async def test_confidence_by_provider_id_returns_stored_confidence(artists) -> None:
    """2C'nin confidence'ı motora bu metotla ulaşıyor."""
    ref = make_ref()
    mbid = str(uuid.uuid4())
    await artists.save_identity(ref, make_resolved(mbid))
    await artists.save_metadata(make_metadata(mbid))

    result = await artists.confidence_by_provider_id("spotify", ["sp-1", "yok"])

    assert result == {"sp-1": 0.9}, "metadata confidence'ı, kimlik confidence'ı değil"


async def test_confidence_by_provider_id_omits_unenriched(artists) -> None:
    """Kimliği çözülmüş ama metadata'sı yazılmamış sanatçı sonuçta yer almaz."""
    await artists.save_identity(make_ref("sp-2"), no_match())

    assert await artists.confidence_by_provider_id("spotify", ["sp-2"]) == {}


async def test_confidence_by_provider_id_empty_input(artists) -> None:
    assert await artists.confidence_by_provider_id("spotify", []) == {}


# --- Bellek içi: kuyruk -----------------------------------------------------------


async def test_enqueue_then_claim(jobs) -> None:
    await jobs.enqueue([make_ref("sp-1", "Radiohead"), make_ref("sp-2", "Duman")])

    claimed = await jobs.claim(limit=10)

    assert {j.provider_entity_id for j in claimed} == {"sp-1", "sp-2"}
    assert {j.name_hint for j in claimed} == {"Radiohead", "Duman"}


async def test_enqueue_is_idempotent_while_in_flight(jobs) -> None:
    """Kısmi UNIQUE index'in bellek içi karşılığı."""
    await jobs.enqueue([make_ref("sp-1")])

    assert await jobs.enqueue([make_ref("sp-1")]) == 0
    assert len(await jobs.claim(limit=10)) == 1


async def test_enqueue_empty_list_is_noop(jobs) -> None:
    assert await jobs.enqueue([]) == 0


async def test_claim_respects_limit(jobs) -> None:
    await jobs.enqueue([make_ref(f"sp-{i}") for i in range(5)])

    assert len(await jobs.claim(limit=2)) == 2


async def test_claimed_jobs_are_not_claimed_again(jobs) -> None:
    await jobs.enqueue([make_ref("sp-1")])
    await jobs.claim(limit=10)

    assert await jobs.claim(limit=10) == []


async def test_complete_takes_job_out_of_the_queue(jobs) -> None:
    await jobs.enqueue([make_ref("sp-1")])
    claimed = await jobs.claim(limit=10)

    await jobs.complete(claimed[0].id)

    counts = await jobs.status_counts("spotify", ["sp-1"])
    assert counts.get("done") == 1
    assert counts.get("pending", 0) == 0


async def test_completed_artist_can_be_enqueued_again(jobs) -> None:
    """Geçmiş korunuyor ama yeniden zenginleştirme mümkün kalıyor."""
    await jobs.enqueue([make_ref("sp-1")])
    claimed = await jobs.claim(limit=10)
    await jobs.complete(claimed[0].id)

    assert await jobs.enqueue([make_ref("sp-1")]) == 1


async def test_reschedule_delays_the_job_and_counts_the_attempt(jobs) -> None:
    await jobs.enqueue([make_ref("sp-1")])
    claimed = await jobs.claim(limit=10)

    await jobs.reschedule(claimed[0].id, delay_seconds=60, error="geçici hata")

    assert await jobs.claim(limit=10) == []
    later = datetime.now(UTC) + timedelta(seconds=61)
    again = await jobs.claim(limit=10, now=later)
    assert [j.provider_entity_id for j in again] == ["sp-1"]
    assert again[0].attempts == 1


async def test_fail_marks_job_failed(jobs) -> None:
    await jobs.enqueue([make_ref("sp-1")])
    claimed = await jobs.claim(limit=10)

    await jobs.fail(claimed[0].id, "üç deneme bitti")

    counts = await jobs.status_counts("spotify", ["sp-1"])
    assert counts.get("failed") == 1
    assert await jobs.claim(limit=10) == []


async def test_recover_stale_returns_running_jobs_to_pending(jobs) -> None:
    """Süreç tur ortasında ölürse iş 'running'de kilitli kalmamalı."""
    await jobs.enqueue([make_ref("sp-1")])
    await jobs.claim(limit=10)

    recovered = await jobs.recover_stale(
        older_than_seconds=300, now=datetime.now(UTC) + timedelta(seconds=301)
    )

    assert recovered == 1
    assert [j.provider_entity_id for j in await jobs.claim(limit=10)] == ["sp-1"]


async def test_recover_stale_leaves_fresh_running_jobs(jobs) -> None:
    await jobs.enqueue([make_ref("sp-1")])
    await jobs.claim(limit=10)

    assert await jobs.recover_stale(older_than_seconds=300) == 0


async def test_status_counts_only_covers_requested_ids(jobs) -> None:
    await jobs.enqueue([make_ref("sp-1"), make_ref("sp-2")])

    assert await jobs.status_counts("spotify", ["sp-1"]) == {"pending": 1}


# --- SQL implementasyonu ----------------------------------------------------------


@pytest.fixture
async def sql_metadata(
    _migrated_database: str,
) -> AsyncIterator[
    tuple[SqlUserRepository, SqlArtistMetadataRepository, SqlEnrichmentJobRepository]
]:
    """Her test temiz tablolarla başlar.

    `TRUNCATE users CASCADE` metadata tablolarına dokunmuyor — tam olarak bu tasarımın
    istediği şey — o yüzden üçü ayrıca temizleniyor.
    """
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.execute(
            text("TRUNCATE TABLE artist_identities, artist_metadata, enrichment_jobs")
        )
        await session.commit()
        yield (
            SqlUserRepository(session),
            SqlArtistMetadataRepository(session),
            SqlEnrichmentJobRepository(session),
        )
    await engine.dispose()


@requires_db
async def test_sql_identity_roundtrip(sql_metadata) -> None:
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())

    await artists.save_identity(make_ref(), make_resolved(mbid))

    assert await artists.known_provider_ids("spotify", ["sp-1"]) == {"sp-1"}


@requires_db
async def test_sql_negative_cache_is_persisted(sql_metadata) -> None:
    """Şemadaki CHECK 'none' ile NULL mbid'i birlikte zorunlu kılıyor."""
    _, artists, _ = sql_metadata

    await artists.save_identity(make_ref("sp-9"), no_match())

    assert await artists.known_provider_ids("spotify", ["sp-9"]) == {"sp-9"}


@requires_db
async def test_sql_save_identity_upserts(sql_metadata) -> None:
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())

    await artists.save_identity(make_ref(), no_match("Radiohead"))
    await artists.save_identity(make_ref(), make_resolved(mbid))
    await artists.save_metadata(make_metadata(mbid))

    tags = await artists.tags_by_provider_id("spotify", ["sp-1"])
    assert [t.value for t in tags["sp-1"]] == ["alternative"]


@requires_db
async def test_sql_bulk_save_preserves_llm_tags(sql_metadata) -> None:
    """Üretimde kırılan yol bu: süpürme `ON CONFLICT DO UPDATE` ile tags_json'ı eziyordu."""
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())
    derived = [
        Tag("indie_rock", 1.0, TagSource.wikidata),
        Tag("driving", 0.3, TagSource.derived),
    ]
    await artists.save_metadata(make_metadata(mbid, tags=derived))
    await artists.save_llm_description(
        mbid,
        tags=[
            Tag("indie_rock", 1.0, TagSource.wikidata),
            Tag("melancholic", 0.49, TagSource.llm),
        ],
        descriptors={
            "mbid": mbid,
            "familiarity": "medium",
            "tags": [{"tag": "melancholic", "weight": 0.7}],
        },
        familiarity="medium",
    )

    await artists.save_metadata_bulk([make_metadata(mbid, tags=derived)])

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert [t.value for t in fetched.tags if t.source is TagSource.llm] == ["melancholic"]


@requires_db
async def test_sql_confidence_by_provider_id_returns_metadata_confidence(sql_metadata) -> None:
    """Dönen değer `artist_metadata.confidence`, `artist_identities.confidence` değil."""
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())

    await artists.save_identity(make_ref(), make_resolved(mbid))
    await artists.save_metadata(make_metadata(mbid))

    result = await artists.confidence_by_provider_id("spotify", ["sp-1", "yok"])

    assert result == {"sp-1": 0.9}


@requires_db
async def test_sql_confidence_by_provider_id_omits_unenriched(sql_metadata) -> None:
    _, artists, _ = sql_metadata

    await artists.save_identity(make_ref("sp-9"), no_match())

    assert await artists.confidence_by_provider_id("spotify", ["sp-9"]) == {}


@requires_db
async def test_sql_metadata_roundtrip_preserves_tag_shape(sql_metadata) -> None:
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())
    tags = [
        Tag("slowcore", 1.0, TagSource.wikidata),
        Tag("melancholic", 0.48, TagSource.derived),
    ]

    await artists.save_metadata(make_metadata(mbid, tags=tags))

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert [(t.value, t.weight, t.source) for t in fetched.tags] == [
        ("slowcore", 1.0, TagSource.wikidata),
        ("melancholic", 0.48, TagSource.derived),
    ]


@requires_db
async def test_sql_save_metadata_is_idempotent(sql_metadata) -> None:
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())

    await artists.save_metadata(make_metadata(mbid))
    await artists.save_metadata(
        make_metadata(mbid, tags=[Tag("ambient", 1.0, TagSource.wikidata)])
    )

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert [t.value for t in fetched.tags] == ["ambient"]


@requires_db
async def test_sql_low_resolution_artists_counts_only_distinctive_tags(sql_metadata) -> None:
    """En riskli yeni sorgu: correlated jsonb_array_elements alt sorgusu.

    Snail Mail şekli (1 ayırt edici) hedef, Clairo şekli (4 ayırt edici) değil
    (spec §3, `test_is_low_resolution_counts_only_distinctive_tags` ile aynı veri)."""
    _, artists, _ = sql_metadata
    snail_mail = str(uuid.uuid4())
    clairo = str(uuid.uuid4())
    await artists.save_metadata(
        make_metadata(
            snail_mail,
            tags=[
                Tag("indie_rock", 1.0, TagSource.wikidata),
                Tag("driving", 0.3, TagSource.derived),
                Tag("melancholic", 0.18, TagSource.derived),
            ],
        )
    )
    await artists.save_metadata(
        make_metadata(
            clairo,
            tags=[
                Tag(g, 1.0, TagSource.wikidata)
                for g in ("folk", "indie_pop", "indie_rock", "lo_fi")
            ],
        )
    )

    targets = await artists.low_resolution_artists(limit=10, min_distinct=3)

    assert [t.mbid for t in targets] == [snail_mail]


@requires_db
async def test_sql_low_resolution_artists_includes_empty_tags(sql_metadata) -> None:
    """`coalesce`in savunduğu vaka: jsonb_array_elements sıfır satır, count(*) sıfır."""
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())
    await artists.save_metadata(
        ArtistMetadata(
            mbid=mbid,
            name="Boş Etiket",
            tags=[],
            raw_genres=[],
            confidence=0.5,
            sources=["musicbrainz"],
            mapping_version=1,
        )
    )

    targets = await artists.low_resolution_artists(limit=10, min_distinct=3)

    assert [t.mbid for t in targets] == [mbid]
    assert targets[0].tags == []


@requires_db
async def test_sql_save_llm_description_negative_cache_excludes_and_preserves_tags(
    sql_metadata,
) -> None:
    """low/unknown durumunda tags_json'a DOKUNULMAZ ama sanatçı bir daha hedef olmaz."""
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())
    await artists.save_metadata(
        make_metadata(mbid, tags=[Tag("indie_rock", 1.0, TagSource.wikidata)])
    )

    await artists.save_llm_description(
        mbid, tags=[], descriptors={"rationale": "x"}, familiarity="unknown"
    )

    targets = await artists.low_resolution_artists(limit=10, min_distinct=3)
    assert mbid not in [t.mbid for t in targets]

    fetched = await artists.get_metadata(mbid)
    assert fetched is not None
    assert [(t.value, t.source) for t in fetched.tags] == [("indie_rock", TagSource.wikidata)]


@requires_db
async def test_sql_llm_attempts_since_counts_the_stamp(sql_metadata) -> None:
    _, artists, _ = sql_metadata
    mbid = str(uuid.uuid4())
    await artists.save_metadata(make_metadata(mbid))
    moment = datetime.now(UTC)

    assert await artists.llm_attempts_since(moment) == 0

    await artists.save_llm_description(mbid, tags=[], descriptors={}, familiarity="unknown")

    assert await artists.llm_attempts_since(moment) == 1
    future = datetime.now(UTC) + timedelta(seconds=60)
    assert await artists.llm_attempts_since(future) == 0


@requires_db
async def test_sql_enqueue_is_idempotent_via_partial_index(sql_metadata) -> None:
    """Kısmi UNIQUE index bekleyen ikinci işi engelliyor."""
    _, _, jobs = sql_metadata

    assert await jobs.enqueue([make_ref("sp-1")]) == 1
    assert await jobs.enqueue([make_ref("sp-1")]) == 0


@requires_db
async def test_sql_enqueue_writes_many_refs_in_one_call(sql_metadata) -> None:
    """Tek çağrıda birden çok sanatçı: gerçek senkronun yaptığı şey bu.

    Tek ref ile çağrıldığında geçen, çoklu ref ile patlayan bir hata yaşandı: SQLAlchemy
    ilk derlemede `ON CONFLICT ... WHERE` yüklemini literal yazıyor, sonraki
    çalıştırmalarda cache'lenmiş bağlı parametreli halini kullanıyor ve PostgreSQL kısmi
    index'i bağlı parametreli yükleme eşleştiremiyor.
    """
    _, _, jobs = sql_metadata
    refs = [make_ref(f"sp-{i}", f"Sanatçı {i}") for i in range(12)]

    assert await jobs.enqueue(refs) == 12
    # İkinci tur tamamen çakışmalı ve yine patlamamalı.
    assert await jobs.enqueue(refs) == 0


@requires_db
async def test_sql_claim_marks_running_and_does_not_reclaim(sql_metadata) -> None:
    _, _, jobs = sql_metadata
    await jobs.enqueue([make_ref("sp-1"), make_ref("sp-2")])

    first = await jobs.claim(limit=1)

    assert len(first) == 1
    assert len(await jobs.claim(limit=10)) == 1
    assert await jobs.claim(limit=10) == []


@requires_db
async def test_sql_complete_then_requeue(sql_metadata) -> None:
    _, _, jobs = sql_metadata
    await jobs.enqueue([make_ref("sp-1")])
    claimed = await jobs.claim(limit=1)

    await jobs.complete(claimed[0].id)

    assert (await jobs.status_counts("spotify", ["sp-1"])).get("done") == 1
    assert await jobs.enqueue([make_ref("sp-1")]) == 1


@requires_db
async def test_sql_reschedule_and_attempts(sql_metadata) -> None:
    _, _, jobs = sql_metadata
    await jobs.enqueue([make_ref("sp-1")])
    claimed = await jobs.claim(limit=1)

    await jobs.reschedule(claimed[0].id, delay_seconds=60, error="geçici")

    assert await jobs.claim(limit=10) == []
    again = await jobs.claim(limit=10, now=datetime.now(UTC) + timedelta(seconds=61))
    assert again[0].attempts == 1


@requires_db
async def test_sql_fail_records_error(sql_metadata) -> None:
    _, _, jobs = sql_metadata
    await jobs.enqueue([make_ref("sp-1")])
    claimed = await jobs.claim(limit=1)

    await jobs.fail(claimed[0].id, "üç deneme bitti")

    assert (await jobs.status_counts("spotify", ["sp-1"])).get("failed") == 1


@requires_db
async def test_sql_recover_stale(sql_metadata) -> None:
    _, _, jobs = sql_metadata
    await jobs.enqueue([make_ref("sp-1")])
    await jobs.claim(limit=1)

    recovered = await jobs.recover_stale(
        older_than_seconds=300, now=datetime.now(UTC) + timedelta(seconds=301)
    )

    assert recovered == 1
    assert len(await jobs.claim(limit=10)) == 1


@requires_db
async def test_sql_deleting_user_leaves_metadata_intact(sql_metadata) -> None:
    """2C'nin cache'i global: kullanıcı silinince sanatçı verisi gitmemeli (spec §5)."""
    users, artists, jobs = sql_metadata
    await users.ensure_user(USER_A, "a@b.c")
    mbid = str(uuid.uuid4())
    await artists.save_identity(make_ref(), make_resolved(mbid))
    await artists.save_metadata(make_metadata(mbid))
    await jobs.enqueue([make_ref("sp-2", "Duman")])

    await users.delete_user(USER_A)

    assert await artists.known_provider_ids("spotify", ["sp-1"]) == {"sp-1"}
    assert await artists.get_metadata(mbid) is not None
    assert (await jobs.status_counts("spotify", ["sp-2"])).get("pending") == 1


async def test_cached_artists_by_name_case_insensitive(artists) -> None:
    """Referans sanatçı çözümü: ad büyük/küçük harften bağımsız eşleşir; etiketsiz
    sanatçı sonuçta yer almaz (referans vektörü kurulamaz)."""
    mbid = str(uuid.uuid4())
    await artists.save_identity(
        make_ref("sp-bcnr", name="Black Country, New Road"),
        make_resolved(mbid=mbid, name="Black Country, New Road"),
    )
    await artists.save_metadata(make_metadata(mbid))

    found = await artists.cached_artists_by_name(
        "spotify", ["black country, new road", "Bilinmeyen"]
    )

    assert set(found) == {"black country, new road"}
    assert found["black country, new road"].provider_artist_id == "sp-bcnr"
    assert found["black country, new road"].tags == {"alternative": 1.0}


async def test_raw_genres_esleNMEMIS_tur_adlarini_donduruyor(artists) -> None:
    """`tags_by_provider_id` ontoloji etiketini veriyor (`grindcore` -> `metal`);
    rapor spesifik tür adını istiyor ve o yalnızca `raw_genres_json`da (spec §6)."""
    mbid = str(uuid.uuid4())
    await artists.save_identity(make_ref(), make_resolved(mbid=mbid))
    await artists.save_metadata(make_metadata(mbid))

    result = await artists.raw_genres_by_provider_id("spotify", ["sp-1", "sp-yok"])

    assert result == {"sp-1": ["alternative rock"]}


async def test_raw_genres_metadatasi_yazilmamis_idyi_ATLIYOR(artists) -> None:
    """Eksik anahtar "bu sanatçı henüz zenginleştirilmedi" demek; boş liste yazmak
    "türü yok" derdi ve ikisi farklı şeyler."""
    await artists.save_identity(make_ref(), make_resolved())

    assert await artists.raw_genres_by_provider_id("spotify", ["sp-1"]) == {}
