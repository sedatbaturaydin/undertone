"""Golden dataset: skor modelinde kasıtsız kaymayı yakalar (TECH_STACK §5.8).

20 aday ve farklı prompt intent'leri sabit; beklentiler **davranış iddiaları** olarak
yazıldı, sabit parça listesi olarak değil. Sabit listeler ilk koşumda kendi çıktısına
göre yazılırsa hiçbir şey kanıtlamaz.

Aday kümesi gerçek veriden esinlenmiş: sakin/indie uçtan sert/metal uca yayılmış,
kimi zenginleştirilmiş kimi etiketsiz, confidence'lar 2C'nin gerçek dağılımına yakın.
"""

from __future__ import annotations

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.catalog.matching import extract_version_signals
from app.services.recommendation.engine import generate_playlist
from app.services.recommendation.models import (
    CandidateTrack,
    RecommendationRequest,
    UserProfile,
)
from app.services.recommendation.sequencing import track_intensity
from app.services.recommendation.track_semantics import apply_version_modifiers

# (id, sanatçı, etiketler, confidence)
CATALOG = [
    ("sakin1", "grouper", {"ambient": 1.0, "calm": 0.9, "dreamy": 0.6}, 0.9),
    ("sakin2", "grouper", {"ambient": 1.0, "calm": 0.9, "dreamy": 0.6}, 0.9),
    ("sakin3", "mazzy", {"dream_pop": 1.0, "calm": 0.7, "melancholic": 0.8}, 0.85),
    ("indie1", "bridgers", {"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.7}, 0.95),
    ("indie2", "bridgers", {"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.7}, 0.95),
    ("indie3", "dacus", {"indie_rock": 1.0, "melancholic": 0.6}, 0.8),
    ("indie4", "mitski", {"indie_rock": 1.0, "intimate": 0.8, "nostalgic": 0.5}, 0.75),
    ("slow1", "duster", {"slowcore": 1.0, "melancholic": 0.7, "mellow": 0.8}, 0.7),
    ("pop1", "haim", {"pop": 1.0, "uplifting": 0.7, "driving": 0.6}, 0.6),
    ("pop2", "carly", {"pop": 1.0, "uplifting": 0.9, "energetic": 0.8}, 0.6),
    ("rock1", "radiohead", {"art_rock": 1.0, "alternative": 0.8, "tense": 0.7}, 0.9),
    ("rock2", "duman", {"grunge": 1.0, "aggressive": 0.8, "intense": 0.7}, 0.8),
    ("metal1", "gojira", {"metal": 1.0, "aggressive": 1.0, "intense": 1.0}, 0.85),
    ("metal2", "gojira", {"metal": 1.0, "aggressive": 1.0, "intense": 1.0}, 0.85),
    ("elek1", "burial", {"electronic": 1.0, "dark": 0.8, "driving": 0.6}, 0.7),
    ("elek2", "fourtet", {"electronic": 1.0, "driving": 0.7}, 0.65),
    ("hip1", "kendrick", {"hip_hop": 1.0, "intense": 0.6}, 0.8),
    ("bos1", "bilinmeyen1", {}, 0.0),
    ("bos2", "bilinmeyen2", {}, 0.0),
    ("bos3", "bilinmeyen3", {}, 0.0),
]

CANDIDATES = [
    CandidateTrack(
        provider_track_id=track_id,
        name=f"Parça {track_id}",
        artist_id=artist,
        artist_name=artist,
        tags=tags,
        tag_confidence=confidence,
    )
    for track_id, artist, tags, confidence in CATALOG
]

ARTIST_BY_TRACK = {track_id: artist for track_id, artist, _, _ in CATALOG}

# Kullanıcı: indie/melankolik ağırlıklı, bridgers'ı çok dinlemiş.
PROFILE = UserProfile(
    taste_vector={"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.6, "indie_rock": 0.5},
    artist_affinity={"bridgers": 1.0, "dacus": 0.6, "mitski": 0.4},
    artist_tag_vectors={
        "bridgers": {"indie_folk": 1.0, "melancholic": 0.9, "mellow": 0.7},
        "dacus": {"indie_rock": 1.0, "melancholic": 0.6},
        "mitski": {"indie_rock": 1.0, "intimate": 0.8, "nostalgic": 0.5},
    },
    recent_artist_weight={"bridgers": 1.0, "dacus": 0.5},
    all_time_artist_weight={"bridgers": 0.8, "mitski": 1.0},
    known_track_ids=frozenset({"indie1", "indie3"}),
    known_artist_ids=frozenset({"bridgers", "dacus", "mitski"}),
)


def make_intent(**overrides) -> PromptIntent:
    # `playlist_length` burada 25: `PromptIntent` şeması 10-50 arası doğruluyor ve
    # motor uzunluğu buradan DEĞİL `RecommendationRequest.playlist_length`'ten okuyor
    # (4B ikisini eşitleyecek). Testlerin kısa liste istemesi bu yüzden `run(length=)`
    # ile yapılıyor.
    base = {
        "semantic_tags": {},
        "intensity_curve": IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.gradual_rise),
        "discovery_ratio": 0.3,
        "familiarity_ratio": 0.7,
        "contexts": [],
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def run(intent: PromptIntent, length: int = 8, reference_vector: dict | None = None) -> list[str]:
    result = generate_playlist(
        RecommendationRequest(
            user_profile=PROFILE,
            prompt_intent=intent,
            candidates=CANDIDATES,
            playlist_length=length,
            reference_vector=reference_vector or {},
        )
    )
    return [s.track.provider_track_id for s in result.tracks]


def test_calm_prompt_prefers_calm_catalog() -> None:
    """Sakin istek: metal ve enerjik pop listeye girmemeli."""
    picked = run(make_intent(semantic_tags={"calm": 1.0, "ambient": 0.8, "dreamy": 0.6}))

    assert "metal1" not in picked
    assert "metal2" not in picked
    assert {"sakin1", "sakin2", "sakin3"} & set(picked)


def test_aggressive_prompt_prefers_intense_catalog() -> None:
    """Sert istek: ambient listenin başına gelmemeli."""
    picked = run(
        make_intent(
            semantic_tags={"aggressive": 1.0, "intense": 0.9},
            intensity_curve=IntensityCurve(
                start=0.7, end=0.95, shape=IntensityShape.gradual_rise
            ),
        )
    )

    assert {"metal1", "rock2"} & set(picked)
    assert "sakin1" not in picked[:3]


def test_discovery_ratio_shifts_the_balance_toward_novel_tracks() -> None:
    """`discovery_ratio` tanıdık ile yeni arasındaki dengeyi ölçülebilir biçimde kaydırmalı.

    İlk yazılan iddia "discovery_ratio=1.0'da bilinen parçalar ilk üçe girmemeli"ydi ve
    yanlış şeye bakıyordu:

    1. Sonuç listesi **skor sırası değil**, intensity eğrisine göre dizilim — bir parça
       ilk üçe skorundan değil yoğunluk uyumundan gelebiliyor.
    2. `discovery_fit` ağırlığı 0.10 (DESIGN_NOTES §1.5). Diğer dört bileşeni tutan
       tanıdık bir parçanın, zayıf eşleşen yeni bir parçayı geçmesi **tasarım gereği**;
       aksi 0.10'luk bir bileşene 1.0 gücü vermek olurdu.

    Doğru iddia: oran değiştiğinde tanıdık ile yeni arasındaki skor farkı daralmalı.
    Ölçüm (2026-08-08): +0.394 → +0.205.
    """
    from app.services.recommendation.scoring import score_track

    bilinen = next(c for c in CANDIDATES if c.provider_track_id == "indie1")
    yeni = next(c for c in CANDIDATES if c.provider_track_id == "slow1")

    tanidik_istek = make_intent(semantic_tags={"melancholic": 1.0}, discovery_ratio=0.0)
    kesif_istegi = make_intent(semantic_tags={"melancholic": 1.0}, discovery_ratio=1.0)

    bilinen_tanidik = score_track(bilinen, PROFILE, tanidik_istek).score
    bilinen_kesif = score_track(bilinen, PROFILE, kesif_istegi).score
    yeni_tanidik = score_track(yeni, PROFILE, tanidik_istek).score
    yeni_kesif = score_track(yeni, PROFILE, kesif_istegi).score

    assert bilinen_kesif < bilinen_tanidik, "keşif isteğinde bilinen parça ceza almalı"
    assert yeni_kesif > yeni_tanidik, "keşif isteğinde yeni parça ödül almalı"
    assert (bilinen_kesif - yeni_kesif) < (bilinen_tanidik - yeni_tanidik)


def test_excluded_genre_never_appears() -> None:
    picked = run(make_intent(semantic_tags={"aggressive": 1.0}, excluded_genres=["metal"]))

    assert "metal1" not in picked and "metal2" not in picked


def test_excluded_artist_never_appears() -> None:
    picked = run(make_intent(semantic_tags={"melancholic": 1.0}, excluded_artists=["bridgers"]))

    assert "indie1" not in picked and "indie2" not in picked


def test_negative_semantics_change_ranking_in_engine() -> None:
    """Sert istek + "metal olmasın": metal parçalar listenin başından çekilmeli.

    Eğri kasıtlı olarak flat/yüksek (0.85 sabit): varsayılan gradual_rise(0.3->0.6)
    kullanılsaydı metal'in track_intensity'si (~0.92) eğrinin ulaştığı en yüksek
    hedeften zaten uzak kalır, `sequence()` onu skorlamadan BAĞIMSIZ olarak listenin
    kuyruğuna iterdi — iddia hiçbir şey kanıtlamazdı (negatif hiç uygulanmasa bile
    geçerdi; ilk incelemede tam da bu tespit edildi). Flat/yüksek eğride metal'in
    intensity'si hedefe zaten yakın, yani başta kalışı/çekilişi yalnızca
    prompt_similarity'deki negatif cezaya bağlı.
    """
    curve = IntensityCurve(start=0.85, end=0.85, shape=IntensityShape.flat)
    base = run(make_intent(semantic_tags={"aggressive": 0.8}, intensity_curve=curve))
    negated = run(
        make_intent(
            semantic_tags={"aggressive": 0.8},
            negative_semantics={"metal": 1.0},
            intensity_curve=curve,
        )
    )

    assert {"metal1", "metal2"} & set(base[:4])
    assert not ({"metal1", "metal2"} & set(negated[:4]))
    assert negated != base


def test_artist_quota_holds_on_real_shaped_data() -> None:
    picked = run(make_intent(semantic_tags={"melancholic": 1.0}), length=20)

    for artist in ("grouper", "bridgers", "gojira"):
        count = sum(1 for track_id in picked if ARTIST_BY_TRACK[track_id] == artist)
        assert count <= 2, f"{artist} kotayı aştı"


def test_untagged_tracks_do_not_dominate() -> None:
    """Etiketsiz parçalar nötr prompt_similarity alıyor ama confidence cezası yiyor;
    zengin metadata'lı iyi eşleşmelerin önüne geçmemeliler."""
    picked = run(make_intent(semantic_tags={"melancholic": 1.0}), length=5)

    bos = {"bos1", "bos2", "bos3"}
    assert len(bos & set(picked)) <= 1


def test_golden_output_is_stable() -> None:
    """Aynı girdi iki kez -> bit bit aynı çıktı."""
    intent = make_intent(semantic_tags={"melancholic": 1.0, "mellow": 0.5})

    assert run(intent) == run(intent)


def test_calm_and_aggressive_prompts_differ() -> None:
    """İki zıt istek aynı listeyi vermemeli — verirse prompt sinyali çalışmıyordur."""
    sakin = run(make_intent(semantic_tags={"calm": 1.0, "ambient": 0.9}))
    sert = run(make_intent(semantic_tags={"aggressive": 1.0, "intense": 0.9}))

    assert sakin != sert


# --- 4B: parça düzeyi davranış iddiaları ---

# Aynı sanatçının aynı temel vektöre sahip üç sürümü.
_BASE_TAGS = {"indie_rock": 1.0, "energetic": 0.7, "melancholic": 0.5}


def _variant(track_id: str, name: str, signals: frozenset[str]) -> CandidateTrack:
    return CandidateTrack(
        provider_track_id=track_id,
        name=name,
        artist_id="varyant",
        artist_name="Varyant",
        tags=apply_version_modifiers(_BASE_TAGS, signals),
        tag_confidence=0.9,
    )


def test_acoustic_and_live_versions_diverge() -> None:
    """4A'nın bilinen zaafının kapandığının kanıtı: aynı sanatçı, farklı vektör.

    Ölçüm (2026-08-08, topla-sonra-kırp algoritmasıyla): acoustic intensity
    ~0.472, live intensity ~0.642 — brief'in beklediği yönle (akustik < canlı)
    tutarlı, sayısal değerler algoritma değişikliğinden sonra ölçülerek doğrulandı.
    """
    acoustic = _variant("v-ac", "Parça - Acoustic", frozenset({"acoustic"}))
    live = _variant("v-live", "Parça - Live", frozenset({"live"}))

    assert acoustic.tags != live.tags
    assert track_intensity(acoustic) < track_intensity(live)


def test_neutral_version_suffix_leaves_vector_untouched() -> None:
    """Remaster semantik değil: vektör de intensity de değişmemeli (spec §4.3).

    İki kademe ayrı ayrı doğrulanıyor: önce sinyal çıkarımının gerçekten boş
    küme döndürdüğü (`extract_version_signals`), sonra bunun sonucu olarak
    vektörün ve intensity'nin değişmediği. Aksi halde `_BASE_TAGS` zaten
    max-normalize olduğu için (`indie_rock: 1.0`), tabloda karşılığı olmayan
    farklı bir sinyal geçse de test aynı şekilde geçer ve "remaster semantik
    değil" iddiasından daha azını kanıtlamış olurdu.
    """
    assert extract_version_signals("Parça - Remastered 2011") == frozenset()

    plain = _variant("v-plain", "Parça", frozenset())
    remastered = _variant(
        "v-rm",
        "Parça - Remastered 2011",
        extract_version_signals("Parça - Remastered 2011"),
    )

    assert remastered.tags == plain.tags
    assert track_intensity(remastered) == track_intensity(plain)


def test_calm_prompt_prefers_acoustic_over_live() -> None:
    """Sakin istekte aynı sanatçının akustik sürümü canlı sürümün önüne geçmeli."""
    calm_intent = PromptIntent(
        semantic_tags={"calm": 0.9, "mellow": 0.8},
        intensity_curve=IntensityCurve(start=0.2, end=0.3, shape=IntensityShape.flat),
        discovery_ratio=0.5,
        familiarity_ratio=0.5,
        contexts=[],
        preferred_genres=[],
        excluded_genres=[],
        reference_artists=[],
        excluded_artists=[],
        playlist_length=10,
        source=IntentSource.fallback,
    )
    acoustic = _variant("v-ac", "Parça - Acoustic", frozenset({"acoustic"}))
    live = _variant("v-live", "Parça - Live", frozenset({"live"}))

    result = generate_playlist(
        RecommendationRequest(
            user_profile=PROFILE,
            prompt_intent=calm_intent,
            candidates=[acoustic, live],
            playlist_length=2,
        )
    )
    scores = {item.track.provider_track_id: item.score for item in result.tracks}

    assert scores["v-ac"] > scores["v-live"]


def test_reference_vector_pulls_reference_like_tracks() -> None:
    """Gojira-referanslı istek: metal/sert parçalar referanssız koşuma göre listeye girmeli."""
    ref = {"metal": 1.0, "aggressive": 1.0, "intense": 1.0}
    without = run(make_intent(semantic_tags={"melancholic": 0.4}))
    with_ref = run(make_intent(semantic_tags={"melancholic": 0.4}), reference_vector=ref)

    assert {"metal1", "metal2", "rock2"} & set(with_ref)
    assert with_ref != without


def test_untagged_track_gains_no_vector_from_version_signal() -> None:
    """Etiketsiz sanatçıya ad sezgisinden semantik atfedilmiyor."""
    empty = CandidateTrack(
        provider_track_id="v-bos",
        name="Parça - Live",
        artist_id="bilinmeyen",
        artist_name="Bilinmeyen",
        tags=apply_version_modifiers({}, frozenset({"live"})),
        tag_confidence=0.0,
    )

    assert empty.tags == {}
