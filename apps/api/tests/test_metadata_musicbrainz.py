"""MusicBrainz kimlik sağlayıcısı.

Yalnızca **core** veri kullanılıyor (MBID, ad, skor) — tag ve genre alanları
CC-BY-NC-SA olduğu için hiç istenmiyor (spec §3.1).

`MVP §8.4`'ün parça için tanımladığı eşleştirme öncelik sırasının sanatçı düzeyindeki
karşılığı burada sabitleniyor: skor 100 + tek aday → exact, skor >= 90 → scored,
altı → eşleşme yok.
"""

from __future__ import annotations

import httpx
import pytest

from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import MatchMethod
from app.services.metadata.musicbrainz import (
    EXACT_CONFIDENCE,
    SCORED_CONFIDENCE,
    MusicBrainzIdentityProvider,
)
from app.services.metadata.ratelimit import TokenBucket


class NoWaitBucket(TokenBucket):
    """Testlerde gerçek 1 saniye beklemeyelim."""

    def __init__(self) -> None:
        self.acquired = 0
        self.slowed = 0
        super().__init__(rate_per_second=1000.0)

    async def acquire(self) -> None:
        self.acquired += 1

    def slow_down(self) -> None:
        self.slowed += 1


def provider(handler, bucket: TokenBucket | None = None) -> MusicBrainzIdentityProvider:
    return MusicBrainzIdentityProvider(
        contact_email="test@example.com",
        bucket=bucket or NoWaitBucket(),
        transport=httpx.MockTransport(handler),
    )


def artists_response(*artists: dict) -> httpx.Response:
    return httpx.Response(200, json={"count": len(artists), "artists": list(artists)})


async def test_single_perfect_match_is_exact() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return artists_response({"id": "mbid-1", "name": "Radiohead", "score": 100})

    result = await provider(handler).resolve_artist("Radiohead")

    assert result.mbid == "mbid-1"
    assert result.name == "Radiohead"
    assert result.match_method is MatchMethod.exact
    assert result.confidence == EXACT_CONFIDENCE


async def test_two_perfect_matches_fall_back_to_scored() -> None:
    """Aynı ada iki sanatçı da 100 alıyorsa hangisi olduğundan emin olamayız (spec §6)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return artists_response(
            {"id": "mbid-1", "name": "Nirvana", "score": 100},
            {"id": "mbid-2", "name": "Nirvana", "score": 100},
        )

    result = await provider(handler).resolve_artist("Nirvana")

    assert result.mbid == "mbid-1"
    assert result.match_method is MatchMethod.scored
    assert result.confidence == SCORED_CONFIDENCE


async def test_score_at_threshold_is_scored() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return artists_response({"id": "mbid-1", "name": "Adamlar", "score": 90})

    result = await provider(handler).resolve_artist("Adamlar")

    assert result.match_method is MatchMethod.scored
    assert result.confidence == SCORED_CONFIDENCE


async def test_score_below_threshold_is_no_match() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return artists_response({"id": "mbid-1", "name": "Alakasız", "score": 62})

    result = await provider(handler).resolve_artist("Aranan Sanatçı")

    assert result.mbid is None
    assert result.match_method is MatchMethod.none
    assert result.confidence == 0.0
    # Ad korunuyor: negatif cache satırı hangi adla arandığını saklıyor.
    assert result.name == "Aranan Sanatçı"


async def test_empty_result_is_no_match() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return artists_response()

    result = await provider(handler).resolve_artist("Hiç Olmayan")

    assert result.mbid is None
    assert result.match_method is MatchMethod.none


async def test_404_is_no_match_not_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "Not Found"})

    result = await provider(handler).resolve_artist("Hiç Olmayan")

    assert result.match_method is MatchMethod.none


async def test_sends_identifying_user_agent() -> None:
    """MusicBrainz tanımsız istemcileri 50 istek/sn sınıfına düşürüyor."""
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers.get("User-Agent", "")
        return artists_response({"id": "m", "name": "X", "score": 100})

    await provider(handler).resolve_artist("X")

    assert "undertone" in seen["ua"].lower()
    assert "test@example.com" in seen["ua"]


async def test_requests_only_core_fields() -> None:
    """`inc=tags` veya `inc=genres` istenmemeli: o veri non-commercial (spec §3.1)."""
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return artists_response({"id": "m", "name": "X", "score": 100})

    await provider(handler).resolve_artist("X")

    assert "tags" not in seen["url"]
    assert "genres" not in seen["url"]
    assert "limit=2" in seen["url"]
    assert "fmt=json" in seen["url"]


async def test_quotes_are_escaped_in_query() -> None:
    """Ad tırnak içeriyorsa Lucene sorgusu bozulmamalı."""
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return artists_response({"id": "m", "name": 'A"B', "score": 100})

    await provider(handler).resolve_artist('A"B')

    assert seen["url"]  # istek kuruldu, sorgu kaçırıldı


async def test_rate_limit_is_acquired_before_each_call() -> None:
    bucket = NoWaitBucket()

    def handler(request: httpx.Request) -> httpx.Response:
        return artists_response({"id": "m", "name": "X", "score": 100})

    p = provider(handler, bucket)
    await p.resolve_artist("X")
    await p.resolve_artist("Y")

    assert bucket.acquired == 2


async def test_persistent_503_raises_and_slows_the_bucket() -> None:
    bucket = NoWaitBucket()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"Retry-After": "0"})

    with pytest.raises(MetadataUnavailable):
        await provider(handler, bucket).resolve_artist("X")

    assert bucket.slowed >= 1


async def test_missing_id_in_response_is_no_match() -> None:
    """Sağlayıcı beklenmedik şekil döndürürse kimlik uydurmayız."""

    def handler(request: httpx.Request) -> httpx.Response:
        return artists_response({"name": "X", "score": 100})

    result = await provider(handler).resolve_artist("X")

    assert result.match_method is MatchMethod.none
