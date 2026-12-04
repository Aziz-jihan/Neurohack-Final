"""Phase 10: fail fast while a dependency is down, retry it in the background, stay read-only without the DB."""

import time

import psycopg
import pytest
import redis
from fastapi.testclient import TestClient

from app import db, lastgood, resilience
from app.config import settings
from app.ingest import pipeline
from app.main import app
from app.ranking import client, queue as rq

SCHEMA = "test_resilience"
api = TestClient(app, raise_server_exceptions=False)
DEAD_DB = "postgresql://nobody:nothing@127.0.0.1:1/none"


def _model_ranker(items):
    return {**client.rank_local(items), "model_version": "ranker-test-1.0.0"}


@pytest.fixture()
def conn(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", SCHEMA)
    monkeypatch.setattr(settings, "ranker_recheck_seconds", 0)
    monkeypatch.setattr(client, "rank_remote", _model_ranker)
    monkeypatch.setattr(client, "health", lambda: {"ok": True, "model_version": "ranker-test-1.0.0"})
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("database not reachable")
    c.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    c.commit()
    db.init_schema(c)
    pipeline.seed(c)
    rq.cache_clear()
    lastgood.clear()
    rq.rerank(c)
    yield c
    rq.cache_clear()
    lastgood.clear()
    c.rollback()
    c.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    c.commit()
    c.close()


def _db_down(monkeypatch):
    monkeypatch.setattr(settings, "database_url", DEAD_DB)
    monkeypatch.setattr(settings, "breaker_base_backoff_s", 60.0)  # stay open for the whole test
    monkeypatch.setattr(resilience.DB, "probe", None)              # and no background retry thread


# ---------- the breaker itself ----------

def test_breaker_backoff_doubles_and_closes_on_success(monkeypatch):
    monkeypatch.setattr(settings, "breaker_base_backoff_s", 1.0)
    monkeypatch.setattr(settings, "breaker_max_backoff_s", 4.0)
    b = resilience.Breaker("t")
    assert b.allow() and not b.is_open
    waits = []
    for _ in range(4):
        b.fail(ConnectionError("x"))
        waits.append(round(b.retry_at - time.monotonic()))
    assert waits == [1, 2, 4, 4] and b.state()["failures"] == 4 and b.state()["last_error"] == "ConnectionError"
    assert not b.allow()                       # open: no network call until the wait is over
    b.ok()
    assert b.allow() and b.state() == {"open": False}


def test_background_retry_closes_breaker(monkeypatch):
    monkeypatch.setattr(settings, "breaker_base_backoff_s", 0.05)
    calls = []

    def probe():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("still down")
    b = resilience.Breaker("t", probe)
    b.fail(ConnectionError("down"))
    assert not b.allow()                       # with a probe, requests never do the retry themselves
    for _ in range(100):
        if not b.is_open:
            break
        time.sleep(0.02)
    assert not b.is_open and len(calls) == 3


# ---------- DB down: fast, read-only ----------

def test_db_down_fails_fast_after_first_failure(conn, monkeypatch):
    _db_down(monkeypatch)
    with pytest.raises(psycopg.OperationalError):
        db.connect()
    assert resilience.DB.is_open
    t0 = time.perf_counter()
    for _ in range(20):
        with pytest.raises(psycopg.OperationalError):
            db.connect()
    assert time.perf_counter() - t0 < 0.1


def test_db_down_is_read_only(conn, monkeypatch):
    for path in ("/api/cases", "/api/map", "/api/status", "/api/dma/DMA-GUL-014", "/api/cases/CASE-0001"):
        api.get(path)                          # remember the last good answers (CASE-0001 may not exist: fine)
    _db_down(monkeypatch)
    with pytest.raises(psycopg.OperationalError):
        db.connect()
    q = api.get("/api/queue").json()
    assert q["served_from"] == "cache" and q["read_only"] is True
    assert api.get("/api/dma/DMA-GUL-014").json()["served_from"] == "cache"
    cases = api.get("/api/cases").json()
    assert cases["read_only"] is True and cases["served_from"] in ("cache", "memory")
    m = api.get("/api/map").json()
    assert m["read_only"] is True and len(m["dmas"]) == 8
    st = api.get("/api/status").json()
    assert st["read_only"] is True and st["status"] == "degraded" and st["roles"]          # last saved roles
    assert st["dependencies"]["db"]["open"] is True
    w = api.post("/api/cases", json={"dma_id": "DMA-DHN-003", "owner": "coordinator_night"})
    assert w.status_code == 503 and w.json()["detail"]["read_only"] is True and int(w.headers["Retry-After"]) >= 1
    r = api.get("/ready")
    assert r.status_code == 503 and r.json()["detail"]["checks"]["db"]["ok"] is False


def test_db_back_leaves_read_only(conn, monkeypatch):
    _db_down(monkeypatch)
    with pytest.raises(psycopg.OperationalError):
        db.connect()
    assert api.get("/api/queue").json()["read_only"] is True
    monkeypatch.undo()                         # DB reachable again
    monkeypatch.setattr(settings, "db_schema", SCHEMA)
    monkeypatch.setattr(client, "rank_remote", _model_ranker)
    monkeypatch.setattr(client, "health", lambda: {"ok": True})
    resilience._probe_db()                     # what the background retry does ...
    resilience.DB.ok()                         # ... and what it records on success
    assert api.get("/api/queue").json()["read_only"] is False


# ---------- Redis down: the database serves ----------

def test_redis_down_serves_from_db_fast(conn, monkeypatch):
    monkeypatch.setattr(rq, "_REDIS_CLIENT", redis.Redis(host="127.0.0.1", port=1, socket_timeout=0.2,
                                                         socket_connect_timeout=0.2))
    monkeypatch.setattr(settings, "breaker_base_backoff_s", 60.0)
    monkeypatch.setattr(resilience.REDIS, "probe", None)   # no background retry in this test
    q = api.get("/api/queue").json()
    assert q["served_from"] == "db" and q["read_only"] is False and resilience.REDIS.is_open
    t0 = time.perf_counter()
    for _ in range(10):
        assert api.get("/api/queue").status_code == 200
    assert time.perf_counter() - t0 < 2
    assert api.get("/api/dma/DMA-GUL-014").json()["served_from"] == "db"
    st = api.get("/api/status").json()
    assert any("redis unavailable" in p for p in st["problems"]) and st["read_only"] is False


# ---------- ranker down: fallback without waiting ----------

def test_ranker_breaker_skips_the_network(monkeypatch):
    monkeypatch.setattr(settings, "breaker_base_backoff_s", 60.0)
    monkeypatch.setattr(resilience.RANKER, "probe", None)
    resilience.RANKER.fail(ConnectionError("ranker gone"))
    monkeypatch.setattr(client.httpx, "post", lambda *a, **k: pytest.fail("network call while the breaker is open"))
    monkeypatch.setattr(client.httpx, "get", lambda *a, **k: pytest.fail("network call while the breaker is open"))
    with pytest.raises(client.RankerUnavailable):
        client.rank_remote([{"dma_id": "D", "factors": {}}])
    h = client.health()
    assert h["ok"] is False and h["open"] is True


# ---------- Phase 11: metrics ----------

def test_metrics_expose_state_and_route_templates(conn):
    api.get("/api/dma/DMA-GUL-014")
    api.get("/api/dma/DMA-MDP-007")
    text = api.get("/metrics/").text
    assert 'dependency_up{dependency="db"} 1.0' in text and "api_read_only 0.0" in text
    assert "queue_items 8.0" in text and 'dma_priority{dma_id="DMA-GUL-014"}' in text
    assert 'route="/api/dma/{dma_id}"' in text and "DMA-MDP-007\",status" not in text   # templates, not raw paths
    assert "/metrics" not in "".join(l for l in text.splitlines() if l.startswith("http_requests_total"))


def test_metrics_show_read_only(conn, monkeypatch):
    _db_down(monkeypatch)
    with pytest.raises(psycopg.OperationalError):
        db.connect()
    text = api.get("/metrics/").text
    assert 'dependency_up{dependency="db"} 0.0' in text and "api_read_only 1.0" in text
