"""Parça düzeyi semantik katmanın testleri.

Saf modül: ağ yok, DB yok. Bütün iddialar deterministik.
"""

from __future__ import annotations

from app.services.recommendation.track_semantics import (
    apply_version_modifiers,
    confidence_penalty,
)

ARTIST_VECTOR = {"indie_rock": 1.0, "energetic": 0.8, "melancholic": 0.5}


def test_no_signals_returns_vector_unchanged() -> None:
    assert apply_version_modifiers(ARTIST_VECTOR, frozenset()) == ARTIST_VECTOR


def test_acoustic_raises_calm_and_lowers_energetic() -> None:
    result = apply_version_modifiers(ARTIST_VECTOR, frozenset({"acoustic"}))

    assert result["calm"] > 0.0, "akustik sürüm calm kazanmalı"
    assert result["energetic"] < ARTIST_VECTOR["energetic"]


def test_live_raises_energetic() -> None:
    result = apply_version_modifiers(ARTIST_VECTOR, frozenset({"live"}))

    assert result["energetic"] > ARTIST_VECTOR["energetic"] * 0.99


def test_empty_artist_vector_stays_empty() -> None:
    """Etiketsiz sanatçının parçasına ad sezgisinden vektör UYDURULMAZ.

    Düzelticiler var olan vektörü düzeltir, yoktan var etmez.
    """
    assert apply_version_modifiers({}, frozenset({"live", "acoustic"})) == {}


def test_result_is_normalized() -> None:
    result = apply_version_modifiers(ARTIST_VECTOR, frozenset({"acoustic"}))

    assert abs(max(result.values()) - 1.0) < 1e-9


def test_values_stay_in_unit_range() -> None:
    result = apply_version_modifiers(
        {"energetic": 1.0, "intense": 0.1}, frozenset({"acoustic", "live"})
    )

    assert all(0.0 <= value <= 1.0 for value in result.values())


def test_clipping_makes_signal_order_matter_so_sorted_is_load_bearing() -> None:
    """sorted(signals) süs değil: kırpma toplamayı sıraya duyarlı yapıyor.

    Deltalar [0,1] aralığına kırpılır. energetic=0.9'a acoustic (-0.30) ve
    live (+0.25) uygulandığında sıra anahtardır:
    - acoustic→live:  0.9 - 0.30 = 0.60,  0.60 + 0.25 = 0.85
    - live→acoustic:  0.9 + 0.25 = 1.15 → kırp 1.0,  1.0 - 0.30 = 0.70

    Normalizasyondan sonra diğer etiketler (calm gibi) farklı değerlere sahip olur.
    sorted() kaldırılırsa ve frozenset order değişirse, sonuç değişir.
    """
    base = {"energetic": 0.9}
    result = apply_version_modifiers(base, frozenset({"acoustic", "live"}))

    # Sorumlu iteration order (sorted alphabetically: acoustic, live):
    # acoustic: energetic 0.9 - 0.30 = 0.60
    # live:     energetic 0.60 + 0.25 = 0.85
    # Sonra calm ve mellow ekleniyor. normalize: max=0.85 → bölme
    # calm: 0.35 / 0.85 ≈ 0.41
    assert "calm" in result
    assert result["energetic"] == 1.0, "energetic normalize edilmiş olmalı"
    # calm = 0.35 / 0.85 ≈ 0.41176... Testin açık yapması için 0.40 ile 0.43 arasını kontrol et
    assert 0.40 < result["calm"] < 0.43, f"calm value {result['calm']} suggests wrong signal order"


def test_zeroed_tags_are_dropped() -> None:
    result = apply_version_modifiers({"intense": 0.2, "indie_rock": 1.0}, frozenset({"acoustic"}))

    assert "intense" not in result, "sıfıra inen etiket vektörde yer tutmamalı"


def test_confidence_penalty_applies_only_with_signals() -> None:
    assert confidence_penalty(frozenset()) == 1.0
    assert confidence_penalty(frozenset({"live"})) == 0.85


def test_confidence_penalty_ignores_unknown_signals() -> None:
    """Tabloda karşılığı olmayan sinyal vektörü değiştirmez, dolayısıyla ceza da yok."""
    assert confidence_penalty(frozenset({"bilinmeyen"})) == 1.0
