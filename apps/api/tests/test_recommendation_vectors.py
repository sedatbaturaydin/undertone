"""Vektör matematiği ve config yüklemesi.

Kosinüs motorun her yerinde kullanılıyor (taste, prompt, MMR benzerliği); sıfır
vektör ve ayrık uzay durumları burada bir kez sabitleniyor ki üç çağıranda ayrı ayrı
yanlış yapılmasın.
"""

from __future__ import annotations

import pytest

from app.services.recommendation.config import scoring_config
from app.services.recommendation.vectors import cosine, normalize_vector


def test_identical_vectors_are_one() -> None:
    v = {"melancholic": 0.8, "calm": 0.4}

    assert cosine(v, v) == pytest.approx(1.0)


def test_disjoint_vectors_are_zero() -> None:
    assert cosine({"calm": 1.0}, {"aggressive": 1.0}) == 0.0


def test_empty_vector_is_zero_not_error() -> None:
    """Etiketsiz parça motorda sık: patlamak yerine 0 dönmeli."""
    assert cosine({}, {"calm": 1.0}) == 0.0
    assert cosine({"calm": 1.0}, {}) == 0.0
    assert cosine({}, {}) == 0.0


def test_cosine_ignores_magnitude() -> None:
    assert cosine({"calm": 1.0}, {"calm": 0.2}) == pytest.approx(1.0)


def test_cosine_is_symmetric() -> None:
    a, b = {"calm": 0.9, "dark": 0.3}, {"calm": 0.4, "dreamy": 0.7}

    assert cosine(a, b) == pytest.approx(cosine(b, a))


def test_partial_overlap_is_between_zero_and_one() -> None:
    score = cosine({"calm": 1.0, "dark": 1.0}, {"calm": 1.0, "dreamy": 1.0})

    assert 0.0 < score < 1.0


def test_normalize_scales_max_to_one() -> None:
    assert normalize_vector({"a": 2.0, "b": 1.0}) == {"a": 1.0, "b": 0.5}


def test_normalize_empty_and_zero_vectors_are_safe() -> None:
    assert normalize_vector({}) == {}
    assert normalize_vector({"a": 0.0}) == {"a": 0.0}


def test_config_has_expected_weights_summing_to_one() -> None:
    weights = scoring_config()["weights"]

    assert "popularity_fit" not in weights, "Spotify popularity alanını kaldırdı"
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["prompt_similarity"] == pytest.approx(0.30)


def test_taste_sub_weights_sum_to_one() -> None:
    taste = scoring_config()["taste"]

    assert taste["tag_cosine_weight"] + taste["nearest_artist_weight"] == pytest.approx(1.0)
