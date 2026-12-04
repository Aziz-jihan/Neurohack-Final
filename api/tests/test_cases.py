"""Phase 6: case workflow, audit trail, CSV export, Scenario E work-order sync, queue links."""

import csv
import io

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db
from app.cases import workflow as wf
from app.config import settings
from app.ingest import pipeline
from app.main import app
from app.ranking import client, queue as rq

SCHEMA = "test_cases"
api = TestClient(app)


def _model_ranker(items):
    return {**client.rank_local(items), "model_version": "ranker-test-1.0.0"}


@pytest.fixture()
def conn(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", SCHEMA)
    monkeypatch.setattr(settings, "ranker_recheck_seconds", 0)
    monkeypatch.setattr(client, "rank_remote", _model_ranker)
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("database not reachable")
    c.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    c.commit()
    db.init_schema(c)
    pipeline.seed(c)
    rq.rerank(c)
    yield c
    rq.cache_clear()
    c.rollback()
    c.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    c.commit()
    c.close()


def _create(dma="DMA-GUL-014", **kw):
    r = api.post("/api/cases", json={"dma_id": dma, "owner": "coordinator_night", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _act(case_id, action, actor="coordinator_night", expect=200, **kw):
    r = api.post(f"/api/cases/{case_id}/transition", json={"action": action, "actor": actor, **kw})
    assert r.status_code == expect, r.text
    return r.json()


def _item(dma):
    return next(i for i in rq.get_queue()["items"] if i["dma_id"] == dma)


# ---------- state machine ----------

def test_transition_table_matches_contract():
    assert wf.allowed_actions("NEW") == ["assign", "escalate", "close_false_positive"]
    assert wf.allowed_actions("ASSIGNED") == ["acknowledge", "escalate", "close_false_positive"]
    assert wf.allowed_actions("ACKNOWLEDGED") == ["start", "escalate", "close_false_positive"]
    assert wf.allowed_actions("IN_PROGRESS") == ["escalate", "resolve", "close_false_positive"]
    assert wf.allowed_actions("ESCALATED") == ["assign", "close_false_positive"]
    assert wf.allowed_actions("RESOLVED") == wf.allowed_actions("CLOSED_FALSE_POSITIVE") == ["reopen"]


def test_full_lifecycle_with_owner_chain_and_audit(conn):
    c = _create()
    assert c["case_id"] == "CASE-0001" and c["status"] == "NEW" and c["owner"] == "coordinator_night"
    assert c["linked_wo"] == "WO-8831" and c["priority_at_open"] == pytest.approx(0.72, abs=0.005) and c["next_step"] == "acoustic_survey"
    c = _act(c["case_id"], "assign", note="go")                     # no assignee: confirms the suggestion
    assert c["status"] == "ASSIGNED" and c["assigned_to"] == "CREW-N1" and c["assigned_role"] == "crew_lead_night"
    c = _act(c["case_id"], "acknowledge", actor="crew_lead_night")
    c = _act(c["case_id"], "start", actor="crew_lead_night")
    c = _act(c["case_id"], "resolve", actor="crew_lead_night", resolution_code="leak_repaired")
    assert c["status"] == "RESOLVED" and c["resolution_code"] == "leak_repaired" and c["owner"] == "coordinator_night"
    trail = [(e["action"], e["from_status"], e["to_status"], e["actor"]) for e in c["audit"]]
    assert trail == [("create", None, "NEW", "coordinator_night"),
                     ("assign", "NEW", "ASSIGNED", "coordinator_night"),
                     ("acknowledge", "ASSIGNED", "ACKNOWLEDGED", "crew_lead_night"),
                     ("start", "ACKNOWLEDGED", "IN_PROGRESS", "crew_lead_night"),
                     ("resolve", "IN_PROGRESS", "RESOLVED", "crew_lead_night")]
    assert c["audit"][1]["details"]["confirmed_suggestion"] is True
    assert all(e["data_as_of"] == "2025-12-01T16:14:00Z" for e in c["audit"])
    c = _act(c["case_id"], "reopen", note="leak back")
    assert c["status"] == "NEW" and c["assigned_to"] is None and c["audit"][-1]["details"]["previous"]["assigned_to"] == "CREW-N1"


@pytest.mark.parametrize("path,action", [([], "acknowledge"), ([], "resolve"), ([], "reopen"),
                                         (["assign"], "assign"), (["escalate"], "escalate"),
                                         (["assign", "acknowledge", "start", "resolve"], "assign")])
def test_invalid_transitions_are_409_and_not_audited(conn, path, action):
    c = _create()
    for a in path:
        _act(c["case_id"], a)
    before = len(api.get(f"/api/cases/{c['case_id']}/audit").json()["items"])
    r = api.post(f"/api/cases/{c['case_id']}/transition", json={"action": action, "actor": "x"})
    assert r.status_code == 409 and r.json()["detail"]["error"] == "invalid_transition"
    assert len(api.get(f"/api/cases/{c['case_id']}/audit").json()["items"]) == before


def test_escalate_then_reassign(conn):
    c = _create()
    _act(c["case_id"], "assign")
    _act(c["case_id"], "acknowledge", actor="crew_lead_night")
    c = _act(c["case_id"], "escalate", actor="crew_lead_night", note="needs excavation")
    assert c["status"] == "ESCALATED"
    c = _act(c["case_id"], "assign", assignee="CREW-N2")           # human override: busy repair crew
    assert c["status"] == "ASSIGNED" and c["assigned_to"] == "CREW-N2"
    d = c["audit"][-1]["details"]
    assert d["confirmed_suggestion"] is False and "warning" in d and d["crew"]["available_now"] is False


def test_false_positive_needs_reason(conn):
    c = _create()
    r = api.post(f"/api/cases/{c['case_id']}/transition", json={"action": "close_false_positive", "actor": "analyst"})
    assert r.status_code == 400 and r.json()["detail"]["error"] == "reason_required"
    assert api.get(f"/api/cases/{c['case_id']}").json()["status"] == "NEW"
    c = _act(c["case_id"], "close_false_positive", actor="analyst", reason="Meter recalibration explained the rise")
    assert c["status"] == "CLOSED_FALSE_POSITIVE" and c["close_reason"].startswith("Meter")
    assert c["audit"][-1]["note"].startswith("Meter")


def test_one_open_case_per_dma(conn):
    c = _create()
    r = api.post("/api/cases", json={"dma_id": "DMA-GUL-014", "owner": "someone"})
    assert r.status_code == 409 and r.json()["detail"]["error"] == "case_exists"
    _act(c["case_id"], "close_false_positive", reason="duplicate of field visit")
    assert _create()["case_id"] == "CASE-0002"


def test_errors(conn):
    assert api.get("/api/cases/CASE-9999").status_code == 404
    assert api.post("/api/cases", json={"dma_id": "DMA-NOPE-1", "owner": "x"}).status_code == 404
    c = _create()
    assert api.post(f"/api/cases/{c['case_id']}/transition", json={"action": "assign"}).status_code == 422   # no actor
    assert api.post(f"/api/cases/{c['case_id']}/transition",
                    json={"action": "dispatch", "actor": "x"}).status_code == 422                          # unknown action
    bad_wo = api.post("/api/cases", json={"dma_id": "DMA-MDP-007", "owner": "x", "linked_wo": "WO-8831"})
    assert bad_wo.status_code == 400 and bad_wo.json()["detail"]["error"] == "bad_work_order"


def test_assign_without_suggestion_needs_assignee(conn):
    c = _create("DMA-DHN-003")                                      # 'monitor': no crew suggested
    assert c["linked_wo"] == "WO-9100"
    r = api.post(f"/api/cases/{c['case_id']}/transition", json={"action": "assign", "actor": "coordinator"})
    assert r.status_code == 400 and r.json()["detail"]["error"] == "assignee_required"
    c = _act(c["case_id"], "assign", assignee="meter_audit_team_lead")
    assert c["assigned_to"] == "meter_audit_team_lead"


def test_list_filters(conn):
    a = _create()
    _create("DMA-MDP-007")
    _act(a["case_id"], "close_false_positive", reason="checked, normal")
    assert len(api.get("/api/cases").json()["items"]) == 2
    assert [c["dma_id"] for c in api.get("/api/cases?status=NEW").json()["items"]] == ["DMA-MDP-007"]
    assert len(api.get("/api/cases?dma_id=DMA-GUL-014").json()["items"]) == 1


# ---------- queue links ----------

def test_queue_shows_case_and_assigned_crew_uses_capacity(conn):
    c = _create("DMA-MDP-007")                                      # rank 2 takes CREW-N1 first
    _act(c["case_id"], "assign")
    gul, mdp = _item("DMA-GUL-014"), _item("DMA-MDP-007")
    assert mdp["case_id"] == c["case_id"] and mdp["case_status"] == "ASSIGNED"
    assert mdp["crew_suggestion"]["status"] == "assigned" and mdp["suggested_crew"] is None
    assert gul["suggested_crew"] == "CREW-N1" and gul["crew_suggestion"]["slot"] == "2/2"
    assert gul["case_id"] is None


def test_demo_case_seed(conn):
    c = wf.seed_demo_case(conn)
    assert c["dma_id"] == "DMA-GUL-014" and c["status"] == "ACKNOWLEDGED"
    assert (c["owner"], c["assigned_to"], c["assigned_role"], c["linked_wo"]) == \
        ("coordinator_night", "CREW-N1", "crew_lead_night", "WO-8831")
    assert [e["actor"] for e in c["audit"]] == ["coordinator_night", "coordinator_night", "crew_lead_night"]
    assert wf.seed_demo_case(conn) is None                          # idempotent: already has an open case


def test_first_seed_opens_demo_case_only_on_an_empty_database(conn):
    # `make seed` on a new machine: the demo case appears without needing a reset (Phase 15 fresh-clone finding)
    c = rq.seed_demo_case_safe(only_if_no_cases=True)
    assert c and c["case_id"] == "CASE-0001" and c["status"] == "ACKNOWLEDGED"
    _act("CASE-0001", "close_false_positive", reason="checked on site, nothing found")
    assert rq.seed_demo_case_safe(only_if_no_cases=True) is None   # re-seed: a case exists, nothing added
    assert rq.seed_demo_case_safe()["case_id"] == "CASE-0002"       # reset path still opens one


def test_scenario_e_wo_closure_is_audited_not_auto_resolved(conn):
    wf.seed_demo_case(conn)
    before = rq.rerank(conn)[1]
    pipeline.replay("E", conn)
    after = rq.rerank(conn)[1]
    c = wf.get(conn, "CASE-0001")
    assert c["status"] == "ACKNOWLEDGED" and c["owner"] == "coordinator_night" and c["wo_closed"]
    e = c["audit"][-1]
    assert e["actor"] == wf.SYSTEM_ACTOR and e["action"] == "wo_update" and e["from_status"] == e["to_status"]
    assert e["details"]["wo_status"] == {"from": "open", "to": "closed"}
    assert e["details"]["resolution_code"] == "leak_repaired" and e["details"]["wo_assignee_role"] == "crew_lead_night"
    wo = conn.execute("SELECT assignee_role, status FROM work_orders WHERE wo_id='WO-8831'").fetchone()
    assert wo == {"assignee_role": "crew_lead_night", "status": "closed"}  # owner on the WO preserved
    g0 = next(i for i in before["items"] if i["dma_id"] == "DMA-GUL-014")
    g1 = next(i for i in after["items"] if i["dma_id"] == "DMA-GUL-014")
    assert g1["priority"] < g0["priority"] - 0.3 and g1["case_wo_closed"]
    assert any("ready for a person to resolve" in x for x in g1["caveats"])
    rq.rerank(conn)                                                  # no duplicate sync entry
    assert sum(x["action"] == "wo_update" for x in wf.audit(conn, "CASE-0001")) == 1


# ---------- export ----------

def test_audit_csv_export_and_formula_guard(conn):
    c = _create(note="=HYPERLINK(\"http://x\")")
    _act(c["case_id"], "assign", note="+crew go")
    r = api.get(f"/api/cases/{c['case_id']}/audit.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [x["action"] for x in rows] == ["create", "assign"]
    assert rows[0]["note"].startswith("'=") and rows[1]["note"].startswith("'+")
    assert list(rows[0]) == list(wf.AUDIT_COLUMNS)
    everything = list(csv.DictReader(io.StringIO(api.get("/api/cases/audit.csv").text)))
    assert len(everything) == 2
    assert api.get("/api/cases/CASE-9999/audit.csv").status_code == 404
