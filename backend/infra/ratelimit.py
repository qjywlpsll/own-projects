"""令牌桶限流"""
import time
from collections import defaultdict


class TokenBucket:
    def __init__(self, rate: float = 10.0, capacity: int = 100):
        self.rate = rate
        self.capacity = capacity
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_time)

    def allow(self, key: str, tokens: int = 1) -> bool:
        now = time.monotonic()
        if key in self._buckets:
            current, last = self._buckets[key]
            elapsed = now - last
            current = min(self.capacity, current + elapsed * self.rate)
        else:
            current = float(self.capacity)
        if current >= tokens:
            self._buckets[key] = (current - tokens, now)
            return True
        self._buckets[key] = (current, now)
        return False


# 全局限流器
search_limiter = TokenBucket(rate=5.0, capacity=20)
api_limiter = TokenBucket(rate=20.0, capacity=100)
