"""Prompt yorumlama arayüzü (TECH_STACK §6.2).

Endpoint'ler yalnızca bu Protocol'ü bilir; sağlayıcının yanıt şekli sınırın dışına
çıkmaz. `AnthropicPromptInterpreter`/Gemini eklenirse aynı imzayla gelir ve geçiş
golden set ölçümüyle yapılır (§6.3).
"""

from __future__ import annotations

from typing import Protocol

from app.schemas.intent import PromptIntent
from app.services.generation.llm_playlist import SuggestedTrack
from app.services.generation.taste_profile import TasteProfile


class PromptInterpreter(Protocol):
    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        """Serbest metni intent'e çevirir.

        Hata fırlatmaz: sağlayıcı hatası / zaman aşımı / şema ihlalinde
        `source="fallback"` işaretli deterministik intent döner — üretim akışı LLM
        yüzünden düşmez (MVP §8.10).
        """
        ...


class PlaylistGenerator(Protocol):
    async def generate(
        self, prompt: str, profile: TasteProfile, *, count: int
    ) -> list[SuggestedTrack]:
        """İstek ve zevk profilinden playlist üretir.

        Başarısızlıkta `PlaylistGenerationFailed` yükseltir — bu Protocol'ün
        kardeşlerinden kasıtlı farkı (bkz. errors.py).
        """
        ...
