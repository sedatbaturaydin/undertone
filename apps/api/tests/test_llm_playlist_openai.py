"""OpenAI playlist üreticisi. Sahte transport: testler gerçek ağa çıkmaz."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.taste_profile import build_taste_profile
from app.services.llm import openai as openai_module
from app.services.llm.errors import PlaylistGenerationFailed
from app.services.llm.openai import PLAYLIST_TIMEOUT_SECONDS, OpenAIPlaylistGenerator


def _profile():
    item = SnapshotItem(
        rank=1,
        provider_track_id="t1",
        weight=1.0,
        item_metadata={"name": "Tempest", "artist_names": ["Ethel Cain"]},
    )
    return build_taste_profile(
        [
            Snapshot(
                snapshot_type=SnapshotType.top_tracks,
                captured_at=datetime.now(UTC),
                items=[item],
            )
        ]
    )


def _ok_response(content: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 2459, "completion_tokens": 482},
        },
    )


async def test_generate_returns_parsed_tracks() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return _ok_response({"tracks": [{"title": "Bobby", "artist": "Alex G"}]})

    generator = OpenAIPlaylistGenerator(
        "k", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )

    tracks = await generator.generate("umutlu sarkilar", _profile(), count=30)

    assert [(t.title, t.artist) for t in tracks] == [("Bobby", "Alex G")]
    assert captured["body"]["model"] == "gpt-4.1-mini"
    assert "Ethel Cain" in captured["body"]["messages"][1]["content"]


async def test_network_failure_raises_instead_of_returning_empty() -> None:
    """Kardeş sınıflardan ayrıldığı yer: boş playlist sessiz başarısızlıktır."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("yok")

    generator = OpenAIPlaylistGenerator(
        "k", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )

    with pytest.raises(PlaylistGenerationFailed):
        await generator.generate("umutlu sarkilar", _profile(), count=30)


async def test_malformed_json_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "{bozuk"}}]})

    generator = OpenAIPlaylistGenerator(
        "k", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )

    with pytest.raises(PlaylistGenerationFailed):
        await generator.generate("umutlu sarkilar", _profile(), count=30)


async def test_uses_its_own_timeout_not_the_interpreter_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Paylaşılan zaman aşımı iki farklı gecikme kısıtını taşıyamaz: yorumlayıcıda
    kullanıcı 15 sn bekliyor, üretim tek başına ~12 sn (commit 4607ae9 dersi).

    Eski hâli yalnızca iki modül sabitini karşılaştırıyordu
    (`PLAYLIST_TIMEOUT_SECONDS > LLM_TIMEOUT_SECONDS`); `_build_client`'a hangi
    değerin GİTTİĞİNİ hiç doğrulamıyordu. `generate` yanlışlıkla
    `LLM_TIMEOUT_SECONDS`'ı geçirecek şekilde refaktör edilse bu test yine yeşil
    kalırdı — tam olarak commit 4607ae9'daki hatanın şekli. Bunun yerine
    `_build_client`'ı casusla sarıp gerçekten hangi zaman aşımıyla çağrıldığını
    yakalıyoruz."""
    captured: dict[str, float] = {}
    original_build_client = openai_module._build_client

    def _spy_build_client(
        api_key: str,
        prefer_ipv4: bool,
        transport,
        timeout_seconds: float,
    ):
        captured["timeout_seconds"] = timeout_seconds
        return original_build_client(api_key, prefer_ipv4, transport, timeout_seconds)

    monkeypatch.setattr(openai_module, "_build_client", _spy_build_client)

    def handler(request: httpx.Request) -> httpx.Response:
        return _ok_response({"tracks": [{"title": "Bobby", "artist": "Alex G"}]})

    generator = OpenAIPlaylistGenerator(
        "k", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )

    await generator.generate("umutlu sarkilar", _profile(), count=30)

    assert captured["timeout_seconds"] == PLAYLIST_TIMEOUT_SECONDS
