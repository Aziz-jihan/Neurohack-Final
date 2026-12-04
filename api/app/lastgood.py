"""Phase 10: the last good answer of a read endpoint, kept in Redis and in this process's memory.

While Postgres is down the API turns read-only: reads that have a last good copy serve it (marked
`served_from: "cache"` or `"memory"`, with `read_only: true`), and writes answer 503 `database_unavailable`.
"""

from __future__ import annotations

import json

import psycopg

from app.config import settings
from app.ranking import queue as rq

_MEM: dict[str, dict] = {}
TTL_S = 24 * 3600


def _key(name: str) -> str:
    return f"nh:last:{settings.db_schema}:{name}"


def put(name: str, body: dict) -> None:
    _MEM[_key(name)] = body
    rq.redis_call(lambda r: r.set(_key(name), json.dumps(body, default=str), ex=TTL_S))


def get(name: str) -> tuple[dict, str] | None:
    raw = rq.redis_call(lambda r: r.get(_key(name)))
    if raw:
        return json.loads(raw), "cache"
    if _key(name) in _MEM:
        return _MEM[_key(name)], "memory"
    return None


def read(name: str, fn):
    """Run fn() against the DB; remember its answer. If the DB is down, serve the last good answer or re-raise."""
    try:
        body = fn()
    except psycopg.OperationalError:
        last = get(name)
        if last is None:
            raise
        body, where = last
        return {**body, "served_from": where, "read_only": True} if isinstance(body, dict) else body
    put(name, body)
    return body


def clear() -> None:
    """Forget every last good copy for the current schema (tests, reset)."""
    _MEM.clear()
    rq.redis_call(lambda r: [r.delete(k) for k in r.scan_iter(_key("*"))])
