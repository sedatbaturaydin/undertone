"""Prompt analizi çıktısının şeması.

`TECH_STACK §6.4`'ün şeması, spec'te gerekçelenen sapmalarla: `source` alanı (LLM'li
üretimle fallback'i ayırt etmeden MVP §11 metrikleri ölçülemez) ve `shape`'in enum
olması (tüketicisi Faz 4'ün sıralaması; serbest string orada eşlenemezdi).

Bu model hem API yanıtında (`Generation.parsed_intent`) hem `parsed_intent_json`
kolonunda yaşıyor; LLM'e giden şema BU DEĞİL — o, strict modun kısıtlarına göre
`app/services/llm/schema.py`'de ayrıca kurulur.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class IntentSource(StrEnum):
    openai = "openai"
    fallback = "fallback"


class IntensityShape(StrEnum):
    flat = "flat"
    gradual_rise = "gradual_rise"
    gradual_fall = "gradual_fall"
    peak_middle = "peak_middle"
    wave = "wave"


class IntensityCurve(BaseModel):
    start: float = Field(ge=0, le=1)
    end: float = Field(ge=0, le=1)
    shape: IntensityShape


class PromptIntent(BaseModel):
    # Kanonik ontology etiketi -> [0,1] ağırlık. Anahtarlar yalnızca
    # music_ontology.v2.json'daki 53 etiketten gelebilir; bunu üretim tarafında
    # LLM şemasının enum'u, savunma olarak da schema.py'nin dönüşümü garanti eder.
    semantic_tags: dict[str, float]
    # V2 spec §4.3 soft negatif: "ama dramatik olmasın". Sert dışlamanın
    # (excluded_*) aksine adayı elemez, prompt_similarity'den düşer. Default boş:
    # eski parsed_intent_json kayıtları alansız parse olmalı.
    negative_semantics: dict[str, float] = Field(default_factory=dict)
    intensity_curve: IntensityCurve
    discovery_ratio: float = Field(ge=0, le=1)
    # familiarity_ratio ve contexts kaldırıldı (2026-08-16, V2 spec §4.5): parse
    # ediliyor ama hiç tüketilmiyorlardı; eski kayıtlar extra='ignore' ile parse
    # olmaya devam eder.
    preferred_genres: list[str]
    excluded_genres: list[str]
    reference_artists: list[str]
    excluded_artists: list[str]
    playlist_length: int = Field(ge=10, le=50)
    source: IntentSource
