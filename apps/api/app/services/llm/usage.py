"""LLM çağrısının token kullanımı.

Girdi dokümanı §21 üretim başına token ve maliyet istiyor. Token sayıları buradan
üretim metadata'sına taşınıyor; **maliyet burada hesaplanmıyor.** Fiyat tablosu
kodda tutulursa sessizce eskir ve yanlış bir sayı hiç sayı olmamasından kötüdür:
maliyet, fiyatın yaşadığı yerde (kredi sistemi) token sayısından hesaplanacak.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LlmUsage:
    """Tek bir çağrının token sayıları. Sağlayıcı vermezse sıfır kalır — uydurma
    değer yazılmıyor (hattın geri kalanıyla aynı ilke)."""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    def __add__(self, other: LlmUsage) -> LlmUsage:
        """İki pass'in kullanımını toplar: metadata üretim başına tek sayı taşıyor."""
        return LlmUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
        )


def usage_from_payload(payload: dict) -> LlmUsage:
    """OpenAI yanıtının `usage` bloğunu okur. Eksik/bozuksa sıfır döner."""
    raw = payload.get("usage")
    if not isinstance(raw, dict):
        return LlmUsage()
    prompt = raw.get("prompt_tokens")
    completion = raw.get("completion_tokens")
    return LlmUsage(
        prompt_tokens=prompt if isinstance(prompt, int) else 0,
        completion_tokens=completion if isinstance(completion, int) else 0,
    )
