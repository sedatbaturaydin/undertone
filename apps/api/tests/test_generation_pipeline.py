"""Üretim hattının uçtan uca testleri (sahte Spotify, bellek içi depolar)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.errors import NoListeningData
from app.services.generation.pipeline import run
from app.services.metadata.models import Tag, TagSource
from app.services.music.models import ProviderAlbum, ProviderTrack, TimeRange

INTENT = PromptIntent(
    semantic_tags={"melancholic": 0.8, "mellow": 0.6},
    intensity_curve=IntensityCurve(start=0.3, end=0.5, shape=IntensityShape.gradual_rise),
    discovery_ratio=0.5,
    familiarity_ratio=0.5,
    contexts=[],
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
    def __init__(self, *, track_names: list[str] | None = None) -> None:
        self._names = track_names or ["Parça 1", "Parça 2"]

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
            )
            for i, name in enumerate(self._names)
        ]

    async def get_saved_tracks(self, limit: int = 50):
        return []

    async def search_tracks(self, query, limit: int):
        return []


def test_run_produces_playlist_items() -> None:
    result = asyncio.run(
        run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT)
    )

    assert result.playlist_items, "gerçek parça üretilmeli"
    assert result.playlist_items[0].position == 1
    assert result.playlist_items[0].provider_track_id is not None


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
