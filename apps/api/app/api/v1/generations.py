"""Playlist üretimi endpoint'leri.

Üretim hâlâ sahte (`stub_generator`); gerçek boru hattı Faz 3-5'te gelecek. Saklama
artık repository katmanı üzerinden yapılıyor, yani DATABASE_URL varsa kalıcı.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import CurrentUser, GenerationRepoDep
from app.schemas.generation import Generation, GenerationCreate
from app.services.playlists.stub_generator import generate_stub

router = APIRouter(prefix="/generations", tags=["generations"])


@router.post("", response_model=Generation, status_code=status.HTTP_201_CREATED)
async def create_generation(
    payload: GenerationCreate, user: CurrentUser, generations: GenerationRepoDep
) -> Generation:
    generation_id = str(uuid.uuid4())
    generation = generate_stub(generation_id, payload.prompt, payload.playlist_length)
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
