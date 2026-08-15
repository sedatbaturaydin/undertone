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
