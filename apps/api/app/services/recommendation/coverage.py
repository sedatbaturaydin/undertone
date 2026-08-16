"""Playlist düzeyinde niyet kapsaması (V2 spec §21).

Saf: ağ yok, DB yok, deterministik. Tek tek yüksek skorlu parçalar bütün olarak
istenen hissiyatı vermeyebilir — MMR "birbirine benzemesin" der, kapsama "istenen
niteliklerin hepsi listede olsun" der. Bu modül ölçer; takas kararı swap.py'nin
değil `coverage.apply_coverage_swaps`'in işi (Task 2).

Sınır: agrega, parçaların SANATÇI düzeyi vektörlerinden hesaplanır (spec §7 kod
gerçeği notu) — track-level semantik veri gelene kadar ölçüm kabadır.
"""

from __future__ import annotations

import math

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
    # `if report else {}` çökme koruması: boş playlist/etiketsiz intent'te `report`
    # boş dict olur. Bu guard olmasa boş `report` yine de `intent.semantic_tags`
    # üzerinden TAM AĞIRLIKTA eksiklik üretirdi (her etiket 0'dan başlar sanılıp
    # weight-0=weight); `weakest_coverage` o zaman bir etiket döndürür ve takas
    # döngüsündeki `min(current, ...)` BOŞ listede ValueError fırlatır — motorun
    # asla-fırlatmaz sözleşmesini (spec §6) bozar.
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
    candidate: ScoredTrack,
    playlist: list[ScoredTrack],
    victim: ScoredTrack,
    config: dict,
    source_cap: int,
) -> bool:
    """Takas sonrası sanatçı/albüm kotaları VE kaynak tavanı hâlâ sağlanıyor mu
    (spec §22 madde 5: "diversity constraints", çoğul).

    Kaynak tavanı kontrolü MONOTONİK kurulur, sert bir yeniden-kısıtlama değil:
    bir takas, zaten tavanda/üstünde olan bir `source_type`'ın sayısını
    ARTIRAMAZ. Sert bir "tavanı asla aşma" kontrolü, Aşama 5'te `select_diverse`
    havuzun tek-kaynaklı olduğu köşe durumunda BİLİNÇLİ OLARAK gevşettiği tavanla
    (spec §20, plan kararı 3) çelişirdi — o gevşemeyi burada geri almak listeyi
    kısaltmadan bırakılan bir tasarım kararını bozar. Aynı kaynaktan takas nötrdür
    (sayıyı değiştirmez) ve "unknown" muaftır (Aşama 5 ile aynı istisna).
    """
    others = [item for item in playlist if item is not victim]
    artist_count = sum(
        1 for item in others if item.track.artist_id == candidate.track.artist_id
    )
    if artist_count >= int(config["max_tracks_per_artist"]):
        return False
    album = candidate.track.album_name
    if album is not None:
        album_count = sum(
            1
            for item in others
            if item.track.album_name == album
            and item.track.artist_id == candidate.track.artist_id
        )
        if album_count >= int(config["max_tracks_per_album"]):
            return False
    if (
        candidate.track.source_type != "unknown"
        and candidate.track.source_type != victim.track.source_type
    ):
        source_count = sum(
            1 for item in others if item.track.source_type == candidate.track.source_type
        )
        if source_count >= source_cap:
            return False
    return True


def apply_coverage_swaps(
    playlist: list[ScoredTrack], pool: list[ScoredTrack], intent: PromptIntent
) -> tuple[list[ScoredTrack], int]:
    """Eksik kalan niteliği artıran sınırlı takas geçişi (V2 spec §22).

    MMR sonrası, sıralama öncesi çalışır. Uzunluk korunur: her takas bir parça
    çıkarıp bir parça koyar. Kabul koşulları — (1) eksiklik eşiği aşıyor,
    (2) aday hedef etiketi kurbandan fazla taşıyor, (3) skor kaybı sınırın
    altında, (4) sanatçı/albüm/kaynak kotaları takas sonrası da sağlanıyor,
    (5) TOPLAM eksiklik (tüm istenen etiketler) takas sonrası artmıyor — hedef
    etiketi artıran aday başka bir istenen etiketi düşürebilir, spec §22
    "coverage'ı artıran track ara" der; tek etiket değil toplam ölçülür.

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
    # Uzunluk takas boyunca korunur (her takas 1 çıkar/1 koyar), yani mevcut
    # playlist uzunluğu = istenen uzunluk; tavan bunun üzerinden TEK SEFER hesaplanır.
    source_cap = max(1, math.ceil(len(playlist) * diversity_config["max_source_share"]))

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
        # Toplam eksiklik referansı: hedef etiketi artıran aday BAŞKA bir istenen
        # etiketi düşürebilir (tags sanatçı-düzeyinde tek vektör — spec §7 kod
        # gerçeği notu — yani bir etikette kazanç başka etikette kayıp demek
        # olabilir). Spec §22 "coverage'ı artıran track ara" der; kabul ölçütü
        # bu yüzden TEK etiket değil TOPLAM eksikliktir.
        total_deficit_before = sum(coverage_deficits(current, intent).values())

        # Aday: hedef etiketi en çok taşıyan, sonra en yüksek skorlu.
        candidates = [
            item
            for item in available
            if item.track.tags.get(tag, 0.0) > victim.track.tags.get(tag, 0.0)
            and victim.score - item.score <= max_drop
            and _quota_ok(item, current, victim, diversity_config, source_cap)
            and sum(
                coverage_deficits(
                    [item if slot is victim else slot for slot in current], intent
                ).values()
            ) <= total_deficit_before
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
        # Eşitlikle kaldırıyor ama kopya olamaz: aday toplama provider_track_id'ye
        # göre dedup edilmiş, yani bu her zaman TAM istenen öğeyi kaldırır.
        available.remove(winner)
        swaps += 1

    return current, swaps
