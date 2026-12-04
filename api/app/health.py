"""Dependency checks used by /ready and /api/status. They go through the breakers, so while a dependency
is down they answer at once with its backoff state instead of waiting on the network."""

from app import db
from app.resilience import DB, REDIS


def check_db() -> dict:
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1")
        return {"ok": True}
    except Exception as exc:  # report, never crash the probe
        return {"ok": False, "error": DB.last_error or type(exc).__name__, **DB.state()}


def check_redis() -> dict:
    from app.ranking import queue as rq
    if rq.redis_call(lambda r: r.ping(), default=False):
        return {"ok": True}
    return {"ok": False, "error": REDIS.last_error or "unavailable", **REDIS.state()}

