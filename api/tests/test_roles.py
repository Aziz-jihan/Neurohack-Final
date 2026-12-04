"""Phase 3: intelligence roles. Unit tests for text handling; integration tests replay the
Data_Pack scenarios in an isolated schema and check each role's behaviour."""

from datetime import datetime, timezone

import psycopg
import pytest

from app import db
from app.analysis import engine
from app.analysis import snapshot as snap
from app.config import settings
from app.ingest import pipeline
from app.roles import reports
from app.roles.text import CategoryModel, canonical_terms, detect_language
from app.validation.evaluate import evaluate_all

# ---------- unit: language, keywords, category ----------


@pytest.mark.parametrize("text,lang", [
    ("মোহাম্মদপুর বেড়িবাধে পানির চাপ খুব কম", "bn"),
    ("Low pressure near Beribadh WASA line", "en"),
    ("Mirpur 10 e shower e pani kom", "banglish"),   # labelled "en" in the Data_Pack
    ("Dhanmondi road e matro trickle", "banglish"),
])
def test_language_detection(text, lang):
    assert detect_language(text) == lang


def test_canonical_terms_cross_language():
    assert {"water", "pressure", "low"} <= set(canonical_terms("পানির চাপ খুব কম"))
    assert {"water", "low"} <= set(canonical_terms("shower e pani kom"))


@pytest.mark.parametrize("text,cat", [
    ("ধানমন্ডি ২৭-এ পানি নেই", "no_water"),
    ("চাপ একদম কম", "low_pressure"),
    ("low pressure dhanmondi", "low_pressure"),
    ("pipe fete geche rasta te", "burst"),
    ("pani te gondho ar moyla", "quality"),
])
def test_category_model(text, cat):
    assert CategoryModel().predict([text])[0][0] == cat


LANDMARKS = [
    {"landmark_id": "LM-003", "aliases": ["মিরপুর ১০", "Mirpur 10", "Mirpur-10"], "dma_id": "DMA-MDP-007"},
    {"landmark_id": "LM-008", "aliases": ["মিরপুর ১২", "Mirpur 12", "Pallabi"], "dma_id": "DMA-MDP-019"},
    {"landmark_id": "LM-002", "aliases": ["ধানমন্ডি ২৭", "Dhanmondi 27", "Dhanmondi"], "dma_id": "DMA-DHN-003"},
]
S = snap.Snapshot(as_of=datetime(2025, 12, 1, tzinfo=timezone.utc),
                  dmas={d: {"dma_id": d, "centroid_lat": 0, "centroid_lon": 0, "geometry": None}
                        for d in ("DMA-MDP-007", "DMA-MDP-019", "DMA-DHN-003")},
                  landmarks=LANDMARKS)


def _rep(**kw):
    return {"report_id": "R", "text": "", "landmark": None, "dma_id_hint": None, "lat": None, "lon": None, **kw}


def test_resolution_longest_alias_and_bangla_digits():
    assert reports.resolve_dma(_rep(text="ধানমন্ডি ২৭-এ পানি নেই"), S)[:2] == ("DMA-DHN-003", "gazetteer_exact")
    assert reports.resolve_dma(_rep(landmark="Mirpur-10"), S)[:2] == ("DMA-MDP-007", "gazetteer_exact")


def test_mirpur_alone_is_ambiguous_not_guessed():
    dma, method, note = reports.resolve_dma(_rep(landmark="Mirpur", text="Mirpur e pani nai"), S)
    assert dma is None and method == "ambiguous" and "DMA-MDP-007" in note and "DMA-MDP-019" in note


def test_point_in_polygon():
    sq = {"type": "Polygon", "coordinates": [[[90.366, 23.754], [90.371, 23.754], [90.371, 23.759],
                                             [90.366, 23.759], [90.366, 23.754]]]}
    assert reports.point_in_geometry(23.7568, 90.3685, sq)
    assert not reports.point_in_geometry(23.7461, 90.3824, sq)


# ---------- integration: scenarios ----------

@pytest.fixture()
def conn(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", "test_roles")
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("database not reachable")
    c.execute('DROP SCHEMA IF EXISTS "test_roles" CASCADE')
    c.commit()
    db.init_schema(c)
    pipeline.seed(c)
    yield c
    c.rollback()
    c.execute('DROP SCHEMA IF EXISTS "test_roles" CASCADE')
    c.commit()
    c.close()


def _run(conn, *scenarios):
    for s in scenarios:
        pipeline.replay(s, conn)
    return engine.run_roles(snap.load(conn))


def _o(run, role, dma):
    return run.outputs[role][dma]


def test_data_clock_is_data_time_not_wall_clock(conn):
    run = _run(conn)
    assert run.as_of == datetime(2025, 12, 1, 16, 14, tzinfo=timezone.utc)
    assert all(v == "ok" for v in run.status.values())


def test_baseline_leaks_and_artifact_day(conn):
    run = _run(conn)
    gul = _o(run, "temporal", "DMA-GUL-014")
    assert {"night_flow_uplift", "apparent_loss_widening", "drift"} <= set(gul.pattern_tags)
    assert gul.evidence["drift_since"] == "2025-11-29"
    lo, hi = gul.evidence["estimated_nrw_band_kl_day"]
    assert 0 < lo <= hi
    assert _o(run, "temporal", "DMA-MDP-007").score > 0.9
    assert "demand_surge" not in _o(run, "temporal", "DMA-MDP-007").pattern_tags
    for d in ("DMA-DHN-003", "DMA-UTT-011", "DMA-MOT-012"):
        assert _o(run, "temporal", d).score < 0.2


def test_scenario_a_billing_spike_is_artifact(conn):
    o = _o(_run(conn, "A"), "temporal", "DMA-JTR-002")
    assert "probable_metering_artifact" in o.pattern_tags and o.score <= 0.15
    assert o.evidence["estimated_nrw_band_kl_day"] is None


def test_scenario_b_flood_counts_clusters_not_raw(conn):
    run = _run(conn, "B")
    r = _o(run, "reports", "DMA-DHN-003")
    assert r.evidence["raw_reports_window"] == 10
    assert r.evidence["unique_clusters"] < 10
    assert "viral_flood" in r.pattern_tags and r.confidence <= 0.45
    assert _o(run, "temporal", "DMA-DHN-003").score < 0.2      # meters flat
    assert _o(run, "hydraulic", "DMA-DHN-003").score < 0.2     # no active pressure event
    assert run.unresolved_reports == []                       # B-0005/7/9 resolved via the gazetteer


def test_scenario_c_stale_and_offline_keep_last_known(conn):
    run = _run(conn, "C")
    gul = _o(run, "hydraulic", "DMA-GUL-014")
    assert "feed_stale" in gul.pattern_tags and gul.freshness <= 0.3 and gul.confidence <= 0.3
    assert gul.evidence["last_known_pressure_kpa"] == 142.0
    assert gul.evidence["last_known_pressure_at"] == "2025-12-01T14:00:00Z"   # original timestamp kept
    mdp = _o(run, "hydraulic", "DMA-MDP-007")
    assert "feed_offline" in mdp.pattern_tags and mdp.freshness == 0
    assert _o(run, "hydraulic", "DMA-DHN-003").freshness == 1.0               # live feed unaffected
    t = _o(run, "temporal", "DMA-GUL-014")
    assert t.freshness <= 0.35 and "stale" in t.evidence["data_flags"] and t.confidence < 0.6
    assert t.evidence["night_flow_kl_h"] == 21.5                              # values not refreshed


def test_scenario_d_shows_both_causes(conn):
    o = _o(_run(conn, "D"), "temporal", "DMA-MDP-007")
    assert {"night_flow_uplift", "demand_surge"} <= set(o.pattern_tags)


def test_scenario_e_returns_to_baseline(conn):
    run = _run(conn, "E")
    o = _o(run, "temporal", "DMA-GUL-014")
    assert "returned_to_baseline" in o.pattern_tags and o.score < 0.2
    assert "open_work_order" not in _o(run, "hydraulic", "DMA-GUL-014").pattern_tags


def test_impact_crews_and_sites(conn):
    run = _run(conn)
    gul = _o(run, "impact", "DMA-GUL-014")
    assert {s["type"] for s in gul.evidence["critical_sites"]} == {"clinic", "school"}
    assert gul.evidence["crews_available"] == ["CREW-N1"]   # only night acoustic crew on the demo evening
    assert gul.evidence["sla_urgency"] >= 0.5


def test_disabled_role_is_skipped_others_still_run(conn, monkeypatch):
    monkeypatch.setattr(settings, "disabled_roles", "hydraulic")
    run = _run(conn)
    assert run.status["hydraulic"] == "disabled" and "hydraulic" not in run.outputs
    assert set(run.outputs) == {"temporal", "reports", "impact"}


def test_failing_role_is_isolated(conn, monkeypatch):
    from app.roles import reports as rep_mod
    monkeypatch.setattr(rep_mod, "run", lambda s: (_ for _ in ()).throw(RuntimeError("boom")))
    run = _run(conn)
    assert run.status["reports"].startswith("failed: RuntimeError")
    assert set(run.outputs) == {"temporal", "hydraulic", "impact"}


def test_persist_and_report_annotations(conn):
    run = _run(conn, "B")
    engine.persist(conn, run)
    n = conn.execute("SELECT count(*) AS n FROM role_outputs WHERE run_id=%s", (run.run_id,)).fetchone()["n"]
    assert n == 4 * 8
    r = conn.execute("SELECT * FROM citizen_reports WHERE report_id='RPT-B-0005'").fetchone()
    assert r["dma_resolved"] == "DMA-DHN-003" and r["resolution_method"] == "gazetteer_exact"
    assert r["cluster_id"] and r["category"] == "no_water"
    out = engine.latest(conn, "DMA-DHN-003")
    assert set(out["dmas"]["DMA-DHN-003"]) == {"temporal", "hydraulic", "reports", "impact", "fusion"}


def test_validation_meets_floor(conn):
    """Regression guard on the injected validation set (not a claim of real-world accuracy)."""
    rep = evaluate_all(conn)
    t = rep["temporal"]
    assert t["leak_day_level"]["precision"] >= 0.9 and t["leak_day_level"]["recall"] >= 0.8
    assert t["confusion"]["billing_artifact_called_leak"] == 0
    assert rep["reports"]["viral_floods_flagged"] == "1/1"
    assert rep["holdout"]["DMA-BRD-005"]["rank_by_temporal"] <= 3
    assert "night_flow_uplift" not in rep["holdout"]["DMA-UTT-011"]["tags"]
