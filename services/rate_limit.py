"""A tiny in-process rate limiter for auth endpoints.

One gunicorn worker is used, so a dict is enough. It is deliberately simple:
each key keeps the timestamps of recent attempts.
"""

import time


class RateLimiter:
    def __init__(self):
        self._hits = {}

    def allow(self, key, limit, window_seconds):
        now = time.monotonic()
        recent = [stamp for stamp in self._hits.get(key, []) if now - stamp < window_seconds]
        if len(recent) >= limit:
            self._hits[key] = recent
            return False
        recent.append(now)
        self._hits[key] = recent
        return True

    def clear(self):
        self._hits.clear()
