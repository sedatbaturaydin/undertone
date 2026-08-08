"""Seyrek etiket vektörleri üzerinde kosinüs ve normalizasyon.

NumPy kullanılmıyor (kullanıcı kararı, 2026-08-08): vektörler en fazla 53 boyutlu ve
seyrek; dict üzerinde kesişim almak hem daha hızlı hem bağımlılıksız.

Sıfır ve ayrık vektörler 0 döner, hata değil: etiketsiz parça motorda sık görülen bir
durum ve üç ayrı çağıranın (taste, prompt, MMR) aynı kontrolü tekrarlaması gerekmesin.
"""

from __future__ import annotations

import math


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    # Küçük olan üzerinden dönmek kesişimi ucuzlatıyor.
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    dot = sum(weight * large.get(key, 0.0) for key, weight in small.items())
    if dot == 0.0:
        return 0.0
    norm_a = math.sqrt(sum(w * w for w in a.values()))
    norm_b = math.sqrt(sum(w * w for w in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def normalize_vector(vector: dict[str, float]) -> dict[str, float]:
    """En büyük değeri 1'e çeker. Boş ya da tümü sıfır vektör olduğu gibi döner."""
    if not vector:
        return {}
    largest = max(vector.values())
    if largest <= 0:
        return dict(vector)
    return {key: value / largest for key, value in vector.items()}
