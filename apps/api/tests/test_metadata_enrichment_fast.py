"""Hızlı yol karar kuralları (spec 2026-08-15 §4.2)."""

from __future__ import annotations

from app.repositories.memory import InMemoryArtistMetadataRepository
from app.services.metadata.enrichment import SPOTIFY_ID_CONFIDENCE, enrich_via_spotify
from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import ArtistRef, MatchMethod
from app.services.metadata.wikidata import SpotifyLookupResult


class FakeLookup:
    def __init__(self, results: dict[str, SpotifyLookupResult] | None = None) -> None:
        self._results = results or {}
        self.calls: list[list[str]] = []

    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        self.calls.append(spotify_ids)
        return self._results


class FailingLookup:
    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        raise MetadataUnavailable("429")


def ref(artist_id: str, name: str = "Artist") -> ArtistRef:
    return ArtistRef(provider="spotify", provider_artist_id=artist_id, name=name)


async def test_mbid_and_genres_written_and_resolved() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid="mbid-1", genres=["shoegaze"])})

    resolved = await enrich_via_spotify(lookup, repo, [ref("sid-1", "Slowdive")])

    assert resolved == {"sid-1"}
    metadata = await repo.get_metadata("mbid-1")
    assert metadata is not None
    assert metadata.raw_genres == ["shoegaze"]
    assert metadata.sources == ["wikidata"]
    assert any(t.value == "shoegaze" for t in metadata.tags)
    tags = await repo.tags_by_provider_id("spotify", ["sid-1"])
    assert "sid-1" in tags  # identity satırı da yazıldı, join çalışıyor


async def test_identity_confidence_is_spotify_id() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid="mbid-1", genres=["grunge"])})
    captured: list = []
    original = repo.save_identity

    async def spy(ref_arg, resolved_arg):
        captured.append(resolved_arg)
        await original(ref_arg, resolved_arg)

    repo.save_identity = spy  # type: ignore[method-assign]

    await enrich_via_spotify(lookup, repo, [ref("sid-1")])

    assert captured[0].match_method is MatchMethod.spotify_id
    assert captured[0].confidence == SPOTIFY_ID_CONFIDENCE


async def test_mbid_without_genres_writes_empty_metadata() -> None:
    """Negatif-benzeri cache: MB yoluna düşürmek anlamsız, o da aynı boşluğu bulurdu."""
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid="mbid-1", genres=[])})

    resolved = await enrich_via_spotify(lookup, repo, [ref("sid-1")])

    assert resolved == {"sid-1"}
    metadata = await repo.get_metadata("mbid-1")
    assert metadata is not None
    assert metadata.tags == []


async def test_hit_without_mbid_is_not_resolved() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid=None, genres=["pop"])})

    assert await enrich_via_spotify(lookup, repo, [ref("sid-1")]) == set()
    assert await repo.tags_by_provider_id("spotify", ["sid-1"]) == {}


async def test_miss_is_not_resolved() -> None:
    repo = InMemoryArtistMetadataRepository()

    assert await enrich_via_spotify(FakeLookup(), repo, [ref("sid-1")]) == set()


async def test_lookup_failure_returns_empty_and_writes_nothing() -> None:
    repo = InMemoryArtistMetadataRepository()

    resolved = await enrich_via_spotify(FailingLookup(), repo, [ref("sid-1")])

    assert resolved == set()
    assert await repo.known_provider_ids("spotify", ["sid-1"]) == set()


async def test_empty_refs_make_no_lookup_call() -> None:
    lookup = FakeLookup()

    assert await enrich_via_spotify(lookup, InMemoryArtistMetadataRepository(), []) == set()
    assert lookup.calls == []
