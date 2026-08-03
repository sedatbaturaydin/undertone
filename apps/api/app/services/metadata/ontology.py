"""Serbest biçimli genre etiketlerini kontrollü ontology'ye çeviren katman.

Tamamen yerel: ağ yok, veritabanı yok, saf fonksiyon. Zenginleştirmenin pahalı kısmı
(ağ çağrıları) ile ucuz kısmı (eşleme) böylece ayrılıyor — eşleme tabloları
iyileştirildiğinde `artist_metadata.raw_genres_json`'dan yeniden eşleme yapılır ve
MusicBrainz/Wikidata'ya bir kez daha çıkılmaz (spec §5, §7).

`packages/domain-data` altındaki JSON'lar tek doğruluk kaynağı: mobil ve Faz 3 de aynı
dosyaları okuyacak, ontology iki yerde tanımlanmaz.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.services.metadata.models import Tag, TagSource

logger = logging.getLogger(__name__)

# Eşleme tablosu her değiştiğinde artar. `artist_metadata.mapping_version` bunu saklıyor;
# eski sürümle yazılmış kayıtlar ağa çıkmadan yeniden eşlenebilir.
MAPPING_VERSION = 1

# Türetilmiş etiket gözlenmiş etiketle aynı ağırlıkta olamaz: genre'dan çıkarılan bir
# duygu tahmindir, gözlem değil (spec §6). Kalibrasyon Faz 4'e ait.
DERIVED_WEIGHT_FACTOR = 0.6

# Gözlenmiş genre etiketinin ağırlığı. Wikidata sayım vermiyor, dolayısıyla ağırlık bir
# varlık sinyali; normalizasyonu Faz 4 yapar.
OBSERVED_WEIGHT = 1.0

_ONTOLOGY_FILE = "music_ontology.v2.json"
_ALIASES_FILE = "tag_aliases.v2.json"
_PRIORS_FILE = "genre_priors.v1.json"

# "Hip-Hop", "  Anatolian rock ", "R&B" → tek biçime indirir. Tire ve alt çizgi boşluğa
# çevriliyor çünkü Wikidata aynı türü iki biçimde de yazabiliyor ("hip hop", "hip-hop").
_SEPARATORS = re.compile(r"[-_/]+")
_WHITESPACE = re.compile(r"\s+")


def normalize(raw: str) -> str:
    lowered = _SEPARATORS.sub(" ", raw.strip().lower())
    return _WHITESPACE.sub(" ", lowered).strip()


@dataclass(frozen=True)
class Ontology:
    dimensions: dict[str, list[str]]
    aliases: dict[str, str]
    priors: dict[str, dict[str, float]]
    fallback_tag: str


@dataclass(frozen=True)
class MappedTags:
    """Eşleme sonucu.

    `unmapped` kasıtlı olarak taşınıyor: bilinmeyen etiketi `other`'a düşürmek eksik
    küratörlüğü gizler. Bu liste hem loglanıyor hem `raw_genres_json` üzerinden
    saklanıyor, tablo ona bakılarak büyütülüyor (spec §7).
    """

    tags: list[Tag] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)
    mapped_ratio: float = 0.0


def _data_dir() -> Path:
    # app/services/metadata/ontology.py → apps/api/app/services/metadata
    # parents: [0]=metadata [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


def _load_json(name: str) -> dict:
    path = _data_dir() / name
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def load_ontology() -> Ontology:
    """Üç JSON dosyasını okur ve tek nesnede birleştirir. Süreç ömrü boyunca cache'li."""
    ontology = _load_json(_ONTOLOGY_FILE)
    aliases = _load_json(_ALIASES_FILE)
    priors = _load_json(_PRIORS_FILE)
    return Ontology(
        dimensions={k: list(v) for k, v in ontology["dimensions"].items()},
        # Alias anahtarları dosyada normalize yazılmış olsa da burada bir kez daha
        # normalize ediliyor: elle bakım yapılan bir tabloda "hip-hop" yazılması an
        # meselesi ve sessizce eşleşmemesi teşhis edilmesi zor bir hata olurdu.
        aliases={normalize(k): v for k, v in aliases["aliases"].items()},
        priors={k: dict(v) for k, v in priors["priors"].items()},
        fallback_tag=ontology["fallback_tag"],
    )


@lru_cache(maxsize=1)
def canonical_tags() -> frozenset[str]:
    """Tüm boyutlardaki canonical etiketlerin birleşimi."""
    ontology = load_ontology()
    return frozenset(tag for tags in ontology.dimensions.values() for tag in tags)


def map_genres(raw_genres: list[str] | tuple[str, ...]) -> MappedTags:
    """Ham genre etiketlerini canonical ontology etiketlerine çevirir.

    Gözlenmiş genre'lar `OBSERVED_WEIGHT` ile, onlardan türeyen mood/energy etiketleri
    `DERIVED_WEIGHT_FACTOR` ile zayıflatılmış prior ağırlığıyla döner. Aynı etiket hem
    gözlenmiş hem türetilmişse gözlenmiş kazanır: tahmin, gözlemin yerini almaz.
    """
    ontology = load_ontology()

    observed: dict[str, float] = {}
    unmapped: list[str] = []
    seen_raw: set[str] = set()

    for raw in raw_genres:
        key = normalize(raw)
        if not key or key in seen_raw:
            # Aynı ham etiket iki kez gelirse oranı bozmasın; Wikidata tekrar döndürebiliyor.
            continue
        seen_raw.add(key)
        canonical = ontology.aliases.get(key)
        if canonical is None:
            unmapped.append(raw)
            continue
        observed[canonical] = OBSERVED_WEIGHT

    derived: dict[str, float] = {}
    for genre in observed:
        for target, weight in ontology.priors.get(genre, {}).items():
            if target in observed:
                continue
            # Birden çok genre aynı duyguyu ima ediyorsa en güçlü ima kazanır; toplamak
            # iki zayıf sinyali bir güçlü sinyalden büyük gösterirdi.
            derived[target] = max(derived.get(target, 0.0), weight)

    tags = [Tag(value=v, weight=w, source=TagSource.wikidata) for v, w in sorted(observed.items())]
    tags += [
        Tag(value=v, weight=w * DERIVED_WEIGHT_FACTOR, source=TagSource.derived)
        for v, w in sorted(derived.items())
    ]

    total = len(seen_raw)
    mapped_ratio = (total - len(unmapped)) / total if total else 0.0

    if unmapped:
        # Hangi etiketlerin tabloya eklenmesi gerektiği ancak böyle görünür oluyor.
        logger.info(
            "Ontology eşlemesi dışında kalan genre'lar: %s", Counter(unmapped).most_common()
        )

    return MappedTags(tags=tags, unmapped=unmapped, mapped_ratio=mapped_ratio)
