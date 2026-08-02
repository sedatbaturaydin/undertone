"""Spotify capability probe'u.

MVP.md §8.3: bağlantı kurulduğunda kullanılabilir endpoint'ler kaydedilmeli, böylece
Spotify tarafındaki erişim daralması öneri motorunu sessizce kırmasın.

Yalnızca gerçekten kullandığımız endpoint'ler problanır. Audio Features, Audio Analysis,
Recommendations ve Related Artists bilinçli olarak listede yok
(docs/TECH_STACK.md §15.21) — onlara bağımlılık kurmuyoruz, varlıklarını sorgulamamıza
da gerek yok.

Probe'lar paralel çalışıyor: bu geliştirme makinesinde her dış çağrı yavaş DNS nedeniyle
gecikiyor ve sıralı üç istek bağlantı akışını kabul edilemez biçimde uzatırdı
(bkz. docs/ROADMAP.md "Ortam notu").
"""

from __future__ import annotations

import asyncio

from app.services.spotify.client import SpotifyClient

PROBES: dict[str, tuple[str, dict[str, str | int]]] = {
    "top_artists": ("/v1/me/top/artists", {"limit": 1}),
    "recently_played": ("/v1/me/player/recently-played", {"limit": 1}),
    "search": ("/v1/search", {"q": "a", "type": "track", "limit": 1}),
}


async def probe_capabilities(client: SpotifyClient) -> dict[str, dict[str, object]]:
    names = list(PROBES)
    statuses = await asyncio.gather(
        *(client.probe(path, params) for path, params in PROBES.values())
    )
    return {
        name: {"allowed": status == 200, "status": status}
        for name, status in zip(names, statuses, strict=True)
    }
