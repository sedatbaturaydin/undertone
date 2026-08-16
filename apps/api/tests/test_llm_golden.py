"""Golden canlı test — OpenAI'nin GERÇEK sözleşmesini ve kalitesini ölçer.

`OPENAI_LIVE=1` olmadan her zaman atlanır: normal suite ağa çıkmaz (2C/2D dersleri).
`TECH_STACK §6.3` kriterlerinin ölçüm yeri: schema adherence (fallback'e düşmeme),
ontology dışı etiket oranı (enum sayesinde 0 beklenir), TR/EN tutarlılığı.

Çalıştırma: OPENAI_LIVE=1 uv run pytest tests/test_llm_golden.py -v
Maliyet: 8 çağrı × ~$0.002 ≈ $0.02.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.schemas.intent import IntentSource
from app.services.llm.openai import OpenAIPromptInterpreter
from app.services.metadata.ontology import canonical_tags

pytestmark = pytest.mark.skipif(
    os.environ.get("OPENAI_LIVE") != "1",
    reason="Canlı OpenAI testi; OPENAI_LIVE=1 ile açılır",
)

CASES = [
    json.loads(line)
    for line in (Path(__file__).parent / "golden_prompts.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
    if line.strip()
]


def make_interpreter() -> OpenAIPromptInterpreter:
    settings = get_settings()
    assert settings.openai_api_key, "OPENAI_API_KEY gerekli"
    return OpenAIPromptInterpreter(
        settings.openai_api_key,
        settings.llm_model or "gpt-4.1-mini",
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


@pytest.mark.parametrize("case", CASES, ids=[c["prompt"][:40] for c in CASES])
async def test_golden_prompt(case: dict) -> None:
    intent = await make_interpreter().interpret(case["prompt"], playlist_length=25)

    # Schema adherence: fallback'e düşmek başarısızlıktır.
    assert intent.source is IntentSource.openai, "sağlayıcı/şema hatası: fallback'e düştü"

    # Ontology dışı etiket: enum sayesinde 0 beklenir.
    assert set(intent.semantic_tags) <= set(canonical_tags())

    if expected := case.get("expected_any"):
        assert set(intent.semantic_tags) & set(expected), (
            f"beklenen etiketlerden hiçbiri yok: {expected} ∉ {sorted(intent.semantic_tags)}"
        )
    for tag in case.get("forbidden", []):
        assert tag not in intent.semantic_tags, f"yasak etiket üretildi: {tag}"
    if genres_any := case.get("expected_preferred_genres_any"):
        assert set(intent.preferred_genres) & set(genres_any), (
            f"mood'dan genre çıkarımı boş: {genres_any} ∉ {intent.preferred_genres}"
        )
    if case.get("expected_preferred_genres_empty"):
        assert intent.preferred_genres == [], (
            "mood-only istekte genre çıkarımı yasak (V2 spec §4.2)"
        )
    if length := case.get("expected_length"):
        assert intent.playlist_length == length
    for artist in case.get("expected_reference_artists", []):
        assert artist in intent.reference_artists
    for genre in case.get("expected_excluded_genres", []):
        assert genre in intent.excluded_genres
