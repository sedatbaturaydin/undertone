"""LLM sanatçı betimlemesinin saf katmanı.

Ağ yok, DB yok, deterministik — `ontology.py` ile aynı ilke: pahalı kısım (LLM
çağrısı) ile ucuz kısım (şema, eşik, birleştirme) ayrı test edilebilsin.

Neden var: `genre_priors` mood etiketlerini TÜRDEN türetiyor, dolayısıyla tek
Wikidata genre'ı "indie rock" olan her sanatçı aynı vektörü alıyor. Ölçüm
(2026-08-16): 22.354 sanatçı, 1.082 farklı vektör; Snail Mail ile Greenskeepers
birebir aynı. Bu modül sanatçıya ÖZGÜ mood/energy etiketlerini üretir.

Uydurmaya karşı koruma burada yaşıyor: hedef kitle tam da niş sanatçılar, yani
modelin tanımama ihtimalinin en yüksek olduğu küme. "Sinyal yok"u "kendinden
emin yanlış sinyal"e çevirmek şu ankinden kötü olurdu.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.services.metadata.models import Tag, TagSource
from app.services.metadata.ontology import load_ontology

logger = logging.getLogger(__name__)

_CONFIG_FILE = "llm_describe.v1.json"

# Yalnızca bu iki düzey etiket yazdırır; low/unknown negatif cache'e gider (spec §4).
WRITES_TAGS = frozenset({"high", "medium"})

_FAMILIARITY_LEVELS = ["high", "medium", "low", "unknown"]

SYSTEM_PROMPT = (
    "You describe the MOOD and ENERGY of music artists for a recommendation engine.\n"
    "You are given a list of artists (id + name). For each one, return the qualities "
    "that distinguish THAT artist from others in the same genre.\n"
    "Rules:\n"
    "- Only use tags from the allowed list. Pick the few that are most characteristic; "
    "listing many weak ones is worse than listing two strong ones.\n"
    "- weight in [0,1] means how central that quality is to the artist's sound.\n"
    "- familiarity says how well you actually know this artist: 'high' if you know "
    "their music, 'medium' if you know of them, 'low' if you are mostly inferring "
    "from the name or genre, 'unknown' if you do not know them at all.\n"
    "- If you are not sure, say 'low' or 'unknown'. DO NOT GUESS: an honest "
    "'unknown' is more useful to us than an invented description, and low/unknown "
    "answers are discarded rather than penalised.\n"
    "- rationale: one short sentence saying what the artist actually sounds like. "
    "This is read by humans auditing the data.\n"
    "- Return every artist you were given, in the same order, with their id unchanged."
)


def _data_dir() -> Path:
    # parents: [0]=metadata [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def describe_config() -> dict:
    return json.loads((_data_dir() / _CONFIG_FILE).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def describable_tags() -> frozenset[str]:
    """Yalnızca mood ve energy: genre'da Wikidata daha iyi kaynak, context sanatçı
    düzeyinde anlamsız (spec §5)."""
    dims = load_ontology().dimensions
    return frozenset(dims["mood"]) | frozenset(dims["energy"])


@dataclass(frozen=True)
class ArtistDescription:
    """Tek sanatçının betimlemesi. `tags` boşsa eşik geçilmedi (negatif cache)."""

    mbid: str
    familiarity: str
    rationale: str
    tags: list[Tag] = field(default_factory=list)
    # Modelin ham çıktısı: ontoloji büyüdüğünde LLM'e tekrar çıkmadan yeniden
    # eşleyebilmek için saklanıyor (`raw_genres_json`'ın kurduğu desen).
    raw: dict = field(default_factory=dict)


@lru_cache(maxsize=1)
def describe_json_schema() -> dict:
    """Strict JSON şeması; etiket enum'u çalışma anında ontolojiden kurulur."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "artists": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "mbid": {"type": "string"},
                        "familiarity": {"type": "string", "enum": list(_FAMILIARITY_LEVELS)},
                        "rationale": {"type": "string"},
                        "tags": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "tag": {
                                        "type": "string",
                                        "enum": sorted(describable_tags()),
                                    },
                                    "weight": {"type": "number"},
                                },
                                "required": ["tag", "weight"],
                            },
                        },
                    },
                    "required": ["mbid", "familiarity", "rationale", "tags"],
                },
            }
        },
        "required": ["artists"],
    }


def _clamp(value: object) -> float:
    try:
        return max(0.0, min(float(value), 1.0))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def to_artist_descriptions(
    raw: dict, *, requested: dict[str, str]
) -> list[ArtistDescription]:
    """Model yanıtını doğrular ve eşiği uygular.

    `requested` = {mbid: ad}. İstenmeyen mbid'ler atılır: model uydurduğu bir
    kimliği cache'e yazdıramamalı. Ontoloji dışı etiketler de atılır (enum'lu
    şemada normalde ölü yol; savunma olarak duruyor — 2D'nin dersi).
    """
    config = describe_config()
    weights = config["familiarity_weights"]
    max_tags = int(config["max_tags_per_artist"])
    allowed = describable_tags()

    results: list[ArtistDescription] = []
    seen: set[str] = set()
    for entry in (raw.get("artists") or []) if isinstance(raw, dict) else []:
        if not isinstance(entry, dict):
            continue
        mbid = str(entry.get("mbid", ""))
        if mbid not in requested or mbid in seen:
            continue
        seen.add(mbid)
        familiarity = str(entry.get("familiarity", "unknown"))
        if familiarity not in _FAMILIARITY_LEVELS:
            familiarity = "unknown"
        rationale = str(entry.get("rationale") or "")[:500]

        tags: list[Tag] = []
        if familiarity in WRITES_TAGS:
            factor = float(weights[familiarity])
            for item in entry.get("tags", []) or []:
                if not isinstance(item, dict):
                    continue
                value = str(item.get("tag", ""))
                if value not in allowed:
                    logger.info("Betimlemede ontoloji dışı etiket atıldı: %s", value)
                    continue
                weight = _clamp(item.get("weight")) * factor
                if weight > 0.0:
                    tags.append(Tag(value=value, weight=weight, source=TagSource.llm))
            # En güçlüler kalsın: model uzun ve zayıf liste verirse vektör bulanır.
            tags = sorted(tags, key=lambda t: (-t.weight, t.value))[:max_tags]

        results.append(
            ArtistDescription(
                mbid=mbid,
                familiarity=familiarity,
                rationale=rationale,
                tags=tags,
                raw=entry,
            )
        )
    return results


def merge_tags(existing: list[Tag], llm_tags: list[Tag]) -> list[Tag]:
    """Spec §5 öncelik kuralı.

    Wikidata gözlenmiş etiketler korunur (doğrulanabilir gerçek tahminle
    değişmez); o sanatçının TÜRETİLMİŞ mood/energy etiketleri tamamen düşer
    (prior "indie rock ise muhtemelen driving" der, LLM sanatçının kendisini
    betimler); LLM etiketleri eklenir.

    `llm_tags` boşsa hiçbir şey değişmez: elde daha iyisi yokken türetilmiş
    tahmini atmak sanatçıyı etiketsiz bırakırdı.
    """
    if not llm_tags:
        return list(existing)

    kept = [t for t in existing if t.source is not TagSource.derived]
    observed = {t.value for t in kept}
    merged = list(kept)
    merged += [t for t in llm_tags if t.value not in observed]
    return merged


def merge_stored_llm_tags(
    incoming: list[Tag], *, mbid: str, name: str, descriptors: dict | None
) -> list[Tag]:
    """Saklanan ham betimlemeyi gelen vektöre yeniden uygular.

    Neden var: `artist_metadata` satırına iki ayrı yazar dokunuyor — Wikidata
    süpürmesi (haftalık, elinde yalnızca genre var) ve LLM betimleyicisi. Süpürme
    `tags_json`'ı koşulsuz ezdiği için 2026-08-22'de doldurmanın tamamını sildi
    (farklı vektör 3.890 → 1.249). Betimleyiciler ayrı kolonda durduğundan
    yazarken yeniden birleştirmek yeterli; LLM'e yeniden çıkmak gerekmiyor.

    `llm_descriptors_json` HAM model yanıtını tutar — bilinirlik faktörü
    uygulanmamış, ontoloji süzgecinden geçmemiş. Bu yüzden yeniden üretim
    `to_artist_descriptions`'tan geçmek zorunda: `low`/`unknown` bilinirlikte
    etiket yazılmaması (uydurmaya karşı koruma) ve `max_tags` orada yaşıyor.
    """
    if not descriptors:
        return list(incoming)
    described = to_artist_descriptions({"artists": [descriptors]}, requested={mbid: name})
    if not described:
        return list(incoming)
    return merge_tags(incoming, described[0].tags)


def is_low_resolution(tags: list[Tag], *, min_distinct: int) -> bool:
    """Sanatçı betimleme hedefi mi (spec §3).

    "Ayırt edici" = `derived` OLMAYAN etiket. Türetilmişler tanım gereği tüm
    türdaşlarda aynı olduğundan çözünürlüğe katkı vermez; sayıma girselerdi
    Snail Mail (1 gözlenmiş + 2 türetilmiş) zengin görünürdü.
    """
    distinct = sum(1 for t in tags if t.source is not TagSource.derived)
    return distinct < min_distinct
