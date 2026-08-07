"""Playlist üretimi endpoint'leri.

Faz 3: prompt önce intent'e çevriliyor (`parsed_intent_json` doluyor); playlist
üretimi stub kalıyor, intent'i Faz 4'ün öneri motoru tüketecek.

Rate limit LLM çağrısından ÖNCE: korunan şey maliyet (TECH_STACK §6.5). Limiter
süreç içi ve modül seviyesinde — istekler arasında yaşamalı; dev-mode tek süreç
için yeterli, gerçek dağıtık limit Faz 6'nın işi.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import CurrentUser, GenerationRepoDep, PromptInterpreterDep
from app.core.ratelimit import SlidingWindowLimiter
from app.schemas.generation import Generation, GenerationCreate
from app.services.llm.fallback import fallback_intent
from app.services.playlists.stub_generator import generate_stub

router = APIRouter(prefix="/generations", tags=["generations"])

_limiter = SlidingWindowLimiter(limit=5, window_seconds=60.0)


@router.post("", response_model=Generation, status_code=status.HTTP_201_CREATED)
async def create_generation(
    payload: GenerationCreate,
    user: CurrentUser,
    generations: GenerationRepoDep,
    interpreter: PromptInterpreterDep,
) -> Generation:
    if not _limiter.allow(user.id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Çok sık üretim isteği: bir dakika içinde en fazla 5 playlist üretebilirsin",
        )

    if interpreter is None:
        # Anahtarsız kurulum: dev akışı LLM'siz de çalışır (Faz 1'den beri süren ilke).
        intent = fallback_intent(payload.playlist_length)
    else:
        intent = await interpreter.interpret(
            payload.prompt, playlist_length=payload.playlist_length
        )

    generation_id = str(uuid.uuid4())
    # Kullanıcı prompt'ta açıkça sayı verdiyse intent'inki kazanır (spec §4).
    generation = generate_stub(generation_id, payload.prompt, intent.playlist_length)
    generation.parsed_intent = intent
    return await generations.create(user.id, generation)


@router.get("", response_model=list[Generation])
async def list_generations(user: CurrentUser, generations: GenerationRepoDep) -> list[Generation]:
    return await generations.list_for_user(user.id)


@router.get("/{generation_id}", response_model=Generation)
async def get_generation(
    generation_id: str, user: CurrentUser, generations: GenerationRepoDep
) -> Generation:
    generation = await generations.get(user.id, generation_id)
    if generation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Üretim bulunamadı")
    return generation
