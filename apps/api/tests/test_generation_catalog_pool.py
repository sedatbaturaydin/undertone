"""Katalog havuzu: sanatçı adlarından gerçek parçalar (V2 spec §7 düzeltmesi).

Sahte katalog — ağa çıkılmıyor. Bu modül hattın uydurmaya kapalı olmasının sebebi:
havuzdaki her parça sağlayıcıdan geldi.
"""

from __future__ import annotations

import asyncio

from app.services.catalog.models import CatalogQuery
from app.services.generation.catalog_pool import build_pool
from app.services.generation.familiarity import KnownSet
from app.services.music.models import ProviderTrack


def _track(pid: str, name: str, artist: str, **kw) -> ProviderTrack:
    return ProviderTrack(
        provider_id=pid,
        name=name,
        artist_names=[artist],
        artist_provider_ids=[kw.get("artist_id", f"a-{artist}")],
        album_name=kw.get("album", "Bir Album"),
        album_type=kw.get("album_type", "album"),
        isrc=kw.get("isrc"),
    )


class FakeCatalog:
    """`artist_name` -> döndürülecek parçalar. Adı listede olmayan sanatçı boş döner."""

    def __init__(self, by_artist: dict[str, list[ProviderTrack]]) -> None:
        self._by_artist = by_artist
        self.queries: list[tuple[str | None, int]] = []
        self.max_parallel = 0
        self._active = 0

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        self._active += 1
        self.max_parallel = max(self.max_parallel, self._active)
        self.queries.append((query.artist_name, limit))
        await asyncio.sleep(0)
        self._active -= 1
        return list(self._by_artist.get(query.artist_name or "", []))


class FailingCatalog:
    def __init__(self, failing: set[str], by_artist: dict[str, list[ProviderTrack]]) -> None:
        self._failing = failing
        self._by_artist = by_artist

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        if query.artist_name in self._failing:
            raise RuntimeError("Spotify düştü")
        return list(self._by_artist.get(query.artist_name or "", []))


async def test_one_search_call_per_artist() -> None:
    catalog = FakeCatalog({"Snail Mail": [_track("t1", "Pristine", "Snail Mail")]})

    pool = await build_pool(catalog, ["Snail Mail", "Slow Pulp"], KnownSet())

    assert [q[0] for q in catalog.queries] == ["Snail Mail", "Slow Pulp"]
    assert [q[1] for q in catalog.queries] == [10, 10]
    assert pool.metadata["sanatci_istenen"] == 2
    assert pool.metadata["sanatci_dondu"] == 1


async def test_drops_tracks_by_a_different_artist() -> None:
    """`artist:"X"` filtresi komşu sanatçı döndürebiliyor: ölçümde 'Slow Pulp'
    sorgusu ROSALÍA'nın 'Catalina'sını döndürdü. Havuz LLM'in seçtiği kümede kalmalı."""
    catalog = FakeCatalog(
        {
            "Slow Pulp": [
                _track("t1", "At Home", "Slow Pulp"),
                _track("t2", "Catalina", "ROSALÍA"),
            ]
        }
    )

    pool = await build_pool(catalog, ["Slow Pulp"], KnownSet())

    assert [p.track.provider_id for p in pool.tracks] == ["t1"]


async def test_artist_match_is_case_insensitive() -> None:
    catalog = FakeCatalog({"slow pulp": [_track("t1", "At Home", "Slow Pulp")]})

    pool = await build_pool(catalog, ["slow pulp"], KnownSet())

    assert len(pool.tracks) == 1


async def test_deduplicates_the_same_provider_id_across_artists() -> None:
    shared = _track("t1", "Cool About It", "boygenius")
    catalog = FakeCatalog({"boygenius": [shared], "Lucy Dacus": [shared]})

    pool = await build_pool(catalog, ["boygenius", "Lucy Dacus"], KnownSet())

    assert len(pool.tracks) == 1


async def test_collapses_remaster_versions() -> None:
    """İkinci kademe tekilleştirme: aynı şarkının iki sürümü havuzda iki yuva
    tutar ve küratöre yanlış çeşitlilik izlenimi verir."""
    catalog = FakeCatalog(
        {
            "Radiohead": [
                _track("t1", "Creep", "Radiohead", album_type="album"),
                _track("t2", "Creep - 2008 Remaster", "Radiohead", album_type="compilation"),
            ]
        }
    )

    pool = await build_pool(catalog, ["Radiohead"], KnownSet())

    assert [p.track.provider_id for p in pool.tracks] == ["t1"]


async def test_keeps_relevance_order_from_the_provider() -> None:
    """Sağlayıcının alaka sırası havuzun tek kalite sinyali; tekilleştirme onu
    bozmamalı."""
    catalog = FakeCatalog(
        {
            "Slow Pulp": [
                _track("t1", "Falling Apart", "Slow Pulp"),
                _track("t2", "At Home", "Slow Pulp"),
                _track("t3", "High", "Slow Pulp"),
            ]
        }
    )

    pool = await build_pool(catalog, ["Slow Pulp"], KnownSet())

    assert [p.track.provider_id for p in pool.tracks] == ["t1", "t2", "t3"]


async def test_a_failing_artist_does_not_sink_the_round() -> None:
    catalog = FailingCatalog(
        {"Kirik"}, {"Snail Mail": [_track("t1", "Pristine", "Snail Mail")]}
    )

    pool = await build_pool(catalog, ["Kirik", "Snail Mail"], KnownSet())

    assert len(pool.tracks) == 1
    assert pool.metadata["sanatci_hata"] == 1
    assert pool.metadata["sanatci_dondu"] == 1


async def test_flags_known_tracks_and_artists() -> None:
    catalog = FakeCatalog(
        {
            "Ethel Cain": [
                _track("t1", "Tempest", "Ethel Cain", artist_id="a1"),
                _track("t2", "Thoroughfare", "Ethel Cain", artist_id="a1"),
            ],
            "Snail Mail": [_track("t3", "Pristine", "Snail Mail", artist_id="a9")],
        }
    )
    known = KnownSet(track_ids=frozenset({"t1"}), artist_ids=frozenset({"a1"}))

    pool = await build_pool(catalog, ["Ethel Cain", "Snail Mail"], known)

    flags = {p.track.provider_id: (p.known_track, p.known_artist) for p in pool.tracks}
    assert flags["t1"] == (True, True)
    assert flags["t2"] == (False, True)
    assert flags["t3"] == (False, False)
    assert pool.metadata["havuz_tanidik"] == 1


async def test_respects_the_concurrency_limit() -> None:
    catalog = FakeCatalog({f"S{i}": [_track(f"t{i}", f"P{i}", f"S{i}")] for i in range(20)})

    await build_pool(catalog, [f"S{i}" for i in range(20)], KnownSet(), concurrency=4)

    assert catalog.max_parallel <= 4


async def test_empty_artist_list_short_circuits() -> None:
    catalog = FakeCatalog({})

    pool = await build_pool(catalog, [], KnownSet())

    assert pool.tracks == []
    assert pool.metadata["havuz"] == 0
    assert catalog.queries == []


async def test_metadata_reports_timing() -> None:
    catalog = FakeCatalog({"Snail Mail": [_track("t1", "Pristine", "Snail Mail")]})

    pool = await build_pool(catalog, ["Snail Mail"], KnownSet())

    arama_ms = pool.metadata["arama_ms"]
    assert isinstance(arama_ms, int)
    assert arama_ms >= 0
