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
    _ALPHABET,
    _MAX_CONSECUTIVE_FAILURES,
    _SLICE_COUNT,
    _SUBDIVIDE_AFTER,
    WikidataSweeper,
)
from app.services.metadata.wikidata import SweepRow

NOW = datetime(2026, 8, 15, 12, 0, tzinfo=UTC)


class FakeProvider:
    def __init__(
        self,
        rows_by_prefix=None,
        failing: bool = False,
        fail_prefixes: set[str] | None = None,
    ) -> None:
        self._rows = rows_by_prefix or {}
        self._failing = failing
        # `failing` TÜM çağrıları batırır; `fail_prefixes` yalnızca içindeki tam
        # eşleşen prefix'leri (tek veya iki karakterli) batırır — alt dilimlerde
        # kısmi başarı/başarısızlık senaryosu kurmayı sağlıyor.
        self.fail_prefixes = fail_prefixes or set()
        self.prefixes: list[str] = []

    async def sweep_slice(self, prefix: str) -> list[SweepRow]:
        self.prefixes.append(prefix)
        if self._failing or prefix in self.fail_prefixes:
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
    await state_repo.save(
        SweepState(last_completed_at=None, current_slice=_SLICE_COUNT - 1, rows_upserted=5)
    )

    await sweeper(FakeProvider()).advance_if_due(
        state_repo, InMemoryArtistMetadataRepository(), now=NOW
    )

    state = await state_repo.get()
    assert state.current_slice is None
    assert state.last_completed_at == NOW


async def test_not_due_when_recent_and_no_partial_round() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(
        SweepState(last_completed_at=NOW - timedelta(days=1), current_slice=None, rows_upserted=5)
    )
    provider = FakeProvider()

    due = await sweeper(provider).advance_if_due(
        state_repo, InMemoryArtistMetadataRepository(), now=NOW
    )

    assert due is False
    assert provider.prefixes == []


async def test_due_when_stale() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(
        SweepState(last_completed_at=NOW - timedelta(days=8), current_slice=None, rows_upserted=5)
    )

    due = await sweeper(FakeProvider()).advance_if_due(
        state_repo, InMemoryArtistMetadataRepository(), now=NOW
    )

    assert due is True


async def test_partial_round_resumes_even_if_recent() -> None:
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(
        SweepState(last_completed_at=NOW - timedelta(hours=1), current_slice=30, rows_upserted=5)
    )
    provider = FakeProvider()

    await sweeper(provider).advance_if_due(
        state_repo, InMemoryArtistMetadataRepository(), now=NOW
    )

    assert provider.prefixes == [_ALPHABET[30]]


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


async def test_new_round_resets_row_counter_and_ignores_previous_total() -> None:
    """Önceki turun toplamı tavanı aşmış olsa bile YENİ tur sıfırdan sayar;
    süpürme kalıcı olarak devre dışı kalmaz."""
    state_repo = InMemorySweepStateRepository()
    await state_repo.save(
        SweepState(
            last_completed_at=NOW - timedelta(days=8), current_slice=None, rows_upserted=999_999
        )
    )
    row = SweepRow(spotify_id="0abc", name="Artist", mbid="m1", genres=["jazz"])
    provider = FakeProvider({"0": [row]})

    result = await sweeper(provider, max_artists=50).advance_if_due(
        state_repo, InMemoryArtistMetadataRepository(), now=NOW
    )

    assert result is True  # tavana çarpmadı, dilim işledi
    assert provider.prefixes == [_ALPHABET[0]]  # sorgu gerçekten atıldı
    state = await state_repo.get()
    assert state.rows_upserted == 1  # sayaç sıfırdan başladı
    assert state.current_slice == 1


async def test_consecutive_failures_trigger_cooldown() -> None:
    provider = FakeProvider(failing=True)
    s = sweeper(provider)
    state_repo, artists = InMemorySweepStateRepository(), InMemoryArtistMetadataRepository()

    for _ in range(_MAX_CONSECUTIVE_FAILURES):
        assert await s.advance_if_due(state_repo, artists, now=NOW) is False

    calls_before = len(provider.prefixes)
    assert await s.advance_if_due(state_repo, artists, now=NOW) is False  # soğumada
    assert len(provider.prefixes) == calls_before  # sorgu atılmadı


async def test_slice_subdivides_after_repeated_failures() -> None:
    """Aynı dilim `_SUBDIVIDE_AFTER` kez art arda batınca 62 iki-karakterli alt
    dilime bölünür; kısmi başarı (bazıları batar, diğerleri toplanır) advance'i
    True döndürür ve sayaçları sıfırlar."""
    prefix0 = _ALPHABET[0]
    failing_sub = prefix0 + _ALPHABET[5]  # alt dilimlerden biri de batacak
    ok_sub = prefix0 + _ALPHABET[1]  # bu alt dilim satır taşıyacak
    row = SweepRow(spotify_id="0Bxyz", name="Artist", mbid="m1", genres=["jazz"])
    provider = FakeProvider(
        rows_by_prefix={ok_sub: [row]},
        fail_prefixes={prefix0, failing_sub},
    )
    state_repo, artists = InMemorySweepStateRepository(), InMemoryArtistMetadataRepository()
    s = sweeper(provider)

    # 1. ve 2. deneme tek karakterli prefix'i dener, ikisi de batar.
    assert await s.advance_if_due(state_repo, artists, now=NOW) is False
    assert provider.prefixes == [prefix0]
    assert await s.advance_if_due(state_repo, artists, now=NOW) is False
    assert provider.prefixes == [prefix0, prefix0]

    calls_before = len(provider.prefixes)
    result = await s.advance_if_due(state_repo, artists, now=NOW)

    assert result is True  # kısmi başarı: advance ilerledi
    subdivide_calls = provider.prefixes[calls_before:]
    assert subdivide_calls == [prefix0 + ch for ch in _ALPHABET]  # 62 alt dilim, sırayla
    assert len(subdivide_calls) == _SLICE_COUNT
    assert (await artists.get_metadata("m1")) is not None  # ok_sub'ın satırı toplandı

    state = await state_repo.get()
    assert state.current_slice == 1  # dilim ilerledi
    assert state.rows_upserted == 1

    # Sayaçlar sıfırlandı: bir sonraki dilim yeniden _SUBDIVIDE_AFTER ardışık hata
    # gerektirir, tek bir hata onu hemen bölmez.
    calls_before2 = len(provider.prefixes)
    provider.fail_prefixes.add(_ALPHABET[1])
    assert await s.advance_if_due(state_repo, artists, now=NOW) is False
    assert provider.prefixes[calls_before2:] == [_ALPHABET[1]]


async def test_subdivided_total_failure_raises_and_counts() -> None:
    """Alt dilimlerin TÜMÜ batarsa `_fetch_subdivided` `MetadataUnavailable` fırlatır;
    advance False döner ve ardışık hata sayacı ilerlemeye devam eder — 5. tam
    çöküşte soğuma devreye girer (aynı `test_consecutive_failures_trigger_cooldown`
    kurgusu, ama bölünmüş dilim üzerinden)."""
    provider = FakeProvider(failing=True)  # tüm çağrılar batar: tek karakterli de, alt dilim de
    s = sweeper(provider)
    state_repo, artists = InMemorySweepStateRepository(), InMemoryArtistMetadataRepository()

    for _ in range(_MAX_CONSECUTIVE_FAILURES):
        assert await s.advance_if_due(state_repo, artists, now=NOW) is False

    # İlk _SUBDIVIDE_AFTER çağrı tek karakterli prefix'i dener; kalanı 62'şer alt
    # dilime bölünür (hepsi batar, `_fetch_subdivided` her seferinde yeniden fırlatır).
    single_calls = _SUBDIVIDE_AFTER
    subdivide_rounds = _MAX_CONSECUTIVE_FAILURES - _SUBDIVIDE_AFTER
    assert provider.prefixes[:single_calls] == [_ALPHABET[0]] * single_calls
    assert len(provider.prefixes) == single_calls + subdivide_rounds * _SLICE_COUNT

    calls_before = len(provider.prefixes)
    assert await s.advance_if_due(state_repo, artists, now=NOW) is False  # soğumada
    assert len(provider.prefixes) == calls_before  # sorgu atılmadı: cooldown aktif
