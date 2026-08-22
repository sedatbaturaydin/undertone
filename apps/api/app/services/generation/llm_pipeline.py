"""LLM playlist montajı: üret -> çöz -> playlist öğesi.

Skorlama yok, MMR yok, kota yok. Sıra LLM'in verdiği sıradır (spec §3.4).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

from app.schemas.generation import PlaylistItem
from app.services.catalog.models import TrackRef
from app.services.catalog.protocols import TrackResolving
from app.services.generation.llm_playlist import OVER_REQUEST, TARGET_LENGTH
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.protocols import PlaylistGenerator
from app.services.music.models import ProviderTrack

logger = logging.getLogger(__name__)


class TrackLookup(Protocol):
    """`CatalogProvider`'ın bu modülün kullandığı yüzeyi: yalnızca `get_tracks`.

    Protocol olarak duruyor ki test sahte bir sağlayıcı `search_tracks` olmadan
    verebilsin; `CatalogReader` (candidates.py) ile aynı gerekçe.
    """

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]: ...


@dataclass(frozen=True)
class LlmPipelineResult:
    playlist_items: list[PlaylistItem]
    metadata: dict[str, object]


async def run_llm_pipeline(
    generator: PlaylistGenerator,
    resolver: TrackResolving,
    catalog: TrackLookup,
    *,
    prompt: str,
    profile: TasteProfile,
    target: int = TARGET_LENGTH,
    over_request: int = OVER_REQUEST,
) -> LlmPipelineResult:
    suggested = await generator.generate(prompt, profile, count=over_request)

    refs = [TrackRef(track_name=t.title, artist_name=t.artist) for t in suggested]
    resolutions = await resolver.resolve(refs)

    # Sıra korunuyor: `resolve` girdi sırasını koruyor ve sıralama LLM'e ait.
    # Tekilleştirme burada, çözümleme SONRASI yapılıyor: Task 5'in (ad, sanatçı)
    # tekilleştirmesi bu vakayı kapatmaz — iki farklı öneri (ör. "Bobby" ve
    # "Bobby - Live") ad araması yoluyla aynı `provider_track_id`'ye düşebilir.
    selected_ids: list[str] = []
    seen_ids: set[str] = set()
    for resolution in resolutions:
        if resolution.provider_track_id is None:
            continue
        if resolution.provider_track_id in seen_ids:
            continue
        seen_ids.add(resolution.provider_track_id)
        selected_ids.append(resolution.provider_track_id)
        if len(selected_ids) >= target:
            break

    # Tek toplu çağrı. `Resolution` yalnızca kimlik taşıyor; kapak, süre ve albüm
    # adı buradan geliyor.
    found = await catalog.get_tracks(selected_ids) if selected_ids else {}

    items: list[PlaylistItem] = []
    for provider_track_id in selected_ids:
        track = found.get(provider_track_id)
        if track is None:
            # `get_tracks` eksik anahtar döndürebilir: parça kaldırılmış olabilir.
            continue
        items.append(
            PlaylistItem(
                position=len(items) + 1,
                # Sağlayıcı doğrusu esas: LLM adı yanlış yazmış olabilir.
                track_name=track.name,
                artist_name=track.artist_names[0] if track.artist_names else "",
                album_name=track.album_name,
                provider_track_id=provider_track_id,
                duration_ms=track.duration_ms,
                album_image_url=track.album_image_url,
                # Bu yolda skor ve gerekçe yok; uydurma değer yazılmıyor.
                relevance_score=None,
                explanation=None,
            )
        )

    familiar = sum(1 for i in items if i.provider_track_id in profile.known_track_ids)
    metadata: dict[str, object] = {
        "istenen": over_request,
        "donen": len(suggested),
        "cozulen": len(items),
        "kisa_kaldi": max(0, target - len(items)),
        "tanidik": familiar,
        "tanidik_orani": round(familiar / len(items), 3) if items else 0.0,
    }
    return LlmPipelineResult(playlist_items=items, metadata=metadata)
