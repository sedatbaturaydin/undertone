"""Süreç içi, kullanıcı başına kayan pencereli sınırlayıcı.

LLM çağrısının maliyet sigortası (TECH_STACK §6.5). Süreç içi olması bilinçli:
dev-mode tek süreçte koşuyor, ≤25 kullanıcı var; yeniden başlatmada sıfırlanması
kabul edilebilir. Çok süreçli gerçek rate limiting Faz 6'nın işi.

Saat enjekte edilebilir: testler uyumadan pencere kaydırır (2C'nin token bucket
testleriyle aynı yaklaşım).
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(
        self,
        limit: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._events: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        """Bütçe varsa kaydeder ve True döner; yoksa KAYDETMEDEN False.

        Reddedilen istek pencereye yazılmaz — yazılsaydı sürekli deneyen kullanıcı
        bütçesi hiç boşalmadan süresiz kilitlenirdi.
        """
        now = self._clock()
        events = self._events.setdefault(key, deque())
        while events and now - events[0] >= self._window:
            events.popleft()
        if len(events) >= self._limit:
            return False
        events.append(now)
        return True
