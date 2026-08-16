"""Playlist düzeyinde niyet kapsaması (V2 spec §21).

Saf: ağ yok, DB yok, deterministik. Tek tek yüksek skorlu parçalar bütün olarak
istenen hissiyatı vermeyebilir — MMR "birbirine benzemesin" der, kapsama "istenen
niteliklerin hepsi listede olsun" der. Bu modül ölçer; takas kararı swap.py'nin
değil `coverage.apply_coverage_swaps`'in işi (Task 2).

Sınır: agrega, parçaların SANATÇI düzeyi vektörlerinden hesaplanır (spec §7 kod
gerçeği notu) — track-level semantik veri gelene kadar ölçüm kabadır.
"""

from __future__ import annotations

from app.schemas.intent import PromptIntent
from app.services.recommendation.models import ScoredTrack


def coverage_report(playlist: list[ScoredTrack], intent: PromptIntent) -> dict[str, float]:
    """İstenen her etiketin listedeki ortalama değeri. İstenmeyen etiket raporda yok."""
    if not playlist or not intent.semantic_tags:
        return {}
    size = len(playlist)
    return {
        tag: sum(item.track.tags.get(tag, 0.0) for item in playlist) / size
        for tag in intent.semantic_tags
    }


def coverage_deficits(playlist: list[ScoredTrack], intent: PromptIntent) -> dict[str, float]:
    """İstenen ağırlık ile agrega arasındaki eksiklik; fazlalık 0'a kırpılır."""
    report = coverage_report(playlist, intent)
    return {
        tag: max(0.0, weight - report.get(tag, 0.0))
        for tag, weight in intent.semantic_tags.items()
    } if report else {}


def weakest_coverage(
    playlist: list[ScoredTrack], intent: PromptIntent, *, min_deficit: float
) -> str | None:
    """En büyük eksikli etiket; eşiğin altındaysa None (gürültü için liste bozulmaz).

    Beraberlikte etiket adı kazanır: determinizm zorunlu (TECH_STACK §5.8).
    """
    deficits = coverage_deficits(playlist, intent)
    if not deficits:
        return None
    tag, deficit = min(deficits.items(), key=lambda kv: (-kv[1], kv[0]))
    return tag if deficit >= min_deficit else None
