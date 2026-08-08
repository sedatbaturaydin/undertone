"""Aday üretiminin testleri: kaynak sırası, ağ bütçesi, hata izolasyonu, dedup.

Spotify sağlayıcısı sahte: gerçek ağ çağrısı yok.
"""

from __future__ import annotations

import asyncio

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.generation.candidates import CallBudget, collect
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

    async def search_tracks(self, query, limit: int):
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
