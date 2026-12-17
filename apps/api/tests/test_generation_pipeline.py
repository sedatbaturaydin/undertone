"""Üretim hattının uçtan uca testleri (sahte Spotify, bellek içi depolar)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.candidates import candidate_config
from app.services.generation.errors import NoListeningData
from app.services.generation.pipeline import _explain, run
from app.services.metadata.models import CachedArtist, Tag, TagSource
from app.services.music.models import ProviderAlbum, ProviderTrack, TimeRange
from app.services.recommendation.models import CandidateTrack, ScoredTrack

INTENT = PromptIntent(
    semantic_tags={"melancholic": 0.8, "mellow": 0.6},
    intensity_curve=IntensityCurve(start=0.3, end=0.5, shape=IntensityShape.gradual_rise),
    discovery_ratio=0.5,
    preferred_genres=["indie_folk"],
    excluded_genres=[],
    reference_artists=[],
    excluded_artists=[],
    playlist_length=10,
    source=IntentSource.fallback,
)

SNAPSHOT = Snapshot(
    snapshot_type=SnapshotType.top_artists,
    time_range=TimeRange.medium_term,
    captured_at=datetime(2026, 8, 8, tzinfo=UTC),
    items=[
        SnapshotItem(
            rank=1,
            weight=1.0,
            provider_artist_id="a1",
            item_metadata={"name": "Sanatçı"},
        )
    ],
)

TAGS = {"a1": [Tag(value="indie_folk", weight=1.0, source=TagSource.wikidata)]}
CONFIDENCE = {"a1": 0.9}


class FakeCatalog:
    def __init__(
        self, *, track_names: list[str] | None = None, duration_ms: int | None = None
    ) -> None:
        self._names = track_names or ["Parça 1", "Parça 2"]
        self._duration_ms = duration_ms

    async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
        return [ProviderAlbum(provider_id="al1", name="Albüm", album_type="album")]

    async def get_album_tracks(self, album: ProviderAlbum):
        return [
            ProviderTrack(
                provider_id=f"t{i}",
                name=name,
                artist_names=["Sanatçı"],
                artist_provider_ids=["a1"],
                album_name=album.name,
                album_type=album.album_type,
                duration_ms=self._duration_ms,
            )
            for i, name in enumerate(self._names)
        ]

    async def get_saved_tracks(self, limit: int = 50):
        return []

    async def search_tracks(self, query, limit: int, *, offset: int = 0):
        return []


def test_run_produces_playlist_items() -> None:
    result = asyncio.run(
        run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT)
    )

    assert result.playlist_items, "gerçek parça üretilmeli"
    assert result.playlist_items[0].position == 1
    assert result.playlist_items[0].provider_track_id is not None


def test_run_carries_track_duration_to_playlist_item() -> None:
    """Süre sağlayıcıdan geliyordu ama playlist öğesine yazılmıyordu (spec §6)."""
    result = asyncio.run(
        run(FakeCatalog(duration_ms=224_000), [SNAPSHOT], TAGS, CONFIDENCE, INTENT)
    )

    assert result.playlist_items
    assert all(item.duration_ms == 224_000 for item in result.playlist_items)


def test_run_leaves_duration_none_when_provider_omits_it() -> None:
    """Sağlayıcı süreyi vermezse uydurulmaz; arayüz `None`'da süreyi gizliyor."""
    result = asyncio.run(run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    assert result.playlist_items
    assert all(item.duration_ms is None for item in result.playlist_items)


def test_run_raises_when_no_snapshots() -> None:
    with pytest.raises(NoListeningData):
        asyncio.run(run(FakeCatalog(), [], TAGS, CONFIDENCE, INTENT))


def test_run_reports_metadata() -> None:
    result = asyncio.run(run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    assert "candidate_count" in result.metadata
    assert "spotify_calls" in result.metadata


def test_run_without_artist_metadata_still_produces_playlist() -> None:
    """Zenginleştirilmemiş sanatçı akışı düşürmez; confidence sıfıra iner."""
    result = asyncio.run(run(FakeCatalog(), [SNAPSHOT], {}, {}, INTENT))

    assert result.playlist_items
    assert result.metadata["average_confidence"] == 0.0


def test_explain_does_not_let_uncertainty_penalty_occupy_a_slot() -> None:
    """uncertainty_penalty açıklanabilir bileşenler sözlüğünde değil; büyük değeri
    dilim (slice) filtreden ÖNCE alınırsa gerçek bir etiketin yerini gasp edip
    açıklamayı sessizce eksiltebilir. Süzme dilimlemeden önce olmalı."""
    scored = ScoredTrack(
        track=CandidateTrack(
            provider_track_id="t1",
            name="Parça",
            artist_id="a1",
            artist_name="Sanatçı",
        ),
        score=0.5,
        components={
            "taste_fit": 0.5,
            "prompt_fit": 0.05,
            "novelty_fit": 0.09,
            "uncertainty_penalty": 0.10,
        },
    )

    assert _explain(scored) == "Zevkine yakın, keşif dengesine uygun"


def test_acoustic_version_gets_lower_intensity_than_live() -> None:
    """Parça düzeyi katman gerçekten bağlı: aynı sanatçının iki sürümü ayrışmalı."""
    from app.services.recommendation.models import CandidateTrack
    from app.services.recommendation.sequencing import track_intensity
    from app.services.recommendation.track_semantics import apply_version_modifiers

    base = {"indie_rock": 1.0, "energetic": 0.6}
    acoustic = CandidateTrack(
        provider_track_id="x",
        name="Parça - Acoustic",
        artist_id="a1",
        artist_name="Sanatçı",
        tags=apply_version_modifiers(base, frozenset({"acoustic"})),
    )
    live = CandidateTrack(
        provider_track_id="y",
        name="Parça - Live",
        artist_id="a1",
        artist_name="Sanatçı",
        tags=apply_version_modifiers(base, frozenset({"live"})),
    )

    assert track_intensity(acoustic) < track_intensity(live)


def test_run_is_deterministic() -> None:
    a = asyncio.run(run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))
    b = asyncio.run(run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    assert [i.provider_track_id for i in a.playlist_items] == [
        i.provider_track_id for i in b.playlist_items
    ]


class FakeSavedTracksCatalog:
    """Sanatçı kataloğunu ve aramayı boş bırakıp yalnızca `get_saved_tracks`'ten
    farklı sanatçılara ait adaylar döndürür: `tagged_candidate_ratio` testi profil
    afinitesinden (dolayısıyla sanatçı kataloğu kesmesinden) bağımsız kalsın diye.
    """

    def __init__(self, *, track_count: int) -> None:
        self._track_count = track_count

    async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
        return []

    async def get_album_tracks(self, album):
        return []

    async def get_saved_tracks(self, limit: int = 50):
        return [
            ProviderTrack(
                provider_id=f"s{i}",
                name=f"Parça {i}",
                artist_names=[f"Sanatçı {i}"],
                artist_provider_ids=[f"artist{i}"],
                album_name="Albüm",
                album_type="album",
            )
            for i in range(self._track_count)
        ]

    async def search_tracks(self, query, limit: int, *, offset: int = 0):
        return []


def test_metadata_reports_tagged_candidate_ratio() -> None:
    """4 adayın 1'i etiketli → 0.25. Bu haftaki teşhisi ('prompt neden etkisiz')
    loglardan görünür kılan alan."""
    tags = {"artist0": [Tag(value="indie_folk", weight=1.0, source=TagSource.wikidata)]}
    confidence = {"artist0": 0.9}

    result = asyncio.run(
        run(FakeSavedTracksCatalog(track_count=4), [SNAPSHOT], tags, confidence, INTENT)
    )

    assert result.metadata["tagged_candidate_ratio"] == 0.25


def test_no_candidates_omits_ratio() -> None:
    """Hiç aday yokken alan hiç yazılmaz (bölme sıfıra düşmesin, teşhis gürültü olmasın)."""
    result = asyncio.run(
        run(FakeSavedTracksCatalog(track_count=0), [SNAPSHOT], {}, {}, INTENT)
    )

    assert "tagged_candidate_ratio" not in result.metadata

class SearchOnlyCatalog(FakeCatalog):
    """Profil DIŞI bir sanatçının parçasını kayıtlılardan döndürür.

    Bu testlerin konusu etiket tamamlama (cache/JIT), aday kaynağı değil; kayıtlılar
    tohum gerektirmeyen tek profil-dışı kaynak olduğu için oradan enjekte ediliyor.
    """

    async def get_saved_tracks(self, limit: int = 50):
        return [
            ProviderTrack(
                provider_id="s1",
                name="Punk Parça",
                artist_names=["Yeni Sanatçı"],
                artist_provider_ids=["a2"],
                album_name="Punk Albüm",
                album_type="album",
            )
        ]


class FakeArtistRepo:
    """Küresel artist_metadata cache'inin iki okuma metodu."""

    def __init__(self, tags: dict, confidence: dict) -> None:
        self._tags = tags
        self._confidence = confidence
        self.queried: list[list[str]] = []

    async def tags_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[Tag]]:
        self.queried.append(list(provider_artist_ids))
        return {i: self._tags[i] for i in provider_artist_ids if i in self._tags}

    async def confidence_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, float]:
        return {i: self._confidence[i] for i in provider_artist_ids if i in self._confidence}

    # Toplu yazımlar tekil metotlara delege eder (memory implementasyonuyla aynı):
    # testler tekil metodu yamaladığında toplu yol da yamayı görür.
    async def save_identities(self, resolutions) -> None:
        for ref, resolved in resolutions:
            await self.save_identity(ref, resolved)

    async def save_metadata_bulk(self, items) -> None:
        for metadata in items:
            await self.save_metadata(metadata)

    async def artists_matching_tags(self, provider: str, tags: list, *, limit: int):
        # Benzer-sanatçı tohumu bu testlerin konusu değil; boş dönmesi kaynağı kapatır.
        return []

    async def cached_artists_by_name(self, provider: str, names: list[str]):
        # Referans çözümü bu testlerin konusu değil; boş dönmek özelliği kapatır.
        return {}

    # Protocol'ün hat tarafından kullanılmayan metotları; test için ölü uçlar.
    async def raw_genres_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[str]]:
        return {}

    async def known_provider_ids(
        self, provider: str, provider_artist_ids: list[str]
    ) -> set[str]:
        return set()

    async def save_identity(self, ref, resolved) -> None:  # pragma: no cover
        raise AssertionError("hat yazım yapmamalı")

    async def save_metadata(self, metadata) -> None:  # pragma: no cover
        raise AssertionError("hat yazım yapmamalı")

    async def get_metadata(self, mbid: str):  # pragma: no cover
        return None

    async def low_resolution_artists(self, *, limit: int, min_distinct: int):  # pragma: no cover
        return []

    async def save_llm_description(  # pragma: no cover
        self, mbid: str, *, tags, descriptors, familiarity
    ) -> None:
        raise AssertionError("hat yazım yapmamalı")

    async def llm_attempts_since(self, moment) -> int:  # pragma: no cover
        return 0


def test_non_profile_candidate_tags_come_from_repo() -> None:
    """Arama kaynağının getirdiği yeni sanatçı, küresel cache'te etiketi varsa
    etiketli aday olur — profil sözlüğüyle sınırlı kalmak arama kaynağını
    körleştiriyordu (2026-08-15 canlı A/B bulgusu)."""
    repo = FakeArtistRepo(
        {"a2": [Tag(value="punk", weight=1.0, source=TagSource.wikidata)]},
        {"a2": 0.9},
    )

    result = asyncio.run(
        run(SearchOnlyCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT, artists=repo)
    )

    assert result.metadata["tagged_candidate_ratio"] == 1.0
    # Yalnızca eksikler soruldu: profil sanatçısı (a1) tekrar sorgulanmadı.
    assert repo.queried == [["a2"]]


def test_without_repo_non_profile_candidates_stay_untagged() -> None:
    """Repo verilmezse eski davranış: profil dışı aday etiketsiz kalır."""
    result = asyncio.run(run(SearchOnlyCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    ratio = result.metadata["tagged_candidate_ratio"]
    assert isinstance(ratio, float) and ratio < 1.0

def test_missing_candidate_artists_get_live_jit_tags() -> None:
    """Cache'te olmayan aday sanatçı (aramadan gelen yeni sanatçı) üretim anında
    tek batch Wikidata JIT'iyle etiketlenir — etiketsiz aday hem nötr prompt hem
    MMR çeşitlilik primi alıp listeyi kirletiyordu (2026-08-15 canlı bulgu)."""
    from app.services.metadata.wikidata import SpotifyLookupResult

    class JitLookup:
        async def lookup(self, spotify_ids):
            return {
                "a2": SpotifyLookupResult(
                    mbid="22222222-2222-4222-8222-222222222222", genres=["punk rock"]
                )
            }

    repo = FakeArtistRepo({}, {})

    async def allow_writes(ref, resolved):  # save_identity/metadata çalışmalı
        return None

    repo.save_identity = allow_writes  # type: ignore[method-assign]
    saved_metadata = []

    async def capture_metadata(metadata):
        saved_metadata.append(metadata)
        repo._tags[metadata.mbid and "a2"] = list(metadata.tags)
        repo._confidence["a2"] = metadata.confidence

    repo.save_metadata = capture_metadata  # type: ignore[method-assign]

    result = asyncio.run(
        run(
            SearchOnlyCatalog(),
            [SNAPSHOT],
            TAGS,
            CONFIDENCE,
            INTENT,
            artists=repo,
            lookup=JitLookup(),
        )
    )

    assert saved_metadata, "JIT kalıcı yazmalıydı"
    assert result.metadata["tagged_candidate_ratio"] == 1.0



def test_reference_artist_steers_intent_and_seeds() -> None:
    """reference_artists artık TÜKETİLİYOR (ölü alan, 2026-08-15'te bulundu):
    referans bağımsız reference_fit olarak skorlanır ve tohum çapası referansa kayar.

    Kurgu: intent 'bcnr' referanslı ama semantic_tags'i zayıf; cache'te BCNR
    (punk/intense) ve iki aday tohum var — biri BCNR-komşusu (punk), biri zevk-komşusu
    (indie_folk). Çapa referansa kaydığı için punk tohumu seçilmeli ve onun parçası
    listeye girmeli."""
    from app.services.metadata.models import CachedArtist

    intent = INTENT.model_copy(update={"reference_artists": ["bcnr"]})

    class SeedRepo(FakeArtistRepo):
        async def cached_artists_by_name(self, provider: str, names: list[str]):
            assert names == ["bcnr"]
            return {
                "bcnr": CachedArtist(
                    provider_artist_id="a-bcnr",
                    name="Black Country, New Road",
                    tags={"punk": 1.0, "intense": 0.8},
                )
            }

        async def artists_matching_tags(self, provider: str, tags: list, *, limit: int):
            return [
                CachedArtist(provider_artist_id="a-punk", name="Punk Komşu", tags={"punk": 1.0}),
                CachedArtist(
                    provider_artist_id="a-folk", name="Folk Komşu", tags={"indie_folk": 1.0}
                ),
            ]

    class SeedCatalog(FakeCatalog):
        def __init__(self) -> None:
            super().__init__()
            self.searched: list[str] = []

        async def search_tracks(self, query, limit: int, *, offset: int = 0):
            self.searched.append(query.artist_name)
            return [
                ProviderTrack(
                    provider_id=f"s-{query.artist_name}",
                    name=f"Parça {query.artist_name}",
                    artist_names=[query.artist_name],
                    artist_provider_ids=["a-punk" if "Punk" in query.artist_name else "a-folk"],
                    album_name="Albüm",
                    album_type="album",
                )
            ]

    catalog = SeedCatalog()
    repo = SeedRepo(
        {"a-punk": [Tag(value="punk", weight=1.0, source=TagSource.wikidata)]}, {"a-punk": 0.9}
    )

    asyncio.run(run(catalog, [SNAPSHOT], TAGS, CONFIDENCE, intent, artists=repo))

    # Tohum limiti allocations'tan geliyor (>= 2 aday): ikisi de tohum olabilir. Sıra
    # iddiası kırılgan — Task 3'te birden çok arama kaynağı (reference/taste/wildcard)
    # eşzamanlı koşacağından üyelik yeterli: çapa referansa kaydığı için punk komşusu
    # (referans vektörüne kosinüsü 1.0, folk'unki 0) aranmalı.
    assert "Punk Komşu" in catalog.searched


def test_reference_artist_not_searched_as_own_neighbor() -> None:
    """Referans sanatçı küresel cache'te de kayıtlı olabilir (süpürme onu da işlemiş
    olabilir): kendi etiket vektörüne kosinüsü 1.0 olduğundan dışlanmazsa
    `reference_seeds`in tepesine oturur — hem kendi kataloğu (reference_artist payı)
    hem de kendi adına yapılan bir arama çağrısı (yanlışlıkla `reference_neighbor`
    etiketiyle) israf edilir. Referansın kendisi hiçbir tohum listesine giremez
    (kendi kataloğu zaten rezervli)."""
    from app.services.metadata.models import CachedArtist

    intent = INTENT.model_copy(update={"reference_artists": ["bcnr"]})

    class SeedRepo(FakeArtistRepo):
        async def cached_artists_by_name(self, provider: str, names: list[str]):
            assert names == ["bcnr"]
            return {
                "bcnr": CachedArtist(
                    provider_artist_id="a-bcnr",
                    name="Black Country, New Road",
                    tags={"punk": 1.0, "intense": 0.8},
                )
            }

        async def artists_matching_tags(self, provider: str, tags: list, *, limit: int):
            return [
                # Referansın kendisi cache'te de var: kendine kosinüsü 1.0, dışlanmazsa
                # reference_seeds'in tepesine oturur.
                CachedArtist(
                    provider_artist_id="a-bcnr",
                    name="Black Country, New Road",
                    tags={"punk": 1.0, "intense": 0.8},
                ),
                CachedArtist(provider_artist_id="a-punk", name="Punk Komşu", tags={"punk": 1.0}),
            ]

    class SeedCatalog(FakeCatalog):
        def __init__(self) -> None:
            super().__init__()
            self.searched: list[str] = []

        async def search_tracks(self, query, limit: int, *, offset: int = 0):
            self.searched.append(query.artist_name)
            return [
                ProviderTrack(
                    provider_id=f"s-{query.artist_name}",
                    name=f"Parça {query.artist_name}",
                    artist_names=[query.artist_name],
                    artist_provider_ids=["a-punk"],
                    album_name="Albüm",
                    album_type="album",
                )
            ]

    catalog = SeedCatalog()
    repo = SeedRepo(
        {"a-punk": [Tag(value="punk", weight=1.0, source=TagSource.wikidata)]}, {"a-punk": 0.9}
    )

    asyncio.run(run(catalog, [SNAPSHOT], TAGS, CONFIDENCE, intent, artists=repo))

    assert "Black Country, New Road" not in catalog.searched, (
        "referans kendi komşusu olarak aranmamalı"
    )
    assert "Punk Komşu" in catalog.searched, "gerçek komşu hâlâ aranmalı"


def test_high_discovery_searches_wildcard_seeds() -> None:
    """Yüksek keşif isteğinde zevke uzak cache sanatçısı da aranmalı (V2 spec §10).

    Havuz taste_neighbor limitini (26) aşacak kadar büyük (28) olmalı: küçük havuzda
    taste her şeyi yutar ve test wildcard kaldırılsa da geçerdi (inceleme bulgusu,
    bkz. RED kanıtı fix report'ta) — 27 zevke yakın + 1 zevke uzak sanatçıyla uzak
    olan yalnızca wildcard payı (24) üzerinden erişilebilir kılınıyor.
    """
    intent = INTENT.model_copy(update={"discovery_ratio": 0.9})

    class PoolRepo(FakeArtistRepo):
        async def artists_matching_tags(self, provider: str, tags: list, *, limit: int):
            close = [
                CachedArtist(
                    provider_artist_id=f"p-yakin-{i:02d}",
                    name=f"Zevke Yakın {i:02d}",
                    tags={"indie_folk": 1.0, "melancholic": round(0.5 + i * 0.01, 2)},
                )
                for i in range(27)
            ]
            far = CachedArtist(
                provider_artist_id="p-uzak", name="Zevke Uzak",
                tags={"melancholic": 0.9, "metal": 1.0},
            )
            return [*close, far]

    class SearchLog(FakeCatalog):
        def __init__(self) -> None:
            super().__init__()
            self.searched: list[str] = []

        async def search_tracks(self, query, limit: int, *, offset: int = 0):
            self.searched.append(query.artist_name)
            return []

    catalog = SearchLog()
    repo = PoolRepo({}, {})

    asyncio.run(run(catalog, [SNAPSHOT], TAGS, CONFIDENCE, intent, artists=repo))

    assert "Zevke Uzak" in catalog.searched, "wildcard tohumu aranmadı"


def test_metadata_reports_allocations_and_final_source_distribution() -> None:
    catalog = FakeCatalog()
    result = asyncio.run(run(catalog, [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    allocations = result.metadata["allocations"]
    assert isinstance(allocations, dict)
    assert sum(allocations.values()) == candidate_config()["max_spotify_calls"]
    distribution = result.metadata["final_source_distribution"]
    assert isinstance(distribution, dict)
    assert all(isinstance(v, int) for v in distribution.values())
