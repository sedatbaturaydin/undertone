"""Playlist dizilimi: intensity eğrisi ve sanatçı aralığı.

Spotify `energy`/`tempo`/`valence` kapalı (MVP §8.3), o yüzden intensity tamamen
semantik: etiketlerin `intensity_map.v1.json`'daki karşılıklarının ağırlıklı ortalaması.
Harita ontology'nin 53 etiketinden 28'ini kapsıyor (ölçüldü 2026-08-08); kapsanmayan
etiket **atlanıyor**, sıfır sayılmıyor — sıfır saymak parçayı yapay olarak sakinleştirirdi.

`min_artist_gap` burada bir **sıralama** kısıtı; kümeyi kısıtlayan
`max_tracks_per_artist` diversity.py'de.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from app.schemas.intent import IntensityCurve, IntensityShape
from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import CandidateTrack, ScoredTrack

_MAP_FILE = "intensity_map.v1.json"


def _data_dir() -> Path:
    # parents: [0]=recommendation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def intensity_map() -> dict:
    return json.loads((_data_dir() / _MAP_FILE).read_text(encoding="utf-8"))


def track_intensity(track: CandidateTrack) -> float:
    """Etiketlerin haritalanmış intensity'lerinin ağırlıklı ortalaması.

    Haritada olmayan etiket atlanır. Hiçbiri haritada yoksa `default_intensity`.
    """
    data = intensity_map()
    mapping = data["intensity"]
    total_weight = 0.0
    total = 0.0
    for tag, weight in track.tags.items():
        value = mapping.get(tag)
        if value is None:
            continue
        total += value * weight
        total_weight += weight
    if total_weight == 0.0:
        return float(data["default_intensity"])
    return total / total_weight


def target_intensity(position: int, total: int, curve: IntensityCurve) -> float:
    """`position` (0 tabanlı) için hedeflenen intensity."""
    # total=1'de bölen sıfır olurdu; tek parçalı liste eğrinin başlangıcını alır.
    progress = 0.0 if total <= 1 else position / (total - 1)
    start, end = curve.start, curve.end

    if curve.shape is IntensityShape.flat:
        return start
    if curve.shape in (IntensityShape.gradual_rise, IntensityShape.gradual_fall):
        return start + (end - start) * progress
    if curve.shape is IntensityShape.peak_middle:
        peak = max(start, end)
        if progress <= 0.5:
            return start + (peak - start) * (progress / 0.5)
        return peak + (end - peak) * ((progress - 0.5) / 0.5)

    # wave: doğrusal tabanın üstüne bir tam sinüs dönemi.
    amplitude = scoring_config()["sequencing"]["wave_amplitude"]
    base = start + (end - start) * progress
    return min(1.0, max(0.0, base + amplitude * math.sin(2 * math.pi * progress)))


def sequence(
    selected: list[ScoredTrack], curve: IntensityCurve
) -> tuple[list[ScoredTrack], dict[str, int]]:
    """Kümeyi eğriye göre dizer. Parça DÜŞÜRMEZ: kısıt gevşetilir ve raporlanır."""
    counts = {"artist_gap_relaxed": 0}
    if not selected:
        return [], counts

    min_gap = int(scoring_config()["diversity"]["min_artist_gap"])
    remaining = list(selected)
    ordered: list[ScoredTrack] = []
    # artist_id -> son yerleştirildiği pozisyon
    last_position: dict[str, int] = {}

    for position in range(len(selected)):
        target = target_intensity(position, len(selected), curve)

        def distance(item: ScoredTrack, target: float = target) -> tuple[float, str]:
            # İkinci anahtar determinizm için (TECH_STACK §5.8).
            return abs(track_intensity(item.track) - target), item.track.provider_track_id

        # Hiç yerleştirilmemiş sanatçı her zaman uygun. Sentinel bir varsayılan
        # ("-min_gap - 1") yerine açık üyelik kontrolü: hem okunur hem tip güvenli.
        allowed = [
            item
            for item in remaining
            if item.track.artist_id not in last_position
            or position - last_position[item.track.artist_id] >= min_gap
        ]
        if allowed:
            chosen = min(allowed, key=distance)
        else:
            # Kısıtı karşılayan aday yok: gevşetiliyor. Parça düşürmek sıralama
            # kusurundan kötü olurdu.
            chosen = min(remaining, key=distance)
            counts["artist_gap_relaxed"] += 1

        remaining.remove(chosen)
        ordered.append(chosen)
        last_position[chosen.track.artist_id] = position

    return ordered, counts
