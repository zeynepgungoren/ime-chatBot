"""Basit, bellek içi, IP başına istek sınırlayıcı.

Tek süreçli kurulum için yeterlidir (uvicorn tek worker). Birden fazla worker
veya sunucuya geçilirse sayaçların Redis gibi ortak bir yerde tutulması gerekir.
"""

import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Her anahtar (IP) için birden çok zaman penceresinde istek sınırı uygular.

    windows: [(saniye, izin verilen istek sayısı), ...]
    """

    def __init__(self, windows: list[tuple[int, int]], clock=time.monotonic):
        self.windows = [(s, n) for s, n in windows if n > 0]
        self.longest = max((s for s, _ in self.windows), default=0)
        self.clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, record: bool = True) -> int | None:
        """İstek kabul edilirse None, edilmezse kaç saniye sonra denenebileceğini döndürür.

        record=False: yalnızca sınırın aşılıp aşılmadığına bakar, sayaca eklemez
        (ör. yalnızca başarısız giriş denemelerini saymak için).
        """
        if not self.windows:
            return None
        now = self.clock()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - self.longest:
                hits.popleft()
            for seconds, limit in self.windows:
                in_window = [t for t in hits if t > now - seconds]
                if len(in_window) >= limit:
                    return max(1, int(in_window[0] + seconds - now) + 1)
            if record:
                hits.append(now)
            if len(self._hits) > 10_000:  # Bellek şişmesin: boşalmış anahtarları temizle
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return None
