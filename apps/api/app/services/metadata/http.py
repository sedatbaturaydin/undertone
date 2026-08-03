"""Metadata sağlayıcılarının ortak HTTP davranışı.

`spotify/http.py` ile aynı gerekçe: istemci kurulumu ve yeniden deneme iki sağlayıcıda
da aynı. İki fark var:

* MusicBrainz rate limit'i `503` ile bildiriyor, Spotify gibi `429` ile değil — ikisi de
  yeniden denenir.
* `404` bir arıza değil, "kayıt yok" demek; `None` dönüyor ki çağıran negatif cache
  yazabilsin. Diğer beklenmeyen durumlar `MetadataUnavailable`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx

from app.services.metadata.errors import MetadataUnavailable

# 20 sn: yavaş DNS çözümlemesi olan geliştirme makinelerinde 10 sn yetmiyordu
# (bkz. Settings.prefer_ipv4_egress ve docs/ROADMAP.md ortam notu).
TIMEOUT = httpx.Timeout(20.0)

# Tek yeniden deneme; daha fazlası kuyruk turunu uzatır ve iş zaten backoff ile geri
# geliyor.
_MAX_RETRY_AFTER_SECONDS = 10.0

_RETRYABLE = frozenset({httpx.codes.TOO_MANY_REQUESTS, httpx.codes.SERVICE_UNAVAILABLE})

ClientFactory = Callable[[], httpx.AsyncClient]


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


async def get_json(
    client_factory: ClientFactory,
    url: str,
    *,
    params: dict[str, str | int] | None = None,
) -> dict | list | None:
    """GET yapar, JSON döner. `404` → `None`. Rate limit'te bir kez yeniden dener.

    İstemci her denemede yeniden kuruluyor: bekleme sırasında açık bağlantı tutmanın
    faydası yok (`spotify/http.py` ile aynı gerekçe).
    """
    attempt = 0
    while True:
        try:
            async with client_factory() as client:
                response = await client.get(url, params=params)
        except httpx.TimeoutException as exc:
            # MusicBrainz arama ucu gözlemlenebilir sıklıkta zaman aşımına uğruyor
            # (canlı denemede 6 çağrının 2'si). İş düzeyi backoff bunu kurtarıyor ama
            # 1/5/25 dakika gecikmeyle; burada tek bir yeniden deneme çok daha ucuz.
            if attempt >= 1:
                raise MetadataUnavailable(
                    f"Metadata sağlayıcısı zaman aşımına uğradı: {url}"
                ) from exc
            attempt += 1
            continue
        except httpx.HTTPError as exc:
            raise MetadataUnavailable(f"Metadata sağlayıcısına bağlanılamadı: {url}") from exc

        if response.status_code == httpx.codes.NOT_FOUND:
            return None

        if response.status_code in _RETRYABLE:
            if attempt >= 1:
                raise MetadataUnavailable(f"Metadata sağlayıcısı istek sınırında: {url}")
            attempt += 1
            await asyncio.sleep(retry_after_seconds(response))
            continue

        if response.status_code != httpx.codes.OK:
            raise MetadataUnavailable(
                f"Metadata sağlayıcısı beklenmeyen durum döndürdü: {response.status_code}"
            )

        try:
            return response.json()
        except ValueError as exc:
            raise MetadataUnavailable("Metadata yanıtı JSON değil") from exc
