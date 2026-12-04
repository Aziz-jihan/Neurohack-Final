"""Phase 7: real DMA detail, status, explain stub, one error format, degraded serving."""

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.ingest import pipeline
from app.main import app
from app.ranking import client, queue as rq
from app.views import dma as dma_view
from app.views import status as status_view

SCHEMA = "test_api"
api = TestClient(app, raise_server_exceptions=False)
DETAIL_FIELDS = {"rank", "dma_id", "dma_name", "priority", "confidence", "review_required", "pattern", "next_step",
                 "headline", "factors", "roles", "caveats", "conflicts", "alternatives", "human_decides", "series",
                 "reports", "critical_sites", "sensors", "geometry", "frozen_at", "case_id", "suggested_crew",
                 "policy_version", "model_version", "data_as_of", "ranker_mode", "work_orders", "case"}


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
    rq.rerank(c)
    yield c
    rq.cache_clear()
    c.rollback()
    c.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    c.commit()
    c.close()


def _redis_ok():
    return rq.cache_get() is not None


# ---------- DMA detail ----------

def test_detail_matches_queue_and_contract(conn):
    d = api.get("/api/dma/DMA-GUL-014").json()
    assert DETAIL_FIELDS <= d.keys() and "mock" not in d
    item = next(i for i in rq.get_queue()["items"] if i["dma_id"] == "DMA-GUL-014")
    assert (d["rank"], d["priority"], d["confidence"]) == (item["rank"], item["priority"], item["confidence"])
    for r in ("temporal", "hydraulic", "reports", "impact"):
        assert d["roles"][r]["evidence"] and d["roles"][r]["score"] is not None
    assert d["roles"]["temporal"]["evidence"]["night_flow_uplift_pct"] == pytest.approx(18.6, abs=0.1)
    assert d["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert {w["wo_id"] for w in d["work_orders"]} == {"WO-8831"}
    assert [s["site_id"] for s in d["critical_sites"]] == ["SITE-001", "SITE-002"]


def test_detail_series_baseline_and_generated_labels(conn):
    s = api.get("/api/dma/DMA-GUL-014").json()["series"]
    origins = {p["origin"] for p in s["night_flow"]}
    assert origins == {"generated", "original"} and len(s["night_flow"]) == len(s["daily"])
    ts = [p["t"] for p in s["night_flow"]]
    assert ts == sorted(ts) and ts[-1] == "2025-12-01T00:00:00Z"
    b = s["baseline"]
    assert b["low"] < b["median"] < b["high"] and b["days"] == settings.baseline_days
    assert b["median"] == pytest.approx(api.get("/api/dma/DMA-GUL-014").json()["roles"]["temporal"]["evidence"]
                                        ["baseline_night_flow_kl_h"], abs=0.01)   # same baseline R1 used


def test_detail_report_clusters_and_pii_redaction(conn):
    conn.execute("""INSERT INTO citizen_reports (report_id, ts, channel, text, lang_label, landmark, dma_id_hint, origin)
                    VALUES ('RPT-T1', '2025-12-01T16:10:00Z', 'app', 'Pipe burst near Beribadh, call 01712345678',
                            'en', 'Beribadh', 'DMA-GUL-014', 'upload')""")
    conn.commit()
    rq.rerank(conn)
    d = api.get("/api/dma/DMA-GUL-014").json()
    texts = [r["text"] for r in d["reports"]["items"]] + [c["sample_text"] for c in d["reports"]["clusters"]]
    assert not any("01712345678" in t for t in texts) and any("[phone]" in t for t in texts)
    cl = d["reports"]["clusters"]
    assert all(c["in_window"] for c in cl) and sum(c["size"] for c in cl) == 4
    assert cl[0]["first_at"] <= cl[0]["last_at"]


def test_detail_scenario_c_shows_original_timestamps(conn):
    pipeline.replay("C", conn)
    rq.rerank(conn)
    d = api.get("/api/dma/DMA-MDP-007").json()
    assert d["sensors"][0]["status"] == "offline" and d["sensors"][0]["last_live_at"] == "2025-12-01T10:05:00Z"
    assert d["frozen_at"] == "2025-12-01T10:05:00Z" and d["rank_frozen"] and d["review_required"]
    assert d["last_known_pressure"]["at"] < "2025-12-01T18:00:00Z"


def test_detail_includes_open_case_with_audit(conn):
    from app.cases import workflow as wf
    wf.seed_demo_case(conn)
    rq.rerank_from_db(conn)
    d = api.get("/api/dma/DMA-GUL-014").json()
    assert d["case"]["case_id"] == d["case_id"] == "CASE-0001" and len(d["case"]["audit"]) == 3


def test_detail_cached_and_served_with_db_down(conn, monkeypatch):
    first = api.get("/api/dma/DMA-GUL-014").json()
    if not _redis_ok():
        pytest.skip("redis not reachable")
    assert first["served_from"] == "db"

    def down(*a, **k):
        raise psycopg.OperationalError("db down")
    monkeypatch.setattr(db, "connect", down)
    again = api.get("/api/dma/DMA-GUL-014")
    assert again.status_code == 200 and again.json()["served_from"] == "cache"
    miss = api.get("/api/dma/DMA-MDP-007")                       # not cached: needs the DB
    assert miss.status_code == 503 and miss.json()["detail"]["error"] == "database_unavailable"
    st = api.get("/api/status")
    assert st.status_code == 200 and st.json()["status"] == "degraded"
    assert any("database unavailable" in p for p in st.json()["problems"])


def test_explain_en_traceable(conn):
    e = api.get("/api/dma/DMA-GUL-014/explain?lang=en").json()
    assert e["generator"].startswith("template-") and e["lang"] == "en"
    assert e["text"].startswith("Suspected physical loss")
    detail = api.get("/api/dma/DMA-GUL-014").json()
    for s in e["sentences"]:  # every sentence names fields that exist in the detail payload
        assert s["fields"]
        for f in s["fields"]:
            node = detail
            for k in f.split("."):
                assert k in node, f
                node = node[k]
    assert "Dhaka time, UTC+6" in e["text"] and "22:14, 1 Dec 2025" in e["text"]


def test_explain_bangla_digits(conn):
    e = api.get("/api/dma/DMA-GUL-014/explain?lang=bn").json()
    assert e["lang"] == e["requested_lang"] == "bn"
    assert "ঢাকার সময়" in e["text"] and "২২:১৪" in e["text"]
    assert "১৯%" in e["text"] and "19%" not in e["text"] and "৪২,০০০" in e["text"] and "উচ্চ" in e["text"]
    assert [s["id"] for s in e["sentences"]] == [s["id"] for s in api.get(
        "/api/dma/DMA-GUL-014/explain?lang=en").json()["sentences"]]


def test_explain_quiet_dma(conn):
    q = api.get("/api/queue").json()["items"]
    calm = next(i for i in q if i["next_step"] == "monitor")
    e = api.get(f"/api/dma/{calm['dma_id']}/explain").json()
    ids = [s["id"] for s in e["sentences"]]
    assert "impact" not in ids and "work_order" not in ids and ids[-1] == "data_time"


# ---------- status ----------

def test_status_baseline(conn):
    s = api.get("/api/status").json()
    assert s["status"] == "ok" and s["ranker_mode"] == "model" and s["data_as_of"] == "2025-12-01T16:14:00Z"
    assert all(r["status"] == "ok" for r in s["roles"].values())
    assert {x["source"] for x in s["sources"]} >= {"dma_metrics", "citizen_reports", "work_orders", "crews"}
    metrics = next(x for x in s["sources"] if x["source"] == "dma_metrics")
    assert metrics["newest_data_at"] == "2025-12-01T00:00:00Z" and metrics["rejected_last_24h"] == 0
    assert s["policy_version"] == settings.policy_version and s["api_version"] == settings.api_version


def test_status_scenario_c_degraded(conn):
    pipeline.replay("C", conn)
    rq.rerank(conn)
    s = api.get("/api/status").json()
    assert s["status"] == "degraded" and set(s["degraded_dmas"]) == {"DMA-GUL-014", "DMA-MDP-007"}
    assert s["roles"]["hydraulic"]["status"] == "degraded" and "2 DMA" in s["roles"]["hydraulic"]["note"]
    pressure = {f["dma_id"]: f for f in s["feeds"] if f["feed"] == "pressure"}
    assert pressure["DMA-GUL-014"]["status"] == "stale" and pressure["DMA-GUL-014"]["last_live_at"] == "2025-12-01T14:32:00Z"
    assert pressure["DMA-MDP-007"]["status"] == "offline" and pressure["DMA-DHN-003"]["status"] == "live"


def test_status_role_down_and_rejections(conn, monkeypatch):
    monkeypatch.setattr(settings, "disabled_roles", "hydraulic")
    pipeline.ingest_path("dma_metrics", pipeline.data_pack() / "samples/invalid_ingest.csv", "invalid_demo", conn)
    rq.rerank(conn)
    s = api.get("/api/status").json()
    assert s["roles"]["hydraulic"]["status"] == "unavailable" and s["roles"]["hydraulic"]["raw_status"] == "disabled"
    assert next(x for x in s["sources"] if x["source"] == "dma_metrics")["rejected_last_24h"] == 6
    assert any(b["code"] == "role_unavailable" for b in s["banners"])


# ---------- one error format ----------

@pytest.mark.parametrize("method,path,status,code", [
    ("get", "/api/nothing", 404, "not_found"),
    ("delete", "/api/queue", 405, "method_not_allowed"),
    ("get", "/api/dma/x", 422, "validation_error"),
    ("get", "/api/dma/DMA-GUL-014/explain?lang=fr", 422, "validation_error"),
    ("get", "/api/rejections?limit=0", 422, "validation_error"),
    ("post", "/api/replay/Z", 404, "unknown_scenario"),
])
def test_error_format(conn, method, path, status, code):
    r = getattr(api, method)(path)
    assert r.status_code == status
    d = r.json()["detail"]
    assert d["error"] == code and isinstance(d["message"], str) and d["message"]


def test_unknown_dma_and_validation_fields(conn):
    r = api.get("/api/dma/DMA-NOPE-000")
    assert r.status_code == 404 and r.json()["detail"]["error"] == "not_found"
    v = api.post("/api/cases", json={"owner": "x"}).json()["detail"]
    assert v["error"] == "validation_error" and v["fields"][0]["loc"] == ["body", "dma_id"]


def test_unexpected_error_is_500_in_same_shape(conn, monkeypatch):
    def boom():
        raise RuntimeError("secret internals")
    monkeypatch.setattr(status_view, "build", boom)
    r = api.get("/api/status")
    assert r.status_code == 500
    d = r.json()["detail"]
    assert d["error"] == "internal_error" and "secret internals" not in d["message"]


def test_no_mock_endpoints_left(conn):
    for path in ("/api/queue", "/api/status", "/api/dma/DMA-GUL-014", "/api/cases", "/api/crews"):
        assert "mock" not in api.get(path).json(), path
    assert dma_view.TIGHT == 2.0


# ---------- Map layer (Phase 8) ----------

def test_map_layer(conn):
    m = api.get("/api/map").json()
    assert len(m["dmas"]) == 8 and m["served_from"] == "db"
    gul = next(d for d in m["dmas"] if d["dma_id"] == "DMA-GUL-014")
    assert gul["geometry"]["type"] == "Polygon" and abs(gul["centroid_lat"] - 23.7563) < 1e-6
    assert any(d["geometry"] is None for d in m["dmas"])  # only 2 DMAs have surveyed boundaries
    assert {s["type"] for s in m["critical_sites"]} >= {"clinic", "school"}
