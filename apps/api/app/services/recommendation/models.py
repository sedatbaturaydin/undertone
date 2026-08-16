"""Öneri motorunun sağlayıcıdan bağımsız veri modelleri (TECH_STACK §5.4).

Spotify yanıt şekilleri buraya girmez; 4B aday üretirken bu tiplere çevirir.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.intent import PromptIntent


@dataclass(frozen=True)
class CandidateTrack:
    """Puanlanacak aday parça.

    `tags` **sanatçı düzeyinde**: 2C yalnızca sanatçı zenginleştirmesi yapıyor, yani
    aynı sanatçının sakin ve sert parçası aynı semantik vektörü taşıyor. Gerçek bir
    hassasiyet kaybı; telafisi novelty_fit'in parça düzeyinde, affinity'nin ise aday
    üretiminde çalışması (spec §4).
    """

    provider_track_id: str
    name: str
    artist_id: str
    artist_name: str
    album_name: str | None = None
    duration_ms: int | None = None
    isrc: str | None = None
    # V2 spec §8: adayın hangi kaynaktan geldiği (CandidateSource değeri). Saf katman
    # enum'u İTHAL ETMEZ (bağımlılık yönü generation -> recommendation); "unknown"
    # yalnızca test/eski-yol kurulumları için.
    source_type: str = "unknown"
    tags: dict[str, float] = field(default_factory=dict)
    # 2C'nin sanatçı metadata confidence'ı; etiketsiz parçada 0.
    tag_confidence: float = 0.0


@dataclass(frozen=True)
class UserProfile:
    """Snapshot'lardan türetilen kullanıcı zevki. `profile.build_profile` üretir."""

    taste_vector: dict[str, float] = field(default_factory=dict)
    artist_affinity: dict[str, float] = field(default_factory=dict)
    # nearest_artist_similarity için: sanatçı -> etiket vektörü
    artist_tag_vectors: dict[str, dict[str, float]] = field(default_factory=dict)
    known_track_ids: frozenset[str] = frozenset()
    known_artist_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ScoredTrack:
    """Puanlanmış aday. `components` açıklama ve hata ayıklama için taşınıyor —
    skorun neden o olduğu görünmezse kalibrasyon yapılamaz."""

    track: CandidateTrack
    score: float
    components: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RecommendationRequest:
    user_profile: UserProfile
    prompt_intent: PromptIntent
    candidates: list[CandidateTrack]
    playlist_length: int
    # V2 spec §15: referans sanatçı vektörü prompt'a KARIŞMAZ, bağımsız skorlanır.
    # Boş dict = referanssız istek; pipeline cache'ten çözer, saf katman yalnızca okur.
    reference_vector: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RecommendationResult:
    tracks: list[ScoredTrack]
    # Şeffaflık: elenen aday sayısı, filtre kırılımı, sebep kodu, gevşetilen kısıtlar.
    metadata: dict[str, object] = field(default_factory=dict)
