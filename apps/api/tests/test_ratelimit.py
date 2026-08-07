"""Kayan pencereli, süreç içi rate limiter.

LLM maliyet sigortası (TECH_STACK §6.5). Süreç içi olması bilinçli: dev-mode tek
süreç; gerçek dağıtık limit Faz 6'nın işi. Saat enjekte edilir — testler uyumaz.
"""

from __future__ import annotations

from app.core.ratelimit import SlidingWindowLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make() -> tuple[SlidingWindowLimiter, FakeClock]:
    clock = FakeClock()
    return SlidingWindowLimiter(limit=5, window_seconds=60.0, clock=clock), clock


def test_allows_up_to_limit_then_blocks() -> None:
    limiter, _ = make()

    assert [limiter.allow("u1") for _ in range(6)] == [True] * 5 + [False]


def test_window_slides() -> None:
    limiter, clock = make()
    for _ in range(5):
        limiter.allow("u1")
    assert limiter.allow("u1") is False

    clock.now += 61.0

    assert limiter.allow("u1") is True


def test_partial_expiry_frees_partial_budget() -> None:
    limiter, clock = make()
    limiter.allow("u1")            # t=1000
    clock.now += 30.0
    for _ in range(4):
        limiter.allow("u1")        # t=1030, pencere dolu
    assert limiter.allow("u1") is False

    clock.now += 31.0              # t=1061: yalnızca ilk kayıt düştü

    assert limiter.allow("u1") is True
    assert limiter.allow("u1") is False


def test_users_are_isolated() -> None:
    limiter, _ = make()
    for _ in range(5):
        limiter.allow("u1")

    assert limiter.allow("u2") is True


def test_blocked_attempt_does_not_consume_budget() -> None:
    """Reddedilen istek pencereye yazılmaz; yoksa spam kullanıcı süresiz kilitlenir."""
    limiter, clock = make()
    for _ in range(5):
        limiter.allow("u1")
    for _ in range(100):
        limiter.allow("u1")        # hepsi red; pencereye girmemeli

    clock.now += 61.0

    assert limiter.allow("u1") is True
