"""Kredi uçları (spec §6.4)."""

from __future__ import annotations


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
