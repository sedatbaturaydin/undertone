"""Dört skor bileşeni (taste_fit, prompt_fit, reference_fit, novelty_fit), sert
filtreler ve toplamsal belirsizlik cezası.

Her bileşen izole sınanıyor: kalibrasyonda (Faz 6) hangisinin kaydığını görebilmek
için. Belirsizlik cezasının toplamsal doğası (V2 spec §17) özellikle sabitleniyor —
eski çarpan rejiminin sessizce geri sızmasına karşı.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import CandidateTrack, UserProfile
from app.services.recommendation.scoring import (
    filter_reason,
    novelty_fit,
    prompt_fit,
    score_all,
    score_track,
    taste_fit,
)


def intent(**overrides) -> PromptIntent:
    base = {
        "semantic_tags": {"melancholic": 1.0, "calm": 0.5},
        "intensity_curve": IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.gradual_rise),
        "discovery_ratio": 0.5,
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def track(
    track_id: str = "t1",
    artist_id: str = "a1",
    artist_name: str = "Sanatçı Bir",
    tags: dict[str, float] | None = None,
    confidence: float = 1.0,
    source: str = "unknown",
) -> CandidateTrack:
    return CandidateTrack(
        provider_track_id=track_id,
        name=f"Parça {track_id}",
        artist_id=artist_id,
        artist_name=artist_name,
        tags={"melancholic": 1.0, "calm": 0.5} if tags is None else tags,
        tag_confidence=confidence,
        source_type=source,
    )


PROFILE = UserProfile(
    taste_vector={"melancholic": 1.0, "calm": 0.4},
    artist_affinity={"a1": 1.0, "a2": 0.3},
    artist_tag_vectors={"a1": {"melancholic": 1.0}, "a2": {"aggressive": 1.0}},
    known_track_ids=frozenset({"t1"}),
    known_artist_ids=frozenset({"a1", "a2"}),
)


# --- Sert filtreler ------------------------------------------------------------------


def test_excluded_artist_is_filtered_case_and_accent_insensitively() -> None:
    """2D'nin normalize'ı yeniden kullanılıyor: "SANATÇI BİR" de eşleşmeli."""
    assert filter_reason(track(), intent(excluded_artists=["SANATÇI BİR"])) == "excluded_artist"
    assert filter_reason(track(), intent(excluded_artists=["Başka Biri"])) is None


def test_excluded_genre_is_filtered() -> None:
    metal = track(tags={"metal": 1.0, "dark": 0.5})

    assert filter_reason(metal, intent(excluded_genres=["metal"])) == "excluded_genre"
    assert filter_reason(metal, intent(excluded_genres=["pop"])) is None


def test_track_without_tags_passes_genre_filter() -> None:
    """Etiketi olmayan parça yasaklı genre'a sahip olduğunu kanıtlayamaz; elenmez."""
    assert filter_reason(track(tags={}), intent(excluded_genres=["metal"])) is None


# --- taste_fit -------------------------------------------------------------------------


def test_taste_fit_combines_cosine_and_nearest_artist() -> None:
    """Kullanıcının listesinde OLMAYAN sanatçı, en yakın sanatçıdan puan alır."""
    yakin = track(artist_id="yeni", tags={"melancholic": 1.0})

    score = taste_fit(yakin, PROFILE)

    assert 0.0 < score <= 1.0


def test_known_artist_keeps_nearest_artist_signal() -> None:
    """Affinity skordan çıkınca eski dış koruma bilinen sanatçıyı cezalandırırdı
    (V2 spec §12 + plan kararı 2): artık bilinen ve yabancı sanatçı, zevkteki
    DİĞER sanatçılara benzerliğiyle simetrik ölçülür. Kendini-atlama durur —
    sanatçı kendi vektörüyle eşleşip beleş 1.0 alamaz.
    """
    profile = UserProfile(
        taste_vector={"melancholic": 1.0},
        artist_affinity={"a1": 1.0, "a3": 0.8},
        artist_tag_vectors={"a1": {"melancholic": 1.0}, "a3": {"melancholic": 1.0}},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset({"a1", "a3"}),
    )
    tanidik = track(artist_id="a1", tags={"melancholic": 1.0})
    yabanci = track(artist_id="yeni", tags={"melancholic": 1.0})

    # tanidik a3 ile, yabanci a1/a3 ile eşleşir -> ikisi de aynı nearest'ı alır.
    assert taste_fit(tanidik, profile) == pytest.approx(taste_fit(yabanci, profile))


def test_nearest_artist_skips_self() -> None:
    """Tek sanatçılı profilde o sanatçının kendi parçası nearest'tan puan alamaz."""
    profile = UserProfile(
        taste_vector={"melancholic": 1.0},
        artist_affinity={"a1": 1.0},
        artist_tag_vectors={"a1": {"melancholic": 1.0}},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset({"a1"}),
    )
    kendi = track(artist_id="a1", tags={"melancholic": 1.0})
    yabanci = track(artist_id="yeni", tags={"melancholic": 1.0})

    assert taste_fit(kendi, profile) < taste_fit(yabanci, profile)


def test_taste_fit_is_zero_without_tags() -> None:
    assert taste_fit(track(tags={}), PROFILE) == 0.0


# --- prompt_fit --------------------------------------------------------------------


def test_prompt_fit_matches_intent_tags() -> None:
    assert prompt_fit(track(tags={"melancholic": 1.0}), intent()) > 0.5


def test_prompt_fit_is_neutral_without_tags() -> None:
    """DESIGN_NOTES §1.7: etiketsiz parça nötr alır, sıfır değil."""
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_fit(track(tags={}), intent()) == pytest.approx(neutral)


def test_prompt_fit_is_neutral_when_intent_has_no_tags() -> None:
    """fallback intent (Faz 3) semantic_tags'i boş bırakıyor."""
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_fit(track(), intent(semantic_tags={})) == pytest.approx(neutral)


def test_preferred_genres_strengthen_the_prompt_vector() -> None:
    """Faz 3 bu alanı çıkarıyor; tüketilmezse ölü kalırdı."""
    slowcore = track(tags={"slowcore": 1.0})

    without = prompt_fit(slowcore, intent())
    with_pref = prompt_fit(slowcore, intent(preferred_genres=["slowcore"]))

    assert with_pref > without


# --- novelty_fit ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("track_id", "artist_id", "source", "beklenen_yenilik"),
    [
        ("t1", "a1", "unknown", 0.0),                 # parça biliniyor -> kaynak önemsiz
        ("yeni", "a1", "wildcard", 0.3),              # sanatçı tanıdık -> kaynak önemsiz
        ("yeni", "hic", "user_saved", 0.0),
        ("yeni", "hic", "user_artist_deep_cut", 0.3),
        ("yeni", "hic", "reference_artist", 0.3),
        ("yeni", "hic", "reference_neighbor", 0.55),
        ("yeni", "hic", "taste_neighbor", 0.55),
        ("yeni", "hic", "wildcard", 0.9),
        ("yeni", "hic", "unknown", 1.0),              # etiketsiz kaynak: eski davranış
    ],
)
def test_novelty_ladder(track_id, artist_id, source, beklenen_yenilik) -> None:
    """V2 spec §16'nın kurulabilir merdiveni: bilinen parça/sanatçı kaynaktan önce
    gelir; sonrası kaynak etiketi. discovery_ratio == yenilik iken skor tam 1.0."""
    candidate = CandidateTrack(
        provider_track_id=track_id, name="P", artist_id=artist_id, artist_name="A",
        source_type=source, tags={"melancholic": 1.0}, tag_confidence=1.0,
    )

    tam_uyum = novelty_fit(candidate, PROFILE, intent(discovery_ratio=beklenen_yenilik))

    assert tam_uyum == pytest.approx(1.0)


def test_high_discovery_prefers_wildcard_source() -> None:
    """Aynı etiketli iki aday: yüksek keşif isteğinde wildcard, zevk-komşusunu geçmeli —
    novelty artık source_type'ı gerçekten tüketiyor (Aşama 3'ün açtığı veri)."""
    ortak = {"melancholic": 1.0}
    wild = CandidateTrack(
        provider_track_id="w", name="W", artist_id="w1", artist_name="W",
        source_type="wildcard", tags=ortak, tag_confidence=1.0,
    )
    komsu = CandidateTrack(
        provider_track_id="k", name="K", artist_id="k1", artist_name="K",
        source_type="taste_neighbor", tags=ortak, tag_confidence=1.0,
    )
    istek = intent(discovery_ratio=0.9)

    assert score_track(wild, PROFILE, istek).score > score_track(komsu, PROFILE, istek).score


# --- Birleştirme ---------------------------------------------------------------------


def test_score_track_reports_four_component_vocabulary() -> None:
    """V2 spec §12: relevance = prompt_fit + taste_fit (+ reference_fit) + novelty_fit.
    Affinity ve recency burada BULUNMAZ (canlı A/B 2026-08-15: 17/25 profil çekirdeği)."""
    referanssiz = score_track(track(), PROFILE, intent())
    referansli = score_track(track(), PROFILE, intent(), reference_vector={"punk": 1.0})

    assert set(referanssiz.components) == {
        "taste_fit", "prompt_fit", "novelty_fit", "uncertainty_penalty",
    }
    assert set(referansli.components) == {
        "taste_fit", "prompt_fit", "novelty_fit", "reference_fit", "uncertainty_penalty",
    }
    assert 0.0 <= referanssiz.score <= 1.0


def test_uncertainty_penalty_is_additive_and_capped() -> None:
    """V2 spec §17: ceza çarpan değil ÇIKARMA — yüksek ve düşük skorlu aday aynı
    mutlak cezayı yer (eski çarpan yüksek skorluyu daha çok kesiyordu).
    conf=1 → 0 ceza, conf=0 → tavan; fark tam olarak tavan kadar."""
    max_penalty = scoring_config()["uncertainty"]["max_penalty"]
    yuksek = score_track(track(confidence=1.0), PROFILE, intent())
    dusuk = score_track(track(confidence=0.0), PROFILE, intent())

    assert yuksek.components["uncertainty_penalty"] == 0.0
    assert dusuk.components["uncertainty_penalty"] == pytest.approx(max_penalty)
    assert dusuk.score == pytest.approx(yuksek.score - max_penalty)


def test_novelty_by_source_covers_every_candidate_source() -> None:
    """Yeni bir CandidateSource üyesi config'e eklenmeden sessizce 1.0 (azami yenilik)
    skorlanırdı; bu bekçi o sessizliği gürültülü kırılıma çevirir."""
    from app.services.generation.budget import CandidateSource

    assert set(scoring_config()["novelty"]["by_source"]) == {
        member.value for member in CandidateSource
    }


def test_score_never_goes_negative() -> None:
    """max(0, ...) savunma sınırı: kalibre tavan (config `uncertainty.max_penalty`)
    pratikte nötr prompt tabanının altında kalır ama sınır yine de sabitlenmeli."""
    bos = CandidateTrack(
        provider_track_id="b1", name="Boş", artist_id="hic", artist_name="Hiç",
        tags={}, tag_confidence=0.0,
    )
    issiz = UserProfile(
        taste_vector={}, artist_affinity={}, artist_tag_vectors={},
        known_track_ids=frozenset(), known_artist_ids=frozenset(),
    )

    assert score_track(bos, issiz, intent(semantic_tags={})).score >= 0.0


def test_score_all_filters_and_reports_counts() -> None:
    candidates = [
        track("t1", "a1"),
        track("t2", "a2", artist_name="Yasak Sanatçı"),
        track("t3", "a3", tags={"metal": 1.0}),
    ]

    scored, counts = score_all(
        candidates,
        PROFILE,
        intent(excluded_artists=["Yasak Sanatçı"], excluded_genres=["metal"]),
    )

    assert [s.track.provider_track_id for s in scored] == ["t1"]
    assert counts["excluded_artist"] == 1
    assert counts["excluded_genre"] == 1


def test_score_all_is_deterministic_and_sorted() -> None:
    """Eşit skorlarda sıra provider_track_id ile bozulur; iki koşum aynı olmalı."""
    esit = [track("t9", "hic", tags={}), track("t2", "hic", tags={}), track("t5", "hic", tags={})]

    first, _ = score_all(esit, PROFILE, intent())
    second, _ = score_all(esit, PROFILE, intent())

    assert [s.track.provider_track_id for s in first] == ["t2", "t5", "t9"]
    assert [s.score for s in first] == [s.score for s in second]


def test_prompt_weights_scale_continuously_with_strength() -> None:
    """V2 spec §5: 0.7 eşiği kalktı. 0.69 ve 0.71 ağırlıklı iki istek neredeyse aynı
    skoru üretmeli — eski ikili anahtar burada 0.30->0.50'lik prompt sıçraması yapardı.

    Tek etiketli wanted vektöründe kosinüs ağırlıktan bağımsız 1.0; skor farkı yalnızca
    ağırlık setinden gelir, bu yüzden iddia doğrudan süreksizliği ölçer."""
    prompt_track = track(artist_id="yeni", tags={"aggressive": 1.0})

    just_below = score_track(prompt_track, PROFILE, intent(semantic_tags={"aggressive": 0.69}))
    just_above = score_track(prompt_track, PROFILE, intent(semantic_tags={"aggressive": 0.71}))

    assert abs(just_above.score - just_below.score) < 0.02


def test_full_strength_intent_reaches_strong_weight_set() -> None:
    """strength=1.0 karışımın strong ucudur: kalibre edilmiş uç değerler korunur."""
    prompt_track = track(artist_id="yeni", tags={"aggressive": 1.0, "metal": 1.0})
    taste_track = track(artist_id="a1", tags={"melancholic": 1.0, "calm": 0.5})

    strong = intent(semantic_tags={"aggressive": 1.0})

    assert (
        score_track(prompt_track, PROFILE, strong).score
        > score_track(taste_track, PROFILE, strong).score
    )


def test_weight_blend_shifts_between_taste_and_prompt() -> None:
    """Zayıf istekte (0.1) zevk tarafı, tam güçte (1.0) prompt tarafı kazanmalı.
    Elle doğrulanmış (plan kararı 1'in setleriyle): s=0.1'de taste adayı ~0.40 vs
    prompt adayı ~0.37; s=1.0'da ~0.28 vs ~0.50."""
    profile = UserProfile(
        taste_vector={"slowcore": 1.0},
        artist_tag_vectors={},
        artist_affinity={"tanidik": 1.0},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset({"tanidik"}),
    )
    prompt_track = CandidateTrack(
        provider_track_id="p1", name="Sert", artist_id="yeni", artist_name="Yeni",
        tags={"aggressive": 1.0, "metal": 1.0}, tag_confidence=1.0,
    )
    taste_track = CandidateTrack(
        provider_track_id="t1", name="Sakin", artist_id="tanidik", artist_name="Tanıdık",
        tags={"slowcore": 1.0}, tag_confidence=1.0,
    )

    weak = intent(semantic_tags={"aggressive": 0.1})
    strong = intent(semantic_tags={"aggressive": 1.0})

    assert (
        score_track(taste_track, profile, weak).score
        > score_track(prompt_track, profile, weak).score
    ), "zayıf istekte zevk kazanmalı"
    assert (
        score_track(prompt_track, profile, strong).score
        > score_track(taste_track, profile, strong).score
    ), "güçlü istekte prompt kazanmalı"


# --- reference_fit --------------------------------------------------------------------


def test_reference_fit_scores_similarity_to_reference_vector() -> None:
    """Referans vektörüne yakın aday, uzak adaydan yüksek reference_fit almalı."""
    ref = {"punk": 1.0, "intense": 0.8}
    yakin = score_track(track(tags={"punk": 1.0}), PROFILE, intent(), reference_vector=ref)
    uzak = score_track(track(tags={"ambient": 1.0}), PROFILE, intent(), reference_vector=ref)

    assert yakin.components["reference_fit"] > uzak.components["reference_fit"]


def test_reference_absent_keeps_v1_components() -> None:
    """Referanssız istekte skor V1 ile bit bit aynı kalmalı; yeni bileşen görünmemeli."""
    scored = score_track(track(), PROFILE, intent())

    assert "reference_fit" not in scored.components


def test_reference_share_blends_into_total() -> None:
    """Referans varken pay yeniden dağıtılır: yeni_toplam = (1-pay)*eski + pay*reference_fit.

    Aday etiketleri referans vektörünün birebir aynısı -> reference_fit = 1.0,
    confidence = 1.0 olduğundan formül doğrudan doğrulanabilir."""
    share = scoring_config()["reference"]["fit_share"]
    ref = dict(track().tags)

    base = score_track(track(), PROFILE, intent())
    with_ref = score_track(track(), PROFILE, intent(), reference_vector=ref)

    assert with_ref.score == pytest.approx((1.0 - share) * base.score + share * 1.0)


def test_negative_semantics_demote_matching_tracks() -> None:
    """V2 spec §4.3: soft negatif, eşleşen adayı düşürür ama listeden atmaz."""
    yogun = track(tags={"intense": 1.0, "melancholic": 0.6})
    sade = track(tags={"melancholic": 1.0})
    neg = intent(semantic_tags={"melancholic": 0.8}, negative_semantics={"intense": 0.7})

    assert prompt_fit(yogun, neg) < prompt_fit(sade, neg)


def test_negative_only_intent_starts_from_neutral() -> None:
    """Pozitifsiz istek ("X olmasın"): taban nötr, negatif oradan düşer ve 0'da kırpılır."""
    hedef = track(tags={"intense": 1.0})
    temiz = track(tags={"calm": 1.0})
    neg = intent(semantic_tags={}, negative_semantics={"intense": 1.0})
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_fit(hedef, neg) == 0.0
    assert prompt_fit(temiz, neg) == pytest.approx(neutral)


def test_negative_semantics_do_not_hard_filter() -> None:
    """Negatif yumuşaktır: sert filtre yalnızca excluded_artists/excluded_genres."""
    hedef = track(tags={"intense": 1.0})

    assert filter_reason(hedef, intent(negative_semantics={"intense": 1.0})) is None


def test_negative_strength_scales_the_penalty() -> None:
    """Spec §4.3: hafif "çok da olmasın" (0.3), kesin "olmasın"dan (1.0) daha az düşürmeli.
    Kosinüs ölçekten bağımsız olduğundan güç ayrıca çarpılmak zorunda."""
    hedef = track(tags={"intense": 1.0})
    hafif = intent(semantic_tags={}, negative_semantics={"intense": 0.3})
    kesin = intent(semantic_tags={}, negative_semantics={"intense": 1.0})

    assert prompt_fit(hedef, hafif) > prompt_fit(hedef, kesin)


def test_reference_cannot_alter_the_intent_weight_blend() -> None:
    """V2 spec §2.3 yan etki regresyonu: referans vektörü ağırlık setine DOKUNAMAZ.

    Referansa dik adayda (reference_fit = 0) skor tam olarak (1-pay)×referanssız skor
    olmalı — yani referansın tek etkisi kendi payı. Eski merge'de 0.9'luk referans
    etiketi (×0.8 = 0.72 >= 0.7) strong seti tetikler, prompt_fit'i de
    değiştirir ve bu eşitlik bozulurdu. İddia _weights_for'un iç haline (eşik ya da
    karışım) bağımlı değil; Task 2'den sonra da geçerli kalır."""
    share = scoring_config()["reference"]["fit_share"]
    weak = intent(semantic_tags={"aggressive": 0.5})
    ref = {"punk": 0.9}  # aday etiketleriyle kesişmiyor -> reference_fit = 0
    cand = track(tags={"melancholic": 1.0})

    base = score_track(cand, PROFILE, weak)
    with_ref = score_track(cand, PROFILE, weak, reference_vector=ref)

    assert with_ref.components["reference_fit"] == 0.0
    assert with_ref.score == pytest.approx((1.0 - share) * base.score)
