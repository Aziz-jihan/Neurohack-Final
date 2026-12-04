"""Runs the four intelligence roles over a snapshot.

Each role runs in isolation: if one fails (or is disabled for the resilience demo) the
others still produce output and the failure is recorded, so fusion can fuse what is left.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from prometheus_client import Counter, Histogram
from psycopg import Connection
from psycopg.types.json import Jsonb

from app import db
from app.analysis import features as feat
from app.analysis import snapshot as snap
from app.config import settings
from app.fusion.policy import FusionResult, fuse
from app.roles import hydraulic, impact, reports, temporal
from app.roles.base import ROLE_NAMES, RoleOutput

log = logging.getLogger("roles")
ROLE_SECONDS = Histogram("role_run_seconds", "Role run time", ["role"])
ROLE_FAILURES = Counter("role_failures_total", "Role failures", ["role"])
FUSION_DECISIONS = Counter("fusion_decisions_total", "Fused decisions", ["pattern", "review_required"])


@dataclass
class RoleRun:
    as_of: datetime
    outputs: dict[str, dict[str, RoleOutput]] = field(default_factory=dict)   # role -> dma -> output
    status: dict[str, str] = field(default_factory=dict)                     # role -> ok | disabled | failed: ...
    report_annotations: list[dict] = field(default_factory=list)
    fusion: dict[str, FusionResult] = field(default_factory=dict)            # dma -> fused decision
    run_id: int | None = None

    def for_dma(self, dma_id: str) -> dict[str, RoleOutput]:
        return {r: o[dma_id] for r, o in self.outputs.items() if dma_id in o}

    @property
    def unresolved_reports(self) -> list[dict]:
        return [{"report_id": a["report_id"], "method": a["resolution_method"], "note": a["resolution_note"],
                 "landmark": a["landmark"], "text": a["text"]}
                for a in self.report_annotations if not a["dma_resolved"]]


def disabled() -> set[str]:
    return {r.strip() for r in settings.disabled_roles.split(",") if r.strip()}


def run_roles(s: snap.Snapshot) -> RoleRun:
    run = RoleRun(as_of=s.as_of)
    feats = feat.compute_all(s)
    steps = {
        "temporal": lambda: temporal.run(s, feats),
        "hydraulic": lambda: hydraulic.run(s, feats),
        "reports": lambda: reports.run(s),
        "impact": lambda: impact.run(s),
    }
    off = disabled()
    for role in ROLE_NAMES:
        if role in off:
            run.status[role] = "disabled"
            continue
        t0 = time.perf_counter()
        try:
            out = steps[role]()
            if role == "reports":
                out, run.report_annotations = out
            run.outputs[role] = out
            run.status[role] = "ok"
        except Exception as exc:  # noqa: BLE001 - one role must never take the others down
            ROLE_FAILURES.labels(role).inc()
            run.status[role] = f"failed: {type(exc).__name__}: {exc}"[:200]
            log.exception(json.dumps({"event": "role_failed", "role": role}))
        finally:
            ROLE_SECONDS.labels(role).observe(time.perf_counter() - t0)
    for d, meta in s.dmas.items():
        run.fusion[d] = fuse(d, run.for_dma(d), run.status, meta.get("name") or "", s.as_of)
    return run


def persist(conn: Connection, run: RoleRun) -> int:
    summary = {"dmas": len(next(iter(run.outputs.values()), {})), "unresolved_reports": len(run.unresolved_reports)}
    run_id = conn.execute(
        "INSERT INTO role_runs (as_of, model_version, role_status, summary) VALUES (%s, %s, %s, %s) RETURNING run_id",
        (run.as_of, settings.model_version, Jsonb(run.status), Jsonb(summary))).fetchone()["run_id"]
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO role_outputs (run_id, role, dma_id, score, confidence, freshness, pattern_tags,
                                         evidence, model_version) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(run_id, o.role, o.dma_id, o.score, o.confidence, o.freshness, o.pattern_tags,
              Jsonb(o.evidence), o.model_version) for outs in run.outputs.values() for o in outs.values()])
        if run.report_annotations:
            cur.executemany(
                """UPDATE citizen_reports SET lang_detected=%s, dma_resolved=%s, resolution_method=%s,
                          cluster_id=%s, category=%s WHERE report_id=%s""",
                [(a["lang_detected"], a["dma_resolved"], a["resolution_method"], a["cluster_id"], a["category"],
                  a["report_id"]) for a in run.report_annotations])
        cur.executemany(
            """INSERT INTO fusion_results (run_id, dma_id, pattern, next_step, confidence, review_required, priority,
                                           degraded, frozen_at, rules_fired, result, policy_version)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(run_id, f.dma_id, f.pattern, f.next_step, f.confidence, f.review_required, f.priority, f.degraded,
              f.frozen_at, f.rules_fired, Jsonb(f.to_dict()), f.policy_version) for f in run.fusion.values()])
    for f in run.fusion.values():
        FUSION_DECISIONS.labels(f.pattern, str(f.review_required).lower()).inc()
        log.info(json.dumps({"event": "fusion_decision", "run_id": run_id, "dma_id": f.dma_id, "pattern": f.pattern,
                             "rules_fired": f.rules_fired, "confidence": f.confidence,
                             "review_required": f.review_required, "degraded": f.degraded,
                             "policy_version": f.policy_version}))
    conn.execute("UPDATE role_runs SET finished_at=now() WHERE run_id=%s", (run_id,))
    conn.commit()
    run.run_id = run_id
    log.info(json.dumps({"event": "roles_run", "run_id": run_id, "as_of": run.as_of.isoformat(),
                         "status": run.status, **summary}))
    return run_id


def analyze(conn: Connection | None = None, as_of: datetime | None = None) -> RoleRun:
    own = conn is None
    conn = conn or db.connect()
    try:
        run = run_roles(snap.load(conn, as_of))
        persist(conn, run)
        return run
    finally:
        if own:
            conn.close()


def latest(conn: Connection, dma_id: str | None = None) -> dict | None:
    r = conn.execute("SELECT * FROM role_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    if not r:
        return None
    sql = "SELECT role, dma_id, score, confidence, freshness, pattern_tags, evidence, model_version FROM role_outputs WHERE run_id=%s"
    args: list = [r["run_id"]]
    if dma_id:
        sql += " AND dma_id=%s"
        args.append(dma_id)
    rows = conn.execute(sql + " ORDER BY dma_id, role", args).fetchall()
    by_dma: dict[str, dict] = {}
    for o in rows:
        by_dma.setdefault(o["dma_id"], {})[o["role"]] = {k: v for k, v in o.items() if k not in ("dma_id",)}
    fsql = "SELECT dma_id, result FROM fusion_results WHERE run_id=%s"
    fargs: list = [r["run_id"]]
    if dma_id:
        fsql += " AND dma_id=%s"
        fargs.append(dma_id)
    fused = {x["dma_id"]: x["result"] for x in conn.execute(fsql, fargs).fetchall()}
    for d, f in fused.items():
        by_dma.setdefault(d, {})["fusion"] = f
    return {"run_id": r["run_id"], "as_of": r["as_of"], "role_status": r["role_status"],
            "summary": r["summary"], "policy_version": settings.policy_version, "dmas": by_dma}
