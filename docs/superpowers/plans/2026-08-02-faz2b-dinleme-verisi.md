# Faz 2B — Dinleme Verisi Senkronizasyonu Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kullanıcının Spotify dinleme sinyalleri (top tracks, top artists, recently played) sağlayıcıdan bağımsız biçimde çekilip saklansın ve uygulamada görünsün.

**Architecture:** `MusicProvider` Protocol'ü nötr modellerle tanımlanır; `SpotifyMusicProvider` Spotify yanıtlarını bu modellere normalize eder. `listening/sync.py` yalnızca Protocol'ü görür, yedi çağrıyı paralel yapar ve snapshot'ları yazar. Kullanıcı başına sağlayıcı/tip/aralık kombinasyonu için tek satır tutulur; her senkron değiştirir.

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy 2.x async / Alembic / httpx / pytest. Expo SDK 57 / React Native / TypeScript / TanStack Query.

**Referans spec:** `docs/superpowers/specs/2026-08-02-faz2b-dinleme-verisi-design.md`

## Global Constraints

- Python `>=3.12`; ruff `line-length = 100`, `select = ["E", "F", "I", "UP", "B", "ASYNC"]`; pyright `typeCheckingMode = "basic"`; pytest `asyncio_mode = "auto"`.
- TypeScript `strict: true`; path alias `@/*` → `./src/*`.
- Kod yorumları **Türkçe** ve **neden** yapıldığını açıklar (`TECH_STACK §15.16`). Mevcut dosyaların üslubunu taklit et.
- **Yeni bağımlılık eklenmez** — ne Python ne mobil. Her şey mevcut stack ile yazılır.
- Spotify `Audio Features`, `Audio Analysis`, `Recommendations`, `Related Artists` endpointleri **kullanılmaz** (`TECH_STACK §15.21`).
- Token'lar loglanmaz (`§7.3`). `prefer_ipv4_egress` her yeni httpx istemcisine geçirilir.
- Sağlayıcıya özgü modeller domain katmanına sızmaz (`§15.23`): `listening/sync.py` yalnızca `MusicProvider` ve nötr modelleri görür.
- Test komutları repo kökünden: `pnpm api:test`, `pnpm api:lint`, `pnpm api:typecheck`, `pnpm api:migrate:check`. Tek dosya için `cd apps/api && uv run pytest tests/<dosya>`.
- SQL entegrasyon testleri `TEST_DATABASE_URL` gerektirir ve şemayı sıfırlar. Kullanıcı dev veritabanının sıfırlanmasına izin verdi (2026-08-02).
- Her task kendi commit'iyle biter. Dal: `faz2b-dinleme-verisi` (`main`'den açılır).
- Tüm yollar repo kökü (`C:\Users\sedat\source\repos\theneedledrop`) baz alınır.

---

## Dosya Yapısı

**Oluşturulacak:**

| Dosya | Sorumluluk |
|---|---|
| `apps/api/app/services/spotify/http.py` | Ortak httpx istemci kurulumu ve 429 yeniden denemesi |
| `apps/api/app/services/music/__init__.py` | Paket |
| `apps/api/app/services/music/models.py` | `TimeRange`, `ProviderArtist`, `ProviderTrack`, `PlayEvent` |
| `apps/api/app/services/music/protocols.py` | `MusicProvider` Protocol'ü |
| `apps/api/app/services/spotify/provider.py` | `SpotifyMusicProvider` |
| `apps/api/app/models/listening.py` | `ListeningSnapshot`, `ListeningSnapshotItem` |
| `apps/api/migrations/versions/0003_faz2b_listening_snapshots.py` | İki tablo |
| `apps/api/app/schemas/listening.py` | Repository sınır tipleri + API modelleri |
| `apps/api/app/services/listening/__init__.py` | Paket |
| `apps/api/app/services/listening/errors.py` | `ListeningSyncFailed` |
| `apps/api/app/services/listening/sync.py` | Senkron orkestrasyonu |
| `apps/api/app/api/v1/listening.py` | `GET /api/v1/listening` |
| `apps/api/tests/test_spotify_http.py` | Ortak retry yardımcısı testleri |
| `apps/api/tests/test_spotify_provider.py` | Normalizasyon testleri |
| `apps/api/tests/test_listening_sync.py` | Senkron servisi testleri |
| `apps/api/tests/test_listening_endpoints.py` | Endpoint testleri |

**Değiştirilecek:**

| Dosya | Değişiklik |
|---|---|
| `apps/api/app/services/spotify/oauth.py` | 429 mantığı `http.py`'ye taşınır |
| `apps/api/app/services/spotify/client.py` | `http.py` kullanır, `get_json()` eklenir |
| `apps/api/app/models/__init__.py` | Yeni modellerin export'u |
| `apps/api/app/repositories/protocols.py` | `ListeningSnapshotRepository` |
| `apps/api/app/repositories/memory.py`, `sql.py` | İki implementasyon |
| `apps/api/app/api/dependencies.py` | `ListeningSnapshotRepoDep`, `SpotifyTokenManagerDep` |
| `apps/api/app/api/v1/integrations.py` | `POST /sync` |
| `apps/api/app/api/v1/router.py` | `listening` router'ı |
| `apps/api/tests/conftest.py` | Dört depolu `repos` fixture'ı |
| `apps/api/tests/test_repositories.py` | Snapshot deposu testleri |
| `apps/mobile/src/lib/types.ts`, `api.ts`, `spotify.ts` | Yeni tipler, çağrılar, bağlantı sonrası senkron |
| `apps/mobile/src/app/settings/integrations.tsx` | Son senkron, yenile düğmesi, top 5 listeleri |

---

## Task 0: Dal aç

- [ ] **Step 1: `main` üzerinde olduğunu doğrula ve dal aç**

```bash
git -C . status --short          # boş olmalı
git checkout main
git checkout -b faz2b-dinleme-verisi
git branch --show-current        # faz2b-dinleme-verisi
```

---

## Task 1: Ortak Spotify HTTP yardımcısı

429 yeniden deneme mantığı şu an yalnızca `oauth.py`'de. Provider çağrıları da rate
limit görecek, o yüzden tek yere taşınıyor.

**Files:**
- Create: `apps/api/app/services/spotify/http.py`
- Modify: `apps/api/app/services/spotify/oauth.py`, `apps/api/app/services/spotify/client.py`
- Test: `apps/api/tests/test_spotify_http.py`

**Interfaces:**
- Consumes: `app.services.spotify.errors.SpotifyUnavailable`
- Produces:
  - `app.services.spotify.http.TIMEOUT: httpx.Timeout`
  - `build_client(*, prefer_ipv4: bool = False, transport: httpx.AsyncBaseTransport | None = None, headers: dict[str, str] | None = None) -> httpx.AsyncClient`
  - `send_with_retry(client_factory: Callable[[], httpx.AsyncClient], request: Callable[[httpx.AsyncClient], Awaitable[httpx.Response]]) -> httpx.Response`
  - `retry_after_seconds(response: httpx.Response) -> float`
  - `SpotifyClient.get_json(path: str, params: dict[str, str | int]) -> dict[str, Any]`

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_spotify_http.py`:

```python
"""Spotify HTTP ortak davranışları.

429 yeniden denemesi hem token uçlarında hem Web API çağrılarında gerekiyor;
davranışı tek yerde tanımlanıp burada sabitleniyor.
"""

from __future__ import annotations

import httpx
import pytest

from app.services.spotify.errors import SpotifyUnavailable
from app.services.spotify.http import build_client, retry_after_seconds, send_with_retry


def factory(handler):
    return lambda: build_client(transport=httpx.MockTransport(handler))


async def test_returns_response_without_retry() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"ok": True})

    response = await send_with_retry(
        factory(handler), lambda c: c.get("https://api.spotify.com/v1/me")
    )

    assert response.status_code == 200
    assert len(calls) == 1


async def test_retries_once_on_429() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={})

    response = await send_with_retry(
        factory(handler), lambda c: c.get("https://api.spotify.com/v1/me")
    )

    assert response.status_code == 200
    assert len(calls) == 2


async def test_second_429_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with pytest.raises(SpotifyUnavailable):
        await send_with_retry(factory(handler), lambda c: c.get("https://api.spotify.com/v1/me"))


async def test_connection_error_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    with pytest.raises(SpotifyUnavailable):
        await send_with_retry(factory(handler), lambda c: c.get("https://api.spotify.com/v1/me"))


def test_retry_after_is_clamped() -> None:
    """Spotify bazen dakikalarca bekleme isteyebiliyor; kullanıcıyı o kadar bekletmeyiz."""
    assert retry_after_seconds(httpx.Response(429, headers={"Retry-After": "9999"})) == 10.0
    assert retry_after_seconds(httpx.Response(429, headers={"Retry-After": "-5"})) == 0.0
    assert retry_after_seconds(httpx.Response(429)) == 1.0
    assert retry_after_seconds(httpx.Response(429, headers={"Retry-After": "bozuk"})) == 1.0
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_http.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.spotify.http'`

- [ ] **Step 3: `http.py`'yi yaz**

```python
"""Spotify HTTP çağrılarının ortak davranışı.

İstemci kurulumu ve 429 yeniden denemesi hem token uçlarında (oauth.py) hem Web API
çağrılarında (client.py) aynı; iki yerde ayrı ayrı durursa biri güncellenip diğeri
unutulur.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx

from app.services.spotify.errors import SpotifyUnavailable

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
        if attempt >= 1:
            raise SpotifyUnavailable("Spotify istek sınırına takıldı")

        attempt += 1
        await asyncio.sleep(retry_after_seconds(response))
```

- [ ] **Step 4: Testin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_http.py -q`
Expected: PASS (5 test)

- [ ] **Step 5: `oauth.py`'yi ortak yardımcıya geçir**

`oauth.py`'de `_TIMEOUT`, `_MAX_RETRY_AFTER_SECONDS`, `_client`, `_post_with_retry` ve
`_retry_after_seconds` silinir. `import asyncio` de gider. Yeni import:

```python
from app.services.spotify.http import build_client, send_with_retry
```

`SpotifyOAuthClient` gövdesi:

```python
    def _client(self) -> httpx.AsyncClient:
        return build_client(prefer_ipv4=self._prefer_ipv4, transport=self._transport)

    async def _post_token(self, data: dict[str, str], *, on_rejected: Exception) -> SpotifyTokens:
        response = await send_with_retry(
            self._client,
            lambda client: client.post(
                TOKEN_ENDPOINT,
                data=data,
                # Client credentials gövdede değil Basic auth başlığında:
                # Spotify'ın önerdiği biçim ve secret gövdede dolaşmaz.
                auth=(self._client_id, self._client_secret),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            ),
        )

        if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR:
            raise SpotifyUnavailable("Spotify şu anda yanıt vermiyor")
        if response.status_code != httpx.codes.OK:
            # Spotify'ın error_description'ı yanıta konmaz; kullanıcıya faydası yok ve
            # code parçası içerebilir (§7.3 token loglama yasağının ruhu).
            raise on_rejected

        payload = response.json()
        # Açık anotasyon: `or ""` ifadesi LiteralString'e daralıyor ve list[LiteralString]
        # invariant list[str] parametresine atanamıyor.
        scope: str = payload.get("scope") or ""
        return SpotifyTokens(
            access_token=payload["access_token"],
            expires_in=int(payload.get("expires_in", 3600)),
            refresh_token=payload.get("refresh_token"),
            scopes=scope.split(),
        )
```

- [ ] **Step 6: `client.py`'yi ortak yardımcıya geçir ve `get_json()` ekle**

`client.py`'de `_TIMEOUT` ve `_client` gövdesi değişir, `get_json` eklenir:

```python
from typing import Any

from app.services.spotify.http import build_client, send_with_retry
```

```python
    def _client(self) -> httpx.AsyncClient:
        return build_client(
            prefer_ipv4=self._prefer_ipv4,
            transport=self._transport,
            headers={"Authorization": f"Bearer {self._access_token}"},
        )

    async def get_current_user(self) -> SpotifyUser:
        response = await send_with_retry(
            self._client, lambda client: client.get(f"{API_BASE_URL}/v1/me")
        )
        if response.status_code != httpx.codes.OK:
            raise SpotifyUnavailable("Spotify kullanıcı bilgisi alınamadı")
        payload = response.json()
        return SpotifyUser(id=payload["id"], display_name=payload.get("display_name"))

    async def get_json(self, path: str, params: dict[str, str | int]) -> dict[str, Any]:
        """Yetkili GET; 429'da bir kez yeniden dener. 2xx dışı her şey SpotifyUnavailable."""
        response = await send_with_retry(
            self._client, lambda client: client.get(f"{API_BASE_URL}{path}", params=params)
        )
        if response.status_code != httpx.codes.OK:
            raise SpotifyUnavailable(f"Spotify {path} çağrısı {response.status_code} döndü")
        return response.json()
```

`probe()` metodu değişmeden kalır — capability probe'un 429'u yeniden denemesine gerek
yok, durum kodunu olduğu gibi kaydediyor.

**Dikkat:** `probe()` kendi `try/except httpx.HTTPError` bloğunu koruyor ve `_client()`
artık `build_client` döndürüyor; gövdesinde başka değişiklik yok.

- [ ] **Step 7: Tüm testleri çalıştır**

Run: `cd apps/api && uv run pytest -q; uv run ruff check .; uv run pyright`
Expected: 2A'nın tüm testleri hâlâ geçiyor (`test_spotify_oauth.py` 9, `test_spotify_capabilities.py` 5) + 5 yeni test; lint ve typecheck temiz

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/services/spotify apps/api/tests/test_spotify_http.py
git commit -m "refactor(api): Spotify 429 yeniden denemesini ortak yardımcıya taşı"
```

---

## Task 2: Nötr müzik modelleri ve `SpotifyMusicProvider`

**Files:**
- Create: `apps/api/app/services/music/__init__.py`, `models.py`, `protocols.py`
- Create: `apps/api/app/services/spotify/provider.py`
- Test: `apps/api/tests/test_spotify_provider.py`

**Interfaces:**
- Consumes: `SpotifyClient.get_json`
- Produces:
  - `app.services.music.models.TimeRange` (StrEnum: `short_term`, `medium_term`, `long_term`)
  - `ProviderArtist(provider_id: str, name: str, genres: list[str], popularity: int | None, image_url: str | None)`
  - `ProviderTrack(provider_id, name, artist_names: list[str], artist_provider_ids: list[str], album_name: str | None, isrc: str | None, duration_ms: int | None, popularity: int | None)`
  - `PlayEvent(track: ProviderTrack, played_at: datetime)`
  - `app.services.music.protocols.MusicProvider` Protocol'ü
  - `app.services.spotify.provider.SpotifyMusicProvider(access_token: str, *, prefer_ipv4: bool = False, transport: httpx.AsyncBaseTransport | None = None)`

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_spotify_provider.py`:

```python
"""Spotify yanıtlarının nötr modellere normalize edilmesi.

Öneri motoru Spotify şekillerini hiç görmemeli (TECH_STACK §15.23); bu sınırın
doğru çalıştığı burada sabitleniyor. ISRC özellikle test ediliyor: 2C'nin
MusicBrainz çağrı hacmini düşüren kimlik önceliği ona dayanıyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from app.services.music.models import TimeRange
from app.services.spotify.errors import SpotifyUnavailable
from app.services.spotify.provider import SpotifyMusicProvider

TRACK_JSON = {
    "id": "track-1",
    "name": "Motion Sickness",
    "artists": [{"id": "artist-1", "name": "Phoebe Bridgers"}],
    "album": {"name": "Stranger in the Alps"},
    "duration_ms": 240000,
    "popularity": 71,
    "external_ids": {"isrc": "USQX91702183"},
}

ARTIST_JSON = {
    "id": "artist-1",
    "name": "Phoebe Bridgers",
    "genres": ["indie folk", "slowcore"],
    "popularity": 74,
    "images": [
        {"url": "https://img/big.jpg", "height": 640, "width": 640},
        {"url": "https://img/small.jpg", "height": 160, "width": 160},
    ],
}


def make_provider(handler) -> SpotifyMusicProvider:
    return SpotifyMusicProvider("BQA-access", transport=httpx.MockTransport(handler))


async def test_top_tracks_are_normalized() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["time_range"] = request.url.params["time_range"]
        captured["limit"] = request.url.params["limit"]
        return httpx.Response(200, json={"items": [TRACK_JSON]})

    tracks = await make_provider(handler).get_top_tracks(TimeRange.short_term, limit=50)

    assert captured["path"] == "/v1/me/top/tracks"
    assert captured["time_range"] == "short_term"
    assert captured["limit"] == "50"
    assert len(tracks) == 1
    track = tracks[0]
    assert track.provider_id == "track-1"
    assert track.name == "Motion Sickness"
    assert track.artist_names == ["Phoebe Bridgers"]
    assert track.artist_provider_ids == ["artist-1"]
    assert track.album_name == "Stranger in the Alps"
    assert track.isrc == "USQX91702183"
    assert track.duration_ms == 240000
    assert track.popularity == 71


async def test_track_with_multiple_artists() -> None:
    payload = TRACK_JSON | {
        "artists": [
            {"id": "artist-1", "name": "Phoebe Bridgers"},
            {"id": "artist-2", "name": "Conor Oberst"},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [payload]})

    tracks = await make_provider(handler).get_top_tracks(TimeRange.medium_term, limit=50)

    assert tracks[0].artist_names == ["Phoebe Bridgers", "Conor Oberst"]
    assert tracks[0].artist_provider_ids == ["artist-1", "artist-2"]


async def test_track_missing_optional_fields() -> None:
    """Spotify album, ISRC ve popularity'yi her zaman vermiyor; çökmemeli."""
    payload = {"id": "track-2", "name": "İsimsiz", "artists": []}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [payload]})

    tracks = await make_provider(handler).get_top_tracks(TimeRange.long_term, limit=50)

    assert tracks[0].album_name is None
    assert tracks[0].isrc is None
    assert tracks[0].duration_ms is None
    assert tracks[0].popularity is None
    assert tracks[0].artist_names == []


async def test_top_artists_are_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/me/top/artists"
        return httpx.Response(200, json={"items": [ARTIST_JSON]})

    artists = await make_provider(handler).get_top_artists(TimeRange.medium_term, limit=50)

    assert artists[0].provider_id == "artist-1"
    assert artists[0].name == "Phoebe Bridgers"
    assert artists[0].genres == ["indie folk", "slowcore"]
    assert artists[0].popularity == 74
    # Liste avatarı için en küçük görsel seçiliyor; Spotify en büyükten sıralar.
    assert artists[0].image_url == "https://img/small.jpg"


async def test_artist_without_images() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [{"id": "a", "name": "X", "images": []}]})

    artists = await make_provider(handler).get_top_artists(TimeRange.short_term, limit=50)

    assert artists[0].image_url is None
    assert artists[0].genres == []


async def test_recently_played_is_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/me/player/recently-played"
        return httpx.Response(
            200,
            json={"items": [{"track": TRACK_JSON, "played_at": "2026-08-02T14:30:00.123Z"}]},
        )

    events = await make_provider(handler).get_recently_played(limit=50)

    assert len(events) == 1
    assert events[0].track.provider_id == "track-1"
    assert events[0].played_at == datetime(2026, 8, 2, 14, 30, 0, 123000, tzinfo=UTC)


async def test_recently_played_skips_items_without_track() -> None:
    """Spotify nadiren track'i null olan kayıt döndürebiliyor; atlanmalı, çökülmemeli."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [
                    {"track": None, "played_at": "2026-08-02T14:30:00Z"},
                    {"track": TRACK_JSON, "played_at": "2026-08-02T15:00:00Z"},
                ]
            },
        )

    events = await make_provider(handler).get_recently_played(limit=50)

    assert len(events) == 1


async def test_empty_items_returns_empty_list() -> None:
    """Yeni Spotify hesabında top listeler boş gelir; hata değil."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": []})

    assert await make_provider(handler).get_top_tracks(TimeRange.short_term, limit=50) == []


async def test_error_status_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_provider(handler).get_top_artists(TimeRange.short_term, limit=50)


async def test_retries_once_on_rate_limit() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"items": [ARTIST_JSON]})

    artists = await make_provider(handler).get_top_artists(TimeRange.short_term, limit=50)

    assert len(artists) == 1
    assert len(calls) == 2
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_provider.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.music'`

- [ ] **Step 3: Nötr modelleri yaz**

`apps/api/app/services/music/__init__.py`: boş dosya.

`apps/api/app/services/music/models.py`:

```python
"""Sağlayıcıdan bağımsız müzik modelleri.

Spotify, ileride Apple Music ve öneri motoru bu tiplerle konuşur; sağlayıcıya özgü
yanıt şekilleri bu sınırın ötesine geçmez (docs/TECH_STACK.md §5.4, §15.23).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class TimeRange(StrEnum):
    """Spotify'ın top items zaman aralıkları; nötr isim olarak da bunlar kullanılıyor."""

    short_term = "short_term"
    medium_term = "medium_term"
    long_term = "long_term"


@dataclass(frozen=True)
class ProviderArtist:
    provider_id: str
    name: str
    genres: list[str] = field(default_factory=list)
    popularity: int | None = None
    image_url: str | None = None


@dataclass(frozen=True)
class ProviderTrack:
    provider_id: str
    name: str
    artist_names: list[str] = field(default_factory=list)
    artist_provider_ids: list[str] = field(default_factory=list)
    album_name: str | None = None
    # 2C'nin kimlik eşleştirmesi buna dayanıyor: ISRC varsa MusicBrainz'e hiç
    # gitmeden eşleşme yapılabiliyor (docs/DESIGN_NOTES.md §2.2).
    isrc: str | None = None
    duration_ms: int | None = None
    popularity: int | None = None


@dataclass(frozen=True)
class PlayEvent:
    track: ProviderTrack
    played_at: datetime
```

`apps/api/app/services/music/protocols.py`:

```python
"""Streaming sağlayıcı arayüzü.

`TECH_STACK §7.4` bu metotları `user_id` alacak şekilde gösteriyor; burada access
token ile kurulan bir nesne tercih edildi, çünkü aksi halde provider token deposuna
bağımlı olurdu. Kullanıcıyı token'a çeviren tek yer
`app/services/spotify/tokens.py`.
"""

from __future__ import annotations

from typing import Protocol

from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange


class MusicProvider(Protocol):
    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]: ...

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]: ...

    async def get_recently_played(self, limit: int) -> list[PlayEvent]: ...
```

- [ ] **Step 4: `SpotifyMusicProvider`'ı yaz**

`apps/api/app/services/spotify/provider.py`:

```python
"""Spotify yanıtlarını nötr müzik modellerine çeviren adaptör.

Yalnızca izin verilen endpoint'leri kullanır: top items ve recently played. Audio
Features, Audio Analysis, Recommendations ve Related Artists'a dokunulmaz
(docs/TECH_STACK.md §15.21).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange
from app.services.spotify.client import SpotifyClient


class SpotifyMusicProvider:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = SpotifyClient(access_token, prefer_ipv4=prefer_ipv4, transport=transport)

    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]:
        payload = await self._client.get_json(
            "/v1/me/top/tracks", {"time_range": time_range.value, "limit": limit}
        )
        return [_to_track(item) for item in payload.get("items") or []]

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]:
        payload = await self._client.get_json(
            "/v1/me/top/artists", {"time_range": time_range.value, "limit": limit}
        )
        return [_to_artist(item) for item in payload.get("items") or []]

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        payload = await self._client.get_json(
            "/v1/me/player/recently-played", {"limit": limit}
        )
        events: list[PlayEvent] = []
        for item in payload.get("items") or []:
            track = item.get("track")
            # Spotify nadiren track'i null olan kayıt döndürüyor (kaldırılmış parçalar);
            # tüm senkronu düşürmektense o kaydı atla.
            if not track:
                continue
            events.append(
                PlayEvent(track=_to_track(track), played_at=_parse_played_at(item["played_at"]))
            )
        return events


def _to_track(item: dict[str, Any]) -> ProviderTrack:
    artists = item.get("artists") or []
    album = item.get("album") or {}
    external_ids = item.get("external_ids") or {}
    return ProviderTrack(
        provider_id=item["id"],
        name=item["name"],
        artist_names=[a["name"] for a in artists],
        artist_provider_ids=[a["id"] for a in artists],
        album_name=album.get("name"),
        isrc=external_ids.get("isrc"),
        duration_ms=item.get("duration_ms"),
        popularity=item.get("popularity"),
    )


def _to_artist(item: dict[str, Any]) -> ProviderArtist:
    images = item.get("images") or []
    return ProviderArtist(
        provider_id=item["id"],
        name=item["name"],
        genres=item.get("genres") or [],
        popularity=item.get("popularity"),
        # Spotify görselleri en büyükten sıralıyor; listede avatar olarak
        # gösterileceği için en küçüğü alınıyor.
        image_url=images[-1]["url"] if images else None,
    )


def _parse_played_at(raw: str) -> datetime:
    # Spotify 'Z' son ekiyle ISO 8601 döndürüyor; fromisoformat Python 3.11'den beri
    # bunu doğrudan çözüyor.
    return datetime.fromisoformat(raw)
```

- [ ] **Step 5: Testin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_provider.py -q`
Expected: PASS (10 test)

- [ ] **Step 6: Protocol uyumunu doğrula**

`apps/api/tests/test_spotify_provider.py`'nin sonuna ekle:

```python
def test_provider_satisfies_protocol() -> None:
    """Yapısal uyum: sync.py yalnızca MusicProvider'ı görüyor, somut sınıfı değil."""
    from app.services.music.protocols import MusicProvider

    provider: MusicProvider = SpotifyMusicProvider("token")
    assert provider is not None
```

Run: `cd apps/api && uv run pytest tests/test_spotify_provider.py -q; uv run ruff check .; uv run pyright`
Expected: 11 test geçer; pyright uyumsuzluk bulursa Protocol imzası ile provider imzası ayrışmış demektir

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/music apps/api/app/services/spotify/provider.py apps/api/tests/test_spotify_provider.py
git commit -m "feat(api): nötr müzik modelleri ve SpotifyMusicProvider"
```

---

## Task 3: `listening_snapshots` tabloları ve migration

**Files:**
- Create: `apps/api/app/models/listening.py`
- Create: `apps/api/migrations/versions/0003_faz2b_listening_snapshots.py`
- Modify: `apps/api/app/models/__init__.py`

**Interfaces:**
- Produces: `app.models.ListeningSnapshot`, `app.models.ListeningSnapshotItem`

- [ ] **Step 1: ORM modellerini yaz**

`apps/api/app/models/listening.py`:

```python
"""Dinleme anlık görüntüsü ORM modelleri.

Kullanıcı başına sağlayıcı/tip/aralık kombinasyonu için **tek satır** tutulur; her
senkron mevcut satırı değiştirir. Snapshot geçmişi saklanmıyor çünkü skorlama modeli
onu kullanmıyor: docs/DESIGN_NOTES.md §1.4'teki recency karşılaştırması yakın dönemi
short_term, all-time'ı long_term ile yapıyor.

CHECK'ler kodda değil şemada: "recently_played'in zaman aralığı olmaz, top listelerin
olmak zorundadır" veritabanının uygulayabileceği bir kural.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ListeningSnapshot(Base):
    __tablename__ = "listening_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    snapshot_type: Mapped[str] = mapped_column(String(20), nullable=False)
    time_range: Mapped[str | None] = mapped_column(String(20), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    items: Mapped[list[ListeningSnapshotItem]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
        order_by="ListeningSnapshotItem.rank",
        # Async session'da lazy load implicit IO hatası veriyor; snapshot ve öğeleri
        # zaten her zaman birlikte okunuyor (models/generation.py ile aynı gerekçe).
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        CheckConstraint(
            "snapshot_type IN ('top_tracks', 'top_artists', 'recently_played')",
            name="snapshot_type_valid",
        ),
        CheckConstraint(
            "time_range IS NULL OR time_range IN ('short_term', 'medium_term', 'long_term')",
            name="time_range_valid",
        ),
        CheckConstraint(
            "(snapshot_type = 'recently_played') = (time_range IS NULL)",
            name="time_range_matches_type",
        ),
        UniqueConstraint(
            "user_id", "provider", "snapshot_type", "time_range",
            name="uq_listening_snapshots_user_type_range",
        ),
        # PostgreSQL'de NULL'lar unique constraint'te eşit sayılmadığı için yukarıdaki
        # kısıt recently_played satırlarını tekilleştirmiyor; partial index onu kapatır.
        Index(
            "uq_listening_snapshots_user_recent",
            "user_id",
            "provider",
            "snapshot_type",
            unique=True,
            postgresql_where=text("time_range IS NULL"),
        ),
    )


class ListeningSnapshotItem(Base):
    __tablename__ = "listening_snapshot_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("listening_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_track_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_artist_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Rank'ten türeyen taban ağırlık. Zaman sönümü burada uygulanmıyor: hesaplandığı
    # ana çakılı kalırdı, Faz 4 skorlama anında played_at'ten hesaplar.
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    played_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    snapshot: Mapped[ListeningSnapshot] = relationship(back_populates="items")

    __table_args__ = (
        UniqueConstraint("snapshot_id", "rank", name="uq_snapshot_rank"),
        CheckConstraint(
            "provider_track_id IS NOT NULL OR provider_artist_id IS NOT NULL",
            name="has_provider_id",
        ),
    )
```

- [ ] **Step 2: `models/__init__.py`'yi güncelle**

```python
from app.models.generation import (
    GeneratedPlaylist,
    GeneratedPlaylistItem,
    GenerationRequest,
)
from app.models.listening import ListeningSnapshot, ListeningSnapshotItem
from app.models.streaming import StreamingConnection
from app.models.user import User

__all__ = [
    "GeneratedPlaylist",
    "GeneratedPlaylistItem",
    "GenerationRequest",
    "ListeningSnapshot",
    "ListeningSnapshotItem",
    "StreamingConnection",
    "User",
]
```

- [ ] **Step 3: Migration üret**

Run: `cd apps/api && uv run alembic revision --autogenerate -m "faz2b listening snapshots"`

Üretilen dosyayı `migrations/versions/0003_faz2b_listening_snapshots.py` olarak yeniden
adlandır; `revision: str = '0003'`, `down_revision: str | None = '0002'` yap.

- [ ] **Step 4: Migration'ın partial index'i içerdiğini doğrula**

Dosyada şu satır bulunmalı — autogenerate `postgresql_where`'i bazen atlıyor, yoksa
elle ekle:

```python
    op.create_index('uq_listening_snapshots_user_recent', 'listening_snapshots', ['user_id', 'provider', 'snapshot_type'], unique=True, postgresql_where=sa.text('time_range IS NULL'))
```

`downgrade()` içinde karşılığı olmalı:

```python
    op.drop_index('uq_listening_snapshots_user_recent', table_name='listening_snapshots', postgresql_where=sa.text('time_range IS NULL'))
```

- [ ] **Step 5: Migration'ı uygula ve şemayla eşleştiğini doğrula**

Run: `pnpm api:migrate && pnpm api:migrate:check`
Expected: "No new upgrade operations detected."

- [ ] **Step 6: CHECK'lerin gerçekten uygulandığını doğrula**

Run:

```bash
cd apps/api && uv run python -c "
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.core.config import get_settings
s = get_settings()
async def main():
    e = create_async_engine(s.database_url)
    async with e.connect() as c:
        r = await c.execute(text(\"select conname from pg_constraint where conrelid = 'listening_snapshots'::regclass order by conname\"))
        print([x[0] for x in r])
        r = await c.execute(text(\"select indexname from pg_indexes where tablename = 'listening_snapshots' order by indexname\"))
        print([x[0] for x in r])
    await e.dispose()
asyncio.run(main())
"
```

Expected: constraint listesinde `ck_listening_snapshots_time_range_matches_type` ve
index listesinde `uq_listening_snapshots_user_recent` görünüyor

- [ ] **Step 7: Lint, typecheck, commit**

Run: `cd apps/api && uv run ruff check .; uv run pyright`

```bash
git add apps/api/app/models apps/api/migrations/versions/0003_faz2b_listening_snapshots.py
git commit -m "feat(api): listening_snapshots ve listening_snapshot_items tabloları"
```

---

## Task 4: Snapshot repository'si

**Files:**
- Create: `apps/api/app/schemas/listening.py`
- Modify: `apps/api/app/repositories/protocols.py`, `memory.py`, `sql.py`
- Test: `apps/api/tests/test_repositories.py` (genişletme)

**Interfaces:**
- Consumes: `app.models.ListeningSnapshot`, `app.services.music.models.TimeRange`
- Produces:
  - `app.schemas.listening.SnapshotType` (StrEnum: `top_tracks`, `top_artists`, `recently_played`)
  - `SnapshotItem(rank: int, provider_track_id: str | None, provider_artist_id: str | None, weight: float, played_at: datetime | None, item_metadata: dict[str, Any])`
  - `Snapshot(snapshot_type: SnapshotType, time_range: TimeRange | None, captured_at: datetime, items: list[SnapshotItem])`
  - `app.repositories.protocols.ListeningSnapshotRepository` — `replace`, `get`, `last_captured_at`
  - `InMemoryListeningSnapshotRepository`, `SqlListeningSnapshotRepository`
  - `InMemoryUserRepository.bind_snapshots(repo)`

- [ ] **Step 1: Sınır tiplerini yaz**

`apps/api/app/schemas/listening.py`:

```python
"""Dinleme verisi modelleri.

`Snapshot` ve `SnapshotItem` repository sınırındaki tipler: ORM nesnesi bu katmanın
dışına çıkmaz. API request/response modelleri de burada.

`item_metadata` adı bilinçli: `metadata` Pydantic'te sorun çıkarmasa da SQLAlchemy
`Base.metadata` ile karışıyor ve iki katman arasında gidip gelen bir alan için
okunabilirliği düşürüyor.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.services.music.models import TimeRange


class SnapshotType(StrEnum):
    top_tracks = "top_tracks"
    top_artists = "top_artists"
    recently_played = "recently_played"


class SnapshotItem(BaseModel):
    rank: int
    provider_track_id: str | None = None
    provider_artist_id: str | None = None
    weight: float
    played_at: datetime | None = None
    item_metadata: dict[str, Any] = Field(default_factory=dict)


class Snapshot(BaseModel):
    snapshot_type: SnapshotType
    time_range: TimeRange | None = None
    captured_at: datetime
    items: list[SnapshotItem] = Field(default_factory=list)
```

- [ ] **Step 2: Protocol'ü ekle**

`apps/api/app/repositories/protocols.py`'nin sonuna (import'lara
`from app.schemas.listening import Snapshot, SnapshotType` ve
`from app.services.music.models import TimeRange` ekleyerek):

```python
class ListeningSnapshotRepository(Protocol):
    async def replace(self, user_id: str, provider: str, snapshots: list[Snapshot]) -> None:
        """Verilen snapshot'ları yazar; aynı (tip, aralık) anahtarındaki eskileri siler.

        Tek transaction: yarım yazılmış bir profil, hiç yazılmamış olmaktan kötüdür.
        """
        ...

    async def get(
        self,
        user_id: str,
        provider: str,
        snapshot_type: SnapshotType,
        time_range: TimeRange | None,
    ) -> Snapshot | None: ...

    async def last_captured_at(self, user_id: str, provider: str) -> datetime | None:
        """Kullanıcının tüm snapshot'larındaki en büyük captured_at. Kayıt yoksa None."""
        ...
```

- [ ] **Step 3: Failing test yaz**

`apps/api/tests/test_repositories.py`'ye, bağlantı deposu bölümünün ardına ekle:

```python
# --- Snapshot deposu -------------------------------------------------------------


def make_snapshot(
    snapshot_type: SnapshotType = SnapshotType.top_artists,
    time_range: TimeRange | None = TimeRange.medium_term,
    names: tuple[str, ...] = ("Phoebe Bridgers", "Big Thief"),
    captured_at: datetime | None = None,
) -> Snapshot:
    return Snapshot(
        snapshot_type=snapshot_type,
        time_range=time_range,
        captured_at=captured_at or datetime(2026, 8, 2, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=f"artist-{i + 1}",
                weight=1.0 - i / len(names),
                item_metadata={"name": name},
            )
            for i, name in enumerate(names)
        ],
    )


@pytest.fixture
def snapshots(repos) -> InMemoryListeningSnapshotRepository:
    users, _ = repos
    store = InMemoryListeningSnapshotRepository()
    users.bind_snapshots(store)
    return store


async def test_replace_then_get(snapshots) -> None:
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    fetched = await snapshots.get(
        USER_A, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert fetched is not None
    assert [i.item_metadata["name"] for i in fetched.items] == ["Phoebe Bridgers", "Big Thief"]


async def test_replace_overwrites_same_key(snapshots) -> None:
    """İkinci senkron aynı anahtarı değiştirir, yenisini eklemez."""
    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Eski",))])
    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Yeni",))])

    fetched = await snapshots.get(
        USER_A, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert fetched is not None
    assert [i.item_metadata["name"] for i in fetched.items] == ["Yeni"]


async def test_different_time_ranges_coexist(snapshots) -> None:
    await snapshots.replace(
        USER_A,
        "spotify",
        [
            make_snapshot(time_range=TimeRange.short_term, names=("Kısa",)),
            make_snapshot(time_range=TimeRange.long_term, names=("Uzun",)),
        ],
    )

    short = await snapshots.get(USER_A, "spotify", SnapshotType.top_artists, TimeRange.short_term)
    long = await snapshots.get(USER_A, "spotify", SnapshotType.top_artists, TimeRange.long_term)
    assert short is not None and long is not None
    assert short.items[0].item_metadata["name"] == "Kısa"
    assert long.items[0].item_metadata["name"] == "Uzun"


async def test_recently_played_has_null_time_range(snapshots) -> None:
    await snapshots.replace(
        USER_A,
        "spotify",
        [make_snapshot(snapshot_type=SnapshotType.recently_played, time_range=None)],
    )

    fetched = await snapshots.get(USER_A, "spotify", SnapshotType.recently_played, None)
    assert fetched is not None
    assert fetched.time_range is None


async def test_snapshot_get_is_scoped_to_user(snapshots) -> None:
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    assert (
        await snapshots.get(USER_B, "spotify", SnapshotType.top_artists, TimeRange.medium_term)
        is None
    )


async def test_last_captured_at_returns_newest(snapshots) -> None:
    await snapshots.replace(
        USER_A,
        "spotify",
        [
            make_snapshot(
                time_range=TimeRange.short_term, captured_at=datetime(2026, 8, 1, tzinfo=UTC)
            ),
            make_snapshot(
                time_range=TimeRange.long_term, captured_at=datetime(2026, 8, 2, tzinfo=UTC)
            ),
        ],
    )

    assert await snapshots.last_captured_at(USER_A, "spotify") == datetime(2026, 8, 2, tzinfo=UTC)


async def test_last_captured_at_without_data(snapshots) -> None:
    assert await snapshots.last_captured_at(USER_A, "spotify") is None


async def test_delete_user_removes_snapshots(repos, snapshots) -> None:
    users, _ = repos
    await users.ensure_user(USER_A, "a@example.com")
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    await users.delete_user(USER_A)

    assert await snapshots.last_captured_at(USER_A, "spotify") is None
```

Dosya başındaki import'lara ekle:

```python
from app.models import ListeningSnapshot, StreamingConnection, User
from app.repositories.memory import (
    InMemoryGenerationRepository,
    InMemoryListeningSnapshotRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryUserRepository,
)
from app.repositories.sql import (
    SqlGenerationRepository,
    SqlListeningSnapshotRepository,
    SqlStreamingConnectionRepository,
    SqlUserRepository,
)
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.music.models import TimeRange
```

- [ ] **Step 4: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -q`
Expected: FAIL — `ImportError: cannot import name 'InMemoryListeningSnapshotRepository'`

- [ ] **Step 5: Bellek içi implementasyonu yaz**

`apps/api/app/repositories/memory.py`'ye ekle (import'lara
`from app.schemas.listening import Snapshot, SnapshotType` ve
`from app.services.music.models import TimeRange`):

```python
class InMemoryListeningSnapshotRepository:
    def __init__(self) -> None:
        # (user_id, provider, snapshot_type, time_range) → snapshot
        self._store: dict[tuple[str, str, str, str | None], Snapshot] = {}

    async def replace(self, user_id: str, provider: str, snapshots: list[Snapshot]) -> None:
        for snapshot in snapshots:
            key = (
                user_id,
                provider,
                snapshot.snapshot_type.value,
                snapshot.time_range.value if snapshot.time_range else None,
            )
            self._store[key] = snapshot

    async def get(
        self,
        user_id: str,
        provider: str,
        snapshot_type: SnapshotType,
        time_range: TimeRange | None,
    ) -> Snapshot | None:
        key = (user_id, provider, snapshot_type.value, time_range.value if time_range else None)
        return self._store.get(key)

    async def last_captured_at(self, user_id: str, provider: str) -> datetime | None:
        stamps = [
            s.captured_at for k, s in self._store.items() if k[0] == user_id and k[1] == provider
        ]
        return max(stamps) if stamps else None

    def drop_user(self, user_id: str) -> None:
        for key in [k for k in self._store if k[0] == user_id]:
            del self._store[key]
```

`InMemoryUserRepository.__init__`'e `self._snapshots: InMemoryListeningSnapshotRepository | None = None`,
ardından:

```python
    def bind_snapshots(self, snapshots: InMemoryListeningSnapshotRepository) -> None:
        """Silme sırasında veritabanı cascade'ini taklit edebilmek için bağlanır."""
        self._snapshots = snapshots
```

ve `delete_user` gövdesine `_connections` bloğunun ardına:

```python
        if self._snapshots is not None:
            self._snapshots.drop_user(user_id)
```

- [ ] **Step 6: SQL implementasyonunu yaz**

`apps/api/app/repositories/sql.py`'ye ekle (import'lara `ListeningSnapshot`,
`ListeningSnapshotItem`, `Snapshot`, `SnapshotItem`, `SnapshotType`, `TimeRange`):

```python
def _to_snapshot_schema(row: ListeningSnapshot) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType(row.snapshot_type),
        time_range=TimeRange(row.time_range) if row.time_range else None,
        captured_at=row.captured_at,
        items=[
            SnapshotItem(
                rank=item.rank,
                provider_track_id=item.provider_track_id,
                provider_artist_id=item.provider_artist_id,
                weight=item.weight,
                played_at=item.played_at,
                item_metadata=item.metadata_json,
            )
            for item in row.items
        ],
    )


class SqlListeningSnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def replace(self, user_id: str, provider: str, snapshots: list[Snapshot]) -> None:
        # Sil-sonra-ekle: on_conflict_do_update öğeleri de eşleştirmek zorunda kalırdı,
        # oysa snapshot'ın öğe listesi bütünüyle değişiyor. Tek transaction'da.
        for snapshot in snapshots:
            time_range = snapshot.time_range.value if snapshot.time_range else None
            await self.session.execute(
                delete(ListeningSnapshot).where(
                    ListeningSnapshot.user_id == _to_uuid(user_id),
                    ListeningSnapshot.provider == provider,
                    ListeningSnapshot.snapshot_type == snapshot.snapshot_type.value,
                    ListeningSnapshot.time_range.is_(None)
                    if time_range is None
                    else ListeningSnapshot.time_range == time_range,
                )
            )
            self.session.add(
                ListeningSnapshot(
                    user_id=_to_uuid(user_id),
                    provider=provider,
                    snapshot_type=snapshot.snapshot_type.value,
                    time_range=time_range,
                    captured_at=snapshot.captured_at.astimezone(UTC),
                    items=[
                        ListeningSnapshotItem(
                            rank=item.rank,
                            provider_track_id=item.provider_track_id,
                            provider_artist_id=item.provider_artist_id,
                            weight=item.weight,
                            played_at=item.played_at,
                            metadata_json=item.item_metadata,
                        )
                        for item in snapshot.items
                    ],
                )
            )
        await self.session.commit()

    async def get(
        self,
        user_id: str,
        provider: str,
        snapshot_type: SnapshotType,
        time_range: TimeRange | None,
    ) -> Snapshot | None:
        result = await self.session.execute(
            select(ListeningSnapshot).where(
                ListeningSnapshot.user_id == _to_uuid(user_id),
                ListeningSnapshot.provider == provider,
                ListeningSnapshot.snapshot_type == snapshot_type.value,
                ListeningSnapshot.time_range.is_(None)
                if time_range is None
                else ListeningSnapshot.time_range == time_range.value,
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_snapshot_schema(row)

    async def last_captured_at(self, user_id: str, provider: str) -> datetime | None:
        result = await self.session.execute(
            select(func.max(ListeningSnapshot.captured_at)).where(
                ListeningSnapshot.user_id == _to_uuid(user_id),
                ListeningSnapshot.provider == provider,
            )
        )
        return result.scalar_one_or_none()
```

- [ ] **Step 7: Bellek içi testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -q`
Expected: PASS — 8 yeni bellek içi test dahil

- [ ] **Step 8: SQL testlerini ekle**

`apps/api/tests/test_repositories.py`'nin sonuna:

```python
@pytest.fixture
async def sql_snapshots(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlListeningSnapshotRepository]]:
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
        yield SqlUserRepository(session), SqlListeningSnapshotRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_replace_then_get(sql_snapshots) -> None:
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)

    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    fetched = await snapshots.get(
        USER_A, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert fetched is not None
    assert [i.item_metadata["name"] for i in fetched.items] == ["Phoebe Bridgers", "Big Thief"]
    assert fetched.items[0].weight == 1.0


@requires_db
async def test_sql_replace_keeps_single_row(sql_snapshots) -> None:
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)

    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Eski",))])
    await snapshots.replace(USER_A, "spotify", [make_snapshot(names=("Yeni",))])

    result = await snapshots.session.execute(select(ListeningSnapshot))
    rows = result.scalars().all()
    assert len(rows) == 1


@requires_db
async def test_sql_recently_played_stays_unique(sql_snapshots) -> None:
    """Partial unique index olmadan NULL time_range satırları birikirdi."""
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)
    recent = make_snapshot(snapshot_type=SnapshotType.recently_played, time_range=None)

    await snapshots.replace(USER_A, "spotify", [recent])
    await snapshots.replace(USER_A, "spotify", [recent])

    result = await snapshots.session.execute(select(ListeningSnapshot))
    assert len(result.scalars().all()) == 1


@requires_db
async def test_sql_rejects_time_range_type_mismatch(sql_snapshots) -> None:
    """Şemadaki CHECK: recently_played'in aralığı olmaz, top listelerin olmak zorunda."""
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)
    bozuk = make_snapshot(
        snapshot_type=SnapshotType.recently_played, time_range=TimeRange.short_term
    )

    with pytest.raises(IntegrityError):
        await snapshots.replace(USER_A, "spotify", [bozuk])


@requires_db
async def test_sql_delete_user_cascades_to_snapshots(sql_snapshots) -> None:
    users, snapshots = sql_snapshots
    await users.ensure_user(USER_A, None)
    await snapshots.replace(USER_A, "spotify", [make_snapshot()])

    await users.delete_user(USER_A)

    assert await snapshots.last_captured_at(USER_A, "spotify") is None
```

- [ ] **Step 9: SQL testlerini çalıştır**

Run (PowerShell):

```powershell
Set-Location apps\api
$env:TEST_DATABASE_URL = (Select-String -Path .env -Pattern '^DATABASE_URL=(.*)$').Matches.Groups[1].Value
uv run pytest tests/test_repositories.py -q
```

Expected: SQL testleri atlanmıyor ve hepsi geçiyor

- [ ] **Step 10: Lint, typecheck, commit**

Run: `cd apps/api && uv run ruff check .; uv run pyright`

```bash
git add apps/api/app/schemas/listening.py apps/api/app/repositories apps/api/tests/test_repositories.py
git commit -m "feat(api): dinleme snapshot repository'si"
```

---

## Task 5: Senkron servisi

**Files:**
- Create: `apps/api/app/services/listening/__init__.py`, `errors.py`, `sync.py`
- Test: `apps/api/tests/test_listening_sync.py`

**Interfaces:**
- Consumes: `MusicProvider`, `ListeningSnapshotRepository`, `Snapshot`, `SnapshotItem`, `SnapshotType`, `TimeRange`
- Produces:
  - `app.services.listening.errors.ListeningSyncFailed`
  - `app.services.listening.sync.SnapshotResult(snapshot_type: SnapshotType, time_range: TimeRange | None, item_count: int, ok: bool)`
  - `SyncOutcome(synced: bool, skipped: bool, last_synced_at: datetime | None, results: list[SnapshotResult])`
  - `ListeningSync(provider: MusicProvider, snapshots: ListeningSnapshotRepository, provider_name: str = "spotify")` — `run(user_id: str, *, force: bool = False, now: datetime | None = None) -> SyncOutcome`
  - `FRESHNESS_WINDOW: timedelta` (1 saat), `ITEM_LIMIT: int` (50)

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_listening_sync.py`:

```python
"""Dinleme senkronu.

Servis yalnızca MusicProvider'ı görüyor; testler sahte bir provider veriyor ve hiç
Spotify'a çıkmıyor. Kısmi hata davranışı ayrıca test ediliyor: MVP §8.10 sağlayıcı
sorununun akışı tamamen düşürmemesini istiyor.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.repositories.memory import InMemoryListeningSnapshotRepository
from app.schemas.listening import SnapshotType
from app.services.listening.errors import ListeningSyncFailed
from app.services.listening.sync import ListeningSync
from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange

USER = str(uuid.uuid4())
NOW = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)


def track(n: int) -> ProviderTrack:
    return ProviderTrack(
        provider_id=f"track-{n}",
        name=f"Şarkı {n}",
        artist_names=["Phoebe Bridgers"],
        artist_provider_ids=["artist-1"],
        album_name="Albüm",
        isrc=f"USQX9170218{n}",
        duration_ms=200000,
        popularity=60,
    )


def artist(n: int) -> ProviderArtist:
    return ProviderArtist(
        provider_id=f"artist-{n}",
        name=f"Sanatçı {n}",
        genres=["indie folk"],
        popularity=70,
        image_url="https://img/small.jpg",
    )


class FakeProvider:
    """Çağrı sayılarını ölçer ve istenen çağrılarda hata fırlatır."""

    def __init__(
        self,
        track_count: int = 3,
        artist_count: int = 2,
        play_count: int = 4,
        fail_on: set[str] | None = None,
    ) -> None:
        self.track_count = track_count
        self.artist_count = artist_count
        self.play_count = play_count
        self.fail_on = fail_on or set()
        self.calls: list[str] = []

    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]:
        key = f"top_tracks:{time_range.value}"
        self.calls.append(key)
        if key in self.fail_on:
            raise RuntimeError("provider hatası")
        return [track(i + 1) for i in range(self.track_count)]

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]:
        key = f"top_artists:{time_range.value}"
        self.calls.append(key)
        if key in self.fail_on:
            raise RuntimeError("provider hatası")
        return [artist(i + 1) for i in range(self.artist_count)]

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        key = "recently_played"
        self.calls.append(key)
        if key in self.fail_on:
            raise RuntimeError("provider hatası")
        return [
            PlayEvent(track=track(i + 1), played_at=NOW - timedelta(hours=i + 1))
            for i in range(self.play_count)
        ]


@pytest.fixture
def snapshots() -> InMemoryListeningSnapshotRepository:
    return InMemoryListeningSnapshotRepository()


async def test_writes_seven_snapshots(snapshots) -> None:
    provider = FakeProvider()

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert outcome.synced is True
    assert outcome.skipped is False
    assert len(outcome.results) == 7
    assert all(r.ok for r in outcome.results)
    assert len(provider.calls) == 7
    # Üç zaman aralığı × iki tip + recently_played
    assert sorted(provider.calls) == sorted(
        [
            "top_tracks:short_term",
            "top_tracks:medium_term",
            "top_tracks:long_term",
            "top_artists:short_term",
            "top_artists:medium_term",
            "top_artists:long_term",
            "recently_played",
        ]
    )


async def test_track_snapshot_content(snapshots) -> None:
    await ListeningSync(FakeProvider(), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(
        USER, "spotify", SnapshotType.top_tracks, TimeRange.medium_term
    )
    assert snapshot is not None
    assert snapshot.captured_at == NOW
    assert [i.rank for i in snapshot.items] == [1, 2, 3]
    assert snapshot.items[0].provider_track_id == "track-1"
    assert snapshot.items[0].provider_artist_id is None
    assert snapshot.items[0].item_metadata["isrc"] == "USQX91702181"
    assert snapshot.items[0].item_metadata["name"] == "Şarkı 1"
    assert snapshot.items[0].item_metadata["artist_names"] == ["Phoebe Bridgers"]


async def test_weight_is_rank_derived(snapshots) -> None:
    """1 − (rank−1)/n: ilk sıra 1.0, son sıra 1/n; hiçbiri tam 0 olmaz."""
    await ListeningSync(FakeProvider(track_count=4), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(USER, "spotify", SnapshotType.top_tracks, TimeRange.short_term)
    assert snapshot is not None
    assert [round(i.weight, 3) for i in snapshot.items] == [1.0, 0.75, 0.5, 0.25]


async def test_recently_played_stores_played_at_and_weight_one(snapshots) -> None:
    await ListeningSync(FakeProvider(), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(USER, "spotify", SnapshotType.recently_played, None)
    assert snapshot is not None
    assert all(i.weight == 1.0 for i in snapshot.items)
    assert snapshot.items[0].played_at == NOW - timedelta(hours=1)


async def test_artist_snapshot_stores_image_and_genres(snapshots) -> None:
    await ListeningSync(FakeProvider(), snapshots).run(USER, now=NOW)

    snapshot = await snapshots.get(
        USER, "spotify", SnapshotType.top_artists, TimeRange.medium_term
    )
    assert snapshot is not None
    assert snapshot.items[0].provider_artist_id == "artist-1"
    assert snapshot.items[0].item_metadata["image_url"] == "https://img/small.jpg"
    assert snapshot.items[0].item_metadata["genres"] == ["indie folk"]


async def test_freshness_guard_skips(snapshots) -> None:
    provider = FakeProvider()
    await ListeningSync(provider, snapshots).run(USER, now=NOW)
    provider.calls.clear()

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW + timedelta(minutes=30))

    assert outcome.skipped is True
    assert outcome.synced is False
    assert outcome.last_synced_at == NOW
    assert provider.calls == []


async def test_force_bypasses_freshness_guard(snapshots) -> None:
    provider = FakeProvider()
    await ListeningSync(provider, snapshots).run(USER, now=NOW)
    provider.calls.clear()

    outcome = await ListeningSync(provider, snapshots).run(
        USER, force=True, now=NOW + timedelta(minutes=30)
    )

    assert outcome.synced is True
    assert len(provider.calls) == 7


async def test_guard_expires_after_window(snapshots) -> None:
    provider = FakeProvider()
    await ListeningSync(provider, snapshots).run(USER, now=NOW)
    provider.calls.clear()

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW + timedelta(hours=2))

    assert outcome.synced is True
    assert len(provider.calls) == 7


async def test_partial_failure_keeps_successes(snapshots) -> None:
    provider = FakeProvider(fail_on={"top_tracks:long_term", "recently_played"})

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert outcome.synced is True
    failed = [r for r in outcome.results if not r.ok]
    assert len(failed) == 2
    assert await snapshots.get(
        USER, "spotify", SnapshotType.top_tracks, TimeRange.short_term
    ) is not None
    assert await snapshots.get(USER, "spotify", SnapshotType.recently_played, None) is None


async def test_all_failures_raise(snapshots) -> None:
    all_keys = {
        "top_tracks:short_term",
        "top_tracks:medium_term",
        "top_tracks:long_term",
        "top_artists:short_term",
        "top_artists:medium_term",
        "top_artists:long_term",
        "recently_played",
    }
    provider = FakeProvider(fail_on=all_keys)

    with pytest.raises(ListeningSyncFailed):
        await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert await snapshots.last_captured_at(USER, "spotify") is None


async def test_empty_data_is_not_an_error(snapshots) -> None:
    """Yeni Spotify hesabında top listeler boş gelir."""
    provider = FakeProvider(track_count=0, artist_count=0, play_count=0)

    outcome = await ListeningSync(provider, snapshots).run(USER, now=NOW)

    assert outcome.synced is True
    assert all(r.item_count == 0 for r in outcome.results)
    snapshot = await snapshots.get(USER, "spotify", SnapshotType.top_tracks, TimeRange.short_term)
    assert snapshot is not None
    assert snapshot.items == []
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_listening_sync.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.listening'`

- [ ] **Step 3: Hata tipini yaz**

`apps/api/app/services/listening/__init__.py`: boş dosya.

`apps/api/app/services/listening/errors.py`:

```python
"""Dinleme senkronu hataları."""

from __future__ import annotations


class ListeningSyncFailed(RuntimeError):
    """Yedi çağrının hiçbiri başarılı olmadı; yazılacak veri yok. → 502"""
```

- [ ] **Step 4: `sync.py`'yi yaz**

```python
"""Dinleme verisi senkronu.

Bu modül Spotify'ı bilmez: yalnızca `MusicProvider` arayüzünü ve nötr modelleri görür
(docs/TECH_STACK.md §15.23). Böylece ileride Apple Music eklendiğinde değişmez.

Yedi çağrı paralel yapılıyor. Sıralı olsaydı yavaş DNS çözümlemesi olan makinelerde
her çağrı ayrı ayrı gecikirdi (bkz. docs/ROADMAP.md "Ortam notu").
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.repositories.protocols import ListeningSnapshotRepository
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.listening.errors import ListeningSyncFailed
from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange
from app.services.music.protocols import MusicProvider

logger = logging.getLogger(__name__)

# Yenile düğmesine art arda basmak Spotify kotasını yakmasın.
FRESHNESS_WINDOW = timedelta(hours=1)

# Spotify'ın top items ve recently played uçlarındaki üst sınır.
ITEM_LIMIT = 50

PROVIDER = "spotify"


@dataclass(frozen=True)
class SnapshotResult:
    snapshot_type: SnapshotType
    time_range: TimeRange | None
    item_count: int
    ok: bool


@dataclass(frozen=True)
class SyncOutcome:
    synced: bool
    skipped: bool
    last_synced_at: datetime | None
    results: list[SnapshotResult]


def _rank_weight(rank: int, total: int) -> float:
    """1 − (rank−1)/n. Rank 1 → 1.0, son sıra → 1/n; hiçbir öğe tam 0 almaz.

    Zaman sönümü burada uygulanmıyor: hesaplandığı ana çakılı kalırdı. Faz 4
    skorlama anında played_at'ten hesaplar (docs/DESIGN_NOTES.md §8.2).
    """
    if total <= 0:
        return 0.0
    return 1.0 - (rank - 1) / total


def _track_metadata(track: ProviderTrack) -> dict[str, object]:
    return {
        "name": track.name,
        "artist_names": track.artist_names,
        "artist_provider_ids": track.artist_provider_ids,
        "album_name": track.album_name,
        "isrc": track.isrc,
        "duration_ms": track.duration_ms,
        "popularity": track.popularity,
    }


def _artist_metadata(artist: ProviderArtist) -> dict[str, object]:
    return {
        "name": artist.name,
        "genres": artist.genres,
        "popularity": artist.popularity,
        "image_url": artist.image_url,
    }


class ListeningSync:
    def __init__(
        self,
        provider: MusicProvider,
        snapshots: ListeningSnapshotRepository,
        provider_name: str = PROVIDER,
    ) -> None:
        self._provider = provider
        self._snapshots = snapshots
        self._provider_name = provider_name

    async def run(
        self, user_id: str, *, force: bool = False, now: datetime | None = None
    ) -> SyncOutcome:
        moment = now or datetime.now(UTC)
        last = await self._snapshots.last_captured_at(user_id, self._provider_name)

        if not force and last is not None and moment - last < FRESHNESS_WINDOW:
            return SyncOutcome(synced=False, skipped=True, last_synced_at=last, results=[])

        plans = _build_plans(self._provider)
        outcomes = await asyncio.gather(
            *(fetch() for _, _, fetch in plans), return_exceptions=True
        )

        snapshots: list[Snapshot] = []
        results: list[SnapshotResult] = []
        for (snapshot_type, time_range, _), outcome in zip(plans, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                # Sağlayıcı sorunu tüm senkronu düşürmemeli (docs/MVP.md §8.10).
                logger.warning(
                    "Dinleme senkronu kısmi hata: type=%s range=%s", snapshot_type, time_range
                )
                results.append(SnapshotResult(snapshot_type, time_range, 0, ok=False))
                continue
            items = _to_items(snapshot_type, outcome)
            snapshots.append(
                Snapshot(
                    snapshot_type=snapshot_type,
                    time_range=time_range,
                    captured_at=moment,
                    items=items,
                )
            )
            results.append(SnapshotResult(snapshot_type, time_range, len(items), ok=True))

        if not snapshots:
            raise ListeningSyncFailed("Spotify'dan hiçbir dinleme verisi alınamadı")

        await self._snapshots.replace(user_id, self._provider_name, snapshots)
        return SyncOutcome(synced=True, skipped=False, last_synced_at=moment, results=results)


Plan = tuple[SnapshotType, TimeRange | None, Callable[[], Awaitable[object]]]


def _build_plans(provider: MusicProvider) -> list[Plan]:
    plans: list[Plan] = []
    for time_range in TimeRange:
        plans.append(
            (
                SnapshotType.top_tracks,
                time_range,
                lambda tr=time_range: provider.get_top_tracks(tr, ITEM_LIMIT),
            )
        )
        plans.append(
            (
                SnapshotType.top_artists,
                time_range,
                lambda tr=time_range: provider.get_top_artists(tr, ITEM_LIMIT),
            )
        )
    plans.append(
        (SnapshotType.recently_played, None, lambda: provider.get_recently_played(ITEM_LIMIT))
    )
    return plans


def _to_items(snapshot_type: SnapshotType, payload: object) -> list[SnapshotItem]:
    rows = list(payload) if isinstance(payload, list) else []
    total = len(rows)

    if snapshot_type is SnapshotType.top_tracks:
        return [
            SnapshotItem(
                rank=i + 1,
                provider_track_id=t.provider_id,
                weight=_rank_weight(i + 1, total),
                item_metadata=_track_metadata(t),
            )
            for i, t in enumerate(rows)
            if isinstance(t, ProviderTrack)
        ]

    if snapshot_type is SnapshotType.top_artists:
        return [
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=a.provider_id,
                weight=_rank_weight(i + 1, total),
                item_metadata=_artist_metadata(a),
            )
            for i, a in enumerate(rows)
            if isinstance(a, ProviderArtist)
        ]

    return [
        SnapshotItem(
            rank=i + 1,
            provider_track_id=e.track.provider_id,
            # Play olaylarında sıralama ağırlığı anlamsız; zaman ağırlığı played_at'ten
            # Faz 4'te hesaplanacak.
            weight=1.0,
            played_at=e.played_at,
            item_metadata=_track_metadata(e.track),
        )
        for i, e in enumerate(rows)
        if isinstance(e, PlayEvent)
    ]
```

- [ ] **Step 5: Testin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_listening_sync.py -q`
Expected: PASS (11 test)

- [ ] **Step 6: Lint, typecheck, commit**

Run: `cd apps/api && uv run ruff check .; uv run pyright`

```bash
git add apps/api/app/services/listening apps/api/tests/test_listening_sync.py
git commit -m "feat(api): dinleme senkron servisi"
```

---

## Task 6: Endpoint'ler

**Files:**
- Create: `apps/api/app/api/v1/listening.py`
- Modify: `apps/api/app/schemas/listening.py`, `apps/api/app/api/dependencies.py`, `apps/api/app/api/v1/integrations.py`, `apps/api/app/api/v1/router.py`, `apps/api/tests/conftest.py`
- Test: `apps/api/tests/test_listening_endpoints.py`

**Interfaces:**
- Consumes: `ListeningSync`, `SpotifyTokenManager`, `SpotifyMusicProvider`, `ListeningSnapshotRepository`
- Produces:
  - `SyncResult(synced: bool, skipped: bool, last_synced_at: datetime | None, snapshots: list[SnapshotSummary])`
  - `SnapshotSummary(snapshot_type: SnapshotType, time_range: TimeRange | None, item_count: int, ok: bool)`
  - `ListeningOverview(last_synced_at: datetime | None, top_artists: list[OverviewArtist], top_tracks: list[OverviewTrack], recently_played_count: int)`
  - `OverviewArtist(provider_artist_id: str, name: str, rank: int, image_url: str | None)`
  - `OverviewTrack(provider_track_id: str, name: str, artist_name: str | None, rank: int)`
  - `app.api.dependencies.ListeningSnapshotRepoDep`, `SpotifyTokenManagerDep`
  - `app.api.v1.integrations._build_provider(access_token: str, prefer_ipv4: bool) -> MusicProvider`

- [ ] **Step 1: API modellerini ekle**

`apps/api/app/schemas/listening.py`'nin sonuna:

```python
class SnapshotSummary(BaseModel):
    snapshot_type: SnapshotType
    time_range: TimeRange | None = None
    item_count: int
    ok: bool


class SyncResult(BaseModel):
    synced: bool
    skipped: bool
    last_synced_at: datetime | None = None
    snapshots: list[SnapshotSummary] = Field(default_factory=list)


class OverviewArtist(BaseModel):
    provider_artist_id: str
    name: str
    rank: int
    image_url: str | None = None


class OverviewTrack(BaseModel):
    provider_track_id: str
    name: str
    artist_name: str | None = None
    rank: int


class ListeningOverview(BaseModel):
    last_synced_at: datetime | None = None
    top_artists: list[OverviewArtist] = Field(default_factory=list)
    top_tracks: list[OverviewTrack] = Field(default_factory=list)
    recently_played_count: int = 0
```

- [ ] **Step 2: Dependency'leri ekle**

`apps/api/app/api/dependencies.py`'ye (import'lara `InMemoryListeningSnapshotRepository`,
`SqlListeningSnapshotRepository`, `ListeningSnapshotRepository`, `SpotifyTokenManager`):

Modül seviyesindeki bellek içi depolara ekle:

```python
_memory_snapshots = InMemoryListeningSnapshotRepository()
_memory_users.bind_snapshots(_memory_snapshots)
```

Ve dependency'ler:

```python
async def get_listening_repository(
    settings: SettingsDep,
) -> AsyncIterator[ListeningSnapshotRepository]:
    if not settings.has_database:
        yield _memory_snapshots
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlListeningSnapshotRepository(session)


ListeningSnapshotRepoDep = Annotated[
    ListeningSnapshotRepository, Depends(get_listening_repository)
]


def get_spotify_token_manager(
    oauth: SpotifyOAuthDep,
    cipher: TokenCipherDep,
    connections: StreamingConnectionRepoDep,
) -> SpotifyTokenManager | None:
    """Spotify veya şifreleme yapılandırılmamışsa None; çağıran endpoint 503 döner."""
    if oauth is None or cipher is None:
        return None
    return SpotifyTokenManager(connections, cipher, oauth)


SpotifyTokenManagerDep = Annotated[
    SpotifyTokenManager | None, Depends(get_spotify_token_manager)
]
```

- [ ] **Step 3: Failing test yaz**

`apps/api/tests/test_listening_endpoints.py`:

```python
"""Dinleme endpoint'leri.

Spotify'a çıkılmıyor: token yöneticisi ve provider dependency/monkeypatch ile
sahteleniyor.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_listening_repository, get_spotify_token_manager
from app.api.v1 import integrations
from app.main import app
from app.repositories.memory import InMemoryListeningSnapshotRepository
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.listening.errors import ListeningSyncFailed
from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange
from app.services.spotify.errors import (
    SpotifyNotConnected,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)
from tests.conftest import TEST_USER_ID

NOW = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)


class FakeTokenManager:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def get_access_token(self, user_id: str) -> str:
        if self.error is not None:
            raise self.error
        return "BQA-access"


class FakeProvider:
    def __init__(self, fail_all: bool = False) -> None:
        self.fail_all = fail_all

    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]:
        if self.fail_all:
            raise RuntimeError("hata")
        return [
            ProviderTrack(
                provider_id="track-1",
                name="Motion Sickness",
                artist_names=["Phoebe Bridgers"],
                artist_provider_ids=["artist-1"],
                isrc="USQX91702183",
            )
        ]

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]:
        if self.fail_all:
            raise RuntimeError("hata")
        return [
            ProviderArtist(
                provider_id="artist-1",
                name="Phoebe Bridgers",
                genres=["indie folk"],
                image_url="https://img/small.jpg",
            )
        ]

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        if self.fail_all:
            raise RuntimeError("hata")
        return [
            PlayEvent(
                track=ProviderTrack(provider_id="track-1", name="Motion Sickness"),
                played_at=NOW,
            )
        ]


@pytest.fixture
def listening() -> Iterator[InMemoryListeningSnapshotRepository]:
    store = InMemoryListeningSnapshotRepository()
    app.dependency_overrides[get_listening_repository] = lambda: store
    yield store
    app.dependency_overrides.pop(get_listening_repository, None)


@pytest.fixture
def tokens() -> Iterator[FakeTokenManager]:
    manager = FakeTokenManager()
    app.dependency_overrides[get_spotify_token_manager] = lambda: manager
    yield manager
    app.dependency_overrides.pop(get_spotify_token_manager, None)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    fake = FakeProvider()
    monkeypatch.setattr(integrations, "_build_provider", lambda token, prefer_ipv4: fake)
    return fake


# --- POST /sync ------------------------------------------------------------------


def test_sync_writes_snapshots(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["synced"] is True
    assert body["skipped"] is False
    assert len(body["snapshots"]) == 7
    assert all(s["ok"] for s in body["snapshots"])


def test_sync_is_skipped_when_fresh(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 200
    assert resp.json()["skipped"] is True


def test_force_bypasses_guard(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    resp = client.post("/api/v1/integrations/spotify/sync?force=true", headers=auth_headers)

    assert resp.json()["synced"] is True


def test_sync_returns_409_when_not_connected(
    client: TestClient, auth_headers: dict[str, str], listening, provider
) -> None:
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager(
        SpotifyNotConnected("bağlı değil")
    )
    try:
        resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
        assert resp.status_code == 409
        assert "bağlı değil" in resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)


def test_sync_returns_409_when_reauth_required(
    client: TestClient, auth_headers: dict[str, str], listening, provider
) -> None:
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager(
        SpotifyReauthRequired("yeniden bağlan")
    )
    try:
        resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
        assert resp.status_code == 409
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)


def test_sync_returns_502_when_spotify_down(
    client: TestClient, auth_headers: dict[str, str], listening, provider
) -> None:
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager(
        SpotifyUnavailable("kapalı")
    )
    try:
        resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
        assert resp.status_code == 502
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)


def test_sync_returns_502_when_all_calls_fail(
    client: TestClient,
    auth_headers: dict[str, str],
    listening,
    tokens,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        integrations, "_build_provider", lambda token, prefer_ipv4: FakeProvider(fail_all=True)
    )

    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 502


def test_sync_returns_503_when_unconfigured(
    client: TestClient, auth_headers: dict[str, str], listening
) -> None:
    """Spotify anahtarları yoksa token yöneticisi kurulamaz."""
    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 503


def test_sync_requires_auth(client: TestClient) -> None:
    assert client.post("/api/v1/integrations/spotify/sync").status_code == 401


# --- GET /listening --------------------------------------------------------------


def test_overview_is_empty_without_sync(
    client: TestClient, auth_headers: dict[str, str], listening
) -> None:
    resp = client.get("/api/v1/listening", headers=auth_headers)

    assert resp.status_code == 200
    assert resp.json() == {
        "last_synced_at": None,
        "top_artists": [],
        "top_tracks": [],
        "recently_played_count": 0,
    }


def test_overview_returns_medium_term_data(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    resp = client.get("/api/v1/listening", headers=auth_headers)

    body = resp.json()
    assert body["last_synced_at"] is not None
    assert body["top_artists"][0] == {
        "provider_artist_id": "artist-1",
        "name": "Phoebe Bridgers",
        "rank": 1,
        "image_url": "https://img/small.jpg",
    }
    assert body["top_tracks"][0]["name"] == "Motion Sickness"
    assert body["top_tracks"][0]["artist_name"] == "Phoebe Bridgers"
    assert body["recently_played_count"] == 1


def test_overview_caps_at_ten_items(
    client: TestClient, auth_headers: dict[str, str], listening
) -> None:
    """Ekranda 5 gösteriliyor; endpoint 10 ile sınırlı, sayfalama yok."""
    # Depoya doğrudan yazılıyor: bu test senkron TestClient içinde koşuyor ve async
    # `replace`'i çağırmak ayrı bir event loop yönetimi gerektirirdi.
    listening._store[(TEST_USER_ID, "spotify", "top_artists", "medium_term")] = Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.medium_term,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=f"artist-{i + 1}",
                weight=1.0,
                item_metadata={"name": f"Sanatçı {i + 1}"},
            )
            for i in range(25)
        ],
    )

    resp = client.get("/api/v1/listening", headers=auth_headers)

    assert len(resp.json()["top_artists"]) == 10


def test_overview_requires_auth(client: TestClient) -> None:
    assert client.get("/api/v1/listening").status_code == 401
```

- [ ] **Step 4: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_listening_endpoints.py -q`
Expected: FAIL — `ImportError: cannot import name 'get_listening_repository'`

- [ ] **Step 5: `POST /sync` endpoint'ini yaz**

`apps/api/app/api/v1/integrations.py`'ye ekle (import'lara `ListeningSnapshotRepoDep`,
`SpotifyTokenManagerDep`, `MusicProvider`, `SpotifyMusicProvider`, `ListeningSync`,
`ListeningSyncFailed`, `SnapshotSummary`, `SyncResult`, `SpotifyNotConnected`,
`SpotifyReauthRequired`):

```python
def _build_provider(access_token: str, prefer_ipv4: bool) -> MusicProvider:
    """Provider access token ile kuruluyor, yani dependency olamıyor; testler bunu
    monkeypatch ile değiştiriyor (_fetch_identity ile aynı gerekçe)."""
    return SpotifyMusicProvider(access_token, prefer_ipv4=prefer_ipv4)


@router.post("/sync", response_model=SyncResult)
async def sync(
    user: CurrentUser,
    settings: SettingsDep,
    tokens: SpotifyTokenManagerDep,
    snapshots: ListeningSnapshotRepoDep,
    force: bool = False,
) -> SyncResult:
    if tokens is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)

    try:
        access_token = await tokens.get_access_token(user.id)
    except SpotifyNotConnected as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Spotify hesabı bağlı değil"
        ) from exc
    except SpotifyReauthRequired as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Spotify bağlantısı yeniden kurulmalı"
        ) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    provider = _build_provider(access_token, settings.prefer_ipv4_egress)
    try:
        outcome = await ListeningSync(provider, snapshots).run(user.id, force=force)
    except ListeningSyncFailed as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify'dan dinleme verisi alınamadı"
        ) from exc

    return SyncResult(
        synced=outcome.synced,
        skipped=outcome.skipped,
        last_synced_at=outcome.last_synced_at,
        snapshots=[
            SnapshotSummary(
                snapshot_type=r.snapshot_type,
                time_range=r.time_range,
                item_count=r.item_count,
                ok=r.ok,
            )
            for r in outcome.results
        ],
    )
```

- [ ] **Step 6: `GET /listening` endpoint'ini yaz**

`apps/api/app/api/v1/listening.py`:

```python
"""Saklanan dinleme verisinin özeti.

Sağlayıcıdan bağımsız: veritabanını okuyor, Spotify'a çıkmıyor. Bu yüzden
`integrations` router'ının altında değil, kendi yolunda.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies import CurrentUser, ListeningSnapshotRepoDep
from app.schemas.listening import (
    ListeningOverview,
    OverviewArtist,
    OverviewTrack,
    Snapshot,
    SnapshotType,
)
from app.services.music.models import TimeRange

router = APIRouter(prefix="/listening", tags=["listening"])

PROVIDER = "spotify"

# Ekranda 5 gösteriliyor; sayfalama gerektiren bir görünüm yok, sabit üst sınır yeterli.
OVERVIEW_LIMIT = 10

# Son ~6 ay: kullanıcının güncel zevkini en iyi temsil eden aralık.
OVERVIEW_RANGE = TimeRange.medium_term


@router.get("", response_model=ListeningOverview)
async def read_overview(
    user: CurrentUser, snapshots: ListeningSnapshotRepoDep
) -> ListeningOverview:
    artists = await snapshots.get(user.id, PROVIDER, SnapshotType.top_artists, OVERVIEW_RANGE)
    tracks = await snapshots.get(user.id, PROVIDER, SnapshotType.top_tracks, OVERVIEW_RANGE)
    recent = await snapshots.get(user.id, PROVIDER, SnapshotType.recently_played, None)

    stamps = [s.captured_at for s in (artists, tracks, recent) if s is not None]

    return ListeningOverview(
        last_synced_at=max(stamps) if stamps else None,
        top_artists=_to_artists(artists),
        top_tracks=_to_tracks(tracks),
        recently_played_count=len(recent.items) if recent else 0,
    )


def _to_artists(snapshot: Snapshot | None) -> list[OverviewArtist]:
    if snapshot is None:
        return []
    return [
        OverviewArtist(
            provider_artist_id=item.provider_artist_id or "",
            name=str(item.item_metadata.get("name") or ""),
            rank=item.rank,
            image_url=item.item_metadata.get("image_url"),
        )
        for item in snapshot.items[:OVERVIEW_LIMIT]
    ]


def _to_tracks(snapshot: Snapshot | None) -> list[OverviewTrack]:
    if snapshot is None:
        return []
    tracks: list[OverviewTrack] = []
    for item in snapshot.items[:OVERVIEW_LIMIT]:
        names = item.item_metadata.get("artist_names") or []
        tracks.append(
            OverviewTrack(
                provider_track_id=item.provider_track_id or "",
                name=str(item.item_metadata.get("name") or ""),
                artist_name=names[0] if names else None,
                rank=item.rank,
            )
        )
    return tracks
```

- [ ] **Step 7: Router'a bağla**

`apps/api/app/api/v1/router.py`:

```python
from fastapi import APIRouter

from app.api.v1 import auth, generations, integrations, listening

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(generations.router)
api_router.include_router(integrations.router)
api_router.include_router(listening.router)
```

- [ ] **Step 8: `conftest.py`'yi dört depoya çıkar**

`repos` fixture'ı ve `client` fixture'ı güncellenir:

```python
Repos = tuple[
    InMemoryUserRepository,
    InMemoryGenerationRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryListeningSnapshotRepository,
]


@pytest.fixture
def repos() -> Repos:
    """Her test için taze bellek içi depo — testler arası veri sızıntısı olmaz."""
    users = InMemoryUserRepository()
    generations = InMemoryGenerationRepository()
    connections = InMemoryStreamingConnectionRepository()
    snapshots = InMemoryListeningSnapshotRepository()
    users.bind_generations(generations)
    users.bind_connections(connections)
    users.bind_snapshots(snapshots)
    return users, generations, connections, snapshots


@pytest.fixture
def client(repos: Repos) -> Iterator[TestClient]:
    users, generations, connections, snapshots = repos
    test_settings = Settings(_env_file=None, app_env="development")  # type: ignore[call-arg]
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_generation_repository] = lambda: generations
    app.dependency_overrides[get_streaming_repository] = lambda: connections
    app.dependency_overrides[get_listening_repository] = lambda: snapshots
    yield TestClient(app)
    app.dependency_overrides.clear()
```

**Bu değişiklik `repos`'u dört öğeye çıkarıyor.** Şu dosyalardaki açılımlar güncellenmeli:

- `tests/test_auth.py:40` ve `:49` → `users, _, _, _ = repos`
- `tests/test_account_deletion.py` → `users, _, _, _ = repos` ve `_, _, connections, _ = repos`

`tests/test_repositories.py` etkilenmez: kendi yerel `repos` fixture'ını tanımlıyor.

- [ ] **Step 9: Testleri çalıştır**

Run: `cd apps/api && uv run pytest -q`
Expected: PASS — 2A'nın tüm testleri + 2B'nin yenileri

- [ ] **Step 10: OpenAPI'yi doğrula**

Run:

```bash
cd apps/api && uv run python -c "
from app.main import app
paths = app.openapi()['paths']
print(sorted(p for p in paths if 'listening' in p or 'sync' in p))
"
```

Expected: `['/api/v1/integrations/spotify/sync', '/api/v1/listening']`

- [ ] **Step 11: Lint, typecheck, commit**

Run: `cd apps/api && uv run ruff check .; uv run pyright; cd ../.. && pnpm api:migrate:check`

```bash
git add apps/api/app apps/api/tests
git commit -m "feat(api): dinleme senkron ve özet endpoint'leri"
```

---

## Task 7: Mobil — senkron ve dinleme özeti

**Files:**
- Modify: `apps/mobile/src/lib/types.ts`, `api.ts`, `spotify.ts`
- Modify: `apps/mobile/src/app/settings/integrations.tsx`

**Interfaces:**
- Consumes: `POST /api/v1/integrations/spotify/sync`, `GET /api/v1/listening`
- Produces: `api.syncSpotify(force?)`, `api.listeningOverview()`, `SyncResult`, `ListeningOverview` tipleri

- [ ] **Step 1: Tipleri ekle**

`apps/mobile/src/lib/types.ts`'nin sonuna:

```ts
export type SnapshotType = 'top_tracks' | 'top_artists' | 'recently_played';
export type TimeRange = 'short_term' | 'medium_term' | 'long_term';

export interface SnapshotSummary {
  snapshot_type: SnapshotType;
  time_range: TimeRange | null;
  item_count: number;
  ok: boolean;
}

export interface SyncResult {
  synced: boolean;
  skipped: boolean;
  last_synced_at: string | null;
  snapshots: SnapshotSummary[];
}

export interface OverviewArtist {
  provider_artist_id: string;
  name: string;
  rank: number;
  image_url: string | null;
}

export interface OverviewTrack {
  provider_track_id: string;
  name: string;
  artist_name: string | null;
  rank: number;
}

export interface ListeningOverview {
  last_synced_at: string | null;
  top_artists: OverviewArtist[];
  top_tracks: OverviewTrack[];
  recently_played_count: number;
}
```

- [ ] **Step 2: API çağrılarını ekle**

`apps/mobile/src/lib/api.ts`'de import satırını genişlet ve `api` nesnesine ekle:

```ts
  syncSpotify: (force = false) =>
    request<SyncResult>(`/integrations/spotify/sync${force ? '?force=true' : ''}`, {
      method: 'POST',
    }),
  listeningOverview: () => request<ListeningOverview>('/listening'),
```

- [ ] **Step 3: Bağlantı sonrası senkronu tetikle**

`apps/mobile/src/lib/spotify.ts`'de `connectSpotify` fonksiyonunun son satırını değiştir:

```ts
  const status = await api.spotifyCallback({
    code: result.params.code,
    code_verifier: request.codeVerifier,
    redirect_uri: redirectUri,
  });

  // Bağlantı kurulur kurulmaz dinleme verisini çek: kullanıcı zaten ekranda ve
  // sonucu görecek. Senkron başarısız olursa bağlantı yine geçerli — ekran
  // "henüz senkron yok" gösterir ve kullanıcı yenileyebilir.
  try {
    await api.syncSpotify();
  } catch {
    // Yutuluyor: bağlantı kuruldu, senkron sonradan tekrar denenebilir.
  }

  return status;
```

- [ ] **Step 4: Bağlantı ekranını genişlet**

`apps/mobile/src/app/settings/integrations.tsx` içinde, `disconnect` mutation'ının
ardına ekle:

```tsx
  const overview = useQuery({
    queryKey: ['listening-overview'],
    queryFn: api.listeningOverview,
    enabled: status.data?.connected ?? false,
  });

  const sync = useMutation({
    mutationFn: () => api.syncSpotify(true),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['listening-overview'] }),
  });
```

`connect` mutation'ının `onSuccess`'ini güncelle ki bağlantı sonrası özet yenilensin:

```tsx
  const connect = useMutation({
    mutationFn: connectSpotify,
    onSuccess: (next) => {
      queryClient.setQueryData(['spotify-status'], next);
      queryClient.invalidateQueries({ queryKey: ['listening-overview'] });
    },
  });
```

Bağlı durumdaki JSX'te, "Bağlantıyı kaldır" düğmesinin **üstüne** ekle:

```tsx
          <View style={styles.divider} />

          <Text style={styles.subheading}>Dinleme verilerin</Text>
          <Text style={styles.muted}>
            {overview.data?.last_synced_at
              ? `Son senkron: ${new Date(overview.data.last_synced_at).toLocaleString('tr-TR')}`
              : 'Henüz senkron yapılmadı.'}
          </Text>

          <Pressable
            style={[styles.button, styles.secondary, sync.isPending && styles.buttonDisabled]}
            disabled={sync.isPending}
            onPress={() => sync.mutate()}
          >
            {sync.isPending ? (
              <ActivityIndicator color="#fff" />
            ) : (
              <Text style={styles.buttonText}>Verileri yenile</Text>
            )}
          </Pressable>

          {sync.isError && <Text style={styles.error}>Yenilenemedi: {String(sync.error)}</Text>}

          {overview.data && overview.data.top_artists.length > 0 && (
            <>
              <Text style={styles.subheading}>En çok dinlediğin sanatçılar</Text>
              {overview.data.top_artists.slice(0, 5).map((a) => (
                <Text key={a.provider_artist_id} style={styles.listItem}>
                  {a.rank}. {a.name}
                </Text>
              ))}
            </>
          )}

          {overview.data && overview.data.top_tracks.length > 0 && (
            <>
              <Text style={styles.subheading}>En çok dinlediğin şarkılar</Text>
              {overview.data.top_tracks.slice(0, 5).map((t) => (
                <Text key={t.provider_track_id} style={styles.listItem}>
                  {t.rank}. {t.name}
                  {t.artist_name ? ` — ${t.artist_name}` : ''}
                </Text>
              ))}
            </>
          )}

          {overview.data && overview.data.recently_played_count > 0 && (
            <Text style={styles.muted}>
              Son {overview.data.recently_played_count} dinleme kaydedildi.
            </Text>
          )}

          <View style={styles.divider} />
```

`styles` nesnesine ekle:

```tsx
  subheading: { fontSize: 16, fontWeight: '600', marginTop: 8 },
  listItem: { fontSize: 14, color: '#24292f' },
  secondary: { backgroundColor: '#57606a' },
  divider: { height: 1, backgroundColor: '#eaeef2', marginVertical: 8 },
```

- [ ] **Step 5: Typecheck ve lint**

Run: `pnpm --filter mobile typecheck; pnpm --filter mobile lint`
Expected: temiz

- [ ] **Step 6: Commit**

```bash
git add apps/mobile/src
git commit -m "feat(mobile): dinleme verisi senkronu ve özeti"
```

---

## Task 8: Uçtan uca doğrulama ve ROADMAP

**Files:**
- Modify: `docs/ROADMAP.md`

- [ ] **Step 1: Tüm otomatik doğrulamaları çalıştır**

Run (PowerShell, SQL testleri dahil):

```powershell
Set-Location apps\api
$env:TEST_DATABASE_URL = (Select-String -Path .env -Pattern '^DATABASE_URL=(.*)$').Matches.Groups[1].Value
uv run pytest -q
uv run ruff check .
uv run pyright
uv run alembic check
Set-Location ..\..
pnpm -r typecheck
pnpm -r lint
```

Expected: hepsi geçiyor, `alembic check` "No new upgrade operations detected."

- [ ] **Step 2: Sunucuları başlat**

Backend ve Expo Web başlatılmadan önce **eski süreç kontrolü** yap — bu makinede iki
süreç aynı portu dinleyebiliyor ve eski olan istekleri kapıyor:

```bash
netstat -ano | grep -E ":8000|:8081"
```

Birden fazla LISTENING satırı varsa eskisini kapat. Sonra:

```bash
pnpm api:dev
cd apps/mobile && npx expo start --web --port 8081
```

- [ ] **Step 3: Uçtan uca akışı doğrula**

Tarayıcıda **`http://127.0.0.1:8081`** (localhost değil):

1. Giriş yap → Bağlantılar
2. Bağlı değilse **Spotify hesabını bağla** — bağlantı sonrası senkron otomatik tetiklenmeli
3. **En çok dinlediğin sanatçılar** ve **şarkılar** listeleri gerçek verilerle dolmalı
4. **Verileri yenile** → son senkron zamanı güncellenmeli
5. Sayfayı yenile → veriler duruyor (veritabanından okunuyor)

- [ ] **Step 4: Veritabanını doğrula**

Run:

```bash
cd apps/api && uv run python -c "
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.core.config import get_settings
s = get_settings()
async def main():
    e = create_async_engine(s.database_url)
    async with e.connect() as c:
        r = await c.execute(text('''
            select snapshot_type, time_range, count(i.id) as n
            from listening_snapshots s
            left join listening_snapshot_items i on i.snapshot_id = s.id
            group by s.id, snapshot_type, time_range
            order by snapshot_type, time_range
        '''))
        for row in r:
            print(row)
        r = await c.execute(text('''
            select count(*) from listening_snapshot_items
            where metadata_json->>'isrc' is not null
        '''))
        print('ISRC tasiyan oge sayisi:', r.scalar_one())
    await e.dispose()
asyncio.run(main())
"
```

Expected: 7 snapshot satırı; `top_tracks` ve `recently_played` öğelerinin çoğunda ISRC
dolu (2C'nin kimlik eşleştirmesi buna dayanacak)

- [ ] **Step 5: `ROADMAP.md`'yi güncelle**

- Faz 2 alt sistem tablosunda 2B'yi **Tamamlandı** yap, tarihini gir
- "Şu an neredeyiz" bloğunu 2C'ye kaydır
- 2B için kanıt bölümü ekle: dosya yolları, test sayısı, gerçek hesapla doğrulama sonucu
- 2C bölümünü "sıradaki" olarak işaretle ve `DESIGN_NOTES §2` latency stratejisine
  referans ver

- [ ] **Step 6: Commit**

```bash
git add docs/ROADMAP.md
git commit -m "docs: Faz 2B tamamlandı"
```

---

## Doğrulama Komutları Özeti

| Komut | Ne doğrular |
|---|---|
| `pnpm api:test` | Backend testleri |
| `pnpm api:lint` | ruff |
| `pnpm api:typecheck` | pyright |
| `pnpm api:migrate:check` | Migration'ların modellerle eşleşmesi |
| `pnpm -r typecheck` / `pnpm -r lint` | Mobil |

SQL entegrasyon testleri `TEST_DATABASE_URL` gerektirir ve şemayı sıfırlar.
