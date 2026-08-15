"""Aday üretiminin testleri: kaynak sırası, ağ bütçesi, hata izolasyonu, dedup.

Spotify sağlayıcısı sahte: gerçek ağ çağrısı yok.
"""

from __future__ import annotations

import asyncio

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.generation.candidates import CallBudget, candidate_config, collect
from app.services.music.models import ProviderAlbum, ProviderTrack
from app.services.recommendation.models import UserProfile
from app.services.spotify.errors import SpotifyUnavailable

INTENT = PromptIntent(
    semantic_tags={"melancholic": 0.8},
    intensity_curve=IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.gradual_rise),
    discovery_ratio=0.5,
    familiarity_ratio=0.5,
    contexts=[],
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
        return [
            ProviderTrack(
                provider_id=f"t-{album.provider_id}",
                name="Parça",
                artist_names=["Sanatçı"],
                artist_provider_ids=["a1"],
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


def test_budget_counts_and_exhausts() -> None:
    budget = CallBudget(2)

    assert budget.take() is True
    assert budget.take() is True
    assert budget.take() is False
    assert budget.spent == 2
    assert budget.exhausted is True


def test_collect_gathers_from_all_sources() -> None:
    catalog = FakeCatalog()
    result = asyncio.run(collect(catalog, PROFILE, INTENT, budget=CallBudget(60)))

    ids = {t.provider_id for t in result.tracks}
    assert "t-saved" in ids
    assert "t-search" in ids
    assert any(i.startswith("t-al-") for i in ids)


def test_collect_respects_budget() -> None:
    catalog = FakeCatalog()
    budget = CallBudget(2)
    asyncio.run(collect(catalog, PROFILE, INTENT, budget=budget))

    assert len(catalog.calls) <= 2, "bütçe aşıldı"
    assert budget.exhausted is True


def test_collect_reports_budget_exhaustion() -> None:
    result = asyncio.run(collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(1)))

    assert result.stats["budget_exhausted"] is True


def test_failing_source_does_not_drop_others() -> None:
    """Bir kaynağın hatası diğerlerini düşürmemeli (MVP §8.10)."""
    catalog = FakeCatalog(fail_on="saved")
    result = asyncio.run(collect(catalog, PROFILE, INTENT, budget=CallBudget(60)))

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

    result = asyncio.run(collect(DuplicatingCatalog(), PROFILE, INTENT, budget=CallBudget(60)))
    ids = [t.provider_id for t in result.tracks]

    assert len(ids) == len(set(ids)), "aynı parça iki kez girmemeli"


def test_result_is_deterministic() -> None:
    a = asyncio.run(collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(60)))
    b = asyncio.run(collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(60)))

    assert [t.provider_id for t in a.tracks] == [t.provider_id for t in b.tracks]


def test_no_artists_still_returns_saved_and_search() -> None:
    empty_profile = UserProfile()
    result = asyncio.run(collect(FakeCatalog(), empty_profile, INTENT, budget=CallBudget(60)))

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
    result = asyncio.run(collect(VersionCatalog(), profile, INTENT, budget=CallBudget(60)))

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

    result = asyncio.run(collect(RemasterCatalog(), PROFILE, INTENT, budget=CallBudget(60)))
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

    result = asyncio.run(collect(TieCatalog(), PROFILE, INTENT, budget=CallBudget(60)))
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
    result = asyncio.run(collect(ManyAlbumsCatalog(), profile, INTENT, budget=CallBudget(60)))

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
    budget = CallBudget(60)
    result = asyncio.run(collect(catalog, realistic_profile(), INTENT, budget=budget))

    assert int(result.stats["from_artist_catalog"]) > 0
    assert int(result.stats["from_saved"]) > 0, "kayıtlı şarkılar kendi payını almalı"
    assert int(result.stats["from_search"]) > 0, "arama kendi payını almalı"
    assert catalog.saved_calls == 1
    # Genre başına search_pages_per_genre(2) sorgu: 3 genre × 2 sayfa.
    assert len(catalog.search_queries) == 6
    assert result.stats["budget_exhausted"] is False


def test_artist_catalog_share_covers_configured_artist_count() -> None:
    """Katalog payı `max_artists × (1 + albums_per_artist)`'i karşılamalı.

    Karşılamazsa sanatçılar sessizce kesilir; config'in aritmetiği bu iddiayla bağlı.
    """
    config = candidate_config()
    per_artist = 1 + int(config["albums_per_artist"])
    assert int(config["artist_catalog_call_share"]) >= int(config["max_artists"]) * per_artist
    assert (
        int(config["artist_catalog_call_share"])
        + int(config["saved_call_share"])
        + int(config["search_call_share"])
        == int(config["max_spotify_calls"])
    )

    catalog = RealisticCatalog()
    asyncio.run(collect(catalog, realistic_profile(), INTENT, budget=CallBudget(60)))

    assert len(catalog.artist_calls) == int(config["max_artists"])
    assert len(set(catalog.artist_calls)) == int(config["max_artists"])


def test_concurrent_collect_stays_within_budget_and_is_deterministic() -> None:
    """Eşzamanlılık ne bütçeyi aşmalı ne de çıktı sırasını tamamlanma sırasına bağlamalı."""
    config = candidate_config()
    first_catalog = RealisticCatalog()
    first_budget = CallBudget(60)
    first = asyncio.run(collect(first_catalog, realistic_profile(), INTENT, budget=first_budget))

    second_catalog = RealisticCatalog()
    second_budget = CallBudget(60)
    second = asyncio.run(
        collect(second_catalog, realistic_profile(), INTENT, budget=second_budget)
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


def test_search_uses_only_ontology_genre_tags() -> None:
    """`genre:` filtresine mood/context etiketi gitmemeli: Spotify sessizce boş döner."""
    catalog = RealisticCatalog()
    intent = INTENT.model_copy(update={"preferred_genres": ["melancholic", "indie_folk"]})
    asyncio.run(collect(catalog, realistic_profile(), intent, budget=CallBudget(60)))

    assert "melancholic" not in catalog.search_queries, "mood etiketi ontolojinin genre'ı değil"
    assert "late_night" not in catalog.search_queries, "context etiketi genre değil"
    # Sayfalama genre başına search_pages_per_genre sorgu üretir; genre KÜMESİ değişmez.
    assert list(dict.fromkeys(catalog.search_queries)) == ["indie_folk", "indie_rock", "shoegaze"]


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

    result = asyncio.run(collect(LocalFileCatalog(), PROFILE, INTENT, budget=CallBudget(60)))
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
    result = asyncio.run(collect(catalog, PROFILE, INTENT, budget=CallBudget(60)))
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
    result = asyncio.run(collect(catalog, PROFILE, INTENT, budget=CallBudget(60)))
    ids = {t.provider_id for t in result.tracks}

    assert {"t-first", "t-second"} <= ids


def test_search_paginates_per_genre() -> None:
    """Genre başına search_pages_per_genre sayfa, sayfa dış döngüde: pay biterse
    önce her genre'nin ilk sayfası alınır (Şubat 2026 limit tavanı 10'a inince
    prompt kaynağı sayfalamayla genişletildi)."""
    calls: list[tuple[str, int]] = []

    class RecordingCatalog:
        async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
            return []

        async def get_album_tracks(self, album):
            return []

        async def get_saved_tracks(self, limit: int = 50):
            return []

        async def search_tracks(self, query, limit: int, *, offset: int = 0):
            calls.append((query.genre, offset))
            return []

    profile = UserProfile(
        taste_vector={"punk": 1.0},
        artist_tag_vectors={},
        artist_affinity={},
        recent_artist_weight={},
        all_time_artist_weight={},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset(),
    )
    intent = INTENT.model_copy(update={"preferred_genres": ["punk", "metal", "hard_rock"]})

    asyncio.run(collect(RecordingCatalog(), profile, intent, budget=CallBudget(59)))

    config = candidate_config()
    limit = int(config["search_limit"])
    assert calls == [
        ("punk", 0), ("metal", 0), ("hard_rock", 0),
        ("punk", limit), ("metal", limit), ("hard_rock", limit),
    ]
