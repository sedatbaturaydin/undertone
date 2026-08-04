# Faz 2D — Katalog Doğrulama ve Playlist Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Üretilmiş bir playlist'in parçalarını Spotify katalog kimliklerine bağlayıp playlist'i kullanıcının Spotify hesabına aktarmak, ve 2B'den kalan eksik ISRC'leri doldurmak.

**Architecture:** Üç yeni katman. (1) `app/services/catalog/` — sağlayıcıdan bağımsız çözümleme: normalizasyon + puanlama (`matching.py`), merdiven mantığı (`resolver.py`), PostgreSQL cache. (2) `app/services/spotify/catalog.py` ve `export.py` — `CatalogProvider` / `PlaylistExporter` Protocol'lerinin Spotify implementasyonları. (3) `app/services/playlists/export.py` — orkestrasyon: çözümle → kimlikleri kaydet → Spotify'da playlist aç/güncelle → rapor döndür. Endpoint'ler yalnızca Protocol'leri ve repository'leri görür.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2, httpx, pytest + pytest-asyncio. Frontend: Expo / React Native, TanStack Query.

## Global Constraints

- **Yeni bağımlılık eklenmeyecek.** Ne `apps/api/pyproject.toml`'a ne `apps/mobile/package.json`'a. Bulanık eşleştirme stdlib `difflib` + `unicodedata` ile yapılır; `rapidfuzz` **kullanılmayacak**.
- **Yalnızca izin verilen Spotify uçları:** `GET /v1/tracks`, `GET /v1/search`, `POST /v1/users/{id}/playlists`, `PUT|POST /v1/playlists/{id}/tracks`. `Audio Features`, `Audio Analysis`, `Recommendations`, `Related Artists` **yasak**.
- **`market` parametresi hiçbir çağrıya eklenmez.** Kullanıcı access token'ı varken Spotify bölge filtresini hesaptan uygular.
- **Servis katmanı `HTTPException` fırlatmaz.** Kendi hata tiplerini fırlatır, endpoint çevirir (mevcut `app/services/spotify/errors.py` deseni).
- **Yorumlar ve kullanıcıya dönük metinler Türkçe.** Kod tanımlayıcıları İngilizce. Mevcut dosyaların yorum yoğunluğuna uy: *neden* yazılır, *ne* yazılmaz.
- **Ondalık sabitler:** `TITLE_WEIGHT = 0.55`, `ARTIST_WEIGHT = 0.30`, `DURATION_WEIGHT = 0.15`, `ACCEPT_THRESHOLD = 0.60`, `MIN_TITLE_RATIO = 0.60`, `MIN_ARTIST_RATIO = 0.50`, `DURATION_EXACT_MS = 3000`, `DURATION_MAX_MS = 10000`, `RESOLVE_CONCURRENCY = 5`, `RESOLVE_DEADLINE_SECONDS = 15.0`, `TRACKS_BATCH = 50`, `PLAYLIST_WRITE_BATCH = 100`, `SEARCH_CANDIDATE_LIMIT = 5`.
- **`provider` değeri her yerde `"spotify"`.** Tabloda `CHECK (provider IN ('spotify'))`.
- **Test komutları:** `cd apps/api && uv run pytest`. Tek test: `uv run pytest tests/test_x.py::test_y -v`. `uv run pytest` bozulursa `uv run python -m pytest` çalışır (bkz. `docs/ROADMAP.md` "Ortam notu").
- **SQL entegrasyon testleri `TEST_DATABASE_URL` ister** ve şemayı sıfırlar. Yoksa `pytest.mark.skipif` ile atlanır — mevcut `tests/test_metadata_repositories.py` desenini kopyala.
- **Lint/typecheck:** `uv run ruff check .` ve `uv run pyright` sıfır hatayla geçmeli. Satır uzunluğu ve stil `ruff` yapılandırmasından gelir.
- **Her task bir commit.** Commit mesajları `feat(api):` / `feat(mobile):` / `docs:` önekli, İngilizce, mevcut geçmişle aynı biçimde.

## Dosya Yapısı

**Yeni (API):**

| Dosya | Sorumluluk |
|---|---|
| `app/services/catalog/__init__.py` | boş paket işaretçisi |
| `app/services/catalog/models.py` | `CatalogMatchMethod`, `CatalogQuery`, `TrackRef`, `CatalogMatch`, `Resolution` |
| `app/services/catalog/protocols.py` | `CatalogProvider`, `PlaylistExporter` |
| `app/services/catalog/matching.py` | normalizasyon, sürüm son eki temizleme, puanlama, lookup key üretimi |
| `app/services/catalog/resolver.py` | `TrackResolver` — dört adımlı merdiven, cache, eşzamanlılık, deadline |
| `app/services/spotify/normalize.py` | `to_track`, `to_artist`, `parse_played_at` — `provider.py`'den taşınıyor |
| `app/services/spotify/catalog.py` | `SpotifyCatalogProvider` |
| `app/services/spotify/export.py` | `SpotifyPlaylistExporter` |
| `app/services/playlists/export.py` | `PlaylistExportService`, `ExportOutcome` |
| `app/services/playlists/errors.py` | `PlaylistNotFound`, `NoTracksResolved` |
| `app/models/catalog.py` | `CatalogTrackMatch` ORM |
| `app/schemas/playlist.py` | `PlaylistExportRequest`, `ExportedTrack`, `SkippedTrack`, `PlaylistExportResult` |
| `app/api/v1/playlists.py` | `GET /playlists/{id}`, `POST /playlists/{id}/export/spotify` |
| `migrations/versions/0005_faz2d_catalog_matches.py` | `catalog_track_matches` tablosu |

**Değişen (API):** `app/services/spotify/client.py` (`post_json`, `put_json`), `app/services/spotify/errors.py` (`SpotifyNotFound`), `app/services/spotify/provider.py` (normalize import'u), `app/services/listening/sync.py` (opsiyonel ISRC backfill), `app/repositories/protocols.py`, `memory.py`, `sql.py`, `app/api/dependencies.py`, `app/api/v1/router.py`, `app/api/v1/integrations.py`, `app/schemas/generation.py`, `tests/conftest.py`.

**Yeni testler:** `tests/test_catalog_matching.py`, `test_catalog_resolver.py`, `test_spotify_catalog.py`, `test_spotify_export.py`, `test_playlist_export.py`, `test_playlist_endpoints.py`, `test_catalog_repositories.py`. **Değişen test:** `tests/test_listening_sync.py`.

**Değişen (mobil):** `src/lib/types.ts`, `src/lib/api.ts`, `src/app/result/[id].tsx`.

---

### Task 1: Katalog çekirdeği — modeller ve eşleştirme mantığı

Saf Python: ağ, veritabanı, zaman yok. Ayrı bir task olması kasıtlı — eşik kalibrasyonu Faz 4'te veriyle yapılacak ve o iş bu iki dosyayla sınırlı kalsın.

**Files:**
- Create: `apps/api/app/services/catalog/__init__.py`
- Create: `apps/api/app/services/catalog/models.py`
- Create: `apps/api/app/services/catalog/matching.py`
- Test: `apps/api/tests/test_catalog_matching.py`

**Interfaces:**
- Consumes: `app.services.music.models.ProviderTrack` (mevcut; alanları `provider_id`, `name`, `artist_names`, `artist_provider_ids`, `album_name`, `isrc`, `duration_ms`, `popularity`).
- Produces:
  - `CatalogMatchMethod` StrEnum: `provider_id`, `isrc`, `search`, `none`
  - `CatalogQuery(track_name: str | None, artist_name: str | None, isrc: str | None)`
  - `TrackRef(track_name: str, artist_name: str, provider_track_id: str | None, isrc: str | None, duration_ms: int | None)`
  - `CatalogMatch(lookup_key: str, provider_track_id: str | None, match_method: CatalogMatchMethod, confidence: float | None, isrc: str | None, duration_ms: int | None, track_name: str | None, artist_name: str | None)`
  - `Resolution(ref: TrackRef, provider_track_id: str | None, match_method: CatalogMatchMethod, confidence: float | None, reason: str | None)`
  - `matching.normalize(text) -> str`, `matching.strip_version_suffix(title) -> str`, `matching.ratio(a, b) -> float`, `matching.duration_score(candidate_ms, reference_ms) -> float`, `matching.score_candidate(ref, candidate) -> CandidateScore`, `matching.id_key(id) -> str`, `matching.isrc_key(isrc) -> str`, `matching.name_key(artist_name, track_name) -> str`
  - `CandidateScore(score, title_ratio, artist_ratio, duration_ratio, eliminated)`

- [ ] **Step 1: Boş paket dosyasını ve modelleri yaz**

`apps/api/app/services/catalog/__init__.py` boş bırakılır (mevcut `app/services/metadata/__init__.py` gibi).

`apps/api/app/services/catalog/models.py`:

```python
"""Katalog çözümlemesinin sağlayıcıdan bağımsız modelleri.

Spotify arama yanıtları bu sınırın ötesine geçmez (docs/TECH_STACK.md §5.4).

Dört tip, dört farklı iş için — birleştirmek cazip ama her biri farklı yöne akıyor:
`CatalogQuery` sağlayıcıya gider, `TrackRef` çözümleyiciye girer, `CatalogMatch`
veritabanına yazılır, `Resolution` çağırana döner.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class CatalogMatchMethod(StrEnum):
    """Katalog kimliğinin hangi güçte kurulduğu.

    `MVP §8.4`'ün eşleştirme öncelik sırasıyla birebir. `none` bir hata değil:
    "denedik, çıkmadı" da saklanıyor (negatif cache), yoksa her export aynı çözümsüz
    parçalar için yeniden arama yapardı.
    """

    provider_id = "provider_id"
    isrc = "isrc"
    search = "search"
    none = "none"


@dataclass(frozen=True)
class CatalogQuery:
    """Sağlayıcıya giden arama isteği. `isrc` doluysa diğer alanlar yok sayılır."""

    track_name: str | None = None
    artist_name: str | None = None
    isrc: str | None = None


@dataclass(frozen=True)
class TrackRef:
    """Çözümlenecek parça. Merdivenin hangi adımından başlanacağını alanları belirler."""

    track_name: str
    artist_name: str
    provider_track_id: str | None = None
    isrc: str | None = None
    duration_ms: int | None = None


@dataclass(frozen=True)
class CatalogMatch:
    """Cache satırı. `provider_track_id is None` negatif cache demek.

    `confidence` her durumda "ulaşılan en iyi puan": `match_method` `none` olduğunda
    bu **reddedilen** puandır (hiç aday çıkmadıysa `None`). Ayrı bir kolon açılmadı,
    çünkü iki alan da aynı şeyi ölçüyor ve eşik kalibrasyonunda ikisi de gerekiyor.
    """

    lookup_key: str
    provider_track_id: str | None
    match_method: CatalogMatchMethod
    confidence: float | None = None
    isrc: str | None = None
    duration_ms: int | None = None
    track_name: str | None = None
    artist_name: str | None = None


@dataclass(frozen=True)
class Resolution:
    """Çözümleyicinin çağırana döndürdüğü sonuç.

    `reason` yalnızca çözülemediğinde dolu: `"no_match"` (aday çıkmadı),
    `"low_confidence"` (aday eşiği geçemedi), `"deadline"` (süre doldu, denenmedi).
    Cache satırından ayrı bir tip: `deadline` sonucu **saklanmıyor**, sonraki denemede
    yeniden denenmesi gerekiyor.
    """

    ref: TrackRef
    provider_track_id: str | None
    match_method: CatalogMatchMethod
    confidence: float | None = None
    reason: str | None = None
```

- [ ] **Step 2: Başarısız testi yaz**

`apps/api/tests/test_catalog_matching.py`:

```python
"""Katalog eşleştirmesinin metin ve puanlama mantığı.

Puanlama neden tek başına yetmiyor: iki sert eleme kuralı burada sabitleniyor. Yanlış
sanatçının aynı adlı parçası ve doğru sanatçının başka parçası ağırlıklı toplamda eşiği
geçiyor; kurallar olmadan export yanlış parça aktarır.
"""

from __future__ import annotations

import pytest

from app.services.catalog.matching import (
    ACCEPT_THRESHOLD,
    duration_score,
    isrc_key,
    name_key,
    normalize,
    score_candidate,
    strip_version_suffix,
)
from app.services.catalog.models import TrackRef
from app.services.music.models import ProviderTrack


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Motion Sickness", "motion sickness"),
        ("MOTION  SICKNESS", "motion sickness"),
        ("Şebnem Ferah", "sebnem ferah"),
        ("Gaye Su Akyol", "gaye su akyol"),
        # Türkçe İ/ı NFKD ile `i`ye inmiyor; elle eşlenmezse bu üçü eşleşmez.
        ("İstanbul", "istanbul"),
        ("ISTANBUL", "istanbul"),
        ("Istanbul'a", "istanbul a"),
        ("Björk", "bjork"),
        ("Don't Look Back", "don t look back"),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Space Song", "Space Song"),
        ("Space Song - Remastered", "Space Song"),
        ("Bohemian Rhapsody - Remastered 2011", "Bohemian Rhapsody"),
        ("Kyoto - Radio Edit", "Kyoto"),
        ("Nara (feat. Someone)", "Nara"),
        ("Nara (Live)", "Nara"),
        ("Punisher [Remastered]", "Punisher"),
        # Adı gerçekten sürüm sözcüğünden oluşan parça kaybolmamalı.
        ("(Live)", "(Live)"),
        # Sürüm sözcüğü içermeyen kısa çizgi korunur: parçanın gerçek adı olabilir.
        ("Hey Jude - Take 2", "Hey Jude - Take 2"),
    ],
)
def test_strip_version_suffix(raw: str, expected: str) -> None:
    assert strip_version_suffix(raw) == expected


@pytest.mark.parametrize(
    ("candidate_ms", "reference_ms", "expected"),
    [
        (240_000, 240_000, 1.0),
        (240_000, 242_999, 1.0),
        (240_000, None, 0.5),
        (None, 240_000, 0.5),
        (240_000, 250_000, 0.0),
        (240_000, 260_000, 0.0),
    ],
)
def test_duration_score_boundaries(
    candidate_ms: int | None, reference_ms: int | None, expected: float
) -> None:
    assert duration_score(candidate_ms, reference_ms) == pytest.approx(expected)


def test_duration_score_decays_linearly_between_bounds() -> None:
    # 6500 ms fark: 3000-10000 aralığının tam ortası.
    assert duration_score(240_000, 246_500) == pytest.approx(0.5)


def make_candidate(
    name: str, artists: list[str], duration_ms: int | None = 240_000
) -> ProviderTrack:
    return ProviderTrack(
        provider_id="spotify-track-1",
        name=name,
        artist_names=artists,
        artist_provider_ids=["spotify-artist-1"] * len(artists),
        album_name="Stranger in the Alps",
        isrc="USQX91702183",
        duration_ms=duration_ms,
    )


REF = TrackRef(
    track_name="Motion Sickness",
    artist_name="Phoebe Bridgers",
    duration_ms=240_000,
)


def test_exact_match_scores_near_one_and_is_accepted() -> None:
    result = score_candidate(REF, make_candidate("Motion Sickness", ["Phoebe Bridgers"]))
    assert not result.eliminated
    assert result.score == pytest.approx(1.0)
    assert result.score >= ACCEPT_THRESHOLD


def test_remastered_suffix_still_matches() -> None:
    result = score_candidate(
        REF, make_candidate("Motion Sickness - Remastered 2019", ["Phoebe Bridgers"])
    )
    assert not result.eliminated
    assert result.score >= ACCEPT_THRESHOLD


def test_featured_artist_in_second_position_matches() -> None:
    ref = TrackRef(track_name="Nara", artist_name="Phoebe Bridgers", duration_ms=240_000)
    result = score_candidate(ref, make_candidate("Nara", ["alt-J", "Phoebe Bridgers"]))
    assert not result.eliminated
    assert result.artist_ratio == pytest.approx(1.0)


def test_wrong_artist_same_title_is_eliminated() -> None:
    """Ağırlıklı toplam 0.685 verir ve eşiği geçerdi; sert kural olmadan yanlış aktarım."""
    result = score_candidate(REF, make_candidate("Motion Sickness", ["Some Cover Band"]))
    assert result.title_ratio == pytest.approx(1.0)
    assert result.eliminated
    assert result.score == 0.0


def test_same_artist_different_title_is_eliminated() -> None:
    """Doğru sanatçının başka parçası 0.65 verir; bu kural olmadan da eşiği geçerdi."""
    result = score_candidate(REF, make_candidate("Smoke Signals", ["Phoebe Bridgers"]))
    assert result.artist_ratio == pytest.approx(1.0)
    assert result.eliminated
    assert result.score == 0.0


def test_missing_duration_does_not_eliminate() -> None:
    ref = TrackRef(track_name="Motion Sickness", artist_name="Phoebe Bridgers")
    result = score_candidate(ref, make_candidate("Motion Sickness", ["Phoebe Bridgers"], None))
    assert not result.eliminated
    assert result.duration_ratio == pytest.approx(0.5)
    assert result.score >= ACCEPT_THRESHOLD


def test_lookup_keys_are_prefixed_and_normalized() -> None:
    assert isrc_key(" usqx91702183 ") == "isrc:USQX91702183"
    assert name_key("Phoebe Bridgers", "Motion Sickness - Remastered") == (
        "name:phoebe bridgers|motion sickness"
    )
```

- [ ] **Step 3: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_matching.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.catalog.matching'`

- [ ] **Step 4: `matching.py`'yi yaz**

`apps/api/app/services/catalog/matching.py`:

```python
"""Katalog eşleştirmesinin metin ve puanlama mantığı.

Saf: ağ, veritabanı, zaman yok. Eşik kalibrasyonu Faz 4'te veriyle yapılacak ve o iş
bu dosyayla sınırlı kalsın diye ayrı duruyor.

`rapidfuzz` değerlendirildi ve **eklenmedi**: Spotify aramanın kendisi bulanık, buradaki
iş ilk sonuçların yanlış parça olmadığını doğrulamak. 50 parçalık girdide stdlib
`difflib` ölçülemeyecek kadar hızlı.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.services.catalog.models import TrackRef
from app.services.music.models import ProviderTrack

TITLE_WEIGHT = 0.55
ARTIST_WEIGHT = 0.30
DURATION_WEIGHT = 0.15

ACCEPT_THRESHOLD = 0.60
MIN_TITLE_RATIO = 0.60
MIN_ARTIST_RATIO = 0.50

DURATION_EXACT_MS = 3000
DURATION_MAX_MS = 10000

# `ı` NFKD ile ayrışmıyor ve `İ`nin casefold'u iki kod noktası üretiyor; elle
# eşlenmezse "İstanbul" ile "istanbul" eşleşmez. Diğer Türkçe harfler (ş, ğ, ü, ö, ç)
# NFKD + birleşen işaret atma ile kendiliğinden iniyor.
_TURKISH = str.maketrans({"ı": "i", "İ": "i", "I": "i"})

_VERSION_WORDS = (
    r"remaster(?:ed)?|live|radio edit|single version|album version|mono|stereo|"
    r"deluxe|bonus track|anniversary|edit|mix|version|feat\.?|featuring|with"
)
# Karakter sınıfının *içeriği*, sınıfın kendisi değil: `[{_DASHES}]` ve `[^{_DASHES}]`
# olarak iki farklı yerde kullanılıyor, hazır köşeli parantezle gelirse ikincisi bozulur.
_DASHES = r"\-–—"
_PAREN_SUFFIX = re.compile(
    rf"[\(\[][^\)\]]*(?:{_VERSION_WORDS})[^\)\]]*[\)\]]", re.IGNORECASE
)
_DASH_SUFFIX = re.compile(
    rf"\s+[{_DASHES}]\s+[^{_DASHES}]*(?:{_VERSION_WORDS})[^{_DASHES}]*$", re.IGNORECASE
)
_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


def strip_version_suffix(title: str) -> str:
    """`- Remastered 2011`, `(feat. X)`, `(Live)` gibi sürüm eklerini atar.

    Sonuç boşalırsa özgün başlık döner: adı gerçekten "(Live)" olan parça kaybolmasın.
    """
    stripped = _DASH_SUFFIX.sub("", _PAREN_SUFFIX.sub("", title)).strip()
    return stripped or title.strip()


def normalize(text: str) -> str:
    """Karşılaştırma için sadeleştirir: aksan, büyük/küçük harf ve noktalama atılır."""
    decomposed = unicodedata.normalize("NFKD", text.translate(_TURKISH))
    without_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    cleaned = _PUNCTUATION.sub(" ", without_marks.casefold())
    return _WHITESPACE.sub(" ", cleaned).strip()


def ratio(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def duration_score(candidate_ms: int | None, reference_ms: int | None) -> float:
    """Süre uyumu. Eksik süre nötr (0.5): eksik veri ne ödül ne ceza."""
    if candidate_ms is None or reference_ms is None:
        return 0.5
    diff = abs(candidate_ms - reference_ms)
    if diff <= DURATION_EXACT_MS:
        return 1.0
    if diff >= DURATION_MAX_MS:
        return 0.0
    return 1.0 - (diff - DURATION_EXACT_MS) / (DURATION_MAX_MS - DURATION_EXACT_MS)


@dataclass(frozen=True)
class CandidateScore:
    score: float
    title_ratio: float
    artist_ratio: float
    duration_ratio: float
    eliminated: bool


def score_candidate(ref: TrackRef, candidate: ProviderTrack) -> CandidateScore:
    """Adayı puanlar ve sert kuralları uygular.

    İki sert eleme, puandan bağımsız: ağırlıklı toplam bir bileşendeki mükemmel puanın
    diğerindeki felaketi maskelemesine izin veriyor. Yanlış sanatçının aynı adlı parçası
    0.685, doğru sanatçının başka parçası 0.65 alıp 0.60 eşiğini geçiyordu.
    """
    title_ratio = ratio(
        normalize(strip_version_suffix(ref.track_name)),
        normalize(strip_version_suffix(candidate.name)),
    )
    # Adayın tüm sanatçılarının en iyisi: "feat." durumlarında aranan sanatçı listede
    # ikinci sırada olabiliyor.
    artist_ratio = max(
        (ratio(normalize(ref.artist_name), normalize(name)) for name in candidate.artist_names),
        default=0.0,
    )
    duration_ratio = duration_score(candidate.duration_ms, ref.duration_ms)

    eliminated = title_ratio < MIN_TITLE_RATIO or artist_ratio < MIN_ARTIST_RATIO
    score = (
        TITLE_WEIGHT * title_ratio
        + ARTIST_WEIGHT * artist_ratio
        + DURATION_WEIGHT * duration_ratio
    )
    return CandidateScore(
        score=0.0 if eliminated else score,
        title_ratio=title_ratio,
        artist_ratio=artist_ratio,
        duration_ratio=duration_ratio,
        eliminated=eliminated,
    )


def id_key(provider_track_id: str) -> str:
    return f"id:{provider_track_id}"


def isrc_key(isrc: str) -> str:
    return f"isrc:{isrc.strip().upper()}"


def name_key(artist_name: str, track_name: str) -> str:
    """Boru işareti ayırıcı olarak güvenli: normalizasyon noktalamayı attı."""
    return f"name:{normalize(artist_name)}|{normalize(strip_version_suffix(track_name))}"
```

- [ ] **Step 5: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_matching.py -q`
Expected: PASS, tüm parametrik durumlar dahil.

`test_strip_version_suffix[Hey Jude - Take 2-...]` başarısız olursa `_VERSION_WORDS` içindeki bir sözcük "Take 2"ye uyuyor demektir — listeye sözcük eklerken bu testi koru, çünkü sürüm eki sanma eğilimi gerçek parça adlarını kesiyor.

- [ ] **Step 6: Lint ve typecheck**

Run: `cd apps/api && uv run ruff check . && uv run pyright`
Expected: sıfır hata.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/catalog apps/api/tests/test_catalog_matching.py
git commit -m "feat(api): catalog matching core with normalization and scoring"
```

---

### Task 2: Protocol'ler ve Spotify katalog adaptörü

İki Protocol tanımlanıyor ve `CatalogProvider`'ın Spotify implementasyonu yazılıyor. `PlaylistExporter`'ın implementasyonu Task 5'te.

Bu task ayrıca küçük bir ayıklama içeriyor: `provider.py`'deki `_to_track` / `_to_artist` / `_parse_played_at` `normalize.py`'ye taşınıyor. Gerekçe: katalog adaptörü de aynı normalizasyona ihtiyaç duyuyor ve kopyalanırsa iki yerde ayrışır — 2C'de `metadata/http.py`'nin ortaklaştırılmasıyla aynı gerekçe.

**Files:**
- Create: `apps/api/app/services/catalog/protocols.py`
- Create: `apps/api/app/services/spotify/normalize.py`
- Create: `apps/api/app/services/spotify/catalog.py`
- Modify: `apps/api/app/services/spotify/provider.py` (normalizasyon fonksiyonlarını sil, import et)
- Test: `apps/api/tests/test_spotify_catalog.py`
- Test (mevcut, değişmemeli): `apps/api/tests/test_spotify_provider.py`

**Interfaces:**
- Consumes: Task 1'in `CatalogQuery`; mevcut `ProviderTrack`, `ProviderArtist`, `PlayEvent`, `SpotifyClient.get_json`, `SpotifyUnavailable`.
- Produces:
  - `CatalogProvider` Protocol: `get_tracks(provider_ids: list[str]) -> dict[str, ProviderTrack]`, `search_tracks(query: CatalogQuery, limit: int) -> list[ProviderTrack]`
  - `PlaylistExporter` Protocol: `create_playlist(owner_id: str, title: str, description: str, *, public: bool) -> str`, `replace_tracks(playlist_id: str, provider_track_ids: list[str]) -> None`
  - `app.services.spotify.normalize.to_track(item: dict) -> ProviderTrack`, `to_artist(item: dict) -> ProviderArtist`, `parse_played_at(raw: str) -> datetime`
  - `SpotifyCatalogProvider(access_token, *, prefer_ipv4=False, transport=None)`
  - `build_query(query: CatalogQuery) -> str`
  - Sabit: `TRACKS_BATCH = 50` (`catalog.py` içinde). Aday sayısı sabiti burada **yok** — o karar çözümleyicinin (Task 4).

- [ ] **Step 1: Protocol dosyasını yaz**

`apps/api/app/services/catalog/protocols.py`:

```python
"""Katalog okuma ve playlist yazma arayüzleri.

`TECH_STACK §7.4` bu metotların hepsini tek `MusicProvider`'a koyuyor; burada ikiye
bölündü. Okuma ile yazmanın üç şeyi farklı: izin profili (katalog okuması kullanıcı
yazma scope'u istemiyor), hata modu (başarısız okuma yeniden denenebilir, yarım kalmış
playlist yazımı denemez) ve idempotency (`replace_tracks` tasarımı gereği idempotent,
arama değil). Tek arayüzde birleşince export'un kısıtları okumalara bulaşıyor. 2C'de
`IdentityProvider` / `GenreProvider` ayrımı aynı gerekçeyle yapıldı.
"""

from __future__ import annotations

from typing import Protocol

from app.services.catalog.models import CatalogQuery
from app.services.music.models import ProviderTrack


class CatalogProvider(Protocol):
    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        """Kimlikten parça okur. Yalnızca bulunanlar anahtar olur.

        Eksik anahtar "katalogda yok" demek: parça kaldırılmış olabilir. Hata atmıyor,
        çünkü çağıran zaten eksikliği ele almak zorunda.
        """
        ...

    async def search_tracks(self, query: CatalogQuery, limit: int) -> list[ProviderTrack]:
        """Katalogda arar. Sağlayıcının verdiği sıra korunur — ilk sonuç en alakalısı."""
        ...


class PlaylistExporter(Protocol):
    async def create_playlist(
        self, owner_id: str, title: str, description: str, *, public: bool
    ) -> str:
        """Playlist açar ve sağlayıcı kimliğini döndürür."""
        ...

    async def replace_tracks(self, playlist_id: str, provider_track_ids: list[str]) -> None:
        """Playlist içeriğini verilen listeyle değiştirir.

        İdempotent: aynı listeyle iki kez çağırmak kopya oluşturmuyor. Sağlayıcının
        çağrı başına parça sınırı varsa partileme implementasyonun içinde kalır.
        """
        ...
```

- [ ] **Step 2: Normalizasyonu ayır (davranış değişmiyor)**

`apps/api/app/services/spotify/normalize.py` oluştur — gövdeler `provider.py`'den birebir taşınıyor, yalnızca isimler `_` öneki olmadan yazılıyor:

```python
"""Spotify yanıtlarını nötr müzik modellerine çeviren fonksiyonlar.

`provider.py` (kullanıcı sinyalleri) ve `catalog.py` (katalog okuması) aynı track
şeklini alıyor. Kopyalanırsa ikisi ayrışır: 2B'de `recently_played`'in sadeleştirilmiş
nesnesinde `external_ids` gelmediğinin keşfi tek bir yerde ele alınmalı.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack


def to_track(item: dict[str, Any]) -> ProviderTrack:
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


def to_artist(item: dict[str, Any]) -> ProviderArtist:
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


def parse_played_at(raw: str) -> datetime:
    # Spotify 'Z' son ekiyle ISO 8601 döndürüyor; fromisoformat Python 3.11'den beri
    # bunu doğrudan çözüyor.
    return datetime.fromisoformat(raw)


__all__ = ["PlayEvent", "parse_played_at", "to_artist", "to_track"]
```

`__all__` içindeki `PlayEvent` yalnızca yeniden ihracat içindir; `provider.py` onu hâlâ `app.services.music.models`'ten alıyor, oradan silmeyin.

Sonra `apps/api/app/services/spotify/provider.py` içinde:

1. Dosyanın sonundaki `_to_track`, `_to_artist`, `_parse_played_at` fonksiyonlarını **sil**.
2. `from datetime import datetime` ve `from typing import Any` import'larını **sil** (artık kullanılmıyor).
3. Şu import'u ekle:

```python
from app.services.spotify.normalize import parse_played_at, to_track
```

4. Gövdedeki üç çağrıyı yeniden adlandır: `_to_track(item)` → `to_track(item)`, `_to_track(track)` → `to_track(track)`, `_parse_played_at(...)` → `parse_played_at(...)`. `_to_artist` çağrısı `_to_artist(item)` → `to_artist(item)`; `to_artist`'ı da import listesine ekle:

```python
from app.services.spotify.normalize import parse_played_at, to_artist, to_track
```

- [ ] **Step 3: Mevcut testlerin hâlâ geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_provider.py tests/test_listening_sync.py -q`
Expected: PASS, sıfır değişiklik. Bu adım ayıklamanın davranışı bozmadığının kanıtı — `test_spotify_provider.py` dosyasına **dokunulmuyor**.

- [ ] **Step 4: Katalog adaptörü için başarısız testi yaz**

`apps/api/tests/test_spotify_catalog.py`:

```python
"""Spotify katalog okumasının nötr modellere çevrilmesi ve sorgu kurulumu.

`market` parametresinin **geçilmediği** burada sabitleniyor: kullanıcı access token'ı
varken Spotify bölge filtresini hesaptan uyguluyor, parametre `streaming_connections`'a
ülke kolonu eklemeyi gerektirirdi (spec §2).
"""

from __future__ import annotations

import httpx
import pytest

from app.services.catalog.models import CatalogQuery
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.errors import SpotifyUnavailable

TRACK_JSON = {
    "id": "track-1",
    "name": "Motion Sickness",
    "artists": [{"id": "artist-1", "name": "Phoebe Bridgers"}],
    "album": {"name": "Stranger in the Alps"},
    "duration_ms": 240000,
    "popularity": 71,
    "external_ids": {"isrc": "USQX91702183"},
}


def make_provider(handler) -> SpotifyCatalogProvider:
    return SpotifyCatalogProvider("BQA-access", transport=httpx.MockTransport(handler))


async def test_get_tracks_maps_by_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/tracks"
        assert request.url.params["ids"] == "track-1"
        assert "market" not in request.url.params
        return httpx.Response(200, json={"tracks": [TRACK_JSON]})

    result = await make_provider(handler).get_tracks(["track-1"])

    assert set(result) == {"track-1"}
    assert result["track-1"].isrc == "USQX91702183"
    assert result["track-1"].artist_names == ["Phoebe Bridgers"]


async def test_get_tracks_skips_null_entries() -> None:
    """Spotify bilinmeyen kimlik için dizide `null` döndürüyor; tüm çağrıyı düşürmemeli."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"tracks": [None, TRACK_JSON]})

    result = await make_provider(handler).get_tracks(["missing", "track-1"])

    assert set(result) == {"track-1"}


async def test_get_tracks_batches_over_fifty() -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        ids = request.url.params["ids"].split(",")
        seen.append(len(ids))
        return httpx.Response(200, json={"tracks": [{**TRACK_JSON, "id": i} for i in ids]})

    ids = [f"track-{i}" for i in range(120)]
    result = await make_provider(handler).get_tracks(ids)

    assert seen == [50, 50, 20]
    assert len(result) == 120


async def test_get_tracks_with_empty_input_makes_no_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("boş girdide ağa çıkılmamalı")

    assert await make_provider(handler).get_tracks([]) == {}


async def test_search_by_isrc_builds_isrc_query() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/search"
        assert request.url.params["q"] == "isrc:USQX91702183"
        assert request.url.params["type"] == "track"
        assert request.url.params["limit"] == "1"
        return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})

    result = await make_provider(handler).search_tracks(
        CatalogQuery(isrc="USQX91702183"), limit=1
    )

    assert [t.provider_id for t in result] == ["track-1"]


async def test_search_by_name_builds_field_filtered_query() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"] == 'track:"Motion Sickness" artist:"Phoebe Bridgers"'
        return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})

    await make_provider(handler).search_tracks(
        CatalogQuery(track_name="Motion Sickness", artist_name="Phoebe Bridgers"), limit=5
    )


async def test_search_strips_quotes_from_values() -> None:
    """Spotify alan filtresinde tırnak kaçırma yolu yok; değerdeki tırnak sorguyu bozar."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"] == 'track:"Say Yes" artist:"Elliott Smith"'
        return httpx.Response(200, json={"tracks": {"items": []}})

    await make_provider(handler).search_tracks(
        CatalogQuery(track_name='Say "Yes"', artist_name="Elliott Smith"), limit=5
    )


async def test_search_returns_empty_list_when_no_items() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"tracks": {"items": []}})

    assert await make_provider(handler).search_tracks(CatalogQuery(isrc="X"), limit=1) == []


async def test_search_without_criteria_makes_no_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("kriter yoksa ağa çıkılmamalı")

    assert await make_provider(handler).search_tracks(CatalogQuery(), limit=5) == []


async def test_non_200_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_provider(handler).get_tracks(["track-1"])
```

- [ ] **Step 5: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_catalog.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.spotify.catalog'`

- [ ] **Step 6: `catalog.py`'yi yaz**

`apps/api/app/services/spotify/catalog.py`:

```python
"""Spotify katalog okuması.

Yalnızca izin verilen iki uç: `GET /v1/tracks` ve `GET /v1/search`. Audio Features,
Audio Analysis, Recommendations ve Related Artists'a dokunulmuyor
(docs/TECH_STACK.md §15.21).

`market` parametresi **geçilmiyor**: kullanıcı access token'ı varken Spotify bölge
filtresini hesaptan uyguluyor, yani parametre `streaming_connections`'a ülke kolonu
eklemeyi gerektirir ve karşılığında bir şey vermez.
"""

from __future__ import annotations

import httpx

from app.services.catalog.models import CatalogQuery
from app.services.music.models import ProviderTrack
from app.services.spotify.client import SpotifyClient
from app.services.spotify.normalize import to_track

# Spotify'ın `GET /v1/tracks` uçundaki üst sınır.
TRACKS_BATCH = 50

# Aday sayısı sabiti burada **yok**: `limit` çağrıdan geliyor ve kaç aday
# değerlendirileceğine karar veren yer puanlamayı yapan çözümleyici
# (`catalog/resolver.py`'nin `SEARCH_CANDIDATES`'ı). İki yerde sabit tutmak birinin ölü
# kalmasıyla sonuçlanırdı.


def _sanitize(value: str) -> str:
    """Alan filtresi değerini temizler.

    Spotify'ın `field:"value"` sözdiziminde tırnak kaçırma yolu yok; değerdeki çift
    tırnak sorguyu erken kapatıp aramayı bozuyor.
    """
    return value.replace('"', "").strip()


def build_query(query: CatalogQuery) -> str:
    """Nötr sorguyu Spotify arama sözdizimine çevirir. Kriter yoksa boş dize."""
    if query.isrc:
        # ISRC'nin kendisi tekil kimlik; alan filtresi tırnak istemiyor.
        return f"isrc:{_sanitize(query.isrc).upper()}"

    parts: list[str] = []
    if query.track_name:
        parts.append(f'track:"{_sanitize(query.track_name)}"')
    if query.artist_name:
        parts.append(f'artist:"{_sanitize(query.artist_name)}"')
    return " ".join(parts)


class SpotifyCatalogProvider:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = SpotifyClient(access_token, prefer_ipv4=prefer_ipv4, transport=transport)

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        result: dict[str, ProviderTrack] = {}
        for start in range(0, len(provider_ids), TRACKS_BATCH):
            batch = provider_ids[start : start + TRACKS_BATCH]
            payload = await self._client.get_json("/v1/tracks", {"ids": ",".join(batch)})
            for item in payload.get("tracks") or []:
                # Spotify bilinmeyen kimlik için dizide `null` döndürüyor.
                if not item:
                    continue
                track = to_track(item)
                result[track.provider_id] = track
        return result

    async def search_tracks(self, query: CatalogQuery, limit: int) -> list[ProviderTrack]:
        q = build_query(query)
        if not q:
            return []
        payload = await self._client.get_json(
            "/v1/search", {"q": q, "type": "track", "limit": limit}
        )
        items = (payload.get("tracks") or {}).get("items") or []
        return [to_track(item) for item in items if item]
```

- [ ] **Step 7: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_catalog.py -q`
Expected: PASS (10 test).

- [ ] **Step 8: Tüm suite, lint ve typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`
Expected: Task 1 öncesi geçen her test hâlâ geçiyor + yeni testler. Ayıklama hiçbir davranışı değiştirmedi.

- [ ] **Step 9: Commit**

```bash
git add apps/api/app/services/catalog/protocols.py \
        apps/api/app/services/spotify/normalize.py \
        apps/api/app/services/spotify/catalog.py \
        apps/api/app/services/spotify/provider.py \
        apps/api/tests/test_spotify_catalog.py
git commit -m "feat(api): catalog provider protocols and Spotify catalog adapter"
```

---

### Task 3: Çözümleme cache'i — tablo, migration, iki repository

`catalog_track_matches` tablosu ve iki implementasyonu. Bu task'ın kritik iddiası: tablo **kullanıcıya bağlı değil** ve kullanıcı silinince **silinmiyor** — 2C'nin `artist_identities` kararının aynısı, aynı gerekçeyle. Gerçek PostgreSQL'e karşı doğrulanıyor.

**Files:**
- Create: `apps/api/app/models/catalog.py`
- Create: `apps/api/migrations/versions/0005_faz2d_catalog_matches.py` (autogenerate)
- Modify: `apps/api/app/models/__init__.py`
- Modify: `apps/api/app/repositories/protocols.py`
- Modify: `apps/api/app/repositories/memory.py`
- Modify: `apps/api/app/repositories/sql.py`
- Modify: `apps/api/app/api/dependencies.py`
- Test: `apps/api/tests/test_catalog_repositories.py`

**Interfaces:**
- Consumes: Task 1'in `CatalogMatch`, `CatalogMatchMethod`.
- Produces:
  - `CatalogMatchRepository` Protocol: `get_many(provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]`, `save(provider: str, matches: list[CatalogMatch]) -> None`
  - `InMemoryCatalogMatchRepository()`, `SqlCatalogMatchRepository(session)`
  - `app.models.CatalogTrackMatch` ORM
  - `app.api.dependencies.CatalogMatchRepoDep`

- [ ] **Step 1: ORM modelini yaz ve kaydet**

`apps/api/app/models/catalog.py`:

```python
"""Katalog çözümleme cache'inin ORM modeli.

Kullanıcıya bağlı **değil**: hiçbir kolon `users`'a referans vermiyor. İçinde kişisel
veri yok ve kullanıcılar arasında amortize ediyor, o yüzden kullanıcı silinince
silinmemesi gerekiyor — 2C'nin `artist_identities` kararının aynısı.

Bileşik birincil anahtar `(provider, lookup_key)`: vekil bir `id` kolonu tek işi
`UNIQUE`'i tekrarlamak olurdu (`artist_identities` de böyle).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CatalogTrackMatch(Base):
    __tablename__ = "catalog_track_matches"

    provider: Mapped[str] = mapped_column(String(20), primary_key=True)
    # Üç biçim: `id:<track_id>`, `isrc:<ISRC>`, `name:<artist>|<title>`. Önekli olması
    # kasıtlı — hangi merdiven adımının cache'lendiği satıra bakınca anlaşılıyor.
    lookup_key: Mapped[str] = mapped_column(Text, primary_key=True)
    # NULL = negatif cache: "arandı, katalogda bulunamadı".
    provider_track_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    isrc: Mapped[str | None] = mapped_column(String(20), nullable=True)
    match_method: Mapped[str] = mapped_column(String(12), nullable=False)
    # Ulaşılan en iyi puan. `match_method='none'` satırlarında bu **reddedilen** puan;
    # eşik kalibrasyonu Faz 4'te bu değerlerle yapılacak.
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    track_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    artist_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        CheckConstraint(
            "match_method IN ('provider_id', 'isrc', 'search', 'none')",
            name="match_method_valid",
        ),
        # Negatif cache ile yöntem birbirini doğruluyor: `none` ise kimlik yok, kimlik
        # yoksa `none`. Tutarsız satır yazılması sessiz bir hata olurdu.
        CheckConstraint(
            "(match_method = 'none') = (provider_track_id IS NULL)",
            name="track_id_matches_method",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
    )
```

`apps/api/app/models/__init__.py` içinde import ve `__all__` güncellenir:

```python
from app.models.catalog import CatalogTrackMatch
```

ve `__all__` listesine alfabetik sırada `"CatalogTrackMatch",` eklenir (`"ArtistMetadata",` ile `"EnrichmentJob",` arasına).

- [ ] **Step 2: Migration'ı üret**

Run:
```bash
cd apps/api && uv run alembic revision --autogenerate -m "faz2d catalog matches" --rev-id 0005
```

`--rev-id 0005` şart: varsayılan dosya adı şablonu `%(rev)s_%(slug)s`, yani dosya
`migrations/versions/0005_faz2d_catalog_matches.py` olarak düşer ve mevcut adlandırmayla
uyumlu kalır.

Üretilen dosyayı açıp doğrula:
- `revision: str = '0005'`, `down_revision: str | None = '0004'`
- `upgrade()` yalnızca `op.create_table('catalog_track_matches', ...)` içeriyor — başka
  tabloya dokunan bir satır varsa modelde istenmeyen bir sapma var, önce onu düzelt
- `downgrade()` yalnızca `op.drop_table('catalog_track_matches')` içeriyor
- Otomatik üretilen `# ### commands auto generated ... ###` yorumları bırakılır (0004 de
  öyle)

- [ ] **Step 3: Migration'ın uygulandığını doğrula**

Run: `cd apps/api && uv run alembic check`
Expected: `No new upgrade operations detected.` — model ile migration eşleşiyor.

`TEST_DATABASE_URL` varsa ayrıca:
```bash
cd apps/api && DATABASE_URL="$TEST_DATABASE_URL" uv run alembic upgrade head && DATABASE_URL="$TEST_DATABASE_URL" uv run alembic downgrade -1 && DATABASE_URL="$TEST_DATABASE_URL" uv run alembic upgrade head
```
Expected: üçü de hatasız. Aşağı-yukarı turu, `downgrade()`'in gerçekten çalıştığının kanıtı.

- [ ] **Step 4: Protocol'ü ekle**

`apps/api/app/repositories/protocols.py` — import bloğuna ekle:

```python
from app.services.catalog.models import CatalogMatch
```

ve dosyanın sonuna (mevcut `EnrichmentJobRepository`'den sonra):

```python
class CatalogMatchRepository(Protocol):
    """Katalog çözümleme cache'i. Kullanıcı kapsamlı **değil**."""

    async def get_many(self, provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]:
        """Bulunan anahtarları döndürür; eksik anahtar "hiç denenmemiş" demek.

        Negatif cache satırı da **bulunmuş** sayılır: `provider_track_id is None` olan
        bir `CatalogMatch` döner, çünkü "arandı, çıkmadı" da bir cevap.
        """
        ...

    async def save(self, provider: str, matches: list[CatalogMatch]) -> None:
        """Toplu upsert; `(provider, lookup_key)` çakışmasında satır güncellenir."""
        ...
```

- [ ] **Step 5: Başarısız testi yaz**

`apps/api/tests/test_catalog_repositories.py`:

```python
"""Katalog çözümleme cache'inin davranışı.

Bellek içi ve SQL implementasyonları aynı Protocol'ü karşılamak zorunda; beklentiler
burada bir kez tanımlanıyor.

Kritik nokta: `catalog_track_matches` kullanıcıya bağlı değil, yani kullanıcı silinince
**silinmiyor** (spec §3.3). Negatif cache de ayrıca doğrulanıyor — olmazsa her export
aynı çözümsüz parçalar için yeniden arama yapar.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.repositories.memory import InMemoryCatalogMatchRepository
from app.repositories.sql import SqlCatalogMatchRepository, SqlUserRepository
from app.services.catalog.models import CatalogMatch, CatalogMatchMethod

USER_A = str(uuid.uuid4())

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)


def hit(
    lookup_key: str = "name:phoebe bridgers|motion sickness",
    provider_track_id: str = "sp-track-1",
    method: CatalogMatchMethod = CatalogMatchMethod.search,
    confidence: float | None = 0.93,
) -> CatalogMatch:
    return CatalogMatch(
        lookup_key=lookup_key,
        provider_track_id=provider_track_id,
        match_method=method,
        confidence=confidence,
        isrc="USQX91702183",
        duration_ms=240_000,
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
    )


def miss(lookup_key: str = "name:yok|boyle bir parca") -> CatalogMatch:
    """Negatif cache satırı: reddedilen en iyi puan `confidence`'ta taşınıyor."""
    return CatalogMatch(
        lookup_key=lookup_key,
        provider_track_id=None,
        match_method=CatalogMatchMethod.none,
        confidence=0.41,
    )


# --- Bellek içi --------------------------------------------------------------------


@pytest.fixture
def matches() -> InMemoryCatalogMatchRepository:
    return InMemoryCatalogMatchRepository()


async def test_saved_match_is_returned(matches) -> None:
    await matches.save("spotify", [hit()])

    found = await matches.get_many("spotify", [hit().lookup_key])

    assert found[hit().lookup_key].provider_track_id == "sp-track-1"
    assert found[hit().lookup_key].match_method is CatalogMatchMethod.search


async def test_unknown_key_is_absent(matches) -> None:
    assert await matches.get_many("spotify", ["name:hic|yok"]) == {}


async def test_negative_cache_is_a_hit_not_a_miss(matches) -> None:
    """Aksi halde her export aynı çözümsüz parçayı yeniden arar."""
    await matches.save("spotify", [miss()])

    found = await matches.get_many("spotify", [miss().lookup_key])

    assert miss().lookup_key in found
    assert found[miss().lookup_key].provider_track_id is None
    assert found[miss().lookup_key].confidence == pytest.approx(0.41)


async def test_save_is_upsert(matches) -> None:
    await matches.save("spotify", [miss("name:a|b")])
    await matches.save("spotify", [hit("name:a|b", "sp-track-9")])

    found = await matches.get_many("spotify", ["name:a|b"])

    assert found["name:a|b"].provider_track_id == "sp-track-9"
    assert found["name:a|b"].match_method is CatalogMatchMethod.search


async def test_provider_scopes_the_key(matches) -> None:
    await matches.save("spotify", [hit()])

    assert await matches.get_many("apple", [hit().lookup_key]) == {}


async def test_empty_inputs_are_no_ops(matches) -> None:
    await matches.save("spotify", [])

    assert await matches.get_many("spotify", []) == {}


# --- SQL ---------------------------------------------------------------------------


@pytest.fixture
async def sql_matches(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlCatalogMatchRepository]]:
    """Her test temiz tablolarla başlar.

    `TRUNCATE users CASCADE` `catalog_track_matches`'e dokunmuyor — tam olarak bu
    tasarımın istediği şey — o yüzden ayrıca temizleniyor.
    """
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.execute(text("TRUNCATE TABLE catalog_track_matches"))
        await session.commit()
        yield SqlUserRepository(session), SqlCatalogMatchRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_roundtrip(sql_matches) -> None:
    _, matches = sql_matches
    await matches.save("spotify", [hit()])

    found = await matches.get_many("spotify", [hit().lookup_key])

    assert found[hit().lookup_key].provider_track_id == "sp-track-1"
    assert found[hit().lookup_key].confidence == pytest.approx(0.93)
    assert found[hit().lookup_key].track_name == "Motion Sickness"


@requires_db
async def test_sql_negative_cache_roundtrip(sql_matches) -> None:
    _, matches = sql_matches
    await matches.save("spotify", [miss()])

    found = await matches.get_many("spotify", [miss().lookup_key])

    assert found[miss().lookup_key].provider_track_id is None
    assert found[miss().lookup_key].match_method is CatalogMatchMethod.none


@requires_db
async def test_sql_bulk_save_upserts_without_conflict_error(sql_matches) -> None:
    """Tek çağrıda birden çok satır ve tekrar yazım: `ON CONFLICT` yolu."""
    _, matches = sql_matches
    await matches.save("spotify", [hit("name:a|b", "sp-1"), hit("name:c|d", "sp-2")])
    await matches.save("spotify", [hit("name:a|b", "sp-99"), miss("name:e|f")])

    found = await matches.get_many("spotify", ["name:a|b", "name:c|d", "name:e|f"])

    assert found["name:a|b"].provider_track_id == "sp-99"
    assert found["name:c|d"].provider_track_id == "sp-2"
    assert found["name:e|f"].provider_track_id is None


@requires_db
async def test_sql_matches_survive_user_deletion(sql_matches) -> None:
    """Cache kullanıcı verisi değil; silinirse her yeni kullanıcı kotayı baştan yakar."""
    users, matches = sql_matches
    await users.ensure_user(USER_A, "a@example.com")
    await matches.save("spotify", [hit()])

    assert await users.delete_user(USER_A) is True

    found = await matches.get_many("spotify", [hit().lookup_key])
    assert hit().lookup_key in found


@requires_db
async def test_sql_empty_save_makes_no_statement(sql_matches) -> None:
    _, matches = sql_matches
    await matches.save("spotify", [])

    assert await matches.get_many("spotify", ["name:a|b"]) == {}
```

- [ ] **Step 6: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_repositories.py -q`
Expected: FAIL — `ImportError: cannot import name 'InMemoryCatalogMatchRepository'`

- [ ] **Step 7: Bellek içi implementasyonu yaz**

`apps/api/app/repositories/memory.py` — import bloğuna `CatalogMatch` ekle:

```python
from app.services.catalog.models import CatalogMatch
```

Dosyanın sonuna:

```python
class InMemoryCatalogMatchRepository:
    """Katalog çözümleme cache'i.

    `InMemoryUserRepository`'ye **bağlanmıyor**: bu depo kullanıcı kapsamlı değil ve
    kullanıcı silinince temizlenmemesi gerekiyor. `InMemoryArtistMetadataRepository`
    ile aynı gerekçe — diğer depoların `bind_*`/`drop_user` deseninin burada karşılığı
    yok.
    """

    def __init__(self) -> None:
        # (provider, lookup_key) → CatalogMatch
        self._store: dict[tuple[str, str], CatalogMatch] = {}

    async def get_many(self, provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]:
        found: dict[str, CatalogMatch] = {}
        for key in lookup_keys:
            match = self._store.get((provider, key))
            if match is not None:
                found[key] = match
        return found

    async def save(self, provider: str, matches: list[CatalogMatch]) -> None:
        for match in matches:
            self._store[(provider, match.lookup_key)] = match
```

- [ ] **Step 8: SQL implementasyonunu yaz**

`apps/api/app/repositories/sql.py` — `app.models` import listesine `CatalogTrackMatch` ekle (alfabetik: `ArtistIdentity` ile `EnrichmentJob` arasına) ve şu import'u ekle:

```python
from app.services.catalog.models import CatalogMatch, CatalogMatchMethod
```

Dosyanın sonuna:

```python
class SqlCatalogMatchRepository:
    """Katalog çözümleme cache'i.

    Kullanıcı kapsamlı değil: hiçbir sorgu `user_id` filtrelemiyor ve tablo `users`'a
    referans vermiyor (spec §3.3).
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_many(self, provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]:
        if not lookup_keys:
            return {}
        result = await self.session.execute(
            select(CatalogTrackMatch).where(
                CatalogTrackMatch.provider == provider,
                CatalogTrackMatch.lookup_key.in_(lookup_keys),
            )
        )
        return {row.lookup_key: _to_catalog_match(row) for row in result.scalars().all()}

    async def save(self, provider: str, matches: list[CatalogMatch]) -> None:
        if not matches:
            return
        now = datetime.now(UTC)
        statement = insert(CatalogTrackMatch).values(
            [
                {
                    "provider": provider,
                    "lookup_key": m.lookup_key,
                    "provider_track_id": m.provider_track_id,
                    "isrc": m.isrc,
                    "match_method": m.match_method.value,
                    "confidence": m.confidence,
                    "duration_ms": m.duration_ms,
                    "track_name": m.track_name,
                    "artist_name": m.artist_name,
                    "resolved_at": now,
                }
                for m in matches
            ]
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[CatalogTrackMatch.provider, CatalogTrackMatch.lookup_key],
                set_={
                    "provider_track_id": statement.excluded.provider_track_id,
                    "isrc": statement.excluded.isrc,
                    "match_method": statement.excluded.match_method,
                    "confidence": statement.excluded.confidence,
                    "duration_ms": statement.excluded.duration_ms,
                    "track_name": statement.excluded.track_name,
                    "artist_name": statement.excluded.artist_name,
                    "resolved_at": statement.excluded.resolved_at,
                },
            )
        )
        await self.session.commit()


def _to_catalog_match(row: CatalogTrackMatch) -> CatalogMatch:
    return CatalogMatch(
        lookup_key=row.lookup_key,
        provider_track_id=row.provider_track_id,
        match_method=CatalogMatchMethod(row.match_method),
        confidence=row.confidence,
        isrc=row.isrc,
        duration_ms=row.duration_ms,
        track_name=row.track_name,
        artist_name=row.artist_name,
    )
```

- [ ] **Step 9: Dependency'yi bağla**

`apps/api/app/api/dependencies.py`:

1. Import'lara ekle: `CatalogMatchRepository` (protocols'tan), `InMemoryCatalogMatchRepository` (memory'den), `SqlCatalogMatchRepository` (sql'den).
2. Mevcut `_memory_artists` / `_memory_jobs` singleton'larının yanına:

```python
# Süreç ömrü boyunca tek örnek: DATABASE_URL yoksa cache istekler arası korunmalı,
# yoksa anahtarsız `pnpm api:dev` her export'ta Spotify'a yeniden gider.
_memory_catalog_matches = InMemoryCatalogMatchRepository()
```

3. `get_enrichment_job_repository`'den sonra:

```python
async def get_catalog_match_repository(
    settings: SettingsDep,
) -> AsyncIterator[CatalogMatchRepository]:
    if not settings.has_database:
        yield _memory_catalog_matches
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlCatalogMatchRepository(session)
```

4. `Annotated` takma adlarının yanına:

```python
CatalogMatchRepoDep = Annotated[
    CatalogMatchRepository, Depends(get_catalog_match_repository)
]
```

- [ ] **Step 10: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_repositories.py -q`
Expected: bellek içi 6 test PASS. `TEST_DATABASE_URL` ayarlıysa 5 SQL testi de PASS; değilse `skipped`.

`TEST_DATABASE_URL` ayarlıysa çalıştırmak zorunlu — bu task'ın asıl iddiası
(`test_sql_matches_survive_user_deletion`) yalnızca orada doğrulanıyor.

- [ ] **Step 11: Tüm suite, lint, typecheck, migration kontrolü**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright && uv run alembic check`
Expected: hepsi temiz.

- [ ] **Step 12: Commit**

```bash
git add apps/api/app/models/catalog.py apps/api/app/models/__init__.py \
        apps/api/migrations/versions/0005_faz2d_catalog_matches.py \
        apps/api/app/repositories/protocols.py apps/api/app/repositories/memory.py \
        apps/api/app/repositories/sql.py apps/api/app/api/dependencies.py \
        apps/api/tests/test_catalog_repositories.py
git commit -m "feat(api): catalog match cache table and repositories"
```

---

### Task 4: Çözümleyici — dört adımlı merdiven

Task 1'in saf puanlamasını, Task 2'nin sağlayıcısını ve Task 3'ün cache'ini birleştiren orkestrasyon. Spotify'ı bilmez: yalnızca `CatalogProvider`, `CatalogMatchRepository` ve nötr modelleri görür.

**Files:**
- Create: `apps/api/app/services/catalog/resolver.py`
- Test: `apps/api/tests/test_catalog_resolver.py`

**Interfaces:**
- Consumes: `TrackRef`, `CatalogMatch`, `CatalogMatchMethod`, `Resolution`, `CatalogQuery` (Task 1); `matching.id_key/isrc_key/name_key/score_candidate/ACCEPT_THRESHOLD` (Task 1); `CatalogProvider` (Task 2); `SEARCH_CANDIDATE_LIMIT` (Task 2, `app.services.spotify.catalog`'tan **değil** — aşağıda `resolver.py` kendi sabitini tutuyor); `CatalogMatchRepository` (Task 3).
- Produces:
  - `TrackResolver(catalog, matches, *, provider="spotify", concurrency=5, deadline_seconds=15.0, clock=time.monotonic)`
  - `TrackResolver.resolve(refs: list[TrackRef]) -> list[Resolution]` — girdi sırasını korur
  - Sabitler: `RESOLVE_CONCURRENCY = 5`, `RESOLVE_DEADLINE_SECONDS = 15.0`, `SEARCH_CANDIDATES = 5`

- [ ] **Step 1: Başarısız testi yaz**

`apps/api/tests/test_catalog_resolver.py`:

```python
"""Katalog çözümleme merdiveninin davranışı.

Dört adım, cache, negatif cache, deadline ve sağlayıcı hatası. Sahte `CatalogProvider`
her çağrıyı kaydediyor: merdivenin gereksiz ağ çağrısı yapmadığı burada sabitleniyor —
`MVP §8.4`'ün öncelik sırasının bütün amacı çağrı hacmini düşürmek.
"""

from __future__ import annotations

import pytest

from app.repositories.memory import InMemoryCatalogMatchRepository
from app.services.catalog.models import CatalogMatchMethod, CatalogQuery, TrackRef
from app.services.catalog.resolver import TrackResolver
from app.services.music.models import ProviderTrack


def track(
    provider_id: str = "sp-1",
    name: str = "Motion Sickness",
    artists: list[str] | None = None,
    duration_ms: int | None = 240_000,
    isrc: str | None = "USQX91702183",
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=provider_id,
        name=name,
        artist_names=artists or ["Phoebe Bridgers"],
        artist_provider_ids=["sp-a1"],
        album_name="Stranger in the Alps",
        isrc=isrc,
        duration_ms=duration_ms,
    )


class FakeCatalog:
    """Çağrıları kaydeden sahte sağlayıcı.

    `tracks`: `get_tracks` için kimlik → parça. `searches`: sorgu imzası → sonuç listesi.
    Kayıtlı olmayan sorgu boş liste döner (Spotify'ın "sonuç yok" davranışı).
    """

    def __init__(
        self,
        tracks: dict[str, ProviderTrack] | None = None,
        searches: dict[str, list[ProviderTrack]] | None = None,
        fail_on: set[str] | None = None,
    ) -> None:
        self._tracks = tracks or {}
        self._searches = searches or {}
        self._fail_on = fail_on or set()
        self.get_tracks_calls: list[list[str]] = []
        self.search_calls: list[CatalogQuery] = []

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        self.get_tracks_calls.append(list(provider_ids))
        return {i: self._tracks[i] for i in provider_ids if i in self._tracks}

    async def search_tracks(self, query: CatalogQuery, limit: int) -> list[ProviderTrack]:
        self.search_calls.append(query)
        key = query.isrc or f"{query.artist_name}|{query.track_name}"
        if key in self._fail_on:
            raise RuntimeError("sağlayıcı patladı")
        return self._searches.get(key, [])[:limit]


def make_resolver(catalog: FakeCatalog, **kwargs) -> TrackResolver:
    return TrackResolver(catalog, InMemoryCatalogMatchRepository(), **kwargs)


REF = TrackRef(track_name="Motion Sickness", artist_name="Phoebe Bridgers", duration_ms=240_000)


# --- 1. adım: mevcut kimliği doğrulama ---------------------------------------------


async def test_existing_id_is_verified_without_search() -> None:
    catalog = FakeCatalog(tracks={"sp-1": track()})
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        provider_track_id="sp-1",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-1"
    assert result.match_method is CatalogMatchMethod.provider_id
    assert result.confidence == pytest.approx(1.0)
    assert catalog.search_calls == []


async def test_id_verification_is_batched_across_refs() -> None:
    """50 parça için 50 ayrı `get_tracks` çağrısı kotayı boşa yakar."""
    catalog = FakeCatalog(tracks={"sp-1": track("sp-1"), "sp-2": track("sp-2", "Kyoto")})
    refs = [
        TrackRef(track_name="Motion Sickness", artist_name="Phoebe Bridgers", provider_track_id="sp-1"),
        TrackRef(track_name="Kyoto", artist_name="Phoebe Bridgers", provider_track_id="sp-2"),
    ]

    results = await make_resolver(catalog).resolve(refs)

    assert [r.provider_track_id for r in results] == ["sp-1", "sp-2"]
    assert catalog.get_tracks_calls == [["sp-1", "sp-2"]]


async def test_id_missing_from_catalog_falls_through_to_search() -> None:
    """Parça Spotify'dan kaldırılmış olabilir; merdiven durmamalı."""
    catalog = FakeCatalog(
        tracks={},
        searches={"Phoebe Bridgers|Motion Sickness": [track("sp-new")]},
    )
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        duration_ms=240_000,
        provider_track_id="sp-gone",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-new"
    assert result.match_method is CatalogMatchMethod.search


# --- 2. adım: ISRC -----------------------------------------------------------------


async def test_isrc_resolves_without_name_search() -> None:
    catalog = FakeCatalog(searches={"USQX91702183": [track("sp-isrc")]})
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        isrc="USQX91702183",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-isrc"
    assert result.match_method is CatalogMatchMethod.isrc
    assert result.confidence == pytest.approx(1.0)
    assert [q.isrc for q in catalog.search_calls] == ["USQX91702183"]


async def test_isrc_miss_falls_through_to_name_search() -> None:
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-name")]})
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        duration_ms=240_000,
        isrc="USQX91702183",
    )

    [result] = await make_resolver(catalog).resolve([ref])

    assert result.provider_track_id == "sp-name"
    assert result.match_method is CatalogMatchMethod.search
    assert len(catalog.search_calls) == 2


# --- 3. adım: ad araması -----------------------------------------------------------


async def test_best_candidate_wins() -> None:
    catalog = FakeCatalog(
        searches={
            "Phoebe Bridgers|Motion Sickness": [
                track("sp-wrong", "Motion Sickness", ["Some Cover Band"]),
                track("sp-right", "Motion Sickness", ["Phoebe Bridgers"]),
            ]
        }
    )

    [result] = await make_resolver(catalog).resolve([REF])

    assert result.provider_track_id == "sp-right"
    assert result.confidence == pytest.approx(1.0)


async def test_all_candidates_eliminated_is_low_confidence() -> None:
    catalog = FakeCatalog(
        searches={
            "Phoebe Bridgers|Motion Sickness": [
                track("sp-wrong", "Motion Sickness", ["Some Cover Band"])
            ]
        }
    )

    [result] = await make_resolver(catalog).resolve([REF])

    assert result.provider_track_id is None
    assert result.match_method is CatalogMatchMethod.none
    assert result.reason == "low_confidence"


async def test_no_candidates_is_no_match() -> None:
    [result] = await make_resolver(FakeCatalog()).resolve([REF])

    assert result.provider_track_id is None
    assert result.reason == "no_match"
    assert result.confidence is None


async def test_search_limit_is_five() -> None:
    """Beşten fazla aday puanlamada işe yaramıyor; limit sağlayıcıya geçiyor."""
    catalog = FakeCatalog(
        searches={"Phoebe Bridgers|Motion Sickness": [track(f"sp-{i}") for i in range(10)]}
    )

    await make_resolver(catalog).resolve([REF])

    assert len(catalog.search_calls) == 1


# --- Cache -------------------------------------------------------------------------


async def test_second_resolve_uses_cache_and_makes_no_call() -> None:
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1")]})
    matches = InMemoryCatalogMatchRepository()

    first = await TrackResolver(catalog, matches).resolve([REF])
    calls_after_first = len(catalog.search_calls)
    second = await TrackResolver(catalog, matches).resolve([REF])

    assert first[0].provider_track_id == second[0].provider_track_id == "sp-1"
    assert len(catalog.search_calls) == calls_after_first


async def test_negative_cache_prevents_repeat_search() -> None:
    """Bu olmadan her export aynı çözümsüz parçalar için Spotify'a yeniden gider."""
    catalog = FakeCatalog()
    matches = InMemoryCatalogMatchRepository()

    await TrackResolver(catalog, matches).resolve([REF])
    calls_after_first = len(catalog.search_calls)
    [result] = await TrackResolver(catalog, matches).resolve([REF])

    assert len(catalog.search_calls) == calls_after_first
    assert result.provider_track_id is None
    assert result.reason == "no_match"


async def test_cached_negative_on_isrc_still_tries_name_search() -> None:
    """Negatif ISRC cache'i merdiveni durdurmamalı; canlı ISRC miss'i de durdurmuyor."""
    catalog = FakeCatalog()
    matches = InMemoryCatalogMatchRepository()
    ref = TrackRef(
        track_name="Motion Sickness",
        artist_name="Phoebe Bridgers",
        duration_ms=240_000,
        isrc="USQX91702183",
    )

    await TrackResolver(catalog, matches).resolve([ref])
    catalog._searches["Phoebe Bridgers|Motion Sickness"] = [track("sp-late")]
    catalog.search_calls.clear()

    [result] = await TrackResolver(catalog, matches).resolve([ref])

    # ISRC adımı cache'ten negatif geldi (ağa çıkmadı), ad araması yine denendi.
    assert [q.isrc for q in catalog.search_calls] == [None]
    assert result.provider_track_id == "sp-late"


# --- Deadline ve hata --------------------------------------------------------------


async def test_deadline_skips_remaining_refs_without_calling() -> None:
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1")]})
    ticks = iter([0.0, 0.0, 99.0, 99.0, 99.0, 99.0])

    resolver = TrackResolver(
        catalog,
        InMemoryCatalogMatchRepository(),
        concurrency=1,
        deadline_seconds=15.0,
        clock=lambda: next(ticks),
    )
    results = await resolver.resolve([REF, REF])

    assert results[0].provider_track_id == "sp-1"
    assert results[1].provider_track_id is None
    assert results[1].reason == "deadline"


async def test_deadline_result_is_not_cached() -> None:
    """Süre dolduğu için denenmemiş parça, sonraki export'ta yeniden denenmeli."""
    catalog = FakeCatalog(searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1")]})
    matches = InMemoryCatalogMatchRepository()
    ticks = iter([0.0, 99.0, 99.0])

    await TrackResolver(
        catalog, matches, concurrency=1, deadline_seconds=15.0, clock=lambda: next(ticks)
    ).resolve([REF])

    [result] = await TrackResolver(catalog, matches).resolve([REF])
    assert result.provider_track_id == "sp-1"


async def test_provider_error_skips_one_ref_only() -> None:
    catalog = FakeCatalog(
        searches={"Phoebe Bridgers|Kyoto": [track("sp-2", "Kyoto")]},
        fail_on={"Phoebe Bridgers|Motion Sickness"},
    )
    other = TrackRef(track_name="Kyoto", artist_name="Phoebe Bridgers", duration_ms=240_000)

    results = await make_resolver(catalog).resolve([REF, other])

    assert results[0].reason == "provider_error"
    assert results[1].provider_track_id == "sp-2"


async def test_provider_error_is_not_cached() -> None:
    catalog = FakeCatalog(fail_on={"Phoebe Bridgers|Motion Sickness"})
    matches = InMemoryCatalogMatchRepository()

    await TrackResolver(catalog, matches).resolve([REF])
    catalog._fail_on.clear()
    catalog._searches["Phoebe Bridgers|Motion Sickness"] = [track("sp-ok")]

    [result] = await TrackResolver(catalog, matches).resolve([REF])
    assert result.provider_track_id == "sp-ok"


async def test_empty_input_returns_empty_and_makes_no_call() -> None:
    catalog = FakeCatalog()

    assert await make_resolver(catalog).resolve([]) == []
    assert catalog.get_tracks_calls == []
    assert catalog.search_calls == []


async def test_order_is_preserved() -> None:
    catalog = FakeCatalog(
        searches={
            "Phoebe Bridgers|Motion Sickness": [track("sp-1")],
            "Phoebe Bridgers|Kyoto": [track("sp-2", "Kyoto")],
        }
    )
    refs = [
        TrackRef(track_name="Kyoto", artist_name="Phoebe Bridgers", duration_ms=240_000),
        REF,
    ]

    results = await make_resolver(catalog).resolve(refs)

    assert [r.provider_track_id for r in results] == ["sp-2", "sp-1"]
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_resolver.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.catalog.resolver'`

- [ ] **Step 3: `resolver.py`'yi yaz**

`apps/api/app/services/catalog/resolver.py`:

```python
"""Parça çözümleme merdiveni.

`MVP §8.4`'ün eşleştirme öncelik sırasını uygular. Spotify'ı bilmez: yalnızca
`CatalogProvider`, `CatalogMatchRepository` ve nötr modelleri görür.

Merdivenin amacı çağrı hacmini düşürmek, o yüzden iki optimizasyon zorunlu:
1. Tüm kimlik doğrulamaları **tek** `get_tracks` çağrısında toplanıyor.
2. Cache tüm anahtarlar için **tek** `get_many` çağrısında okunuyor.

Negatif cache adımı durdurmuyor: ISRC'si cache'te "bulunamadı" olan parça yine ad
aramasına düşüyor — canlı ISRC miss'i de öyle davranıyor, ikisinin ayrışması sinsi bir
hata olurdu.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from app.repositories.protocols import CatalogMatchRepository
from app.services.catalog.matching import (
    ACCEPT_THRESHOLD,
    id_key,
    isrc_key,
    name_key,
    score_candidate,
)
from app.services.catalog.models import (
    CatalogMatch,
    CatalogMatchMethod,
    CatalogQuery,
    Resolution,
    TrackRef,
)
from app.services.catalog.protocols import CatalogProvider

logger = logging.getLogger(__name__)

# Spotify'ın limiti kayan 30 saniyelik pencere, MusicBrainz'in sert 1 istek/sn'si gibi
# değil; token bucket gerekmiyor, küçük bir eşzamanlı havuz yeterli.
RESOLVE_CONCURRENCY = 5

# Export kullanıcı ekranda beklerken çalışıyor. Süre aşılırsa kalanlar denenmeden
# atlanıyor ve raporlanıyor — asla süresiz bloklanmıyor.
RESOLVE_DEADLINE_SECONDS = 15.0

# Beşten fazla aday puanlamada işe yaramıyor: Spotify alakalıya göre sıralıyor ve
# altıncı sonuç pratikte hep eleniyor.
SEARCH_CANDIDATES = 5


class TrackResolver:
    def __init__(
        self,
        catalog: CatalogProvider,
        matches: CatalogMatchRepository,
        *,
        provider: str = "spotify",
        concurrency: int = RESOLVE_CONCURRENCY,
        deadline_seconds: float = RESOLVE_DEADLINE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._catalog = catalog
        self._matches = matches
        self._provider = provider
        self._semaphore = asyncio.Semaphore(concurrency)
        self._deadline_seconds = deadline_seconds
        self._clock = clock

    async def resolve(self, refs: list[TrackRef]) -> list[Resolution]:
        """Girdi sırasını koruyarak çözümler. Yeni bulguları cache'e yazar."""
        if not refs:
            return []

        deadline_at = self._clock() + self._deadline_seconds
        cache = await self._matches.get_many(self._provider, _all_keys(refs))
        verified = await self._verify_ids(refs, cache)

        pending: list[CatalogMatch] = []
        results = await asyncio.gather(
            *(self._resolve_one(ref, cache, verified, pending, deadline_at) for ref in refs)
        )
        if pending:
            await self._matches.save(self._provider, pending)
        return list(results)

    async def _verify_ids(
        self, refs: list[TrackRef], cache: dict[str, CatalogMatch]
    ) -> dict[str, CatalogMatch]:
        """Cache'te olmayan tüm `provider_track_id`'leri tek çağrıda doğrular."""
        wanted = [
            ref.provider_track_id
            for ref in refs
            if ref.provider_track_id and id_key(ref.provider_track_id) not in cache
        ]
        if not wanted:
            return {}
        # Sıra korunarak tekilleştiriliyor: testte çağrı imzası deterministik olsun.
        unique = list(dict.fromkeys(wanted))
        try:
            found = await self._catalog.get_tracks(unique)
        except Exception:  # noqa: BLE001
            logger.warning("Katalog kimlik doğrulaması başarısız; ad aramasına düşülüyor")
            return {}

        verified: dict[str, CatalogMatch] = {}
        for provider_track_id in unique:
            track = found.get(provider_track_id)
            key = id_key(provider_track_id)
            if track is None:
                # Kimlik katalogda yok (parça kaldırılmış). Negatif olarak yazılıyor;
                # merdiven ad aramasına düşecek.
                verified[key] = CatalogMatch(
                    lookup_key=key,
                    provider_track_id=None,
                    match_method=CatalogMatchMethod.none,
                )
                continue
            verified[key] = _match_from_track(key, track, CatalogMatchMethod.provider_id, 1.0)
        return verified

    async def _resolve_one(
        self,
        ref: TrackRef,
        cache: dict[str, CatalogMatch],
        verified: dict[str, CatalogMatch],
        pending: list[CatalogMatch],
        deadline_at: float,
    ) -> Resolution:
        known = {**cache, **verified}

        # 1. adım: mevcut kimlik. Ağ çağrısı `_verify_ids`'te toplu yapıldı.
        if ref.provider_track_id:
            match = known.get(id_key(ref.provider_track_id))
            if match is not None:
                if match.lookup_key in verified and match.lookup_key not in cache:
                    pending.append(match)
                if match.provider_track_id is not None:
                    return _resolved(ref, match)

        # 2. adım: ISRC.
        if ref.isrc:
            key = isrc_key(ref.isrc)
            match = known.get(key)
            if match is None:
                if self._clock() >= deadline_at:
                    return _skipped(ref, "deadline")
                try:
                    match = await self._search(key, CatalogQuery(isrc=ref.isrc), limit=1)
                except Exception:  # noqa: BLE001
                    logger.warning("ISRC araması başarısız: %s", ref.track_name)
                    return _skipped(ref, "provider_error")
                pending.append(match)
            if match.provider_track_id is not None:
                return _resolved(ref, match)

        # 3. adım: ad araması.
        key = name_key(ref.artist_name, ref.track_name)
        match = known.get(key)
        if match is None:
            if self._clock() >= deadline_at:
                return _skipped(ref, "deadline")
            try:
                match = await self._search_by_name(key, ref)
            except Exception:  # noqa: BLE001
                logger.warning("Ad araması başarısız: %s", ref.track_name)
                return _skipped(ref, "provider_error")
            pending.append(match)

        if match.provider_track_id is not None:
            return _resolved(ref, match)

        # 4. adım: çözülemedi. `confidence` doluysa aday çıkmış ama eşiği geçememiş.
        reason = "low_confidence" if match.confidence is not None else "no_match"
        return _skipped(ref, reason, confidence=match.confidence)

    async def _search(self, key: str, query: CatalogQuery, *, limit: int) -> CatalogMatch:
        """ISRC araması: ilk sonuç kesin eşleşme, puanlamaya gerek yok."""
        async with self._semaphore:
            candidates = await self._catalog.search_tracks(query, limit)
        if not candidates:
            return CatalogMatch(
                lookup_key=key,
                provider_track_id=None,
                match_method=CatalogMatchMethod.none,
            )
        return _match_from_track(key, candidates[0], CatalogMatchMethod.isrc, 1.0)

    async def _search_by_name(self, key: str, ref: TrackRef) -> CatalogMatch:
        async with self._semaphore:
            candidates = await self._catalog.search_tracks(
                CatalogQuery(track_name=ref.track_name, artist_name=ref.artist_name),
                SEARCH_CANDIDATES,
            )
        if not candidates:
            # `confidence=None`: hiç aday çıkmadı, reddedilecek bir puan da yok.
            return CatalogMatch(
                lookup_key=key,
                provider_track_id=None,
                match_method=CatalogMatchMethod.none,
            )

        scored = [(score_candidate(ref, c), c) for c in candidates]
        best_score, best = max(scored, key=lambda pair: pair[0].score)
        if best_score.eliminated or best_score.score < ACCEPT_THRESHOLD:
            return CatalogMatch(
                lookup_key=key,
                provider_track_id=None,
                match_method=CatalogMatchMethod.none,
                confidence=best_score.score,
            )
        return _match_from_track(key, best, CatalogMatchMethod.search, best_score.score)


def _all_keys(refs: list[TrackRef]) -> list[str]:
    keys: list[str] = []
    for ref in refs:
        if ref.provider_track_id:
            keys.append(id_key(ref.provider_track_id))
        if ref.isrc:
            keys.append(isrc_key(ref.isrc))
        keys.append(name_key(ref.artist_name, ref.track_name))
    return list(dict.fromkeys(keys))


def _match_from_track(
    key: str, track: object, method: CatalogMatchMethod, confidence: float
) -> CatalogMatch:
    # `ProviderTrack` import'u döngü yaratmıyor ama imza gevşek tutuldu: yalnızca
    # okunan alanlar önemli.
    return CatalogMatch(
        lookup_key=key,
        provider_track_id=getattr(track, "provider_id"),
        match_method=method,
        confidence=confidence,
        isrc=getattr(track, "isrc", None),
        duration_ms=getattr(track, "duration_ms", None),
        track_name=getattr(track, "name", None),
        artist_name=next(iter(getattr(track, "artist_names", []) or []), None),
    )


def _resolved(ref: TrackRef, match: CatalogMatch) -> Resolution:
    return Resolution(
        ref=ref,
        provider_track_id=match.provider_track_id,
        match_method=match.match_method,
        confidence=match.confidence,
    )


def _skipped(ref: TrackRef, reason: str, *, confidence: float | None = None) -> Resolution:
    return Resolution(
        ref=ref,
        provider_track_id=None,
        match_method=CatalogMatchMethod.none,
        confidence=confidence,
        reason=reason,
    )
```

- [ ] **Step 4: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_resolver.py -q`
Expected: PASS (19 test).

`test_deadline_skips_remaining_refs_without_calling` başarısız olursa `clock` çağrı sayısı beklenenden farklı demektir: `resolve()` bir kez (deadline hesabı), sonra her ref için adım başına bir kez çağırıyor. `ticks` listesini gerçek çağrı sayısına göre uzat — testin iddiası çağrı sayısı değil, **ikinci ref'in `deadline` ile atlanması**.

- [ ] **Step 5: `_match_from_track` imzasını sıkılaştır**

`getattr` ile gevşek yazım pyright'ı susturmak için değil, gereksiz. `track: ProviderTrack` olarak yaz ve doğrudan alan erişimine geçir:

```python
def _match_from_track(
    key: str, track: ProviderTrack, method: CatalogMatchMethod, confidence: float
) -> CatalogMatch:
    return CatalogMatch(
        lookup_key=key,
        provider_track_id=track.provider_id,
        match_method=method,
        confidence=confidence,
        isrc=track.isrc,
        duration_ms=track.duration_ms,
        track_name=track.name,
        artist_name=next(iter(track.artist_names), None),
    )
```

ve import'a ekle: `from app.services.music.models import ProviderTrack`.

- [ ] **Step 6: Testler, lint, typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`
Expected: hepsi temiz. `ruff` `BLE001` (blind except) uyarısı veriyorsa `# noqa: BLE001` yorumları yerinde — üç yerde de kasıtlı: bir parçanın hatası tüm export'u düşürmemeli.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/catalog/resolver.py apps/api/tests/test_catalog_resolver.py
git commit -m "feat(api): track resolution ladder with cache and deadline"
```

---

### Task 5: Spotify playlist yazıcısı

`SpotifyClient` bugün yalnızca `GET` yapıyor. İki yazma metodu ve `PlaylistExporter`'ın Spotify implementasyonu. Partileme burada, orkestrasyonda değil.

**Files:**
- Modify: `apps/api/app/services/spotify/errors.py`
- Modify: `apps/api/app/services/spotify/client.py`
- Create: `apps/api/app/services/catalog/errors.py`
- Create: `apps/api/app/services/spotify/export.py`
- Test: `apps/api/tests/test_spotify_export.py`

**Interfaces:**
- Consumes: `PlaylistExporter` Protocol (Task 2); mevcut `build_client`, `send_with_retry`, `API_BASE_URL`.
- Produces:
  - `SpotifyNotFound(SpotifyError)` — 404 için ayrı tip
  - `TargetPlaylistMissing(Exception)` — sağlayıcıdan bağımsız; `app.services.catalog.errors`
  - `SpotifyClient.post_json(path, body, *, expected=(201,)) -> dict`
  - `SpotifyClient.put_json(path, body, *, expected=(200, 201)) -> dict`
  - `SpotifyPlaylistExporter(access_token, *, prefer_ipv4=False, transport=None)`
  - Sabit: `PLAYLIST_WRITE_BATCH = 100`

- [ ] **Step 1: Hata tipini ekle**

`apps/api/app/services/spotify/errors.py` — `SpotifyUnavailable`'dan sonra:

```python
class SpotifyNotFound(SpotifyError):
    """İstenen Spotify kaynağı yok. → çağıran karar verir.

    Ayrı tip olması export için gerekli: kullanıcı playlist'i Spotify'da silmişse
    içeriği değiştirmek 404 veriyor ve doğru tepki hata değil, yenisini açmak.
    """
```

`apps/api/app/services/catalog/errors.py` oluştur:

```python
"""Katalog ve export katmanının sağlayıcıdan bağımsız hataları."""

from __future__ import annotations


class TargetPlaylistMissing(Exception):
    """Sağlayıcıdaki hedef playlist yok; büyük olasılıkla kullanıcı silmiş.

    `SpotifyNotFound`'ın nötr karşılığı. Orkestrasyon (`services/playlists/export.py`)
    Spotify'ı bilmemeli, o yüzden adaptör kendi hatasını sınırda buna çeviriyor —
    `SpotifyUnavailable`'ın endpoint'te 502'ye çevrilmesiyle aynı ilke.
    """
```

- [ ] **Step 2: Yazma metotları için başarısız testi yaz**

`apps/api/tests/test_spotify_export.py`:

```python
"""Spotify playlist yazımı.

Partilemenin **adaptörde** olduğu burada sabitleniyor: `PlaylistExporter` arayüzü tek
çağrıda tüm listeyi alıyor, Spotify'ın çağrı başına 100 URI sınırı bu dosyanın içinde
kalıyor. Sessizce kesilen bir playlist'in teşhisi zor olduğu için MVP tavanı (50) bugün
partilemeyi tetiklemese de test ediliyor.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.services.catalog.errors import TargetPlaylistMissing
from app.services.spotify.errors import SpotifyUnavailable
from app.services.spotify.export import SpotifyPlaylistExporter


def make_exporter(handler) -> SpotifyPlaylistExporter:
    return SpotifyPlaylistExporter("BQA-access", transport=httpx.MockTransport(handler))


def body_of(request: httpx.Request) -> dict:
    return json.loads(request.content.decode())


async def test_create_playlist_posts_to_user_endpoint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/users/spotify-user-1/playlists"
        assert body_of(request) == {
            "name": "Gece Yürüyüşü",
            "description": "Undertone tarafından üretildi.",
            "public": False,
        }
        return httpx.Response(201, json={"id": "playlist-1"})

    result = await make_exporter(handler).create_playlist(
        "spotify-user-1", "Gece Yürüyüşü", "Undertone tarafından üretildi.", public=False
    )

    assert result == "playlist-1"


async def test_create_playlist_honours_public_flag() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert body_of(request)["public"] is True
        return httpx.Response(201, json={"id": "playlist-2"})

    await make_exporter(handler).create_playlist("u", "t", "d", public=True)


async def test_create_playlist_failure_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_exporter(handler).create_playlist("u", "t", "d", public=False)


async def test_replace_tracks_puts_single_batch() -> None:
    calls: list[tuple[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, body_of(request)["uris"]))
        return httpx.Response(200, json={"snapshot_id": "snap-1"})

    await make_exporter(handler).replace_tracks("playlist-1", ["a", "b"])

    assert calls == [("PUT", ["spotify:track:a", "spotify:track:b"])]


async def test_replace_tracks_splits_over_hundred() -> None:
    """İlk parti PUT (içeriği değiştirir), kalanlar POST (ekler)."""
    calls: list[tuple[str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, len(body_of(request)["uris"])))
        return httpx.Response(201, json={"snapshot_id": "snap"})

    ids = [f"t{i}" for i in range(250)]
    await make_exporter(handler).replace_tracks("playlist-1", ids)

    assert calls == [("PUT", 100), ("POST", 100), ("POST", 50)]


async def test_replace_tracks_with_empty_list_clears_playlist() -> None:
    calls: list[tuple[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, body_of(request)["uris"]))
        return httpx.Response(200, json={"snapshot_id": "snap"})

    await make_exporter(handler).replace_tracks("playlist-1", [])

    assert calls == [("PUT", [])]


async def test_replace_tracks_404_raises_neutral_missing_error() -> None:
    """Kullanıcı playlist'i Spotify'da silmiş olabilir; çağıran yenisini açacak.

    Orkestrasyon Spotify'ı bilmemeli, o yüzden sınırda nötr tipe çevriliyor.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"status": 404}})

    with pytest.raises(TargetPlaylistMissing):
        await make_exporter(handler).replace_tracks("gone", ["a"])


async def test_replace_tracks_500_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_exporter(handler).replace_tracks("playlist-1", ["a"])
```

- [ ] **Step 3: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_export.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.spotify.export'`

- [ ] **Step 4: `client.py`'ye yazma metotlarını ekle**

`apps/api/app/services/spotify/client.py` — import'a `SpotifyNotFound` ekle:

```python
from app.services.spotify.errors import SpotifyNotFound, SpotifyUnavailable
```

`get_json` ile `probe` arasına:

```python
    async def _write(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        expected: tuple[int, ...],
    ) -> dict[str, Any]:
        """Yetkili yazma; 429'da bir kez yeniden dener.

        429 "istek işlenmedi" demek, o yüzden POST'u yeniden denemek kopya oluşturmuyor.
        404 ayrı tipe çevriliyor: playlist yazımında doğru tepki hata değil, yenisini
        açmak.
        """
        response = await send_with_retry(
            self._client,
            lambda client: client.request(method, f"{API_BASE_URL}{path}", json=body),
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            raise SpotifyNotFound(f"Spotify {path} kaynağı bulunamadı")
        if response.status_code not in expected:
            raise SpotifyUnavailable(f"Spotify {path} çağrısı {response.status_code} döndü")
        # Spotify bazı yazma uçlarında boş gövde döndürüyor; JSON bekleyen çağıran yok.
        if not response.content:
            return {}
        return response.json()

    async def post_json(
        self,
        path: str,
        body: dict[str, Any],
        *,
        expected: tuple[int, ...] = (httpx.codes.CREATED,),
    ) -> dict[str, Any]:
        return await self._write("POST", path, body, expected)

    async def put_json(
        self,
        path: str,
        body: dict[str, Any],
        *,
        expected: tuple[int, ...] = (httpx.codes.OK, httpx.codes.CREATED),
    ) -> dict[str, Any]:
        return await self._write("PUT", path, body, expected)
```

- [ ] **Step 5: `export.py`'yi yaz**

`apps/api/app/services/spotify/export.py`:

```python
"""Spotify playlist yazımı.

Yalnızca izin verilen uçlar: `POST /v1/users/{id}/playlists`,
`PUT|POST /v1/playlists/{id}/tracks`.

Playlist sahibi kullanıcı kimliği isteniyor çünkü Spotify'ın playlist oluşturma ucu
`/v1/me/playlists` değil `/v1/users/{user_id}/playlists`. Kimlik 2A'dan beri
`streaming_connections.provider_user_id`'de duruyor, ekstra `/v1/me` çağrısı yok.

404, sınırda `TargetPlaylistMissing`'e çevriliyor: orkestrasyon Spotify'ı bilmemeli.
"""

from __future__ import annotations

import httpx

from app.services.catalog.errors import TargetPlaylistMissing
from app.services.spotify.client import SpotifyClient
from app.services.spotify.errors import SpotifyNotFound

# Spotify'ın çağrı başına URI tavanı. MVP playlist tavanı 50, yani bugün tetiklenmiyor;
# yine de uygulanıyor çünkü sessizce kesilen bir playlist'in teşhisi zor.
PLAYLIST_WRITE_BATCH = 100


class SpotifyPlaylistExporter:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = SpotifyClient(access_token, prefer_ipv4=prefer_ipv4, transport=transport)

    async def create_playlist(
        self, owner_id: str, title: str, description: str, *, public: bool
    ) -> str:
        payload = await self._client.post_json(
            f"/v1/users/{owner_id}/playlists",
            {"name": title, "description": description, "public": public},
        )
        return str(payload["id"])

    async def replace_tracks(self, playlist_id: str, provider_track_ids: list[str]) -> None:
        """İçeriği verilen listeyle değiştirir.

        İlk parti `PUT`: mevcut içeriği siler, yani butona ikinci basış kopya
        oluşturmuyor. Kalan partiler `POST` ile ekleniyor — `PUT` her çağrıda baştan
        yazacağı için ikinci parti birincisini silerdi.
        """
        uris = [f"spotify:track:{i}" for i in provider_track_ids]
        batches = [
            uris[start : start + PLAYLIST_WRITE_BATCH]
            for start in range(0, len(uris), PLAYLIST_WRITE_BATCH)
        ] or [[]]

        try:
            await self._client.put_json(
                f"/v1/playlists/{playlist_id}/tracks", {"uris": batches[0]}
            )
            for batch in batches[1:]:
                await self._client.post_json(
                    f"/v1/playlists/{playlist_id}/tracks", {"uris": batch}
                )
        except SpotifyNotFound as exc:
            raise TargetPlaylistMissing(playlist_id) from exc
```

- [ ] **Step 6: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_export.py tests/test_spotify_http.py -q`
Expected: PASS. `test_spotify_http.py` da çalıştırılıyor çünkü `send_with_retry` artık `client.request` ile de kullanılıyor.

- [ ] **Step 7: Tüm suite, lint, typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/services/spotify/errors.py apps/api/app/services/spotify/client.py \
        apps/api/app/services/spotify/export.py apps/api/tests/test_spotify_export.py
git commit -m "feat(api): Spotify playlist writer with batched track replacement"
```

---

### Task 6: Playlist repository

Playlist'e kimliğiyle erişim ve export durumunu yazma. `GenerationRepository`'ye eklenmedi: o arayüz üretim yaşam döngüsüyle ilgili, bu ayrı bir sorumluluk.

**Files:**
- Modify: `apps/api/app/repositories/protocols.py`
- Modify: `apps/api/app/repositories/memory.py`
- Modify: `apps/api/app/repositories/sql.py`
- Modify: `apps/api/app/api/dependencies.py`
- Modify: `apps/api/tests/conftest.py`
- Test: `apps/api/tests/test_catalog_repositories.py` (aynı dosyaya eklenir)

**Interfaces:**
- Consumes: mevcut `app.schemas.generation.Playlist`, `PlaylistItem`; ORM `GeneratedPlaylist`, `GeneratedPlaylistItem`.
- Produces:
  - `PlaylistRepository` Protocol: `get(user_id, playlist_id) -> Playlist | None`, `save_resolutions(playlist_id, resolutions: dict[int, str]) -> None`, `set_provider_playlist_id(playlist_id, provider_playlist_id) -> None`
  - `InMemoryPlaylistRepository(generations: InMemoryGenerationRepository)`, `SqlPlaylistRepository(session)`
  - `InMemoryGenerationRepository.iter_all()` — yeni public yardımcı
  - `app.api.dependencies.PlaylistRepoDep`

- [ ] **Step 1: Protocol'ü ekle**

`apps/api/app/repositories/protocols.py` — `CatalogMatchRepository`'den önce:

```python
class PlaylistRepository(Protocol):
    """Üretilmiş playlist'e kimliğiyle erişim ve export durumu.

    `GenerationRepository`'den ayrı: o arayüz üretim yaşam döngüsünü (oluştur, listele,
    oku) modelliyor. Sınır tipi olarak yine `app.schemas.generation.Playlist`
    kullanılıyor — bu dosyanın başındaki geçici istisnanın aynısı, Faz 4'te ikisi
    birlikte domain modeline geçecek.
    """

    async def get(self, user_id: str, playlist_id: str) -> Playlist | None:
        """Sahiplik kontrollü okuma. Başkasının playlist'i `None` döner."""
        ...

    async def save_resolutions(self, playlist_id: str, resolutions: dict[int, str]) -> None:
        """`position` → `provider_track_id`. İkinci export anında olsun diye yazılıyor."""
        ...

    async def set_provider_playlist_id(
        self, playlist_id: str, provider_playlist_id: str
    ) -> None: ...
```

`Playlist`'i import etmek için mevcut satırı genişlet:

```python
from app.schemas.generation import Generation, Playlist
```

- [ ] **Step 2: Başarısız testi yaz**

`apps/api/tests/test_catalog_repositories.py` dosyasının sonuna ekle. Üstteki import bloğunu da genişlet:

```python
from datetime import UTC, datetime

from app.repositories.memory import (
    InMemoryCatalogMatchRepository,
    InMemoryGenerationRepository,
    InMemoryPlaylistRepository,
)
from app.repositories.sql import (
    SqlCatalogMatchRepository,
    SqlGenerationRepository,
    SqlPlaylistRepository,
    SqlUserRepository,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
```

Ve testler:

```python
# --- Playlist deposu ---------------------------------------------------------------

PLAYLIST_ID = str(uuid.uuid4())


def make_generation(generation_id: str | None = None) -> Generation:
    return Generation(
        id=generation_id or str(uuid.uuid4()),
        status=GenerationStatus.completed,
        prompt="gece yürüyüşü",
        created_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
        playlist=Playlist(
            id=PLAYLIST_ID,
            title="Gece Yürüyüşü",
            description="test",
            items=[
                PlaylistItem(position=1, track_name="Motion Sickness", artist_name="Phoebe Bridgers"),
                PlaylistItem(position=2, track_name="Kyoto", artist_name="Phoebe Bridgers"),
            ],
        ),
    )


@pytest.fixture
def playlists() -> tuple[InMemoryGenerationRepository, InMemoryPlaylistRepository]:
    generations = InMemoryGenerationRepository()
    return generations, InMemoryPlaylistRepository(generations)


async def test_playlist_is_found_by_id(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    found = await repo.get(USER_A, PLAYLIST_ID)

    assert found is not None
    assert found.title == "Gece Yürüyüşü"
    assert len(found.items) == 2


async def test_other_users_playlist_is_not_found(playlists) -> None:
    """404 döndürmek için: varlığı sızdırmamak adına 403 değil None."""
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    assert await repo.get(str(uuid.uuid4()), PLAYLIST_ID) is None


async def test_unknown_playlist_is_not_found(playlists) -> None:
    _, repo = playlists

    assert await repo.get(USER_A, str(uuid.uuid4())) is None


async def test_save_resolutions_writes_provider_track_ids(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    await repo.save_resolutions(PLAYLIST_ID, {1: "sp-1", 2: "sp-2"})

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert [i.provider_track_id for i in found.items] == ["sp-1", "sp-2"]


async def test_save_resolutions_leaves_unlisted_positions_alone(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    await repo.save_resolutions(PLAYLIST_ID, {2: "sp-2"})

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert [i.provider_track_id for i in found.items] == [None, "sp-2"]


async def test_set_provider_playlist_id(playlists) -> None:
    generations, repo = playlists
    await generations.create(USER_A, make_generation())

    await repo.set_provider_playlist_id(PLAYLIST_ID, "sp-playlist-1")

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert found.provider_playlist_id == "sp-playlist-1"


@pytest.fixture
async def sql_playlists(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlGenerationRepository, SqlPlaylistRepository]]:
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
        yield (
            SqlUserRepository(session),
            SqlGenerationRepository(session),
            SqlPlaylistRepository(session),
        )
    await engine.dispose()


@requires_db
async def test_sql_playlist_roundtrip(sql_playlists) -> None:
    users, generations, repo = sql_playlists
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    await repo.save_resolutions(PLAYLIST_ID, {1: "sp-1"})
    await repo.set_provider_playlist_id(PLAYLIST_ID, "sp-playlist-1")

    found = await repo.get(USER_A, PLAYLIST_ID)
    assert found is not None
    assert found.provider_playlist_id == "sp-playlist-1"
    assert [i.provider_track_id for i in found.items] == ["sp-1", None]


@requires_db
async def test_sql_playlist_is_user_scoped(sql_playlists) -> None:
    users, generations, repo = sql_playlists
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    other = str(uuid.uuid4())
    await users.ensure_user(other, "b@example.com")

    assert await repo.get(other, PLAYLIST_ID) is None
```

- [ ] **Step 3: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_repositories.py -q`
Expected: FAIL — `ImportError: cannot import name 'InMemoryPlaylistRepository'`

- [ ] **Step 4: Bellek içi implementasyonu yaz**

`apps/api/app/repositories/memory.py` — `InMemoryGenerationRepository`'ye public yardımcı ekle (private `_store`'a dışarıdan dokunmamak için):

```python
    def iter_all(self) -> Iterator[tuple[str, Generation]]:
        """(user_id, generation) çiftleri. `InMemoryPlaylistRepository` kullanıyor."""
        for user_id, generations in self._store.items():
            yield from ((user_id, g) for g in generations.values())
```

`Iterator` import'unu dosyanın başına ekle: `from collections.abc import Iterator`.

`InMemoryCatalogMatchRepository`'den önce:

```python
class InMemoryPlaylistRepository:
    """Playlist erişimi; üretim deposunun üzerinde duruyor.

    Ayrı bir depo tutmuyor: playlist üretimin parçası ve iki kopya ayrışırdı. Pydantic
    modelleri değiştirilebilir olduğu için alan ataması doğrudan yazıyor.
    """

    def __init__(self, generations: InMemoryGenerationRepository) -> None:
        self._generations = generations

    async def get(self, user_id: str, playlist_id: str) -> Playlist | None:
        for owner_id, generation in self._generations.iter_all():
            playlist = generation.playlist
            if playlist is not None and playlist.id == playlist_id and owner_id == user_id:
                return playlist
        return None

    def _find(self, playlist_id: str) -> Playlist | None:
        for _, generation in self._generations.iter_all():
            playlist = generation.playlist
            if playlist is not None and playlist.id == playlist_id:
                return playlist
        return None

    async def save_resolutions(self, playlist_id: str, resolutions: dict[int, str]) -> None:
        playlist = self._find(playlist_id)
        if playlist is None:
            return
        for item in playlist.items:
            provider_track_id = resolutions.get(item.position)
            if provider_track_id is not None:
                item.provider_track_id = provider_track_id

    async def set_provider_playlist_id(
        self, playlist_id: str, provider_playlist_id: str
    ) -> None:
        playlist = self._find(playlist_id)
        if playlist is not None:
            playlist.provider_playlist_id = provider_playlist_id
```

`_find` kullanıcı filtrelemiyor: yazma çağrıları `user_id` almıyor çünkü sahiplik zaten
`get` ile doğrulanmış oluyor (endpoint önce okuyor). SQL tarafında da aynı.

- [ ] **Step 5: SQL implementasyonunu yaz**

`apps/api/app/repositories/sql.py` — `SqlCatalogMatchRepository`'den önce:

```python
class SqlPlaylistRepository:
    """Playlist erişimi ve export durumu.

    `save_resolutions` ve `set_provider_playlist_id` `user_id` almıyor: sahiplik
    endpoint'te `get` ile doğrulanıyor ve playlist kimliği UUID, tahmin edilemez.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: str, playlist_id: str) -> Playlist | None:
        result = await self.session.execute(
            select(GeneratedPlaylist).where(
                GeneratedPlaylist.id == _to_uuid(playlist_id),
                GeneratedPlaylist.user_id == _to_uuid(user_id),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return _to_playlist(row)

    async def save_resolutions(self, playlist_id: str, resolutions: dict[int, str]) -> None:
        if not resolutions:
            return
        for position, provider_track_id in resolutions.items():
            await self.session.execute(
                update(GeneratedPlaylistItem)
                .where(
                    GeneratedPlaylistItem.playlist_id == _to_uuid(playlist_id),
                    GeneratedPlaylistItem.position == position,
                )
                .values(provider_track_id=provider_track_id)
            )
        await self.session.commit()

    async def set_provider_playlist_id(
        self, playlist_id: str, provider_playlist_id: str
    ) -> None:
        await self.session.execute(
            update(GeneratedPlaylist)
            .where(GeneratedPlaylist.id == _to_uuid(playlist_id))
            .values(provider_playlist_id=provider_playlist_id)
        )
        await self.session.commit()
```

`_to_uuid` dosyada mevcut (satır 45). `_to_playlist` **yok**: dönüşüm şu an modül
seviyesindeki `_to_schema` içinde gömülü (satır 49-68). Kopyalamak yerine çıkar —
kopyalanırsa ikisi ayrışır. `_to_uuid`'den sonra ekle:

```python
def _to_playlist(row: GeneratedPlaylist) -> Playlist:
    return Playlist(
        id=str(row.id),
        title=row.title,
        description=row.description,
        provider_playlist_id=row.provider_playlist_id,
        items=[
            PlaylistItem(
                position=item.position,
                track_name=item.track_name,
                artist_name=item.artist_name,
                album_name=item.album_name,
                provider_track_id=item.provider_track_id,
                relevance_score=item.relevance_score,
                explanation=item.explanation,
            )
            for item in row.items
        ],
    )
```

ve `_to_schema`'nın gövdesindeki gömülü bloğu buna indir:

```python
def _to_schema(row: GenerationRequest) -> Generation:
    playlist = _to_playlist(row.playlist) if row.playlist is not None else None
    return Generation(
        id=str(row.id),
        ...
```

`Generation(...)` çağrısının kalanına dokunulmuyor (`is_stub=True` yorumu dahil).

- [ ] **Step 6: Dependency ve conftest'i bağla**

`apps/api/app/api/dependencies.py`:

```python
_memory_playlists = InMemoryPlaylistRepository(_memory_generations)
```

`_memory_generations` dosyada satır 52'de zaten var; yeni satır onun hemen altına,
`_memory_users.bind_*` çağrılarından sonra gelir. İki depo **aynı** üretim örneğini
görmek zorunda, aksi halde bellek içi modda export "playlist bulunamadı" der.

```python
async def get_playlist_repository(settings: SettingsDep) -> AsyncIterator[PlaylistRepository]:
    if not settings.has_database:
        yield _memory_playlists
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlPlaylistRepository(session)


PlaylistRepoDep = Annotated[PlaylistRepository, Depends(get_playlist_repository)]
```

`apps/api/tests/conftest.py` — `Repos` demetine dokunmadan (mevcut testleri kırmamak
için, `metadata_repos` ile aynı gerekçe) yeni fixture:

```python
@pytest.fixture
def catalog_repos(
    repos: Repos,
) -> tuple[InMemoryPlaylistRepository, InMemoryCatalogMatchRepository]:
    _, generations, _, _ = repos
    return InMemoryPlaylistRepository(generations), InMemoryCatalogMatchRepository()
```

ve `client` fixture'ına iki override ekle:

```python
    playlists, catalog_matches = catalog_repos
    app.dependency_overrides[get_playlist_repository] = lambda: playlists
    app.dependency_overrides[get_catalog_match_repository] = lambda: catalog_matches
```

`client` fixture imzasına `catalog_repos` parametresini ekle ve gerekli import'ları yap.

- [ ] **Step 7: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_catalog_repositories.py -q`
Expected: bellek içi 6 playlist testi PASS; `TEST_DATABASE_URL` varsa 2 SQL testi de PASS.

- [ ] **Step 8: Tüm suite, lint, typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`
Expected: mevcut 271 test dahil hepsi geçiyor.

- [ ] **Step 9: Commit**

```bash
git add apps/api/app/repositories/ apps/api/app/api/dependencies.py \
        apps/api/tests/conftest.py apps/api/tests/test_catalog_repositories.py
git commit -m "feat(api): playlist repository for catalog resolutions and export state"
```

---

### Task 7: Export orkestrasyonu

Task 4'ün çözümleyicisini, Task 5'in yazıcısını ve Task 6'nın deposunu birleştiriyor. Spotify'ı bilmez — yalnızca `PlaylistExporter`, `TrackResolver`, `PlaylistRepository` ve nötr `TargetPlaylistMissing`.

**Files:**
- Create: `apps/api/app/services/playlists/errors.py`
- Create: `apps/api/app/services/playlists/export.py`
- Test: `apps/api/tests/test_playlist_export.py`

**Interfaces:**
- Consumes: `TrackResolver.resolve` (Task 4), `PlaylistExporter` (Task 2), `TargetPlaylistMissing` (Task 5), `PlaylistRepository` (Task 6), `Playlist`/`PlaylistItem` şemaları.
- Produces:
  - `PlaylistNotFound(Exception)`, `NoTracksResolved(Exception)`
  - `ExportedTrackResult(position, track_name, artist_name, provider_track_id)`
  - `SkippedTrackResult(position, track_name, artist_name, reason, best_score)`
  - `ExportOutcome(provider_playlist_id, created, exported, skipped)`
  - `PlaylistExportService(resolver, exporter, playlists, *, owner_id)` ve `run(user_id, playlist_id, *, public=False) -> ExportOutcome`
  - `build_description(playlist) -> str`

- [ ] **Step 1: Hataları yaz**

`apps/api/app/services/playlists/errors.py`:

```python
"""Playlist export hataları.

Servis katmanı `HTTPException` fırlatmaz; endpoint bu tipleri durum koduna çevirir
(`app/services/spotify/errors.py` ile aynı ilke).
"""

from __future__ import annotations


class PlaylistNotFound(Exception):
    """Playlist yok ya da başka kullanıcının. → 404

    İkisi ayrılmıyor: başkasının playlist'i için 403 döndürmek varlığını sızdırır.
    """


class NoTracksResolved(Exception):
    """Hiçbir parça katalogda bulunamadı. → 422

    Bu durumda Spotify'da playlist **açılmıyor**: kullanıcının hesabında boş bir
    playlist bırakmak, hata döndürmekten daha kötü.
    """
```

- [ ] **Step 2: Başarısız testi yaz**

`apps/api/tests/test_playlist_export.py`:

```python
"""Playlist export orkestrasyonu.

Sıralamanın kendisi bir iddia: playlist **çözümlemeden sonra** açılıyor. Aksi halde
hiçbir parça bulunamadığında kullanıcının Spotify hesabında boş bir playlist kalırdı —
`test_no_resolved_tracks_creates_nothing` bunu sabitliyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.repositories.memory import (
    InMemoryCatalogMatchRepository,
    InMemoryGenerationRepository,
    InMemoryPlaylistRepository,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
from app.services.catalog.errors import TargetPlaylistMissing
from app.services.catalog.resolver import TrackResolver
from app.services.music.models import ProviderTrack
from app.services.playlists.errors import NoTracksResolved, PlaylistNotFound
from app.services.playlists.export import PlaylistExportService, build_description

USER = "11111111-1111-4111-8111-111111111111"
PLAYLIST_ID = "22222222-2222-4222-8222-222222222222"
OWNER = "spotify-user-1"


def track(provider_id: str, name: str, artist: str = "Phoebe Bridgers") -> ProviderTrack:
    return ProviderTrack(
        provider_id=provider_id,
        name=name,
        artist_names=[artist],
        artist_provider_ids=["sp-a1"],
        duration_ms=240_000,
    )


class FakeCatalog:
    def __init__(self, searches: dict[str, list[ProviderTrack]] | None = None) -> None:
        self._searches = searches or {}

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        return {}

    async def search_tracks(self, query, limit: int) -> list[ProviderTrack]:
        key = f"{query.artist_name}|{query.track_name}"
        return self._searches.get(key, [])[:limit]


class FakeExporter:
    def __init__(self, *, missing_on_replace: bool = False) -> None:
        self.created: list[tuple[str, str, str, bool]] = []
        self.replaced: list[tuple[str, list[str]]] = []
        self._missing_on_replace = missing_on_replace
        self._next_id = 0

    async def create_playlist(
        self, owner_id: str, title: str, description: str, *, public: bool
    ) -> str:
        self._next_id += 1
        self.created.append((owner_id, title, description, public))
        return f"sp-playlist-{self._next_id}"

    async def replace_tracks(self, playlist_id: str, provider_track_ids: list[str]) -> None:
        if self._missing_on_replace and not self.created:
            # Yalnızca *mevcut* kimliğe yazmaya çalışırken 404: kullanıcı silmiş.
            raise TargetPlaylistMissing(playlist_id)
        self.replaced.append((playlist_id, list(provider_track_ids)))


def make_playlist(
    items: list[PlaylistItem] | None = None, provider_playlist_id: str | None = None
) -> Playlist:
    return Playlist(
        id=PLAYLIST_ID,
        title="Gece Yürüyüşü",
        description='"gece yürüyüşü" isteğinden üretilen örnek playlist.',
        provider_playlist_id=provider_playlist_id,
        items=items
        or [
            PlaylistItem(position=1, track_name="Motion Sickness", artist_name="Phoebe Bridgers"),
            PlaylistItem(position=2, track_name="Kyoto", artist_name="Phoebe Bridgers"),
        ],
    )


def make_repos(playlist: Playlist) -> tuple[InMemoryGenerationRepository, InMemoryPlaylistRepository]:
    generations = InMemoryGenerationRepository()
    playlists = InMemoryPlaylistRepository(generations)
    return generations, playlists


async def seed(playlist: Playlist) -> InMemoryPlaylistRepository:
    generations, playlists = make_repos(playlist)
    await generations.create(
        USER,
        Generation(
            id="33333333-3333-4333-8333-333333333333",
            status=GenerationStatus.completed,
            prompt="gece yürüyüşü",
            created_at=datetime.now(UTC),
            playlist=playlist,
        ),
    )
    return playlists


def make_service(
    playlists: InMemoryPlaylistRepository,
    catalog: FakeCatalog,
    exporter: FakeExporter,
) -> PlaylistExportService:
    resolver = TrackResolver(catalog, InMemoryCatalogMatchRepository())
    return PlaylistExportService(resolver, exporter, playlists, owner_id=OWNER)


ALL_FOUND = FakeCatalog(
    searches={
        "Phoebe Bridgers|Motion Sickness": [track("sp-1", "Motion Sickness")],
        "Phoebe Bridgers|Kyoto": [track("sp-2", "Kyoto")],
    }
)


async def test_creates_playlist_and_writes_tracks() -> None:
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    outcome = await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID)

    assert outcome.created is True
    assert outcome.provider_playlist_id == "sp-playlist-1"
    assert [t.provider_track_id for t in outcome.exported] == ["sp-1", "sp-2"]
    assert outcome.skipped == []
    assert exporter.replaced == [("sp-playlist-1", ["sp-1", "sp-2"])]
    assert exporter.created[0][0] == OWNER
    assert exporter.created[0][3] is False


async def test_public_flag_is_forwarded() -> None:
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID, public=True)

    assert exporter.created[0][3] is True


async def test_resolutions_are_persisted() -> None:
    """İkinci export anında olsun ve UI hangi parçanın eşleştiğini gösterebilsin."""
    playlists = await seed(make_playlist())

    await make_service(playlists, ALL_FOUND, FakeExporter()).run(USER, PLAYLIST_ID)

    stored = await playlists.get(USER, PLAYLIST_ID)
    assert stored is not None
    assert [i.provider_track_id for i in stored.items] == ["sp-1", "sp-2"]
    assert stored.provider_playlist_id == "sp-playlist-1"


async def test_already_resolved_items_are_not_resolved_again() -> None:
    playlist = make_playlist(
        items=[
            PlaylistItem(
                position=1,
                track_name="Motion Sickness",
                artist_name="Phoebe Bridgers",
                provider_track_id="sp-existing",
            )
        ]
    )
    playlists = await seed(playlist)
    exporter = FakeExporter()

    outcome = await make_service(playlists, FakeCatalog(), exporter).run(USER, PLAYLIST_ID)

    assert [t.provider_track_id for t in outcome.exported] == ["sp-existing"]
    assert outcome.skipped == []


async def test_unresolved_tracks_are_skipped_not_fatal() -> None:
    catalog = FakeCatalog(
        searches={"Phoebe Bridgers|Motion Sickness": [track("sp-1", "Motion Sickness")]}
    )
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    outcome = await make_service(playlists, catalog, exporter).run(USER, PLAYLIST_ID)

    assert [t.provider_track_id for t in outcome.exported] == ["sp-1"]
    assert [s.position for s in outcome.skipped] == [2]
    assert outcome.skipped[0].reason == "no_match"
    assert outcome.skipped[0].track_name == "Kyoto"
    assert exporter.replaced == [("sp-playlist-1", ["sp-1"])]


async def test_no_resolved_tracks_creates_nothing() -> None:
    """422 ve Spotify'da **boş playlist bırakılmıyor** — create çözümlemeden sonra."""
    playlists = await seed(make_playlist())
    exporter = FakeExporter()

    with pytest.raises(NoTracksResolved):
        await make_service(playlists, FakeCatalog(), exporter).run(USER, PLAYLIST_ID)

    assert exporter.created == []
    assert exporter.replaced == []


async def test_reexport_reuses_existing_playlist() -> None:
    """Butona ikinci basış hesabı kopyalarla doldurmamalı."""
    playlists = await seed(make_playlist(provider_playlist_id="sp-existing-playlist"))
    exporter = FakeExporter()

    outcome = await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID)

    assert outcome.created is False
    assert outcome.provider_playlist_id == "sp-existing-playlist"
    assert exporter.created == []
    assert exporter.replaced == [("sp-existing-playlist", ["sp-1", "sp-2"])]


async def test_reexport_recreates_when_provider_playlist_is_gone() -> None:
    """Kullanıcı Spotify'da silmişse hata değil, yenisi açılır ve kimlik güncellenir."""
    playlists = await seed(make_playlist(provider_playlist_id="sp-deleted"))
    exporter = FakeExporter(missing_on_replace=True)

    outcome = await make_service(playlists, ALL_FOUND, exporter).run(USER, PLAYLIST_ID)

    assert outcome.created is True
    assert outcome.provider_playlist_id == "sp-playlist-1"
    assert exporter.replaced == [("sp-playlist-1", ["sp-1", "sp-2"])]

    stored = await playlists.get(USER, PLAYLIST_ID)
    assert stored is not None
    assert stored.provider_playlist_id == "sp-playlist-1"


async def test_missing_playlist_raises_not_found() -> None:
    playlists = await seed(make_playlist())

    with pytest.raises(PlaylistNotFound):
        await make_service(playlists, ALL_FOUND, FakeExporter()).run(
            USER, "44444444-4444-4444-8444-444444444444"
        )


async def test_other_users_playlist_raises_not_found() -> None:
    playlists = await seed(make_playlist())

    with pytest.raises(PlaylistNotFound):
        await make_service(playlists, ALL_FOUND, FakeExporter()).run(
            "99999999-9999-4999-8999-999999999999", PLAYLIST_ID
        )


def test_description_carries_attribution_and_is_capped() -> None:
    assert build_description(make_playlist()).startswith("Undertone · ")

    long_playlist = make_playlist()
    long_playlist.description = "x" * 500
    assert len(build_description(long_playlist)) == 300

    empty = make_playlist()
    empty.description = ""
    assert build_description(empty) == "Undertone tarafından üretildi."
```

- [ ] **Step 3: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_playlist_export.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.playlists.export'`

- [ ] **Step 4: `export.py`'yi yaz**

`apps/api/app/services/playlists/export.py`:

```python
"""Playlist export orkestrasyonu.

Spotify'ı bilmez: `PlaylistExporter`, `TrackResolver`, `PlaylistRepository` ve nötr
`TargetPlaylistMissing` üzerinden çalışıyor.

Adım sırası bir tasarım kararı: playlist **çözümlemeden sonra** açılıyor. Tersi olsaydı
hiçbir parça bulunamadığında kullanıcının Spotify hesabında boş bir playlist kalırdı.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.repositories.protocols import PlaylistRepository
from app.schemas.generation import Playlist
from app.services.catalog.errors import TargetPlaylistMissing
from app.services.catalog.models import TrackRef
from app.services.catalog.protocols import PlaylistExporter
from app.services.catalog.resolver import TrackResolver
from app.services.playlists.errors import NoTracksResolved, PlaylistNotFound

logger = logging.getLogger(__name__)

# Spotify'ın playlist açıklaması tavanı.
DESCRIPTION_LIMIT = 300

ATTRIBUTION = "Undertone · "
FALLBACK_DESCRIPTION = "Undertone tarafından üretildi."


@dataclass(frozen=True)
class ExportedTrackResult:
    position: int
    track_name: str
    artist_name: str
    provider_track_id: str


@dataclass(frozen=True)
class SkippedTrackResult:
    position: int
    track_name: str
    artist_name: str
    reason: str
    best_score: float | None = None


@dataclass(frozen=True)
class ExportOutcome:
    provider_playlist_id: str
    created: bool
    exported: list[ExportedTrackResult]
    skipped: list[SkippedTrackResult]


def build_description(playlist: Playlist) -> str:
    """Atıf öneki + playlist açıklaması, Spotify tavanına kırpılmış.

    Prompt metni ayrıca taşınmıyor: üretici zaten prompt'u açıklamaya koyuyor ve iki
    kaynak ayrışırdı.
    """
    if not playlist.description.strip():
        return FALLBACK_DESCRIPTION
    return f"{ATTRIBUTION}{playlist.description}"[:DESCRIPTION_LIMIT]


class PlaylistExportService:
    def __init__(
        self,
        resolver: TrackResolver,
        exporter: PlaylistExporter,
        playlists: PlaylistRepository,
        *,
        owner_id: str,
    ) -> None:
        self._resolver = resolver
        self._exporter = exporter
        self._playlists = playlists
        self._owner_id = owner_id

    async def run(
        self, user_id: str, playlist_id: str, *, public: bool = False
    ) -> ExportOutcome:
        playlist = await self._playlists.get(user_id, playlist_id)
        if playlist is None:
            raise PlaylistNotFound(playlist_id)

        exported, skipped, new_resolutions = await self._resolve_items(playlist)
        if not exported:
            # Spotify'da hiçbir şey açılmadı: sıralama tam bu yüzden böyle.
            raise NoTracksResolved(playlist_id)

        if new_resolutions:
            await self._playlists.save_resolutions(playlist_id, new_resolutions)

        track_ids = [t.provider_track_id for t in exported]
        provider_playlist_id, created = await self._write(playlist, playlist_id, track_ids, public)

        return ExportOutcome(
            provider_playlist_id=provider_playlist_id,
            created=created,
            exported=exported,
            skipped=skipped,
        )

    async def _resolve_items(
        self, playlist: Playlist
    ) -> tuple[list[ExportedTrackResult], list[SkippedTrackResult], dict[int, str]]:
        exported: list[ExportedTrackResult] = []
        pending_positions: list[int] = []
        refs: list[TrackRef] = []

        for item in playlist.items:
            if item.provider_track_id:
                exported.append(
                    ExportedTrackResult(
                        position=item.position,
                        track_name=item.track_name,
                        artist_name=item.artist_name,
                        provider_track_id=item.provider_track_id,
                    )
                )
                continue
            pending_positions.append(item.position)
            refs.append(
                TrackRef(track_name=item.track_name, artist_name=item.artist_name)
            )

        skipped: list[SkippedTrackResult] = []
        new_resolutions: dict[int, str] = {}
        if refs:
            by_position = {item.position: item for item in playlist.items}
            resolutions = await self._resolver.resolve(refs)
            for position, resolution in zip(pending_positions, resolutions, strict=True):
                item = by_position[position]
                if resolution.provider_track_id is None:
                    skipped.append(
                        SkippedTrackResult(
                            position=position,
                            track_name=item.track_name,
                            artist_name=item.artist_name,
                            reason=resolution.reason or "no_match",
                            best_score=resolution.confidence,
                        )
                    )
                    continue
                new_resolutions[position] = resolution.provider_track_id
                exported.append(
                    ExportedTrackResult(
                        position=position,
                        track_name=item.track_name,
                        artist_name=item.artist_name,
                        provider_track_id=resolution.provider_track_id,
                    )
                )

        # Playlist sırası korunuyor: çözümleme eşzamanlı olduğu için sonuçlar karışabilir.
        exported.sort(key=lambda t: t.position)
        skipped.sort(key=lambda t: t.position)
        return exported, skipped, new_resolutions

    async def _write(
        self, playlist: Playlist, playlist_id: str, track_ids: list[str], public: bool
    ) -> tuple[str, bool]:
        description = build_description(playlist)

        if playlist.provider_playlist_id is None:
            provider_playlist_id = await self._exporter.create_playlist(
                self._owner_id, playlist.title, description, public=public
            )
            await self._playlists.set_provider_playlist_id(playlist_id, provider_playlist_id)
            await self._exporter.replace_tracks(provider_playlist_id, track_ids)
            return provider_playlist_id, True

        try:
            await self._exporter.replace_tracks(playlist.provider_playlist_id, track_ids)
        except TargetPlaylistMissing:
            # Kullanıcı playlist'i Spotify'da silmiş. Doğru tepki hata değil, yenisini
            # açmak ve saklanan kimliği güncellemek.
            logger.info("Hedef playlist sağlayıcıda yok; yenisi açılıyor")
            provider_playlist_id = await self._exporter.create_playlist(
                self._owner_id, playlist.title, description, public=public
            )
            await self._playlists.set_provider_playlist_id(playlist_id, provider_playlist_id)
            await self._exporter.replace_tracks(provider_playlist_id, track_ids)
            return provider_playlist_id, True

        return playlist.provider_playlist_id, False
```

- [ ] **Step 5: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_playlist_export.py -q`
Expected: PASS (11 test).

`test_already_resolved_items_are_not_resolved_again` başarısız olursa `_resolve_items`
mevcut `provider_track_id`'yi atlamıyor demektir — bu, ikinci export'un neden anında
olduğunun temeli.

- [ ] **Step 6: Tüm suite, lint, typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/playlists/errors.py apps/api/app/services/playlists/export.py \
        apps/api/tests/test_playlist_export.py
git commit -m "feat(api): playlist export orchestration with resolve-then-create ordering"
```

---

### Task 8: API endpoint'leri

`MVP.md §10`'un iki playlist ucu. Servis hataları burada durum koduna çevriliyor.

**Files:**
- Create: `apps/api/app/schemas/playlist.py`
- Create: `apps/api/app/api/v1/playlists.py`
- Modify: `apps/api/app/schemas/generation.py` (iki türetilmiş alan)
- Modify: `apps/api/app/api/v1/router.py`
- Test: `apps/api/tests/test_playlist_endpoints.py`

**Interfaces:**
- Consumes: `PlaylistExportService`, `ExportOutcome`, `PlaylistNotFound`, `NoTracksResolved` (Task 7); `TrackResolver` (Task 4); `SpotifyCatalogProvider` (Task 2); `SpotifyPlaylistExporter` (Task 5); `PlaylistRepoDep`, `CatalogMatchRepoDep` (Task 3, 6).
- Produces:
  - `Playlist.provider_playlist_url: str | None` ve `Playlist.resolved_count: int` — **türetilmiş** (`computed_field`), kolon değil
  - `PlaylistExportRequest { public: bool = False }`
  - `ExportedTrack`, `SkippedTrack`, `PlaylistExportResult`
  - `GET /api/v1/playlists/{playlist_id}`, `POST /api/v1/playlists/{playlist_id}/export/spotify`

- [ ] **Step 1: `Playlist` şemasına türetilmiş alanları ekle**

`apps/api/app/schemas/generation.py` — import satırını genişlet:

```python
from pydantic import BaseModel, Field, computed_field
```

`Playlist` sınıfına iki `computed_field` ekle:

```python
class Playlist(BaseModel):
    id: str
    title: str
    description: str
    items: list[PlaylistItem]
    provider_playlist_id: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def provider_playlist_url(self) -> str | None:
        """Spotify derin bağlantısı. Kolon değil: `provider_playlist_id`'den türüyor.

        Saklamak, senkronize tutulacak ikinci bir alan yaratırdı.
        """
        if self.provider_playlist_id is None:
            return None
        return f"https://open.spotify.com/playlist/{self.provider_playlist_id}"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def resolved_count(self) -> int:
        """Katalogda eşleşmiş parça sayısı; mobil "N/M aktarılabilir" gösteriyor."""
        return sum(1 for item in self.items if item.provider_track_id is not None)
```

`# type: ignore[prop-decorator]` gerekli: pyright `computed_field` ile `property`
birleşimini yanlış eşleştiriyor.

- [ ] **Step 2: Export şemalarını yaz**

`apps/api/app/schemas/playlist.py`:

```python
"""Playlist export request/response modelleri.

`skipped` listesi kalıcı değil: sebepler geçici ve yeniden türetilebilir, kolona
yazılsaydı geçersiz kılma sorunu doğardı (spec §4).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PlaylistExportRequest(BaseModel):
    # Varsayılan private: otomatik üretilmiş taslağı kullanıcının herkese açık
    # profiline koymak sürpriz olur. İki scope da 2A'da alındı, yani bu bir toggle.
    public: bool = False


class ExportedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    provider_track_id: str


class SkippedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    # "no_match" | "low_confidence" | "deadline" | "provider_error"
    reason: str
    # Ulaşılan en iyi puan; `low_confidence` dışında genelde boş.
    best_score: float | None = None


class PlaylistExportResult(BaseModel):
    provider_playlist_id: str
    provider_playlist_url: str
    # Yeni mi açıldı, mevcut mu güncellendi. Mobil mesajı buna göre yazıyor.
    created: bool
    exported: list[ExportedTrack] = Field(default_factory=list)
    skipped: list[SkippedTrack] = Field(default_factory=list)
```

- [ ] **Step 3: Başarısız testi yaz**

`apps/api/tests/test_playlist_endpoints.py`:

```python
"""Playlist okuma ve Spotify'a aktarma endpoint'leri.

Spotify `httpx.MockTransport` ile sahteleniyor (mevcut `test_integrations.py` deseni).

Spec §6'nın hata tablosundan beş durum burada test ediliyor: 404 (bilinmeyen playlist),
409 (bağlı değil), 409 (eksik scope, iki varyant), 422 (hiç eşleşme yok), 401 (auth yok).
Token yenileme hatalarının (`SpotifyReauthRequired`, `SpotifyNotConnected`) 409'a
çevrilmesi burada tekrar edilmiyor: aynı `except` deseni `test_integrations.py`'de
senkron ucu için zaten kapsanıyor ve tek fark endpoint adı.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import playlists as playlists_module
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
from app.schemas.integration import ProviderConnection
from tests.conftest import TEST_USER_ID

GENERATION_ID = "33333333-3333-4333-8333-333333333333"
PLAYLIST_ID = "22222222-2222-4222-8222-222222222222"

TRACK_JSON = {
    "id": "sp-1",
    "name": "Motion Sickness",
    "artists": [{"id": "sp-a1", "name": "Phoebe Bridgers"}],
    "album": {"name": "Stranger in the Alps"},
    "duration_ms": 240000,
    "external_ids": {"isrc": "USQX91702183"},
}


def make_generation(provider_playlist_id: str | None = None) -> Generation:
    return Generation(
        id=GENERATION_ID,
        status=GenerationStatus.completed,
        prompt="gece yürüyüşü",
        created_at=datetime.now(UTC),
        playlist=Playlist(
            id=PLAYLIST_ID,
            title="Gece Yürüyüşü",
            description="test açıklaması",
            provider_playlist_id=provider_playlist_id,
            items=[
                PlaylistItem(
                    position=1, track_name="Motion Sickness", artist_name="Phoebe Bridgers"
                )
            ],
        ),
    )


def make_connection() -> ProviderConnection:
    return ProviderConnection(
        provider="spotify",
        provider_user_id="spotify-user-1",
        encrypted_refresh_token="enc-refresh",
        encrypted_access_token="enc-access",
        access_token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        scopes=[
            "user-top-read",
            "playlist-modify-public",
            "playlist-modify-private",
        ],
        scope_version=1,
        connected_at=datetime.now(UTC),
    )


def spotify_handler(request: httpx.Request) -> httpx.Response:
    """Arama bulur, playlist açar, parçaları yazar."""
    if request.url.path == "/v1/search":
        return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})
    if request.url.path.endswith("/playlists") and request.method == "POST":
        return httpx.Response(201, json={"id": "sp-playlist-1"})
    if request.url.path.endswith("/tracks"):
        return httpx.Response(200, json={"snapshot_id": "snap-1"})
    return httpx.Response(404, json={})


@pytest.fixture
def spotify(monkeypatch: pytest.MonkeyPatch):
    """Access token yenilemeyi ve Spotify ağını sahteler."""

    async def fake_access_token(self, user_id: str) -> str:  # noqa: ANN001
        return "BQA-access"

    from app.services.spotify.tokens import SpotifyTokenManager

    monkeypatch.setattr(SpotifyTokenManager, "get_access_token", fake_access_token)
    transport = httpx.MockTransport(spotify_handler)
    monkeypatch.setattr(playlists_module, "SPOTIFY_TRANSPORT", transport, raising=False)
    return transport


# --- GET ---------------------------------------------------------------------------


async def test_get_playlist_returns_derived_fields(
    client: TestClient, auth_headers, repos, catalog_repos
) -> None:
    _, generations, _, _ = repos
    await generations.create(TEST_USER_ID, make_generation("sp-playlist-1"))

    response = client.get(f"/api/v1/playlists/{PLAYLIST_ID}", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["provider_playlist_url"] == "https://open.spotify.com/playlist/sp-playlist-1"
    assert body["resolved_count"] == 0


async def test_get_playlist_url_is_null_before_export(
    client: TestClient, auth_headers, repos, catalog_repos
) -> None:
    _, generations, _, _ = repos
    await generations.create(TEST_USER_ID, make_generation())

    body = client.get(f"/api/v1/playlists/{PLAYLIST_ID}", headers=auth_headers).json()

    assert body["provider_playlist_url"] is None


async def test_get_unknown_playlist_is_404(client: TestClient, auth_headers) -> None:
    response = client.get(
        "/api/v1/playlists/44444444-4444-4444-8444-444444444444", headers=auth_headers
    )

    assert response.status_code == 404


def test_get_playlist_requires_auth(client: TestClient) -> None:
    assert client.get(f"/api/v1/playlists/{PLAYLIST_ID}").status_code == 401


# --- POST export -------------------------------------------------------------------


async def test_export_creates_playlist(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["created"] is True
    assert body["provider_playlist_id"] == "sp-playlist-1"
    assert body["provider_playlist_url"] == "https://open.spotify.com/playlist/sp-playlist-1"
    assert [t["provider_track_id"] for t in body["exported"]] == ["sp-1"]
    assert body["skipped"] == []


async def test_export_without_connection_is_409(
    client: TestClient, auth_headers, repos, catalog_repos
) -> None:
    _, generations, _, _ = repos
    await generations.create(TEST_USER_ID, make_generation())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 409


async def test_export_unknown_playlist_is_404(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    _, _, connections, _ = repos
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        "/api/v1/playlists/44444444-4444-4444-8444-444444444444/export/spotify",
        headers=auth_headers,
        json={},
    )

    assert response.status_code == 404


async def test_export_with_no_matches_is_422(
    client: TestClient, auth_headers, repos, catalog_repos, monkeypatch
) -> None:
    """Hiçbir parça çözülemezse Spotify'da boş playlist bırakılmıyor."""

    def empty_search(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/search":
            return httpx.Response(200, json={"tracks": {"items": []}})
        raise AssertionError("çözümleme başarısızsa yazma çağrısı yapılmamalı")

    async def fake_access_token(self, user_id: str) -> str:  # noqa: ANN001
        return "BQA-access"

    from app.services.spotify.tokens import SpotifyTokenManager

    monkeypatch.setattr(SpotifyTokenManager, "get_access_token", fake_access_token)
    monkeypatch.setattr(
        playlists_module, "SPOTIFY_TRANSPORT", httpx.MockTransport(empty_search), raising=False
    )

    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 422


async def test_export_missing_scope_is_409(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    """2A'da tüm scope'lar alındı; bu savunma amaçlı ve eski bağlantılar için."""
    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    connection = make_connection()
    connection.scopes = ["user-top-read"]
    await connections.upsert(TEST_USER_ID, connection)

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 409


async def test_export_public_requires_public_scope(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    connection = make_connection()
    connection.scopes = ["playlist-modify-private"]
    await connections.upsert(TEST_USER_ID, connection)

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify",
        headers=auth_headers,
        json={"public": True},
    )

    assert response.status_code == 409


async def test_export_upstream_failure_is_502(
    client: TestClient, auth_headers, repos, catalog_repos, monkeypatch
) -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    async def fake_access_token(self, user_id: str) -> str:  # noqa: ANN001
        return "BQA-access"

    from app.services.spotify.tokens import SpotifyTokenManager

    monkeypatch.setattr(SpotifyTokenManager, "get_access_token", fake_access_token)
    monkeypatch.setattr(
        playlists_module, "SPOTIFY_TRANSPORT", httpx.MockTransport(failing), raising=False
    )

    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    # Arama 500 döndü → hiçbir parça çözülemedi → 422. Yazma 500'ü 502 verir; ikisi de
    # kabul edilebilir, ama sessiz 200 asla.
    assert response.status_code in (422, 502)


def test_export_requires_auth(client: TestClient) -> None:
    assert (
        client.post(f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", json={}).status_code == 401
    )
```

- [ ] **Step 4: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_playlist_endpoints.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.api.v1.playlists'`

- [ ] **Step 5: Router'ı yaz**

`apps/api/app/api/v1/playlists.py`:

```python
"""Playlist okuma ve Spotify'a aktarma endpoint'leri.

`SPOTIFY_TRANSPORT` modül seviyesinde duruyor ve normalde `None`: `SpotifyCatalogProvider`
ve `SpotifyPlaylistExporter` access token ile kuruluyor, yani dependency olarak enjekte
edilemiyorlar. Testler bu değişkeni değiştirerek ağı sahteliyor — `integrations.py`'nin
`_fetch_identity`'yi monkeypatch etme deseninin aynısı.
"""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import (
    CatalogMatchRepoDep,
    CurrentUser,
    PlaylistRepoDep,
    SettingsDep,
    SpotifyTokenManagerDep,
    StreamingConnectionRepoDep,
)
from app.schemas.generation import Playlist
from app.schemas.playlist import (
    ExportedTrack,
    PlaylistExportRequest,
    PlaylistExportResult,
    SkippedTrack,
)
from app.services.catalog.resolver import TrackResolver
from app.services.playlists.errors import NoTracksResolved, PlaylistNotFound
from app.services.playlists.export import ExportOutcome, PlaylistExportService
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.errors import (
    SpotifyNotConnected,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)
from app.services.spotify.export import SpotifyPlaylistExporter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/playlists", tags=["playlists"])

PROVIDER = "spotify"

_NOT_CONFIGURED = "Spotify entegrasyonu yapılandırılmamış"
_NOT_CONNECTED = "Spotify hesabı bağlı değil"
_RECONNECT = "Spotify bağlantısı yeniden kurulmalı"

# Testlerin ağı sahtelemesi için; üretimde her zaman None.
SPOTIFY_TRANSPORT: httpx.AsyncBaseTransport | None = None


@router.get("/{playlist_id}", response_model=Playlist)
async def get_playlist(
    playlist_id: str, user: CurrentUser, playlists: PlaylistRepoDep
) -> Playlist:
    playlist = await playlists.get(user.id, playlist_id)
    if playlist is None:
        # Başkasının playlist'i için de 404: 403 varlığını sızdırır.
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Playlist bulunamadı")
    return playlist


@router.post("/{playlist_id}/export/spotify", response_model=PlaylistExportResult)
async def export_to_spotify(
    playlist_id: str,
    payload: PlaylistExportRequest,
    user: CurrentUser,
    settings: SettingsDep,
    tokens: SpotifyTokenManagerDep,
    connections: StreamingConnectionRepoDep,
    playlists: PlaylistRepoDep,
    matches: CatalogMatchRepoDep,
) -> PlaylistExportResult:
    if tokens is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)

    connection = await connections.get(user.id, PROVIDER)
    if connection is None or not connection.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_NOT_CONNECTED)

    required_scope = (
        "playlist-modify-public" if payload.public else "playlist-modify-private"
    )
    if connection.scopes and required_scope not in connection.scopes:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_RECONNECT)

    try:
        access_token = await tokens.get_access_token(user.id)
    except SpotifyNotConnected as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_NOT_CONNECTED) from exc
    except SpotifyReauthRequired as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_RECONNECT) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    service = PlaylistExportService(
        TrackResolver(
            SpotifyCatalogProvider(
                access_token,
                prefer_ipv4=settings.prefer_ipv4_egress,
                transport=SPOTIFY_TRANSPORT,
            ),
            matches,
        ),
        SpotifyPlaylistExporter(
            access_token,
            prefer_ipv4=settings.prefer_ipv4_egress,
            transport=SPOTIFY_TRANSPORT,
        ),
        playlists,
        owner_id=connection.provider_user_id,
    )

    try:
        outcome = await service.run(user.id, playlist_id, public=payload.public)
    except PlaylistNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Playlist bulunamadı") from exc
    except NoTracksResolved as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Playlist'teki hiçbir parça Spotify katalogunda bulunamadı",
        ) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    return _to_result(outcome)


def _to_result(outcome: ExportOutcome) -> PlaylistExportResult:
    return PlaylistExportResult(
        provider_playlist_id=outcome.provider_playlist_id,
        provider_playlist_url=(
            f"https://open.spotify.com/playlist/{outcome.provider_playlist_id}"
        ),
        created=outcome.created,
        exported=[
            ExportedTrack(
                position=t.position,
                track_name=t.track_name,
                artist_name=t.artist_name,
                provider_track_id=t.provider_track_id,
            )
            for t in outcome.exported
        ],
        skipped=[
            SkippedTrack(
                position=s.position,
                track_name=s.track_name,
                artist_name=s.artist_name,
                reason=s.reason,
                best_score=s.best_score,
            )
            for s in outcome.skipped
        ],
    )
```

- [ ] **Step 6: Router'ı bağla**

`apps/api/app/api/v1/router.py`:

```python
from app.api.v1 import auth, generations, integrations, listening, playlists

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(generations.router)
api_router.include_router(integrations.router)
api_router.include_router(listening.router)
api_router.include_router(playlists.router)
```

- [ ] **Step 7: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_playlist_endpoints.py -q`
Expected: PASS (12 test).

`test_get_playlist_returns_derived_fields` başarısız olup `provider_playlist_url` alanı
yanıtta hiç yoksa: `computed_field` `response_model=Playlist` ile serialize edilmiyor
demektir — dekoratör sırası `@computed_field` sonra `@property` olmak zorunda.

`test_export_creates_playlist` `409` alıyorsa `catalog_repos` fixture'ı `client`'a
bağlanmamış (Task 6 Step 6) ya da bellek içi playlist deposu üretim deposunu görmüyor.

- [ ] **Step 8: Tüm suite, lint, typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`
Expected: mevcut testlerin hiçbiri kırılmadı. `test_generations.py` de geçmeli — `Playlist`
şemasına eklenen iki alan varsayılan değerli ve türetilmiş, yani üretim yanıtı büyüdü ama
bozulmadı.

- [ ] **Step 9: Commit**

```bash
git add apps/api/app/schemas/playlist.py apps/api/app/schemas/generation.py \
        apps/api/app/api/v1/playlists.py apps/api/app/api/v1/router.py \
        apps/api/tests/test_playlist_endpoints.py
git commit -m "feat(api): playlist read and Spotify export endpoints"
```

---

### Task 9: ISRC backfill — 2B'den kalan boşluk

2B'nin bulgusu: Spotify `recently_played` uçunda *sadeleştirilmiş* track nesnesi döndürüyor, `external_ids` gelmiyor. Gerçek veride 332 öğenin 50'si ISRC'siz kalıyor. `GET /v1/tracks` ile 50 parça tek çağrıda doldurulabiliyor.

**Files:**
- Modify: `apps/api/app/services/listening/sync.py`
- Modify: `apps/api/app/api/v1/integrations.py`
- Test: `apps/api/tests/test_listening_sync.py` (mevcut dosyaya eklenir)

**Interfaces:**
- Consumes: `CatalogProvider` (Task 2), `SpotifyCatalogProvider` (Task 2).
- Produces: `ListeningSync(provider, snapshots, provider_name="spotify", catalog: CatalogProvider | None = None)` — dördüncü parametre **opsiyonel**, verilmezse 2B davranışı bit bit aynı.

- [ ] **Step 1: Başarısız testi yaz**

`apps/api/tests/test_listening_sync.py` dosyasının sonuna ekle. Dosyada zaten şunlar var
ve **değiştirilmiyor**: `USER`, `NOW`, `track(n)`, `artist(n)`, `FakeProvider`,
`snapshots` fixture'ı. Yeni import gerekmiyor.

Dikkat: `track(n)` her zaman ISRC üretiyor ve `FakeProvider` liste değil **sayı** alıyor
(`track_count`, `artist_count`, `play_count`). ISRC'siz veri üretmek için alt sınıf
yazılıyor — mevcut sahte sağlayıcıya dokunmak mevcut testleri kırardı.

```python
class FakeCatalog:
    """Yalnızca `get_tracks` kullanılıyor; `search_tracks` çağrılırsa test kırılmalı."""

    def __init__(
        self, tracks: dict[str, ProviderTrack] | None = None, *, fail: bool = False
    ) -> None:
        self._tracks = tracks or {}
        self._fail = fail
        self.calls: list[list[str]] = []

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        self.calls.append(list(provider_ids))
        if self._fail:
            raise RuntimeError("katalog patladı")
        return {i: self._tracks[i] for i in provider_ids if i in self._tracks}

    async def search_tracks(self, query, limit: int) -> list[ProviderTrack]:
        raise AssertionError("backfill arama yapmamalı")


def track_without_isrc(n: int) -> ProviderTrack:
    """2B'nin bulgusu: `recently_played` sadeleştirilmiş track nesnesi döndürüyor.

    `external_ids`, `duration_ms` ve `popularity` gelmiyor; gerçek veride 332 öğenin
    50'si böyle.
    """
    base = track(n)
    return ProviderTrack(
        provider_id=base.provider_id,
        name=base.name,
        artist_names=base.artist_names,
        artist_provider_ids=base.artist_provider_ids,
        album_name=base.album_name,
        isrc=None,
        duration_ms=None,
        popularity=None,
    )


class BareRecentProvider(FakeProvider):
    """`recently_played`'i ISRC'siz döndürür; top listeler değişmez.

    Alt sınıf: `FakeProvider`'a dokunmak ona bağlı mevcut testleri kırardı.
    """

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        self.calls.append("recently_played")
        return [
            PlayEvent(track=track_without_isrc(i + 1), played_at=NOW - timedelta(hours=i + 1))
            for i in range(self.play_count)
        ]


async def recent_items(snapshots: InMemoryListeningSnapshotRepository) -> list:
    stored = await snapshots.get(USER, "spotify", SnapshotType.recently_played, None)
    assert stored is not None
    return stored.items


async def test_backfill_fills_missing_isrc(snapshots) -> None:
    """`recently_played` ISRC vermiyor; skorlama için toplu okumayla dolduruluyor."""
    catalog = FakeCatalog(tracks={f"track-{n}": track(n) for n in range(1, 5)})

    await ListeningSync(BareRecentProvider(), snapshots, catalog=catalog).run(USER)

    items = await recent_items(snapshots)
    assert [i.item_metadata["isrc"] for i in items] == [
        "USQX91702181",
        "USQX91702182",
        "USQX91702183",
        "USQX91702184",
    ]
    # `duration_ms` ve `popularity` da doluyor: ikisi de sadeleştirilmiş nesnede yok.
    assert items[0].item_metadata["duration_ms"] == 200000
    assert items[0].item_metadata["popularity"] == 60
    # Tek çağrı, tekilleştirilmiş: aynı parça hem top_tracks'te hem recently_played'de.
    assert catalog.calls == [["track-1", "track-2", "track-3", "track-4"]]


async def test_backfill_is_skipped_when_no_catalog_given(snapshots) -> None:
    """2B davranışı korunuyor: `catalog` verilmezse tek ek çağrı bile yapılmıyor."""
    outcome = await ListeningSync(BareRecentProvider(), snapshots).run(USER)

    assert outcome.synced is True
    items = await recent_items(snapshots)
    assert all(i.item_metadata["isrc"] is None for i in items)


async def test_backfill_does_not_ask_for_tracks_that_already_have_isrc(snapshots) -> None:
    """`top_tracks` ISRC taşıyor; kotayı boşa yakmamalı."""
    catalog = FakeCatalog()

    await ListeningSync(FakeProvider(), snapshots, catalog=catalog).run(USER)

    assert catalog.calls == []


async def test_backfill_failure_does_not_fail_the_sync(snapshots) -> None:
    """ISRC eksikliği 2C'yi düşürmüyor (MusicBrainz'e ad ile gidiyor); senkron sürmeli."""
    catalog = FakeCatalog(fail=True)

    outcome = await ListeningSync(BareRecentProvider(), snapshots, catalog=catalog).run(USER)

    assert outcome.synced is True
    items = await recent_items(snapshots)
    assert all(i.item_metadata["isrc"] is None for i in items)
```

`FakeCatalog` sınıfını da bu dosyaya, `BareRecentProvider`'dan önce ekle (yukarıdaki
Step 1'in ilk kod bloğu). `snapshots` fixture'ı dosyada zaten var.

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_listening_sync.py -q`
Expected: FAIL — `TypeError: ListeningSync.__init__() got an unexpected keyword argument 'catalog'`

- [ ] **Step 3: `sync.py`'yi genişlet**

`apps/api/app/services/listening/sync.py`:

Import ekle:

```python
from app.services.catalog.protocols import CatalogProvider
```

Sabit ekle (`ITEM_LIMIT`'in yanına):

```python
# Spotify'ın `GET /v1/tracks` uçundaki üst sınır. 2B'nin ISRC boşluğu tipik olarak tek
# çağrıyla kapanıyor (50 recently_played öğesi).
ISRC_BACKFILL_BATCH = 50
```

`__init__`'e dördüncü parametre:

```python
    def __init__(
        self,
        provider: MusicProvider,
        snapshots: ListeningSnapshotRepository,
        provider_name: str = PROVIDER,
        catalog: CatalogProvider | None = None,
    ) -> None:
        self._provider = provider
        self._snapshots = snapshots
        self._provider_name = provider_name
        # Opsiyonel: verilmezse 2B davranışı bit bit aynı kalıyor ve mevcut testler
        # değişmiyor.
        self._catalog = catalog
```

`run()` içinde, `if not snapshots: raise ...` bloğundan **sonra**, `replace` çağrısından
**önce**:

```python
        await self._backfill_isrc(snapshots)
```

Ve sınıfa yeni metot:

```python
    async def _backfill_isrc(self, snapshots: list[Snapshot]) -> None:
        """ISRC'si eksik parçaları toplu katalog okumasıyla doldurur.

        2B'nin bulgusu: Spotify `recently_played` uçunda sadeleştirilmiş track nesnesi
        döndürüyor, `external_ids` hiç gelmiyor. `DESIGN_NOTES §2.2`'nin ISRC öncelikli
        kimlik stratejisi o parçalar için çalışmazdı.

        Hata yutuluyor: ISRC eksikliği 2C'yi düşürmüyor (MusicBrainz'e ad ile gidiyor),
        o yüzden senkronu düşürmesi yanlış olur. Senkronun `return_exceptions=True`
        duruşuyla tutarlı.
        """
        if self._catalog is None:
            return

        missing = [
            item.provider_track_id
            for snapshot in snapshots
            for item in snapshot.items
            if item.provider_track_id and not item.item_metadata.get("isrc")
        ]
        if not missing:
            return

        # Sıra korunarak tekilleştiriliyor: aynı parça hem top_tracks'te hem
        # recently_played'de olabilir.
        unique = list(dict.fromkeys(missing))
        fetched: dict[str, ProviderTrack] = {}
        for start in range(0, len(unique), ISRC_BACKFILL_BATCH):
            batch = unique[start : start + ISRC_BACKFILL_BATCH]
            try:
                fetched.update(await self._catalog.get_tracks(batch))
            except Exception:  # noqa: BLE001
                logger.warning("ISRC backfill başarısız; null ISRC ile devam ediliyor")
                return

        for snapshot in snapshots:
            for item in snapshot.items:
                if not item.provider_track_id or item.item_metadata.get("isrc"):
                    continue
                track = fetched.get(item.provider_track_id)
                if track is None:
                    continue
                # Pydantic modeli değil sözlük değiştiriliyor: `SnapshotItem` frozen
                # olsa bile `item_metadata` yerinde güncellenebilir.
                item.item_metadata["isrc"] = track.isrc
                if track.duration_ms is not None:
                    item.item_metadata["duration_ms"] = track.duration_ms
                if track.popularity is not None:
                    item.item_metadata["popularity"] = track.popularity
```

- [ ] **Step 4: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_listening_sync.py -q`
Expected: PASS — mevcut testler dahil. Mevcut testlerin hiçbirini değiştirmedin; bu,
`catalog` parametresinin gerçekten opsiyonel olduğunun kanıtı.

- [ ] **Step 5: Sync endpoint'ini bağla**

`apps/api/app/api/v1/integrations.py`:

Import ekle:

```python
from app.services.spotify.catalog import SpotifyCatalogProvider
```

`_build_provider`'ın yanına:

```python
def _build_catalog(access_token: str, prefer_ipv4: bool) -> SpotifyCatalogProvider:
    return SpotifyCatalogProvider(access_token, prefer_ipv4=prefer_ipv4)
```

`sync` endpoint'inde `ListeningSync` kurulumunu değiştir:

```python
    provider = _build_provider(access_token, settings.prefer_ipv4_egress)
    catalog = _build_catalog(access_token, settings.prefer_ipv4_egress)
    try:
        outcome = await ListeningSync(provider, snapshots, catalog=catalog).run(
            user.id, force=force
        )
```

- [ ] **Step 6: Endpoint testlerinin hâlâ geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_integrations.py -q`
Expected: PASS. Mevcut sync testleri Spotify'ı `MockTransport` ile sahteliyor; backfill
`/v1/tracks` çağrısı eklenmiş olabilir. Test handler'ı bu yolu bilmiyorsa `get_tracks`
hata verir ve backfill sessizce vazgeçer — senkron yine başarılı olur, yani test
kırılmaz. Kırılıyorsa handler'a `/v1/tracks` için `{"tracks": []}` dönen bir dal ekle;
sahte sağlayıcının davranışını değiştirme.

- [ ] **Step 7: Tüm suite, lint, typecheck**

Run: `cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright`

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/services/listening/sync.py apps/api/app/api/v1/integrations.py \
        apps/api/tests/test_listening_sync.py apps/api/tests/test_integrations.py
git commit -m "feat(api): backfill missing ISRCs from the Spotify catalog during sync"
```

---

### Task 10: Mobil — Spotify'a aktar

**Files:**
- Modify: `apps/mobile/src/lib/types.ts`
- Modify: `apps/mobile/src/lib/api.ts`
- Modify: `apps/mobile/src/app/result/[id].tsx`

**Interfaces:**
- Consumes: Task 8'in `PlaylistExportResult` ve genişletilmiş `Playlist` yanıtı.
- Produces: `api.exportPlaylistToSpotify(playlistId, input)`, `api.getPlaylist(playlistId)`; `PlaylistExportResult`, `ExportedTrack`, `SkippedTrack` TS tipleri.

- [ ] **Step 1: Tipleri ekle**

`apps/mobile/src/lib/types.ts` — `Playlist` arayüzünü genişlet:

```typescript
export interface Playlist {
  id: string;
  title: string;
  description: string;
  items: PlaylistItem[];
  provider_playlist_id: string | null;
  /** `provider_playlist_id`'den türüyor; backend hesaplıyor (Faz 2D). */
  provider_playlist_url: string | null;
  /** Katalogda eşleşmiş parça sayısı. */
  resolved_count: number;
}
```

Dosyanın sonuna:

```typescript
/** Faz 2D: Spotify'a aktarma sonucu. */
export interface ExportedTrack {
  position: number;
  track_name: string;
  artist_name: string;
  provider_track_id: string;
}

export type SkipReason = 'no_match' | 'low_confidence' | 'deadline' | 'provider_error';

export interface SkippedTrack {
  position: number;
  track_name: string;
  artist_name: string;
  reason: SkipReason;
  best_score: number | null;
}

export interface PlaylistExportResult {
  provider_playlist_id: string;
  provider_playlist_url: string;
  /** `false` ise mevcut playlist'in içeriği değiştirildi. */
  created: boolean;
  exported: ExportedTrack[];
  skipped: SkippedTrack[];
}

export interface PlaylistExportInput {
  public?: boolean;
}
```

- [ ] **Step 2: API çağrılarını ekle**

`apps/mobile/src/lib/api.ts` — import listesine `Playlist`, `PlaylistExportInput`, `PlaylistExportResult` ekle ve `api` nesnesine:

```typescript
  getPlaylist: (playlistId: string) => request<Playlist>(`/playlists/${playlistId}`),
  exportPlaylistToSpotify: (playlistId: string, input: PlaylistExportInput = {}) =>
    request<PlaylistExportResult>(`/playlists/${playlistId}/export/spotify`, {
      method: 'POST',
      body: JSON.stringify(input),
    }),
```

- [ ] **Step 3: Sonuç ekranına aktarma akışını ekle**

`apps/mobile/src/app/result/[id].tsx` — mevcut yapıyı koruyarak değiştir. Import'lar:

```typescript
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocalSearchParams } from 'expo-router';
import {
  ActivityIndicator,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { api, ApiError } from '@/lib/api';
import type { PlaylistExportResult, SkipReason } from '@/lib/types';
```

Bileşenin içinde, mevcut `useQuery`'den sonra:

```typescript
  const queryClient = useQueryClient();
  const spotify = useQuery({ queryKey: ['spotify-status'], queryFn: api.spotifyStatus });

  const playlistId = data?.playlist?.id;
  const exportMutation = useMutation<PlaylistExportResult, Error>({
    mutationFn: () => api.exportPlaylistToSpotify(playlistId!),
    onSuccess: () => {
      // Playlist artık provider_playlist_id taşıyor: düğme "güncelle"ye dönsün.
      void queryClient.invalidateQueries({ queryKey: ['generation', id] });
    },
  });
```

Türkçe mesajlar için yardımcılar (dosyanın altına, `styles`'tan önce):

```typescript
const SKIP_REASONS: Record<SkipReason, string> = {
  no_match: 'katalogda bulunamadı',
  low_confidence: 'eşleşme güvenilir değil',
  deadline: 'süre doldu, denenmedi',
  provider_error: 'Spotify yanıt vermedi',
};

function exportErrorMessage(error: Error): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return 'Spotify hesabını Ayarlar > Entegrasyonlar’dan bağla.';
    if (error.status === 422) return 'Bu playlist’teki hiçbir parça Spotify’da bulunamadı.';
    if (error.status === 502) return 'Spotify şu anda yanıt vermiyor, sonra tekrar dene.';
  }
  return 'Aktarma başarısız oldu.';
}
```

JSX'te, `stubBadge`'den sonra ve parça listesinden önce:

```tsx
      <View style={styles.exportBox}>
        {!spotify.data?.connected && (
          <Text style={styles.exportHint}>
            {'Spotify’a aktarmak için hesabını Ayarlar > Entegrasyonlar’dan bağla.'}
          </Text>
        )}
        <Pressable
          accessibilityRole="button"
          disabled={!spotify.data?.connected || exportMutation.isPending || !playlistId}
          onPress={() => exportMutation.mutate()}
          style={[
            styles.exportButton,
            (!spotify.data?.connected || exportMutation.isPending) && styles.exportButtonOff,
          ]}
        >
          <Text style={styles.exportButtonText}>
            {exportMutation.isPending
              ? 'Aktarılıyor…'
              : playlist.provider_playlist_id
                ? 'Spotify’da güncelle'
                : 'Spotify’a aktar'}
          </Text>
        </Pressable>

        {playlist.provider_playlist_id && !exportMutation.data && (
          <Text style={styles.exportHint}>
            {'Güncelleme, Spotify’daki playlist’in içeriğini bu listeyle değiştirir.'}
          </Text>
        )}

        {exportMutation.isError && (
          <Text style={styles.exportError}>{exportErrorMessage(exportMutation.error)}</Text>
        )}

        {exportMutation.data && (
          <View style={styles.exportResult}>
            <Text style={styles.exportSummary}>
              {`${exportMutation.data.exported.length}/${
                exportMutation.data.exported.length + exportMutation.data.skipped.length
              } parça aktarıldı.`}
            </Text>
            <Pressable
              accessibilityRole="link"
              onPress={() => void Linking.openURL(exportMutation.data!.provider_playlist_url)}
            >
              <Text style={styles.exportLink}>{'Spotify’da aç'}</Text>
            </Pressable>
            {exportMutation.data.skipped.map((skipped) => (
              <Text key={skipped.position} style={styles.exportSkipped}>
                {`${skipped.track_name} — ${SKIP_REASONS[skipped.reason]}`}
              </Text>
            ))}
          </View>
        )}
      </View>
```

`styles`'a ekle:

```typescript
  exportBox: { gap: 8, marginTop: 12 },
  exportButton: {
    backgroundColor: '#1db954',
    paddingVertical: 12,
    borderRadius: 24,
    alignItems: 'center',
  },
  exportButtonOff: { backgroundColor: '#8b949e' },
  exportButtonText: { color: '#ffffff', fontWeight: '700', fontSize: 15 },
  exportHint: { fontSize: 12, color: '#57606a' },
  exportError: { fontSize: 13, color: '#cf222e' },
  exportResult: { gap: 4 },
  exportSummary: { fontSize: 14, fontWeight: '600' },
  exportLink: { fontSize: 14, color: '#0969da', fontWeight: '600' },
  exportSkipped: { fontSize: 12, color: '#9a6700' },
```

Not: Türkçe metinlerdeki kesme işareti `’` (U+2019) kullanılıyor ve metinler ifade olarak
veriliyor — düz `'` JSX gövdesinde `react/no-unescaped-entities` kuralını ihlal ediyor
(dosyada zaten bu yüzden bir yorum var).

- [ ] **Step 4: Lint ve typecheck**

Run: `cd apps/mobile && pnpm lint && pnpm typecheck`
Expected: sıfır hata. `exportMutation.data!` non-null assertion'ı lint kuralına takılırsa
değeri önce yerel değişkene al:
`const result = exportMutation.data;` ve blok içinde `result.provider_playlist_url` kullan.

- [ ] **Step 5: Commit**

```bash
git add apps/mobile/src/lib/types.ts apps/mobile/src/lib/api.ts \
        apps/mobile/src/app/result/\[id\].tsx
git commit -m "feat(mobile): export a generated playlist to Spotify"
```

---

### Task 11: Canlı doğrulama ve dokümantasyon

Bu task kod yazmıyor; ölçüyor ve kaydediyor. 2C'nin bıraktığı boşluk (mobil ekranın gerçek veriyle görülmemesi) burada da kapanıyor çünkü export akışı Spotify bağlantısı gerektiriyor.

**Files:**
- Modify: `docs/ROADMAP.md`
- Modify: `docs/superpowers/specs/2026-08-04-faz2d-katalog-export-design.md` (ölçüm sonuçları)

- [ ] **Step 1: Tüm doğrulama komutlarını çalıştır**

```bash
cd apps/api && uv run pytest -q
cd apps/api && uv run ruff check . && uv run pyright && uv run alembic check
cd apps/mobile && pnpm lint && pnpm typecheck
```

`TEST_DATABASE_URL` ayarlıysa SQL entegrasyon testleri **atlanmamalı**. Çıktıdaki test
sayısını ve `skipped` sayısını not al — ROADMAP'e yazılacak.

- [ ] **Step 2: Gerçek Spotify hesabıyla uçtan uca dene**

1. `pnpm api:dev` ve `pnpm mobile` başlat.
2. Giriş yap, Ayarlar > Entegrasyonlar'dan Spotify'ı bağla (senkron otomatik tetikleniyor).
3. Ana ekrandan bir prompt gönder, sonuç ekranına git.
4. **"Spotify'a aktar"** düğmesine bas.
5. Sonucu not al: kaç parça aktarıldı, kaçı atlandı, atlananların sebepleri.
6. "Spotify'da aç" bağlantısını izleyip playlist'in gerçekten oluştuğunu ve **private**
   olduğunu doğrula.
7. Düğmeye **ikinci kez** bas ("Spotify'da güncelle"). Spotify'da **ikinci bir playlist
   oluşmadığını** ve içeriğin kopyalanmadığını doğrula. Bu, `replace_tracks` kararının
   asıl testi.
8. Spotify'da playlist'i **sil**, sonra tekrar aktar. Yenisinin açıldığını ve hata
   alınmadığını doğrula (`TargetPlaylistMissing` yolu).
9. Ayrıca 2C'nin açık boşluğunu kapat: zevk profili ekranının (`settings/integrations`)
   gerçek veriyle doğru göründüğünü gözle kontrol et.

- [ ] **Step 3: ISRC backfill'in çalıştığını veritabanında doğrula**

`TEST_DATABASE_URL` değil, **geliştirme** veritabanında:

```sql
SELECT s.snapshot_type,
       count(*)                                              AS items,
       count(*) FILTER (WHERE i.metadata_json->>'isrc' IS NOT NULL) AS with_isrc
FROM listening_snapshot_items i
JOIN listening_snapshots s ON s.id = i.snapshot_id
WHERE s.snapshot_type IN ('recently_played', 'top_tracks')
GROUP BY s.snapshot_type;
```

2B'de `recently_played` için `with_isrc = 0` idi. Şimdi sıfırdan büyük olmalı. Sayıyı not
al — kapanan boşluğun kanıtı bu.

- [ ] **Step 4: Katalog cache'inin dolduğunu doğrula**

```sql
SELECT match_method, count(*), round(avg(confidence)::numeric, 3) AS avg_confidence
FROM catalog_track_matches
GROUP BY match_method
ORDER BY count(*) DESC;
```

`none` satırlarının `confidence` ortalaması eşik kalibrasyonunun girdisi. Eşleşme oranı
beklenmedik biçimde düşükse (örneğin %60'ın altında) `ACCEPT_THRESHOLD`'u düşürmeden önce
`none` satırlarının `lookup_key`'lerine bak: sorun eşikte mi, normalizasyonda mı?

- [ ] **Step 5: Spec'e ölçüm sonuçlarını yaz**

`docs/superpowers/specs/2026-08-04-faz2d-katalog-export-design.md` §10 "Riskler ve açık
noktalar" bölümündeki **"Stub playlist katalogda ne kadar bulunur?"** maddesini gerçek
sayıyla değiştir: kaç parçanın kaçı eşleşti, hangi yöntemle, atlananların sebepleri.
Eşik değiştirilmişse gerekçesini yaz.

- [ ] **Step 6: ROADMAP'i güncelle**

`docs/ROADMAP.md`:

1. "Şu an neredeyiz" bloğunu **Faz 3'e** kaydır. Faz 3'ün LLM/bütçe kısıtını koru
   (`OPENAI_API_KEY` boş, yerel model değerlendirilmeli).
2. Özet tablosunda Faz 2'yi **Tamamlandı** yap ve bitiş tarihini gir.
3. Faz 2 tablosunda 2D'yi **Tamamlandı (2026-08-…)** yap.
4. `### 2D — Katalog doğrulama ve playlist export ✅` bölümünü ekle. 2C bölümünün
   yapısını izle:
   - madde → nerede tablosu (dosya yolları)
   - spec ve plan yolları
   - **Doğrulandı** paragrafı: test sayısı, canlı denemenin sonuçları (kaç parça
     aktarıldı, ikinci basışta kopya oluşmadı, silinmiş playlist yeniden açıldı)
   - **Tasarım kararları ve gerekçeleri**: iki Protocol'e bölme, çözümlemeden sonra
     create, private varsayılan, `replace_tracks` ile yeniden yazma, `market`
     geçilmemesi, senkron export + 15 sn deadline, iki sert eleme kuralı
   - **Uygulama sırasında bulunanlar**: plan yazılırken yakalanan iki hata —
     `_DASH` karakter sınıfının gömülünce bozulması ve `SpotifyNotFound`'ın nötr
     `TargetPlaylistMissing`'e çevrilmesi gereği — ve uygulama sırasında çıkan yenileri
   - **Faz 3/4'ü etkileyen notlar**: `catalog_track_matches` Faz 4'ün aday doğrulamasına
     hazır; aday üretim okumaları (sanatçının diğer parçaları, tag ile arama) hâlâ
     yazılmadı; `none` satırlarının `confidence` dağılımı eşik kalibrasyonunun girdisi
5. 2C bölümündeki **"Açık kalan boşluk — mobil ekran gerçek cihazda görülmedi"**
   maddesini, Step 2.9'da doğrulandıysa kapat.

- [ ] **Step 7: Commit**

```bash
git add docs/ROADMAP.md docs/superpowers/specs/2026-08-04-faz2d-katalog-export-design.md
git commit -m "docs: phase 2D complete"
```

---

## Doğrulama özeti

Plan bittiğinde şunların hepsi geçmeli:

```bash
cd apps/api && uv run pytest -q          # yeni: ~75 test (matching 24, catalog 10, resolver 19, repos 13, export 8+11, endpoints 12, sync 4)
cd apps/api && uv run ruff check .
cd apps/api && uv run pyright
cd apps/api && uv run alembic check
cd apps/mobile && pnpm lint && pnpm typecheck
```

SQL entegrasyon testleri için `TEST_DATABASE_URL` gerekir (şemayı sıfırlar — yalnızca
atılabilir bir veritabanına yöneltin).
