from fastapi.testclient import TestClient


def test_create_generation_returns_stub_playlist(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.post(
        "/api/v1/generations",
        headers=auth_headers,
        json={"prompt": "Gece yürüyüşü için hüzünlü ama karanlık olmayan", "playlist_length": 15},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "completed"
    assert body["is_stub"] is True
    assert body["playlist"] is not None
    assert len(body["playlist"]["items"]) == 15
    assert body["playlist"]["items"][0]["position"] == 1


def test_generation_roundtrip(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = client.post(
        "/api/v1/generations",
        headers=auth_headers,
        json={"prompt": "sakin sabah"},
    ).json()
    gid = created["id"]

    fetched = client.get(f"/api/v1/generations/{gid}", headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == gid

    listed = client.get("/api/v1/generations", headers=auth_headers)
    assert listed.status_code == 200
    assert any(g["id"] == gid for g in listed.json())


def test_generation_requires_auth(client: TestClient) -> None:
    resp = client.post("/api/v1/generations", json={"prompt": "x"})
    assert resp.status_code == 401


def test_prompt_validation(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post("/api/v1/generations", headers=auth_headers, json={"prompt": ""})
    assert resp.status_code == 422
