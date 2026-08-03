"""Token bucket — MusicBrainz'in 1 istek/sn sınırına uyum.

`DESIGN_NOTES §2.2` ilke 5: MusicBrainz için tek işçi + token bucket. Sınır IP başına
uygulandığı için süreç genelinde tek bir bucket paylaşılır.

Zaman kaynağı ve uyku fonksiyonu enjekte edilebiliyor: testler gerçek saniyeler
beklemek zorunda kalmasın.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

TimeSource = Callable[[], float]
Sleeper = Callable[[float], Awaitable[None]]

# Sınıra takıldıkça aralık genişliyor ama sonsuza gitmiyor: aksi halde tek bir kötü an
# kuyruğu kalıcı olarak durdurabilirdi.
_MAX_INTERVAL_MULTIPLIER = 4.0
_SLOW_DOWN_STEP = 2.0


class TokenBucket:
    def __init__(
        self,
        rate_per_second: float,
        *,
        time_source: TimeSource | None = None,
        sleeper: Sleeper | None = None,
    ) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second pozitif olmalı")
        self._base_interval = 1.0 / rate_per_second
        self._interval = self._base_interval
        self._time = time_source or time.monotonic
        self._sleep = sleeper or asyncio.sleep
        self._next_allowed: float | None = None
        # Aynı süreçte birden fazla çağrı olursa sıraya girsinler; yoksa ikisi de
        # "şu an uygun" görüp aynı anda çıkardı.
        self._lock = asyncio.Lock()

    @property
    def max_interval(self) -> float:
        return self._base_interval * _MAX_INTERVAL_MULTIPLIER

    def slow_down(self) -> None:
        """Sağlayıcı sınır sinyali verdi; aralığı genişlet."""
        self._interval = min(self._interval * _SLOW_DOWN_STEP, self.max_interval)

    def reset(self) -> None:
        self._interval = self._base_interval

    async def acquire(self) -> None:
        """Sıra gelene kadar bekler. İlk çağrı hiç beklemez."""
        async with self._lock:
            now = self._time()
            if self._next_allowed is not None and now < self._next_allowed:
                await self._sleep(self._next_allowed - now)
                now = self._time()
            self._next_allowed = now + self._interval
