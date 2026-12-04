"""Dependency checks used by /ready."""

import psycopg
import redis

from app.config import settings


def check_db() -> dict:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return {"ok": True}
    except Exception as exc:  # report, never crash the probe
        return {"ok": False, "error": type(exc).__name__}


def check_redis() -> dict:
    try:
        redis.Redis.from_url(settings.redis_url, socket_timeout=2).ping()
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
