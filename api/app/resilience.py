"""Phase 10: fail fast while a dependency is down, and retry it with backoff.

When Postgres, Redis or the ranker is stopped, even resolving its hostname can take seconds, so every request
that touches it would hang. A `Breaker` remembers the failure and, while open, makes calls fail at once
without touching the network. A background thread retries the dependency after 1 s, then 2 s, 4 s … (capped at
`breaker_max_backoff_s`); the first success closes the breaker. Requests never wait on a retry. State is per
process and is shown in `/ready` and `/api/status`.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, datetime

from app.config import settings

log = logging.getLogger("resilience")


class Breaker:
    def __init__(self, name: str, probe=None):
        self.name = name
        self.probe = probe          # () -> None, raises if still down; run only by the background retry thread
        self._lock = threading.Lock()
        self._prober: threading.Thread | None = None
        self.reset()

    def reset(self) -> None:
        self.failures = 0
        self.retry_at = 0.0
        self.down_since: str | None = None
        self.last_error: str | None = None

    @property
    def is_open(self) -> bool:
        return self.failures > 0

    def allow(self) -> bool:
        """True if a call may go to the network now. Without a probe, one call is let through after each wait."""
        with self._lock:
            if not self.failures:
                return True
            if self.probe is None and time.monotonic() >= self.retry_at:
                self.retry_at = time.monotonic() + self._wait()
                return True
            return False

    def _wait(self) -> float:
        return min(settings.breaker_base_backoff_s * 2 ** max(0, self.failures - 1), settings.breaker_max_backoff_s)

    def _retry_loop(self) -> None:
        while True:
            with self._lock:
                if not self.failures:
                    self._prober = None
                    return
                delay = max(0.0, self.retry_at - time.monotonic())
            time.sleep(delay)
            try:
                self.probe()
            except Exception as exc:  # noqa: BLE001
                self.fail(exc)
                continue
            self.ok()

    def ok(self) -> None:
        with self._lock:
            if self.failures:
                log.info(json.dumps({"event": "dependency_recovered", "dependency": self.name,
                                     "down_since": self.down_since, "failures": self.failures}))
            self.reset()

    def fail(self, exc: BaseException) -> None:
        with self._lock:
            self.failures += 1
            self.last_error = type(exc).__name__
            wait = self._wait()
            self.retry_at = time.monotonic() + wait
            if self.failures == 1:
                self.down_since = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            log.warning(json.dumps({"event": "dependency_down", "dependency": self.name, "error": self.last_error,
                                    "failures": self.failures, "retry_in_s": round(wait, 1)}))
            if self.probe is not None and (self._prober is None or not self._prober.is_alive()):
                self._prober = threading.Thread(target=self._retry_loop, name=f"retry-{self.name}", daemon=True)
                self._prober.start()

    def state(self) -> dict:
        if not self.failures:
            return {"open": False}
        return {"open": True, "down_since": self.down_since, "failures": self.failures, "last_error": self.last_error,
                "retry_in_s": round(max(0.0, self.retry_at - time.monotonic()), 1)}


def _probe_db() -> None:
    import psycopg
    with psycopg.connect(settings.database_url, connect_timeout=2) as conn:
        conn.execute("SELECT 1")


def _probe_redis() -> None:
    import redis
    redis.Redis.from_url(settings.redis_url, socket_timeout=1, socket_connect_timeout=1).ping()


def _probe_ranker() -> None:
    import httpx
    httpx.get(f"{settings.ranker_url}/health", timeout=2).raise_for_status()


DB = Breaker("db", _probe_db)
REDIS = Breaker("redis", _probe_redis)
RANKER = Breaker("ranker", _probe_ranker)
_monitor: threading.Thread | None = None


def _monitor_loop() -> None:
    while True:
        time.sleep(settings.health_probe_interval_s)
        for b in (DB, REDIS, RANKER):
            if b.is_open:
                continue  # its own retry thread is on it
            try:
                b.probe()
            except Exception as exc:  # noqa: BLE001
                b.fail(exc)


def start_monitor() -> None:
    """Probe DB and Redis in the background, so an outage is noticed (and the UI turns read-only) even when every
    request is served from cache, and no user request pays for the slow first failure."""
    global _monitor
    if _monitor is None and settings.health_probe_interval_s > 0:
        _monitor = threading.Thread(target=_monitor_loop, name="health-monitor", daemon=True)
        _monitor.start()


class DependencyDown(ConnectionError):
    """Raised instead of a network call while the breaker is open."""
