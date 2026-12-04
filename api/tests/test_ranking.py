"""Phase 5: ranker service + fallback, rank freezing, crew suggestion, re-rank after ingest, cache."""

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.ingest import pipeline
from app.main import app
from app.ranking import client, queue as rq

SCHEMA = "test_ranking"
CONTRACT_FIELDS = {"rank", "dma_id", "dma_name", "priority", "confidence", "review_required", "pattern", "next_step",
                   "headline", "factors", "roles", "caveats", "conflicts", "frozen_at", "case_id", "suggested_crew"}
VERSION_FIELDS = {"model_version", "policy_version", "ranker_mode", "ranker_version", "computed_at", "data_as_of"}


def _model_ranker(items):
    out = client.rank_local(items)
    return {**out, "model_version": "ranker-test-1.0.0"}


@pytest.fixture()
def conn(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", SCHEMA)
    monkeypatch.setattr(settings, "ranker_recheck_seconds", 0)
    monkeypatch.setattr(client, "rank_remote", _model_ranker)   # ranker "up" unless a test says otherwise
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("database not reachable")
    c.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    c.commit()
    db.init_schema(c)
    pipeline.seed(c)
    rq.cache_clear()
    yield c
    rq.cache_clear()
    c.rollback()
    c.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    c.commit()
    c.close()


def _q(conn, *scen):
    for s in scen:
        pipeline.replay(s, conn)
    return rq.rerank(conn)[1]


def _item(q, dma):
    return next(i for i in q["items"] if i["dma_id"] == dma)


_real_remote = client.rank_remote


# ---------- ranking & contract ----------

def test_baseline_queue_contract_versions_and_order(conn):
    q = _q(conn)
    assert q["ranker_mode"] == "model" and q["banners"] == [] and q["degraded_dmas"] == []
    assert [i["rank"] for i in q["items"]] == list(range(1, 9))
    assert [i["dma_id"] for i in q["items"][:2]] == ["DMA-GUL-014", "DMA-MDP-007"]
    for i in q["items"]:
        assert CONTRACT_FIELDS | VERSION_FIELDS <= i.keys()
        assert i["data_as_of"] == "2025-12-01T16:14:00Z" and i["ranker_version"] == "ranker-test-1.0.0"
        assert abs(sum(i["contributions"].values()) - i["priority"]) < 2e-3      # factor breakdown adds up
        assert i["auto_dispatch"] is False
        if i["next_step"] != "monitor" and i["confidence"] < settings.confidence_review_threshold:
            assert i["review_required"]                                          # F8 holds in the queue
    prios = [i["priority"] for i in q["items"]]
    assert prios == sorted(prios, reverse=True)


def test_snapshot_persisted_and_cached(conn):
    q = _q(conn)
    row = conn.execute("SELECT count(*) AS n FROM queue_items WHERE snapshot_id=%s", (q["snapshot_id"],)).fetchone()
    assert row["n"] == 8
    cached = rq.cache_get()
    if cached is None:
        pytest.skip("redis not reachable")
    assert cached["snapshot_id"] == q["snapshot_id"]
    assert rq.get_queue()["served_from"] == "cache"
    rq.cache_clear()
    again = rq.get_queue()
    assert again["served_from"] == "db" and again["snapshot_id"] == q["snapshot_id"]


# ---------- fallback ----------

def test_fallback_when_ranker_unreachable(conn, monkeypatch):
    model = _q(conn)
    monkeypatch.setattr(client, "rank_remote", _real_remote)
    monkeypatch.setattr(settings, "ranker_url", "http://127.0.0.1:9")
    q = rq.rerank(conn)[1]
    assert q["ranker_mode"] == "fallback" and q["ranker_version"] == client.FALLBACK_VERSION and q["ranker_error"]
    assert any(b["code"] == "ranker_fallback" for b in q["banners"])
    assert all(i["review_required"] and "ranker_fallback" in i["review_reasons"] for i in q["items"])
    assert [i["dma_id"] for i in q["items"]] == [i["dma_id"] for i in model["items"]]   # same formula, same order


def test_fallback_on_timeout(conn, monkeypatch):
    def slow(*a, **k):
        raise httpx.ReadTimeout("slow")
    monkeypatch.setattr(client, "rank_remote", _real_remote)
    monkeypatch.setattr(httpx, "post", slow)
    q = rq.rerank(conn)[1]
    assert q["ranker_mode"] == "fallback" and "timeout after 500 ms" in q["ranker_error"]


def test_fallback_on_incomplete_ranker_answer(conn, monkeypatch):
    def partial(url, json, timeout):
        return httpx.Response(200, json={"model_version": "x", "items": [{"dma_id": json["items"][0]["dma_id"],
                                                                         "priority": 0.5}]},
                              request=httpx.Request("POST", url))
    monkeypatch.setattr(client, "rank_remote", _real_remote)
    monkeypatch.setattr(httpx, "post", partial)
    assert rq.rerank(conn)[1]["ranker_mode"] == "fallback"


def test_real_ranker_service_when_running(conn, monkeypatch):
    if not client.health()["ok"]:
        pytest.skip("ranker container not running")
    monkeypatch.setattr(client, "rank_remote", _real_remote)
    q = rq.rerank(conn)[1]
    assert q["ranker_mode"] == "model" and q["ranker_version"].startswith("ranker-weighted")
    assert q["items"][0]["dma_id"] == "DMA-GUL-014"


def test_queue_switches_back_when_ranker_returns(conn, monkeypatch):
    monkeypatch.setattr(client, "rank_remote", _real_remote)
    monkeypatch.setattr(settings, "ranker_url", "http://127.0.0.1:9")
    assert rq.rerank(conn)[1]["ranker_mode"] == "fallback"
    # ranker comes back: the next GET re-checks it and ranks the stored fusion run again
    monkeypatch.setattr(client, "rank_remote", _model_ranker)
    monkeypatch.setattr(client, "health", lambda: {"ok": True})
    monkeypatch.setattr(settings, "ranker_recheck_seconds", 0.001)
    monkeypatch.setattr(rq, "_last_check", 0.0)
    q = rq.get_queue()
    assert q["ranker_mode"] == "model" and q["served_from"] == "rerank" and not q["banners"]


# ---------- rank freezing ----------

def test_rank_freeze_in_scenario_c(conn):
    base = _q(conn)
    q = _q(conn, "C")
    gul, mdp, dhn = _item(q, "DMA-GUL-014"), _item(q, "DMA-MDP-007"), _item(q, "DMA-DHN-003")
    for it, frozen_at in ((gul, "2025-12-01T14:32:00Z"), (mdp, "2025-12-01T10:05:00Z")):
        assert it["rank_frozen"] and it["frozen_at"] == frozen_at
        assert it["priority"] == _item(base, it["dma_id"])["priority"]              # kept from live-data ranking
        assert it["frozen_from"]["snapshot_id"] == base["snapshot_id"]
        assert it["confidence"] <= 0.5 and it["review_required"]
        assert any("Rank frozen" in c for c in it["caveats"])
    assert not dhn["rank_frozen"] and dhn["frozen_at"] is None
    stale = next(b for b in q["banners"] if b["code"] == "stale_data")
    assert set(stale["dmas"]) == {"DMA-GUL-014", "DMA-MDP-007"} == set(q["degraded_dmas"])
    # stays frozen on the next re-rank too (looks back past the degraded snapshot)
    again = rq.rerank(conn)[1]
    assert _item(again, "DMA-GUL-014")["priority"] == _item(base, "DMA-GUL-014")["priority"]


def test_freeze_without_earlier_live_ranking_shows_live_value(conn):
    q = _q(conn, "C")   # no baseline snapshot was taken first
    gul = _item(q, "DMA-GUL-014")
    assert gul["degraded"] and not gul["rank_frozen"] and gul["priority"] == gul["priority_live"]
    assert any("no earlier ranking" in c for c in gul["caveats"])


# ---------- crews ----------

def test_crew_suggestion_respects_skill_shift_and_capacity(conn):
    q = _q(conn)
    gul, mdp = q["items"][0], q["items"][1]
    assert gul["suggested_crew"] == "CREW-N1" and gul["crew_suggestion"]["slot"] == "1/2"
    assert mdp["suggested_crew"] == "CREW-N1" and mdp["crew_suggestion"]["slot"] == "2/2"
    assert all(i["crew_suggestion"]["needs_human_confirmation"] for i in (gul, mdp))
    assert all(i["suggested_crew"] is None for i in q["items"][2:])   # only CREW-N1 is free, and it is full
    n1 = next(c for c in q["crews"] if c["crew_id"] == "CREW-N1")
    assert n1["suggested_jobs"] == ["DMA-GUL-014", "DMA-MDP-007"]
    assert not any(c["available"] for c in q["crews"] if c["crew_id"] != "CREW-N1")


def test_crew_reasons_when_none_free(conn):
    q = _q(conn, "B")
    dhn = _item(q, "DMA-DHN-003")
    assert dhn["next_step"] == "verify_on_site" and dhn["review_required"]
    s = dhn["crew_suggestion"]
    if s["status"] == "suggested":
        assert s["crew_id"] == "CREW-N1" and "human review" in s["reason"]
    else:
        assert s["status"] == "no_crew_available" and "CREW-N1" in s["reason"]


def test_monitor_items_get_no_crew(conn):
    q = _q(conn)
    for i in q["items"]:
        if i["next_step"] == "monitor":
            assert i["suggested_crew"] is None and i["crew_suggestion"]["status"] == "not_needed"


# ---------- API: re-rank after ingest / replay / reset ----------

def test_api_replay_reranks_and_queue_serves_it(conn):
    api = TestClient(app)
    r = api.post("/api/replay/B").json()
    assert r["rerank_triggered"] and r["queue"]["data_as_of"] == "2025-12-01T18:00:00Z"
    q = api.get("/api/queue").json()
    assert q["snapshot_id"] == r["queue"]["snapshot_id"] and "mock" not in q
    assert _item(q, "DMA-DHN-003")["pattern"] == "report_driven"
    crews = api.get("/api/crews").json()
    assert {c["crew_id"] for c in crews["items"]} >= {"CREW-N1", "CREW-N2"}
    assert all(s["needs_human_confirmation"] for s in crews["suggestions"])


def test_api_reset_and_rejected_upload(conn):
    api = TestClient(app)
    r = api.post("/api/reset").json()
    assert r["rerank_triggered"] and r["queue"]["top"][0]["dma_id"] == "DMA-GUL-014"
    bad = (settings.data_pack_dir + "/samples/invalid_ingest.csv")
    with open(bad, "rb") as fh:
        up = api.post("/api/ingest/dma_metrics", files={"file": ("invalid_ingest.csv", fh, "text/csv")}).json()
    assert up["accepted"] == 0 and up["rerank_triggered"] is False


def test_api_rerank_endpoint(conn):
    _q(conn)
    r = TestClient(app).post("/api/queue/rerank").json()
    assert r["ranker_mode"] == "model" and r["top"][0]["dma_id"] == "DMA-GUL-014"


def test_ready_reports_ranker_as_non_critical(monkeypatch):
    monkeypatch.setattr(client, "health", lambda: {"ok": False, "error": "ConnectError"})
    r = TestClient(app).get("/ready")
    body = r.json() if r.status_code == 200 else r.json()["detail"]
    assert body["checks"]["ranker"] == {"ok": False, "error": "ConnectError", "critical": False, "mode": "fallback"}
    if body["checks"]["db"]["ok"] and body["checks"]["redis"]["ok"]:
        assert r.status_code == 200
