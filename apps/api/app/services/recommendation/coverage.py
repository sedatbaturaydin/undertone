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
from app.services.recommendation.config import scoring_config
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


def _quota_ok(
    candidate: ScoredTrack, playlist: list[ScoredTrack], victim: ScoredTrack, config: dict
) -> bool:
    """Takas sonrası sanatçı ve albüm kotaları hâlâ sağlanıyor mu (spec §22 madde 5)."""
    others = [item for item in playlist if item is not victim]
    artist_count = sum(
        1 for item in others if item.track.artist_id == candidate.track.artist_id
    )
    if artist_count >= int(config["max_tracks_per_artist"]):
        return False
    album = candidate.track.album_name
    if album is None:
        return True
    album_count = sum(
        1
        for item in others
        if item.track.album_name == album
        and item.track.artist_id == candidate.track.artist_id
    )
    return album_count < int(config["max_tracks_per_album"])


def apply_coverage_swaps(
    playlist: list[ScoredTrack], pool: list[ScoredTrack], intent: PromptIntent
) -> tuple[list[ScoredTrack], int]:
    """Eksik kalan niteliği artıran sınırlı takas geçişi (V2 spec §22).

    MMR sonrası, sıralama öncesi çalışır. Uzunluk korunur: her takas bir parça
    çıkarıp bir parça koyar. Kabul koşulları — (1) eksiklik eşiği aşıyor,
    (2) aday hedef etiketi kurbandan fazla taşıyor, (3) skor kaybı sınırın
    altında, (4) sanatçı/albüm kotaları takas sonrası da sağlanıyor.

    Determinizm: kurban (skor, id), aday (-hedef değer, -skor, id) ile seçilir.
    """
    config = scoring_config()
    coverage_config = config["coverage"]
    diversity_config = config["diversity"]
    max_swaps = int(coverage_config["max_swaps"])
    min_deficit = float(coverage_config["min_deficit"])
    max_drop = float(coverage_config["max_relevance_drop"])

    current = list(playlist)
    available = list(pool)
    swaps = 0

    while swaps < max_swaps:
        weakest = weakest_coverage(current, intent, min_deficit=min_deficit)
        if weakest is None:
            break
        # `tag` yeniden atanmayan yerel bağlayıcı: pyright lambda kapanışlarında
        # `weakest`'in None olabileceğini daraltamıyor (yeniden atanan döngü
        # değişkeni olduğu için); `tag: str` bu daraltmayı kapanışa taşıyor.
        tag: str = weakest

        # Kurban: hedef etiketi en az taşıyanlar arasından en düşük skorlu.
        victim = min(
            current,
            key=lambda item: (
                item.track.tags.get(tag, 0.0),
                item.score,
                item.track.provider_track_id,
            ),
        )
        # Aday: hedef etiketi en çok taşıyan, sonra en yüksek skorlu.
        candidates = [
            item
            for item in available
            if item.track.tags.get(tag, 0.0) > victim.track.tags.get(tag, 0.0)
            and victim.score - item.score <= max_drop
            and _quota_ok(item, current, victim, diversity_config)
        ]
        if not candidates:
            break
        winner = min(
            candidates,
            key=lambda item: (
                -item.track.tags.get(tag, 0.0),
                -item.score,
                item.track.provider_track_id,
            ),
        )

        current = [winner if item is victim else item for item in current]
        available.remove(winner)
        swaps += 1

    return current, swaps
