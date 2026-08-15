"""Spotify HTTP çağrılarının ortak davranışı.

İstemci kurulumu ve 429 yeniden denemesi hem token uçlarında (oauth.py) hem Web API
çağrılarında (client.py) aynı; iki yerde ayrı ayrı durursa biri güncellenip diğeri
unutulur.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx

from app.services.spotify.errors import SpotifyQuotaExceeded, SpotifyUnavailable

# 20 sn: yavaş DNS çözümlemesi olan geliştirme makinelerinde 10 sn yetmiyordu
# (bkz. Settings.prefer_ipv4_egress).
TIMEOUT = httpx.Timeout(20.0)

# Rate limit'te tek yeniden deneme; daha fazlası kullanıcı akışını bekletir.
_MAX_RETRY_AFTER_SECONDS = 10.0


def build_client(
    *,
    prefer_ipv4: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.AsyncClient:
    if transport is not None:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=transport, headers=headers)
    if not prefer_ipv4:
        return httpx.AsyncClient(timeout=TIMEOUT, headers=headers)
    # Yerel adresi IPv4'e bağlamak çözümlemeyi AF_INET'e indirger ve AAAA sorgusunun
    # zaman aşımını beklemekten kurtarır.
    return httpx.AsyncClient(
        timeout=TIMEOUT,
        headers=headers,
        transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
    )


def retry_after_seconds(response: httpx.Response) -> float:
    """Retry-After başlığını saniyeye çevirir; makul olmayan değerleri kırpar."""
    raw = response.headers.get("Retry-After", "1")
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 1.0
    return min(max(seconds, 0.0), _MAX_RETRY_AFTER_SECONDS)


async def send_with_retry(
    client_factory: Callable[[], httpx.AsyncClient],
    request: Callable[[httpx.AsyncClient], Awaitable[httpx.Response]],
) -> httpx.Response:
    """İsteği gönderir; 429 gelirse Retry-After kadar bekleyip bir kez daha dener.

    İstemci her denemede yeniden kuruluyor: bekleme sırasında açık bağlantı tutmanın
    faydası yok ve çağıranlar zaten kısa ömürlü istemci kullanıyor.
    """
    attempt = 0
    while True:
        try:
            async with client_factory() as client:
                response = await request(client)
        except httpx.HTTPError as exc:
            raise SpotifyUnavailable("Spotify'a bağlanılamadı") from exc

        if response.status_code != httpx.codes.TOO_MANY_REQUESTS:
            return response
        if _is_quota_exceeded(response):
            # Kota 429'u rate-limit 429'u değil: Retry-After ile geçmiyor ve her
            # deneme kotayı tazeliyor (canlı gözlem 2026-08-16). Hemen fırlat ki
            # çağıran kalan çağrıları iptal edebilsin.
            raise SpotifyQuotaExceeded("Spotify uç kotası tükendi (QUOTA_EXCEEDED)")
        if attempt >= 1:
            raise SpotifyUnavailable("Spotify istek sınırına takıldı")

        attempt += 1
        await asyncio.sleep(retry_after_seconds(response))


def _is_quota_exceeded(response: httpx.Response) -> bool:
    try:
        payload = response.json()
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    return (payload.get("error") or {}).get("reason") == "QUOTA_EXCEEDED"
