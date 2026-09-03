"""Geri bildirim uçları.

`client` fixture'ı bellek içi repolarla kuruyor; şemanın kendi garantileri
(kısmi tekil indeksler, CHECK'ler) `tests/sql/test_feedback_repo.py`de gerçek
Postgres'te doğrulanıyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
from tests.conftest import TEST_USER_ID, make_token

GENERATION_ID = "44444444-4444-4444-8444-444444444444"
PLAYLIST_ID = "55555555-5555-4555-8555-555555555555"
OTHER_USER_ID = "66666666-6666-4666-8666-666666666666"


def make_generation() -> Generation:
    return Generation(
        id=GENERATION_ID,
        status=GenerationStatus.completed,
        prompt="gece yürüyüşü",
        created_at=datetime.now(UTC),
        playlist=Playlist(
            id=PLAYLIST_ID,
            title="Gece Yürüyüşü",
            description="",
            items=[
                PlaylistItem(position=1, track_name="Roygbiv", artist_name="Boards of Canada"),
                PlaylistItem(position=2, track_name="Xtal", artist_name="Aphex Twin"),
            ],
        ),
    )


@pytest.fixture
async def seeded_playlist(client: TestClient, repos) -> str:
    _, generations, _, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    return PLAYLIST_ID


def test_put_playlist_feedback_returns_state(client, auth_headers, seeded_playlist) -> None:
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "up"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    # Sebep sözlükleri gövdede HER ZAMAN var, boş da olsa (spec 2026-09-03 §5):
    # istemci `item_reasons[position]` okuyabilmek için alanın varlığına
    # güvenebilmeli, iki farklı gövde şekliyle uğraşmamalı.
    assert response.json() == {
        "playlist": "up",
        "playlist_reason": None,
        "items": {},
        "item_reasons": {},
    }


def test_get_returns_what_put_wrote(client, auth_headers, seeded_playlist) -> None:
    client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "down"},
        headers=auth_headers,
    )
    client.put(
        f"/api/v1/playlists/{seeded_playlist}/items/1/feedback",
        json={"value": "less_artist"},
        headers=auth_headers,
    )

    response = client.get(f"/api/v1/playlists/{seeded_playlist}/feedback", headers=auth_headers)
    assert response.json() == {
        "playlist": "down",
        "playlist_reason": None,
        "items": {"1": "less_artist"},
        "item_reasons": {},
    }


def test_null_clears_the_feedback(client, auth_headers, seeded_playlist) -> None:
    client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "up"},
        headers=auth_headers,
    )
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": None},
        headers=auth_headers,
    )
    assert response.json()["playlist"] is None


def test_repeated_put_is_idempotent(client, auth_headers, seeded_playlist) -> None:
    """Toggle İSTEMCİDE: aynı değeri iki kez yazmak silmemeli (spec §3.2).

    Sunucuda toggle olsaydı ağ tekrarı -- aynı isteğin iki kez ulaşması -- geri
    bildirimi sessizce silerdi.
    """
    for _ in range(2):
        response = client.put(
            f"/api/v1/playlists/{seeded_playlist}/feedback",
            json={"value": "up"},
            headers=auth_headers,
        )
    assert response.json()["playlist"] == "up"


def test_less_artist_is_rejected_at_playlist_level(client, auth_headers, seeded_playlist) -> None:
    """Playlist düzeyinde "bu sanatçıdan daha az" anlamsız: hangi sanatçı?"""
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "less_artist"},
        headers=auth_headers,
    )
    assert response.status_code == 422


def test_invalid_value_is_rejected(client, auth_headers, seeded_playlist) -> None:
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/items/1/feedback",
        json={"value": "harika"},
        headers=auth_headers,
    )
    assert response.status_code == 422


def test_unknown_position_is_404(client, auth_headers, seeded_playlist) -> None:
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/items/99/feedback",
        json={"value": "up"},
        headers=auth_headers,
    )
    assert response.status_code == 404


def test_unknown_playlist_is_404(client, auth_headers, seeded_playlist) -> None:
    response = client.get(
        "/api/v1/playlists/77777777-7777-4777-8777-777777777777/feedback",
        headers=auth_headers,
    )
    assert response.status_code == 404


def test_someone_elses_playlist_is_404(client, seeded_playlist) -> None:
    """403 varlığı sızdırır; mevcut desen 404 (playlists.py'nin aynısı)."""
    other = {"Authorization": f"Bearer {make_token(sub=OTHER_USER_ID)}"}
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "up"},
        headers=other,
    )
    assert response.status_code == 404


def test_someone_elses_feedback_is_not_visible(client, auth_headers, seeded_playlist) -> None:
    """Sahiplik 404'ü tek savunma değil: repo da `user_id` filtreliyor."""
    client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "up"},
        headers=auth_headers,
    )
    other = {"Authorization": f"Bearer {make_token(sub=OTHER_USER_ID)}"}
    response = client.get(f"/api/v1/playlists/{seeded_playlist}/feedback", headers=other)
    assert response.status_code == 404


def test_feedback_requires_auth(client, seeded_playlist) -> None:
    assert client.get(f"/api/v1/playlists/{seeded_playlist}/feedback").status_code == 401


# --- Sebep kodları (spec 2026-09-03) ----------------------------------------------


def test_sebep_kaydediliyor_ve_GET_te_donuyor(client, auth_headers, seeded_playlist) -> None:
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/items/1/feedback",
        json={"value": "down", "reason": "wrong_track"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["item_reasons"] == {"1": "wrong_track"}

    again = client.get(f"/api/v1/playlists/{seeded_playlist}/feedback", headers=auth_headers)
    assert again.json()["item_reasons"] == {"1": "wrong_track"}


def test_up_ile_sebep_422(client, auth_headers, seeded_playlist) -> None:
    """Sessizce düşürmüyoruz: istemci yanlış gövde gönderiyorsa öğrenmeli."""
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/items/1/feedback",
        json={"value": "up", "reason": "wrong_track"},
        headers=auth_headers,
    )

    assert response.status_code == 422


def test_playlist_ucu_wrong_track_422(client, auth_headers, seeded_playlist) -> None:
    """Bir liste için "sanatçı doğru, şarkı yanlış" anlamsız."""
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "down", "reason": "wrong_track"},
        headers=auth_headers,
    )

    assert response.status_code == 422


def test_playlist_duzeyi_sebep_kaydediliyor(client, auth_headers, seeded_playlist) -> None:
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/feedback",
        json={"value": "down", "reason": "too_familiar"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["playlist_reason"] == "too_familiar"


def test_sebepsiz_down_hala_calisiyor(client, auth_headers, seeded_playlist) -> None:
    """Sebep opsiyonel: sebep alanını hiç bilmeyen bir istemci aynen çalışmalı."""
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist}/items/1/feedback",
        json={"value": "down"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["items"] == {"1": "down"}
    assert response.json()["item_reasons"] == {}
