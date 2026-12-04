"""Case workflow: a human-owned investigation of one DMA, with an append-only audit trail.

    NEW          --assign-->               ASSIGNED
    ASSIGNED     --acknowledge-->          ACKNOWLEDGED
    ACKNOWLEDGED --start-->                IN_PROGRESS
    IN_PROGRESS  --resolve-->              RESOLVED
    any open     --escalate-->             ESCALATED        (not from ESCALATED itself)
    ESCALATED    --assign-->               ASSIGNED
    any open     --close_false_positive--> CLOSED_FALSE_POSITIVE   (reason required)
    RESOLVED / CLOSED_FALSE_POSITIVE --reopen--> NEW

Every change is a human action with a named actor, and writes one `case_audit` row.
`assign` is how a person confirms (or overrides) the queue's crew suggestion: the system never
assigns by itself. The only system-written audit entries are work-order sync notes (Scenario E),
which record what the work-order system reported and never change the case status.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from datetime import UTC, datetime

from prometheus_client import Counter
from psycopg import Connection
from psycopg.types.json import Jsonb

log = logging.getLogger("cases")
CASE_TRANSITIONS = Counter("case_transitions_total", "Case transitions", ["action", "to_status"])

OPEN = ("NEW", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS", "ESCALATED")
CLOSED = ("RESOLVED", "CLOSED_FALSE_POSITIVE")
ACTIONS = ("assign", "acknowledge", "start", "escalate", "resolve", "close_false_positive", "reopen")
TRANSITIONS: dict[str, dict[str, str]] = {
    "assign": {"NEW": "ASSIGNED", "ESCALATED": "ASSIGNED"},
    "acknowledge": {"ASSIGNED": "ACKNOWLEDGED"},
    "start": {"ACKNOWLEDGED": "IN_PROGRESS"},
    "resolve": {"IN_PROGRESS": "RESOLVED"},
    "escalate": {s: "ESCALATED" for s in OPEN if s != "ESCALATED"},
    "close_false_positive": {s: "CLOSED_FALSE_POSITIVE" for s in OPEN},
    "reopen": {s: "NEW" for s in CLOSED},
}
# Work-order types that fit a case's next step (used to auto-link an open WO at creation).
WO_FOR_STEP = {"acoustic_survey": ["suspected_leak"], "verify_on_site": ["suspected_leak", "pressure_survey"],
               "pressure_check": ["pressure_survey"], "dma_data_review": ["meter_audit"]}
OPEN_WO = ("open", "assigned", "in_progress", "escalated")
SYSTEM_ACTOR = "system:work_order_sync"


class CaseError(Exception):
    """status: HTTP status to use; code: machine-readable error code."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def allowed_actions(status: str) -> list[str]:
    return [a for a in ACTIONS if status in TRANSITIONS[a]]


def _iso(t) -> str | None:
    if t is None or isinstance(t, str):
        return t
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _out(row: dict) -> dict:
    c = {k: (_iso(v) if isinstance(v, datetime) else v) for k, v in row.items() if k != "case_no"}
    c["allowed_actions"] = allowed_actions(c["status"])
    c["wo_closed"] = c.get("linked_wo_status") == "closed"
    c["human_decides"] = True
    return c


def _audit(conn: Connection, case_id: str, actor: str, action: str, frm: str | None, to: str | None,
           note: str | None = None, actor_role: str | None = None, details: dict | None = None,
           data_as_of=None) -> None:
    conn.execute(
        """INSERT INTO case_audit (case_id, data_as_of, actor, actor_role, action, from_status, to_status, note, details)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (case_id, data_as_of, actor, actor_role, action, frm, to, note, Jsonb(details or {})))


def _data_clock(conn: Connection):
    r = conn.execute("SELECT as_of FROM role_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    return r["as_of"] if r else None


def _queue_item(conn: Connection, dma_id: str) -> tuple[dict | None, int | None]:
    r = conn.execute("SELECT snapshot_id, payload FROM queue_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
    if not r:
        return None, None
    return next((i for i in r["payload"]["items"] if i["dma_id"] == dma_id), None), r["snapshot_id"]


def _pick_wo(conn: Connection, dma_id: str, next_step: str | None) -> dict | None:
    wos = conn.execute("SELECT * FROM work_orders WHERE dma_id=%s AND status = ANY(%s) ORDER BY opened_at",
                       (dma_id, list(OPEN_WO))).fetchall()
    fit = WO_FOR_STEP.get(next_step or "", [])
    rank = {"high": 0, "medium": 1, "low": 2}
    wos.sort(key=lambda w: (w["type"] not in fit, rank.get(w["priority_hint"] or "", 3), w["opened_at"]))
    return wos[0] if wos else None


# ---------- read ----------

def get(conn: Connection, case_id: str, with_audit: bool = True) -> dict:
    row = conn.execute("SELECT * FROM cases WHERE case_id=%s", (case_id,)).fetchone()
    if not row:
        raise CaseError(404, "not_found", f"no case {case_id}")
    c = _out(row)
    if with_audit:
        c["audit"] = audit(conn, case_id)
    return c


def list_cases(conn: Connection, status: str | None = None, dma_id: str | None = None) -> list[dict]:
    sql, args = "SELECT * FROM cases WHERE true", []
    if status:
        sql += " AND status = ANY(%s)"
        args.append([s.strip().upper() for s in status.split(",")])
    if dma_id:
        sql += " AND dma_id=%s"
        args.append(dma_id)
    return [_out(r) for r in conn.execute(sql + " ORDER BY case_no DESC", args).fetchall()]


def audit(conn: Connection, case_id: str | None = None) -> list[dict]:
    sql = "SELECT * FROM case_audit" + (" WHERE case_id=%s" if case_id else "") + " ORDER BY id"
    rows = conn.execute(sql, (case_id,) if case_id else ()).fetchall()
    return [{k: (_iso(v) if isinstance(v, datetime) else v) for k, v in r.items()} for r in rows]


def open_cases_by_dma(conn: Connection) -> dict[str, dict]:
    rows = conn.execute("SELECT * FROM cases WHERE status <> ALL(%s)", (list(CLOSED),)).fetchall()
    return {r["dma_id"]: _out(r) for r in rows}


AUDIT_COLUMNS = ("id", "case_id", "at", "data_as_of", "actor", "actor_role", "action", "from_status", "to_status",
                 "note", "details")


def audit_csv(rows: list[dict]) -> str:
    """CSV export. Cells starting with = + - @ are prefixed with ' so spreadsheets don't run them."""
    def cell(v):
        v = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else ("" if v is None else str(v))
        return "'" + v if v[:1] in ("=", "+", "-", "@") else v
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(AUDIT_COLUMNS)
    for r in rows:
        w.writerow([cell(r.get(c)) for c in AUDIT_COLUMNS])
    return buf.getvalue()


# ---------- write ----------

def create(conn: Connection, dma_id: str, owner: str, actor: str | None = None, note: str | None = None,
           linked_wo: str | None = None, actor_role: str | None = None) -> dict:
    if not conn.execute("SELECT 1 FROM dma WHERE dma_id=%s", (dma_id,)).fetchone():
        raise CaseError(404, "not_found", f"unknown DMA {dma_id}")
    existing = conn.execute("SELECT case_id FROM cases WHERE dma_id=%s AND status <> ALL(%s)",
                            (dma_id, list(CLOSED))).fetchone()
    if existing:
        raise CaseError(409, "case_exists", f"{dma_id} already has open case {existing['case_id']}")
    item, snapshot_id = _queue_item(conn, dma_id)
    step = item["next_step"] if item else None
    if linked_wo:
        wo = conn.execute("SELECT * FROM work_orders WHERE wo_id=%s", (linked_wo,)).fetchone()
        if not wo or wo["dma_id"] != dma_id:
            raise CaseError(400, "bad_work_order", f"work order {linked_wo} not found in {dma_id}")
    else:
        wo = _pick_wo(conn, dma_id, step)
    row = conn.execute(
        """INSERT INTO cases (dma_id, status, owner, next_step, pattern_at_open, linked_wo, linked_wo_status,
                              priority_at_open, confidence_at_open, snapshot_at_open, data_as_of_at_open)
           VALUES (%s,'NEW',%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (dma_id, owner, step, item["pattern"] if item else None, wo["wo_id"] if wo else None,
         wo["status"] if wo else None, item["priority"] if item else None, item["confidence"] if item else None,
         snapshot_id, item["data_as_of"] if item else None)).fetchone()
    details = {"queue_rank": item["rank"] if item else None, "snapshot_id": snapshot_id,
               "review_required": item["review_required"] if item else None,
               "linked_wo": row["linked_wo"], "linked_wo_auto": bool(wo) and not linked_wo}
    _audit(conn, row["case_id"], actor or owner, "create", None, "NEW",
           note or (f"Opened from queue rank #{item['rank']}" if item else "Opened manually"),
           actor_role, details, _data_clock(conn))
    conn.commit()
    CASE_TRANSITIONS.labels("create", "NEW").inc()
    log.info(json.dumps({"event": "case_created", "case_id": row["case_id"], "dma_id": dma_id, "owner": owner}))
    return get(conn, row["case_id"])


def transition(conn: Connection, case_id: str, action: str, actor: str, note: str | None = None,
               assignee: str | None = None, reason: str | None = None, actor_role: str | None = None,
               resolution_code: str | None = None) -> dict:
    if action not in ACTIONS:
        raise CaseError(400, "unknown_action", f"expected one of {list(ACTIONS)}")
    if not (actor or "").strip():
        raise CaseError(400, "actor_required", "every case action needs a named actor")
    row = conn.execute("SELECT * FROM cases WHERE case_id=%s FOR UPDATE", (case_id,)).fetchone()
    if not row:
        conn.rollback()
        raise CaseError(404, "not_found", f"no case {case_id}")
    frm = row["status"]
    to = TRANSITIONS[action].get(frm)
    if to is None:
        conn.rollback()
        raise CaseError(409, "invalid_transition",
                        f"Cannot {action} a case in status {frm}; allowed: {allowed_actions(frm) or 'none'}")
    sets: dict = {"status": to}
    details: dict = {}
    if action == "close_false_positive":
        if not (reason or "").strip() or len(reason.strip()) < 3:
            conn.rollback()
            raise CaseError(400, "reason_required", "closing as false positive needs a reason")
        sets["close_reason"] = reason.strip()
    if action == "assign":
        sets.update(_assignment(conn, row, assignee, details))
    if action == "resolve" and resolution_code:
        sets["resolution_code"] = resolution_code
    if action == "reopen":
        sets.update(assigned_to=None, assigned_role=None, close_reason=None, resolution_code=None)
        details["previous"] = {"assigned_to": row["assigned_to"], "close_reason": row["close_reason"],
                               "resolution_code": row["resolution_code"]}
    if reason and action != "close_false_positive":
        details["reason"] = reason
    cols = ", ".join(f"{k}=%({k})s" for k in sets)
    conn.execute(f"UPDATE cases SET {cols}, updated_at=now() WHERE case_id=%(case_id)s", {**sets, "case_id": case_id})
    _audit(conn, case_id, actor.strip(), action, frm, to, note or sets.get("close_reason"), actor_role, details,
           _data_clock(conn))
    conn.commit()
    CASE_TRANSITIONS.labels(action, to).inc()
    log.info(json.dumps({"event": "case_transition", "case_id": case_id, "action": action, "from": frm, "to": to,
                         "actor": actor}))
    return get(conn, case_id)


def _assignment(conn: Connection, case: dict, assignee: str | None, details: dict) -> dict:
    """A human confirms the queue's suggestion (no assignee given) or names someone else."""
    item, _ = _queue_item(conn, case["dma_id"])
    suggested = item["suggested_crew"] if item else None
    if not assignee:
        if not suggested:
            raise CaseError(400, "assignee_required", "no crew is suggested for this DMA; name an assignee")
        assignee = suggested
        details["confirmed_suggestion"] = True
    else:
        details["confirmed_suggestion"] = assignee == suggested
    details["suggested_crew"] = suggested
    crew = conn.execute("SELECT * FROM crews WHERE crew_id=%s", (assignee,)).fetchone()
    role = case["assigned_role"]
    if crew:
        role = crew["assignee_role"] or role
        as_of = _data_clock(conn)
        free = crew["status"] == "available" and (as_of is None or crew["shift_start"] <= as_of <= crew["shift_end"])
        details["crew"] = {"crew_id": crew["crew_id"], "crew_type": crew["crew_type"], "available_now": free}
        if not free:
            details["warning"] = f"{assignee} is {crew['status']} / not on shift at the data clock (human override)"
    elif case["linked_wo"]:
        wo = conn.execute("SELECT assignee_role FROM work_orders WHERE wo_id=%s", (case["linked_wo"],)).fetchone()
        role = (wo or {}).get("assignee_role") or role
    return {"assigned_to": assignee, "assigned_role": role}


def sync_work_orders(conn: Connection) -> list[dict]:
    """Audit linked work-order changes (e.g. Scenario E closes WO-8831). Never changes case status or owner:
    a closed WO is shown as 'ready for a human to resolve'."""
    rows = conn.execute(
        """SELECT c.case_id, c.status, c.linked_wo, c.linked_wo_status, w.status AS wo_status, w.closed_at,
                  w.resolution_code, w.notes, w.assignee_role
           FROM cases c JOIN work_orders w ON w.wo_id = c.linked_wo
           WHERE c.linked_wo_status IS DISTINCT FROM w.status""").fetchall()
    out = []
    as_of = _data_clock(conn)
    for r in rows:
        details = {"wo_id": r["linked_wo"], "wo_status": {"from": r["linked_wo_status"], "to": r["wo_status"]},
                   "closed_at": _iso(r["closed_at"]), "resolution_code": r["resolution_code"],
                   "wo_assignee_role": r["assignee_role"]}
        note = f"Work order {r['linked_wo']} is now {r['wo_status']}"
        if r["resolution_code"]:
            note += f" ({r['resolution_code']})"
        if r["wo_status"] == "closed" and r["status"] in OPEN:
            note += ". Case left open: a human confirms the resolution"
        _audit(conn, r["case_id"], SYSTEM_ACTOR, "wo_update", r["status"], r["status"], note, "system", details, as_of)
        conn.execute("UPDATE cases SET linked_wo_status=%s, updated_at=now() WHERE case_id=%s",
                     (r["wo_status"], r["case_id"]))
        out.append({"case_id": r["case_id"], **details})
    if out:
        conn.commit()
        log.info(json.dumps({"event": "case_wo_sync", "updates": out}, default=str))
    return out


def seed_demo_case(conn: Connection) -> dict | None:
    """Demo: a case on queue rank #1 with a full owner chain (coordinator owns it, confirms the suggested
    crew, the crew lead acknowledges). Skipped if that DMA already has an open case or nothing is suggested."""
    r = conn.execute("SELECT payload FROM queue_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
    if not r or not r["payload"]["items"]:
        return None
    top = r["payload"]["items"][0]
    if top["next_step"] == "monitor" or not top["suggested_crew"]:
        return None
    try:
        c = create(conn, top["dma_id"], owner="coordinator_night", actor="coordinator_night",
                   actor_role="coordinator", note=f"Demo case: opened from queue rank #1 ({top['pattern']})")
    except CaseError:
        conn.rollback()
        return None
    c = transition(conn, c["case_id"], "assign", "coordinator_night", actor_role="coordinator",
                   note=f"Confirmed suggested crew {top['suggested_crew']}: {top['next_step'].replace('_', ' ')}")
    lead = c["assigned_role"] or "crew_lead"
    return transition(conn, c["case_id"], "acknowledge", lead, actor_role="crew_lead",
                      note="Acknowledged by crew lead (demo)")
