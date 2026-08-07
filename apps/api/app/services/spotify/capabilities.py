"""Spotify capability probe'u.

MVP.md §8.3: bağlantı kurulduğunda kullanılabilir endpoint'ler kaydedilmeli, böylece
Spotify tarafındaki erişim daralması öneri motorunu sessizce kırmasın.

2D'nin canlı denemesi bu listenin eksik olduğunu gösterdi: Şubat 2026 migrasyonunun
kaldırdığı uçlar 403 veriyordu ama probe onları hiç denemediği için sorun bağlantıda
değil export anında göründü. Artık 2D'nin dayandığı iki uç da problanıyor:

* `track_read` — çözümleme merdiveninin 1. adımı ve ISRC backfill bunu kullanıyor.
  Sabit, popüler bir parça kimliğiyle problanıyor; parça katalogdan kalkarsa 404 döner
  ve bu da "erişim var" demektir (ölçülen şey parçanın varlığı değil uca erişim).
* `playlist_write` — export bunu kullanıyor. Yazma ucu yan etkisiz problanamaz
  sanılır ama yolu var: **kasıtlı geçersiz gövde** (zorunlu `name` alanı yok).
  Yetki reddedilirse Spotify 403 döndürüyor; yetki geçilirse doğrulamaya ulaşılıp
  400 "Missing required field: name" dönüyor ve hiçbir şey oluşmuyor. Canlıda
  doğrulandı (2026-08-07). Yani bu probe'da "izin var"ın kanıtı 400'dür; 201 görünürse
  Spotify boş gövdeden playlist yaratmaya başlamış demektir — `allowed=False` ve
  kayıtlı durum koduyla görünür olur, sessizce geçmez.

Yalnızca gerçekten kullandığımız endpoint'ler problanır. Audio Features, Audio Analysis,
Recommendations ve Related Artists bilinçli olarak listede yok
(docs/TECH_STACK.md §15.21) — onlara bağımlılık kurmuyoruz, varlıklarını sorgulamamıza
da gerek yok.

Probe'lar paralel çalışıyor: bu geliştirme makinesinde her dış çağrı yavaş DNS nedeniyle
gecikiyor ve sıralı beş istek bağlantı akışını kabul edilemez biçimde uzatırdı
(bkz. docs/ROADMAP.md "Ortam notu").
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from app.services.spotify.client import SpotifyClient

# Probe için sabit parça: yaygın, katalogdan kalkma olasılığı düşük.
_PROBE_TRACK_ID = "3n3Ppam7vgaVa1iaRUc9Lp"


@dataclass(frozen=True)
class Probe:
    path: str
    method: str = "GET"
    params: dict[str, str | int] = field(default_factory=dict)
    body: dict[str, object] | None = None
    # "Erişim var" sayılan durum kodları. Yazma probe'unda 400: geçersiz gövde
    # doğrulamaya ulaştıysa yetki geçilmiş demektir.
    allowed_statuses: tuple[int, ...] = (200,)


PROBES: dict[str, Probe] = {
    "top_artists": Probe("/v1/me/top/artists", params={"limit": 1}),
    "recently_played": Probe("/v1/me/player/recently-played", params={"limit": 1}),
    "search": Probe("/v1/search", params={"q": "a", "type": "track", "limit": 1}),
    "track_read": Probe(f"/v1/tracks/{_PROBE_TRACK_ID}", allowed_statuses=(200, 404)),
    "playlist_write": Probe("/v1/me/playlists", method="POST", body={}, allowed_statuses=(400,)),
}


async def _run_probe(client: SpotifyClient, probe: Probe) -> int:
    if probe.method == "POST":
        return await client.probe_write(probe.path, dict(probe.body or {}))
    return await client.probe(probe.path, probe.params)


async def probe_capabilities(client: SpotifyClient) -> dict[str, dict[str, object]]:
    names = list(PROBES)
    statuses = await asyncio.gather(*(_run_probe(client, p) for p in PROBES.values()))
    return {
        name: {"allowed": status in PROBES[name].allowed_statuses, "status": status}
        for name, status in zip(names, statuses, strict=True)
    }
