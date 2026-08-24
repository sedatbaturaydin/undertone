"""Kredi uçları (spec §6.4)."""

from __future__ import annotations

import asyncio

from tests.conftest import TEST_USER_ID


def test_get_credits_opens_account_with_welcome_package(client, auth_headers) -> None:
    res = client.get("/api/v1/credits", headers=auth_headers)

    assert res.status_code == 200
    body = res.json()
    # Ana ekranın ilk açılışı kullanıcıyı kredili hâle getiriyor; üretim denemesini
    # beklemiyor.
    assert body["paid_balance"] == 15
    assert body["free_balance"] == 10
    assert body["total"] == 25
    assert body["next_refresh_at"].endswith("+03:00")


def test_get_credits_requires_auth(client) -> None:
    res = client.get("/api/v1/credits")
    assert res.status_code in (401, 403)


# --- Task 7: `POST /generations` kredi zorlaması -----------------------------------
#
# Brief'in taslak testleri `await client.post(...)` + `@pytest.mark.asyncio`
# kullanıyordu: `client` fixture'ı SENKRON bir starlette `TestClient` ve
# `asyncio_mode = "auto"` (pyproject.toml) sayesinde bu depoda hiçbir test dosyası
# o işareti kullanmıyor. Burada senkron test fonksiyonları + `asyncio.run(...)`
# (bu depodaki mevcut kalıp, bkz. `test_generations.py`de `asyncio.run` kullanımı)
# tercih edildi; `CreditService.spend` gibi async çağrılar gerektiğinde bu yoldan
# çalıştırılıyor.


def test_generation_returns_402_when_out_of_credits(client, auth_headers, credit_service) -> None:
    async def _burn_all_credits() -> None:
        # 25 kredinin tamamını yak (hoş geldin paketi 15 + aylık ücretsiz 10).
        for i in range(25):
            await credit_service.spend(
                TEST_USER_ID, generation_id=f"aaaaaaaa-0000-0000-0000-{i:012d}"
            )

    asyncio.run(_burn_all_credits())

    res = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )

    assert res.status_code == 402
    body = res.json()["detail"]
    assert body["code"] == "insufficient_credits"
    assert body["free_balance"] == 0
    assert body["paid_balance"] == 0
    assert "next_refresh_at" in body


def test_generation_does_not_call_llm_when_out_of_credits(
    client, auth_headers, credit_service, spy_picker, spotify_ready
) -> None:
    # `spotify_ready` bilerek eklendi: onsuz istek zaten "Spotify yapılandırılmamış"
    # 503'üne düşer ve `spy_picker` hiç çağrılmaz -- iddia YANLIŞ SEBEPLE geçer
    # (kredi bloğu değil, eksik yapılandırma). Spotify hazırken picker'a giden yol
    # gerçekten açık, bu yüzden call_count == 0 tek başına kredi bloğunu kanıtlıyor.
    async def _burn_all_credits() -> None:
        for i in range(25):
            await credit_service.spend(
                TEST_USER_ID, generation_id=f"bbbbbbbb-0000-0000-0000-{i:012d}"
            )

    asyncio.run(_burn_all_credits())

    client.post("/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers)

    # Kredi kontrolü LLM'den ÖNCE: yoksa parası olmayan kullanıcı için token
    # harcanırdı ve tavan işlevini görmezdi.
    assert spy_picker.call_count == 0


def test_successful_generation_spends_one_credit(client, auth_headers, spotify_ready) -> None:
    before = client.get("/api/v1/credits", headers=auth_headers).json()["total"]

    res = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )
    assert res.status_code == 201

    after = client.get("/api/v1/credits", headers=auth_headers).json()["total"]
    assert after == before - 1


def test_failed_generation_refunds_the_credit(client, auth_headers, failing_pipeline) -> None:
    before = client.get("/api/v1/credits", headers=auth_headers).json()["total"]

    res = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )
    assert res.status_code == 502

    after = client.get("/api/v1/credits", headers=auth_headers).json()["total"]
    # 502 "havuz boş" canlıda görüldü; kullanıcı alamadığı playlist için ödememeli.
    assert after == before


def test_enforcement_can_be_switched_off(
    client, auth_headers, credit_service, credits_disabled, spotify_ready
) -> None:
    async def _burn_all_credits() -> None:
        for i in range(25):
            await credit_service.spend(
                TEST_USER_ID, generation_id=f"cccccccc-0000-0000-0000-{i:012d}"
            )

    asyncio.run(_burn_all_credits())

    res = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )

    assert res.status_code == 201


def test_idempotency_key_reused_for_different_generation_is_a_client_error(
    client, auth_headers, spotify_ready
) -> None:
    """`idempotency_key` başka bir üretim için zaten kullanılmışsa istemci hatası:
    502/500 değil, 409 (kaynak zaten farklı bir `generation_id`ye bağlı -- Task 7,
    kontrolör kararı). İlk istek gerçek bir üretim tüketir; ikinci istek AYNI
    anahtarla ama farklı (endpoint'in kendi ürettiği) `generation_id` ile çakışır."""
    headers = {**auth_headers, "Idempotency-Key": "tekrar-kullanilan-anahtar"}

    first = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=headers
    )
    assert first.status_code == 201

    second = client.post(
        "/api/v1/generations", json={"prompt": "başka bir prompt"}, headers=headers
    )

    assert second.status_code == 409
    assert "idempotency" in second.json()["detail"].lower() or "anahtar" in second.json()[
        "detail"
    ].lower()
