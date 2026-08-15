"""JIT zenginleştirme: bütçeli, hatası yutulan, best-effort (spec 2026-08-15 §4.4)."""

from __future__ import annotations

import asyncio

from app.repositories.memory import InMemoryArtistMetadataRepository
from app.services.metadata.jit import JIT_MAX_ARTISTS, jit_enrich
from app.services.metadata.models import ArtistRef
from app.services.metadata.wikidata import SpotifyLookupResult


def refs(count: int) -> list[ArtistRef]:
    return [
        ArtistRef(provider="spotify", provider_artist_id=f"sid-{i}", name=f"A{i}")
        for i in range(count)
    ]


class FakeLookup:
    def __init__(self, results=None, delay: float = 0.0) -> None:
        self._results = results or {}
        self._delay = delay
        self.seen: list[str] = []

    async def lookup(self, spotify_ids):
        self.seen.extend(spotify_ids)
        if self._delay:
            await asyncio.sleep(self._delay)
        return self._results


async def test_resolves_and_persists() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-0": SpotifyLookupResult(mbid="m0", genres=["jazz"])})

    resolved = await jit_enrich(refs(1), repo, lookup=lookup)

    assert resolved == {"sid-0"}
    assert "sid-0" in await repo.tags_by_provider_id("spotify", ["sid-0"])


async def test_caps_at_max_artists() -> None:
    lookup = FakeLookup()

    await jit_enrich(refs(JIT_MAX_ARTISTS + 20), InMemoryArtistMetadataRepository(), lookup=lookup)

    assert len(lookup.seen) == JIT_MAX_ARTISTS


async def test_none_lookup_is_noop() -> None:
    assert await jit_enrich(refs(3), InMemoryArtistMetadataRepository(), lookup=None) == set()


async def test_timeout_returns_empty(monkeypatch) -> None:
    monkeypatch.setattr("app.services.metadata.jit.JIT_BUDGET_SECONDS", 0.01)
    lookup = FakeLookup(delay=0.5)

    resolved = await jit_enrich(refs(1), InMemoryArtistMetadataRepository(), lookup=lookup)

    assert resolved == set()


class BrokenRepo(InMemoryArtistMetadataRepository):
    """`save_identity`'si her çağrıda yazım hatası (ör. geçici DB kopması) fırlatır."""

    async def save_identity(self, ref, resolved) -> None:
        raise RuntimeError("geçici DB hatası")


async def test_unexpected_repo_error_returns_empty_and_does_not_raise() -> None:
    repo = BrokenRepo()
    lookup = FakeLookup({"sid-0": SpotifyLookupResult(mbid="m0", genres=["jazz"])})

    resolved = await jit_enrich(refs(1), repo, lookup=lookup)

    assert resolved == set()
