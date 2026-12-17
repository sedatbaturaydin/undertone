"""Dört skor bileşeni (V2 spec §12): prompt_fit, taste_fit, reference_fit, novelty_fit.

Her bileşen ayrı fonksiyon: izole test edilebilsin ve Faz 6 kalibrasyonunda hangisinin
kaydığı görülebilsin. Hepsi [0,1] üretir.

`artist_affinity` ve `recency_relevance` YOK (Aşama 2): canlı A/B (2026-08-15) pasif
sinyallerin listeyi profil çekirdeğine kilitlediğini gösterdi (17/25). Affinity aday
üretiminde yaşamaya devam ediyor (candidates._top_artist_ids); recency ileride current
taste kavramına taşınacak (spec §6). `popularity_fit` de YOK: Spotify `popularity`
alanını kaldırdı (canlı ölçüm 2026-08-08), veri kaynağı yok.
"""

from __future__ import annotations

from app.schemas.intent import PromptIntent
from app.services.catalog.matching import normalize
from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import CandidateTrack, ScoredTrack, UserProfile
from app.services.recommendation.vectors import cosine


def _reason(
    track: CandidateTrack, excluded_names: set[str], excluded_genres: set[str]
) -> str | None:
    """Hazır kümelerle çalışan iç sürüm: `score_all` döngüde her aday için kümeleri
    yeniden kurmasın."""
    if excluded_names and normalize(track.artist_name) in excluded_names:
        return "excluded_artist"
    if excluded_genres and excluded_genres & set(track.tags):
        return "excluded_genre"
    return None


def filter_reason(track: CandidateTrack, intent: PromptIntent) -> str | None:
    """Sert filtreler puanlamadan ÖNCE uygulanır: kullanıcı "bunu istemiyorum" dediyse
    parça listeye hiç girmemeli, düşük skorla girmemeli.

    `None` = geçti. Sebep döndürmesi kasıtlı: `score_all` hangi filtrenin kaç aday
    elediğini raporluyor ve iki yerde ayrı mantık tutmak ikisinin ayrışması demekti.
    """
    return _reason(
        track,
        {normalize(name) for name in intent.excluded_artists},
        set(intent.excluded_genres),
    )


def taste_fit(track: CandidateTrack, profile: UserProfile) -> float:
    config = scoring_config()["taste"]
    tag_part = cosine(profile.taste_vector, track.tags)

    # Eski "bilinen sanatçıda nearest=0" koruması affinity bileşeniyle çift sayımı
    # önlemek içindi (DESIGN_NOTES §1.1). Affinity skordan çıkınca (Aşama 2) koruma,
    # bilinen sanatçıyı cezalandıran gizli önyargıya dönüşüyordu — kalktı. Kendini
    # atlama duruyor: sanatçı kendi vektörüyle eşleşip beleş 1.0 alamaz.
    nearest = 0.0
    for artist_id, vector in profile.artist_tag_vectors.items():
        if artist_id == track.artist_id:
            continue
        nearest = max(nearest, cosine(vector, track.tags))

    return config["tag_cosine_weight"] * tag_part + config["nearest_artist_weight"] * nearest


def prompt_fit(track: CandidateTrack, intent: PromptIntent) -> float:
    """Pozitif eşleşme eksi soft-negatif ceza (V2 spec §4.3), [0,1]'e kırpılır."""
    config = scoring_config()
    neutral = config["metadata"]["neutral_prompt_similarity"]
    if not track.tags:
        # Etiketsiz parça: nötr, sıfır değil (DESIGN_NOTES §1.7). Negatif de
        # uygulanmaz — parçanın negatif taşıdığı kanıtlanamaz.
        return neutral

    if intent.semantic_tags or intent.preferred_genres:
        wanted = dict(intent.semantic_tags)
        genre_weight = config["prompt"]["preferred_genre_weight"]
        for genre in intent.preferred_genres:
            # Faz 3 bu alanı çıkarıyor; tüketilmezse ölü kalırdı.
            wanted[genre] = max(wanted.get(genre, 0.0), genre_weight)
        positive = cosine(wanted, track.tags)
    else:
        # Pozitifsiz istek (fallback ya da yalnızca "X olmasın"): taban nötr.
        positive = neutral

    if not intent.negative_semantics:
        return positive
    # Kosinüs ölçekten bağımsız: {"dramatic": 0.3} ile {"dramatic": 1.0} aynı benzerliği
    # verir. Spec §4.3'ün negative_strength'i bu yüzden ayrıca çarpılıyor — kullanıcının
    # "çok da olmasın" (0.3) ile "kesinlikle olmasın" (1.0) arasındaki farkı taşır.
    # Config çarpanı kalibrasyon düğmesi olarak ayrı durur.
    strength = max(intent.negative_semantics.values())
    multiplier = config["prompt"]["negative_semantic_multiplier"]
    negative = cosine(intent.negative_semantics, track.tags)
    return max(0.0, positive - multiplier * strength * negative)


def novelty_fit(track: CandidateTrack, profile: UserProfile, intent: PromptIntent) -> float:
    """Kaynak-farkındalıklı yenilik merdiveni (V2 spec §16'nın kurulabilir hali).

    Sıra önemli: bilinen parça/sanatçı kaynaktan önce konuşur — kullanıcının zaten
    dinlediği şey hangi kaynaktan gelirse gelsin yeni değildir. Sonrası aday
    kaynağının işi: komşular 0.55, wildcard 0.9. Etiketlenmemiş kaynak ("unknown",
    eski yol/test kurulumları) 1.0'a düşer — Aşama 3 öncesi "ikisi de yeni"
    davranışının aynısı, eski kurulum sessizce farklı skorlanmaz.
    """
    config = scoring_config()["novelty"]
    if track.provider_track_id in profile.known_track_ids:
        novelty = float(config["known_track"])
    elif track.artist_id in profile.known_artist_ids:
        novelty = float(config["known_artist"])
    else:
        novelty = float(config["by_source"].get(track.source_type, config["unknown_source"]))
    return 1.0 - abs(intent.discovery_ratio - novelty)


def _weights_for(intent: PromptIntent, config: dict) -> dict:
    """Prompt gücüyle taban ve strong setleri arasında sürekli karışım (V2 spec §5).

    Eski >= 0.7 anahtarı kaldırıldı: 0.69 ile 0.71 arasında ağırlık setinin sıçraması
    kalibre edilemez bir süreksizlikti ve merge edilmiş referans etiketleri onu
    yanlışlıkla tetikleyebiliyordu. Güç = en yüksek semantic tag ağırlığı; iki uç
    (taban, strong) canlı A/B ile kalibre edilmiş değerler olarak korunuyor.
    """
    strong = config.get("weights_strong_intent")
    base = config["weights"]
    if not strong or not intent.semantic_tags:
        return base
    # strength = max(semantic_tags ağırlığı); bu küme parse sonrası inferred etiketleri
    # de içerir (iskonto sonrası üst sınır 0.35 — bkz. inferred_semantic_multiplier).
    # Spec §5 "max(explicit)" diyor; burada explicit/inferred ayrımı yapılmıyor, bu
    # bilinçli bir yaklaşıklama.
    strength = max(intent.semantic_tags.values())
    return {name: value + strength * (strong[name] - value) for name, value in base.items()}


def reference_fit(track: CandidateTrack, reference_vector: dict[str, float]) -> float:
    """Adayın referans sanatçı vektörüne benzerliği (V2 spec §15).

    Prompt'tan bağımsız: "BCNR gibi ama daha sakin" isteğinde sakinlik prompt_fit'in,
    BCNR yakınlığı bu bileşenin işi. Eski çözüm (vektörü prompt'a %80 ile karıştırmak)
    ikisini aynı eksende yarıştırıyor ve strong-intent eşiğini yanlışlıkla tetikliyordu.

    Etiketsiz aday burada 0 alır, prompt_fit'teki gibi nötr değil — "etiketsiz
    vektör etiketsiz kalır" (cosine boş kümede 0 döner). Referansa yakınlık kanıtlanamaz;
    bu Faz 6 kalibrasyonunda yeniden değerlendirilecek bilinçli bir tercih.
    """
    return cosine(reference_vector, track.tags)


def score_track(
    track: CandidateTrack,
    profile: UserProfile,
    intent: PromptIntent,
    reference_vector: dict[str, float] | None = None,
) -> ScoredTrack:
    components = {
        "taste_fit": taste_fit(track, profile),
        "prompt_fit": prompt_fit(track, intent),
        "novelty_fit": novelty_fit(track, profile, intent),
    }
    config = scoring_config()
    weights = dict(_weights_for(intent, config))
    if reference_vector:
        # Pay yeniden dağıtımı: mevcut kalibre edilmiş set bozulmaz, yalnızca
        # (1-pay) ile ölçeklenir — toplam 1 kalır.
        share = float(config["reference"]["fit_share"])
        weights = {name: value * (1.0 - share) for name, value in weights.items()}
        weights["reference_fit"] = share
        components["reference_fit"] = reference_fit(track, reference_vector)
    total = sum(weights[name] * value for name, value in components.items())

    # V2 spec §17: çarpan yerine additif belirsizlik cezası. Eski formül
    # (total × (0.7 + 0.3 × conf)) yüksek skorlu adayı mutlak değerde daha çok
    # kesiyordu; ceza artık skordan bağımsız ve breakdown'da görünür (spec §27).
    # Tavan golden'la kalibre edildi (2026-08-16, 0.10): spec §35'in 0.08'i
    # test_untagged_tracks_do_not_dominate değişmezini koruyamadı; Faz 6'da
    # yeniden ölçülecek.
    penalty = float(config["uncertainty"]["max_penalty"]) * (1.0 - track.tag_confidence)
    components["uncertainty_penalty"] = penalty
    adjusted = max(0.0, total - penalty)

    return ScoredTrack(track=track, score=adjusted, components=components)


def score_all(
    candidates: list[CandidateTrack],
    profile: UserProfile,
    intent: PromptIntent,
    reference_vector: dict[str, float] | None = None,
) -> tuple[list[ScoredTrack], dict[str, int]]:
    """Filtreler, puanlar, sıralar. İkinci dönüş değeri şeffaflık için filtre kırılımı."""
    counts = {"excluded_artist": 0, "excluded_genre": 0}
    excluded_names = {normalize(name) for name in intent.excluded_artists}
    excluded_genres = set(intent.excluded_genres)

    kept: list[ScoredTrack] = []
    for track in candidates:
        reason = _reason(track, excluded_names, excluded_genres)
        if reason is not None:
            counts[reason] += 1
            continue
        kept.append(score_track(track, profile, intent, reference_vector))

    # Eşit skorlarda provider_track_id: determinizm zorunlu (TECH_STACK §5.8).
    kept.sort(key=lambda s: (-s.score, s.track.provider_track_id))
    return kept, counts
