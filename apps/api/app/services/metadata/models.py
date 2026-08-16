"""Metadata sağlayıcılarından bağımsız modeller.

MusicBrainz ve Wikidata yanıt şekilleri bu sınırın ötesine geçmez; ileride kaynak
değişirse (Discogs style dump, MetaBrainz lisanslı tag'ler) yalnızca sağlayıcı
implementasyonu değişir (docs/TECH_STACK.md §5.4, §15.23).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class MatchMethod(StrEnum):
    """Sanatçı kimliğinin hangi güçte kurulduğu.

    `MVP §8.4`'ün parça için tanımladığı öncelik sırasının sanatçı düzeyindeki
    karşılığı. `none` bir hata değil: "denedik, çıkmadı" bilgisi de saklanıyor
    (negatif cache), yoksa her senkron aynı sanatçıyı yeniden arar ve MusicBrainz'in
    1 istek/sn bütçesini boşa yakar. `spotify_id` doğrudan sağlayıcı ID eşleşmesidir
    (Wikidata P1902), ad aramasının belirsizliğini taşımaz ve `exact`'ten daha güçlü
    kanıttır.
    """

    exact = "exact"
    scored = "scored"
    spotify_id = "spotify_id"
    none = "none"


class TagSource(StrEnum):
    """Etiketin gözlenmiş mi türetilmiş mi olduğu.

    `MVP §8.4`'ün örnek JSON'unda da bu ayrım var. Faz 4 skorlamada gerçek etiketle
    tahmini ayırt edebilsin diye taşınıyor. `llm` kaynağı Faz 4 sonrası eklendi:
    genre_priors'ın tüm türdaşlara aynı vektörü vermesi ölçüldü (22.354 sanatçı →
    1.082 vektör).
    """

    wikidata = "wikidata"
    derived = "derived"
    # 2026-08-16: sanatçıya özgü mood/energy betimlemesi. `derived`den farkı, tahminin
    # türden değil sanatçının kendisinden gelmesi (spec: llm-sanatci-betimlemesi §5).
    llm = "llm"


@dataclass(frozen=True)
class Tag:
    """Canonical ontology etiketi. Şekli `MVP §8.4`'teki örnekle birebir aynı."""

    value: str
    weight: float
    source: TagSource


@dataclass(frozen=True)
class ArtistRef:
    """Sağlayıcı tarafındaki sanatçı; kimliği henüz çözülmemiş.

    `provider_genres` yalnızca `top_artists` snapshot'larından gelen sanatçılarda dolu:
    parçalardan keşfedilen sanatçılarda Spotify genre vermiyor. Boş olması confidence
    çapraz kontrolünü devre dışı bırakır, cezalandırmaz (spec §6).
    """

    provider: str
    provider_artist_id: str
    name: str
    provider_genres: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ResolvedArtist:
    """Kimlik çözümünün sonucu. `mbid is None` ise eşleşme kurulamadı."""

    mbid: str | None
    name: str
    match_method: MatchMethod
    confidence: float


@dataclass(frozen=True)
class ArtistMetadata:
    """MBID anahtarlı semantik metadata; kullanıcıya değil sanatçıya ait."""

    mbid: str
    name: str
    tags: list[Tag]
    raw_genres: list[str]
    confidence: float
    sources: list[str]
    mapping_version: int


@dataclass(frozen=True)
class EnrichmentJobRecord:
    """Kuyruktan talep edilmiş bir iş.

    `name_hint` işin içinde taşınıyor: işçi MusicBrainz'de bununla arıyor ve snapshot
    tablolarına geri dönmek zorunda kalmıyor.
    """

    id: str
    provider: str
    provider_entity_id: str
    name_hint: str
    attempts: int
    # Sağlayıcının genre listesi; confidence çapraz kontrolü (spec §6) buna dayanıyor.
    # Yalnızca `top_artists` kaynaklı sanatçılarda dolu.
    provider_genres: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CachedArtist:
    """Küresel cache'ten okunmuş sanatçı: benzer-sanatçı aday kaynağının girdisi.

    Kullanıcının dinlediklerine benzeyen sanatçılar bu satırlardan seçilir
    (spec: kullanıcı tanımı 2026-08-15 — "dinlediği sanatçıya benzer
    sanatçılardan şarkılar").
    """

    provider_artist_id: str
    name: str
    tags: dict[str, float]


@dataclass(frozen=True)
class SweepState:
    """Wikidata süpürmesinin kaldığı yer (spec 2026-08-15 §4.6). Tek satır."""

    last_completed_at: datetime | None
    current_slice: int | None
    rows_upserted: int


@dataclass(frozen=True)
class DescribeTarget:
    """LLM betimlemesi için seçilmiş sanatçı: mevcut etiketleriyle birlikte.

    Etiketler taşınıyor çünkü birleştirme kuralı (`describe.merge_tags`) mevcut
    vektörü görmek zorunda — depo ikinci bir okuma yapmasın.
    """

    mbid: str
    name: str
    tags: list[Tag] = field(default_factory=list)
