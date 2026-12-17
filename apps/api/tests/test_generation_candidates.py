"""Aday üretiminin testleri: kaynak sırası, ağ bütçesi, hata izolasyonu, dedup.

Spotify sağlayıcısı sahte: gerçek ağ çağrısı yok.
"""

from __future__ import annotations

import asyncio

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.generation.budget import source_budget
from app.services.generation.candidates import (
    CallBudget,
    candidate_config,
    collect,
    select_similar_seeds,
    select_wildcard_seeds,
)
from app.services.metadata.models import CachedArtist
from app.services.music.models import ProviderAlbum, ProviderTrack
from app.services.recommendation.models import UserProfile
from app.services.spotify.errors import SpotifyQuotaExceeded, SpotifyUnavailable

INTENT = PromptIntent(
    semantic_tags={"melancholic": 0.8},
    intensity_curve=IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.gradual_rise),
    discovery_ratio=0.5,
    preferred_genres=["indie_folk"],
    excluded_genres=[],
    reference_artists=[],
    excluded_artists=[],
    playlist_length=20,
    source=IntentSource.fallback,
)

PROFILE = UserProfile(
    taste_vector={"indie_folk": 1.0, "melancholic": 0.8},
    artist_affinity={"a1": 0.9, "a2": 0.4},
)


class FakeCatalog:
    """Çağrı sayan sahte katalog sağlayıcısı."""

    def __init__(self, *, fail_on: str | None = None) -> None:
        self.calls: list[str] = []
        self._fail_on = fail_on

    async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
        self.calls.append(f"albums:{artist_id}")
        if self._fail_on == "albums":
            raise SpotifyUnavailable("sahte hata")
        return [ProviderAlbum(provider_id=f"al-{artist_id}", name="Album", album_type="album")]

    async def get_album_tracks(self, album: ProviderAlbum):
        self.calls.append(f"tracks:{album.provider_id}")
        # Sanatçıyı albüm id'sinden ("al-<artist_id>") geri çıkarıyoruz: birden çok
        # sanatçı kataloğu kaynağı (referans + deep-cut) artık AYNI anda çalışıyor,
        # sabit "Sanatçı"/"a1" farklı sanatçıların parçalarını ikinci kademe dedup'ta
        # aynı şarkıymış gibi çakıştırırdı.
        artist_id = album.provider_id.removeprefix("al-")
        return [
            ProviderTrack(
                provider_id=f"t-{album.provider_id}",
                name="Parça",
                artist_names=[f"Sanatçı {artist_id}"],
                artist_provider_ids=[artist_id],
                album_name=album.name,
                album_type=album.album_type,
            )
        ]

    async def get_saved_tracks(self, limit: int = 50):
        self.calls.append("saved")
        if self._fail_on == "saved":
            raise SpotifyUnavailable("sahte hata")
        return [
            ProviderTrack(
                provider_id="t-saved",
                name="Kayıtlı",
                artist_names=["Sanatçı"],
                artist_provider_ids=["a2"],
            )
        ]

    async def search_tracks(self, query, limit: int, *, offset: int = 0):
        self.calls.append("search")
        if self._fail_on == "search":
            raise SpotifyUnavailable("sahte hata")
        return [
            ProviderTrack(
                provider_id="t-search",
                name="Aranan",
                artist_names=["Yeni"],
                artist_provider_ids=["a9"],
            )
        ]


# Benzer-sanatçı kaynağının tohumu: collect artık aramayı yalnızca tohum verilince yapar.
SEEDS = [CachedArtist(provider_artist_id="a9", name="Yeni", tags={"punk": 1.0})]


def default_alloc(refs: int = 0) -> dict[str, int]:
    return source_budget(INTENT.discovery_ratio, reference_count=refs, config=candidate_config())


def test_budget_counts_and_exhausts() -> None:
    budget = CallBudget(2)

    assert budget.take() is True
    assert budget.take() is True
    assert budget.take() is False
    assert budget.spent == 2
    assert budget.exhausted is True


def test_collect_gathers_from_all_sources() -> None:
    catalog = FakeCatalog()
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(),
            taste_seeds=SEEDS,
        )
    )

    ids = {t.provider_id for t in result.tracks}
    assert "t-saved" in ids
    assert "t-search" in ids
    assert any(i.startswith("t-al-") for i in ids)


def test_every_final_track_carries_a_source_label() -> None:
    """V2 spec §8: her aday source_type ile gelir; nihai listedeki her parça haritada."""
    catalog = FakeCatalog()
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(),
            taste_seeds=SEEDS,
        )
    )

    sources = result.source_by_track_id
    assert {t.provider_id for t in result.tracks} <= set(sources)
    assert sources["t-saved"] == "user_saved"
    assert sources["t-search"] == "taste_neighbor"
    assert any(value == "user_artist_deep_cut" for value in sources.values())


def test_reference_artist_tracks_are_labelled_and_reserved() -> None:
    """Referans sanatçının kataloğu kendi payından okunur ve etiketi reference_artist."""
    catalog = FakeCatalog()
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(refs=1),
            taste_seeds=None,
            reference_seeds=SEEDS,
            reference_artist_ids=["ref1"],
        )
    )

    assert "albums:ref1" in catalog.calls
    assert result.source_by_track_id["t-al-ref1"] == "reference_artist"
    assert result.source_by_track_id["t-search"] == "reference_neighbor"
    assert int(result.stats["from_reference_artist"]) >= 1


def test_wildcard_seeds_are_searched_and_labelled() -> None:
    catalog = FakeCatalog()
    wild = [CachedArtist(provider_artist_id="w1", name="Uzak", tags={"punk": 1.0})]
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(),
            wildcard_seeds=wild,
        )
    )

    assert result.source_by_track_id["t-search"] == "wildcard"
    assert int(result.stats["from_wildcard"]) == 1


def test_select_wildcard_seeds_prefers_taste_distant_artists() -> None:
    """Plan kararı 6: wildcard = prompt'a uyan (SQL süzgeci) ama zevke EN UZAK sanatçı."""
    cached = [
        CachedArtist(provider_artist_id="yakin", name="Yakın", tags={"indie_folk": 1.0}),
        CachedArtist(provider_artist_id="uzak", name="Uzak", tags={"metal": 1.0}),
        CachedArtist(provider_artist_id="a1", name="Profilde", tags={"metal": 1.0}),
    ]

    seeds = select_wildcard_seeds(cached, PROFILE, limit=1)

    assert [s.provider_artist_id for s in seeds] == ["uzak"]  # a1 profilde, yakin zevke yakın


def test_select_wildcard_seeds_respects_exclusions() -> None:
    cached = [
        CachedArtist(provider_artist_id="uzak", name="Uzak", tags={"metal": 1.0}),
        CachedArtist(provider_artist_id="uzak2", name="Uzak2", tags={"hip_hop": 1.0}),
    ]

    seeds = select_wildcard_seeds(cached, PROFILE, limit=2, exclude_ids=frozenset({"uzak"}))

    assert [s.provider_artist_id for s in seeds] == ["uzak2"]


def test_collect_respects_budget() -> None:
    catalog = FakeCatalog()
    budget = CallBudget(2)
    asyncio.run(collect(catalog, PROFILE, INTENT, budget=budget, allocations=default_alloc()))

    assert len(catalog.calls) <= 2, "bütçe aşıldı"
    assert budget.exhausted is True


def test_collect_reports_budget_exhaustion() -> None:
    result = asyncio.run(
        collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(1), allocations=default_alloc())
    )

    assert result.stats["budget_exhausted"] is True


def test_failing_source_does_not_drop_others() -> None:
    """Bir kaynağın hatası diğerlerini düşürmemeli (MVP §8.10)."""
    catalog = FakeCatalog(fail_on="saved")
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(),
            taste_seeds=SEEDS,
        )
    )

    ids = {t.provider_id for t in result.tracks}
    assert "t-search" in ids
    assert result.stats["source_errors"] >= 1


def test_dedup_by_provider_id() -> None:
    class DuplicatingCatalog(FakeCatalog):
        async def get_saved_tracks(self, limit: int = 50):
            self.calls.append("saved")
            duplicate = ProviderTrack(
                provider_id="t-al-a1",
                name="Parça",
                artist_names=["Sanatçı"],
                artist_provider_ids=["a1"],
            )
            return [duplicate, duplicate]

    result = asyncio.run(
        collect(
            DuplicatingCatalog(),
            PROFILE,
            INTENT,
            budget=CallBudget(60),
            allocations=default_alloc(),
        )
    )
    ids = [t.provider_id for t in result.tracks]

    assert len(ids) == len(set(ids)), "aynı parça iki kez girmemeli"


def test_result_is_deterministic() -> None:
    a = asyncio.run(
        collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(60), allocations=default_alloc())
    )
    b = asyncio.run(
        collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(60), allocations=default_alloc())
    )

    assert [t.provider_id for t in a.tracks] == [t.provider_id for t in b.tracks]


def test_no_artists_still_returns_saved_and_search() -> None:
    empty_profile = UserProfile()
    result = asyncio.run(
        collect(
            FakeCatalog(), empty_profile, INTENT, budget=CallBudget(60), allocations=default_alloc()
        )
    )

    assert result.tracks, "sanatçı yoksa da kayıtlı + arama adayları gelmeli"


def test_album_version_beats_compilation_version() -> None:
    """Aynı şarkının albüm ve derleme sürümü tek adaya iner; albüm kazanır."""

    class VersionCatalog(FakeCatalog):
        async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
            self.calls.append(f"albums:{artist_id}")
            return [
                ProviderAlbum(provider_id="comp-1", name="Greatest Hits", album_type="compilation"),
                ProviderAlbum(provider_id="alb-1", name="Original Album", album_type="album"),
            ]

        async def get_album_tracks(self, album: ProviderAlbum):
            self.calls.append(f"tracks:{album.provider_id}")
            return [
                ProviderTrack(
                    provider_id=f"t-{album.provider_id}",
                    name="Şarkı",
                    artist_names=["Sanatçı"],
                    artist_provider_ids=["a1"],
                    album_name=album.name,
                    album_type=album.album_type,
                )
            ]

    profile = UserProfile(artist_affinity={"a1": 1.0})
    result = asyncio.run(
        collect(
            VersionCatalog(), profile, INTENT, budget=CallBudget(60), allocations=default_alloc()
        )
    )

    ids = {t.provider_id for t in result.tracks}
    assert "t-alb-1" in ids
    assert "t-comp-1" not in ids


def test_remaster_and_original_dedup_to_one() -> None:
    """`name_key` sürüm ekini attığı için "Song" ile "Song - Remastered 2011" aynı aday."""

    class RemasterCatalog(FakeCatalog):
        async def get_saved_tracks(self, limit: int = 50):
            self.calls.append("saved")
            return [
                ProviderTrack(
                    provider_id="t-original",
                    name="Song",
                    artist_names=["Sanatçı"],
                    artist_provider_ids=["a1"],
                    album_type="album",
                ),
                ProviderTrack(
                    provider_id="t-remaster",
                    name="Song - Remastered 2011",
                    artist_names=["Sanatçı"],
                    artist_provider_ids=["a1"],
                    album_type="compilation",
                ),
            ]

    result = asyncio.run(
        collect(
            RemasterCatalog(), PROFILE, INTENT, budget=CallBudget(60), allocations=default_alloc()
        )
    )
    ids = {t.provider_id for t in result.tracks}

    assert "t-original" in ids
    assert "t-remaster" not in ids


def test_version_dedup_tie_breaks_on_provider_id() -> None:
    """Rütbe eşitse determinizm için provider_track_id küçük olan kazanır."""

    class TieCatalog(FakeCatalog):
        async def get_saved_tracks(self, limit: int = 50):
            self.calls.append("saved")
            return [
                ProviderTrack(
                    provider_id="t-zzz",
                    name="Song",
                    artist_names=["Sanatçı"],
                    artist_provider_ids=["a1"],
                    album_type="album",
                ),
                ProviderTrack(
                    provider_id="t-aaa",
                    name="Song",
                    artist_names=["Sanatçı"],
                    artist_provider_ids=["a1"],
                    album_type="album",
                ),
            ]

    result = asyncio.run(
        collect(TieCatalog(), PROFILE, INTENT, budget=CallBudget(60), allocations=default_alloc())
    )
    ids = {t.provider_id for t in result.tracks}

    assert "t-aaa" in ids
    assert "t-zzz" not in ids


def test_albums_are_ordered_by_type_before_truncation() -> None:
    """`albums_per_artist` kesmesi ham sırayı değil, album_type önceliğini izler."""

    class ManyAlbumsCatalog(FakeCatalog):
        async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
            self.calls.append(f"albums:{artist_id}")
            return [
                ProviderAlbum(provider_id="single-1", name="Single", album_type="single"),
                ProviderAlbum(provider_id="compilation-1", name="Comp", album_type="compilation"),
                ProviderAlbum(provider_id="album-1", name="Album One", album_type="album"),
                ProviderAlbum(provider_id="album-2", name="Album Two", album_type="album"),
            ]

        async def get_album_tracks(self, album: ProviderAlbum):
            self.calls.append(f"tracks:{album.provider_id}")
            return [
                ProviderTrack(
                    provider_id=f"t-{album.provider_id}",
                    name=f"Parça {album.provider_id}",
                    artist_names=["Sanatçı"],
                    artist_provider_ids=["a1"],
                    album_name=album.name,
                    album_type=album.album_type,
                )
            ]

    profile = UserProfile(artist_affinity={"a1": 1.0})
    result = asyncio.run(
        collect(
            ManyAlbumsCatalog(), profile, INTENT, budget=CallBudget(60), allocations=default_alloc()
        )
    )

    ids = {t.provider_id for t in result.tracks}
    assert "t-album-1" in ids
    assert "t-album-2" in ids
    assert "t-single-1" in ids
    assert "t-compilation-1" not in ids, (
        "albums_per_artist=3 kesmesi album_type önceliğine göre olmalı"
    )


# --- Kaynak payları: bütçe ilk kaynakta tükenmemeli ---------------------------------
#
# Buradaki fixture'lar bilerek **gerçekçi**: 1-2 sanatçılı sahte kataloglarla bütçe hiç
# zorlanmıyor ve "katalog her şeyi yiyor" hatası testlerden kaçıyordu.


class RealisticCatalog:
    """Gerçekçi profil için sahte katalog: sanatçı başına ayrı albüm ve parça üretir."""

    def __init__(self) -> None:
        self.artist_calls: list[str] = []
        self.album_calls: list[str] = []
        self.saved_calls = 0
        self.search_queries: list[str | None] = []

    async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
        self.artist_calls.append(artist_id)
        return [
            ProviderAlbum(provider_id=f"al-{artist_id}-{i}", name=f"Albüm {i}", album_type="album")
            for i in range(5)
        ]

    async def get_album_tracks(self, album: ProviderAlbum):
        self.album_calls.append(album.provider_id)
        return [
            ProviderTrack(
                provider_id=f"t-{album.provider_id}-{i}",
                name=f"Parça {album.provider_id}-{i}",
                artist_names=[album.provider_id],
                artist_provider_ids=[album.provider_id],
                album_name=album.name,
                album_type=album.album_type,
            )
            for i in range(10)
        ]

    async def get_saved_tracks(self, limit: int = 50):
        self.saved_calls += 1
        return [
            ProviderTrack(
                provider_id=f"t-saved-{i}",
                name=f"Kayıtlı {i}",
                artist_names=[f"Kayıtlı Sanatçı {i}"],
                artist_provider_ids=[f"saved-{i}"],
            )
            for i in range(50)
        ]

    async def search_tracks(self, query, limit: int, *, offset: int = 0):
        self.search_queries.append(query.genre)
        return [
            ProviderTrack(
                provider_id=f"t-search-{query.genre}-{i}",
                name=f"Aranan {query.genre} {i}",
                artist_names=[f"Yeni {query.genre} {i}"],
                artist_provider_ids=[f"new-{query.genre}-{i}"],
            )
            for i in range(10)
        ]


def realistic_profile(artist_count: int = 40) -> UserProfile:
    return UserProfile(
        # Zevk vektörünün zirvesi bilerek mood/context: `genre:` filtresine yalnızca
        # ontolojinin genre boyutu gitmeli (bkz. genre süzgeci testi).
        taste_vector={
            "melancholic": 1.0,
            "late_night": 0.95,
            "indie_rock": 0.9,
            "shoegaze": 0.8,
            "dream_pop": 0.7,
        },
        artist_affinity={f"a{i:02d}": 1.0 - i / 100 for i in range(artist_count)},
    )


def test_collect_reaches_all_three_sources_with_realistic_profile() -> None:
    """40 sanatçılı profilde bütçe ilk kaynakta tükenmemeli.

    Eski davranış: `from_artist_catalog=45, from_saved=0, from_search=0`. `me/tracks`
    hiç okunmadığı için tanıdık aday yoktu ve `search`+`genre:` — `related-artists` 403
    olduğundan yeni sanatçıya açılan tek kapı — hiç çalışmıyordu.
    """
    catalog = RealisticCatalog()
    budget = CallBudget(59)
    seeds = [
        CachedArtist(provider_artist_id=f"benzer-{i}", name=f"Benzer {i}", tags={"punk": 1.0})
        for i in range(10)
    ]
    result = asyncio.run(
        collect(
            catalog, realistic_profile(), INTENT,
            budget=budget,
            allocations=default_alloc(),
            taste_seeds=seeds,
        )
    )

    assert int(result.stats["from_deep_cut"]) > 0
    assert int(result.stats["from_saved"]) > 0, "kayıtlı şarkılar kendi payını almalı"
    assert int(result.stats["from_taste_neighbor"]) > 0, "zevk-komşuları kendi payını almalı"
    assert catalog.saved_calls == 1
    # Tohum başına bir sanatçı araması: taste_neighbor payı (default_alloc → 23) 10 tohumu
    # rahatça karşılıyor.
    assert len(catalog.search_queries) == 10
    assert result.stats["budget_exhausted"] is False


def test_concurrent_collect_stays_within_budget_and_is_deterministic() -> None:
    """Eşzamanlılık ne bütçeyi aşmalı ne de çıktı sırasını tamamlanma sırasına bağlamalı."""
    config = candidate_config()
    first_catalog = RealisticCatalog()
    first_budget = CallBudget(60)
    first = asyncio.run(
        collect(
            first_catalog, realistic_profile(), INTENT, budget=first_budget,
            allocations=default_alloc(),
        )
    )

    second_catalog = RealisticCatalog()
    second_budget = CallBudget(60)
    second = asyncio.run(
        collect(
            second_catalog, realistic_profile(), INTENT, budget=second_budget,
            allocations=default_alloc(),
        )
    )

    total_calls = (
        len(first_catalog.artist_calls)
        + len(first_catalog.album_calls)
        + first_catalog.saved_calls
        + len(first_catalog.search_queries)
    )
    assert total_calls == first_budget.spent
    assert first_budget.spent <= int(config["max_spotify_calls"])
    assert [t.provider_id for t in first.tracks] == [t.provider_id for t in second.tracks]
    assert first.stats == second.stats



def test_track_without_provider_id_is_skipped() -> None:
    """Yerel dosya (`id: null`) tek başına tüm üretimi düşürmemeli."""

    class LocalFileCatalog(FakeCatalog):
        async def get_saved_tracks(self, limit: int = 50):
            self.calls.append("saved")
            return [
                ProviderTrack(
                    provider_id=None,  # type: ignore[arg-type]
                    name="Yerel Dosya",
                    artist_names=["Bilinmeyen"],
                    artist_provider_ids=[],
                ),
                ProviderTrack(
                    provider_id="t-saved",
                    name="Kayıtlı",
                    artist_names=["Sanatçı"],
                    artist_provider_ids=["a2"],
                ),
            ]

    result = asyncio.run(
        collect(
            LocalFileCatalog(), PROFILE, INTENT, budget=CallBudget(60), allocations=default_alloc()
        )
    )
    ids = [t.provider_id for t in result.tracks]

    assert "t-saved" in ids
    assert None not in ids


# --- İkinci kademe dedup: nötr sürüm birleşir, semantik sürüm ayrışır ----------------


def _versions_catalog(first: str, second: str):
    class VersionsCatalog(FakeCatalog):
        async def get_saved_tracks(self, limit: int = 50):
            self.calls.append("saved")
            return [
                ProviderTrack(
                    provider_id="t-first",
                    name=first,
                    artist_names=["Radiohead"],
                    artist_provider_ids=["a1"],
                    album_type="album",
                ),
                ProviderTrack(
                    provider_id="t-second",
                    name=second,
                    artist_names=["Radiohead"],
                    artist_provider_ids=["a1"],
                    album_type="single",
                ),
            ]

    return VersionsCatalog()


def test_neutral_version_suffix_still_dedups_to_one() -> None:
    """"Creep" ile "Creep - Remastered 2011" aynı aday: ikisi de boş sürüm sinyali."""
    catalog = _versions_catalog("Creep", "Creep - Remastered 2011")
    result = asyncio.run(
        collect(catalog, PROFILE, INTENT, budget=CallBudget(60), allocations=default_alloc())
    )
    ids = {t.provider_id for t in result.tracks}

    assert "t-first" in ids
    assert "t-second" not in ids


def test_semantic_version_stays_a_separate_candidate() -> None:
    """"Creep" ile "Creep - Acoustic" AYRI adaylar.

    Eski davranış: `name_key` semantik eki de attığı için akustik sürüm puanlamaya
    girmeden düşüyordu ve kazanan yalnızca `album_type` rütbesiyle seçiliyordu —
    "sakin akustik bir şeyler" promptu tam da bu yüzden akustik sürümü kaybediyordu.
    """
    catalog = _versions_catalog("Creep", "Creep - Acoustic")
    result = asyncio.run(
        collect(catalog, PROFILE, INTENT, budget=CallBudget(60), allocations=default_alloc())
    )
    ids = {t.provider_id for t in result.tracks}

    assert {"t-first", "t-second"} <= ids




def test_select_similar_seeds_ranks_by_taste_and_excludes_profile() -> None:
    """Tohumlar zevk vektörüne kosinüsle sıralanır; profildeki sanatçı elenir
    (kullanıcı tanımı 2026-08-15: 'dinlediğine BENZER sanatçılardan')."""
    cached = [
        CachedArtist(provider_artist_id="uzak", name="Uzak", tags={"classical": 1.0}),
        CachedArtist(provider_artist_id="yakin", name="Yakın", tags={"indie_folk": 1.0}),
        CachedArtist(provider_artist_id="a1", name="Profilde", tags={"indie_folk": 1.0}),
    ]

    seeds = select_similar_seeds(cached, PROFILE, limit=2)

    assert [s.provider_artist_id for s in seeds] == ["yakin", "uzak"]


def test_quota_exceeded_trips_circuit_breaker() -> None:
    """İlk QUOTA_EXCEEDED'dan sonra kalan sanatçı çağrıları İPTAL edilir: kota
    Retry-After ile geçmiyor, her deneme tazeliyor (canlı gözlem 2026-08-16).

    Tahsis BİLİNÇLİ olarak `default_alloc()` yerine elle veriliyor: gerçek
    `source_budget(0.5, reference_count=0)` deep_cut'a yalnızca 5 sanatçılık pay
    ayırıyor, yani en fazla 5 `albums:` çağrısı hiçbir zaman aşılamıyor ve
    `len(album_calls) <= 6` iddiası devre kesici kırılsa (ör. `quota.is_set()`
    kontrolü silinse) BİLE koşulsuz doğru kalıyordu (inceleme bulgusu). Burada
    deep_cut'a TÜM bütçe (48 çağrı = 12 sanatçı) veriliyor ki devre kesici
    çalışmazsa test gerçekten patlasın.
    """

    class QuotaCatalog(FakeCatalog):
        async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
            self.calls.append(f"albums:{artist_id}")
            raise SpotifyQuotaExceeded("kota")

    allocations = {
        "saved": 0,
        "reference_artist": 0,
        "deep_cut": 48,
        "reference_neighbor": 0,
        "taste_neighbor": 0,
        "wildcard": 0,
    }
    catalog = QuotaCatalog()
    result = asyncio.run(
        collect(
            catalog, realistic_profile(), INTENT,
            budget=CallBudget(59),
            allocations=allocations,
        )
    )

    album_calls = [c for c in catalog.calls if c.startswith("albums:")]
    # 12 sanatçı karşılanabilir (48 // 4) ama fetch_concurrency=5 kadarı uçuşta
    # olabilir; devre kesici çalışıyorsa 12'nin çok altında kalmalı.
    assert len(album_calls) <= 5, f"devre kesici çalışmadı: {len(album_calls)} çağrı"
    assert result.stats["quota_exhausted"] is True
