"""Hesap silme akışı.

Sıra bilinçli: önce uygulama verisi, sonra Supabase auth kaydı. Ters sırada auth kaydı
silinip app verisi kalırsa erişilemeyen yetim veri oluşur.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_admin_client
from app.main import app
from app.schemas.integration import ProviderConnection
from tests.conftest import TEST_USER_ID


class FakeAdminClient:
    def __init__(self, fail: bool = False) -> None:
        self.deleted: list[str] = []
        self.fail = fail

    async def delete_user(self, user_id: str) -> None:
        if self.fail:
            raise RuntimeError("admin API hatası")
        self.deleted.append(user_id)


@pytest.fixture
def admin() -> Iterator[FakeAdminClient]:
    client = FakeAdminClient()
    app.dependency_overrides[get_admin_client] = lambda: client
    yield client
    app.dependency_overrides.pop(get_admin_client, None)


def test_delete_me_removes_app_data_and_auth_user(
    client: TestClient, auth_headers: dict[str, str], repos, admin: FakeAdminClient
) -> None:
    users, _, _, _ = repos
    client.post("/api/v1/generations", headers=auth_headers, json={"prompt": "test"})

    resp = client.delete("/api/v1/me", headers=auth_headers)

    assert resp.status_code == 204
    assert users.emails == {}
    assert admin.deleted == [TEST_USER_ID]


def test_delete_me_requires_auth(client: TestClient) -> None:
    assert client.delete("/api/v1/me").status_code == 401


def test_delete_me_without_admin_client_still_clears_app_data(
    client: TestClient, auth_headers: dict[str, str], repos
) -> None:
    """Service role key yoksa (yerel geliştirme) app verisi yine silinir."""
    app.dependency_overrides[get_admin_client] = lambda: None
    try:
        users, _, _, _ = repos
        resp = client.delete("/api/v1/me", headers=auth_headers)
        assert resp.status_code == 204
        assert users.emails == {}
    finally:
        app.dependency_overrides.pop(get_admin_client, None)


def test_delete_me_removes_spotify_connection(
    client: TestClient, auth_headers: dict[str, str], repos, admin: FakeAdminClient
) -> None:
    """Hesap silindiğinde streaming bağlantısı da gider (DB'de cascade, bellekte bind)."""
    _, _, connections, _ = repos
    # Depoya doğrudan yazılıyor: bu test senkron TestClient içinde koşuyor ve async
    # `upsert`'i çağırmak ayrı bir event loop yönetimi gerektirirdi.
    connections._store[(TEST_USER_ID, "spotify")] = ProviderConnection(
        provider="spotify",
        provider_user_id="spotify-user-1",
        encrypted_refresh_token="gAAAAA",
        connected_at=datetime(2026, 8, 2, 12, 0, tzinfo=UTC),
    )

    resp = client.delete("/api/v1/me", headers=auth_headers)

    assert resp.status_code == 204
    assert connections._store == {}


def test_delete_me_reports_admin_failure(
    client: TestClient, auth_headers: dict[str, str], repos
) -> None:
    failing = FakeAdminClient(fail=True)
    app.dependency_overrides[get_admin_client] = lambda: failing
    try:
        resp = client.delete("/api/v1/me", headers=auth_headers)
        assert resp.status_code == 500
        assert "auth kaydı" in resp.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_admin_client, None)
