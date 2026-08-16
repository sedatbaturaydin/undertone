"""Beş skor bileşeni, sert filtreler ve confidence cezası.

Her bileşen izole sınanıyor: kalibrasyonda (Faz 6) hangisinin kaydığını görebilmek
için. Çift sayım yasağı (DESIGN_NOTES §1.1) ve etiketsiz parçanın çifte cezası
(§1.7) özellikle sabitleniyor — ikisi de sessizce bozulabilecek kurallar.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.config import scoring_config
from app.services.recommendation.models import CandidateTrack, UserProfile
from app.services.recommendation.scoring import (
    artist_affinity,
    discovery_fit,
    filter_reason,
    prompt_similarity,
    recency_relevance,
    score_all,
    score_track,
    taste_similarity,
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
) -> CandidateTrack:
    return CandidateTrack(
        provider_track_id=track_id,
        name=f"Parça {track_id}",
        artist_id=artist_id,
        artist_name=artist_name,
        tags={"melancholic": 1.0, "calm": 0.5} if tags is None else tags,
        tag_confidence=confidence,
    )


PROFILE = UserProfile(
    taste_vector={"melancholic": 1.0, "calm": 0.4},
    artist_affinity={"a1": 1.0, "a2": 0.3},
    artist_tag_vectors={"a1": {"melancholic": 1.0}, "a2": {"aggressive": 1.0}},
    recent_artist_weight={"a1": 0.9},
    all_time_artist_weight={"a1": 0.3, "a2": 1.0},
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


# --- taste_similarity ----------------------------------------------------------------


def test_taste_similarity_combines_cosine_and_nearest_artist() -> None:
    """Kullanıcının listesinde OLMAYAN sanatçı, en yakın sanatçıdan puan alır."""
    yakin = track(artist_id="yeni", tags={"melancholic": 1.0})

    score = taste_similarity(yakin, PROFILE)

    assert 0.0 < score <= 1.0


def test_nearest_artist_component_is_zero_for_known_artist() -> None:
    """DESIGN_NOTES §1.1 çift sayım yasağı: listedeki sanatçı artist_affinity'nin işi.

    Aynı etiketlere sahip iki parça: biri tanıdık sanatçıdan, biri yabancıdan.
    Yabancı olan nearest_artist bileşeninden puan alır, tanıdık olan almaz.
    """
    tanidik = track(artist_id="a1", tags={"melancholic": 1.0})
    yabanci = track(artist_id="yeni", tags={"melancholic": 1.0})

    assert taste_similarity(yabanci, PROFILE) > taste_similarity(tanidik, PROFILE)


def test_taste_similarity_is_zero_without_tags() -> None:
    assert taste_similarity(track(tags={}), PROFILE) == 0.0


# --- prompt_similarity ---------------------------------------------------------------


def test_prompt_similarity_matches_intent_tags() -> None:
    assert prompt_similarity(track(tags={"melancholic": 1.0}), intent()) > 0.5


def test_prompt_similarity_is_neutral_without_tags() -> None:
    """DESIGN_NOTES §1.7: etiketsiz parça nötr alır, sıfır değil."""
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_similarity(track(tags={}), intent()) == pytest.approx(neutral)


def test_prompt_similarity_is_neutral_when_intent_has_no_tags() -> None:
    """fallback intent (Faz 3) semantic_tags'i boş bırakıyor."""
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_similarity(track(), intent(semantic_tags={})) == pytest.approx(neutral)


def test_preferred_genres_strengthen_the_prompt_vector() -> None:
    """Faz 3 bu alanı çıkarıyor; tüketilmezse ölü kalırdı."""
    slowcore = track(tags={"slowcore": 1.0})

    without = prompt_similarity(slowcore, intent())
    with_pref = prompt_similarity(slowcore, intent(preferred_genres=["slowcore"]))

    assert with_pref > without


# --- artist_affinity / recency / discovery -------------------------------------------


def test_artist_affinity_reads_profile() -> None:
    assert artist_affinity(track(artist_id="a1"), PROFILE) == pytest.approx(1.0)
    assert artist_affinity(track(artist_id="a2"), PROFILE) == pytest.approx(0.3)
    assert artist_affinity(track(artist_id="hic"), PROFILE) == 0.0


def test_recency_prefers_currently_played_artists() -> None:
    """a1 son dönemde güçlü (0.9) ama all-time zayıf (0.3) -> yüksek recency."""
    assert recency_relevance(track(artist_id="a1"), PROFILE) == pytest.approx(1.0)


def test_recency_is_low_for_old_favourites() -> None:
    """a2 yalnızca all-time'da güçlü -> düşük recency."""
    assert recency_relevance(track(artist_id="a2"), PROFILE) < 0.5


def test_recency_is_neutral_for_unknown_artist() -> None:
    neutral = scoring_config()["metadata"]["neutral_recency"]

    assert recency_relevance(track(artist_id="hic"), PROFILE) == pytest.approx(neutral)


@pytest.mark.parametrize(
    ("track_id", "artist_id", "beklenen_yenilik"),
    [
        ("t1", "a1", 0.0),      # parça biliniyor
        ("yeni", "a1", 0.5),    # parça yeni, sanatçı tanıdık
        ("yeni", "hic", 1.0),   # ikisi de yeni
    ],
)
def test_discovery_fit_three_tiers(track_id, artist_id, beklenen_yenilik) -> None:
    """discovery_ratio ile yeniliğin farkı ne kadar azsa skor o kadar yüksek."""
    candidate = track(track_id=track_id, artist_id=artist_id)

    tam_uyum = discovery_fit(candidate, PROFILE, intent(discovery_ratio=beklenen_yenilik))
    zit = discovery_fit(candidate, PROFILE, intent(discovery_ratio=1.0 - beklenen_yenilik))

    assert tam_uyum == pytest.approx(1.0)
    if beklenen_yenilik != 0.5:
        assert zit < tam_uyum


# --- Birleştirme ---------------------------------------------------------------------


def test_score_track_reports_all_components() -> None:
    scored = score_track(track(), PROFILE, intent())

    assert set(scored.components) == {
        "taste_similarity",
        "prompt_similarity",
        "artist_affinity",
        "recency_relevance",
        "discovery_fit",
    }
    assert 0.0 <= scored.score <= 1.0


def test_confidence_penalty_applies() -> None:
    """DESIGN_NOTES §1.7: düşük confidence skoru zayıflatır ama sıfırlamaz."""
    floor = scoring_config()["metadata"]["confidence_floor"]
    yuksek = score_track(track(confidence=1.0), PROFILE, intent())
    dusuk = score_track(track(confidence=0.0), PROFILE, intent())

    assert dusuk.score < yuksek.score
    assert dusuk.score == pytest.approx(yuksek.score * floor)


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


def test_strong_intent_uses_prompt_heavy_weights() -> None:
    """V2 spec §5: taban ve strong ağırlık setleri arasında strength = max(semantic_tags
    ağırlığı) ile sürekli lerp yapılır. strength=1.0 uçta tam strong set (prompt_similarity
    0.45) kullanılır — canlı A/B (2026-08-15) 0.30'un 'açık istek pasif sinyalden değerli'
    ilkesini taşıyamadığını gösterdi. strength=0.5 orta noktada iki set karışır ve zevk
    tarafı (taste_similarity ağırlıklı) hâlâ baskın kalır.

    Kurgu: prompt'a tam uyan ama zevke uzak aday, zevke tam uyan ama prompt'a uymayan
    adayı GÜÇLÜ intentte (strength=1.0) geçmeli; orta intentte (strength=0.5) geçememeli."""
    profile = UserProfile(
        taste_vector={"slowcore": 1.0},
        artist_tag_vectors={},
        artist_affinity={"tanidik": 1.0},
        recent_artist_weight={"tanidik": 1.0},
        all_time_artist_weight={"tanidik": 1.0},
        known_track_ids=frozenset(),
        known_artist_ids=frozenset({"tanidik"}),
    )
    prompt_fit = CandidateTrack(
        provider_track_id="p1", name="Sert", artist_id="yeni", artist_name="Yeni",
        tags={"aggressive": 1.0, "metal": 1.0}, tag_confidence=1.0,
    )
    taste_fit = CandidateTrack(
        provider_track_id="t1", name="Sakin", artist_id="tanidik", artist_name="Tanıdık",
        tags={"slowcore": 1.0}, tag_confidence=1.0,
    )

    strong = intent(semantic_tags={"aggressive": 1.0})
    weak = intent(semantic_tags={"aggressive": 0.5})

    strong_scores = {
        t.track.provider_track_id: t.score
        for t in (score_track(prompt_fit, profile, strong), score_track(taste_fit, profile, strong))
    }
    weak_scores = {
        t.track.provider_track_id: t.score
        for t in (score_track(prompt_fit, profile, weak), score_track(taste_fit, profile, weak))
    }

    assert strong_scores["p1"] > strong_scores["t1"], "güçlü istekte prompt kazanmalı"
    assert weak_scores["p1"] < weak_scores["t1"], "zayıf istekte zevk ağırlığı korunmalı"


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

    assert prompt_similarity(yogun, neg) < prompt_similarity(sade, neg)


def test_negative_only_intent_starts_from_neutral() -> None:
    """Pozitifsiz istek ("X olmasın"): taban nötr, negatif oradan düşer ve 0'da kırpılır."""
    hedef = track(tags={"intense": 1.0})
    temiz = track(tags={"calm": 1.0})
    neg = intent(semantic_tags={}, negative_semantics={"intense": 1.0})
    neutral = scoring_config()["metadata"]["neutral_prompt_similarity"]

    assert prompt_similarity(hedef, neg) == 0.0
    assert prompt_similarity(temiz, neg) == pytest.approx(neutral)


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

    assert prompt_similarity(hedef, hafif) > prompt_similarity(hedef, kesin)


def test_reference_cannot_alter_the_intent_weight_blend() -> None:
    """V2 spec §2.3 yan etki regresyonu: referans vektörü ağırlık setine DOKUNAMAZ.

    Referansa dik adayda (reference_fit = 0) skor tam olarak (1-pay)×referanssız skor
    olmalı — yani referansın tek etkisi kendi payı. Eski merge'de 0.9'luk referans
    etiketi (×0.8 = 0.72 >= 0.7) strong seti tetikler, prompt_similarity'yi de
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
