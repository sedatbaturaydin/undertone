# Wikidata Hızlı Yolu Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sanatçı zenginleştirmesini Spotify ID → Wikidata (P1902) doğrudan yoluyla saniyelere indirmek; üretim anında JIT tamamlama, `tagged_candidate_ratio` görünürlüğü ve haftalık Wikidata süpürmesi eklemek.

**Architecture:** Worker turu, aldığı işleri önce tek batch SPARQL ile çözer (`enrich_via_spotify`), kaçaklar mevcut MusicBrainz ad-arama yoluna düşer. `POST /generations` etiketsiz profil sanatçılarını aynı fonksiyonla best-effort tamamlar. Süpürme, worker'ın boşta kalma anlarında 62 dilimlik (Spotify ID ilk karakteri) SPARQL taramasıyla küresel cache'i doldurur; durum tek satırlık `wikidata_sweep_state` tablosunda.

**Tech Stack:** Python 3.12, FastAPI, httpx (yeni bağımlılık YOK), SQLAlchemy + Alembic, pytest + `httpx.MockTransport`.

**Spec:** `docs/superpowers/specs/2026-08-15-wikidata-hizli-yol-design.md` — görev gerekçeleri orada.

## Global Constraints

- Yeni pip bağımlılığı eklenmez (kullanıcı kararı, 4A'dan beri süren ilke).
- MusicBrainz `mbdump-derived` (tag/genre) verisi HİÇBİR KOŞULDA ingest edilmez (CC-BY-NC-SA).
- Testler ağa ÇIKMAZ: tüm HTTP `httpx.MockTransport` ile sahtelenir (2C/2D dersi).
- Tüm komutlar `apps/api` dizininden: `uv run python -m pytest`, `uv run ruff check .`, `uv run pyright` (`uv run pytest` bu makinede bozulabiliyor — ROADMAP ortam notu).
- Kod yorumları ve log mesajları Türkçe, mevcut dosya üslubuna uyar.
- `SPOTIFY_ID_CONFIDENCE = 0.98`, `JIT_BUDGET_SECONDS = 4.0`, `JIT_MAX_ARTISTS = 50`, süpürme dilim sayısı 62, `wikidata_sweep_max_artists = 500_000` — spec'ten, değiştirilmez.
- Commit mesajları Türkçe ve şu satırla biter: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`

---

### Task 1: `WikidataSpotifyProvider` — P1902 batch lookup

**Files:**
- Modify: `apps/api/app/services/metadata/wikidata.py`
- Test: `apps/api/tests/test_metadata_wikidata_spotify.py` (yeni dosya)

**Interfaces:**
- Consumes: `app/services/metadata/http.py::get_json, build_client`, `errors.py::MetadataUnavailable` (mevcut).
- Produces: `SpotifyLookupResult(mbid: str | None, genres: list[str])` (frozen dataclass), `SweepRow(spotify_id: str, name: str, mbid: str, genres: list[str])` (frozen dataclass), `WikidataSpotifyProvider` sınıfı: `__init__(*, batch_size: int = DEFAULT_BATCH_SIZE, prefer_ipv4: bool = False, transport=None)`, `async lookup(spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]`, `async sweep_slice(prefix: str) -> list[SweepRow]`. Task 2, 5 ve 8 bunları kullanır.

- [ ] **Step 1: Failing testleri yaz**

`apps/api/tests/test_metadata_wikidata_spotify.py` — mevcut `test_metadata_wikidata.py`'nin fixture desenini izler:

```python
"""Wikidata P1902 sağlayıcısı: Spotify artist ID → MBID + genre, tek batch SPARQL."""

from __future__ import annotations

import httpx
import pytest

from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.wikidata import (
    SpotifyLookupResult,
    WikidataSpotifyProvider,
)


def binding(sid: str, qid: str, mbid: str | None, genre: str | None, name: str | None = None) -> dict:
    row: dict = {
        "sid": {"type": "literal", "value": sid},
        "artist": {"type": "uri", "value": f"http://www.wikidata.org/entity/{qid}"},
    }
    if mbid is not None:
        row["mbid"] = {"type": "literal", "value": mbid}
    if genre is not None:
        row["genreLabel"] = {"type": "literal", "xml:lang": "en", "value": genre}
    if name is not None:
        row["artistLabel"] = {"type": "literal", "xml:lang": "en", "value": name}
    return row


def sparql_response(*rows: dict) -> httpx.Response:
    return httpx.Response(200, json={"results": {"bindings": list(rows)}})


def provider(handler, batch_size: int = 25) -> WikidataSpotifyProvider:
    return WikidataSpotifyProvider(
        batch_size=batch_size, transport=httpx.MockTransport(handler)
    )


async def test_lookup_groups_mbid_and_genres() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(
            binding("sid-1", "Q1", "mbid-1", "shoegaze"),
            binding("sid-1", "Q1", "mbid-1", "dream pop"),
            binding("sid-2", "Q2", "mbid-2", None),
        )

    result = await provider(handler).lookup(["sid-1", "sid-2", "sid-3"])

    assert result["sid-1"] == SpotifyLookupResult(mbid="mbid-1", genres=["shoegaze", "dream pop"])
    assert result["sid-2"] == SpotifyLookupResult(mbid="mbid-2", genres=[])
    assert "sid-3" not in result


async def test_lookup_multiple_entities_mbid_bearer_wins() -> None:
    """Aynı Spotify ID iki Wikidata öğesine eşlenmişse MBID taşıyan kazanır;
    genre'lar yalnızca kazanandan alınır — iki sanatçının etiketi karışmamalı."""

    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(
            binding("sid-1", "Q9", None, "pop"),
            binding("sid-1", "Q2", "mbid-2", "grunge"),
        )

    result = await provider(handler).lookup(["sid-1"])

    assert result["sid-1"] == SpotifyLookupResult(mbid="mbid-2", genres=["grunge"])


async def test_lookup_batches_by_size() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["query"])
        return sparql_response()

    await provider(handler, batch_size=2).lookup(["a", "b", "c"])

    assert len(calls) == 2


async def test_lookup_empty_input_makes_no_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("istek atılmamalıydı")

    assert await provider(handler).lookup([]) == {}


async def test_lookup_rate_limit_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with pytest.raises(MetadataUnavailable):
        await provider(handler).lookup(["sid-1"])


async def test_sweep_slice_returns_named_rows() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert 'STRSTARTS(STR(?sid), "0")' in request.url.params["query"]
        return sparql_response(
            binding("0abc", "Q1", "mbid-1", "jazz", name="Artist One"),
        )

    rows = await provider(handler).sweep_slice("0")

    assert len(rows) == 1
    assert rows[0].spotify_id == "0abc"
    assert rows[0].name == "Artist One"
    assert rows[0].mbid == "mbid-1"
    assert rows[0].genres == ["jazz"]


async def test_sweep_slice_drops_rows_without_name() -> None:
    """Adı olmayan satır yazılamaz: identity satırı name_at_lookup istiyor."""

    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(binding("0abc", "Q1", "mbid-1", "jazz", name=None))

    assert await provider(handler).sweep_slice("0") == []
```

- [ ] **Step 2: Testlerin FAIL ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_wikidata_spotify.py -v`
Expected: FAIL — `ImportError: cannot import name 'SpotifyLookupResult'`

- [ ] **Step 3: Implementasyonu yaz**

`wikidata.py`'ye ekle (mevcut `WikidataGenreProvider`'ın altına; import'lara `from dataclasses import dataclass` ekle):

```python
# P1902 = Spotify artist ID. Doğrudan ID eşleşmesi ad aramasının belirsizliğini taşımıyor;
# spec 2026-08-15 §4.1. OPTIONAL bloklar kasıtlı: MBID'siz/genre'sız öğe de dönsün ki
# çağıran "eşleşti ama eksik" ile "hiç eşleşmedi"yi ayırt edebilsin.
_LOOKUP_TEMPLATE = """SELECT ?sid ?artist ?mbid ?genreLabel WHERE {{
  VALUES ?sid {{ {values} }}
  ?artist wdt:P1902 ?sid .
  OPTIONAL {{ ?artist wdt:P434 ?mbid }}
  OPTIONAL {{ ?artist wdt:P136 ?genre }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }}
}}"""

# Süpürme dilimi: üç özelliği birden taşıyanlar (spec §4.6). Ad, identity satırının
# name_at_lookup kolonu için gerekiyor — lookup'ta gerekmiyor çünkü orada ad ref'te var.
_SWEEP_TEMPLATE = """SELECT ?sid ?artist ?artistLabel ?mbid ?genreLabel WHERE {{
  ?artist wdt:P1902 ?sid ; wdt:P434 ?mbid ; wdt:P136 ?genre .
  FILTER(STRSTARTS(STR(?sid), "{prefix}"))
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }}
}}"""


@dataclass(frozen=True)
class SpotifyLookupResult:
    """P1902 eşleşmesinin sonucu. `mbid is None` = öğe var ama MusicBrainz bağı yok."""

    mbid: str | None
    genres: list[str]


@dataclass(frozen=True)
class SweepRow:
    """Süpürme diliminden bir sanatçı; üç özellik de dolu gelir (sorgu şart koşuyor)."""

    spotify_id: str
    name: str
    mbid: str
    genres: list[str]


def _value(row: dict, key: str) -> str | None:
    return (row.get(key) or {}).get("value")


class WikidataSpotifyProvider:
    """Spotify artist ID → Wikidata öğesi (MBID + genre).

    `WikidataGenreProvider` ile aynı HTTP altyapısı; fark anahtar (P1902) ve
    süpürme sorgusu.
    """

    def __init__(
        self,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        prefer_ipv4: bool = False,
        transport=None,
    ) -> None:
        self._batch_size = max(1, batch_size)
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport
        self._headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/sparql-results+json",
        }

    def _client_factory(self):
        return lambda: build_client(
            prefer_ipv4=self._prefer_ipv4,
            transport=self._transport,
            headers=self._headers,
        )

    async def _bindings(self, query: str) -> list[dict]:
        payload = await get_json(
            self._client_factory(), SPARQL_ENDPOINT, params={"query": query}
        )
        if payload is None:
            return []
        if not isinstance(payload, dict):
            raise MetadataUnavailable("Wikidata beklenmeyen yanıt şekli döndürdü")
        try:
            return payload["results"]["bindings"]
        except (KeyError, TypeError) as exc:
            raise MetadataUnavailable("Wikidata yanıtı SPARQL sonucu değil") from exc

    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        unique = list(dict.fromkeys(s for s in spotify_ids if s))
        if not unique:
            return {}
        result: dict[str, SpotifyLookupResult] = {}
        for start in range(0, len(unique), self._batch_size):
            batch = unique[start : start + self._batch_size]
            result.update(await self._fetch_lookup(batch))
        return result

    async def _fetch_lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        values = " ".join(f'"{s}"' for s in spotify_ids)
        bindings = await self._bindings(_LOOKUP_TEMPLATE.format(values=values))

        # (sid, öğe) başına topla: aynı ID birden çok öğeye eşlenmiş olabilir.
        per_entity: dict[tuple[str, str], SpotifyLookupResult] = {}
        for row in bindings:
            sid, qid = _value(row, "sid"), _value(row, "artist")
            if not sid or not qid:
                continue
            entry = per_entity.get((sid, qid)) or SpotifyLookupResult(mbid=None, genres=[])
            mbid = _value(row, "mbid") or entry.mbid
            genre = _value(row, "genreLabel")
            genres = entry.genres
            if genre and genre not in genres:
                genres = [*genres, genre]
            per_entity[(sid, qid)] = SpotifyLookupResult(mbid=mbid, genres=genres)

        # Kazanan: MBID taşıyan öğe; eşitlikte küçük QID (sorted → deterministik).
        result: dict[str, SpotifyLookupResult] = {}
        for (sid, _qid), entry in sorted(per_entity.items()):
            current = result.get(sid)
            if current is None or (current.mbid is None and entry.mbid is not None):
                result[sid] = entry
        return result

    async def sweep_slice(self, prefix: str) -> list[SweepRow]:
        bindings = await self._bindings(_SWEEP_TEMPLATE.format(prefix=prefix))

        grouped: dict[tuple[str, str], dict] = {}
        for row in bindings:
            sid, qid = _value(row, "sid"), _value(row, "artist")
            mbid = _value(row, "mbid")
            if not sid or not qid or not mbid:
                continue
            entry = grouped.setdefault(
                (sid, qid), {"name": _value(row, "artistLabel"), "mbid": mbid, "genres": []}
            )
            genre = _value(row, "genreLabel")
            if genre and genre not in entry["genres"]:
                entry["genres"].append(genre)

        # Lookup'la aynı kazanan kuralı; adsız satır yazılamaz (identity name istiyor).
        winners: dict[str, dict] = {}
        for (sid, _qid), entry in sorted(grouped.items()):
            if sid not in winners:
                winners[sid] = entry
        return [
            SweepRow(spotify_id=sid, name=e["name"], mbid=e["mbid"], genres=e["genres"])
            for sid, e in winners.items()
            if e["name"]
        ]
```

Not: `sweep_slice`'ta tüm satırlar MBID'li gelir (sorgu şart koşuyor), o yüzden kazanan kuralı "ilk QID" e iner.

- [ ] **Step 4: Testlerin PASS ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_wikidata_spotify.py -v`
Expected: 7 test PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/metadata/wikidata.py apps/api/tests/test_metadata_wikidata_spotify.py
git commit -m "feat(api): WikidataSpotifyProvider - P1902 batch lookup ve supurme dilimi"
```

---

### Task 2: `enrich_via_spotify` — hızlı yol karar kuralları

**Files:**
- Modify: `apps/api/app/services/metadata/models.py` (MatchMethod)
- Modify: `apps/api/app/services/metadata/protocols.py` (yeni Protocol)
- Modify: `apps/api/app/services/metadata/enrichment.py`
- Test: `apps/api/tests/test_metadata_enrichment_fast.py` (yeni dosya)

**Interfaces:**
- Consumes: Task 1'in `SpotifyLookupResult`; mevcut `ArtistRef`, `ResolvedArtist`, `ArtistMetadata`, `map_genres`, `MAPPING_VERSION`, `ArtistMetadataRepository`.
- Produces: `MatchMethod.spotify_id`; `enrichment.py::SPOTIFY_ID_CONFIDENCE = 0.98`; `protocols.py::SpotifyLookupProvider` (Protocol, tek metot `async lookup(spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]`); modül fonksiyonu `async enrich_via_spotify(lookup: SpotifyLookupProvider, artists: ArtistMetadataRepository, refs: list[ArtistRef]) -> set[str]` — çözülen `provider_artist_id` kümesi. Task 3, 4, 5 bunu kullanır.

- [ ] **Step 1: Failing testleri yaz**

`apps/api/tests/test_metadata_enrichment_fast.py`:

```python
"""Hızlı yol karar kuralları (spec 2026-08-15 §4.2)."""

from __future__ import annotations

from app.repositories.memory import InMemoryArtistMetadataRepository
from app.services.metadata.enrichment import SPOTIFY_ID_CONFIDENCE, enrich_via_spotify
from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import ArtistRef, MatchMethod
from app.services.metadata.wikidata import SpotifyLookupResult


class FakeLookup:
    def __init__(self, results: dict[str, SpotifyLookupResult] | None = None) -> None:
        self._results = results or {}
        self.calls: list[list[str]] = []

    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        self.calls.append(spotify_ids)
        return self._results


class FailingLookup:
    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        raise MetadataUnavailable("429")


def ref(artist_id: str, name: str = "Artist") -> ArtistRef:
    return ArtistRef(provider="spotify", provider_artist_id=artist_id, name=name)


async def test_mbid_and_genres_written_and_resolved() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid="mbid-1", genres=["shoegaze"])})

    resolved = await enrich_via_spotify(lookup, repo, [ref("sid-1", "Slowdive")])

    assert resolved == {"sid-1"}
    metadata = await repo.get_metadata("mbid-1")
    assert metadata is not None
    assert metadata.raw_genres == ["shoegaze"]
    assert metadata.sources == ["wikidata"]
    assert any(t.value == "shoegaze" for t in metadata.tags)
    tags = await repo.tags_by_provider_id("spotify", ["sid-1"])
    assert "sid-1" in tags  # identity satırı da yazıldı, join çalışıyor


async def test_identity_confidence_is_spotify_id() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid="mbid-1", genres=["grunge"])})
    captured: list = []
    original = repo.save_identity

    async def spy(ref_arg, resolved_arg):
        captured.append(resolved_arg)
        await original(ref_arg, resolved_arg)

    repo.save_identity = spy  # type: ignore[method-assign]

    await enrich_via_spotify(lookup, repo, [ref("sid-1")])

    assert captured[0].match_method is MatchMethod.spotify_id
    assert captured[0].confidence == SPOTIFY_ID_CONFIDENCE


async def test_mbid_without_genres_writes_empty_metadata() -> None:
    """Negatif-benzeri cache: MB yoluna düşürmek anlamsız, o da aynı boşluğu bulurdu."""
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid="mbid-1", genres=[])})

    resolved = await enrich_via_spotify(lookup, repo, [ref("sid-1")])

    assert resolved == {"sid-1"}
    metadata = await repo.get_metadata("mbid-1")
    assert metadata is not None
    assert metadata.tags == []


async def test_hit_without_mbid_is_not_resolved() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-1": SpotifyLookupResult(mbid=None, genres=["pop"])})

    assert await enrich_via_spotify(lookup, repo, [ref("sid-1")]) == set()
    assert await repo.tags_by_provider_id("spotify", ["sid-1"]) == {}


async def test_miss_is_not_resolved() -> None:
    repo = InMemoryArtistMetadataRepository()

    assert await enrich_via_spotify(FakeLookup(), repo, [ref("sid-1")]) == set()


async def test_lookup_failure_returns_empty_and_writes_nothing() -> None:
    repo = InMemoryArtistMetadataRepository()

    resolved = await enrich_via_spotify(FailingLookup(), repo, [ref("sid-1")])

    assert resolved == set()
    assert await repo.known_provider_ids("spotify", ["sid-1"]) == set()


async def test_empty_refs_make_no_lookup_call() -> None:
    lookup = FakeLookup()

    assert await enrich_via_spotify(lookup, InMemoryArtistMetadataRepository(), []) == set()
    assert lookup.calls == []
```

- [ ] **Step 2: Testlerin FAIL ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_enrichment_fast.py -v`
Expected: FAIL — `ImportError: cannot import name 'SPOTIFY_ID_CONFIDENCE'`

- [ ] **Step 3: Implementasyonu yaz**

`models.py`'de `MatchMethod`'a değer ekle (docstring'e bir satır: doğrudan sağlayıcı ID eşleşmesi, ad aramasından güçlü):

```python
    spotify_id = "spotify_id"
```

`protocols.py`'ye (mevcut `IdentityProvider`/`GenreProvider` deseninde):

```python
class SpotifyLookupProvider(Protocol):
    """Spotify artist ID'sinden Wikidata öğesine (spec 2026-08-15 §4.1)."""

    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]: ...
```

(`from app.services.metadata.wikidata import SpotifyLookupResult` import'u gerekir; döngüsel import oluşursa `if TYPE_CHECKING` bloğuna al.)

`enrichment.py`'ye modül fonksiyonu ve sabit ekle:

```python
# Doğrudan ID eşleşmesi ad eşleşmesinden güçlü kanıt: EXACT_CONFIDENCE'ın (0.95) üstünde.
SPOTIFY_ID_CONFIDENCE = 0.98


async def enrich_via_spotify(
    lookup: SpotifyLookupProvider,
    artists: ArtistMetadataRepository,
    refs: list[ArtistRef],
) -> set[str]:
    """P1902 hızlı yolu: çözülen provider_artist_id kümesini döndürür.

    Batch başarısızlığı İSTİSNA DEĞİL boş küme: kaçaklar MB yoluna düşecek
    (MVP §8.10 — kaynak hatası üretimi düşürmez). Confidence çapraz kontrolü
    uygulanmıyor: ID eşleşmesi adın aksine belirsizlik taşımıyor.
    """
    if not refs:
        return set()
    try:
        results = await lookup.lookup([r.provider_artist_id for r in refs])
    except MetadataUnavailable as exc:
        logger.info("Wikidata hızlı yolu kullanılamadı: %s", exc)
        return set()

    resolved: set[str] = set()
    for ref in refs:
        hit = results.get(ref.provider_artist_id)
        if hit is None or hit.mbid is None:
            # Öğe yok ya da MusicBrainz bağı yok (~%3): MB ad-arama fallback'ine kalır.
            continue
        await artists.save_identity(
            ref,
            ResolvedArtist(
                mbid=hit.mbid,
                name=ref.name,
                match_method=MatchMethod.spotify_id,
                confidence=SPOTIFY_ID_CONFIDENCE,
            ),
        )
        mapped = map_genres(hit.genres)
        await artists.save_metadata(
            ArtistMetadata(
                mbid=hit.mbid,
                name=ref.name,
                tags=mapped.tags,
                raw_genres=hit.genres,
                confidence=mapped.mapped_ratio * SPOTIFY_ID_CONFIDENCE,
                sources=["wikidata"],
                mapping_version=MAPPING_VERSION,
            )
        )
        resolved.add(ref.provider_artist_id)
    return resolved
```

Import'lar: `from app.services.metadata.protocols import GenreProvider, IdentityProvider, SpotifyLookupProvider`.

- [ ] **Step 4: Testlerin PASS ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_enrichment_fast.py tests/test_metadata_enrichment.py -v`
Expected: yeni 7 test + mevcut enrichment testleri PASS (regresyon yok)

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/metadata/ apps/api/tests/test_metadata_enrichment_fast.py
git commit -m "feat(api): enrich_via_spotify - P1902 hizli yol karar kurallari"
```

---

### Task 3: `run_round` hızlı yol entegrasyonu

**Files:**
- Modify: `apps/api/app/services/metadata/enrichment.py` (`run_round`)
- Test: `apps/api/tests/test_metadata_enrichment.py` (mevcut dosyaya ekle)

**Interfaces:**
- Consumes: Task 2'nin `enrich_via_spotify` semantiği (fast_path callable olarak enjekte edilir).
- Produces: `run_round(jobs, enricher, *, batch_size, now=None, fast_path: FastPath | None = None)`; `FastPath = Callable[[list[ArtistRef]], Awaitable[set[str]]]`. Task 4 bunu kullanır. `RoundResult` DEĞİŞMEZ.

- [ ] **Step 1: Failing testleri yaz**

`test_metadata_enrichment.py`'ye ekle (dosyanın mevcut fake'lerini/fixture'larını incele ve aynı deseni izle; işler `InMemoryEnrichmentJobRepository` ile kuyruklanıp claim edilir):

```python
async def test_run_round_fast_path_completes_without_identity_provider() -> None:
    """Hızlı yolun çözdüğü iş MB döngüsüne hiç girmez."""
    jobs = InMemoryEnrichmentJobRepository()
    await jobs.enqueue([ArtistRef(provider="spotify", provider_artist_id="sid-1", name="A")])
    identity = ExplodingIdentityProvider()  # çağrılırsa AssertionError

    async def fast_path(refs: list[ArtistRef]) -> set[str]:
        return {r.provider_artist_id for r in refs}

    result = await run_round(
        jobs,
        ArtistEnricher(identity, FakeGenreProvider({}), InMemoryArtistMetadataRepository()),
        batch_size=5,
        fast_path=fast_path,
    )

    assert result.completed == 1
    assert identity.calls == 0


async def test_run_round_fast_path_miss_falls_back_to_musicbrainz() -> None:
    jobs = InMemoryEnrichmentJobRepository()
    await jobs.enqueue([ArtistRef(provider="spotify", provider_artist_id="sid-1", name="A")])
    identity = FakeIdentityProvider(...)  # dosyadaki mevcut fake; "A" → mbid çözer

    async def fast_path(refs: list[ArtistRef]) -> set[str]:
        return set()

    result = await run_round(
        jobs,
        ArtistEnricher(identity, FakeGenreProvider({}), InMemoryArtistMetadataRepository()),
        batch_size=5,
        fast_path=fast_path,
    )

    assert result.completed == 1  # MB yolundan tamamlandı


async def test_run_round_without_fast_path_behaves_as_before() -> None:
    """fast_path=None → bugünkü davranış birebir (regresyon iddiası)."""
    # Dosyadaki mevcut bir run_round testinin kurgusunu kopyala, fast_path verme,
    # aynı iddiaları koru.
```

`ExplodingIdentityProvider`: `calls` sayacı tutan, `resolve_artist` çağrılınca `raise AssertionError("MB yoluna düşmemeliydi")` yapan küçük sınıf — dosyaya ekle. Mevcut fake'lerin adları farklıysa (dosyayı okuyunca görülecek) onları kullan; davranış iddiaları aynı kalsın.

- [ ] **Step 2: Testlerin FAIL ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_enrichment.py -v -k fast_path`
Expected: FAIL — `run_round() got an unexpected keyword argument 'fast_path'`

- [ ] **Step 3: Implementasyonu yaz**

`enrichment.py` başına tip ekle:

```python
from collections.abc import Awaitable, Callable

FastPath = Callable[[list[ArtistRef]], Awaitable[set[str]]]
```

`run_round` gövdesini şöyle değiştir (claim ve RoundResult aynı kalır):

```python
async def run_round(
    jobs: EnrichmentJobRepository,
    enricher: ArtistEnricher,
    *,
    batch_size: int,
    now: datetime | None = None,
    fast_path: FastPath | None = None,
) -> RoundResult:
    claimed = await jobs.claim(batch_size, now=now)
    if not claimed:
        return RoundResult()

    refs_by_job = {
        job.id: ArtistRef(
            provider=job.provider,
            provider_artist_id=job.provider_entity_id,
            name=job.name_hint,
            provider_genres=job.provider_genres,
        )
        for job in claimed
    }

    # Hızlı yol turun tamamına tek batch: çözülenler MB döngüsüne hiç girmez.
    # Hata durumunda enrich_via_spotify zaten boş küme döndürüyor; buradaki koruma
    # enjekte edilen başka bir fast_path için (MVP §8.10).
    fast_resolved: set[str] = set()
    if fast_path is not None:
        try:
            fast_resolved = await fast_path(list(refs_by_job.values()))
        except MetadataUnavailable:
            fast_resolved = set()

    completed = rescheduled = failed = 0
    for job in claimed:
        ref = refs_by_job[job.id]
        if ref.provider_artist_id in fast_resolved:
            await jobs.complete(job.id)
            completed += 1
            continue
        # ... mevcut try/except MetadataUnavailable gövdesi AYNEN (enrich, backoff,
        # fail, complete) ...

    if fast_resolved:
        logger.info("Hızlı yol çözdü: %s/%s", len(fast_resolved), len(claimed))

    return RoundResult(
        claimed=len(claimed), completed=completed, rescheduled=rescheduled, failed=failed
    )
```

- [ ] **Step 4: Tüm enrichment testlerinin PASS ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_enrichment.py tests/test_metadata_enrichment_fast.py -v`
Expected: PASS, mevcut testler değişmeden

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/metadata/enrichment.py apps/api/tests/test_metadata_enrichment.py
git commit -m "feat(api): run_round hizli yolu once dener, kacaklar MB yoluna duser"
```

---

### Task 4: Worker bağlaması

**Files:**
- Modify: `apps/api/app/services/metadata/worker.py` (`build_worker.one_round`)
- Test: `apps/api/tests/test_metadata_worker.py` (mevcut dosyaya ekle)

**Interfaces:**
- Consumes: Task 1 `WikidataSpotifyProvider`, Task 2 `enrich_via_spotify`, Task 3 `run_round(fast_path=...)`.
- Produces: davranış değişikliği — worker turu hızlı yolu kullanır. Dış imza değişmez.

- [ ] **Step 1: `build_worker`'ı güncelle**

`one_round` içinde (mevcut `enricher` kurulumunun yanına):

```python
    # Hızlı yol sağlayıcısı işçi ömrü boyunca paylaşılıyor (bucket ile aynı gerekçe).
    spotify_lookup = WikidataSpotifyProvider(batch_size=batch_size, prefer_ipv4=prefer_ipv4)
```

(bu satır `one_round`'un DIŞINDA, `bucket` tanımının yanında) ve `one_round` içinde:

```python
            artists_repo = SqlArtistMetadataRepository(session)
            enricher = ArtistEnricher(
                MusicBrainzIdentityProvider(contact, bucket=bucket, prefer_ipv4=prefer_ipv4),
                WikidataGenreProvider(batch_size=batch_size, prefer_ipv4=prefer_ipv4),
                artists_repo,
            )

            async def fast(refs: list[ArtistRef]) -> set[str]:
                return await enrich_via_spotify(spotify_lookup, artists_repo, refs)

            result = await run_round(
                SqlEnrichmentJobRepository(session), enricher, batch_size=batch_size,
                fast_path=fast,
            )
```

Import'lar: `enrich_via_spotify`, `WikidataSpotifyProvider`, `ArtistRef`.

- [ ] **Step 2: Mevcut worker testlerinin geçtiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_worker.py -v`
Expected: PASS (worker testleri `run_round`/`recover_stale` enjekte ettiği için `build_worker` değişikliğinden etkilenmez; etkilenen varsa güncelle)

- [ ] **Step 3: Commit**

```bash
git add apps/api/app/services/metadata/worker.py apps/api/tests/test_metadata_worker.py
git commit -m "feat(api): worker turu P1902 hizli yolunu kullaniyor"
```

---

### Task 5: JIT zenginleştirme — üretim anında tamamlama

**Files:**
- Create: `apps/api/app/services/metadata/jit.py`
- Modify: `apps/api/app/core/config.py` (`jit_enrichment_enabled: bool = True`)
- Modify: `apps/api/app/api/dependencies.py` (`WikidataLookupDep`)
- Modify: `apps/api/app/api/v1/generations.py`
- Modify: `apps/api/tests/conftest.py` (`JIT_ENRICHMENT_ENABLED=false` — mevcut env bayrağı deseniyle, app import'undan önce)
- Test: `apps/api/tests/test_metadata_jit.py` (yeni), `apps/api/tests/test_generations.py` (JIT endpoint testi ekle)

**Interfaces:**
- Consumes: Task 2 `enrich_via_spotify`, `SpotifyLookupProvider`; mevcut `ArtistMetadataRepoDep`, `SettingsDep`, `collect_artist_refs` çıktısı `refs`.
- Produces: `jit.py::JIT_BUDGET_SECONDS = 4.0`, `JIT_MAX_ARTISTS = 50`, `async jit_enrich(refs: list[ArtistRef], artists: ArtistMetadataRepository, *, lookup: SpotifyLookupProvider | None) -> set[str]`; `dependencies.py::WikidataLookupDep` (`WikidataSpotifyProvider | None`).

- [ ] **Step 1: Failing testleri yaz**

`apps/api/tests/test_metadata_jit.py`:

```python
"""JIT zenginleştirme: bütçeli, hatası yutulan, best-effort (spec 2026-08-15 §4.4)."""

from __future__ import annotations

import asyncio

from app.repositories.memory import InMemoryArtistMetadataRepository
from app.services.metadata.jit import JIT_MAX_ARTISTS, jit_enrich
from app.services.metadata.models import ArtistRef
from app.services.metadata.wikidata import SpotifyLookupResult


def refs(count: int) -> list[ArtistRef]:
    return [
        ArtistRef(provider="spotify", provider_artist_id=f"sid-{i}", name=f"A{i}")
        for i in range(count)
    ]


class FakeLookup:
    def __init__(self, results=None, delay: float = 0.0) -> None:
        self._results = results or {}
        self._delay = delay
        self.seen: list[str] = []

    async def lookup(self, spotify_ids):
        self.seen.extend(spotify_ids)
        if self._delay:
            await asyncio.sleep(self._delay)
        return self._results


async def test_resolves_and_persists() -> None:
    repo = InMemoryArtistMetadataRepository()
    lookup = FakeLookup({"sid-0": SpotifyLookupResult(mbid="m0", genres=["jazz"])})

    resolved = await jit_enrich(refs(1), repo, lookup=lookup)

    assert resolved == {"sid-0"}
    assert "sid-0" in await repo.tags_by_provider_id("spotify", ["sid-0"])


async def test_caps_at_max_artists() -> None:
    lookup = FakeLookup()

    await jit_enrich(refs(JIT_MAX_ARTISTS + 20), InMemoryArtistMetadataRepository(), lookup=lookup)

    assert len(lookup.seen) == JIT_MAX_ARTISTS


async def test_none_lookup_is_noop() -> None:
    assert await jit_enrich(refs(3), InMemoryArtistMetadataRepository(), lookup=None) == set()


async def test_timeout_returns_empty(monkeypatch) -> None:
    monkeypatch.setattr("app.services.metadata.jit.JIT_BUDGET_SECONDS", 0.01)
    lookup = FakeLookup(delay=0.5)

    resolved = await jit_enrich(refs(1), InMemoryArtistMetadataRepository(), lookup=lookup)

    assert resolved == set()
```

`test_generations.py`'ye endpoint testi ekle (dosyanın mevcut fixture'larını — fake catalog, fake interpreter, auth override — incele ve aynı kurguyu kullan):

```python
async def test_generation_jit_enriches_untagged_artists(...) -> None:
    """Etiketsiz profil sanatçısı JIT ile etiketlenir ve motor etiketli aday görür.

    Kurgu: snapshot'ta sanatçı var, artist_metadata boş; WikidataLookupDep override'ı
    FakeLookup (Task 5 test sınıfı) döndürür. POST /generations sonrası:
    - repo'da sanatçının etiketi kalıcı (tags_by_provider_id boş değil)
    - yanıt 201 (JIT üretimi düşürmedi)
    """


async def test_generation_survives_jit_lookup_failure(...) -> None:
    """WikidataLookupDep override'ı MetadataUnavailable fırlatan lookup döndürür;
    üretim yine 201 döner (best-effort)."""
```

- [ ] **Step 2: Testlerin FAIL ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_jit.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.metadata.jit'`

- [ ] **Step 3: Implementasyonu yaz**

`app/services/metadata/jit.py`:

```python
"""Üretim anında JIT zenginleştirme (spec 2026-08-15 §4.4).

"Bağlan → hemen üret" akışında worker'a yetişme şansı tanımadan üretim yapılırsa
prompt'un dokunabileceği etiket yok. Bu modül eksikleri best-effort tamamlar:
bütçesi sabit, hatası yutulur, üretimi asla düşürmez.
"""

from __future__ import annotations

import asyncio
import logging

from app.repositories.protocols import ArtistMetadataRepository
from app.services.metadata.enrichment import enrich_via_spotify
from app.services.metadata.models import ArtistRef
from app.services.metadata.protocols import SpotifyLookupProvider

logger = logging.getLogger(__name__)

JIT_BUDGET_SECONDS = 4.0
# Profil ~70-150 sanatçı taşıyabilir; affinity sıralı ilk 50 aday havuzunu domine eden
# sanatçıları kapsar, kalanı worker bitirir.
JIT_MAX_ARTISTS = 50


async def jit_enrich(
    refs: list[ArtistRef],
    artists: ArtistMetadataRepository,
    *,
    lookup: SpotifyLookupProvider | None,
) -> set[str]:
    """Çözülen provider_artist_id kümesi. Her hata yolu boş küme + INFO log."""
    trimmed = refs[:JIT_MAX_ARTISTS]
    if lookup is None or not trimmed:
        return set()
    try:
        return await asyncio.wait_for(
            enrich_via_spotify(lookup, artists, trimmed), timeout=JIT_BUDGET_SECONDS
        )
    except TimeoutError:
        # Zaman aşımında yarım yazım olabilir (kimlik yazılmış, metadata yazılmamış);
        # zararsız — save_* idempotent, worker aynı sanatçıyı sonra tamamlar.
        logger.info("JIT zenginleştirme zaman bütçesini aştı: %s sanatçı", len(trimmed))
        return set()
```

`config.py`'ye (LLM bloğunun yanına): `jit_enrichment_enabled: bool = True`

`dependencies.py`'ye (dosyanın mevcut `*Dep` desenini izle):

```python
def get_wikidata_lookup(settings: SettingsDep) -> WikidataSpotifyProvider | None:
    # Test suite'i bayrağı kapatıyor (conftest): ağa sessizce çıkan test olmasın.
    if not settings.jit_enrichment_enabled:
        return None
    return WikidataSpotifyProvider(prefer_ipv4=settings.prefer_ipv4_egress)


WikidataLookupDep = Annotated[WikidataSpotifyProvider | None, Depends(get_wikidata_lookup)]
```

`conftest.py`: mevcut env bayrakları nerede kapatılıyorsa oraya `JIT_ENRICHMENT_ENABLED=false` ekle (app import'undan ÖNCE — 2C'nin dersi).

`generations.py::create_generation`: imzaya `wikidata_lookup: WikidataLookupDep` ekle; `confidence_by_artist` yüklendikten sonra, `generation_id` satırından önce:

```python
    # Etiketsiz sanatçıları best-effort tamamla: taze hesapta worker'a yetişme şansı
    # tanımadan üretim yapılırsa prompt'un dokunabileceği etiket kalmıyor (spec §4.4).
    missing = [ref for ref in refs if ref.provider_artist_id not in tags_by_artist]
    if missing and wikidata_lookup is not None:
        resolved = await jit_enrich(missing, artists_repo, lookup=wikidata_lookup)
        if resolved:
            ids = sorted(resolved)
            tags_by_artist.update(await artists_repo.tags_by_provider_id(PROVIDER, ids))
            confidence_by_artist.update(
                await artists_repo.confidence_by_provider_id(PROVIDER, ids)
            )
```

- [ ] **Step 4: Testlerin PASS ettiğini doğrula**

Run: `uv run python -m pytest tests/test_metadata_jit.py tests/test_generations.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/metadata/jit.py apps/api/app/core/config.py apps/api/app/api/dependencies.py apps/api/app/api/v1/generations.py apps/api/tests/
git commit -m "feat(api): uretim aninda JIT zenginlestirme - etiketsiz sanatcilar best-effort tamamlaniyor"
```

---

### Task 6: `tagged_candidate_ratio` görünürlüğü

**Files:**
- Modify: `apps/api/app/services/generation/pipeline.py`
- Modify: `apps/api/app/api/v1/generations.py` (`_LOGGED_METADATA_KEYS`)
- Test: `apps/api/tests/test_generation_pipeline.py` (mevcut dosyaya ekle)

**Interfaces:**
- Consumes: `pipeline.run` mevcut akışı.
- Produces: `PipelineResult.metadata["tagged_candidate_ratio"]` (float, 3 hane; aday yoksa alan yok).

- [ ] **Step 1: Failing testi yaz**

`test_generation_pipeline.py`'ye ekle (dosyanın mevcut fake catalog/fixture desenini kullan):

```python
async def test_metadata_reports_tagged_candidate_ratio(...) -> None:
    """4 adayın 1'i etiketli → 0.25. Bu haftaki teşhisi ('prompt neden etkisiz')
    loglardan görünür kılan alan."""
    # Kurgu: tags_by_artist yalnızca bir sanatçı için dolu; fake catalog 4 farklı
    # sanatçıdan 4 parça döndürür.
    result = await run(catalog, snapshots, tags_by_artist, confidence_by_artist, intent)
    assert result.metadata["tagged_candidate_ratio"] == 0.25


async def test_no_candidates_omits_ratio(...) -> None:
    # Fake catalog hiçbir kaynaktan parça döndürmez.
    result = await run(catalog, snapshots, tags_by_artist, confidence_by_artist, intent)
    assert "tagged_candidate_ratio" not in result.metadata
```

- [ ] **Step 2: FAIL doğrula**

Run: `uv run python -m pytest tests/test_generation_pipeline.py -v -k ratio`
Expected: FAIL — `KeyError: 'tagged_candidate_ratio'`

- [ ] **Step 3: Implementasyonu yaz**

`pipeline.py::run` içinde, `metadata.update(collection.stats)` satırından sonra:

```python
    if candidates:
        tagged = sum(1 for c in candidates if c.tags)
        # Prompt'un skora tek dokunma noktası etiketler; bu oran düşükken "prompt
        # önemsenmiyor" şikâyeti kaçınılmaz (2026-08-15 teşhisi). Loglanabilir olsun.
        metadata["tagged_candidate_ratio"] = round(tagged / len(candidates), 3)
```

`generations.py::_LOGGED_METADATA_KEYS` tuple'ına `"tagged_candidate_ratio"` ekle.

- [ ] **Step 4: PASS doğrula**

Run: `uv run python -m pytest tests/test_generation_pipeline.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/generation/pipeline.py apps/api/app/api/v1/generations.py apps/api/tests/test_generation_pipeline.py
git commit -m "feat(api): tagged_candidate_ratio hat metadata'sina ve loga eklendi"
```

---

### Task 7: Süpürme durumu — model, migration, repo

**Files:**
- Modify: `apps/api/app/services/metadata/models.py` (`SweepState`)
- Modify: `apps/api/app/models/metadata.py` (`WikidataSweepState` ORM)
- Create: `apps/api/migrations/versions/0006_wikidata_sweep_state.py`
- Modify: `apps/api/app/repositories/protocols.py`, `memory.py`, `sql.py`
- Test: `apps/api/tests/test_repositories_sweep.py` (yeni; memory testleri koşulsuz, SQL testleri `TEST_DATABASE_URL` kapılı — mevcut SQL testi dosyalarının desenini izle)

**Interfaces:**
- Produces: `models.py::SweepState(last_completed_at: datetime | None, current_slice: int | None, rows_upserted: int)` (frozen dataclass); `SweepStateRepository` Protocol: `async get() -> SweepState` (satır yoksa varsayılanla oluşturur), `async save(state: SweepState) -> None`; `InMemorySweepStateRepository`, `SqlSweepStateRepository`. Task 8-9 bunları kullanır.

- [ ] **Step 1: Failing testleri yaz**

```python
"""Süpürme durumu deposu: tek satır, oluştur-oku-güncelle."""

from __future__ import annotations

from datetime import UTC, datetime

from app.repositories.memory import InMemorySweepStateRepository
from app.services.metadata.models import SweepState


async def test_get_creates_default_row() -> None:
    repo = InMemorySweepStateRepository()

    state = await repo.get()

    assert state == SweepState(last_completed_at=None, current_slice=None, rows_upserted=0)


async def test_save_then_get_roundtrip() -> None:
    repo = InMemorySweepStateRepository()
    moment = datetime(2026, 8, 15, tzinfo=UTC)

    await repo.save(SweepState(last_completed_at=moment, current_slice=17, rows_upserted=1234))

    assert await repo.get() == SweepState(
        last_completed_at=moment, current_slice=17, rows_upserted=1234
    )
```

SQL karşılıkları: mevcut SQL entegrasyon test dosyasının (`TEST_DATABASE_URL` skipif deseni) içinde aynı iki iddia.

- [ ] **Step 2: FAIL doğrula**

Run: `uv run python -m pytest tests/test_repositories_sweep.py -v`
Expected: FAIL — ImportError

- [ ] **Step 3: Implementasyonu yaz**

`services/metadata/models.py`:

```python
@dataclass(frozen=True)
class SweepState:
    """Wikidata süpürmesinin kaldığı yer (spec 2026-08-15 §4.6). Tek satır."""

    last_completed_at: datetime | None
    current_slice: int | None
    rows_upserted: int
```

(`from datetime import datetime` import'u gerekir.)

`app/models/metadata.py`'ye ORM sınıfı (dosyadaki mevcut sınıfların sütun stilini birebir izle):

```python
class WikidataSweepState(Base):
    """Süpürme ilerlemesi; tek satır (id=1). Yarım kalan tur current_slice'tan sürer."""

    __tablename__ = "wikidata_sweep_state"

    id: Mapped[int] = mapped_column(primary_key=True)
    last_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_slice: Mapped[int | None] = mapped_column(nullable=True)
    rows_upserted: Mapped[int] = mapped_column(nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
```

Migration `0006_wikidata_sweep_state.py`: `0005_faz2d_catalog_matches.py`'yi aç, revision/down_revision zincirini ve dosya iskeletini kopyala; `upgrade()` tabloyu oluşturur, `downgrade()` düşürür. Sonra: `uv run alembic check` (veya proje kökünden `pnpm api:migrate:check`).

`repositories/protocols.py`:

```python
class SweepStateRepository(Protocol):
    """Wikidata süpürmesinin tek satırlık ilerleme durumu."""

    async def get(self) -> SweepState:
        """Satır yoksa varsayılanla oluşturur ve döndürür."""
        ...

    async def save(self, state: SweepState) -> None: ...
```

`memory.py`:

```python
class InMemorySweepStateRepository:
    def __init__(self) -> None:
        self._state = SweepState(last_completed_at=None, current_slice=None, rows_upserted=0)

    async def get(self) -> SweepState:
        return self._state

    async def save(self, state: SweepState) -> None:
        self._state = state
```

`sql.py`: `SqlSweepStateRepository` — `get()`: `INSERT ... ON CONFLICT (id) DO NOTHING` (id=1) + SELECT; `save()`: `UPDATE ... WHERE id=1`; ikisi de `await self.session.commit()`. Dosyadaki diğer repo sınıflarının stiliyle.

- [ ] **Step 4: PASS + migration turu doğrula**

Run: `uv run python -m pytest tests/test_repositories_sweep.py -v && uv run alembic check`
Expected: memory testleri PASS, SQL testleri skipped, alembic temiz

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/metadata/models.py apps/api/app/models/metadata.py apps/api/migrations/versions/0006_wikidata_sweep_state.py apps/api/app/repositories/ apps/api/tests/
git commit -m "feat(api): wikidata_sweep_state tablosu ve deposu (migration 0006)"
```

---

### Task 8: `WikidataSweeper` — dilimli süpürme mantığı

**Files:**
- Create: `apps/api/app/services/metadata/sweep.py`
- Test: `apps/api/tests/test_metadata_sweep.py` (yeni)

**Interfaces:**
- Consumes: Task 1 `WikidataSpotifyProvider.sweep_slice` / `SweepRow`, Task 2 `SPOTIFY_ID_CONFIDENCE` + yazım formülü, Task 7 `SweepState` / `SweepStateRepository`.
- Produces: `WikidataSweeper.__init__(provider, *, interval_days: int, query_interval_seconds: float, max_artists: int, sleeper=asyncio.sleep, clock=time.monotonic)`; `async advance_if_due(state_repo: SweepStateRepository, artists: ArtistMetadataRepository, *, now: datetime | None = None) -> bool` — bir dilim işlediyse True. Task 9 kullanır.

- [ ] **Step 1: Failing testleri yaz**

```python
"""Wikidata süpürmesi: dilim ilerletme, vade, tavan, hata soğuması (spec §4.6)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.repositories.memory import (
    InMemoryArtistMetadataRepository,
    InMemorySweepStateRepository,
)
from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import SweepState
from app.services.metadata.sweep import (
    _MAX_CONSECUTIVE_FAILURES,
    _SLICE_COUNT,
    WikidataSweeper,
)
from app.services.metadata.wikidata import SweepRow

NOW = datetime(2026, 8, 15, 12, 0, tzinfo=UTC)


class FakeProvider:
    def __init__(self, rows_by_prefix=None, failing: bool = False) -> None:
        self._rows = rows_by_prefix or {}
        self._failing = failing
        self.prefixes: list[str] = []

    async def sweep_slice(self, prefix: str) -> list[SweepRow]:
        self.prefixes.append(prefix)
        if self._failing:
            raise MetadataUnavailable("429")
        return self._rows.get(prefix, [])


def sweeper(provider, **overrides) -> WikidataSweeper:
    async def no_sleep(_): ...

    clock_value = [0.0]

    def clock() -> float:
        clock_value[0] += 100.0  # her okuma pacing penceresini geçmiş sayılır
        return clock_value[0]

    defaults = dict(
        interval_days=7, query_interval_seconds=10.0, max_artists=500_000,
        sleeper=no_sleep, clock=clock,
    )
    return WikidataSweeper(provider, **{**defaults, **overrides})


async def test_first_advance_processes_slice_zero_and_writes() -> None:
    row = SweepRow(spotify_id="0abc", name="Artist", mbid="m1", genres=["jazz"])
    provider = FakeProvider({"0": [row]})
    state_repo, artists = InMemorySweepStateRepository(), InMemoryArtistMetadataRepository()

    assert await sweeper(provider).advance_if_due(state_repo, artists, now=NOW) is True

    state = await state_repo.get()
    assert state.current_slice == 1
    assert state.rows_upserted == 1
    assert (await artists.get_metadata("m1")) is not None
    assert "0abc" in await artists.tags_by_provider_id("spotify", ["0abc"])


async def test_last_slice_completes_round() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(SweepState(last_completed_at=None, current_slice=_SLICE_COUNT - 1, rows_upserted=5))

    await sweeper(FakeProvider()).advance_if_due(state_repo, InMemoryArtistMetadataRepository(), now=NOW)

    state = await state_repo.get()
    assert state.current_slice is None
    assert state.last_completed_at == NOW


async def test_not_due_when_recent_and_no_partial_round() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(SweepState(last_completed_at=NOW - timedelta(days=1), current_slice=None, rows_upserted=5))
    provider = FakeProvider()

    assert await sweeper(provider).advance_if_due(state_repo, InMemoryArtistMetadataRepository(), now=NOW) is False
    assert provider.prefixes == []


async def test_due_when_stale() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(SweepState(last_completed_at=NOW - timedelta(days=8), current_slice=None, rows_upserted=5))

    assert await sweeper(FakeProvider()).advance_if_due(state_repo, InMemoryArtistMetadataRepository(), now=NOW) is True


async def test_partial_round_resumes_even_if_recent() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(SweepState(last_completed_at=NOW - timedelta(hours=1), current_slice=30, rows_upserted=5))
    provider = FakeProvider()

    await sweeper(provider).advance_if_due(state_repo, InMemoryArtistMetadataRepository(), now=NOW)

    assert provider.prefixes == [chr(ord("U"))]  # _ALPHABET[30] — implementasyondaki alfabeyle doğrula


async def test_cap_stops_and_marks_round_complete() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(SweepState(last_completed_at=None, current_slice=10, rows_upserted=99))
    provider = FakeProvider()

    result = await sweeper(provider, max_artists=50).advance_if_due(
        state_repo, InMemoryArtistMetadataRepository(), now=NOW
    )

    assert result is False
    assert provider.prefixes == []
    assert (await state_repo.get()).last_completed_at == NOW  # her boş turda WARNING basmasın


async def test_consecutive_failures_trigger_cooldown() -> None:
    provider = FakeProvider(failing=True)
    s = sweeper(provider)
    state_repo, artists = InMemorySweepStateRepository(), InMemoryArtistMetadataRepository()

    for _ in range(_MAX_CONSECUTIVE_FAILURES):
        assert await s.advance_if_due(state_repo, artists, now=NOW) is False

    calls_before = len(provider.prefixes)
    assert await s.advance_if_due(state_repo, artists, now=NOW) is False  # soğumada
    assert len(provider.prefixes) == calls_before  # sorgu atılmadı
```

Not — `test_partial_round_resumes_even_if_recent` içindeki beklenen prefix: `_ALPHABET[30]`'u implementasyondan içe aktarıp `provider.prefixes == [_ALPHABET[30]]` diye yaz; harf tahmin etme.

- [ ] **Step 2: FAIL doğrula**

Run: `uv run python -m pytest tests/test_metadata_sweep.py -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: Implementasyonu yaz**

`app/services/metadata/sweep.py`:

```python
"""Haftalık Wikidata süpürmesi (spec 2026-08-15 §4.6).

P1902+P434+P136 taşıyan tüm sanatçıları 62 dilimde (Spotify ID ilk karakteri, base62)
yerel cache'e indirir. WDQS agresif limitleyebiliyor (canlı ölçüm 2026-08-15: 429,
"1 req/min"): tempo yapılandırılabilir, art arda hata soğumaya geçirir, ilerleme
`wikidata_sweep_state`'te — süreç ölse de kaldığı dilimden sürer.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

from app.repositories.protocols import ArtistMetadataRepository, SweepStateRepository
from app.services.metadata.enrichment import SPOTIFY_ID_CONFIDENCE
from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    MatchMethod,
    ResolvedArtist,
    SweepState,
)
from app.services.metadata.ontology import MAPPING_VERSION, map_genres
from app.services.metadata.wikidata import SweepRow, WikidataSpotifyProvider

logger = logging.getLogger(__name__)

# Spotify ID'leri base62; ilk karakter 62 dilim verir. Dilim sırası alfabedeki sıra.
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_SLICE_COUNT = len(_ALPHABET)

# Aynı dilim art arda bu kadar kez başarısız olursa 62 alt dilime bölünür: büyük
# dilimler WDQS'in 60 sn sorgu tavanına takılabiliyor.
_SUBDIVIDE_AFTER = 2

# Art arda bu kadar advance başarısız olursa soğumaya geçilir: WDQS kesintisinde
# her boşta kalma anında yeniden vurmanın anlamı yok.
_MAX_CONSECUTIVE_FAILURES = 5
FAILURE_COOLDOWN_SECONDS = 3600.0


class WikidataSweeper:
    """Dilim dilim ilerleyen süpürücü. Repo'lar çağrı başına verilir (session tur
    başına açılıyor — worker'ın `one_round` deseni); sayaçlar örnekte yaşar."""

    def __init__(
        self,
        provider: WikidataSpotifyProvider,
        *,
        interval_days: int,
        query_interval_seconds: float,
        max_artists: int,
        sleeper=asyncio.sleep,
        clock=time.monotonic,
    ) -> None:
        self._provider = provider
        self._interval = timedelta(days=interval_days)
        self._query_interval = query_interval_seconds
        self._max_artists = max_artists
        self._sleep = sleeper
        self._clock = clock
        self._slice_failures = 0
        self._consecutive_failures = 0
        self._cooldown_until = 0.0
        self._last_query_at: float | None = None

    def _due(self, state: SweepState, now: datetime) -> bool:
        if self._clock() < self._cooldown_until:
            return False
        if state.current_slice is not None:
            return True  # yarım kalmış tur her zaman sürdürülür
        if state.last_completed_at is None:
            return True
        return now - state.last_completed_at >= self._interval

    async def advance_if_due(
        self,
        state_repo: SweepStateRepository,
        artists: ArtistMetadataRepository,
        *,
        now: datetime | None = None,
    ) -> bool:
        moment = now or datetime.now(UTC)
        state = await state_repo.get()
        if not self._due(state, moment):
            return False

        if state.rows_upserted >= self._max_artists:
            logger.warning(
                "Süpürme tavanında: %s satır ≥ %s. Tur kapatıldı.",
                state.rows_upserted,
                self._max_artists,
            )
            # Tavana çarpan tur tamamlanmış sayılır: her boşta kalmada WARNING basılmasın.
            await state_repo.save(
                SweepState(
                    last_completed_at=moment, current_slice=None,
                    rows_upserted=state.rows_upserted,
                )
            )
            return False

        index = state.current_slice or 0
        try:
            rows = await self._fetch_slice(_ALPHABET[index])
        except MetadataUnavailable as exc:
            self._slice_failures += 1
            self._consecutive_failures += 1
            logger.info("Süpürme dilimi başarısız: %s (%s)", _ALPHABET[index], exc)
            if self._consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
                self._cooldown_until = self._clock() + FAILURE_COOLDOWN_SECONDS
                self._consecutive_failures = 0
                logger.warning("Süpürme art arda başarısız; %s sn soğuma", FAILURE_COOLDOWN_SECONDS)
            return False

        self._consecutive_failures = 0
        self._slice_failures = 0
        for row in rows:
            await self._write(artists, row)

        next_index = index + 1
        if next_index >= _SLICE_COUNT:
            await state_repo.save(
                SweepState(
                    last_completed_at=moment, current_slice=None,
                    rows_upserted=state.rows_upserted + len(rows),
                )
            )
            logger.info("Süpürme turu tamamlandı: toplam %s satır", state.rows_upserted + len(rows))
        else:
            await state_repo.save(
                SweepState(
                    last_completed_at=state.last_completed_at, current_slice=next_index,
                    rows_upserted=state.rows_upserted + len(rows),
                )
            )
        return True

    async def _fetch_slice(self, prefix: str) -> list[SweepRow]:
        if self._slice_failures >= _SUBDIVIDE_AFTER:
            return await self._fetch_subdivided(prefix)
        await self._pace()
        return await self._provider.sweep_slice(prefix)

    async def _fetch_subdivided(self, prefix: str) -> list[SweepRow]:
        """Dilim iki kez başarısız oldu: 62 alt dilime böl; batan alt dilim atlanır
        (idempotent upsert — kaçan satırları bir sonraki haftalık tur toplar)."""
        rows: list[SweepRow] = []
        for ch in _ALPHABET:
            await self._pace()
            try:
                rows.extend(await self._provider.sweep_slice(prefix + ch))
            except MetadataUnavailable:
                logger.warning("Alt dilim atlandı: %s", prefix + ch)
        return rows

    async def _pace(self) -> None:
        if self._last_query_at is not None:
            elapsed = self._clock() - self._last_query_at
            if elapsed < self._query_interval:
                await self._sleep(self._query_interval - elapsed)
        self._last_query_at = self._clock()

    async def _write(self, artists: ArtistMetadataRepository, row: SweepRow) -> None:
        # Hızlı yolla (enrich_via_spotify) birebir aynı satırlar: iki yol idempotent
        # kesişir, hangisinin önce yazdığı fark etmez.
        ref = ArtistRef(provider="spotify", provider_artist_id=row.spotify_id, name=row.name)
        await artists.save_identity(
            ref,
            ResolvedArtist(
                mbid=row.mbid, name=row.name,
                match_method=MatchMethod.spotify_id, confidence=SPOTIFY_ID_CONFIDENCE,
            ),
        )
        mapped = map_genres(row.genres)
        await artists.save_metadata(
            ArtistMetadata(
                mbid=row.mbid, name=row.name, tags=mapped.tags, raw_genres=row.genres,
                confidence=mapped.mapped_ratio * SPOTIFY_ID_CONFIDENCE,
                sources=["wikidata"], mapping_version=MAPPING_VERSION,
            )
        )
```

- [ ] **Step 4: PASS doğrula**

Run: `uv run python -m pytest tests/test_metadata_sweep.py -v`
Expected: 8 test PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/metadata/sweep.py apps/api/tests/test_metadata_sweep.py
git commit -m "feat(api): WikidataSweeper - dilimli, 429-toleransli, kaldigi yerden devam eden supurme"
```

---

### Task 9: Süpürmenin worker'a bağlanması + config

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `apps/api/app/services/metadata/worker.py`
- Modify: `apps/api/.env.example`
- Test: `apps/api/tests/test_metadata_worker.py` (mevcut dosyaya ekle)

**Interfaces:**
- Consumes: Task 8 `WikidataSweeper`, Task 7 `SqlSweepStateRepository`.
- Produces: `EnrichmentWorker.__init__` yeni opsiyonel parametre `idle_hook: Callable[[], Awaitable[bool]] | None = None`; config alanları `wikidata_sweep_enabled: bool = False`, `wikidata_sweep_interval_days: int = 7`, `wikidata_sweep_query_interval_seconds: float = 10.0`, `wikidata_sweep_max_artists: int = 500_000`.

- [ ] **Step 1: Failing testleri yaz**

`test_metadata_worker.py`'ye ekle (dosyanın mevcut stop-event/sleeper desenini izle):

```python
async def test_idle_hook_runs_when_queue_empty() -> None:
    """Kuyruk boş → idle_hook çağrılır; hook iş yaptıysa (True) uyunmaz."""
    hook_calls: list[int] = []
    sleeps: list[float] = []
    stop = asyncio.Event()

    async def empty_round() -> int:
        if hook_calls:
            stop.set()
        return 0

    async def hook() -> bool:
        hook_calls.append(1)
        return True

    async def sleeper(seconds: float) -> None:
        sleeps.append(seconds)

    worker = EnrichmentWorker(
        run_round=empty_round, recover_stale=_noop_recover,
        idle_hook=hook, sleeper=sleeper,
    )
    await worker.run_forever(stop)

    assert hook_calls  # hook çalıştı
    assert sleeps == []  # iş yapıldıysa idle uykusu atlanır


async def test_idle_hook_false_still_sleeps() -> None:
    # hook False döndürür → idle_sleep uygulanır (aynı kurgu, hook False; sleeps dolu).


async def test_queue_work_skips_idle_hook() -> None:
    # run_round > 0 döndürürken hook hiç çağrılmaz.


async def test_idle_hook_error_does_not_kill_worker() -> None:
    # hook RuntimeError fırlatır; döngü devam eder (ikinci turda stop set edilir).
```

- [ ] **Step 2: FAIL doğrula**

Run: `uv run python -m pytest tests/test_metadata_worker.py -v -k idle_hook`
Expected: FAIL — `unexpected keyword argument 'idle_hook'`

- [ ] **Step 3: Implementasyonu yaz**

`config.py` (metadata bloğuna):

```python
    # --- Wikidata süpürmesi (spec 2026-08-15 §4.6) ---
    # Varsayılan KAPALI: WDQS agresif limitleyebiliyor (canlı ölçüm 2026-08-15);
    # ilk koşu gözetimli yapılıp ölçülecek, production'a bilinçli açılır.
    wikidata_sweep_enabled: bool = False
    wikidata_sweep_interval_days: int = 7
    wikidata_sweep_query_interval_seconds: float = 10.0
    wikidata_sweep_max_artists: int = 500_000
```

`worker.py::EnrichmentWorker`: `__init__`'e `idle_hook: Callable[[], Awaitable[bool]] | None = None` ekle (`self._idle_hook = idle_hook`); döngüde:

```python
            if handled == 0 and not stop.is_set():
                worked = False
                if self._idle_hook is not None:
                    try:
                        worked = await self._idle_hook()
                    except asyncio.CancelledError:
                        raise
                    except Exception:  # noqa: BLE001
                        # Süpürme hatası kuyruk işçisini durduramaz.
                        logger.exception("Boşta kalma görevi hata verdi")
                if not worked:
                    await self._sleep(self._idle_sleep)
```

`build_worker` sonuna (return'den önce):

```python
    sweeper: WikidataSweeper | None = None
    if settings.wikidata_sweep_enabled:
        sweeper = WikidataSweeper(
            WikidataSpotifyProvider(prefer_ipv4=prefer_ipv4),
            interval_days=settings.wikidata_sweep_interval_days,
            query_interval_seconds=settings.wikidata_sweep_query_interval_seconds,
            max_artists=settings.wikidata_sweep_max_artists,
        )

    async def idle_tick() -> bool:
        maker = get_sessionmaker()
        if sweeper is None or maker is None:
            return False
        async with maker() as session:
            return await sweeper.advance_if_due(
                SqlSweepStateRepository(session), SqlArtistMetadataRepository(session)
            )

    return EnrichmentWorker(
        run_round=one_round,
        recover_stale=recover,
        idle_hook=idle_tick if sweeper is not None else None,
    )
```

`.env.example`: dört süpürme değişkeni + `JIT_ENRICHMENT_ENABLED` yorumlu satırlarla eklenir (dosyanın mevcut biçimiyle).

- [ ] **Step 4: PASS doğrula**

Run: `uv run python -m pytest tests/test_metadata_worker.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/core/config.py apps/api/app/services/metadata/worker.py apps/api/.env.example apps/api/tests/test_metadata_worker.py
git commit -m "feat(api): supurme worker'in bosta kalma anlarina baglandi (bayrak kapali)"
```

---

### Task 10: Doğrulama, canlı golden ve ROADMAP

**Files:**
- Create: `apps/api/tests/test_wikidata_live.py` (env-gated canlı probe)
- Modify: `docs/ROADMAP.md`

- [ ] **Step 1: Canlı golden testi yaz**

```python
"""Canlı Wikidata kapsam probu. Yalnızca TEST_WIKIDATA_LIVE=1 ile koşar (CI'da koşmaz).

2026-08-15 ölçümü: 100 gerçek sanatçıda P1902 %73, MBID+genre %66. Bu test dış
sözleşmenin (P1902/P434/P136 şekli) yaşadığını doğrular, oranı değil.
"""

from __future__ import annotations

import os

import pytest

from app.services.metadata.wikidata import WikidataSpotifyProvider

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_WIKIDATA_LIVE") != "1",
    reason="canlı Wikidata testi: TEST_WIKIDATA_LIVE=1 ile açılır",
)

# Radiohead — Wikidata'da P1902/P434/P136 üçü de dolu, kalıcı bir örnek.
RADIOHEAD_SPOTIFY_ID = "4Z8W4fKeB5YxbusRsdQVPb"


async def test_lookup_contract_alive() -> None:
    result = await WikidataSpotifyProvider().lookup([RADIOHEAD_SPOTIFY_ID])

    hit = result.get(RADIOHEAD_SPOTIFY_ID)
    assert hit is not None, "P1902 eşleşmesi gelmedi: sözleşme değişmiş olabilir"
    assert hit.mbid, "P434 gelmedi"
    assert hit.genres, "P136 gelmedi"
```

Run: `uv run python -m pytest tests/test_wikidata_live.py -v` → skipped (bayraksız);
`TEST_WIKIDATA_LIVE=1 uv run python -m pytest tests/test_wikidata_live.py -v` → PASS (WDQS o an 429'luyorsa `MetadataUnavailable` görülebilir; bir kez yeniden dene).

- [ ] **Step 2: Tam doğrulama**

Run (apps/api içinde): `uv run python -m pytest && uv run ruff check . && uv run pyright`
Expected: 572 + yeni testler PASS (47+ skipped kalır), ruff/pyright sıfır hata. 4A/4B golden iddiaları DEĞİŞMEDEN geçmeli — değiştiyse dur ve nedenini araştır.

- [ ] **Step 3: ROADMAP güncelle**

`docs/ROADMAP.md`: "Şu an neredeyiz" bloğuna bu işin bittiğini, spec/plan yollarını,
ölçülen kapsam sayılarını (P1902 %73 / MBID+genre %66) ve iki bekleyen doğrulamayı yaz:
(1) süpürmenin ilk gözetimli koşusu yapılmadı (`WIKIDATA_SWEEP_ENABLED` kapalı),
(2) taze hesapla uçtan uca `tagged_candidate_ratio` ≥ 0.5 hedefi gerçek hesapla ölçülmedi.
Faz 6 kalibrasyon listesine `neutral_prompt_similarity`'nin düşük kapsam davranışını ekle
(spec §1.3'teki not).

- [ ] **Step 4: Commit**

```bash
git add apps/api/tests/test_wikidata_live.py docs/ROADMAP.md
git commit -m "test(api): canli Wikidata sozlesme probu; ROADMAP wikidata hizli yolu ile guncellendi"
```

---

## Self-Review Notları

- Spec §4.1-4.7'nin hepsi bir task'e eşlendi (4.1→T1, 4.2→T2, 4.3→T3+T4, 4.4→T5, 4.5→T6, 4.6→T7+T8+T9, 4.7→T9).
- `SpotifyLookupResult`/`SweepRow`/`SweepState`/`enrich_via_spotify`/`FastPath`/`idle_hook` adları task'ler arasında birebir aynı.
- Test dosyalarında mevcut fixture adlarına bağımlı yerler "dosyayı oku, desenini izle" diye işaretlendi (T3, T5 endpoint testi, T7 SQL, T9) — fixture adları koddan doğrulanmadan kopyalanmadı.
