import jwt
from fastapi.testclient import TestClient

from tests.conftest import TEST_USER_EMAIL, TEST_USER_ID, make_token


def test_me_requires_auth(client: TestClient) -> None:
    resp = client.get("/api/v1/me")
    assert resp.status_code == 401


def test_me_returns_user(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.get("/api/v1/me", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == TEST_USER_ID
    assert body["email"] == TEST_USER_EMAIL


def test_invalid_token_rejected(client: TestClient) -> None:
    resp = client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


def test_non_uuid_subject_rejected(client: TestClient) -> None:
    """Supabase her zaman UUID sub üretir; başka bir şey ya sahte ya bozuk token."""
    resp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {make_token(sub='abc')}"})
    assert resp.status_code == 401


def test_missing_subject_rejected(client: TestClient) -> None:
    token = jwt.encode({"email": "t@example.com"}, "x" * 40, algorithm="HS256")
    resp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_authenticated_request_creates_user_row(
    client: TestClient, auth_headers: dict[str, str], repos
) -> None:
    users, _, _, _ = repos
    assert users.emails == {}

    client.get("/api/v1/me", headers=auth_headers)

    assert users.emails[TEST_USER_ID] == TEST_USER_EMAIL


def test_email_change_updates_user_row(client: TestClient, repos) -> None:
    users, _, _, _ = repos
    client.get("/api/v1/me", headers={"Authorization": f"Bearer {make_token()}"})
    client.get(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {make_token(email='yeni@example.com')}"},
    )

    assert users.emails[TEST_USER_ID] == "yeni@example.com"
