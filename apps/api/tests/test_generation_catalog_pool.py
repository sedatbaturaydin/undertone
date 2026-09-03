"""Katalog havuzu: sanatçı adlarından gerçek parçalar (V2 spec §7 düzeltmesi).

Sahte katalog — ağa çıkılmıyor. Bu modül hattın uydurmaya kapalı olmasının sebebi:
havuzdaki her parça sağlayıcıdan geldi.
"""

from __future__ import annotations

import asyncio

from app.services.catalog.models import CatalogQuery
from app.services.generation.catalog_pool import ArtistTrackCache, build_pool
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
    catalog = FailingCatalog({"Kirik"}, {"Snail Mail": [_track("t1", "Pristine", "Snail Mail")]})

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


class SlowCatalog:
    """`slow` kümesindeki sanatçı için uzun süren arama; ötekiler anında döner."""

    def __init__(self, slow: set[str], by_artist: dict[str, list[ProviderTrack]]) -> None:
        self._slow = slow
        self._by_artist = by_artist
        self.started: list[str] = []

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        name = query.artist_name or ""
        self.started.append(name)
        if name in self._slow:
            await asyncio.sleep(5)
        return list(self._by_artist.get(name, []))


async def test_slow_artist_search_is_dropped_by_the_per_call_ceiling() -> None:
    """Faz 2 turu bulgusu: yedi promptun ikisi 14-16 sn sürdü, darboğaz tek tek
    yavaş Spotify aramalarıydı. Spotify istemcisinin kendi tavanı 20 sn — bir
    yavaş çağrı bütün turu bekletiyor. 24 sanatçıdan birini kaybetmek bedava."""
    catalog = SlowCatalog(
        {"Yavas"},
        {
            "Yavas": [_track("s1", "P", "Yavas")],
            "Hizli": [_track("h1", "P", "Hizli")],
        },
    )

    pool = await build_pool(catalog, ["Yavas", "Hizli"], KnownSet(), per_call_timeout=0.05)

    assert [p.track.provider_id for p in pool.tracks] == ["h1"]
    assert pool.metadata["sanatci_yavas"] == 1
    assert pool.metadata["sanatci_dondu"] == 1


async def test_deadline_skips_searches_that_have_not_started() -> None:
    """Son tarih dolduysa kalan sanatçılar hiç denenmez ve raporlanır — asla
    süresiz bloklanmaz (`resolver.py`'nin `RESOLVE_DEADLINE_SECONDS` ilkesi)."""
    catalog = SlowCatalog(
        {"Yavas"},
        {name: [_track(f"t{i}", "P", name)] for i, name in enumerate(["Yavas", "A", "B"])},
    )

    pool = await build_pool(
        catalog,
        ["Yavas", "A", "B"],
        KnownSet(),
        concurrency=1,
        per_call_timeout=0.05,
        deadline_seconds=0.0,
    )

    # İlk çağrı son tarih kontrolünden önce başlıyor; kalanlar atlanıyor.
    atlandi = pool.metadata["sanatci_atlandi"]
    assert isinstance(atlandi, int)
    assert atlandi >= 1
    assert len(catalog.started) < 3


async def test_metadata_reports_timing() -> None:
    catalog = FakeCatalog({"Snail Mail": [_track("t1", "Pristine", "Snail Mail")]})

    pool = await build_pool(catalog, ["Snail Mail"], KnownSet())

    arama_ms = pool.metadata["arama_ms"]
    assert isinstance(arama_ms, int)
    assert arama_ms >= 0


class CountingCatalog:
    """Kaç kez aranmış sayar: cache'in gerçekten çağrıyı kestiğini ölçmek için."""

    def __init__(self, by_artist: dict[str, list[ProviderTrack]]) -> None:
        self._by_artist = by_artist
        self.calls = 0

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        self.calls += 1
        return list(self._by_artist.get(query.artist_name or "", []))


async def test_cache_prevents_a_second_search_for_the_same_artist() -> None:
    """Canlı bulgu: üretim başına 24 cache'siz arama, bes üretim ust uste = 28 kez
    429. Ayni sanatci uretimler arasi tekrar ediyor, ikinci kez aranmamali."""
    catalog = CountingCatalog({"Slow Pulp": [_track("t1", "At Home", "Slow Pulp")]})
    cache = ArtistTrackCache()

    first = await build_pool(catalog, ["Slow Pulp"], KnownSet(), cache=cache)
    second = await build_pool(catalog, ["Slow Pulp"], KnownSet(), cache=cache)

    assert catalog.calls == 1
    assert [p.track.provider_id for p in first.tracks] == ["t1"]
    assert [p.track.provider_id for p in second.tracks] == ["t1"]
    assert second.metadata["sanatci_cache"] == 1
    assert first.metadata["sanatci_cache"] == 0


async def test_cache_is_case_insensitive() -> None:
    catalog = CountingCatalog({"Slow Pulp": [_track("t1", "At Home", "Slow Pulp")]})
    cache = ArtistTrackCache()

    await build_pool(catalog, ["Slow Pulp"], KnownSet(), cache=cache)
    await build_pool(catalog, ["slow pulp"], KnownSet(), cache=cache)

    assert catalog.calls == 1


async def test_cache_stores_empty_results_too() -> None:
    """ "Bu sanatçı Spotify'da yok" bilgisi de bir çağrıya mal oldu; her üretimde
    yeniden öğrenmenin bedeli aynı."""
    catalog = CountingCatalog({})
    cache = ArtistTrackCache()

    await build_pool(catalog, ["Yok"], KnownSet(), cache=cache)
    await build_pool(catalog, ["Yok"], KnownSet(), cache=cache)

    assert catalog.calls == 1


async def test_cache_expires_after_ttl() -> None:
    now = [1000.0]
    catalog = CountingCatalog({"A": [_track("t1", "P", "A")]})
    cache = ArtistTrackCache(ttl_seconds=60, clock=lambda: now[0])

    await build_pool(catalog, ["A"], KnownSet(), cache=cache)
    now[0] += 61
    await build_pool(catalog, ["A"], KnownSet(), cache=cache)

    assert catalog.calls == 2


async def test_cache_trims_the_oldest_when_full() -> None:
    cache = ArtistTrackCache(max_artists=2)

    cache.put("A", [])
    cache.put("B", [])
    cache.put("C", [])

    assert cache.get("A") is None
    assert cache.get("B") is not None
    assert cache.get("C") is not None


async def test_rewriting_a_key_moves_it_to_the_back() -> None:
    """Sık kullanılan sanatçı taşma temizliğinde erken atılmamalı."""
    cache = ArtistTrackCache(max_artists=2)

    cache.put("A", [])
    cache.put("B", [])
    cache.put("A", [])  # A tazelendi -> en eski artık B
    cache.put("C", [])

    assert cache.get("A") is not None
    assert cache.get("B") is None


async def test_pool_reports_which_artists_returned_tracks() -> None:
    """Katalogta bulunan sanatçılar kimlerdi: toplam sayaç ("kaçı döndü") hangi
    KADEMENİN kaybettiğini söylemiyor. Çapa kaybı ile keşif kaybı farklı işler."""
    catalog = FakeCatalog(
        {
            "A": [_track("a1", "At Home", "A")],
            "B": [],
        }
    )

    pool = await build_pool(catalog, ["A", "B"], KnownSet())

    assert pool.resolved == frozenset({"a"})


async def test_resolved_set_is_case_folded() -> None:
    """Eşleştirme casefold: hat sanatçı adını LLM'in yazdığı gibi tutuyor, havuz
    ise sağlayıcının döndürdüğü gibi."""
    catalog = FakeCatalog({"Slow Pulp": [_track("s1", "At Home", "Slow Pulp")]})

    pool = await build_pool(catalog, ["Slow Pulp"], KnownSet())

    assert pool.resolved == frozenset({"slow pulp"})


def _multi(pid: str, name: str, artists: list[str], ids: list[str] | None = None) -> ProviderTrack:
    """Birden çok künye sanatçısı olan parça (feat. / grup kaydı)."""
    return ProviderTrack(
        provider_id=pid,
        name=name,
        artist_names=list(artists),
        artist_provider_ids=list(ids or [f"a-{a}" for a in artists]),
        album_name="Bir Album",
        album_type="album",
    )


async def test_keeps_tracks_where_the_wanted_artist_is_a_secondary_credit() -> None:
    """Künyenin ilk adı yeterli değil: `Phoebe Bridgers, Julien Baker` kaydı
    Julien Baker'ın kendi işi ve birebir ilk-ad karşılaştırması onu düşürüyordu."""
    catalog = FakeCatalog(
        {"Julien Baker": [_multi("t1", "Favor", ["Phoebe Bridgers", "Julien Baker"])]}
    )

    pool = await build_pool(catalog, ["Julien Baker"], KnownSet())

    assert [p.track.provider_id for p in pool.tracks] == ["t1"]


async def test_accepts_the_dominant_identity_when_no_name_matches() -> None:
    """Ölçülen kayıp (2026-08-29): `artist:"Julien Baker"` beş parça döndürdü,
    hepsi `boygenius` künyeli. Ad hiçbirinde geçmiyor ama sonucun TAMAMI tek
    kimlik — o kimlik sanatçının katalogdaki karşılığı, kayıp eşleştirmenin."""
    tracks = [_multi(f"t{i}", f"Sarki {i}", ["boygenius"], ["a-bg"]) for i in range(5)]
    catalog = FakeCatalog({"Julien Baker": tracks})

    pool = await build_pool(catalog, ["Julien Baker"], KnownSet())

    assert len(pool.tracks) == 5
    assert pool.metadata["sanatci_baskin"] == 1


async def test_rejects_neighbours_when_no_identity_dominates() -> None:
    """Baskınlık eşiği olmadan ikinci kademe, Spotify'ın çağrışım listesini
    havuza boşaltırdı. Beş sanatçıya dağılmış sonuçta kanonik kimlik YOK."""
    catalog = FakeCatalog(
        {
            "Bilinmeyen Ad": [
                _multi("t1", "A", ["X"], ["a-x"]),
                _multi("t2", "B", ["X"], ["a-x"]),
                _multi("t3", "C", ["Y"], ["a-y"]),
                _multi("t4", "D", ["Z"], ["a-z"]),
                _multi("t5", "E", ["W"], ["a-w"]),
            ]
        }
    )

    pool = await build_pool(catalog, ["Bilinmeyen Ad"], KnownSet())

    assert pool.tracks == []
    assert pool.metadata["sanatci_baskin"] == 0


async def test_retries_a_parenthesised_name_with_its_outer_part() -> None:
    """Pass 1 `Black Country, New Road (side projects)` yazdı ve arama 0 döndürdü:
    hata aramada değil AD BİÇİMİNDE. Parantezin dışı gerçek sanatçı adı."""
    catalog = FakeCatalog(
        {"Black Country, New Road": [_multi("t1", "Turbines", ["Black Country, New Road"])]}
    )

    pool = await build_pool(catalog, ["Black Country, New Road (side projects)"], KnownSet())

    assert [p.track.provider_id for p in pool.tracks] == ["t1"]
    assert pool.metadata["sanatci_varyant"] == 1


async def test_retries_a_parenthesised_name_with_its_inner_part() -> None:
    """`Natalie Mering (Weyes Blood)`: bu kez katalogdaki ad parantezin İÇİNDE."""
    catalog = FakeCatalog({"Weyes Blood": [_multi("t1", "Andromeda", ["Weyes Blood"])]})

    pool = await build_pool(catalog, ["Natalie Mering (Weyes Blood)"], KnownSet())

    assert [p.track.provider_id for p in pool.tracks] == ["t1"]
    assert [q[0] for q in catalog.queries] == [
        "Natalie Mering (Weyes Blood)",
        "Natalie Mering",
        "Weyes Blood",
    ]


async def test_variant_search_does_not_accept_a_dominant_stranger() -> None:
    """Varyant zaten bir tahmin; üstüne baskın kimliği de uygulamak iki tahmini
    üst üste koyardı. `(side projects)` gibi bir parça, alakasız bir sanatçının
    kataloğunu havuza boşaltabilir."""
    catalog = FakeCatalog(
        {"side projects": [_multi(f"t{i}", f"S{i}", ["Alakasiz"], ["a-al"]) for i in range(5)]}
    )

    pool = await build_pool(catalog, ["Bir Grup (side projects)"], KnownSet())

    assert pool.tracks == []
