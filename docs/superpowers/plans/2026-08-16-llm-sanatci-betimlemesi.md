# LLM Sanatçı Betimlemesi Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sanatçıya özgü mood/energy etiketlerini LLM'den alıp cache'in çözünürlüğünü artırmak; bugün 22.354 sanatçı yalnızca 1.082 farklı vektöre sığıyor ve Snail Mail ile Greenskeepers motor için aynı nokta.

**Architecture:** Saf bir betimleme katmanı (`metadata/describe.py` — şema, eşik, birleştirme kuralı; ağ yok), `llm/openai.py` içinde kardeş bir istemci (`OpenAIArtistDescriber`), ve işçinin boşta kalma zincirine eklenen bir doldurma turu. Wikidata genre'ları korunur; yalnızca genre'dan türetilmiş mood/energy etiketleri LLM çıktısıyla değişir.

**Tech Stack:** Python 3.12, httpx (yeni bağımlılık yok), Alembic, pytest, pyright. OpenAI chat completions + strict JSON schema.

**Spec:** `docs/superpowers/specs/2026-08-16-llm-sanatci-betimlemesi-design.md`

## Global Constraints

- `metadata/describe.py` SAF: ağ yok, DB yok, deterministik (`metadata/ontology.py` ile aynı ilke).
- LLM yalnızca **mood ve energy** boyutlarında etiket üretir; genre ve context şemadan dışlanır (spec §5).
- Şema enum'ları çalışma anında ontolojiden kurulur; ontoloji ile şema iki kopya olamaz (`llm/schema.py` deseni).
- Familiarity eşiği: `high` → ağırlık ×1.0, `medium` → ×0.7, `low`/`unknown` → **etiket yazılmaz**, negatif cache'e yazılır (spec §4).
- Öncelik: Wikidata gözlenmiş etiketler korunur → türetilmiş (`derived`) etiketler düşer → LLM etiketleri eklenir (spec §5).
- Betimleyici istisna fırlatmaz: hata → boş sonuç + log (zenginleştirme hattının mevcut ilkesi).
- Varsayılan KAPALI (`LLM_DESCRIBE_ENABLED=false`), süpürme deseniyle aynı.
- Loglamada kullanıcı metni yok; model, token, süre, sonuç loglanır (TECH_STACK §6.5).
- Yorum/docstring dili Türkçe; commit mesajları ASCII Türkçe.
- Her task sonunda `apps/api` içinden `.venv\Scripts\python.exe -m pytest tests -q` yeşil ve pyright'ta yeni hata yok (baseline ~141, her yeni test dosyası +1 ortam kaynaklı import hatası ekler).

## Plan kararları

1. **Ayar yeri ikiye bölünür** — işletim düğmeleri (`enabled`, `batch_size`, `daily_limit`, `min_distinct_tags`) `.env`/`Settings`'e (süpürmenin `wikidata_sweep_*` deseni); kalite/kalibrasyon düğmeleri (familiarity ağırlıkları) `packages/domain-data/llm_describe.v1.json`'a (scoring_config deseni).
2. **`ArtistMetadata` dataclass'ı büyütülmez.** LLM alanları depo düzeyinde yaşar: yeni kolonlar ayrı metotlarla yazılır/okunur. Gerekçe: `ArtistMetadata` zenginleştirme hattının çıktı tipi; LLM alanlarını oraya koymak her `save_metadata` çağıranını ilgilendirmeyen alan taşımaya zorlardı.
3. **Negatif cache tüm gruba yazılır** — eşiği geçemeyenler dahil. Aksi halde her tur aynı bilinmeyen sanatçıları yeniden sorar.

---

### Task 1: Saf betimleme katmanı

**Files:**
- Create: `apps/api/app/services/metadata/describe.py`
- Create: `packages/domain-data/llm_describe.v1.json`
- Modify: `apps/api/app/services/metadata/models.py` (`TagSource.llm`)
- Test (Create): `apps/api/tests/test_metadata_describe.py`

**Interfaces:**
- Consumes: `load_ontology()`, `canonical_tags()` (`metadata/ontology.py`); `Tag`, `TagSource` (`metadata/models.py`)
- Produces (sonraki task'lar bunlara güvenir):
  - `TagSource.llm = "llm"`
  - `describe_json_schema() -> dict`
  - `SYSTEM_PROMPT: str`
  - `ArtistDescription` dataclass: `mbid: str`, `familiarity: str`, `rationale: str`, `tags: list[Tag]`, `raw: dict`
  - `to_artist_descriptions(raw: dict, *, requested: dict[str, str]) -> list[ArtistDescription]` — `requested` = `{mbid: name}`; şemada olmayan/eşleşmeyen mbid'ler atılır
  - `merge_tags(existing: list[Tag], llm_tags: list[Tag]) -> list[Tag]`
  - `is_low_resolution(tags: list[Tag], *, min_distinct: int) -> bool`
  - `WRITES_TAGS: frozenset[str]` = `{"high", "medium"}`

- [ ] **Step 1: Failing testleri yaz** — `tests/test_metadata_describe.py`:

```python
"""Saf betimleme katmanı: şema, eşik, birleştirme kuralı.

Ağsız ve deterministik (ontology.py ile aynı ilke). Uydurmaya karşı korumanın
(familiarity eşiği) ve öncelik kuralının yaşadığı tek yer burası.
"""

from __future__ import annotations

from app.services.metadata.describe import (
    SYSTEM_PROMPT,
    describe_json_schema,
    is_low_resolution,
    merge_tags,
    to_artist_descriptions,
)
from app.services.metadata.models import Tag, TagSource
from app.services.metadata.ontology import load_ontology


def test_schema_only_exposes_mood_and_energy_tags() -> None:
    """Spec §5: genre'da Wikidata daha iyi kaynak, context sanatçı düzeyinde anlamsız."""
    dims = load_ontology().dimensions
    enum = describe_json_schema()["properties"]["artists"]["items"]["properties"][
        "tags"
    ]["items"]["properties"]["tag"]["enum"]

    assert set(enum) == set(dims["mood"]) | set(dims["energy"])
    assert not set(enum) & set(dims["genre"])


def test_schema_is_strict_compatible() -> None:
    """Strict mod: her nesnede additionalProperties=false ve tüm alanlar required."""

    def walk(node: dict) -> None:
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for child in node["properties"].values():
                walk(child)
        if "items" in node:
            walk(node["items"])

    walk(describe_json_schema())


def test_system_prompt_permits_not_knowing() -> None:
    """Uydurmaya karşı ilk savunma metinde: bilmemek geçerli bir cevap."""
    assert "unknown" in SYSTEM_PROMPT
    assert "do not guess" in SYSTEM_PROMPT.lower()


def raw_payload(**overrides) -> dict:
    artist = {
        "mbid": "m-1",
        "familiarity": "high",
        "rationale": "Fısıltılı vokal, lo-fi indie rock.",
        "tags": [{"tag": "intimate", "weight": 0.9}, {"tag": "melancholic", "weight": 0.7}],
    }
    artist.update(overrides)
    return {"artists": [artist]}


def test_high_familiarity_writes_tags_at_full_weight() -> None:
    result = to_artist_descriptions(raw_payload(), requested={"m-1": "Snail Mail"})

    assert len(result) == 1
    assert result[0].familiarity == "high"
    assert {t.value: t.weight for t in result[0].tags} == {
        "intimate": 0.9,
        "melancholic": 0.7,
    }
    assert all(t.source is TagSource.llm for t in result[0].tags)


def test_medium_familiarity_scales_weights_down() -> None:
    result = to_artist_descriptions(
        raw_payload(familiarity="medium"), requested={"m-1": "Snail Mail"}
    )

    assert [round(t.weight, 4) for t in result[0].tags] == [0.63, 0.49]


def test_low_and_unknown_write_no_tags() -> None:
    """Spec §4: bilmediğini yazmaz ama DENENDİ olarak döner (negatif cache)."""
    for level in ("low", "unknown"):
        result = to_artist_descriptions(
            raw_payload(familiarity=level), requested={"m-1": "Kimse"}
        )

        assert len(result) == 1, level
        assert result[0].tags == [], level
        assert result[0].familiarity == level


def test_unrequested_or_unmappable_entries_are_dropped() -> None:
    """Model istenmeyen bir mbid ya da ontoloji dışı etiket uydurursa sessizce girmez."""
    payload = {
        "artists": [
            {"mbid": "yabanci", "familiarity": "high", "rationale": "x", "tags": []},
            {
                "mbid": "m-1",
                "familiarity": "high",
                "rationale": "x",
                "tags": [{"tag": "intimate", "weight": 0.8}, {"tag": "vaporwave", "weight": 0.9}],
            },
        ]
    }

    result = to_artist_descriptions(payload, requested={"m-1": "Snail Mail"})

    assert [d.mbid for d in result] == ["m-1"]
    assert [t.value for t in result[0].tags] == ["intimate"]


def test_merge_keeps_observed_drops_derived_adds_llm() -> None:
    """Spec §5 öncelik kuralı — bu işin bütün kalitesi buradan geliyor."""
    existing = [
        Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
        Tag(value="driving", weight=0.3, source=TagSource.derived),
        Tag(value="melancholic", weight=0.18, source=TagSource.derived),
    ]
    llm = [
        Tag(value="intimate", weight=0.9, source=TagSource.llm),
        Tag(value="melancholic", weight=0.7, source=TagSource.llm),
    ]

    merged = {t.value: (t.source, t.weight) for t in merge_tags(existing, llm)}

    assert merged["indie_rock"] == (TagSource.wikidata, 1.0)
    assert "driving" not in merged
    assert merged["melancholic"] == (TagSource.llm, 0.7)
    assert merged["intimate"] == (TagSource.llm, 0.9)


def test_merge_prefers_observation_over_llm_on_conflict() -> None:
    """Gözlem tahmini yener: aynı etiket iki kaynakta ise wikidata kalır."""
    existing = [Tag(value="calm", weight=1.0, source=TagSource.wikidata)]
    llm = [Tag(value="calm", weight=0.4, source=TagSource.llm)]

    merged = merge_tags(existing, llm)

    assert [(t.value, t.source, t.weight) for t in merged] == [
        ("calm", TagSource.wikidata, 1.0)
    ]


def test_empty_llm_tags_leave_existing_untouched() -> None:
    """low/unknown durumunda türetilmiş etiketler DÜŞMEZ: elde daha iyisi yok."""
    existing = [
        Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
        Tag(value="driving", weight=0.3, source=TagSource.derived),
    ]

    assert merge_tags(existing, []) == existing


def test_is_low_resolution_counts_only_distinctive_tags() -> None:
    """Snail Mail şekli hedef, Clairo şekli değil (spec §3, gerçek veriden)."""
    snail_mail = [
        Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
        Tag(value="driving", weight=0.3, source=TagSource.derived),
        Tag(value="melancholic", weight=0.18, source=TagSource.derived),
    ]
    clairo = [
        Tag(value=g, weight=1.0, source=TagSource.wikidata)
        for g in ("folk", "indie_pop", "indie_rock", "lo_fi", "pop", "synth_pop")
    ]

    assert is_low_resolution(snail_mail, min_distinct=3) is True
    assert is_low_resolution(clairo, min_distinct=3) is False
    assert is_low_resolution([], min_distinct=3) is True


def test_llm_tags_count_as_distinctive() -> None:
    """Betimlenmiş sanatçı bir daha hedef olmamalı."""
    described = [
        Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
        Tag(value="intimate", weight=0.9, source=TagSource.llm),
        Tag(value="melancholic", weight=0.7, source=TagSource.llm),
    ]

    assert is_low_resolution(described, min_distinct=3) is False
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_metadata_describe.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.metadata.describe'`

- [ ] **Step 3: `TagSource.llm` ekle**

`app/services/metadata/models.py`, `TagSource` enum'una:

```python
    wikidata = "wikidata"
    derived = "derived"
    # 2026-08-16: sanatçıya özgü mood/energy betimlemesi. `derived`den farkı, tahminin
    # türden değil sanatçının kendisinden gelmesi (spec: llm-sanatci-betimlemesi §5).
    llm = "llm"
```

Docstring'in ikinci paragrafına ekle: `"llm kaynağı Faz 4 sonrası eklendi: genre_priors'ın tüm türdaşlara aynı vektörü vermesi ölçüldü (22.354 sanatçı → 1.082 vektör)."`

- [ ] **Step 4: Kalibrasyon dosyasını oluştur**

`packages/domain-data/llm_describe.v1.json`:

```json
{
  "version": 1,
  "description": "LLM sanatçı betimlemesinin kalite düğmeleri. İşletim düğmeleri (enabled, batch_size, daily_limit, min_distinct_tags) .env'de; burada yalnızca kalibrasyona tabi değerler var.",
  "familiarity_weights": {
    "high": 1.0,
    "medium": 0.7
  },
  "max_tags_per_artist": 5
}
```

- [ ] **Step 5: `describe.py`'yi yaz**

```python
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
from app.services.metadata.ontology import canonical_tags, load_ontology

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
    for entry in raw.get("artists", []) if isinstance(raw, dict) else []:
        if not isinstance(entry, dict):
            continue
        mbid = str(entry.get("mbid", ""))
        if mbid not in requested or mbid in seen:
            continue
        seen.add(mbid)
        familiarity = str(entry.get("familiarity", "unknown"))
        if familiarity not in _FAMILIARITY_LEVELS:
            familiarity = "unknown"
        rationale = str(entry.get("rationale", ""))[:500]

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
                raw=entry if isinstance(entry, dict) else {},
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


def is_low_resolution(tags: list[Tag], *, min_distinct: int) -> bool:
    """Sanatçı betimleme hedefi mi (spec §3).

    "Ayırt edici" = `derived` OLMAYAN etiket. Türetilmişler tanım gereği tüm
    türdaşlarda aynı olduğundan çözünürlüğe katkı vermez; sayıma girselerdi
    Snail Mail (1 gözlenmiş + 2 türetilmiş) zengin görünürdü.
    """
    distinct = sum(1 for t in tags if t.source is not TagSource.derived)
    return distinct < min_distinct
```

`canonical_tags` importu kullanılmıyorsa kaldır (ruff yakalar).

- [ ] **Step 6: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve `.venv\Scripts\python.exe -m pyright app/services/metadata/describe.py`
Expected: tümü yeşil; yeni modül henüz tüketilmiyor, mevcut davranış değişmez.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/metadata/describe.py apps/api/app/services/metadata/models.py packages/domain-data/llm_describe.v1.json apps/api/tests/test_metadata_describe.py
git commit -m "feat(api): LLM sanatci betimlemesi saf katmani

Sema (yalnizca mood+energy, ontolojiden), bilinirlik esigi (low/unknown
etiket yazmaz) ve oncelik kurali (wikidata korunur, derived duser, llm
eklenir). Henuz tuketilmiyor.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Şema göçü ve depo metotları

**Files:**
- Create: `apps/api/migrations/versions/0008_llm_artist_descriptions.py`
- Modify: `apps/api/app/models/metadata.py` (`ArtistMetadata` ORM satırına üç kolon)
- Modify: `apps/api/app/services/metadata/models.py` (`DescribeTarget` dataclass)
- Modify: `apps/api/app/repositories/protocols.py` (üç metot)
- Modify: `apps/api/app/repositories/sql.py` (`SqlArtistMetadataRepository`)
- Modify: `apps/api/app/repositories/memory.py` (protokol uyumu)
- Test: `apps/api/tests/test_metadata_describe.py` (bellek deposu davranışı)

**Interfaces:**
- Consumes: Task 1'in `Tag`, `TagSource.llm`, `ArtistDescription`
- Produces:
  - `DescribeTarget` dataclass (`metadata/models.py`): `mbid: str`, `name: str`, `tags: list[Tag]`
  - `ArtistMetadataRepository` protokolüne:
    - `async def low_resolution_artists(self, *, limit: int, min_distinct: int) -> list[DescribeTarget]`
    - `async def save_llm_description(self, mbid: str, *, tags: list[Tag], descriptors: dict, familiarity: str) -> None`
    - `async def llm_attempts_since(self, moment: datetime) -> int`
  - Kolonlar: `llm_descriptors_json JSONB NULL`, `llm_familiarity TEXT NULL`, `llm_attempted_at TIMESTAMPTZ NULL`

- [ ] **Step 1: Migration'ı yaz**

`apps/api/migrations/versions/0008_llm_artist_descriptions.py`:

```python
"""artist_metadata'ya LLM betimleme kolonları

Sanatçıya özgü mood/energy etiketleri (spec: llm-sanatci-betimlemesi).
`llm_attempted_at` negatif cache: model bilmediğini söylediyse de dolar ve
sanatçı bir daha sorulmaz. `llm_descriptors_json` ham çıktıyı saklar —
ontoloji büyüdüğünde LLM'e tekrar çıkmadan yeniden eşleyebilmek için
(`raw_genres_json`'ın kurduğu desen).

Revision ID: 0008
Revises: 0007
Create Date: 2026-08-16 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0008'
down_revision: str | None = '0007'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = 'artist_metadata'


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column('llm_descriptors_json', postgresql.JSONB(), nullable=True))
    op.add_column(_TABLE, sa.Column('llm_familiarity', sa.Text(), nullable=True))
    op.add_column(
        _TABLE, sa.Column('llm_attempted_at', sa.DateTime(timezone=True), nullable=True)
    )
    # Hedef seçimi ve günlük sayaç bu kolonu filtreliyor; 22 bin satırda tarama
    # kabul edilebilir olsa da sorgu her boşta kalma turunda koşuyor.
    op.create_index(
        op.f('ix_artist_metadata_llm_attempted_at'), _TABLE, ['llm_attempted_at']
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_artist_metadata_llm_attempted_at'), table_name=_TABLE)
    op.drop_column(_TABLE, 'llm_attempted_at')
    op.drop_column(_TABLE, 'llm_familiarity')
    op.drop_column(_TABLE, 'llm_descriptors_json')
```

- [ ] **Step 2: ORM satırına kolonları ekle**

`app/models/metadata.py`, `ArtistMetadata` sınıfına (`mapping_version`'dan sonra):

```python
    # LLM betimlemesi (spec: llm-sanatci-betimlemesi §6). `llm_attempted_at` dolu ama
    # `llm_descriptors_json` boş olabilir: model "bilmiyorum" dediyse denendi sayılır.
    llm_descriptors_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    llm_familiarity: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
```

Gerekli importların (`DateTime`, `Text`, `JSONB`, `datetime`) dosyada zaten olup olmadığını kontrol et; yoksa ekle.

- [ ] **Step 3: `DescribeTarget` ve protokol metotlarını ekle**

`app/services/metadata/models.py` sonuna:

```python
@dataclass(frozen=True)
class DescribeTarget:
    """LLM betimlemesi için seçilmiş sanatçı: mevcut etiketleriyle birlikte.

    Etiketler taşınıyor çünkü birleştirme kuralı (`describe.merge_tags`) mevcut
    vektörü görmek zorunda — depo ikinci bir okuma yapmasın.
    """

    mbid: str
    name: str
    tags: list[Tag] = field(default_factory=list)
```

`app/repositories/protocols.py`, `ArtistMetadataRepository` protokolüne (mevcut metotların yanına):

```python
    async def low_resolution_artists(
        self, *, limit: int, min_distinct: int
    ) -> list[DescribeTarget]:
        """Ayırt edici etiketi `min_distinct`ten az olan, henüz denenmemiş sanatçılar."""
        ...

    async def save_llm_description(
        self, mbid: str, *, tags: list[Tag], descriptors: dict, familiarity: str
    ) -> None:
        """Birleştirilmiş etiketleri ve betimleme izlerini yazar; denendi olarak damgalar."""
        ...

    async def llm_attempts_since(self, moment: datetime) -> int:
        """Günlük tavan için: `moment`tan beri denenmiş sanatçı sayısı."""
        ...
```

`DescribeTarget` ve `datetime` importlarını ekle.

- [ ] **Step 4: SQL deposunu yaz**

`app/repositories/sql.py`, `SqlArtistMetadataRepository` içine:

```python
    async def low_resolution_artists(
        self, *, limit: int, min_distinct: int
    ) -> list[DescribeTarget]:
        # Ayırt edici = source != 'derived'. Sayım SQL'de yapılıyor: 22 bin satırı
        # Python'a çekip filtrelemek her boşta kalma turunda gereksiz trafik olurdu.
        statement = (
            select(ArtistMetadataRow)
            .where(ArtistMetadataRow.llm_attempted_at.is_(None))
            .where(
                sa.func.coalesce(
                    sa.select(sa.func.count())
                    .select_from(
                        sa.func.jsonb_array_elements(ArtistMetadataRow.tags_json).alias("t")
                    )
                    .where(sa.text("t->>'source' <> 'derived'"))
                    .scalar_subquery(),
                    0,
                )
                < min_distinct
            )
            .order_by(ArtistMetadataRow.mbid)
            .limit(limit)
        )
        rows = (await self.session.execute(statement)).scalars().all()
        return [
            DescribeTarget(
                mbid=str(row.mbid),
                name=row.name,
                tags=[
                    Tag(
                        value=t["value"],
                        weight=float(t["weight"]),
                        source=TagSource(t["source"]),
                    )
                    for t in (row.tags_json or [])
                ],
            )
            for row in rows
        ]

    async def save_llm_description(
        self, mbid: str, *, tags: list[Tag], descriptors: dict, familiarity: str
    ) -> None:
        values: dict = {
            "llm_descriptors_json": descriptors or None,
            "llm_familiarity": familiarity,
            "llm_attempted_at": datetime.now(UTC),
        }
        # Etiket yazılmayan durumda (low/unknown) tags_json'a DOKUNULMAZ: elde
        # daha iyisi yokken mevcut vektörü bozmak gerileme olurdu.
        if tags:
            values["tags_json"] = [
                {"value": t.value, "weight": t.weight, "source": t.source.value}
                for t in tags
            ]
        await self.session.execute(
            update(ArtistMetadataRow)
            .where(ArtistMetadataRow.mbid == _to_uuid(mbid))
            .values(**values)
        )
        await self.session.commit()

    async def llm_attempts_since(self, moment: datetime) -> int:
        return int(
            (
                await self.session.execute(
                    select(sa.func.count())
                    .select_from(ArtistMetadataRow)
                    .where(ArtistMetadataRow.llm_attempted_at >= moment)
                )
            ).scalar_one()
        )
```

Dosyada `sa` (veya `sqlalchemy`) ve `update` importları yoksa ekle; mevcut import stilini izle (`from sqlalchemy import ... update`).

- [ ] **Step 5: Bellek deposuna aynı metotları ekle**

`app/repositories/memory.py` içindeki artist metadata deposuna, protokol uyumu için basit sürümler. Testler bunu kullanıyor, `NotImplementedError` bırakmak testleri kırar:

```python
    async def low_resolution_artists(
        self, *, limit: int, min_distinct: int
    ) -> list[DescribeTarget]:
        targets: list[DescribeTarget] = []
        for mbid, metadata in sorted(self._metadata.items()):
            if mbid in self._llm_attempted:
                continue
            distinct = sum(1 for t in metadata.tags if t.source is not TagSource.derived)
            if distinct < min_distinct:
                targets.append(
                    DescribeTarget(mbid=mbid, name=metadata.name, tags=list(metadata.tags))
                )
            if len(targets) >= limit:
                break
        return targets

    async def save_llm_description(
        self, mbid: str, *, tags: list[Tag], descriptors: dict, familiarity: str
    ) -> None:
        self._llm_attempted[mbid] = datetime.now(UTC)
        existing = self._metadata.get(mbid)
        if existing is None or not tags:
            return
        self._metadata[mbid] = replace(existing, tags=list(tags))

    async def llm_attempts_since(self, moment: datetime) -> int:
        return sum(1 for stamp in self._llm_attempted.values() if stamp >= moment)
```

`__init__`'e `self._llm_attempted: dict[str, datetime] = {}` ekle; `replace` (dataclasses), `datetime`, `UTC`, `DescribeTarget`, `TagSource`, `Tag` importlarını tamamla. Sınıfın gerçek alan adları farklıysa (`self._metadata` yerine başka bir ad) dosyadakini kullan.

- [ ] **Step 6: Bellek deposu davranışını sınayan test ekle**

`tests/test_metadata_describe.py` sonuna:

```python
def test_memory_repo_targets_and_negative_cache() -> None:
    """Depo sözleşmesi: hedef seçimi ayırt edici etiketi sayar, denenen bir daha gelmez."""
    import asyncio

    from app.repositories.memory import InMemoryArtistMetadataRepository
    from app.services.metadata.models import ArtistMetadata

    repo = InMemoryArtistMetadataRepository()

    async def scenario() -> tuple[list[str], list[str]]:
        await repo.save_metadata(
            ArtistMetadata(
                mbid="m-1",
                name="Snail Mail",
                tags=[
                    Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
                    Tag(value="driving", weight=0.3, source=TagSource.derived),
                ],
                raw_genres=["indie rock"],
                confidence=0.9,
                sources=["wikidata"],
                mapping_version=1,
            )
        )
        before = [t.mbid for t in await repo.low_resolution_artists(limit=10, min_distinct=3)]
        await repo.save_llm_description(
            "m-1",
            tags=[Tag(value="intimate", weight=0.9, source=TagSource.llm)],
            descriptors={"rationale": "x"},
            familiarity="high",
        )
        after = [t.mbid for t in await repo.low_resolution_artists(limit=10, min_distinct=3)]
        return before, after

    before, after = asyncio.run(scenario())

    assert before == ["m-1"]
    assert after == []
```

Sınıf adı `InMemoryArtistMetadataRepository` değilse dosyadaki gerçek adı kullan.

- [ ] **Step 7: Testleri koş ve migration'ı uygula**

Run: `.venv\Scripts\python.exe -m pytest tests -q`, sonra `.venv\Scripts\python.exe -m alembic upgrade head`, sonra `.venv\Scripts\python.exe -m alembic check`
Expected: testler yeşil; migration hatasız uygulanır; `alembic check` temiz. Migration gerçek PostgreSQL'de koşulmalı (0007'nin dersi: CHECK kısıtı ancak canlıda görüldü).

- [ ] **Step 8: Commit**

```bash
git add apps/api/migrations/versions/0008_llm_artist_descriptions.py apps/api/app/models/metadata.py apps/api/app/services/metadata/models.py apps/api/app/repositories apps/api/tests/test_metadata_describe.py
git commit -m "feat(api): artist_metadata'ya LLM betimleme kolonlari ve depo metotlari

migration 0008: llm_descriptors_json, llm_familiarity, llm_attempted_at
(negatif cache). Hedef secimi ayirt edici etiketi SQL'de sayiyor.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: OpenAI betimleyici istemcisi

**Files:**
- Modify: `apps/api/app/services/llm/openai.py` (`OpenAIArtistDescriber`)
- Test: `apps/api/tests/test_llm_describer.py` (Create)

**Interfaces:**
- Consumes: Task 1'in `SYSTEM_PROMPT`, `describe_json_schema()`, `to_artist_descriptions()`, `ArtistDescription`; Task 2'nin `DescribeTarget`
- Produces: `OpenAIArtistDescriber(api_key, model, *, prefer_ipv4=False, transport=None)` ve `async def describe(self, targets: list[DescribeTarget]) -> list[ArtistDescription]`

- [ ] **Step 1: Failing testleri yaz** — `tests/test_llm_describer.py`:

```python
"""Betimleyici istemci: sahte transport, gerçek ağ yok.

Hattın ilkesi: kaynak hatası turu düşürmez. Bu yüzden her hata yolu boş liste
döndürmeli — istisna fırlatmak işçiyi durdururdu.
"""

from __future__ import annotations

import asyncio
import json

import httpx

from app.services.llm.openai import OpenAIArtistDescriber
from app.services.metadata.models import DescribeTarget, TagSource

TARGETS = [
    DescribeTarget(mbid="m-1", name="Snail Mail", tags=[]),
    DescribeTarget(mbid="m-2", name="Greenskeepers", tags=[]),
]


def respond(payload: dict, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handler)


def completion(content: dict) -> dict:
    return {
        "choices": [{"message": {"content": json.dumps(content)}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def test_describe_maps_response_to_descriptions() -> None:
    payload = completion(
        {
            "artists": [
                {
                    "mbid": "m-1",
                    "familiarity": "high",
                    "rationale": "Fısıltılı, içe dönük.",
                    "tags": [{"tag": "intimate", "weight": 0.9}],
                },
                {
                    "mbid": "m-2",
                    "familiarity": "unknown",
                    "rationale": "Bilmiyorum.",
                    "tags": [],
                },
            ]
        }
    )
    describer = OpenAIArtistDescriber("k", "m", transport=respond(payload))

    result = asyncio.run(describer.describe(TARGETS))

    assert [d.mbid for d in result] == ["m-1", "m-2"]
    assert [t.value for t in result[0].tags] == ["intimate"]
    assert result[0].tags[0].source is TagSource.llm
    assert result[1].tags == []


def test_http_error_returns_empty_not_raise() -> None:
    describer = OpenAIArtistDescriber("k", "m", transport=respond({}, status=500))

    assert asyncio.run(describer.describe(TARGETS)) == []


def test_broken_json_returns_empty() -> None:
    payload = {"choices": [{"message": {"content": "{bozuk"}}]}
    describer = OpenAIArtistDescriber("k", "m", transport=respond(payload))

    assert asyncio.run(describer.describe(TARGETS)) == []


def test_empty_target_list_makes_no_call() -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise AssertionError("boş listede çağrı yapılmamalı")

    describer = OpenAIArtistDescriber("k", "m", transport=httpx.MockTransport(explode))

    assert asyncio.run(describer.describe([])) == []
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_llm_describer.py -q`
Expected: FAIL — `ImportError: cannot import name 'OpenAIArtistDescriber'`

- [ ] **Step 3: İstemciyi yaz**

`app/services/llm/openai.py` sonuna. `_client` ve `_call_with_single_retry` mantığını KOPYALAMA — ortak parçaları modül düzeyinde iki yardımcıya çıkar ve iki sınıf da onları kullansın (`_build_client(api_key, prefer_ipv4, transport)` ve `_post_with_single_retry(client_factory, body)`), böylece retry davranışı iki yerde ayrışamaz.

```python
class OpenAIArtistDescriber:
    """Sanatçı mood/energy betimlemesi (spec: llm-sanatci-betimlemesi §7.2).

    `OpenAIPromptInterpreter`'ın kardeşi: aynı istemci kurulumu, aynı tek-retry,
    aynı loglama ilkesi. Fark, tek prompt yerine sanatçı LİSTESİ alması —
    maliyetin çoğu sistem prompt'unda, gruplayınca sanatçı başına maliyet düşüyor.

    İstisna fırlatmaz: zenginleştirme hattının ilkesi, kaynak hatası turu
    düşürmez. Hata → boş liste + log.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _body(self, targets: list[DescribeTarget]) -> dict:
        listing = "\n".join(f"{t.mbid}\t{t.name}" for t in targets)
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": DESCRIBE_SYSTEM_PROMPT},
                {"role": "user", "content": f"Artists (id, name):\n{listing}"},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "artist_descriptions",
                    "strict": True,
                    "schema": describe_json_schema(),
                },
            },
        }

    async def describe(self, targets: list[DescribeTarget]) -> list[ArtistDescription]:
        if not targets:
            return []
        started = time.monotonic()
        requested = {t.mbid: t.name for t in targets}
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(self._api_key, self._prefer_ipv4, self._transport),
                self._body(targets),
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
            descriptions = to_artist_descriptions(raw, requested=requested)
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Sanatçı betimlemesi alınamadı: %s (%d sanatçı, %.1f sn)",
                type(exc).__name__,
                len(targets),
                time.monotonic() - started,
            )
            return []

        usage = payload.get("usage") or {}
        written = sum(1 for d in descriptions if d.tags)
        logger.info(
            "llm betimleme: model=%s sanatçı=%d yazılan=%d girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            len(targets),
            written,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return descriptions
```

Import satırlarına ekle: `from app.services.metadata.describe import SYSTEM_PROMPT as DESCRIBE_SYSTEM_PROMPT, ArtistDescription, describe_json_schema, to_artist_descriptions` ve `from app.services.metadata.models import DescribeTarget`.

**Dairesel import kontrolü:** `metadata/describe.py` yalnızca `metadata/models.py` ve `metadata/ontology.py` import ediyor; `llm/` paketinden hiçbir şey almıyor. Yön tek taraflı, döngü yok — çalıştırıp doğrula.

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: yeni testler dahil tümü yeşil; mevcut `test_llm_openai.py` (ortak yardımcılara çıkarma sonrası) değişmeden geçmeli.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/llm/openai.py apps/api/tests/test_llm_describer.py
git commit -m "feat(api): OpenAIArtistDescriber - gruplu sanatci betimleme istemcisi

PromptInterpreter ile ortak istemci/retry yardimcilari paylasiliyor.
Hata yollari bos liste dondurur: kaynak hatasi turu dusurmez.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: İşçi entegrasyonu ve ayarlar

**Files:**
- Modify: `apps/api/app/core/config.py` (dört ayar)
- Modify: `apps/api/.env.example`
- Create: `apps/api/app/services/metadata/backfill.py` (doldurma turu — saf olmayan orkestrasyon)
- Modify: `apps/api/app/services/metadata/worker.py` (idle zinciri)
- Test: `apps/api/tests/test_metadata_backfill.py` (Create), `apps/api/tests/test_metadata_worker.py` (mevcut dosyaya idle zinciri testi)

**Interfaces:**
- Consumes: Task 1'in `merge_tags`, `is_low_resolution`; Task 2'nin depo metotları; Task 3'ün `OpenAIArtistDescriber`
- Produces: `async def run_describe_round(describer, artists, *, batch_size, min_distinct, daily_limit, now=None) -> int` (yazılan sanatçı sayısı; 0 = iş yoktu)

- [ ] **Step 1: Failing testleri yaz** — `tests/test_metadata_backfill.py`:

```python
"""Doldurma turu: hedef seç, betimlet, birleştir, damgala.

Sahte betimleyici ve bellek deposu; ağ yok.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from app.services.metadata.backfill import run_describe_round
from app.services.metadata.describe import ArtistDescription
from app.services.metadata.models import ArtistMetadata, Tag, TagSource
from app.repositories.memory import InMemoryArtistMetadataRepository


class FakeDescriber:
    def __init__(self, replies: dict[str, ArtistDescription]) -> None:
        self.replies = replies
        self.calls: list[list[str]] = []

    async def describe(self, targets):
        self.calls.append([t.mbid for t in targets])
        return [self.replies[t.mbid] for t in targets if t.mbid in self.replies]


def seed(mbid: str, name: str) -> ArtistMetadata:
    """Snail Mail şekli: 1 gözlenmiş + 1 türetilmiş → hedef."""
    return ArtistMetadata(
        mbid=mbid,
        name=name,
        tags=[
            Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
            Tag(value="driving", weight=0.3, source=TagSource.derived),
        ],
        raw_genres=["indie rock"],
        confidence=0.9,
        sources=["wikidata"],
        mapping_version=1,
    )


def test_round_writes_tags_and_drops_derived() -> None:
    repo = InMemoryArtistMetadataRepository()
    described = ArtistDescription(
        mbid="m-1",
        familiarity="high",
        rationale="Fısıltılı.",
        tags=[Tag(value="intimate", weight=0.9, source=TagSource.llm)],
        raw={"rationale": "Fısıltılı."},
    )

    async def scenario() -> tuple[int, list[str]]:
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        written = await run_describe_round(
            FakeDescriber({"m-1": described}),
            repo,
            batch_size=20,
            min_distinct=3,
            daily_limit=1000,
        )
        stored = await repo.get_metadata("m-1")
        return written, [f"{t.value}:{t.source.value}" for t in stored.tags]

    written, tags = asyncio.run(scenario())

    assert written == 1
    assert "driving:derived" not in tags
    assert "indie_rock:wikidata" in tags
    assert "intimate:llm" in tags


def test_unknown_marks_attempted_without_touching_tags() -> None:
    """Negatif cache: aynı sanatçı ikinci turda hedef olmamalı."""
    repo = InMemoryArtistMetadataRepository()
    unknown = ArtistDescription(
        mbid="m-1", familiarity="unknown", rationale="Bilmiyorum.", tags=[], raw={}
    )
    describer = FakeDescriber({"m-1": unknown})

    async def scenario() -> tuple[int, int, list[str]]:
        await repo.save_metadata(seed("m-1", "Kimse"))
        first = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        second = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        stored = await repo.get_metadata("m-1")
        return first, second, [t.value for t in stored.tags]

    first, second, tags = asyncio.run(scenario())

    assert first == 0, "etiket yazılmadı"
    assert second == 0, "ikinci turda hedef kalmamalı"
    assert len(describer.calls) == 1, "denenen sanatçı tekrar sorulmamalı"
    assert "driving" in tags, "elde daha iyisi yokken türetilmiş etiket korunur"


def test_daily_limit_stops_the_round() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    async def scenario() -> int:
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        await repo.save_llm_description(
            "m-0", tags=[], descriptors={}, familiarity="high"
        )
        return await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1
        )

    assert asyncio.run(scenario()) == 0
    assert describer.calls == [], "tavan dolduysa LLM'e hiç çıkılmamalı"


def test_no_targets_returns_zero_without_calling() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    assert asyncio.run(
        run_describe_round(describer, repo, batch_size=20, min_distinct=3, daily_limit=100)
    ) == 0
    assert describer.calls == []
```

Bellek deposu sınıfının gerçek adı `InMemoryArtistMetadataRepository` değilse (Task 2'de aynı uyarı var) `app/repositories/memory.py`'deki adı kullan. `timedelta`/`datetime` importları bu dosyada kullanılmıyorsa ruff uyarır; kullanılmayanları sil.

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_metadata_backfill.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.metadata.backfill'`

- [ ] **Step 3: `backfill.py`'yi yaz**

```python
"""LLM betimleme doldurma turu.

Orkestrasyon: hedefleri seç → tek çağrıda betimlet → birleştir → damgala.
Karar mantığı `describe.py`'de (saf), depo erişimi protokol üzerinden; burada
yalnızca sıra var.

Günlük tavan LLM çağrısından ÖNCE kontrol edilir: tavan dolduysa hiç çıkılmaz.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.repositories.protocols import ArtistMetadataRepository
from app.services.metadata.describe import ArtistDescription, merge_tags
from app.services.metadata.models import DescribeTarget

logger = logging.getLogger(__name__)


class ArtistDescriber(Protocol):
    """`OpenAIArtistDescriber`'ın bu modülün kullandığı yüzeyi (test sahte verebilsin)."""

    async def describe(self, targets: list[DescribeTarget]) -> list[ArtistDescription]: ...


async def run_describe_round(
    describer: ArtistDescriber,
    artists: ArtistMetadataRepository,
    *,
    batch_size: int,
    min_distinct: int,
    daily_limit: int,
    now: datetime | None = None,
) -> int:
    """Bir tur. Dönüş: ETİKET YAZILAN sanatçı sayısı (0 = iş yoktu ya da tavan doldu)."""
    moment = now or datetime.now(UTC)
    day_start = moment - timedelta(days=1)

    attempts = await artists.llm_attempts_since(day_start)
    remaining = daily_limit - attempts
    if remaining <= 0:
        return 0

    targets = await artists.low_resolution_artists(
        limit=min(batch_size, remaining), min_distinct=min_distinct
    )
    if not targets:
        return 0

    descriptions = await describer.describe(targets)
    by_mbid = {d.mbid: d for d in descriptions}
    existing = {t.mbid: t.tags for t in targets}

    written = 0
    for target in targets:
        description = by_mbid.get(target.mbid)
        if description is None:
            # Model bu sanatçıyı hiç döndürmedi: damgalama, bir sonraki turda dener.
            # (Sistematik bir eksiklikse log üzerinden görünür.)
            continue
        merged = merge_tags(existing[target.mbid], description.tags)
        await artists.save_llm_description(
            target.mbid,
            tags=merged if description.tags else [],
            descriptors=description.raw,
            familiarity=description.familiarity,
        )
        if description.tags:
            written += 1

    logger.info(
        "Betimleme turu: hedef=%d yanıt=%d yazılan=%d",
        len(targets),
        len(descriptions),
        written,
    )
    return written
```

- [ ] **Step 4: Ayarları ekle**

`app/core/config.py`, `wikidata_sweep_*` ayarlarının yanına:

```python
    llm_describe_enabled: bool = False
    llm_describe_batch_size: int = 20
    llm_describe_daily_limit: int = 2000
    llm_describe_min_distinct_tags: int = 3
```

`.env.example`'a, süpürme bloğunun altına:

```
# LLM sanatçı betimlemesi (spec: llm-sanatci-betimlemesi). Varsayılan kapalı.
# Açıldığında işçinin boşta kalma turlarında düşük çözünürlüklü sanatçıları
# betimletir. Tahmini toplam maliyet ~$2-3 (20.731 sanatçı, 20'lik gruplar).
LLM_DESCRIBE_ENABLED=false
LLM_DESCRIBE_BATCH_SIZE=20
LLM_DESCRIBE_DAILY_LIMIT=2000
LLM_DESCRIBE_MIN_DISTINCT_TAGS=3
```

- [ ] **Step 5: İşçiyi bağla**

`app/services/metadata/worker.py`:

1. Import ekle: `from app.services.metadata.backfill import run_describe_round` ve `from app.services.llm.openai import OpenAIArtistDescriber`.
2. `build_worker` içinde, sweeper kurulumunun altına:

```python
    # Betimleyici üç kapıdan geçerse kurulur: bayrak açık, API anahtarı var, model
    # belli. Süpürmeyle aynı desen — yapılandırma eksikse sessizce devre dışı.
    describer: OpenAIArtistDescriber | None = None
    if settings.llm_describe_enabled and settings.openai_api_key:
        describer = OpenAIArtistDescriber(
            settings.openai_api_key,
            settings.llm_model or "gpt-4.1-mini",
            prefer_ipv4=prefer_ipv4,
        )
    elif settings.llm_describe_enabled:
        logger.warning("LLM betimlemesi kapalı: OPENAI_API_KEY boş")
```

3. `idle_tick`'i zincire çevir:

```python
    async def idle_tick() -> bool:
        """Boşta kalma zinciri: önce süpürme, o iş bulamazsa betimleme.

        İlk iş bulan `True` döner ve tur biter — iki ağ işini aynı turda
        koşturmak boşta kalma anının amacına (ucuz olmak) aykırı olurdu.
        """
        maker = get_sessionmaker()
        if maker is None:
            return False
        if sweeper is not None:
            async with maker() as session:
                if await sweeper.advance_if_due(
                    SqlSweepStateRepository(session), SqlArtistMetadataRepository(session)
                ):
                    return True
        if describer is not None:
            async with maker() as session:
                written = await run_describe_round(
                    describer,
                    SqlArtistMetadataRepository(session),
                    batch_size=settings.llm_describe_batch_size,
                    min_distinct=settings.llm_describe_min_distinct_tags,
                    daily_limit=settings.llm_describe_daily_limit,
                )
                return written > 0
        return False

    return EnrichmentWorker(
        run_round=one_round,
        recover_stale=recover,
        idle_hook=idle_tick if (sweeper is not None or describer is not None) else None,
    )
```

- [ ] **Step 6: İşçi zinciri testini ekle**

`tests/test_metadata_worker.py` sonuna (dosyanın mevcut `EnrichmentWorker` kurulum desenini kullan):

```python
def test_idle_hook_runs_only_when_queue_is_empty() -> None:
    """Zincir sözleşmesi: kuyruk iş verdiyse boşta kalma görevi çalışmaz."""
    calls: list[str] = []

    async def busy_round() -> int:
        calls.append("round")
        return 0 if len(calls) > 1 else 1

    async def idle() -> bool:
        calls.append("idle")
        return False

    stop = asyncio.Event()

    async def sleeper(_: float) -> None:
        stop.set()

    worker = EnrichmentWorker(
        run_round=busy_round,
        recover_stale=_no_stale,
        idle_hook=idle,
        sleeper=sleeper,
    )
    asyncio.run(worker.run_forever(stop))

    assert calls == ["round", "round", "idle"]
```

`_no_stale` yardımcı dosyada yoksa `async def _no_stale(**_: object) -> int: return 0` ekle.

- [ ] **Step 7: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. Bayrak varsayılan kapalı olduğundan mevcut davranış değişmez.

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/core/config.py apps/api/.env.example apps/api/app/services/metadata/backfill.py apps/api/app/services/metadata/worker.py apps/api/tests
git commit -m "feat(api): betimleme doldurma turu ve isci idle zinciri

Once supurme, o is bulamazsa betimleme. Gunluk tavan LLM cagrisindan ONCE
kontrol edilir. Varsayilan kapali (LLM_DESCRIBE_ENABLED=false).

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 5: Canlı golden probu ve ölçüm scripti

**Files:**
- Create: `apps/api/tests/test_llm_describe_live.py`
- Create: `apps/api/scripts/measure_resolution.py`
- Modify: `docs/ROADMAP.md` (ölçüm sonucu satırı)

**Interfaces:**
- Consumes: Task 3'ün `OpenAIArtistDescriber`, Task 1'in `ArtistDescription`
- Produces: ölçüm scripti; CI'da koşmayan canlı prob

- [ ] **Step 1: Canlı probu yaz** — `tests/test_llm_describe_live.py`:

```python
"""Canlı betimleme probu — bu özelliğin VARLIK SEBEBİNİ ölçer.

`LLM_DESCRIBE_LIVE=1` olmadan atlanır (normal suite ağa çıkmaz).
Çalıştırma: LLM_DESCRIBE_LIVE=1 pytest tests/test_llm_describe_live.py -v
Maliyet: 1 çağrı, ~$0.001.

İddia: Snail Mail ile Greenskeepers bugün BİREBİR aynı vektöre sahip
(['indie_rock','driving','melancholic']). Betimlemeden sonra ayrışmalılar.
Bu ayrışma olmuyorsa özellik işe yaramıyor demektir ve "çalışıyor" denemez.
"""

from __future__ import annotations

import asyncio
import os

import pytest

from app.core.config import get_settings
from app.services.llm.openai import OpenAIArtistDescriber
from app.services.metadata.models import DescribeTarget
from app.services.recommendation.vectors import cosine

pytestmark = pytest.mark.skipif(
    os.environ.get("LLM_DESCRIBE_LIVE") != "1",
    reason="Canlı betimleme testi; LLM_DESCRIBE_LIVE=1 ile açılır",
)

TARGETS = [
    DescribeTarget(mbid="live-1", name="Snail Mail", tags=[]),
    DescribeTarget(mbid="live-2", name="Greenskeepers", tags=[]),
    DescribeTarget(mbid="live-3", name="Clairo", tags=[]),
    DescribeTarget(mbid="live-4", name="Gojira", tags=[]),
]


def test_describer_separates_artists_that_share_a_vector_today() -> None:
    settings = get_settings()
    assert settings.openai_api_key, "OPENAI_API_KEY gerekli"
    describer = OpenAIArtistDescriber(
        settings.openai_api_key,
        settings.llm_model or "gpt-4.1-mini",
        prefer_ipv4=settings.prefer_ipv4_egress,
    )

    results = asyncio.run(describer.describe(TARGETS))
    by_mbid = {d.mbid: d for d in results}

    assert set(by_mbid) == {"live-1", "live-2", "live-3", "live-4"}, (
        "model her sanatçıyı döndürmeli"
    )

    vectors = {
        mbid: {t.value: t.weight for t in d.tags} for mbid, d in by_mbid.items()
    }
    for mbid, description in by_mbid.items():
        print(f"{mbid} {description.familiarity}: {vectors[mbid]} — {description.rationale}")

    # Asıl iddia: bugün kosinüsleri 1.0 olan iki sanatçı artık ayrışıyor.
    snail, green = vectors["live-1"], vectors["live-2"]
    if snail and green:
        assert cosine(snail, green) < 0.95, (
            f"Snail Mail ve Greenskeepers hâlâ ayrışmıyor: {snail} vs {green}"
        )

    # Bilinen bir sanatçıda model 'unknown' diyorsa prompt ya da model zayıf demektir.
    assert by_mbid["live-3"].familiarity in {"high", "medium"}, "Clairo bilinmeli"

    # Zıt uçlar: metal grubu ile bedroom pop aynı vektöre düşemez.
    if vectors["live-3"] and vectors["live-4"]:
        assert cosine(vectors["live-3"], vectors["live-4"]) < 0.5
```

- [ ] **Step 2: Probu koş (canlı)**

Run: `apps/api` içinden PowerShell: `$env:LLM_DESCRIBE_LIVE = "1"; .venv\Scripts\python.exe -m pytest tests/test_llm_describe_live.py -v -s; $env:LLM_DESCRIBE_LIVE = ""`
Expected: PASS. Çıktıdaki vektörleri ve `rationale`'ları rapora yaz — betimleme kalitesinin tek gözle görülür kanıtı bu.

FAIL ederse: prompt zayıf demektir. Değerleri değil **prompt'u** düzelt (eşikler ve ağırlıklar plan kararı); düzelttikten sonra Task 1'in `test_system_prompt_permits_not_knowing` testini de güncelle.

- [ ] **Step 3: Ölçüm scriptini yaz** — `apps/api/scripts/measure_resolution.py`:

```python
"""Cache çözünürlüğünü ölçer: kaç farklı sanatçı vektörü var.

Doldurma öncesi ve sonrası koşulur; spec §10'un başarı ölçütü budur.
Çalıştırma: PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_resolution.py
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter

from sqlalchemy import text

from app.db.session import session_scope


async def main() -> None:
    async with session_scope() as session:
        rows = (await session.execute(text(
            "SELECT tags_json FROM artist_metadata"
        ))).scalars().all()

    signatures = Counter(
        json.dumps(sorted(t["value"] for t in (tags or []))) for tags in rows
    )
    total = sum(signatures.values())
    empty = signatures.get("[]", 0)
    llm_rows = sum(
        1 for tags in rows if any(t.get("source") == "llm" for t in (tags or []))
    )

    print(f"sanatçı            : {total}")
    print(f"farklı vektör      : {len(signatures)}")
    print(f"vektör başına      : {total / max(len(signatures), 1):.1f}")
    print(f"etiketsiz          : {empty} (%{100 * empty / max(total, 1):.1f})")
    print(f"LLM betimlenmiş    : {llm_rows} (%{100 * llm_rows / max(total, 1):.1f})")
    print("\nen kalabalık 5 vektör:")
    for sig, count in signatures.most_common(5):
        print(f"  {count:>5}  {json.loads(sig)}")


asyncio.run(main())
```

- [ ] **Step 4: Referans ölçümü al ve kaydet**

Run: `apps/api` içinden `$env:PYTHONPATH = (Get-Location).Path; .venv\Scripts\python.exe scripts/measure_resolution.py`
Expected: doldurma öncesi taban değerler (beklenen: ~22.354 sanatçı, ~1.082 farklı vektör, LLM betimlenmiş 0).

`docs/ROADMAP.md`'ye "Faz 6 kalibrasyon" bölümüne satır ekle:

```markdown
- **Cache çözünürlüğü (2026-08-16 tabanı):** 22.354 sanatçı / 1.082 farklı vektör
  (vektör başına 18,5). LLM betimlemesi doldurması sonrası aynı script
  (`apps/api/scripts/measure_resolution.py`) tekrar koşulacak; hedef en az 3 kat
  farklı vektör (spec: llm-sanatci-betimlemesi §10).
```

- [ ] **Step 5: Commit**

```bash
git add apps/api/tests/test_llm_describe_live.py apps/api/scripts/measure_resolution.py docs/ROADMAP.md
git commit -m "test(api): canli betimleme probu + cozunurluk olcum scripti

Prob, bugun ayni vektore sahip Snail Mail ve Greenskeepers'in ayristigini
dogruluyor - ozelligin varlik sebebi bu. Olcum scripti spec §10'un basari
olcutunu koşuyor.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Kapsam dışı (spec §11)

- JIT betimleme (üretim anında), genre'ın LLM'den alınması, parça düzeyi betimleme.
- `genre_priors.v1.json`'ın kaldırılması — doldurma sonrası kapsama ölçülüp yeniden değerlendirilir.
- Doldurmanın kendisi: bu plan mekanizmayı kurar; `LLM_DESCRIBE_ENABLED=true` yapıp koşturma ve sonucu ölçme ayrı bir adımdır (kullanıcı kararı, maliyet).
