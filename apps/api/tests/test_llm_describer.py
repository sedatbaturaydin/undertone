"""Betimleyici istemci: sahte transport, gerçek ağ yok.

Hattın ilkesi: kaynak hatası turu düşürmez. Bu yüzden her hata yolu boş liste
döndürmeli — istisna fırlatmak işçiyi durdururdu.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.services.llm import openai as openai_module
from app.services.llm.openai import OpenAIArtistDescriber, OpenAIPromptInterpreter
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


def test_describer_timeout_fits_a_full_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Betimleyici, kullanıcıya bakan yorumlayıcıdan çok daha uzun beklemeli.

    Canlı bulgu (2026-08-20): 20 sanatçılık grup 29,0 sn sürüyor (956 prompt +
    1172 completion token; darboğaz completion üretimi, grupla doğrusal büyür).
    `_build_client` zaman aşımını iki çağıran için ortak tutuyordu ve değer
    `LLM_TIMEOUT_SECONDS = 15` idi — o tavan prompt yorumlayıcısı için konmuş,
    çünkü orada kullanıcı senkron bekliyor (DESIGN_NOTES §2.1). Betimleyici arka
    plan işi, kimse beklemiyor; 15 sn her doldurma turunu ReadTimeout'a düşürüyor
    ve tur `hedef=20 yanıt=0 yazılan=0` ile boş dönüyordu.
    """
    seen: list[float] = []
    real = openai_module._build_client

    def spy(
        api_key: str,
        prefer_ipv4: bool,
        transport: httpx.AsyncBaseTransport | None,
        timeout_seconds: float,
    ) -> httpx.AsyncClient:
        seen.append(timeout_seconds)
        return real(api_key, prefer_ipv4, transport, timeout_seconds)

    monkeypatch.setattr(openai_module, "_build_client", spy)

    payload = completion({"artists": []})
    describer = OpenAIArtistDescriber("k", "m", transport=respond(payload))
    asyncio.run(describer.describe(TARGETS))

    assert seen, "istemci kurulmadı"
    # Ölçülen 29 sn'nin en az iki katı: yük ve grup büyüklüğü değişkenliğine pay.
    assert seen[0] >= 60.0, f"betimleme zaman aşımı bir grubu taşımıyor: {seen[0]} sn"
    assert seen[0] > openai_module.LLM_TIMEOUT_SECONDS, (
        "betimleyici kullanıcıya bakan tavanı miras almamalı"
    )


def test_interpreter_keeps_the_user_facing_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Betimleyicinin uzun tavanı yorumlayıcıya sızmamalı.

    Yorumlayıcıda kullanıcı senkron bekliyor: 15 sn sert tavan kalmalı, aşımı
    fallback'e düşmeli. Bu test iki yolun ayrı kalmasını koruyor.
    """
    seen: list[float] = []
    real = openai_module._build_client

    def spy(
        api_key: str,
        prefer_ipv4: bool,
        transport: httpx.AsyncBaseTransport | None,
        timeout_seconds: float,
    ) -> httpx.AsyncClient:
        seen.append(timeout_seconds)
        return real(api_key, prefer_ipv4, transport, timeout_seconds)

    monkeypatch.setattr(openai_module, "_build_client", spy)

    payload = completion({"artists": []})
    interpreter = OpenAIPromptInterpreter("k", "m", transport=respond(payload))
    asyncio.run(interpreter.interpret("gece yürüyüşü", playlist_length=25))

    assert seen == [openai_module.LLM_TIMEOUT_SECONDS]
