"""MMR (Maximal Marginal Relevance) seçimi ve sanatçı kotası.

Amaç: "en yüksek skorlu N parça" yerine "iyi ama birbirinin kopyası olmayan N parça".
Her adımda `λ * skor - (1-λ) * seçilenlere en yüksek benzerlik` maksimize edilir.

`max_tracks_per_artist` burada bir **seçim** kısıtı; `min_artist_gap` ise sıralama
kısıtı ve sequencing.py'de. İkisini karıştırmak yaygın hata: biri kümeyi, diğeri
diziyi kısıtlıyor.
"""

from __future__ import annotations

from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import ScoredTrack
from app.services.recommendation.vectors import cosine


def select_diverse(
    scored: list[ScoredTrack],
    playlist_length: int,
    *,
    mmr_lambda: float | None = None,
) -> tuple[list[ScoredTrack], dict[str, int]]:
    config = scoring_config()["diversity"]
    lambda_value = config["mmr_lambda"] if mmr_lambda is None else mmr_lambda
    max_per_artist = config["max_tracks_per_artist"]

    counts = {"artist_quota_skipped": 0}
    if not scored or playlist_length <= 0:
        return [], counts

    # Girdi zaten skorla sıralı geliyor (scoring.score_all); yine de kopyalıyoruz ki
    # çağıranın listesi değişmesin.
    remaining = list(scored)
    selected: list[ScoredTrack] = []
    per_artist: dict[str, int] = {}

    while remaining and len(selected) < playlist_length:
        best_index = -1
        best_value = float("-inf")

        for index, candidate in enumerate(remaining):
            if per_artist.get(candidate.track.artist_id, 0) >= max_per_artist:
                continue
            penalty = 0.0
            if selected:
                penalty = max(
                    cosine(candidate.track.tags, chosen.track.tags) for chosen in selected
                )
            value = lambda_value * candidate.score - (1.0 - lambda_value) * penalty
            # Kesin ">" : eşitlikte önce gelen kazanır ve girdi deterministik sıralı,
            # yani seçim de deterministik (TECH_STACK §5.8).
            if value > best_value:
                best_value = value
                best_index = index

        if best_index < 0:
            # Kalan her aday kotası dolu bir sanatçıya ait.
            break

        chosen = remaining.pop(best_index)
        selected.append(chosen)
        per_artist[chosen.track.artist_id] = per_artist.get(chosen.track.artist_id, 0) + 1

    counts["artist_quota_skipped"] = sum(
        1
        for candidate in remaining
        if per_artist.get(candidate.track.artist_id, 0) >= max_per_artist
    )
    return selected, counts
