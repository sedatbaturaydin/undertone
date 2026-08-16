"""LLM'e giden JSON Schema ve yanıtın PromptIntent'e dönüşümü.

Şemanın enum'ları çalışma anında music_ontology.v2.json'dan kurulur — ontology
değişince şema kendiliğinden değişir, iki kopya ayrışamaz (spec §3).

Strict modun iki kısıtı şekli belirliyor: serbest sözlük yasak (additionalProperties
false zorunlu) → semantic_tags {tag, weight, source} dizisi; tüm alanlar zorunlu →
opsiyonel playlist_length "integer | null". Sayısal min/max strict modda ZORLANMAZ;
kıskaçlama bu yüzden dönüşümde yapılır.

semantic_tags dizisinin her ögesi {tag, weight, source} taşır: source "explicit"
(kullanıcı doğrudan söyledi) ya da "inferred" (model çıkarım yaptı) olur; inferred
etiketler dönüşümde iskonto edilir (bkz. inferred_semantic_multiplier).
"""

from __future__ import annotations

import logging
from functools import lru_cache

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.llm.errors import LLMResponseInvalid
from app.services.metadata.ontology import canonical_tags, load_ontology, normalize
from app.services.recommendation.config import scoring_config

logger = logging.getLogger(__name__)

MAX_ARTISTS = 10
MAX_ARTIST_CHARS = 100

SYSTEM_PROMPT = (
    "You turn a music playlist request into a structured intent object.\n"
    "The request may be in Turkish or English.\n"
    "Rules:\n"
    "- Never invent artists or exclusions the user did not express.\n"
    "- semantic_tags weights are in [0,1] and mean how central that quality is "
    "to the request.\n"
    "- Each semantic tag carries source: 'explicit' when the user literally "
    "expressed that quality, 'inferred' when you are adding an association. "
    "Inferred tags are discounted downstream, so do not inflate their weights.\n"
    # 2026-08-16 (V2 spec §2.2): mood -> genre cikarimi kaldirildi. 2026-08-15'te
    # genre aramasini beslemek icin eklenmisti; o kaynak kalkti (98103b9) ve boslugu
    # benzer-sanatci tohumlari + JIT etiketleme dolduruyor. Cikarim "agresif ama
    # metal istemiyorum" gibi isteklere yanlis genre enjekte ediyordu.
    # 2026-08-16 canlı golden: kural yalnızca mood/enerji çıkarımını yasaklıyordu,
    # model referans SANATÇIDAN çıkardı ("bcnr" -> alternative, indie_rock).
    # Spec §4.2: referansın genre'ı reference_fit'in işi, preferred_genres'e yazılmaz.
    "- preferred_genres: ONLY genres the user literally typed as a genre word. "
    "Do NOT infer genres from anything else — not from mood or energy (a mood "
    "word like aggressive, calm, dreamy is not a genre), and not from a "
    "referenced artist or song (naming an artist is NOT naming their genre; "
    "the reference is handled separately downstream). Leave the list empty "
    "when the user names no genre.\n"
    "- excluded_genres only if the user explicitly ruled a style out.\n"
    "- negative_semantics: qualities the user explicitly does NOT want "
    "('ama dramatik olmasin' -> a negative tag). Never invent negatives. These "
    "soften the score; use excluded_genres/excluded_artists only for outright bans.\n"
    # 2026-08-16: kullanıcı kısaltma yazıyor ("bcnr") ve ad çözümü birebir eşleşme
    # kullandığı için referans boşa düşüyordu; ayrıca şarkı adları sanatçı sanılıyordu.
    "- reference_artists / excluded_artists only if the user named them. Write "
    "canonical full artist names (expand abbreviations: 'bcnr' -> 'Black Country, "
    "New Road'). A referenced SONG title is not an artist; put the song's own "
    "MOOD and character into semantic_tags (how it feels: intense, tender, "
    "chaotic...), not the genre labels of the artist who recorded it.\n"
    "- playlist_length only if the user asked for a specific track count, "
    "otherwise null.\n"
    # 2026-08-15: tek tip sert/sakin isteklerde model yükselen eğri üretiyordu ve
    # sıralama listeye prompt'un TERSİ parçalarla başlıyordu (sert istekte slowcore
    # açılışı). Eğri ancak kullanıcı bir seyir tarif ettiyse eğimli olmalı.
    "- intensity_curve describes how the playlist's energy should move from "
    "start to end. For a uniformly intense or uniformly calm request use a FLAT "
    "curve at the matching level (aggressive -> flat around 0.8-0.9, calm -> "
    "flat around 0.2-0.3); use rising or falling shapes only when the user "
    "describes a progression.\n"
    "- discovery_ratio is how much the user wants unfamiliar music."
)


def _enum_array(values: list[str]) -> dict:
    return {"type": "array", "items": {"type": "string", "enum": list(values)}}


@lru_cache(maxsize=1)
def intent_json_schema() -> dict:
    dims = load_ontology().dimensions
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "semantic_tags": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "tag": {"type": "string", "enum": sorted(canonical_tags())},
                        "weight": {"type": "number"},
                        # V2 spec §4.1: kullanıcının yazdığı ile modelin eklediği
                        # çağrışım ayrışsın diye zorunlu alan.
                        "source": {"type": "string", "enum": ["explicit", "inferred"]},
                    },
                    "required": ["tag", "weight", "source"],
                },
            },
            "negative_semantics": {
                # semantic_tags ile aynı {tag, weight} şekli; source yok — negatif
                # tanım gereği explicit'tir, model negatif icat edemez.
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "tag": {"type": "string", "enum": sorted(canonical_tags())},
                        "weight": {"type": "number"},
                    },
                    "required": ["tag", "weight"],
                },
            },
            "intensity_curve": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "shape": {
                        "type": "string",
                        "enum": [shape.value for shape in IntensityShape],
                    },
                },
                "required": ["start", "end", "shape"],
            },
            "discovery_ratio": {"type": "number"},
            "preferred_genres": _enum_array(dims["genre"]),
            "excluded_genres": _enum_array(dims["genre"]),
            "reference_artists": {"type": "array", "items": {"type": "string"}},
            "excluded_artists": {"type": "array", "items": {"type": "string"}},
            "playlist_length": {"type": ["integer", "null"]},
        },
        "required": [
            "semantic_tags",
            "negative_semantics",
            "intensity_curve",
            "discovery_ratio",
            "preferred_genres",
            "excluded_genres",
            "reference_artists",
            "excluded_artists",
            "playlist_length",
        ],
    }


def _clamp(value: object, lo: float = 0.0, hi: float = 1.0) -> float:
    try:
        return max(lo, min(float(value), hi))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return lo


def _canonical_tag(raw_tag: str) -> str | None:
    """Kanonik ise aynen; değilse alias'tan; o da yoksa None (çağıran atar-loglar)."""
    if raw_tag in canonical_tags():
        return raw_tag
    return load_ontology().aliases.get(normalize(raw_tag))


def _tags_to_dict(items: object) -> dict[str, float]:
    multiplier = float(scoring_config()["prompt"]["inferred_semantic_multiplier"])
    tags: dict[str, float] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        raw_tag = str(item.get("tag", ""))
        canonical = _canonical_tag(raw_tag)
        if canonical is None:
            # Sessiz 'other' yok: ontology dosyasının kendi ilkesi. Eşlenemeyen etiket
            # görünür kalmalı ki alias tablosuna eklenmesi gerektiği anlaşılsın.
            logger.warning("Ontology dışı etiket atıldı: %s", raw_tag)
            continue
        weight = _clamp(item.get("weight"))
        # İskonto parse'ta (V2 spec §4.1): PromptIntent düz dict kalır. Alan yoksa
        # explicit varsayılır — eski kayıtların davranışı değişmesin.
        if item.get("source") == "inferred":
            weight *= multiplier
        # Yinelenen etikette en yüksek ağırlık kazanır (spec §4 sapma 3).
        tags[canonical] = max(tags.get(canonical, 0.0), weight)
    return tags


def _clean_artists(items: object) -> list[str]:
    cleaned: list[str] = []
    for item in items if isinstance(items, list) else []:
        name = str(item).strip()[:MAX_ARTIST_CHARS]
        if name:
            cleaned.append(name)
        if len(cleaned) >= MAX_ARTISTS:
            break
    return cleaned


def _known_values(items: object, allowed: list[str]) -> list[str]:
    seen: list[str] = []
    for item in items if isinstance(items, list) else []:
        if item in allowed and item not in seen:
            seen.append(item)
    return seen


def to_prompt_intent(raw: dict, *, default_length: int) -> PromptIntent:
    """LLM yanıtını doğrular ve `PromptIntent`'e çevirir.

    Enum'lu şema sayesinde çoğu dal normalde ölü; yine de uygulanır çünkü "model
    şemaya uydu" varsayımı dış sisteme ait (2D'nin dersi).
    """
    if not isinstance(raw, dict):
        raise LLMResponseInvalid("yanıt bir JSON nesnesi değil")

    try:
        curve_raw = raw["intensity_curve"]
        shape_raw = str(curve_raw.get("shape", ""))
        try:
            shape = IntensityShape(shape_raw)
        except ValueError:
            logger.warning("Bilinmeyen intensity shape, flat'e düşüldü: %s", shape_raw)
            shape = IntensityShape.flat

        length_raw = raw.get("playlist_length")
        length = int(length_raw) if length_raw is not None else default_length
        dims = load_ontology().dimensions

        return PromptIntent(
            semantic_tags=_tags_to_dict(raw["semantic_tags"]),
            # raw.get, raw[...] DEĞİL: eski kayıtlı yanıtlar (ör. tests/golden_prompts.jsonl)
            # alanı taşımıyor; KeyError tüm yanıtı LLMResponseInvalid'e düşürürdü.
            negative_semantics=_tags_to_dict(raw.get("negative_semantics", [])),
            intensity_curve=IntensityCurve(
                start=_clamp(curve_raw.get("start")),
                end=_clamp(curve_raw.get("end")),
                shape=shape,
            ),
            discovery_ratio=_clamp(raw["discovery_ratio"]),
            preferred_genres=_known_values(raw["preferred_genres"], dims["genre"]),
            excluded_genres=_known_values(raw["excluded_genres"], dims["genre"]),
            reference_artists=_clean_artists(raw["reference_artists"]),
            excluded_artists=_clean_artists(raw["excluded_artists"]),
            playlist_length=max(10, min(length, 50)),
            source=IntentSource.openai,
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise LLMResponseInvalid(f"yanıt şemaya uydurulamadı: {exc}") from exc
