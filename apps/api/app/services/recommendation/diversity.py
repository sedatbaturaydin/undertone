"""MMR (Maximal Marginal Relevance) seçimi, sanatçı kotası ve albüm kotası.

Amaç: "en yüksek skorlu N parça" yerine "iyi ama birbirinin kopyası olmayan N parça".
Her adımda `λ * skor - (1-λ) * seçilenlere en yüksek fazlalık` maksimize edilir.

`max_tracks_per_artist` burada bir **seçim** kısıtı; `min_artist_gap` ise sıralama
kısıtı ve sequencing.py'de. İkisini karıştırmak yaygın hata: biri kümeyi, diğeri
diziyi kısıtlıyor. Ayrıca albüm başına 1 parça — kimlik (artist_id, album_name),
album_name=None kota-muaf (kimlik kanıtlanamaz).
"""

from __future__ import annotations

from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import ScoredTrack
from app.services.recommendation.vectors import cosine


def _redundancy(
    candidate: ScoredTrack, selected: list[ScoredTrack], weights: dict
) -> float:
    """Kompozit fazlalık (V2 spec §19): etiket benzerliği + aynı-sanatçı terimi.

    Salt kosinüs, aynı sanatçının farklı hissiyattaki parçasını 'çeşitli' sayıyordu;
    same_artist terimi sanatçı tekrarını sert kotadan önce yumuşakça caydırır.
    cluster/era terimleri veri yokluğundan ertelendi (spec §19 kod gerçeği notu).
    """
    if not selected:
        return 0.0
    return max(
        weights["semantic"] * cosine(candidate.track.tags, chosen.track.tags)
        + weights["same_artist"]
        * (1.0 if candidate.track.artist_id == chosen.track.artist_id else 0.0)
        for chosen in selected
    )


def select_diverse(
    scored: list[ScoredTrack],
    playlist_length: int,
    *,
    mmr_lambda: float | None = None,
) -> tuple[list[ScoredTrack], dict[str, int]]:
    config = scoring_config()["diversity"]
    lambda_value = config["mmr_lambda"] if mmr_lambda is None else mmr_lambda
    max_per_artist = config["max_tracks_per_artist"]
    max_per_album = int(config.get("max_tracks_per_album", 1))
    redundancy_weights = config["redundancy"]

    counts = {"artist_quota_skipped": 0, "album_quota_skipped": 0}
    if not scored or playlist_length <= 0:
        return [], counts

    # MMR skor-KESİLMİŞ havuzda çalışır (literatürdeki standart kullanım): çeşitlilik
    # primi "seçilenlere benzemeyen" her adayı ödüllendirir ve düşük skorlu alakasız
    # aday (etiketsiz: herkese benzerlik 0) bu primle listeye doluyordu — canlı bulgu
    # 2026-08-15. İlk pool_factor×N adayla sınırlamak primi "iyi adaylar arasında
    # çeşitlilik" işine geri döndürür. Girdi zaten skorla sıralı (scoring.score_all).
    pool_factor = int(config.get("mmr_pool_factor", 2))
    pool_size = playlist_length * pool_factor
    remaining = list(scored[:pool_size])

    # Kesme + sanatçı kotası köşe durumu: skorlar yataysa havuz az sayıda sanatçıya
    # yığılıp N parçayı karşılayamayabilir. Havuz, kota altındaki KAPASİTE
    # (sanatçı başına en fazla max_per_artist sayılarak) N'e ulaşana dek skor
    # sırasında genişletilir — kesmenin amacı dipteki alakasız adayı dışarıda
    # tutmak, listeyi kısaltmak değil.
    pool_counts: dict[str, int] = {}
    capacity = 0
    for item in remaining:
        count = pool_counts.get(item.track.artist_id, 0)
        if count < max_per_artist:
            capacity += 1
        pool_counts[item.track.artist_id] = count + 1
    index = pool_size
    while capacity < playlist_length and index < len(scored):
        candidate = scored[index]
        remaining.append(candidate)
        count = pool_counts.get(candidate.track.artist_id, 0)
        if count < max_per_artist:
            capacity += 1
        pool_counts[candidate.track.artist_id] = count + 1
        index += 1
    selected: list[ScoredTrack] = []
    per_artist: dict[str, int] = {}
    per_album: dict[tuple[str, str], int] = {}

    while remaining and len(selected) < playlist_length:
        best_index = -1
        best_value = float("-inf")

        for index, candidate in enumerate(remaining):
            if per_artist.get(candidate.track.artist_id, 0) >= max_per_artist:
                continue
            album = candidate.track.album_name
            if album is not None and per_album.get(
                (candidate.track.artist_id, album), 0
            ) >= max_per_album:
                continue
            penalty = _redundancy(candidate, selected, redundancy_weights)
            value = lambda_value * candidate.score - (1.0 - lambda_value) * penalty
            # Kesin ">" : eşitlikte önce gelen kazanır ve girdi deterministik sıralı,
            # yani seçim de deterministik (TECH_STACK §5.8).
            if value > best_value:
                best_value = value
                best_index = index

        if best_index < 0:
            # Kalan her aday kotası dolu bir sanatçıya veya albüme ait.
            break

        chosen = remaining.pop(best_index)
        selected.append(chosen)
        per_artist[chosen.track.artist_id] = per_artist.get(chosen.track.artist_id, 0) + 1
        if chosen.track.album_name is not None:
            key = (chosen.track.artist_id, chosen.track.album_name)
            per_album[key] = per_album.get(key, 0) + 1

    counts["artist_quota_skipped"] = sum(
        1
        for candidate in remaining
        if per_artist.get(candidate.track.artist_id, 0) >= max_per_artist
    )
    counts["album_quota_skipped"] = sum(
        1
        for candidate in remaining
        if candidate.track.album_name is not None
        and per_album.get((candidate.track.artist_id, candidate.track.album_name), 0)
        >= max_per_album
    )
    return selected, counts
