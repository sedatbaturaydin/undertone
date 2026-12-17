"""Discovery-güdümlü aday bütçesi (V2 spec §9, Aşama 3).

Saf: ağ yok, DB yok, tam-sayı aritmetiği — `collect` tahsisle çağrılır, hesabı
burada yapılır ki politika ağsız test edilebilsin. Discovery artık yalnızca
ranking sinyali değil (spec §2.5): havuzun kompozisyonunu bu modül belirler.

Oranlar çağrı kesri olarak uygulanır (spec §9 birim düzeltmesinin bilinçli
yaklaşıklaması — verimler yakın: katalog ~8.75, arama 10 parça/çağrı).
"""

from __future__ import annotations

from enum import StrEnum


class CandidateSource(StrEnum):
    """Aday kaynak etiketi (V2 spec §8'in kurulabilir çekirdeği).

    Spec'ten sapmalar plan kararı 1'de: USER_SAVED_NEIGHBOR yerine user_saved,
    DISCOVERY_ARTIST/GENRE_NEIGHBOR ertelendi (veri kaynağı yok / süzgeçte örtük).
    """

    user_artist_deep_cut = "user_artist_deep_cut"
    user_saved = "user_saved"
    reference_artist = "reference_artist"
    reference_neighbor = "reference_neighbor"
    taste_neighbor = "taste_neighbor"
    wildcard = "wildcard"


def _interpolated_fractions(
    discovery_ratio: float, anchors: dict[str, dict[str, float]]
) -> dict[str, float]:
    """Anchor tabloları arasında parçalı-doğrusal karışım; uçlarda kıskaçlanır."""
    points = sorted((float(key), value) for key, value in anchors.items())
    clamped = max(points[0][0], min(discovery_ratio, points[-1][0]))
    for (d0, f0), (d1, f1) in zip(points, points[1:], strict=False):
        if d0 <= clamped <= d1:
            t = 0.0 if d1 == d0 else (clamped - d0) / (d1 - d0)
            return {key: f0[key] + t * (f1[key] - f0[key]) for key in f0}
    return dict(points[-1][1])


def source_budget(
    discovery_ratio: float, *, reference_count: int, config: dict
) -> dict[str, int]:
    """Kaynak başına çağrı tahsisi. Toplam DAİMA max_spotify_calls.

    Sıra: saved sabiti ve referans rezervi (spec §10 garanti) önce düşülür;
    kalan, anchor kesirleriyle deep_cut/komşu/wildcard'a bölünür. deep_cut tam
    sanatçıya yuvarlanır (sanatçı başına 1 albüm listesi + albums_per_artist
    parça çağrısı); artıklar komşuya akar — arama çağrısı en bölünebilir birim.
    """
    # Savunma: çağıran hatasıyla gelen negatif sayı tahsisi negatife düşürmesin.
    reference_count = max(0, reference_count)
    total = int(config["max_spotify_calls"])
    per_artist = 1 + int(config["albums_per_artist"])
    saved = min(int(config["saved_call_share"]), total)
    reference_artist = min(reference_count, int(config["reference_artist_max"])) * per_artist
    reference_artist = min(reference_artist, total - saved)
    remaining = total - saved - reference_artist

    fractions = _interpolated_fractions(discovery_ratio, config["budget_anchors"])
    max_deep_artists = min(remaining // per_artist, int(config["max_artists"]))
    deep_artists = min(int(remaining * fractions["deep_cut"]) // per_artist, max_deep_artists)
    deep_cut = deep_artists * per_artist
    wildcard = min(int(remaining * fractions["wildcard"] + 0.5), remaining - deep_cut)
    neighbor = remaining - deep_cut - wildcard

    if reference_count > 0:
        reference_neighbor = neighbor // 2
        taste_neighbor = neighbor - reference_neighbor
    else:
        reference_neighbor = 0
        taste_neighbor = neighbor

    return {
        "saved": saved,
        "reference_artist": reference_artist,
        "deep_cut": deep_cut,
        "reference_neighbor": reference_neighbor,
        "taste_neighbor": taste_neighbor,
        "wildcard": wildcard,
    }
