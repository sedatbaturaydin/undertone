"""Snapshot'lardan kullanıcı profili.

Profil motorun en yüksek ağırlıklı sinyalinin (taste_similarity 0.35) girdisi; burada
yapılan bir hata her skoru sessizce kaydırır. Rank ağırlıkları, short/long term ayrımı
ve etiketsiz sanatçının atlanması bu yüzden ayrı ayrı sabitleniyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.models import Tag, TagSource
from app.services.music.models import TimeRange
from app.services.recommendation.profile import build_profile

NOW = datetime(2026, 8, 8, 12, 0, tzinfo=UTC)


def tag(value: str, weight: float = 1.0) -> Tag:
    return Tag(value=value, weight=weight, source=TagSource.wikidata)


def artist_snapshot(time_range: TimeRange, artist_ids: list[str]) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=time_range,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=artist_id,
                weight=1.0 - i / max(len(artist_ids), 1),
                item_metadata={"name": artist_id},
            )
            for i, artist_id in enumerate(artist_ids)
        ],
    )


def track_snapshot(time_range: TimeRange, pairs: list[tuple[str, str]]) -> Snapshot:
    """pairs: (track_id, artist_id)"""
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        time_range=time_range,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_track_id=track_id,
                weight=1.0 - i / max(len(pairs), 1),
                item_metadata={"artist_provider_ids": [artist_id], "artist_names": [artist_id]},
            )
            for i, (track_id, artist_id) in enumerate(pairs)
        ],
    )


TAGS = {
    "a1": [tag("melancholic", 1.0), tag("calm", 0.6)],
    "a2": [tag("aggressive", 1.0)],
}
CONF = {"a1": 0.9, "a2": 0.8}


def test_taste_vector_is_built_and_normalized() -> None:
    profile = build_profile([artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, CONF)

    assert set(profile.taste_vector) == {"melancholic", "calm", "aggressive"}
    assert max(profile.taste_vector.values()) == pytest.approx(1.0)
    # a1 rank 1 (ağırlık 1.0) ve melancholic 1.0 -> en güçlü sinyal.
    assert profile.taste_vector["melancholic"] > profile.taste_vector["aggressive"]


def test_artist_affinity_follows_rank() -> None:
    profile = build_profile([artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, CONF)

    assert profile.artist_affinity["a1"] > profile.artist_affinity["a2"]
    assert profile.artist_affinity["a1"] == pytest.approx(1.0)


def test_affinity_takes_max_across_snapshots() -> None:
    """Sanatçı bir aralıkta kuyrukta, başka aralıkta zirvede olabilir; en güçlüsü sayılır."""
    profile = build_profile(
        [
            artist_snapshot(TimeRange.long_term, ["x", "a1"]),
            artist_snapshot(TimeRange.short_term, ["a1", "x"]),
        ],
        TAGS,
        CONF,
    )

    assert profile.artist_affinity["a1"] == pytest.approx(1.0)


def test_recent_and_all_time_weights_are_separate() -> None:
    """recency_relevance bu ikisinin oranı; karışırlarsa bileşen anlamsızlaşır."""
    profile = build_profile(
        [
            artist_snapshot(TimeRange.short_term, ["a1"]),
            artist_snapshot(TimeRange.long_term, ["a2"]),
        ],
        TAGS,
        CONF,
    )

    assert profile.recent_artist_weight.get("a1", 0) > 0
    assert profile.recent_artist_weight.get("a2", 0) == 0
    assert profile.all_time_artist_weight.get("a2", 0) > 0
    assert profile.all_time_artist_weight.get("a1", 0) == 0


def test_artists_without_tags_are_skipped_in_vector_but_kept_in_affinity() -> None:
    """Zenginleştirilmemiş sanatçı zevk vektörüne katkı veremez ama dinlenmiştir."""
    profile = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "bilinmeyen"])], TAGS, CONF
    )

    assert "bilinmeyen" in profile.artist_affinity
    assert "bilinmeyen" not in profile.artist_tag_vectors
    assert set(profile.taste_vector) == {"melancholic", "calm"}


def test_confidence_weights_the_contribution() -> None:
    """Düşük confidence'lı sanatçı zevk vektörüne daha az katkı vermeli."""
    high = build_profile([artist_snapshot(TimeRange.medium_term, ["a2"])], TAGS, {"a2": 1.0})
    low = build_profile([artist_snapshot(TimeRange.medium_term, ["a2"])], TAGS, {"a2": 0.2})

    # Tek sanatçı olduğu için normalizasyon ikisini de 1.0'a çeker; ham katkıyı
    # ikinci bir sanatçı ekleyerek ölçüyoruz.
    mixed_high = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, {"a1": 0.9, "a2": 1.0}
    )
    mixed_low = build_profile(
        [artist_snapshot(TimeRange.medium_term, ["a1", "a2"])], TAGS, {"a1": 0.9, "a2": 0.2}
    )

    assert high.taste_vector["aggressive"] == pytest.approx(1.0)
    assert low.taste_vector["aggressive"] == pytest.approx(1.0)
    assert mixed_high.taste_vector["aggressive"] > mixed_low.taste_vector["aggressive"]


def test_known_ids_come_from_all_snapshot_types() -> None:
    profile = build_profile(
        [
            artist_snapshot(TimeRange.medium_term, ["a1"]),
            track_snapshot(TimeRange.medium_term, [("t1", "a2")]),
        ],
        TAGS,
        CONF,
    )

    assert "t1" in profile.known_track_ids
    assert {"a1", "a2"} <= profile.known_artist_ids


def test_track_snapshots_contribute_artist_signal() -> None:
    """top_tracks'te sanatçı kimliği metadata_json'da; kaçırılırsa sinyal yarıya iner."""
    profile = build_profile([track_snapshot(TimeRange.medium_term, [("t1", "a1")])], TAGS, CONF)

    assert profile.artist_affinity.get("a1", 0) > 0
    assert profile.taste_vector.get("melancholic", 0) > 0


def test_empty_snapshots_give_empty_profile() -> None:
    profile = build_profile([], TAGS, CONF)

    assert profile.taste_vector == {}
    assert profile.artist_affinity == {}
    assert profile.known_track_ids == frozenset()
