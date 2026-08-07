"""LLM katmanının iç hataları. Protocol sınırının dışına çıkmazlar:
`interpret` bunları yakalayıp fallback intent'e çevirir."""

from __future__ import annotations


class LLMResponseInvalid(Exception):
    """Yanıt JSON'u şemaya uydurulamıyor; kurtarma yok, fallback var."""
