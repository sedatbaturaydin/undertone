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


def test_malformed_payloads_return_empty_instead_of_raising() -> None:
    """Bozuk model çıktısı istisna fırlatmamalı: bu fonksiyonun varlık sebebi o.

    `{"artists": null}` ayrı bir vaka — sözlükte anahtar VAR, değeri null; `.get`'in
    varsayılanı yalnızca anahtar YOKKEN devreye girer (inceleme bulgusu)."""
    for payload in ({"artists": None}, {}, {"artists": []}, {"artists": "metin"}):
        assert to_artist_descriptions(payload, requested={"m-1": "X"}) == [], payload


def test_llm_tags_count_as_distinctive() -> None:
    """Betimlenmiş sanatçı bir daha hedef olmamalı."""
    described = [
        Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
        Tag(value="intimate", weight=0.9, source=TagSource.llm),
        Tag(value="melancholic", weight=0.7, source=TagSource.llm),
    ]

    assert is_low_resolution(described, min_distinct=3) is False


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
