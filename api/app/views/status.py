"""GET /api/status: is the picture the operator sees current and complete?

Each part is gathered on its own, so a down dependency shows up as a problem in the answer instead
of failing the whole endpoint.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app import db, lastgood
from app.cases import workflow as cases_wf
from app.config import settings
from app.health import check_db, check_redis
from app.ranking import client, queue as rq
from app.roles.base import ROLE_NAMES

SOURCE_TABLES = {  # source -> (table, newest-data-time expression)
    "dma_metrics": ("dma_metrics", "max(ts)"),
    "citizen_reports": ("citizen_reports", "max(ts)"),
    "pressure_events": ("pressure_events", "max(greatest(ts_start, coalesce(ts_end, ts_start)))"),
    "work_orders": ("work_orders", "max(opened_at)"),
}


def _iso(t):
    return rq._iso(t)


def _role_health(conn, run: dict) -> dict:
    out = {}
    fresh = {r["role"]: r for r in conn.execute(
        """SELECT role, count(*) FILTER (WHERE freshness < 1) AS not_fresh, count(*) AS n
           FROM role_outputs WHERE run_id=%s GROUP BY role""", (run["run_id"],)).fetchall()}
    for r in ROLE_NAMES:
        raw = run["role_status"].get(r, "unavailable")
        st = "ok" if raw == "ok" else "unavailable"
        note = None
        if st == "ok" and fresh.get(r, {}).get("not_fresh"):
            st, note = "degraded", f"{fresh[r]['not_fresh']} DMA(s) with stale/offline input"
        elif st == "unavailable":
            note = raw
        out[r] = {"status": st, "raw_status": raw, "last_run_at": _iso(run["finished_at"] or run["started_at"]),
                  "note": note}
    return out


def _feeds(conn, run_id: int) -> list[dict]:
    out = []
    for r in conn.execute("""SELECT dma_id, role, evidence FROM role_outputs
                             WHERE run_id=%s AND role IN ('hydraulic','temporal') ORDER BY dma_id, role""",
                          (run_id,)).fetchall():
        ev = r["evidence"]
        if r["role"] == "hydraulic":
            for s in ev.get("sensor_feed", []):
                out.append({"dma_id": r["dma_id"], "feed": "pressure", "sensor": s["sensor_id"], "status": s["status"],
                            "last_live_at": s.get("last_live_at"), "minutes_since_live": s.get("minutes_since_live"),
                            "freshness": s.get("freshness")})
        else:
            flags = ev.get("data_flags", ["ok"])
            out.append({"dma_id": r["dma_id"], "feed": "dma_metrics", "sensor": None,
                        "status": "stale" if "stale" in flags else ("estimated" if "estimated" in flags else "live"),
                        "last_data_day": ev.get("current_day"), "flags": flags,
                        "freshness": 1.0 if flags == ["ok"] else None})
    return out


def _sources(conn) -> list[dict]:
    out = []
    runs = {r["source"]: r for r in conn.execute(
        """SELECT DISTINCT ON (source) source, file_name, origin, accepted, rejected, finished_at
           FROM ingest_runs ORDER BY source, run_id DESC""").fetchall()}
    rej24 = {r["source"]: r["n"] for r in conn.execute(
        "SELECT source, count(*) AS n FROM ingest_rejections WHERE rejected_at > now() - interval '24 hours' "
        "GROUP BY source").fetchall()}
    for src, run in sorted(runs.items()):
        item = {"source": src, "last_ingest_at": _iso(run["finished_at"]), "last_file": run["file_name"],
                "last_origin": run["origin"], "last_accepted": run["accepted"], "last_rejected": run["rejected"],
                "rejected_last_24h": rej24.get(src, 0)}
        if src in SOURCE_TABLES:
            table, expr = SOURCE_TABLES[src]
            item["newest_data_at"] = _iso(conn.execute(f"SELECT {expr} AS t FROM {table}").fetchone()["t"])
        out.append(item)
    return out


def build() -> dict:
    now = _iso(datetime.now(UTC))
    deps = {"db": check_db(), "redis": check_redis(), "ranker": client.health()}
    body: dict = {
        "computed_at": now, "api_version": settings.api_version, "policy_version": settings.policy_version,
        "model_version": settings.model_version, "dependencies": deps, "problems": [],
    }
    try:
        q = rq.get_queue()
        body.update(data_as_of=q["data_as_of"], last_refresh=q["computed_at"], snapshot_id=q["snapshot_id"],
                    queue_served_from=q.get("served_from"), ranker_mode=q["ranker_mode"],
                    ranker_version=q["ranker_version"], ranker_error=q.get("ranker_error"),
                    degraded_dmas=q["degraded_dmas"], banners=q["banners"])
    except Exception as exc:  # noqa: BLE001
        body.update(data_as_of=None, ranker_mode="fallback" if not deps["ranker"]["ok"] else "model",
                    degraded_dmas=[], banners=[])
        body["problems"].append(f"queue unavailable ({type(exc).__name__})")
    body["ranker"] = {"mode": body["ranker_mode"], "service_ok": deps["ranker"]["ok"],
                      "service_version": deps["ranker"].get("model_version"),
                      "fallback_version": client.FALLBACK_VERSION, "timeout_ms": settings.ranker_timeout_ms}
    db_part = ("roles", "feeds", "sources", "global_ingest_status", "cases", "open_cases")
    try:
        with db.connect() as conn:
            run = conn.execute("SELECT * FROM role_runs ORDER BY run_id DESC LIMIT 1").fetchone()
            body["roles"] = _role_health(conn, run) if run else {r: {"status": "unavailable", "note": "no run yet"}
                                                               for r in ROLE_NAMES}
            body["feeds"] = _feeds(conn, run["run_id"]) if run else []
            body["sources"] = _sources(conn)
            gs = conn.execute("SELECT value FROM feed_state WHERE key='global_ingest_status'").fetchone()
            body["global_ingest_status"] = gs["value"] if gs else {"status": "ok"}
            body["cases"] = {r["status"]: r["n"] for r in conn.execute(
                "SELECT status, count(*) AS n FROM cases GROUP BY status ORDER BY status").fetchall()}
            body["open_cases"] = sum(v for k, v in body["cases"].items() if k in cases_wf.OPEN)
        lastgood.put("status_db_part", {k: body[k] for k in db_part})
    except Exception as exc:  # noqa: BLE001
        body["problems"].append(f"database unavailable ({type(exc).__name__}); read-only: showing the last saved "
                                "picture, changes are paused")
        last = lastgood.get("status_db_part")
        if last:
            body.update(last[0])
            body["db_part_served_from"] = last[1]
        body.setdefault("roles", {})
        body.setdefault("feeds", [])
        body.setdefault("sources", [])
    if not deps["redis"]["ok"]:
        body["problems"].append("redis unavailable: queue served from the database")
    if not deps["ranker"]["ok"]:
        body["problems"].append("ranker service unavailable: fallback ranking")
    body["read_only"] = not deps["db"]["ok"]
    body["status"] = "ok" if not body["problems"] and not body.get("degraded_dmas") else "degraded"
    return body
