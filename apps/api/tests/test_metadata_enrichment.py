"""Zenginleştirme orkestrasyonu: kimlik + genre + confidence.

Sağlayıcılar sahte; ölçülen şey akış ve confidence hesabı. Ağ davranışı
test_metadata_musicbrainz.py ve test_metadata_wikidata.py'de test ediliyor.
"""

from __future__ import annotations

import pytest

from app.repositories.memory import (
    InMemoryArtistMetadataRepository,
    InMemoryEnrichmentJobRepository,
)
from app.services.metadata.enrichment import (
    CROSS_CHECK_BONUS,
    CROSS_CHECK_PENALTY,
    MAX_ATTEMPTS,
    ArtistEnricher,
    RoundResult,
    backoff_seconds,
    run_round,
)
from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import ArtistRef, MatchMethod, ResolvedArtist, TagSource
from app.services.metadata.musicbrainz import EXACT_CONFIDENCE


class FakeIdentity:
    def __init__(
        self,
        results: dict[str, ResolvedArtist] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.results = results or {}
        self.error = error
        self.calls: list[str] = []

    async def resolve_artist(self, name: str) -> ResolvedArtist:
        self.calls.append(name)
        if self.error is not None:
            raise self.error
        if name in self.results:
            return self.results[name]
        return ResolvedArtist(
            mbid="11111111-1111-1111-1111-111111111111",
            name=name,
            match_method=MatchMethod.exact,
            confidence=EXACT_CONFIDENCE,
        )


class ExplodingIdentityProvider:
    """MB yoluna hiç düşülmemesi gereken testler için: çağrılırsa patlar."""

    def __init__(self) -> None:
        self.calls = 0

    async def resolve_artist(self, name: str) -> ResolvedArtist:
        self.calls += 1
        raise AssertionError("MB yoluna düşmemeliydi")


class FakeGenres:
    def __init__(
        self,
        genres: dict[str, list[str]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.genres = genres or {}
        self.error = error
        self.calls: list[list[str]] = []

    async def get_genres(self, mbids: list[str]) -> dict[str, list[str]]:
        self.calls.append(list(mbids))
        if self.error is not None:
            raise self.error
        return {m: self.genres.get(m, []) for m in mbids if self.genres.get(m)}


def ref(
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


@pytest.fixture
def artists() -> InMemoryArtistMetadataRepository:
    return InMemoryArtistMetadataRepository()


@pytest.fixture
def jobs() -> InMemoryEnrichmentJobRepository:
    return InMemoryEnrichmentJobRepository()


MBID = "11111111-1111-1111-1111-111111111111"


# --- Temel akış -------------------------------------------------------------------


async def test_enriches_artist_end_to_end(artists) -> None:
    enricher = ArtistEnricher(
        FakeIdentity(), FakeGenres({MBID: ["alternative rock"]}), artists
    )

    result = await enricher.enrich([ref()])

    assert result.enriched == 1
    tags = await artists.tags_by_provider_id("spotify", ["sp-1"])
    assert "alternative" in [t.value for t in tags["sp-1"]]


async def test_wikidata_is_called_once_for_the_whole_batch(artists) -> None:
    """Batch olmasının tek sebebi bu: 25 sanatçı 25 istek değil 1 istek."""
    identity = FakeIdentity(
        {
            "A": ResolvedArtist(
                "aaaaaaaa-1111-1111-1111-111111111111", "A", MatchMethod.exact, 0.95
            ),
            "B": ResolvedArtist(
                "bbbbbbbb-1111-1111-1111-111111111111", "B", MatchMethod.exact, 0.95
            ),
        }
    )
    genres = FakeGenres()
    enricher = ArtistEnricher(identity, genres, artists)

    await enricher.enrich([ref("sp-a", "A"), ref("sp-b", "B")])

    assert len(genres.calls) == 1
    assert len(genres.calls[0]) == 2


async def test_unresolved_artist_is_negative_cached(artists) -> None:
    identity = FakeIdentity(
        {"Yok": ResolvedArtist(None, "Yok", MatchMethod.none, 0.0)}
    )
    enricher = ArtistEnricher(identity, FakeGenres(), artists)

    result = await enricher.enrich([ref("sp-yok", "Yok")])

    assert result.unresolved == 1
    assert await artists.known_provider_ids("spotify", ["sp-yok"]) == {"sp-yok"}
    assert await artists.tags_by_provider_id("spotify", ["sp-yok"]) == {}


async def test_unresolved_artist_is_not_sent_to_wikidata(artists) -> None:
    identity = FakeIdentity({"Yok": ResolvedArtist(None, "Yok", MatchMethod.none, 0.0)})
    genres = FakeGenres()
    enricher = ArtistEnricher(identity, genres, artists)

    await enricher.enrich([ref("sp-yok", "Yok")])

    assert genres.calls == []


async def test_artist_without_genres_is_stored_with_zero_confidence(artists) -> None:
    """Genre yoksa sanatçı yine kaydedilir; düşük confidence keşif kotasına düşürür."""
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres(), artists)

    await enricher.enrich([ref()])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.confidence == 0.0
    assert metadata.tags == []
    assert metadata.sources == ["musicbrainz"]


async def test_sources_include_wikidata_when_genres_arrive(artists) -> None:
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres({MBID: ["jazz"]}), artists)

    await enricher.enrich([ref()])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.sources == ["musicbrainz", "wikidata"]


async def test_raw_genres_are_preserved_for_remapping(artists) -> None:
    """Eşleme tablosu büyüyünce ağa çıkmadan yeniden eşlenebilmesi buna dayanıyor."""
    enricher = ArtistEnricher(
        FakeIdentity(), FakeGenres({MBID: ["jazz", "tamamen bilinmeyen tür"]}), artists
    )

    await enricher.enrich([ref()])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.raw_genres == ["jazz", "tamamen bilinmeyen tür"]
    assert metadata.mapping_version >= 1


async def test_derived_tags_are_marked(artists) -> None:
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres({MBID: ["grunge"]}), artists)

    await enricher.enrich([ref()])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    sources = {t.value: t.source for t in metadata.tags}
    assert sources["grunge"] is TagSource.wikidata
    assert sources["intense"] is TagSource.derived


# --- Confidence ve çapraz kontrol -------------------------------------------------


async def test_cross_check_bonus_when_provider_genres_overlap(artists) -> None:
    """Spotify ve Wikidata aynı türü söylüyorsa doğru sanatçıyı bulduğumuzun kanıtı."""
    enricher = ArtistEnricher(
        FakeIdentity(), FakeGenres({MBID: ["alternative rock"]}), artists
    )

    await enricher.enrich([ref(genres=["alternative rock", "oxford indie"])])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    # mapped_ratio 1.0 olduğu için metadata confidence doğrudan kimlik confidence'ı.
    assert metadata.confidence == pytest.approx(EXACT_CONFIDENCE + CROSS_CHECK_BONUS)


async def test_cross_check_penalty_when_provider_genres_disagree(artists) -> None:
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres({MBID: ["jazz"]}), artists)

    await enricher.enrich([ref(genres=["death metal"])])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.confidence == pytest.approx(EXACT_CONFIDENCE - CROSS_CHECK_PENALTY)


async def test_no_cross_check_when_provider_genres_missing(artists) -> None:
    """Parçalardan keşfedilen sanatçılarda Spotify genre vermiyor; ceza uygulanmamalı."""
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres({MBID: ["jazz"]}), artists)

    await enricher.enrich([ref(genres=[])])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.confidence == pytest.approx(EXACT_CONFIDENCE)


async def test_no_cross_check_when_wikidata_genres_missing(artists) -> None:
    """Veri yokluğu, kimliğin yanlış olduğunun kanıtı değil (spec §6)."""
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres(), artists)

    await enricher.enrich([ref(genres=["alternative rock"])])

    identity_confidence = 0.0  # genre yok → metadata confidence 0
    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.confidence == identity_confidence


async def test_partial_mapping_lowers_metadata_confidence(artists) -> None:
    enricher = ArtistEnricher(
        FakeIdentity(), FakeGenres({MBID: ["jazz", "bilinmeyen tür"]}), artists
    )

    await enricher.enrich([ref()])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.confidence == pytest.approx(0.5 * EXACT_CONFIDENCE)


async def test_confidence_never_leaves_the_unit_range(artists) -> None:
    identity = FakeIdentity({"X": ResolvedArtist(MBID, "X", MatchMethod.exact, 1.0)})
    enricher = ArtistEnricher(identity, FakeGenres({MBID: ["jazz"]}), artists)

    await enricher.enrich([ref("sp-x", "X", genres=["jazz"])])

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert 0.0 <= metadata.confidence <= 1.0


# --- Hata yayılımı ----------------------------------------------------------------


async def test_identity_error_propagates_so_the_job_can_retry(artists) -> None:
    enricher = ArtistEnricher(
        FakeIdentity(error=MetadataUnavailable("503")), FakeGenres(), artists
    )

    with pytest.raises(MetadataUnavailable):
        await enricher.enrich([ref()])


async def test_genre_error_propagates_but_identity_is_kept(artists) -> None:
    """MB kimliği korunuyor: yeniden denemede aynı sanatçı tekrar aranmıyor (spec §10)."""
    enricher = ArtistEnricher(
        FakeIdentity(), FakeGenres(error=MetadataUnavailable("429")), artists
    )

    with pytest.raises(MetadataUnavailable):
        await enricher.enrich([ref()])

    assert await artists.known_provider_ids("spotify", ["sp-1"]) == {"sp-1"}


# --- Kuyruk turu ------------------------------------------------------------------


async def test_run_round_completes_claimed_jobs(jobs, artists) -> None:
    await jobs.enqueue([ref("sp-1", "Radiohead")])
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres({MBID: ["jazz"]}), artists)

    result = await run_round(jobs, enricher, batch_size=25)

    assert result == RoundResult(claimed=1, completed=1, rescheduled=0, failed=0)
    assert (await jobs.status_counts("spotify", ["sp-1"])).get("done") == 1


async def test_run_round_carries_provider_genres_through_the_queue(jobs, artists) -> None:
    """Çapraz kontrol ancak genre ipucu işle birlikte taşınırsa üretimde çalışır.

    Taşınmasa kod ölü kalırdı: kuyruk yolu tek üretim yolu.
    """
    await jobs.enqueue([ref("sp-1", "Radiohead", genres=["alternative rock"])])
    enricher = ArtistEnricher(
        FakeIdentity(), FakeGenres({MBID: ["alternative rock"]}), artists
    )

    await run_round(jobs, enricher, batch_size=25)

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.confidence == pytest.approx(EXACT_CONFIDENCE + CROSS_CHECK_BONUS)


async def test_run_round_without_provider_genres_skips_cross_check(jobs, artists) -> None:
    """Parçalardan keşfedilen sanatçı cezalandırılmamalı."""
    await jobs.enqueue([ref("sp-1", "Radiohead")])
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres({MBID: ["jazz"]}), artists)

    await run_round(jobs, enricher, batch_size=25)

    metadata = await artists.get_metadata(MBID)
    assert metadata is not None
    assert metadata.confidence == pytest.approx(EXACT_CONFIDENCE)


async def test_run_round_with_empty_queue_does_nothing(jobs, artists) -> None:
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres(), artists)

    result = await run_round(jobs, enricher, batch_size=25)

    assert result.claimed == 0
    assert result.completed == 0


async def test_run_round_reschedules_on_temporary_failure(jobs, artists) -> None:
    await jobs.enqueue([ref("sp-1")])
    enricher = ArtistEnricher(
        FakeIdentity(error=MetadataUnavailable("503")), FakeGenres(), artists
    )

    result = await run_round(jobs, enricher, batch_size=25)

    assert result.rescheduled == 1
    assert result.failed == 0
    assert (await jobs.status_counts("spotify", ["sp-1"])).get("pending") == 1


async def test_run_round_fails_job_after_max_attempts(jobs, artists) -> None:
    await jobs.enqueue([ref("sp-1")])
    enricher = ArtistEnricher(
        FakeIdentity(error=MetadataUnavailable("503")), FakeGenres(), artists
    )

    for _ in range(MAX_ATTEMPTS):
        await run_round(jobs, enricher, batch_size=25, now=_far_future())

    assert (await jobs.status_counts("spotify", ["sp-1"])).get("failed") == 1


async def test_run_round_isolates_failures_per_job(jobs, artists) -> None:
    """Bir sanatçının hatası turdaki diğerlerini düşürmemeli (MVP §8.10)."""
    await jobs.enqueue([ref("sp-ok", "Iyi"), ref("sp-bad", "Kotu")])

    class Selective(FakeIdentity):
        async def resolve_artist(self, name: str) -> ResolvedArtist:
            if name == "Kotu":
                raise MetadataUnavailable("503")
            return await super().resolve_artist(name)

    enricher = ArtistEnricher(Selective(), FakeGenres({MBID: ["jazz"]}), artists)

    result = await run_round(jobs, enricher, batch_size=25)

    assert result.completed == 1
    assert result.rescheduled == 1


# --- Hızlı yol -------------------------------------------------------------------


async def test_run_round_fast_path_completes_without_identity_provider(jobs, artists) -> None:
    """Hızlı yolun çözdüğü iş MB döngüsüne hiç girmez."""
    await jobs.enqueue([ref("sid-1", "A")])
    identity = ExplodingIdentityProvider()  # çağrılırsa AssertionError

    async def fast_path(refs: list[ArtistRef]) -> set[str]:
        return {r.provider_artist_id for r in refs}

    result = await run_round(
        jobs,
        ArtistEnricher(identity, FakeGenres(), artists),
        batch_size=5,
        fast_path=fast_path,
    )

    assert result.completed == 1
    assert identity.calls == 0


async def test_run_round_fast_path_miss_falls_back_to_musicbrainz(jobs, artists) -> None:
    await jobs.enqueue([ref("sid-1", "A")])
    identity = FakeIdentity()  # "A" → varsayılan çözümle mbid üretir

    async def fast_path(refs: list[ArtistRef]) -> set[str]:
        return set()

    result = await run_round(
        jobs,
        ArtistEnricher(identity, FakeGenres(), artists),
        batch_size=5,
        fast_path=fast_path,
    )

    assert result.completed == 1  # MB yolundan tamamlandı


async def test_run_round_fast_path_error_falls_back_to_musicbrainz(jobs, artists) -> None:
    """fast_path'in kendisi patlarsa yutulur ve tur MB yoluyla tamamlanır."""
    await jobs.enqueue([ref("sid-1", "A")])
    identity = FakeIdentity()  # "A" → varsayılan çözümle mbid üretir

    async def fast_path(refs: list[ArtistRef]) -> set[str]:
        raise MetadataUnavailable("429")

    result = await run_round(
        jobs,
        ArtistEnricher(identity, FakeGenres(), artists),
        batch_size=5,
        fast_path=fast_path,
    )

    assert result.completed == 1  # istisna yutuldu, MB yoluna düşüldü


async def test_run_round_without_fast_path_behaves_as_before(jobs, artists) -> None:
    """fast_path=None → bugünkü davranış birebir (regresyon iddiası)."""
    await jobs.enqueue([ref("sp-1", "Radiohead")])
    enricher = ArtistEnricher(FakeIdentity(), FakeGenres({MBID: ["jazz"]}), artists)

    result = await run_round(jobs, enricher, batch_size=25)

    assert result == RoundResult(claimed=1, completed=1, rescheduled=0, failed=0)
    assert (await jobs.status_counts("spotify", ["sp-1"])).get("done") == 1


def test_backoff_grows_and_matches_the_documented_schedule() -> None:
    assert backoff_seconds(0) == 60
    assert backoff_seconds(1) == 300
    assert backoff_seconds(2) == 1500


def _far_future():
    from datetime import UTC, datetime, timedelta

    return datetime.now(UTC) + timedelta(days=1)
