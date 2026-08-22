"""Spotify yanıtlarını nötr müzik modellerine çeviren fonksiyonlar.

`provider.py` (kullanıcı sinyalleri) ve `catalog.py` (katalog okuması) aynı track
şeklini alıyor. Kopyalanırsa ikisi ayrışır: 2B'de `recently_played`'in sadeleştirilmiş
nesnesinde `external_ids` gelmediğinin keşfi tek bir yerde ele alınmalı.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.music.models import ProviderArtist, ProviderTrack


def to_track(item: dict[str, Any]) -> ProviderTrack:
    artists = item.get("artists") or []
    album = item.get("album") or {}
    album_images = album.get("images") or []
    external_ids = item.get("external_ids") or {}
    return ProviderTrack(
        provider_id=item["id"],
        name=item["name"],
        artist_names=[a["name"] for a in artists],
        artist_provider_ids=[a["id"] for a in artists],
        album_name=album.get("name"),
        isrc=external_ids.get("isrc"),
        duration_ms=item.get("duration_ms"),
        popularity=item.get("popularity"),
        album_type=album.get("album_type"),
        release_date=album.get("release_date"),
        # Spotify görselleri en büyükten sıralıyor; satırda küçük gösterildiği
        # için en küçüğü alınıyor (`to_artist` ile aynı kural).
        album_image_url=album_images[-1]["url"] if album_images else None,
        explicit=bool(item.get("explicit", False)),
    )


def to_artist(item: dict[str, Any]) -> ProviderArtist:
    images = item.get("images") or []
    return ProviderArtist(
        provider_id=item["id"],
        name=item["name"],
        genres=item.get("genres") or [],
        popularity=item.get("popularity"),
        # Spotify görselleri en büyükten sıralıyor; listede avatar olarak
        # gösterileceği için en küçüğü alınıyor.
        image_url=images[-1]["url"] if images else None,
    )


def parse_played_at(raw: str) -> datetime:
    # Spotify 'Z' son ekiyle ISO 8601 döndürüyor; fromisoformat Python 3.11'den beri
    # bunu doğrudan çözüyor.
    return datetime.fromisoformat(raw)
