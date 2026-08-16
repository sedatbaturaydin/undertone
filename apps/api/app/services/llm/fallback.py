"""Deterministik fallback intent.

Üç yol buraya düşer: sağlayıcı hatası/zaman aşımı (retry sonrası), şema ihlali,
anahtar yokluğu. Üretim akışı LLM yüzünden düşmez (MVP §8.10): nötr intent'le devam
eder. `semantic_tags` bilinçli boş — prompt_similarity nötr skora düşsün (MVP §8.6).
"""

from __future__ import annotations

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent


def fallback_intent(playlist_length: int) -> PromptIntent:
    return PromptIntent(
        semantic_tags={},
        negative_semantics={},
        intensity_curve=IntensityCurve(start=0.5, end=0.5, shape=IntensityShape.flat),
        discovery_ratio=0.3,
        familiarity_ratio=0.7,
        contexts=[],
        preferred_genres=[],
        excluded_genres=[],
        reference_artists=[],
        excluded_artists=[],
        playlist_length=max(10, min(playlist_length, 50)),
        source=IntentSource.fallback,
    )
