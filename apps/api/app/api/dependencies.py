"""Ortak FastAPI dependency'leri."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.security import AuthError, decode_supabase_jwt
from app.db.session import get_sessionmaker
from app.repositories.memory import InMemoryGenerationRepository, InMemoryUserRepository
from app.repositories.protocols import GenerationRepository, UserRepository
from app.repositories.sql import SqlGenerationRepository, SqlUserRepository
from app.schemas.user import User
from app.services.auth.admin import SupabaseAdminClient

_bearer = HTTPBearer(auto_error=False)

SettingsDep = Annotated[Settings, Depends(get_settings)]

# Süreç ömürlü bellek içi depolar: DATABASE_URL yokken kullanılır. Modül seviyesinde
# tutuluyor ki istekler arasında veri korunsun.
_memory_users = InMemoryUserRepository()
_memory_generations = InMemoryGenerationRepository()
_memory_users.bind_generations(_memory_generations)


async def get_user_repository(settings: SettingsDep) -> AsyncIterator[UserRepository]:
    """DATABASE_URL varsa SQL, yoksa bellek içi depo."""
    if not settings.has_database:
        yield _memory_users
        return
    maker = get_sessionmaker()
    assert maker is not None  # has_database True ise sessionmaker da vardır
    async with maker() as session:
        yield SqlUserRepository(session)


async def get_generation_repository(
    settings: SettingsDep,
) -> AsyncIterator[GenerationRepository]:
    if not settings.has_database:
        yield _memory_generations
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlGenerationRepository(session)


UserRepoDep = Annotated[UserRepository, Depends(get_user_repository)]
GenerationRepoDep = Annotated[GenerationRepository, Depends(get_generation_repository)]


async def get_current_user(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    users: UserRepoDep,
) -> User:
    if credentials is None:
        raise AuthError("Authorization header eksik")

    claims = decode_supabase_jwt(credentials.credentials, settings)
    user_id = claims.get("sub")
    if not user_id:
        raise AuthError("Token 'sub' claim'i içermiyor")

    try:
        # Supabase daima UUID sub üretir. Format doğrulaması, UUID kolonuna geçersiz
        # değer gitmesini engeller ve 500 yerine 401 döndürmemizi sağlar.
        uuid.UUID(str(user_id))
    except ValueError as exc:
        raise AuthError("Token 'sub' claim'i geçerli bir UUID değil") from exc

    user = User(id=str(user_id), email=claims.get("email"))
    # Kullanıcı kaydı ilk kimlikli istekte oluşturulur (JIT provisioning): trigger
    # kurmaya veya auth.users'a FK bağlamaya gerek kalmaz.
    await users.ensure_user(user.id, user.email)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_admin_client(settings: SettingsDep) -> SupabaseAdminClient | None:
    """Service role key yapılandırılmamışsa None — yerel geliştirmede silme yarım çalışır."""
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return None
    return SupabaseAdminClient(
        settings.supabase_url,
        settings.supabase_service_role_key,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


AdminClientDep = Annotated[SupabaseAdminClient | None, Depends(get_admin_client)]
