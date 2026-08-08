"""Parça düzeyi semantik: sanatçı vektörünü sürüm sinyalleriyle düzeltir.

**4A'nın bilinen zaafının telafisi.** 2C yalnızca sanatçı düzeyinde zenginleştirme
yapıyor, yani aynı sanatçının akustik ve canlı kaydı aynı vektörü taşıyordu
(`models.py` docstring'i). Sürüm sinyalleri bu ayrımı Spotify'ın zaten verdiği
veriden (parça adı, albüm adı) ek ağ maliyeti olmadan kuruyor.

Saf: ağ yok, DB yok, deterministik. Deltalar kodda değil
`packages/domain-data/track_modifiers.v1.json`'da — Faz 6 kalibrasyonu onlara dokunacak.

**Yeni ontoloji boyutu tanımlamıyor**: deltalar yalnızca `music_ontology.v2.json`'daki
mevcut 53 etikete dokunuyor.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.services.recommendation.vectors import normalize_vector

_MODIFIERS_FILE = "track_modifiers.v1.json"


def _data_dir() -> Path:
    # parents: [0]=recommendation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def _config() -> dict:
    return json.loads((_data_dir() / _MODIFIERS_FILE).read_text(encoding="utf-8"))


def apply_version_modifiers(tags: dict[str, float], signals: frozenset[str]) -> dict[str, float]:
    """Sanatçı vektörünün sürüm sinyalleriyle düzeltilmiş kopyasını döndürür.

    Girdi değiştirilmez. Deltalar toplanır, sonra [0,1]'e kırpılır, sıfıra inen
    etiketler düşürülür ve sonuç yeniden normalize edilir. Deltalar önce toplanıp
    sonra tek seferde kırpıldığı için sinyal uygulama sırası sonucu etkilemez.

    **Etiketsiz vektör etiketsiz kalır.** Düzelticiler var olan bir vektörü düzeltir;
    ad sezgisinden yoktan vektör üretmek, zenginleştirilmemiş bir sanatçıya sahte
    semantik atfetmek olurdu.
    """
    if not tags or not signals:
        return dict(tags)

    table = _config()["modifiers"]

    # Deltalar önce toplanıyor, kırpma en sonda bir kez: ara kırpma sonucu sinyal
    # uygulama sırasına duyarlı yapardı (acoustic+live aynı etikete ters yönde
    # dokunuyor) ve `frozenset` sırası dışarıdan kontrol edilemediği için bu
    # test edilemez bir belirsizlik olurdu.
    deltas: dict[str, float] = {}
    for signal in signals:
        for tag, delta in table.get(signal, {}).items():
            deltas[tag] = deltas.get(tag, 0.0) + delta

    result = dict(tags)
    for tag, delta in deltas.items():
        result[tag] = max(0.0, min(1.0, result.get(tag, 0.0) + delta))

    return normalize_vector({tag: value for tag, value in result.items() if value > 0.0})


def confidence_penalty(signals: frozenset[str]) -> float:
    """Sürüm düzelticisi uygulandıysa güven cezası, uygulanmadıysa 1.0.

    Sinyalleri kontrol eder, etiketleri görmez. Etiketsiz bir sanatçıda vektör
    değişmese de sinyal tablodan bulunursa ceza yine döner: zararsız olmasının
    sebebi çağıranın etiket ve güven sözlüklerini aynı join'den alması — etiket
    yoksa confidence de 0 (0 × 0.85 = 0). Bu varsayım bozulursa etiketsiz
    sanatçılar haksız yere cezalandırılır.

    Tabloda karşılığı olmayan sinyal vektörü değiştirmez, dolayısıyla ceza
    üretmez.
    """
    config = _config()
    if any(signal in config["modifiers"] for signal in signals):
        return float(config["confidence_penalty"])
    return 1.0
