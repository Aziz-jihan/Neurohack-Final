"""Phase 1 ingest tests.

Unit tests (no DB) cover coercion/validation rules. Integration tests run the real
pipeline against Postgres in an isolated schema, so the demo data is never touched;
they are skipped when no database is reachable.
"""

import json
from pathlib import Path

import psycopg
import pytest

from app import db
from app.config import settings
from app.ingest import pipeline
from app.ingest.normalize import coerce_row, load_schema, redact_row, validate_row

DATA = Path(settings.data_pack_dir)
METRICS_SCHEMA = load_schema(str(DATA / "schemas" / "dma_metrics.schema.json"))
WO_SCHEMA = load_schema(str(DATA / "schemas" / "work_orders.schema.json"))


def _metric(**over):
    row = {"dma_id": "DMA-GUL-014", "ts": "2025-12-02T00:00:00Z", "metered_consumption_kl": "707.0",
           "night_flow_kl_h": "18.9", "inflow_kl": "745.0", "data_quality_flags": "ok", "ground_truth_tag": ""}
    row.update(over)
    return row


def _check(raw, schema=METRICS_SCHEMA):
    row, errs = coerce_row(raw, schema)
    return row, errs + validate_row(row, schema)


# ---------- unit: normalization ----------

def test_valid_metric_row_is_typed():
    row, reasons = _check(_metric())
    assert reasons == []
    assert row["metered_consumption_kl"] == 707.0 and row["data_quality_flags"] == ["ok"]
    assert row["ground_truth_tag"] is None


def test_bad_timestamp_rejected():
    _, reasons = _check(_metric(ts="not-a-timestamp"))
    assert any("ts: invalid timestamp" in r for r in reasons)


def test_timestamp_normalized_to_utc():
    row, reasons = _check(_metric(ts="2025-12-02T06:00:00+06:00"))
    assert reasons == [] and row["ts"] == "2025-12-02T00:00:00Z"


def test_multi_flag_token_split():
    row, reasons = _check(_metric(data_quality_flags="stale|estimated"))
    assert reasons == [] and row["data_quality_flags"] == ["stale", "estimated"]


def test_unknown_flag_rejected():
    _, reasons = _check(_metric(data_quality_flags="unknown_flag"))
    assert any("data_quality_flags" in r and "not an allowed value" in r for r in reasons)


def test_negative_and_non_numeric_rejected():
    assert any("minimum" in r for r in _check(_metric(metered_consumption_kl="-50.0"))[1])
    assert any("invalid number" in r for r in _check(_metric(metered_consumption_kl="abc"))[1])


def test_missing_dma_is_required_error():
    _, reasons = _check(_metric(dma_id=""))
    assert "dma_id: required field missing" in reasons


def test_literal_null_string_becomes_none():
    raw = {"wo_id": "WO-1", "dma_id": "DMA-GUL-014", "opened_at": "2025-11-29T14:00:00Z", "type": "meter_audit",
           "status": "open", "priority_hint": "low", "sla_hours_remaining": "120", "assignee_role": "null"}
    row, reasons = _check(raw, WO_SCHEMA)
    assert reasons == [] and row["assignee_role"] is None


def test_billing_batch_row_is_valid():
    """A billing_batch row is a data artifact, not invalid data: it must be accepted."""
    row, reasons = _check(_metric(metered_consumption_kl="520.8", inflow_kl="391.5",
                                  data_quality_flags="billing_batch", ground_truth_tag="billing_batch_artifact"))
    assert reasons == [] and row["data_quality_flags"] == ["billing_batch"]


def test_redaction_masks_phone_in_free_text_only():
    out = redact_row({"text": "call me 01712-345678 or a@b.com", "ts": "2025-12-02T00:00:00Z"})
    assert "[phone]" in out["text"] and "[email]" in out["text"]
    assert out["ts"] == "2025-12-02T00:00:00Z"


# ---------- integration: real pipeline in an isolated schema ----------

@pytest.fixture()
def conn(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", "test_ingest")
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("database not reachable")
    c.execute('DROP SCHEMA IF EXISTS "test_ingest" CASCADE')
    c.commit()
    db.init_schema(c)
    yield c
    c.rollback()
    c.execute('DROP SCHEMA IF EXISTS "test_ingest" CASCADE')
    c.commit()
    c.close()


def _count(conn, table, where="TRUE", args=()):
    return conn.execute(f"SELECT count(*) AS n FROM {table} WHERE {where}", args).fetchone()["n"]


def test_seed_loads_every_source_without_rejections(conn):
    results = pipeline.seed(conn, with_history=False)
    assert all(r.rejected == 0 for r in results), [(r.source, r.rejections) for r in results]
    assert _count(conn, "dma") == 8
    assert _count(conn, "dma", "geometry IS NOT NULL") == 2
    assert _count(conn, "dma_metrics") == 17
    assert _count(conn, "landmarks") == 8 and _count(conn, "crews") == 5
    # "null" in work_orders.assignee_role became a real NULL
    assert _count(conn, "work_orders", "assignee_role IS NULL") == 2
    assert _count(conn, "work_orders", "assignee_role = 'null'") == 0


def test_apparent_loss_and_labels_split(conn):
    pipeline.seed(conn, with_history=False)
    row = conn.execute("SELECT * FROM dma_metrics WHERE dma_id='DMA-DHN-003' AND ts='2025-11-30T00:00:00Z'").fetchone()
    assert row["apparent_loss_kl"] == pytest.approx(391.5 - 520.8)  # billing artifact: negative
    assert row["quality_flags"] == ["billing_batch"]
    assert "ground_truth_tag" not in row  # labels live only in validation_labels
    assert _count(conn, "validation_labels") == 5


def test_seed_is_idempotent(conn):
    pipeline.seed(conn, with_history=False)
    pipeline.seed(conn, with_history=False)
    assert _count(conn, "dma_metrics") == 17 and _count(conn, "citizen_reports") == 5


def test_invalid_ingest_every_row_rejected_and_logged(conn):
    pipeline.seed(conn, with_history=False)
    res = pipeline.ingest_path("dma_metrics", DATA / "samples" / "invalid_ingest.csv", "invalid_demo", conn)
    assert res.accepted == 0 and res.rejected == 6
    reasons = " | ".join(r["reason"] for r in res.rejections)
    for expected in ["minimum", "invalid timestamp", "unknown DMA 'DMA-XXX-999'", "unknown_flag",
                     "invalid number", "dma_id: required field missing"]:
        assert expected in reasons
    assert all("required field missing" not in r["reason"] for r in res.rejections[:5])  # one reason per bad value
    assert _count(conn, "ingest_rejections", "run_id=%s", (res.run_id,)) == 6
    # nothing from the bad file reached the metrics table
    assert _count(conn, "dma_metrics", "ts='2025-12-02T00:00:00Z'") == 0


def test_mixed_file_keeps_good_rows(conn):
    pipeline.seed(conn, with_history=False)
    data = (DATA / "samples" / "invalid_ingest.csv").read_text().rstrip("\n") + \
        "\nDMA-UTT-011,2025-12-02T00:00:00Z,399.0,11.1,406.0,ok,\n"
    res = pipeline.ingest_bytes("dma_metrics", data.encode(), "mixed.csv", "upload", conn)
    assert res.accepted == 1 and res.rejected == 6


def test_unreadable_file_is_rejected_not_crashed(conn):
    pipeline.seed(conn, with_history=False)
    res = pipeline.ingest_bytes("pressure_feed_status", b"{not json", "broken.json", "upload", conn)
    assert res.accepted == 0 and res.rejected == 1 and "invalid JSON" in res.rejections[0]["reason"]


def test_scenario_b_reports_and_overlay(conn):
    pipeline.seed(conn, with_history=False)
    results = pipeline.replay("B", conn)
    assert all(r.rejected == 0 for r in results)
    assert _count(conn, "citizen_reports", "origin='scenario_B'") == 10
    assert _count(conn, "dma_metrics", "origin='scenario_B'") == 1


def test_scenario_c_keeps_last_known_values(conn):
    pipeline.seed(conn, with_history=False)
    before = conn.execute("SELECT * FROM dma_metrics WHERE dma_id='DMA-GUL-014' ORDER BY ts").fetchall()
    res = pipeline.replay("C", conn)[0]
    assert res.rejected == 0 and res.accepted == 5  # 3 sensors + 2 overlays
    after = conn.execute("SELECT * FROM dma_metrics WHERE dma_id='DMA-GUL-014' ORDER BY ts").fetchall()
    assert [(r["ts"], r["night_flow_kl_h"]) for r in before] == [(r["ts"], r["night_flow_kl_h"]) for r in after]
    st = {r["dma_id"]: r["feed_status"] for r in conn.execute("SELECT * FROM sensor_status").fetchall()}
    assert st == {"DMA-GUL-014": "stale", "DMA-MDP-007": "offline", "DMA-DHN-003": "live"}
    ov = conn.execute("SELECT flags FROM dma_quality_overlay WHERE dma_id='DMA-GUL-014'").fetchone()
    assert ov["flags"] == ["stale", "estimated"]
    g = conn.execute("SELECT value FROM feed_state WHERE key='global_ingest_status'").fetchone()
    assert g["value"]["status"] == "degraded"


def test_scenario_e_merges_work_order_preserving_owner(conn):
    pipeline.seed(conn, with_history=False)
    pipeline.replay("E", conn)
    wo = conn.execute("SELECT * FROM work_orders WHERE wo_id='WO-8831'").fetchone()
    assert wo["status"] == "closed" and wo["resolution_code"] == "leak_repaired"
    assert wo["assignee_role"] == "crew_lead_night"  # owner preserved
    hist = conn.execute("SELECT changes FROM work_order_history WHERE wo_id='WO-8831'").fetchone()
    assert hist["changes"]["status"] == {"from": "open", "to": "closed"}
    # replaying again changes nothing and writes no new history
    pipeline.replay("E", conn)
    assert _count(conn, "work_order_history") == 1


def test_all_scenarios_replay_cleanly(conn):
    pipeline.seed(conn, with_history=False)
    for s in "ABCDE":
        assert all(r.rejected == 0 for r in pipeline.replay(s, conn)), s


def test_reset_restores_baseline(conn):
    pipeline.seed(conn, with_history=False)
    pipeline.replay("E", conn)
    pipeline.reset(conn, with_history=False)
    assert conn.execute("SELECT status FROM work_orders WHERE wo_id='WO-8831'").fetchone()["status"] == "open"
    assert _count(conn, "dma_metrics", "origin <> 'original'") == 0


def test_production_code_never_reads_ground_truth():
    """ground_truth_tag is validation-only. Only the ingest writer may mention it."""
    app_dir = Path(__file__).resolve().parents[1] / "app"
    allowed = {"ingest/writers.py", "history/validation_set.py", "validation/evaluate.py"}  # validation-only
    offenders = [str(p.relative_to(app_dir)) for p in app_dir.rglob("*.py")
                 if "ground_truth" in p.read_text(encoding="utf-8") and str(p.relative_to(app_dir)) not in allowed]
    assert offenders == []
