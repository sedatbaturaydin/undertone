"""OpenAI yorumlayıcısının sözleşmesi: hata fırlatmaz, fallback'e düşer.

Bu testler MockTransport ile OpenAI'nin sözleşmesini DEĞİL bizim davranışımızı
kanıtlar (2D'nin dersi); sözleşme golden canlı testte (`test_llm_golden.py`) ölçülür.
"""

from __future__ import annotations

import json

import httpx

from app.schemas.intent import IntentSource
from app.services.llm.openai import OpenAIPromptInterpreter

RAW_OK = {
    "semantic_tags": [{"tag": "melancholic", "weight": 0.8}],
    "intensity_curve": {"start": 0.2, "end": 0.5, "shape": "gradual_rise"},
    "discovery_ratio": 0.4,
    "familiarity_ratio": 0.6,
    "contexts": ["late_night"],
    "preferred_genres": [],
    "excluded_genres": [],
    "reference_artists": [],
    "excluded_artists": [],
    "playlist_length": None,
}


def completion(payload: dict) -> dict:
    return {
        "choices": [{"message": {"content": json.dumps(payload)}}],
        "usage": {"prompt_tokens": 900, "completion_tokens": 120},
    }


def make(handler) -> OpenAIPromptInterpreter:
    return OpenAIPromptInterpreter(
        "sk-test", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )


async def test_success_builds_openai_intent() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode()))
        return httpx.Response(200, json=completion(RAW_OK))

    intent = await make(handler).interpret("hüzünlü gece yürüyüşü", playlist_length=25)

    assert intent.source is IntentSource.openai
    assert intent.semantic_tags == {"melancholic": 0.8}

    body = seen[0]
    assert body["model"] == "gpt-4.1-mini"
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    # Kullanıcı metni yalnızca user mesajında; sistem talimatı ayrı.
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user"]
    assert body["messages"][1]["content"] == "hüzünlü gece yürüyüşü"


async def test_provider_500_falls_back_after_single_retry() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={})

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.fallback
    assert intent.playlist_length == 25
    assert calls == 2  # ilk deneme + tek retry


async def test_429_retries_once_with_retry_after() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json=completion(RAW_OK))

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.openai
    assert calls == 2


async def test_network_error_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    intent = await make(handler).interpret("x", playlist_length=30)

    assert intent.source is IntentSource.fallback
    assert intent.playlist_length == 30


async def test_malformed_json_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "bu json değil {"}}], "usage": {}},
        )

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.fallback


async def test_schema_violation_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=completion({"yanlis": "sekil"}))

    intent = await make(handler).interpret("x", playlist_length=25)

    assert intent.source is IntentSource.fallback
