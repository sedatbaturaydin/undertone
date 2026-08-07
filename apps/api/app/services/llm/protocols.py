"""Prompt yorumlama arayüzü (TECH_STACK §6.2).

Endpoint'ler yalnızca bu Protocol'ü bilir; sağlayıcının yanıt şekli sınırın dışına
çıkmaz. `AnthropicPromptInterpreter`/Gemini eklenirse aynı imzayla gelir ve geçiş
golden set ölçümüyle yapılır (§6.3).
"""

from __future__ import annotations

from typing import Protocol

from app.schemas.intent import PromptIntent


class PromptInterpreter(Protocol):
    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        """Serbest metni intent'e çevirir.

        Hata fırlatmaz: sağlayıcı hatası / zaman aşımı / şema ihlalinde
        `source="fallback"` işaretli deterministik intent döner — üretim akışı LLM
        yüzünden düşmez (MVP §8.10).
        """
        ...
