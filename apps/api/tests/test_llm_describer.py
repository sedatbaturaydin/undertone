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
