"""SQLAlchemy tabanlı repository implementasyonu.

ORM nesneleri bu katmanın dışına çıkmaz; sınırda `app.schemas.generation` modellerine
çevrilir. Böylece endpoint'ler ve testler ORM'e bağlanmaz.
"""

from __future__ import annotations

import uuid
from datetime import UTC
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    GeneratedPlaylist,
    GeneratedPlaylistItem,
    GenerationRequest,
    User,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem


def _to_uuid(value: str) -> uuid.UUID:
    return uuid.UUID(value)


def _to_schema(row: GenerationRequest) -> Generation:
    playlist: Playlist | None = None
    if row.playlist is not None:
        playlist = Playlist(
            id=str(row.playlist.id),
            title=row.playlist.title,
            description=row.playlist.description,
            provider_playlist_id=row.playlist.provider_playlist_id,
            items=[
                PlaylistItem(
                    position=item.position,
                    track_name=item.track_name,
                    artist_name=item.artist_name,
                    album_name=item.album_name,
                    provider_track_id=item.provider_track_id,
                    relevance_score=item.relevance_score,
                    explanation=item.explanation,
                )
                for item in row.playlist.items
            ],
        )
    return Generation(
        id=str(row.id),
        status=GenerationStatus(row.status),
        prompt=row.raw_prompt,
        created_at=row.created_at,
        completed_at=row.completed_at,
        playlist=playlist,
        # Faz 1: üretim hâlâ sahte. Gerçek boru hattı geldiğinde bu alan
        # generation_requests'e kolon olarak taşınacak.
        is_stub=True,
    )


class SqlUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_user(self, user_id: str, email: str | None) -> None:
        # Tek statement'lık upsert: token doğrulandıktan sonra her istekte çalışıyor,
        # SELECT+INSERT ikilisi gereksiz round trip ve yarış koşulu demek olurdu.
        statement = (
            insert(User)
            .values(id=_to_uuid(user_id), email=email)
            .on_conflict_do_update(
                index_elements=[User.id],
                set_={"email": email, "updated_at": func.now()},
            )
        )
        await self.session.execute(statement)
        await self.session.commit()

    async def delete_user(self, user_id: str) -> bool:
        # cast: AsyncSession.execute Result[Any] olarak tiplenmiş, DML'de dönen gerçek
        # nesne CursorResult ve `rowcount` yalnızca onda tanımlı.
        result = cast(
            "CursorResult[Any]",
            await self.session.execute(delete(User).where(User.id == _to_uuid(user_id))),
        )
        await self.session.commit()
        return result.rowcount > 0


class SqlGenerationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, user_id: str, generation: Generation) -> Generation:
        request = GenerationRequest(
            id=_to_uuid(generation.id),
            user_id=_to_uuid(user_id),
            raw_prompt=generation.prompt,
            status=generation.status.value,
            created_at=generation.created_at.astimezone(UTC),
            completed_at=generation.completed_at,
        )
        if generation.playlist is not None:
            request.playlist = GeneratedPlaylist(
                id=_to_uuid(generation.playlist.id),
                user_id=_to_uuid(user_id),
                title=generation.playlist.title,
                description=generation.playlist.description,
                provider_playlist_id=generation.playlist.provider_playlist_id,
                items=[
                    GeneratedPlaylistItem(
                        position=item.position,
                        track_name=item.track_name,
                        artist_name=item.artist_name,
                        album_name=item.album_name,
                        provider_track_id=item.provider_track_id,
                        relevance_score=item.relevance_score,
                        explanation=item.explanation,
                    )
                    for item in generation.playlist.items
                ],
            )
        self.session.add(request)
        await self.session.commit()
        await self.session.refresh(request)
        return _to_schema(request)

    async def get(self, user_id: str, generation_id: str) -> Generation | None:
        try:
            request_id = _to_uuid(generation_id)
        except ValueError:
            # Geçersiz formatlı id, 404 olarak ele alınır; 500 değil.
            return None
        result = await self.session.execute(
            select(GenerationRequest).where(
                GenerationRequest.id == request_id,
                GenerationRequest.user_id == _to_uuid(user_id),
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_schema(row)

    async def list_for_user(self, user_id: str) -> list[Generation]:
        result = await self.session.execute(
            select(GenerationRequest)
            .where(GenerationRequest.user_id == _to_uuid(user_id))
            .order_by(GenerationRequest.created_at.desc())
        )
        return [_to_schema(row) for row in result.scalars().all()]
