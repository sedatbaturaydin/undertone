"""LLM playlist montajı: üret -> çöz -> playlist öğesi.

Skorlama yok, MMR yok, kota yok. Sıra LLM'in verdiği sıradır (spec §3.4).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Protocol

from app.schemas.generation import PlaylistItem
from app.services.catalog.models import TrackRef
from app.services.catalog.protocols import TrackResolving
from app.services.generation.familiarity import is_known_artist, is_known_track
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


def build_playlist_items(tracks: list[ProviderTrack]) -> list[PlaylistItem]:
    """Sağlayıcı parçalarını playlist satırlarına çevirir. V1 ve V2 hatları paylaşıyor.

    Sağlayıcı doğrusu esas: ad/sanatçı/albüm/kapak katalogtan yazılıyor, LLM'in
    yazdığı metin listeye geçmiyor (V1 spec §27.7). Skor ve gerekçe alanları boş
    kalıyor — bu yolda ikisi de yok, uydurma değer yazılmıyor.
    """
    return [
        PlaylistItem(
            position=index,
            track_name=track.name,
            artist_name=track.artist_names[0] if track.artist_names else "",
            album_name=track.album_name,
            provider_track_id=track.provider_id,
            duration_ms=track.duration_ms,
            album_image_url=track.album_image_url,
            relevance_score=None,
            explanation=None,
        )
        for index, track in enumerate(tracks, start=1)
    ]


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
    # Üç katmanın süresi ayrı ölçülüyor (V2 spec §3): toplam süre hangi katmanın
    # dar olduğunu söylemiyor ve V1'in gecikme tahmini (~12 sn LLM + ~2-3 sn
    # çözümleme) hiç doğrulanmadı.
    started = time.monotonic()
    suggested = await generator.generate(prompt, profile, count=over_request)
    uretim_ms = int((time.monotonic() - started) * 1000)

    refs = [TrackRef(track_name=t.title, artist_name=t.artist) for t in suggested]
    started = time.monotonic()
    resolutions = await resolver.resolve(refs)
    cozumleme_ms = int((time.monotonic() - started) * 1000)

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
    started = time.monotonic()
    found = await catalog.get_tracks(selected_ids) if selected_ids else {}
    katalog_ms = int((time.monotonic() - started) * 1000)

    # Tanıdıklık `PlaylistItem` üzerinden ölçülemez: ISRC ve sanatçı kimlikleri
    # orada taşınmıyor, ölçüm ise üçüne birden bakıyor (V2 spec §5).
    chosen: list[ProviderTrack] = [
        # `get_tracks` eksik anahtar döndürebilir: parça kaldırılmış olabilir.
        track
        for track in (found.get(pid) for pid in selected_ids)
        if track is not None
    ]
    items = build_playlist_items(chosen)

    familiar = sum(1 for t in chosen if is_known_track(t, profile.known))
    # Tanıdık SANATÇI ayrı ölçülüyor: bilinen sanatçının bilinmeyen şarkısı keşif
    # değil komşuluk, ve iki oran ayrışmazsa "hangi tür keşif" sorusu sorulamaz
    # (V2 spec §5, hedefler §18).
    familiar_artist = sum(1 for t in chosen if is_known_artist(t, profile.known))

    # Çeşitlilik tabanı (V2 spec §13): Faz 2'nin sanatçı/albüm kotaları bu
    # sayıların bugünkü hâline göre kalibre edilecek. `album_name` None gelebilir
    # (`albums/{id}/tracks` sadeleştirilmiş nesne döndürüyor); o satır sayılmaz.
    tekil_sanatci = len({i.artist_name.casefold() for i in items if i.artist_name})
    tekil_album = len({i.album_name.casefold() for i in items if i.album_name})

    metadata: dict[str, object] = {
        "istenen": over_request,
        "donen": len(suggested),
        "cozulen": len(items),
        "kisa_kaldi": max(0, target - len(items)),
        "tanidik": familiar,
        "tanidik_orani": round(familiar / len(items), 3) if items else 0.0,
        "tanidik_sanatci": familiar_artist,
        "tanidik_sanatci_orani": (
            round(familiar_artist / len(items), 3) if items else 0.0
        ),
        "tekil_sanatci": tekil_sanatci,
        "tekil_album": tekil_album,
        "uretim_ms": uretim_ms,
        "cozumleme_ms": cozumleme_ms,
        "katalog_ms": katalog_ms,
    }
    return LlmPipelineResult(playlist_items=items, metadata=metadata)
