"""Snapshot'lardan kullanıcı profili.

Saf: girdi snapshot listesi ve sanatçı etiketleri; ikisini de çağıran (4B) veriyor,
burada DB veya ağ yok.

Zaman sönümü uygulanmıyor. DESIGN_NOTES §8.2 `exp(-lambda*days)` öneriyor ama
snapshot'ların yalnızca `recently_played` öğelerinde `played_at` var; top listelerinde
sinyal zaten rank ağırlığı (2B'nin `_rank_weight`'i). Recency skor bileşeni Aşama 2'de
kaldırıldı; dönemsellik ileride current-taste kavramına taşınacak (V2 spec §6).
"""

from __future__ import annotations

from collections.abc import Iterable

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.models import Tag
from app.services.recommendation.models import UserProfile
from app.services.recommendation.vectors import normalize_vector


def _artist_ids(item: SnapshotItem, snapshot_type: SnapshotType) -> list[str]:
    """Öğenin sanatçı kimlikleri. top_artists'te kolonda, diğerlerinde metadata'da."""
    if snapshot_type is SnapshotType.top_artists:
        return [item.provider_artist_id] if item.provider_artist_id else []
    raw = item.item_metadata.get("artist_provider_ids") or []
    return [str(value) for value in raw if value]


def build_profile(
    snapshots: Iterable[Snapshot],
    tags_by_artist: dict[str, list[Tag]],
    confidence_by_artist: dict[str, float],
) -> UserProfile:
    taste: dict[str, float] = {}
    affinity: dict[str, float] = {}
    known_tracks: set[str] = set()
    known_artists: set[str] = set()
    artist_vectors: dict[str, dict[str, float]] = {}

    for snapshot in snapshots:
        for item in snapshot.items:
            if item.provider_track_id:
                known_tracks.add(item.provider_track_id)

            for artist_id in _artist_ids(item, snapshot.snapshot_type):
                known_artists.add(artist_id)
                # En güçlü sinyal kazanıyor: sanatçı bir aralıkta kuyrukta, başka
                # aralıkta zirvede olabilir.
                affinity[artist_id] = max(affinity.get(artist_id, 0.0), item.weight)

                tags = tags_by_artist.get(artist_id)
                if not tags:
                    # Zenginleştirilmemiş sanatçı zevk vektörüne katkı veremez ama
                    # dinlenmiştir: affinity ve known_artists'te kalıyor.
                    continue
                confidence = confidence_by_artist.get(artist_id, 0.0)
                vector = artist_vectors.setdefault(artist_id, {})
                for tag in tags:
                    vector[tag.value] = max(vector.get(tag.value, 0.0), tag.weight)
                    taste[tag.value] = (
                        taste.get(tag.value, 0.0) + item.weight * tag.weight * confidence
                    )

    return UserProfile(
        taste_vector=normalize_vector(taste),
        artist_affinity=affinity,
        artist_tag_vectors=artist_vectors,
        known_track_ids=frozenset(known_tracks),
        known_artist_ids=frozenset(known_artists),
    )
