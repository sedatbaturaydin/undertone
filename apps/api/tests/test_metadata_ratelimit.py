"""MusicBrainz'in 1 istek/sn sınırına uyan token bucket.

Zaman kaynağı ve uyku fonksiyonu enjekte ediliyor: gerçek `sleep` ile test edilse
saniyeler sürerdi ve zamanlamaya bağlı kırılgan olurdu.
"""

from __future__ import annotations

from app.services.metadata.ratelimit import TokenBucket


class FakeClock:
    """Kontrollü saat. `sleep` gerçekten beklemez, saati ileri alır."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


async def test_first_acquire_does_not_wait() -> None:
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, time_source=clock.time, sleeper=clock.sleep)

    await bucket.acquire()

    assert clock.slept == []


async def test_second_immediate_acquire_waits_the_interval() -> None:
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, time_source=clock.time, sleeper=clock.sleep)

    await bucket.acquire()
    await bucket.acquire()

    assert clock.slept == [1.0]


async def test_no_wait_when_enough_time_already_passed() -> None:
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, time_source=clock.time, sleeper=clock.sleep)

    await bucket.acquire()
    clock.now += 5.0
    await bucket.acquire()

    assert clock.slept == []


async def test_partial_wait_when_some_time_passed() -> None:
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, time_source=clock.time, sleeper=clock.sleep)

    await bucket.acquire()
    clock.now += 0.4
    await bucket.acquire()

    assert clock.slept == [0.6]


async def test_rate_faster_than_one_per_second() -> None:
    """Wikidata gibi daha gevşek servisler için aynı sınıf kullanılabilir."""
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=5.0, time_source=clock.time, sleeper=clock.sleep)

    await bucket.acquire()
    await bucket.acquire()

    assert clock.slept == [0.2]


async def test_slow_down_widens_the_interval() -> None:
    """MusicBrainz 503 verdiğinde sınıra fazla yaklaştığımız anlamına geliyor."""
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, time_source=clock.time, sleeper=clock.sleep)

    bucket.slow_down()
    await bucket.acquire()
    await bucket.acquire()

    assert clock.slept == [2.0]


async def test_slow_down_is_capped() -> None:
    """Sonsuz yavaşlama kuyruğu tamamen durdururdu."""
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, time_source=clock.time, sleeper=clock.sleep)

    for _ in range(20):
        bucket.slow_down()

    await bucket.acquire()
    await bucket.acquire()

    assert clock.slept == [bucket.max_interval]


async def test_serializes_concurrent_callers() -> None:
    """Tek işçi varsayımı yeterli değil: aynı süreçte iki çağrı da sırayla geçmeli."""
    import asyncio

    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, time_source=clock.time, sleeper=clock.sleep)

    await asyncio.gather(bucket.acquire(), bucket.acquire(), bucket.acquire())

    assert clock.slept == [1.0, 1.0]
