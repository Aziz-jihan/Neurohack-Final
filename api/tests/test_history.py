"""Phase 2: baseline history extension and the validation-only injected dataset."""

import statistics
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from app import db
from app.config import settings
from app.history import validation_set
from app.history.generator import Anchor, generate_history, generate_rows
from app.ingest import pipeline

ANCHOR = Anchor("DMA-GUL-014", datetime(2025, 11, 28, tzinfo=timezone.utc), 700.0, 735.0, 18.2)


# ---------- unit ----------

def test_rows_cover_window_before_anchor():
    rows = generate_rows(ANCHOR, 35)
    assert len(rows) == 35
    assert rows[0]["ts"] == ANCHOR.ts - timedelta(days=35)
    assert rows[-1]["ts"] == ANCHOR.ts - timedelta(days=1)
    assert len({r["ts"] for r in rows}) == 35


def test_deterministic_for_seed_and_differs_across_seeds():
    assert generate_rows(ANCHOR, 35) == generate_rows(ANCHOR, 35)
    assert generate_rows(ANCHOR, 35, seed=1) != generate_rows(ANCHOR, 35, seed=2)


def test_physical_invariants_hold():
    for r in generate_rows(ANCHOR, 35):
        assert r["apparent_loss_kl"] >= 0  # normal history never looks like a billing artifact
        assert r["night_flow_kl_h"] < r["inflow_kl"] / 24
        assert r["apparent_loss_kl"] == pytest.approx(r["inflow_kl"] - r["metered_consumption_kl"])


def test_level_tracks_anchor_and_is_normal():
    rows = generate_rows(ANCHOR, 35)
    nf = [r["night_flow_kl_h"] for r in rows]
    assert statistics.median(nf) == pytest.approx(18.2, rel=0.03)
    assert max(abs(x - 18.2) / 18.2 for x in nf) < 0.10  # no injected anomalies in the live baseline
    cons = statistics.median(r["metered_consumption_kl"] for r in rows)
    assert cons == pytest.approx(700, rel=0.03)


def test_validation_set_has_every_pattern_with_labels():
    data = validation_set.build()
    patterns = {i["pattern"] for i in data["manifest"]["injections"]}
    assert patterns == {"physical_leak_onset", "billing_batch_artifact", "heat_demand_surge",
                        "stale_data", "report_flood_no_loss", "ok"}
    tags = {r["ground_truth_tag"] for r in data["metrics"]}
    assert {"physical_leak_onset", "billing_batch_artifact", "heat_demand_surge", "stale_data"} <= tags
    assert all(r["dma_id"].startswith("DMA-VAL-") for r in data["metrics"])  # never a real DMA id
    assert validation_set.build() == data  # deterministic


def test_validation_injections_have_the_right_signature():
    data = validation_set.build()
    for r in data["metrics"]:
        if r["ground_truth_tag"] == "billing_batch_artifact":
            assert r["apparent_loss_kl"] < 0 and r["data_quality_flags"] == ["billing_batch"]
        if r["ground_truth_tag"] == "stale_data":
            assert r["data_quality_flags"] == ["stale"]
    flood = [r for r in data["reports"] if r["cluster_label"] == "viral_flood"]
    assert len(flood) == 15 and len({r["text"] for r in flood}) == 1


# ---------- integration ----------

@pytest.fixture()
def conn(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", "test_history")
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("database not reachable")
    c.execute('DROP SCHEMA IF EXISTS "test_history" CASCADE')
    c.commit()
    db.init_schema(c)
    yield c
    c.rollback()
    c.execute('DROP SCHEMA IF EXISTS "test_history" CASCADE')
    c.commit()
    c.close()


def _counts(conn):
    return {(r["dma_id"], r["origin"]): r["n"] for r in conn.execute(
        "SELECT dma_id, origin, count(*) AS n FROM dma_metrics GROUP BY 1, 2").fetchall()}


def test_seed_adds_labelled_history_for_every_dma(conn):
    pipeline.seed(conn)
    counts = _counts(conn)
    dmas = {d for d, _ in counts}
    assert len(dmas) == 8
    for d in dmas:
        assert counts[(d, "generated")] == settings.history_days
    assert sum(n for (d, o), n in counts.items() if o == "original") == 17


def test_real_rows_untouched_and_history_precedes_them(conn):
    pipeline.seed(conn, with_history=False)
    before = conn.execute("SELECT * FROM dma_metrics ORDER BY dma_id, ts").fetchall()
    generate_history(conn)
    after = conn.execute("SELECT * FROM dma_metrics WHERE origin='original' ORDER BY dma_id, ts").fetchall()
    strip = lambda rows: [{k: v for k, v in r.items() if k != "ingested_at"} for r in rows]
    assert strip(before) == strip(after)
    bad = conn.execute(
        """SELECT count(*) AS n FROM dma_metrics g WHERE g.origin='generated' AND g.ts >=
           (SELECT min(ts) FROM dma_metrics o WHERE o.origin='original' AND o.dma_id=g.dma_id)""").fetchone()
    assert bad["n"] == 0


def test_history_is_idempotent(conn):
    pipeline.seed(conn)
    first = _counts(conn)
    assert generate_history(conn)["inserted"] == 0
    assert _counts(conn) == first


def test_anchor_skips_billing_rows(conn):
    """DHN-003 has a billing_batch row; the anchor must be an ok row, so history loss stays >= 0."""
    pipeline.seed(conn)
    neg = conn.execute("SELECT count(*) AS n FROM dma_metrics WHERE origin='generated' AND apparent_loss_kl < 0").fetchone()
    assert neg["n"] == 0


def test_generated_history_shows_the_gul014_leak_as_unusual(conn):
    """Sanity check for Phase 3: the 2025-12-01 night flow sits well above the generated baseline."""
    pipeline.seed(conn)
    base = [r["night_flow_kl_h"] for r in conn.execute(
        "SELECT night_flow_kl_h FROM dma_metrics WHERE dma_id='DMA-GUL-014' AND origin='generated'").fetchall()]
    assert 21.5 > statistics.median(base) * 1.12


def test_export_writes_files(tmp_path):
    manifest = validation_set.export(tmp_path)
    assert (tmp_path / "validation_metrics.csv").exists() and (tmp_path / "validation_reports.csv").exists()
    assert manifest["purpose"].startswith("offline validation only")


def test_no_step_at_generated_real_boundary():
    """Last generated week's consumption is within 3 % of the anchor (no artificial step)."""
    rows = generate_rows(ANCHOR, 35)
    last_week = statistics.mean(r["metered_consumption_kl"] for r in rows[-7:])
    assert last_week == pytest.approx(ANCHOR.consumption, rel=0.03)
