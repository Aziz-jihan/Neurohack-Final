"""Phase 4: fusion policy. One unit test per rule on hand-built role outputs, plus the
Data_Pack scenarios end to end (B and C are the judge's demo scenarios)."""

import json
import re

import psycopg
import pytest

from app import db
from app.analysis import engine
from app.analysis import snapshot as snap
from app.config import settings
from app.fusion.policy import fuse, weighted_priority
from app.ingest import pipeline
from app.roles.base import RoleOutput

OK = {r: "ok" for r in ("temporal", "hydraulic", "reports", "impact")}


def T(score=0.0, conf=0.9, fresh=1.0, tags=(), **ev):
    base = {"night_flow_uplift_pct": 20.0, "drift_since": "2025-11-29", "estimated_nrw_band_kl_day": [30.0, 80.0],
            "consumption_change_pct": 0.0, "inflow_change_pct": 0.0, "data_flags": ["ok"],
            "recent_billing_batch_days": [], "current_day": "2025-12-01"}
    return RoleOutput("temporal", "D", score, conf, fresh, list(tags), {**base, **ev})


def H(score=0.0, conf=0.85, fresh=1.0, tags=(), **ev):
    base = {"low_pressure_events_24h": 0, "last_known_pressure_kpa": None, "last_known_pressure_at": None,
            "sensor_feed": []}
    return RoleOutput("hydraulic", "D", score, conf, fresh, list(tags), {**base, **ev})


def R(score=0.0, conf=0.8, tags=(), **ev):
    base = {"raw_reports_window": 0, "window_hours": 6, "unique_clusters": 0, "social_share": 0.0,
            "burst_span_minutes": 0}
    return RoleOutput("reports", "D", score, conf, 1.0, list(tags), {**base, **ev})


def I(score=0.5, sla=0.0):
    return RoleOutput("impact", "D", score, 0.9, 1.0, [], {"sla_urgency": sla})


def F(t=None, h=None, r=None, i=None, status=OK):
    outs = {k: v for k, v in {"temporal": t, "hydraulic": h, "reports": r, "impact": i or I()}.items() if v}
    return fuse("D", outs, status)


LEAK = dict(score=0.8, tags=["night_flow_uplift", "apparent_loss_widening", "drift"])


# ---------- per rule ----------

def test_quiet_dma_is_monitor_without_review():
    f = F(T(0.02), H(0.0), R(0.0))
    assert f.pattern == "no_significant_signal" and f.next_step == "monitor"
    assert not f.review_required and f.rules_fired == [] and f.headline == "No unusual pattern"


def test_f1_artifact_discounts_loss_and_asks_for_data_review():
    art = T(0.15, tags=["probable_metering_artifact"], recent_billing_batch_days=["2025-12-02"],
            consumption_change_pct=38.0, inflow_change_pct=0.5)
    f = F(art, H(0.0), R(0.0))
    assert f.pattern == "metering_artifact_suspected" and f.next_step == "dma_data_review"
    assert "F1" in f.rules_fired and f.review_required
    assert f.factors["loss_risk"] == pytest.approx(0.15 * 0.3, abs=1e-3)
    assert any("artifact" in c for c in f.caveats)


def test_f2_report_driven_caps_confidence_and_requires_review():
    rep = R(0.6, conf=0.45, tags=["report_cluster", "viral_flood"], raw_reports_window=10, unique_clusters=6,
            social_share=0.8, burst_span_minutes=18)
    f = F(T(0.0), H(0.0), rep)
    assert f.pattern == "report_driven" and f.next_step == "verify_on_site"
    assert "F2" in f.rules_fired and f.review_required and f.confidence <= 0.5
    assert "10 reports" in f.headline and "6 distinct" in f.headline
    assert any("social media" in c for c in f.caveats) and f.alternatives


def test_f3_agreement_raises_confidence():
    alone = F(T(**LEAK), H(0.0), R(0.0))
    agree = F(T(**LEAK), H(0.67, tags=["pressure_stress"]), R(0.5, tags=["report_cluster"], unique_clusters=2))
    assert "F3" in agree.rules_fired and agree.pattern == "night_flow_uplift+pressure_stress+report_cluster"
    assert agree.next_step == "acoustic_survey"
    assert agree.confidence > alone.confidence
    assert not agree.review_required


def test_f4_stale_feed_caps_confidence_freezes_rank():
    h = H(0.67, conf=0.21, fresh=0.25, tags=["pressure_stress", "feed_stale"], last_known_pressure_kpa=142.0,
          last_known_pressure_at="2025-12-01T14:00:00Z",
          sensor_feed=[{"sensor_id": "SNS-GUL-14A", "status": "stale", "last_live_at": "2025-12-01T14:32:00Z",
                        "minutes_since_live": 208}])
    f = F(T(**LEAK, fresh=0.35, data_flags=["estimated", "stale"]), h, R(0.0))
    assert "F4" in f.rules_fired and f.degraded and f.review_required
    assert f.confidence <= settings.stale_confidence_cap
    assert f.frozen_at == "2025-12-01T14:32:00Z"
    cav = " ".join(f.caveats)
    assert "142.0 kPa at 2025-12-01T14:00:00Z" in cav and "original timestamps" in cav


def test_f5_missing_role_fuses_rest_and_requires_review():
    status = {**OK, "hydraulic": "disabled"}
    f = F(T(**LEAK), None, R(0.0), status=status)
    assert "F5" in f.rules_fired and f.review_required
    assert f.confidence <= settings.missing_role_confidence_cap
    assert f.roles["hydraulic"]["status"] == "disabled" and f.confidence_parts["coverage"] == 0.75
    assert any("Hydraulic role unavailable" in c for c in f.caveats)
    assert f.pattern.startswith("night_flow_uplift")


def test_f6_conflict_recorded_with_alternatives():
    f = F(T(**LEAK), H(0.0), R(0.6, tags=["report_cluster"], unique_clusters=3))
    assert "F6" in f.rules_fired and f.conflicts and f.alternatives
    assert f.confidence <= 0.65 and f.review_required


def test_pressure_quiet_alone_is_not_a_conflict():
    f = F(T(**LEAK), H(0.0), R(0.0))
    assert "F6" not in f.rules_fired and not f.conflicts


def test_f7_leak_plus_demand_names_both_causes():
    f = F(T(0.9, tags=["night_flow_uplift", "apparent_loss_widening", "demand_surge"]), H(0.1), R(0.0))
    assert "F7" in f.rules_fired and f.pattern == "night_flow_uplift+demand_surge"
    assert any("demand surge" in c and "night flow" in c.lower() for c in f.caveats)


def test_f8_low_confidence_requires_review_and_never_auto_dispatches():
    f = F(T(0.5, conf=0.3, tags=["night_flow_uplift"]), H(0.0, conf=0.2, tags=["no_pressure_feed"]), R(0.0))
    assert f.confidence < settings.confidence_review_threshold
    assert "F8" in f.rules_fired and f.review_required
    for g in (f, F(T(**LEAK), H(0.67, tags=["pressure_stress"]), R(0.5, tags=["report_cluster"]))):
        assert g.auto_dispatch is False and g.human_decides


def test_confidence_formula_parts_and_priority():
    f = F(T(**LEAK), H(0.67, tags=["pressure_stress"]), R(0.0), I(0.8, sla=0.65))
    p = f.confidence_parts
    assert set(p) == {"agreement", "freshness_factor", "coverage", "lead_confidence"}
    expected = p["agreement"] * p["freshness_factor"] * p["coverage"] * p["lead_confidence"]
    assert f.confidence == pytest.approx(expected, abs=0.002)
    assert f.priority == weighted_priority(f.factors)
    assert f.factors["sla_urgency"] == 0.65 and f.factors["impact"] == 0.8


# ---------- scenarios end to end ----------

@pytest.fixture()
def conn(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", "test_fusion")
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("database not reachable")
    c.execute('DROP SCHEMA IF EXISTS "test_fusion" CASCADE')
    c.commit()
    db.init_schema(c)
    pipeline.seed(c)
    yield c
    c.rollback()
    c.execute('DROP SCHEMA IF EXISTS "test_fusion" CASCADE')
    c.commit()
    c.close()


def _fused(conn, *scen):
    for s in scen:
        pipeline.replay(s, conn)
    return engine.run_roles(snap.load(conn)).fusion


def _order(fused):
    return [f.dma_id for f in sorted(fused.values(), key=lambda f: f.priority, reverse=True)]


def test_baseline_gul_first_signals_agree(conn):
    fu = _fused(conn)
    assert _order(fu)[:2] == ["DMA-GUL-014", "DMA-MDP-007"]
    gul = fu["DMA-GUL-014"]
    assert "F3" in gul.rules_fired and not gul.review_required and gul.next_step == "acoustic_survey"


def test_scenario_a_artifact(conn):
    f = _fused(conn, "A")["DMA-JTR-002"]
    assert f.pattern == "metering_artifact_suspected" and "F1" in f.rules_fired and f.review_required


def test_scenario_b_verify_first_low_confidence(conn):
    f = _fused(conn, "B")["DMA-DHN-003"]
    assert f.pattern == "report_driven" and f.next_step == "verify_on_site"
    assert f.review_required and f.confidence <= 0.5 and not f.auto_dispatch
    assert "10 reports, 6 distinct" in f.headline


def test_scenario_c_degraded_per_dma(conn):
    fu = _fused(conn, "C")
    gul, mdp, dhn = fu["DMA-GUL-014"], fu["DMA-MDP-007"], fu["DMA-DHN-003"]
    assert gul.degraded and gul.frozen_at == "2025-12-01T14:32:00Z" and gul.confidence <= 0.5
    assert mdp.degraded and mdp.frozen_at == "2025-12-01T10:05:00Z" and mdp.confidence <= 0.5
    assert gul.review_required and mdp.review_required
    assert not dhn.degraded and dhn.frozen_at is None                 # live DMA unaffected
    assert any("original timestamps" in c for c in gul.caveats)


def test_scenario_d_multi_cause(conn):
    f = _fused(conn, "D")["DMA-MDP-007"]
    assert "F7" in f.rules_fired and "demand_surge" in f.pattern and not f.conflicts


def test_scenario_e_case_closure_drops_rank(conn):
    before = _fused(conn)["DMA-GUL-014"]
    after = _fused(conn, "E")["DMA-GUL-014"]
    assert after.priority < before.priority - 0.3
    assert "night_flow_uplift" not in after.pattern


def test_role_down_demo(conn, monkeypatch):
    monkeypatch.setattr(settings, "disabled_roles", "hydraulic")
    gul = _fused(conn)["DMA-GUL-014"]
    assert "F5" in gul.rules_fired and gul.roles["hydraulic"]["status"] == "disabled" and gul.review_required


BANNED = re.compile(r"\b(theft|thief|steal\w*|stolen|illegal|fraud\w*|culprit|criminal|pilfer\w*)\b", re.I)


def test_safe_wording_everywhere(conn):
    for scen in ("", "A", "B", "C", "D", "E"):
        pipeline.reset(conn)
        fu = _fused(conn, *([scen] if scen else []))
        for f in fu.values():
            text = json.dumps([f.headline, f.caveats, f.conflicts, f.alternatives, f.human_decides])
            assert not BANNED.search(text), (scen, f.dma_id, text)


def test_persisted_and_served(conn):
    run = engine.run_roles(snap.load(conn))
    engine.persist(conn, run)
    n = conn.execute("SELECT count(*) AS n FROM fusion_results WHERE run_id=%s", (run.run_id,)).fetchone()["n"]
    assert n == 8
    out = engine.latest(conn, "DMA-GUL-014")
    assert out["dmas"]["DMA-GUL-014"]["fusion"]["pattern"].startswith("night_flow_uplift")
    assert out["policy_version"] == settings.policy_version
