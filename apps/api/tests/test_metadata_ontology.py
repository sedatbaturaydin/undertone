"""Ontology eşlemesi.

Wikidata'nın serbest biçimli genre etiketlerini kontrollü ontology'ye çeviren katman.
Tamamen yerel ve saf: ağ yok, veritabanı yok. Faz 4'ün skorlaması bu çıktıya dayanacak,
o yüzden davranışı burada sabitleniyor (docs/superpowers/specs/2026-08-03-faz2c-*.md §7).
"""

from __future__ import annotations

from app.services.metadata.models import Tag, TagSource
from app.services.metadata.ontology import (
    DERIVED_WEIGHT_FACTOR,
    MAPPING_VERSION,
    MappedTags,
    canonical_tags,
    load_ontology,
    map_genres,
)


def _by_value(result: MappedTags) -> dict[str, Tag]:
    return {t.value: t for t in result.tags}


# --- Ontology dosyasının kendisi -----------------------------------------------------


def test_ontology_v2_has_expanded_genre_dimension() -> None:
    """v1'in 14 genre etiketi gerçek Wikidata sözlüğünü karşılamıyordu (spec §3.2)."""
    ontology = load_ontology()
    genres = ontology.dimensions["genre"]
    assert 25 <= len(genres) <= 32
    # Ölçümde gözlenen ve v1'de karşılığı olmayan etiketler
    for expected in ("folk", "shoegaze", "psychedelic_rock", "soul", "blues", "country"):
        assert expected in genres


def test_mood_energy_context_dimensions_unchanged() -> None:
    """2C yalnızca genre boyutunu genişletiyor; diğerleri Faz 3'ün prompt uzayı."""
    ontology = load_ontology()
    assert len(ontology.dimensions["mood"]) == 10
    assert len(ontology.dimensions["energy"]) == 5
    assert len(ontology.dimensions["context"]) == 8


def test_every_alias_target_is_a_canonical_tag() -> None:
    """Alias tablosu ontology dışına işaret ederse skorlama sessizce bozulur."""
    known = canonical_tags()
    ontology = load_ontology()
    unknown = {t for t in ontology.aliases.values() if t not in known}
    assert unknown == set()


def test_every_prior_key_and_target_is_canonical() -> None:
    ontology = load_ontology()
    known = canonical_tags()
    genres = set(ontology.dimensions["genre"])
    assert set(ontology.priors) <= genres
    for targets in ontology.priors.values():
        assert set(targets) <= known


def test_priors_only_produce_mood_or_energy_tags() -> None:
    """Prior'lar genre'dan duygu/enerji türetir; başka genre üretmemeli."""
    ontology = load_ontology()
    allowed = set(ontology.dimensions["mood"]) | set(ontology.dimensions["energy"])
    for genre, targets in ontology.priors.items():
        assert set(targets) <= allowed, genre


# --- Kanonikleştirme -----------------------------------------------------------------


def test_maps_observed_genre_to_canonical_tag() -> None:
    result = map_genres(["alternative rock"])
    tags = _by_value(result)
    assert "alternative" in tags
    assert tags["alternative"].source is TagSource.wikidata
    assert tags["alternative"].weight == 1.0


def test_normalizes_case_whitespace_and_separators() -> None:
    """Wikidata 'Britpop', 'Anatolian rock', 'hip-hop' gibi karışık biçimler veriyor."""
    for raw in ("Britpop", "  britpop ", "BritPop"):
        assert "indie_rock" in _by_value(map_genres([raw]))
    assert "hip_hop" in _by_value(map_genres(["Hip-Hop"]))


def test_turkish_labels_map() -> None:
    """Ölçümde Türkçe müzikte kapsam %100'dü; eşleme onu boşa çıkarmamalı (spec §3.2)."""
    assert "psychedelic_rock" in _by_value(map_genres(["Anatolian rock"]))
    assert "folk" in _by_value(map_genres(["Turkish folk music"]))


def test_duplicate_raw_genres_do_not_inflate_weight() -> None:
    """Ağırlık varlık sinyali; Wikidata sayım vermiyor."""
    result = map_genres(["indie rock", "indie rock", "indie"])
    assert _by_value(result)["indie_rock"].weight == 1.0


# --- Prior türetimi ------------------------------------------------------------------


def test_derives_mood_tags_from_genre_priors() -> None:
    """AcousticBrainz elendiği için mood genre'dan türetiliyor (spec §3.2)."""
    tags = _by_value(map_genres(["grunge"]))
    assert "grunge" in tags
    assert "intense" in tags
    assert tags["intense"].source is TagSource.derived


def test_derived_tags_are_weakened_by_the_factor() -> None:
    """Türetilmiş etiket gözlenmiş etiketle aynı ağırlıkta olamaz (spec §6)."""
    ontology = load_ontology()
    prior = ontology.priors["slowcore"]["melancholic"]
    tags = _by_value(map_genres(["slowcore"]))
    assert tags["melancholic"].weight == prior * DERIVED_WEIGHT_FACTOR
    assert tags["melancholic"].weight < tags["slowcore"].weight


def test_observed_tag_wins_over_derived() -> None:
    """'ambient' hem genre olarak gözlenip hem prior'dan türeyebilir."""
    tags = _by_value(map_genres(["ambient music"]))
    assert tags["ambient"].source is TagSource.wikidata
    assert tags["ambient"].weight == 1.0


def test_strongest_prior_wins_when_genres_overlap() -> None:
    ontology = load_ontology()
    expected = max(
        ontology.priors["slowcore"].get("melancholic", 0.0),
        ontology.priors["shoegaze"].get("melancholic", 0.0),
    )
    tags = _by_value(map_genres(["slowcore", "shoegaze"]))
    assert tags["melancholic"].weight == expected * DERIVED_WEIGHT_FACTOR


# --- Eşlenemeyenler ------------------------------------------------------------------


def test_unmapped_genres_are_reported_not_swallowed() -> None:
    """Sessizce 'other'a düşürmek eksik küratörlüğü gizler (spec §7)."""
    result = map_genres(["alternative rock", "vaporwave sekizinci dalga"])
    assert result.unmapped == ["vaporwave sekizinci dalga"]
    assert "other" not in _by_value(result)


def test_all_unmapped_yields_no_tags() -> None:
    result = map_genres(["tamamen bilinmeyen tür"])
    assert result.tags == []
    assert result.mapped_ratio == 0.0


def test_mapped_ratio_reflects_coverage() -> None:
    """metadata_confidence bu orana dayanıyor (spec §6)."""
    result = map_genres(["indie rock", "bilinmeyen"])
    assert result.mapped_ratio == 0.5


def test_empty_input_is_not_an_error() -> None:
    result = map_genres([])
    assert result.tags == []
    assert result.unmapped == []
    assert result.mapped_ratio == 0.0


def test_mapping_version_is_exposed() -> None:
    """artist_metadata.mapping_version bunu saklıyor; tablo değişince artmalı."""
    assert MAPPING_VERSION >= 1
