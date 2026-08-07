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


# --- Faz 3: intent ve rate limit ---------------------------------------------------


def test_generation_without_key_gets_fallback_intent(client, auth_headers) -> None:
    """Anahtarsız `pnpm api:dev` çalışmaya devam eder (Faz 1'den beri süren ilke):
    interpreter None -> fallback intent, üretim yine 201."""
    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "hüzünlü bir şey"}
    )

    assert response.status_code == 201
    intent = response.json()["parsed_intent"]
    assert intent is not None
    assert intent["source"] == "fallback"
    assert intent["playlist_length"] == 25


def test_generation_with_interpreter_stores_llm_intent(client, auth_headers) -> None:
    from app.api.dependencies import get_prompt_interpreter
    from app.main import app
    from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent

    class FakeInterpreter:
        async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
            return PromptIntent(
                semantic_tags={"melancholic": 0.9},
                intensity_curve=IntensityCurve(
                    start=0.2, end=0.6, shape=IntensityShape.gradual_rise
                ),
                discovery_ratio=0.5,
                familiarity_ratio=0.5,
                contexts=["late_night"],
                preferred_genres=[],
                excluded_genres=[],
                reference_artists=[],
                excluded_artists=[],
                playlist_length=12,
                source=IntentSource.openai,
            )

    app.dependency_overrides[get_prompt_interpreter] = lambda: FakeInterpreter()
    try:
        response = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "gece"}
        )
    finally:
        app.dependency_overrides.pop(get_prompt_interpreter, None)

    assert response.status_code == 201
    body = response.json()
    assert body["parsed_intent"]["source"] == "openai"
    assert body["parsed_intent"]["semantic_tags"] == {"melancholic": 0.9}
    # Intent'in uzunluğu stub'a da geçiyor (kullanıcı prompt'ta sayı verdiyse kazanır).
    assert len(body["playlist"]["items"]) == 12


def test_sixth_generation_in_a_minute_is_rate_limited(client, auth_headers) -> None:
    """LLM çağrısından ÖNCE kesilir: korunan şey maliyet."""
    for _ in range(5):
        ok = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "x"}
        )
        assert ok.status_code == 201

    blocked = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "x"}
    )

    assert blocked.status_code == 429
    assert "dakika" in blocked.json()["detail"]
