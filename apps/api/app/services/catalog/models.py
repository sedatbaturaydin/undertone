"""Katalog çözümlemesinin sağlayıcıdan bağımsız modelleri.

Spotify arama yanıtları bu sınırın ötesine geçmez (docs/TECH_STACK.md §5.4).

Dört tip, dört farklı iş için — birleştirmek cazip ama her biri farklı yöne akıyor:
`CatalogQuery` sağlayıcıya gider, `TrackRef` çözümleyiciye girer, `CatalogMatch`
veritabanına yazılır, `Resolution` çağırana döner.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class CatalogMatchMethod(StrEnum):
    """Katalog kimliğinin hangi güçte kurulduğu.

    `MVP §8.4`'ün eşleştirme öncelik sırasıyla birebir. `none` bir hata değil:
    "denedik, çıkmadı" da saklanıyor (negatif cache), yoksa her export aynı çözümsüz
    parçalar için yeniden arama yapardı.
    """

    provider_id = "provider_id"
    isrc = "isrc"
    search = "search"
    none = "none"


@dataclass(frozen=True)
class CatalogQuery:
    """Sağlayıcıya giden arama isteği. `isrc` doluysa diğer alanlar yok sayılır."""

    track_name: str | None = None
    artist_name: str | None = None
    isrc: str | None = None
    genre: str | None = None


@dataclass(frozen=True)
class TrackRef:
    """Çözümlenecek parça. Merdivenin hangi adımından başlanacağını alanları belirler."""

    track_name: str
    artist_name: str
    provider_track_id: str | None = None
    isrc: str | None = None
    duration_ms: int | None = None


@dataclass(frozen=True)
class CatalogMatch:
    """Cache satırı. `provider_track_id is None` negatif cache demek.

    `confidence` her durumda "ulaşılan en iyi puan": `match_method` `none` olduğunda
    bu **reddedilen** puandır (hiç aday çıkmadıysa `None`). Ayrı bir kolon açılmadı,
    çünkü iki alan da aynı şeyi ölçüyor ve eşik kalibrasyonunda ikisi de gerekiyor.
    """

    lookup_key: str
    provider_track_id: str | None
    match_method: CatalogMatchMethod
    confidence: float | None = None
    isrc: str | None = None
    duration_ms: int | None = None
    track_name: str | None = None
    artist_name: str | None = None


@dataclass(frozen=True)
class Resolution:
    """Çözümleyicinin çağırana döndürdüğü sonuç.

    `reason` yalnızca çözülemediğinde dolu: `"no_match"` (aday çıkmadı),
    `"low_confidence"` (aday eşiği geçemedi), `"deadline"` (süre doldu, denenmedi),
    `"provider_error"` (o parçanın çağrısı hata verdi). Cache satırından ayrı bir tip:
    son iki sonuç **saklanmıyor**, sonraki denemede yeniden denenmesi gerekiyor.
    """

    ref: TrackRef
    provider_track_id: str | None
    match_method: CatalogMatchMethod
    confidence: float | None = None
    reason: str | None = None
