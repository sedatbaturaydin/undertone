"""Öneri motorunun giriş noktası (TECH_STACK §5.3).

Beş adım: filtrele+puanla → çeşitlendir → kapsama takası → dizi → raporla. Her
adım ayrı modülde; burası yalnızca sırayı ve `metadata`'yı kuruyor.

İSTİSNA FIRLATMAZ: her sınır durumu bir sonuç ve sebep kodu döndürür (spec §6).
Üretim akışı motor yüzünden düşmemeli (MVP §8.10).
"""

from __future__ import annotations

from app.services.recommendation.coverage import apply_coverage_swaps, coverage_deficits
from app.services.recommendation.diversity import select_diverse
from app.services.recommendation.models import RecommendationRequest, RecommendationResult
from app.services.recommendation.scoring import score_all
from app.services.recommendation.sequencing import sequence


def generate_playlist(request: RecommendationRequest) -> RecommendationResult:
    metadata: dict[str, object] = {"candidate_count": len(request.candidates)}

    if not request.candidates:
        metadata["reason"] = "no_candidates"
        return RecommendationResult(tracks=[], metadata=metadata)

    scored, filtered = score_all(
        request.candidates,
        request.user_profile,
        request.prompt_intent,
        request.reference_vector or None,
    )
    metadata["filtered"] = filtered

    if not scored:
        metadata["reason"] = "all_filtered"
        return RecommendationResult(tracks=[], metadata=metadata)

    selected, diversity_counts = select_diverse(scored, request.playlist_length)
    metadata.update(diversity_counts)

    # Playlist-level kapsama (V2 spec §21-22): MMR "birbirine benzemesin" der ama
    # istenen niteliklerden biri listede hiç temsil edilmeyebilir. Havuz = seçilmeyen
    # skorlu adaylar; takas sıralama ÖNCESİ, çünkü sıralama nihai listeyi varsayar.
    chosen_ids = {item.track.provider_track_id for item in selected}
    swap_pool = [item for item in scored if item.track.provider_track_id not in chosen_ids]
    # Sayaç (coverage_swaps) tek başına takasın işe yarayıp yaramadığını söylemiyor:
    # "0 eksiklik zaten iyiydi" ile "havuz tükendi, eksiklik hâlâ açık" ayırt
    # edilemez. Toplam eksiklik farkı (öncesi - sonrası) etkinin gerçek ölçüsüdür
    # (V2 spec §28 gözlemlenebilirlik / §29-6.4).
    deficit_before = round(
        sum(coverage_deficits(selected, request.prompt_intent).values()), 4
    )
    selected, coverage_swaps = apply_coverage_swaps(selected, swap_pool, request.prompt_intent)
    deficit_after = round(
        sum(coverage_deficits(selected, request.prompt_intent).values()), 4
    )
    metadata["coverage_swaps"] = coverage_swaps
    metadata["coverage_deficit_before"] = deficit_before
    metadata["coverage_deficit_after"] = deficit_after

    ordered, sequencing_counts = sequence(selected, request.prompt_intent.intensity_curve)
    metadata.update(sequencing_counts)

    if len(ordered) < request.playlist_length:
        # Sessizce kısa liste döndürmek, çağıranın "neden 3 parça geldi?" sorusunu
        # cevapsız bırakırdı.
        metadata["short_by"] = request.playlist_length - len(ordered)

    confidences = [item.track.tag_confidence for item in ordered]
    metadata["average_confidence"] = sum(confidences) / len(confidences) if confidences else 0.0

    return RecommendationResult(tracks=ordered, metadata=metadata)
