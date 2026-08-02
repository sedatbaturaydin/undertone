from __future__ import annotations

from collections.abc import Iterator

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_generation_repository,
    get_listening_repository,
    get_streaming_repository,
    get_user_repository,
)
from app.core.config import Settings, get_settings
from app.main import app
from app.repositories.memory import (
    InMemoryGenerationRepository,
    InMemoryListeningSnapshotRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryUserRepository,
)

# Supabase her zaman UUID formatında `sub` üretir; testler de bunu taklit ediyor çünkü
# users.id bir UUID kolonu ve get_current_user formatı doğruluyor.
TEST_USER_ID = "3f1b9c4e-8a2d-4c7f-9e51-2b6d0a7c1e84"
TEST_USER_EMAIL = "test@example.com"

Repos = tuple[
    InMemoryUserRepository,
    InMemoryGenerationRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryListeningSnapshotRepository,
]


@pytest.fixture
def repos() -> Repos:
    """Her test için taze bellek içi depo — testler arası veri sızıntısı olmaz."""
    users = InMemoryUserRepository()
    generations = InMemoryGenerationRepository()
    connections = InMemoryStreamingConnectionRepository()
    snapshots = InMemoryListeningSnapshotRepository()
    users.bind_generations(generations)
    users.bind_connections(connections)
    users.bind_snapshots(snapshots)
    return users, generations, connections, snapshots


@pytest.fixture
def client(repos: Repos) -> Iterator[TestClient]:
    users, generations, connections, snapshots = repos
    # Endpoint testleri auth modundan bağımsız olmalı: .env'de SUPABASE_URL dolu olduğunda
    # JWKS modu devreye girer, gerçek ağ çağrısı yapar ve testlerin imzasız token'ı
    # reddedilir. Auth modlarının kendisi test_security.py'de ayrıca test ediliyor.
    # monkeypatch yerine dependency_overrides: Depends(get_settings) fonksiyon nesnesini
    # import anında yakalar, modül attribute'unu değiştirmek etkisiz kalır.
    test_settings = Settings(_env_file=None, app_env="development")  # type: ignore[call-arg]
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_generation_repository] = lambda: generations
    app.dependency_overrides[get_streaming_repository] = lambda: connections
    app.dependency_overrides[get_listening_repository] = lambda: snapshots
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_token(sub: str = TEST_USER_ID, email: str = TEST_USER_EMAIL) -> str:
    """Dev-mode auth için imza doğrulaması yapılmadan çözülebilen bir token üretir."""
    return jwt.encode(
        {"sub": sub, "email": email},
        "dev-secret-key-at-least-32-bytes-long!!",
        algorithm="HS256",
    )


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token()}"}
