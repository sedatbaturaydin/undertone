"""Arka plan işçisinin döngü davranışı.

Turun içeriği test_metadata_enrichment.py'de test ediliyor; burada ölçülen şey döngü:
başlangıçta stale kurtarma, kuyruk boşken uyuma, iptal edilebilirlik.

Uyku fonksiyonu enjekte ediliyor — gerçek `asyncio.sleep` ile test saniyelerce sürerdi.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core.config import Settings
from app.services.metadata.worker import (
    STALE_AFTER_SECONDS,
    EnrichmentWorker,
    build_worker,
)


class FakeRound:
    """Turu taklit eder: her çağrıda sıradaki sonucu döndürür."""

    def __init__(self, results: list[int]) -> None:
        self.results = list(results)
        self.calls = 0

    async def __call__(self) -> int:
        self.calls += 1
        if self.results:
            return self.results.pop(0)
        return 0


class FakeRecovery:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, *, older_than_seconds: float) -> int:
        self.calls.append(older_than_seconds)
        return 2


class FakeSleeper:
    def __init__(self, stop_after: int) -> None:
        self.slept: list[float] = []
        self.stop_after = stop_after
        self.stop = asyncio.Event()

    async def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)
        if len(self.slept) >= self.stop_after:
            self.stop.set()


def make_worker(
    rounds: list[int],
    *,
    idle_sleep: float = 5.0,
    stop_after_sleeps: int = 1,
) -> tuple[EnrichmentWorker, FakeRound, FakeRecovery, FakeSleeper]:
    run_round = FakeRound(rounds)
    recover = FakeRecovery()
    sleeper = FakeSleeper(stop_after_sleeps)
    worker = EnrichmentWorker(
        run_round=run_round,
        recover_stale=recover,
        idle_sleep=idle_sleep,
        sleeper=sleeper,
    )
    return worker, run_round, recover, sleeper


async def test_recovers_stale_jobs_before_the_first_round() -> None:
    """Süreç tur ortasında ölmüşse işler 'running'de kilitli kalmış olabilir."""
    worker, _, recover, sleeper = make_worker([0])

    await worker.run_forever(stop=sleeper.stop)

    assert recover.calls == [STALE_AFTER_SECONDS]


async def test_sleeps_when_the_queue_is_empty() -> None:
    worker, run_round, _, sleeper = make_worker([0], idle_sleep=5.0)

    await worker.run_forever(stop=sleeper.stop)

    assert run_round.calls == 1
    assert sleeper.slept == [5.0]


async def test_does_not_sleep_while_work_remains() -> None:
    """Kuyruk doluyken beklemek gecikmeyi boşa büyütür."""
    worker, run_round, _, sleeper = make_worker([3, 2, 0], stop_after_sleeps=1)

    await worker.run_forever(stop=sleeper.stop)

    assert run_round.calls == 3
    assert sleeper.slept == [5.0]


async def test_stops_when_the_stop_event_is_set() -> None:
    worker, run_round, _, sleeper = make_worker([0], stop_after_sleeps=1)

    await worker.run_forever(stop=sleeper.stop)

    assert sleeper.stop.is_set()


async def test_stop_before_start_runs_nothing() -> None:
    worker, run_round, recover, sleeper = make_worker([1])
    sleeper.stop.set()

    await worker.run_forever(stop=sleeper.stop)

    assert run_round.calls == 0


async def test_round_error_does_not_kill_the_loop() -> None:
    """Beklenmeyen bir hata işçiyi sessizce durdurursa kuyruk sonsuza kadar dolu kalır."""
    calls: list[int] = []

    async def failing_round() -> int:
        calls.append(1)
        raise RuntimeError("beklenmeyen")

    sleeper = FakeSleeper(stop_after=2)
    worker = EnrichmentWorker(
        run_round=failing_round,
        recover_stale=FakeRecovery(),
        idle_sleep=5.0,
        sleeper=sleeper,
    )

    await worker.run_forever(stop=sleeper.stop)

    assert len(calls) == 2
    # Hata sonrası da bekleniyor: sıkı döngüde hata basmak logu doldurur.
    assert sleeper.slept == [5.0, 5.0]


async def _noop_recover(*, older_than_seconds: float) -> int:
    return 0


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
    """hook False döndürür → idle_sleep uygulanır (aynı kurgu, hook False; sleeps dolu)."""
    hook_calls: list[int] = []
    sleeps: list[float] = []
    stop = asyncio.Event()

    async def empty_round() -> int:
        if hook_calls:
            stop.set()
        return 0

    async def hook() -> bool:
        hook_calls.append(1)
        return False

    async def sleeper(seconds: float) -> None:
        sleeps.append(seconds)

    worker = EnrichmentWorker(
        run_round=empty_round, recover_stale=_noop_recover,
        idle_hook=hook, sleeper=sleeper,
    )
    await worker.run_forever(stop)

    assert hook_calls  # hook çalıştı
    assert sleeps  # hook iş yapmadıysa idle uykusu uygulanır


async def test_queue_work_skips_idle_hook() -> None:
    """run_round > 0 döndürürken hook hiç çağrılmaz."""
    hook_calls: list[int] = []
    stop = asyncio.Event()
    calls = {"n": 0}

    async def busy_round() -> int:
        calls["n"] += 1
        if calls["n"] >= 3:
            stop.set()
        return 1

    async def hook() -> bool:
        hook_calls.append(1)
        return False

    async def sleeper(seconds: float) -> None:
        pass

    worker = EnrichmentWorker(
        run_round=busy_round, recover_stale=_noop_recover,
        idle_hook=hook, sleeper=sleeper,
    )
    await worker.run_forever(stop)

    assert calls["n"] == 3
    assert hook_calls == []  # kuyrukta iş varken hook hiç çağrılmadı


async def test_idle_hook_error_does_not_kill_worker() -> None:
    """hook RuntimeError fırlatır; döngü devam eder (ikinci turda stop set edilir)."""
    hook_calls: list[int] = []
    stop = asyncio.Event()

    async def empty_round() -> int:
        return 0

    async def hook() -> bool:
        hook_calls.append(1)
        if len(hook_calls) >= 2:
            stop.set()
        raise RuntimeError("boom")

    async def sleeper(seconds: float) -> None:
        pass

    worker = EnrichmentWorker(
        run_round=empty_round, recover_stale=_noop_recover,
        idle_hook=hook, sleeper=sleeper,
    )
    await worker.run_forever(stop)

    assert len(hook_calls) == 2  # hata ikinci turu engellemedi


def test_idle_hook_runs_only_when_queue_is_empty() -> None:
    """Zincir sözleşmesi: kuyruk iş verdiyse boşta kalma görevi çalışmaz."""
    calls: list[str] = []

    async def busy_round() -> int:
        calls.append("round")
        return 0 if len(calls) > 1 else 1

    async def idle() -> bool:
        calls.append("idle")
        return False

    stop = asyncio.Event()

    async def sleeper(_: float) -> None:
        stop.set()

    worker = EnrichmentWorker(
        run_round=busy_round,
        recover_stale=_noop_recover,
        idle_hook=idle,
        sleeper=sleeper,
    )
    asyncio.run(worker.run_forever(stop))

    assert calls == ["round", "round", "idle"]


async def test_cancellation_propagates() -> None:
    """Lifespan kapanışta görevi iptal ediyor; işçi bunu yutmamalı."""

    async def slow_round() -> int:
        await asyncio.sleep(3600)
        return 0

    worker = EnrichmentWorker(
        run_round=slow_round,
        recover_stale=FakeRecovery(),
        idle_sleep=5.0,
    )
    task = asyncio.create_task(worker.run_forever(stop=asyncio.Event()))
    await asyncio.sleep(0)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# --- Kurulum kapıları -------------------------------------------------------------


def settings(**overrides) -> Settings:
    base = {
        "app_env": "test",
        "database_url": "postgresql+asyncpg://x/y",
        "musicbrainz_contact_email": "a@b.c",
        "metadata_worker_enabled": True,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def test_worker_is_not_built_without_database() -> None:
    """Anahtarsız `pnpm api:dev` modu bozulmamalı; kalıcı kuyruk da yok."""
    assert build_worker(settings(database_url=None)) is None


def test_worker_is_not_built_without_contact_email() -> None:
    """MusicBrainz tanımsız istemcileri kısıtlıyor; kimliksiz çağrı yapmayız."""
    assert build_worker(settings(musicbrainz_contact_email=None)) is None


def test_worker_can_be_disabled_explicitly() -> None:
    assert build_worker(settings(metadata_worker_enabled=False)) is None


def test_worker_is_built_when_configured() -> None:
    assert build_worker(settings()) is not None
