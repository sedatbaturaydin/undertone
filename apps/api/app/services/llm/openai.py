"""OpenAI chat completions üzerinden prompt yorumlama.

Düz httpx (kullanıcı kararı, 2026-08-08): yeni bağımlılık yok, Spotify/MusicBrainz/
Wikidata istemcileriyle aynı zaman aşımı/IPv4/test deseni. İstemci kurulumu
spotify/http.py'dekiyle aynı gerekçeyle yerel: paketler arası import sınırı korunuyor
(metadata/http.py de aynı nedenle kendi kopyasını taşıyor).

Loglanan şey user metni DEĞİL (TECH_STACK §6.5): model, token sayıları, süre, sonuç.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx

from app.schemas.intent import PromptIntent
from app.services.llm.errors import LLMResponseInvalid
from app.services.llm.fallback import fallback_intent
from app.services.llm.schema import SYSTEM_PROMPT, intent_json_schema, to_prompt_intent

logger = logging.getLogger(__name__)

API_URL = "https://api.openai.com/v1/chat/completions"

# p50 ≤ 5 sn bütçesini LLM domine ediyor (DESIGN_NOTES §2.1); 15 sn sert tavan,
# aşımı fallback'e düşer, kullanıcıyı süresiz bekletmez.
LLM_TIMEOUT_SECONDS = 15.0

# 429'daki Retry-After tavanı: kullanıcı senkron bekliyor, daha fazlası bekletilemez.
_MAX_RETRY_AFTER_SECONDS = 10.0


class OpenAIPromptInterpreter:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        timeout = httpx.Timeout(LLM_TIMEOUT_SECONDS)
        if self._transport is not None:
            return httpx.AsyncClient(timeout=timeout, headers=headers, transport=self._transport)
        if not self._prefer_ipv4:
            return httpx.AsyncClient(timeout=timeout, headers=headers)
        # AF_INET'e indirger; AAAA zaman aşımı beklenmez (ROADMAP "Ortam notu").
        return httpx.AsyncClient(
            timeout=timeout,
            headers=headers,
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )

    def _body(self, prompt: str) -> dict:
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "prompt_intent",
                    "strict": True,
                    "schema": intent_json_schema(),
                },
            },
        }

    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        started = time.monotonic()
        try:
            payload = await self._call_with_single_retry(prompt)
            raw = json.loads(payload["choices"][0]["message"]["content"])
            intent = to_prompt_intent(raw, default_length=playlist_length)
        except (
            httpx.HTTPError,
            LLMResponseInvalid,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "LLM intent üretilemedi, fallback: %s (%.1f sn)",
                type(exc).__name__,
                time.monotonic() - started,
            )
            return fallback_intent(playlist_length)

        usage = payload.get("usage") or {}
        logger.info(
            "llm intent: model=%s girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return intent

    async def _call_with_single_retry(self, prompt: str) -> dict:
        """429/5xx'te tek deneme daha; ikinci başarısızlıkta hata çağırana çıkar
        (interpret fallback'e çevirir)."""
        body = self._body(prompt)
        for attempt in (0, 1):
            async with self._client() as client:
                response = await client.post(API_URL, json=body)
            if response.status_code == httpx.codes.OK:
                return response.json()
            retryable = response.status_code == 429 or response.status_code >= 500
            if attempt == 1 or not retryable:
                raise httpx.HTTPStatusError(
                    f"OpenAI {response.status_code} döndü",
                    request=response.request,
                    response=response,
                )
            if response.status_code == 429:
                raw = response.headers.get("Retry-After", "1")
                try:
                    delay = float(raw)
                except ValueError:
                    delay = 1.0
                await asyncio.sleep(min(max(delay, 0.0), _MAX_RETRY_AFTER_SECONDS))
        raise AssertionError("erişilemez")  # for döngüsü her yolda return/raise eder
