"""Katalog çözümleme merdiveninin davranışı.

Dört adım, cache, negatif cache, deadline ve sağlayıcı hatası. Sahte `CatalogProvider`
her çağrıyı kaydediyor: merdivenin gereksiz ağ çağrısı yapmadığı burada sabitleniyor —
`MVP §8.4`'ün öncelik sırasının bütün amacı çağrı hacmini düşürmek.
"""

from __future__ import annotations

import pytest

from app.repositories.memory import InMemoryCatalogMatchRepository
from app.services.catalog.models import (
    CatalogMatch,
    CatalogMatchMethod,
    CatalogQuery,
    TrackRef,
)
from app.services.catalog.resolver import TrackResolver
from app.services.music.models import ProviderTrack


def track(
    provider_id: str = "sp-1",
    name: str = "Motion Sickness",
    artists: list[str] | None = None,
    duration_ms: int | None = 240_000,
    isrc: str | None = "USQX91702183",
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=provider_id,
        name=name,
        artist_names=artists or ["Phoebe Bridgers"],
        artist_provider_ids=["sp-a1"],
        album_name="Stranger in the Alps",
        isrc=isrc,
        duration_ms=duration_ms,
    )


class FakeCatalog:
    """Çağrıları kaydeden sahte sağlayıcı.

    `tracks`: `get_tracks` için kimlik → parça. `searches`: sorgu imzası → sonuç listesi.
    Kayıtlı olmayan sorgu boş liste döner (Spotify'ın "sonuç yok" davranışı).
    """

    def __init__(
        self,
        tracks: dict[str, ProviderTrack] | None = None,
        searches: dict[str, list[ProviderTrack]] | None = None,
        fail_on: set[str] | None = None,
    ) -> None:
        self._tracks = tracks or {}
        self._searches = searches or {}
        self._fail_on = fail_on or set()
        self.get_tracks_calls: list[list[str]] = []
        self.search_calls: list[CatalogQuery] = []

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        self.get_tracks_calls.append(list(provider_ids))
        return {i: self._tracks[i] for i in provider_ids if i in self._tracks}

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        self.search_calls.append(query)
        key = query.isrc or f"{query.artist_name}|{query.track_name}"
        if key in self._fail_on:
            raise RuntimeError("sağlayıcı patladı")
        return self._searches.get(key, [])[:limit]


def make_resolver(catalog: FakeCatalog, **kwargs) -> TrackResolver:
    return TrackResolver(catalog, InMemoryCatalogMatchRepository(), **kwargs)


REF = TrackRef(track_name="Motion Sickness", artist_name="Phoebe Bridgers", duration_ms=240_000)


# --- 1. adım: mevcut kimliği doğrulama ---------------------------------------------


async def test_existing_id_is_verified_without_search() -> None:
    catalog = FakeCatalog(tracks={"sp-1": track()})
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        provider_track_id="sp-1",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-1"
    assert result.match_method is CatalogMatchMethod.provider_id
    assert result.confidence == pytest.approx(1.0)
    assert catalog.search_calls == []


async def test_id_verification_is_batched_across_refs() -> None:
    """50 parça için 50 ayrı `get_tracks` çağrısı kotayı boşa yakar."""
    catalog = FakeCatalog(tracks={"sp-1": track("sp-1"), "sp-2": track("sp-2", "Kyoto")})
    refs = [
        TrackRef(
            track_name="Motion Sickness",
            artist_name="Phoebe Bridgers",
            provider_track_id="sp-1",
        ),
        TrackRef(track_name="Kyoto", artist_name="Phoebe Bridgers", provider_track_id="sp-2"),
    ]

    results = await make_resolver(catalog).resolve(refs)

    assert [r.provider_track_id for r in results] == ["sp-1", "sp-2"]
    assert catalog.get_tracks_calls == [["sp-1", "sp-2"]]


async def test_id_missing_from_catalog_falls_through_to_search() -> None:
    """Parça Spotify'dan kaldırılmış olabilir; merdiven durmamalı."""
    catalog = FakeCatalog(
        tracks={},
        searches={"Phoebe Bridgers|Motion Sickness": [track("sp-new")]},
    )
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        duration_ms=240_000,
        provider_track_id="sp-gone",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-new"
    assert result.match_method is CatalogMatchMethod.search


# --- 2. adım: ISRC -----------------------------------------------------------------


async def test_isrc_resolves_without_name_search() -> None:
    catalog = FakeCatalog(searches={"USQX91702183": [track("sp-isrc")]})
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        isrc="USQX91702183",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-isrc"
    assert result.match_method is CatalogMatchMethod.isrc
    assert result.confidence == pytest.approx(1.0)
    assert [q.isrc for q in catalog.search_calls] == ["USQX91702183"]


async def test_isrc_miss_falls_through_to_name_search() -> None:
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-name")]})
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        duration_ms=240_000,
        isrc="USQX91702183",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-name"
    assert result.match_method is CatalogMatchMethod.search
    assert len(catalog.search_calls) == 2


# --- 3. adım: ad araması -----------------------------------------------------------


async def test_best_candidate_wins() -> None:
    catalog = FakeCatalog(
        searches={
            "Phoebe Bridgers|Motion Sickness": [
                track("sp-wrong", "Motion Sickness", ["Some Cover Band"]),
                track("sp-right", "Motion Sickness", ["Phoebe Bridgers"]),
            ]
        }
    )

    [result] = await make_resolver(catalog).resolve([REF])

    assert result.provider_track_id == "sp-right"
    assert result.confidence == pytest.approx(1.0)


async def test_all_candidates_eliminated_is_low_confidence() -> None:
    catalog = FakeCatalog(
        searches={
            "Phoebe Bridgers|Motion Sickness": [
                track("sp-wrong", "Motion Sickness", ["Some Cover Band"])
            ]
        }
    )

    [result] = await make_resolver(catalog).resolve([REF])

    assert result.provider_track_id is None
    assert result.match_method is CatalogMatchMethod.none
    assert result.reason == "low_confidence"


async def test_no_candidates_is_no_match() -> None:
    [result] = await make_resolver(FakeCatalog()).resolve([REF])

    assert result.provider_track_id is None
    assert result.reason == "no_match"
    assert result.confidence is None


async def test_search_limit_is_five() -> None:
    """Beşten fazla aday puanlamada işe yaramıyor; limit sağlayıcıya geçiyor."""
    catalog = FakeCatalog(
        searches={"Phoebe Bridgers|Motion Sickness": [track(f"sp-{i}") for i in range(10)]}
    )

    await make_resolver(catalog).resolve([REF])

    assert len(catalog.search_calls) == 1


# --- Cache -------------------------------------------------------------------------


async def test_second_resolve_uses_cache_and_makes_no_call() -> None:
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1")]})
    matches = InMemoryCatalogMatchRepository()

    first = await TrackResolver(catalog, matches).resolve([REF])
    calls_after_first = len(catalog.search_calls)
    second = await TrackResolver(catalog, matches).resolve([REF])

    assert first[0].provider_track_id == second[0].provider_track_id == "sp-1"
    assert len(catalog.search_calls) == calls_after_first


async def test_negative_cache_prevents_repeat_search() -> None:
    """Bu olmadan her export aynı çözümsüz parçalar için Spotify'a yeniden gider."""
    catalog = FakeCatalog()
    matches = InMemoryCatalogMatchRepository()

    await TrackResolver(catalog, matches).resolve([REF])
    calls_after_first = len(catalog.search_calls)
    [result] = await TrackResolver(catalog, matches).resolve([REF])

    assert len(catalog.search_calls) == calls_after_first
    assert result.provider_track_id is None
    assert result.reason == "no_match"


async def test_cached_negative_on_isrc_still_tries_name_search() -> None:
    """Negatif ISRC cache'i merdiveni durdurmamalı; canlı ISRC miss'i de durdurmuyor.

    Cache elle tohumlanıyor: iki turlu bir kurgu işe yaramaz, çünkü ilk tur `name:`
    anahtarını da negatif yazar ve ikinci turda ad araması haklı olarak atlanır
    (bkz. `test_negative_cache_prevents_repeat_search`). Burada sınanan şey yalnızca
    ISRC adımının cache'ten negatif dönmesinin merdiveni **durdurmadığı**.
    """
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-late")]})
    matches = InMemoryCatalogMatchRepository()
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        duration_ms=240_000,
        isrc="USQX91702183",
    )
    await matches.save(
        "spotify",
        [
            CatalogMatch(
                lookup_key="isrc:USQX91702183",
                provider_track_id=None,
                match_method=CatalogMatchMethod.none,
            )
        ],
    )

    [result] = await TrackResolver(catalog, matches).resolve([ref])

    # ISRC adımı için ağa çıkılmadı (cache), ad araması için çıkıldı.
    assert [q.isrc for q in catalog.search_calls] == [None]
    assert result.provider_track_id == "sp-late"
    assert result.match_method is CatalogMatchMethod.search


# --- Deadline ve hata --------------------------------------------------------------


async def test_deadline_skips_remaining_refs_without_calling() -> None:
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1")]})
    ticks = iter([0.0, 0.0, 99.0, 99.0, 99.0, 99.0])

    resolver = TrackResolver(
        catalog,
        InMemoryCatalogMatchRepository(),
        concurrency=1,
        deadline_seconds=15.0,
        clock=lambda: next(ticks),
    )
    results = await resolver.resolve([REF, REF])

    assert results[0].provider_track_id == "sp-1"
    assert results[1].provider_track_id is None
    assert results[1].reason == "deadline"


async def test_deadline_result_is_not_cached() -> None:
    """Süre dolduğu için denenmemiş parça, sonraki export'ta yeniden denenmeli."""
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1")]})
    matches = InMemoryCatalogMatchRepository()
    ticks = iter([0.0, 99.0, 99.0])

    await TrackResolver(
        catalog, matches, concurrency=1, deadline_seconds=15.0, clock=lambda: next(ticks)
    ).resolve([REF])

    [result] = await TrackResolver(catalog, matches).resolve([REF])
    assert result.provider_track_id == "sp-1"


async def test_provider_error_skips_one_ref_only() -> None:
    catalog = FakeCatalog(
        searches={"Phoebe Bridgers|Kyoto": [track("sp-2", "Kyoto")]},
        fail_on={"Phoebe Bridgers|Motion Sickness"},
    )
    other = TrackRef(track_name="Kyoto", artist_name="Phoebe Bridgers", duration_ms=240_000)

    results = await make_resolver(catalog).resolve([REF, other])

    assert results[0].reason == "provider_error"
    assert results[1].provider_track_id == "sp-2"


async def test_provider_error_is_not_cached() -> None:
    catalog = FakeCatalog(fail_on={"Phoebe Bridgers|Motion Sickness"})
    matches = InMemoryCatalogMatchRepository()

    await TrackResolver(catalog, matches).resolve([REF])
    catalog._fail_on.clear()
    catalog._searches["Phoebe Bridgers|Motion Sickness"] = [track("sp-ok")]

    [result] = await TrackResolver(catalog, matches).resolve([REF])
    assert result.provider_track_id == "sp-ok"


async def test_empty_input_returns_empty_and_makes_no_call() -> None:
    catalog = FakeCatalog()

    assert await make_resolver(catalog).resolve([]) == []
    assert catalog.get_tracks_calls == []
    assert catalog.search_calls == []


async def test_order_is_preserved() -> None:
    catalog = FakeCatalog(
        searches={
            "Phoebe Bridgers|Motion Sickness": [track("sp-1")],
            "Phoebe Bridgers|Kyoto": [track("sp-2", "Kyoto")],
        }
    )
    refs = [
        TrackRef(track_name="Kyoto", artist_name="Phoebe Bridgers", duration_ms=240_000),
        REF,
    ]

    results = await make_resolver(catalog).resolve(refs)

    assert [r.provider_track_id for r in results] == ["sp-2", "sp-1"]
