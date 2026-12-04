"""The ranked queue: rank fused items, freeze stale ranks, suggest crews, store and cache.

    rerank(conn)          roles -> fusion -> rank -> snapshot   (after every ingest / replay / reset)
    rerank_from_db(conn)  rank the newest stored fusion run again (ranker came back / went away)
    get_queue()           Redis cache -> newest DB snapshot -> compute; re-checks the ranker now and then

Rank freezing: a DMA whose inputs are stale/offline (fusion `degraded`, `frozen_at`) keeps the
priority it had in the newest snapshot where it was NOT degraded, so delayed data can neither
push it up nor bury it. The live value is still shown (`priority_live`).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, datetime

import redis
from psycopg import Connection
from psycopg.types.json import Jsonb

from app import db
from app.analysis import engine
from app.analysis import snapshot as snap
from app.cases import workflow as cases_wf
from app.config import settings
from app.resilience import REDIS
from app.ranking import client, crews as crew_mod
from app.roles.impact import crew_availability

log = logging.getLogger("ranking")
REVIEW_FALLBACK = "Ranking service unavailable: fallback ranking in use, human review required."


def _iso(t) -> str | None:
    if t is None or isinstance(t, str):
        return t
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _last_good(conn: Connection, dma_id: str) -> dict | None:
    return conn.execute(
        """SELECT qi.priority, qi.rank, qs.snapshot_id, qs.data_as_of
           FROM queue_items qi JOIN queue_snapshots qs USING (snapshot_id)
           WHERE qi.dma_id=%s AND NOT qi.degraded ORDER BY qi.snapshot_id DESC LIMIT 1""", (dma_id,)).fetchone()


def build_queue(conn: Connection, fusion: dict[str, dict], crews: list[dict], dmas: dict[str, dict],
                role_status: dict[str, str], run_id: int | None, data_as_of) -> dict:
    """Pure-ish: reads earlier snapshots for freezing, writes nothing."""
    as_of = _iso(data_as_of)
    req = [{"dma_id": d, "factors": f["factors"]} for d, f in fusion.items()]
    error = None
    try:
        ranked, mode = client.rank_remote(req), "model"
    except client.RankerUnavailable as exc:
        ranked, mode, error = client.rank_local(req), "fallback", str(exc)
        log.warning(json.dumps({"event": "ranker_fallback", "error": error}))
    client.RANKER_MODE.set(1 if mode == "model" else 0)
    by = {x["dma_id"]: x for x in ranked["items"]}
    open_cases = cases_wf.open_cases_by_dma(conn)
    computed_at = _iso(datetime.now(UTC))

    items = []
    for d, f in fusion.items():
        live = by[d]["priority"]
        oc = open_cases.get(d)
        it = {
            "rank": None, "dma_id": d, "dma_name": f.get("dma_name") or dmas.get(d, {}).get("name"),
            "priority": live, "priority_live": live, "contributions": by[d].get("contributions", {}),
            "confidence": f["confidence"], "review_required": f["review_required"], "review_reasons": [],
            "pattern": f["pattern"], "next_step": f["next_step"], "headline": f["headline"],
            "factors": f["factors"], "roles": f["roles"], "caveats": list(f["caveats"]),
            "conflicts": f["conflicts"], "alternatives": f["alternatives"], "rules_fired": f["rules_fired"],
            "confidence_parts": f["confidence_parts"], "degraded": f["degraded"], "frozen_at": f["frozen_at"],
            "rank_frozen": False, "frozen_from": None,
            "case_id": oc and oc["case_id"],
            "case_status": oc and oc["status"], "case_owner": oc and oc["owner"],
            "case_assigned_to": oc and oc["assigned_to"], "case_wo_closed": bool(oc and oc["wo_closed"]),
            "suggested_crew": None, "crew_suggestion": None,
            "human_decides": f["human_decides"], "auto_dispatch": False,
            "model_version": settings.model_version, "policy_version": f["policy_version"],
            "ranker_mode": mode, "ranker_version": ranked["model_version"],
            "computed_at": computed_at, "data_as_of": as_of,
        }
        if oc and oc["wo_closed"]:
            it["caveats"].append(f"Linked work order {oc['linked_wo']} is closed: {oc['case_id']} is ready for a "
                                 "person to resolve.")
        if f["review_required"]:
            it["review_reasons"].append("fusion: " + (", ".join(f["rules_fired"]) or "low confidence"))
        if f["degraded"]:
            prev = _last_good(conn, d)
            if prev:
                it.update(priority=prev["priority"], rank_frozen=True,
                          frozen_from={"snapshot_id": prev["snapshot_id"], "rank": prev["rank"],
                                       "data_as_of": _iso(prev["data_as_of"]), "priority": prev["priority"]})
                it["caveats"].append(f"Rank frozen: priority {prev['priority']:.2f} kept from the last ranking with "
                                     f"live data (data as of {_iso(prev['data_as_of'])}); live value would be {live:.2f}.")
            else:
                it["caveats"].append("Rank would be frozen, but there is no earlier ranking with live data; "
                                     "showing the live value.")
        if mode == "fallback":
            it["review_required"] = True
            it["review_reasons"].append("ranker_fallback")
            it["caveats"].append(REVIEW_FALLBACK)
        items.append(it)

    items.sort(key=lambda x: (-x["priority"], -x["confidence"], x["dma_id"]))
    for i, it in enumerate(items, 1):
        it["rank"] = i
    crew_load = crew_mod.suggest(items, crews, {d: m.get("zone_code") for d, m in dmas.items()}, as_of, open_cases)

    degraded = [it["dma_id"] for it in items if it["degraded"]]
    banners = []
    if mode == "fallback":
        banners.append({"code": "ranker_fallback", "level": "warning",
                        "message": f"Ranking service unavailable ({error}). Using the built-in fallback formula; "
                                   "every item needs human review."})
    if degraded:
        banners.append({"code": "stale_data", "level": "warning", "dmas": degraded,
                        "message": f"Delayed data in {', '.join(degraded)}: confidence capped, rank frozen at the "
                                   "last ranking with live data, last known values keep their original timestamps."})
    down = {r: s for r, s in role_status.items() if s != "ok"}
    if down:
        banners.append({"code": "role_unavailable", "level": "warning", "roles": down,
                        "message": "Role(s) unavailable: " + ", ".join(down) + ". Queue fused from the remaining roles."})
    return {
        "data_as_of": as_of, "computed_at": computed_at, "run_id": run_id, "snapshot_id": None,
        "policy_version": settings.policy_version, "model_version": settings.model_version,
        "ranker_mode": mode, "ranker_version": ranked["model_version"], "ranker_error": error,
        "ranker_weights": ranked.get("weights"), "role_status": role_status,
        "degraded_dmas": degraded, "banners": banners, "auto_dispatch": False,
        "open_cases": len(open_cases),
        "items": items,
        "crews": [{**{k: c[k] for k in ("crew_id", "crew_name", "crew_type", "shift", "status", "on_shift",
                                         "available", "base_zone_code", "max_jobs_per_shift")},
                   "suggested_jobs": next((x["suggested_jobs"] for x in crew_load if x["crew_id"] == c["crew_id"]), [])}
                  for c in crews],
    }


def persist(conn: Connection, payload: dict) -> int:
    sid = conn.execute(
        """INSERT INTO queue_snapshots (run_id, data_as_of, ranker_mode, ranker_version, payload)
           VALUES (%s,%s,%s,%s,'{}') RETURNING snapshot_id""",
        (payload["run_id"], payload["data_as_of"], payload["ranker_mode"], payload["ranker_version"])
    ).fetchone()["snapshot_id"]
    payload["snapshot_id"] = sid
    conn.execute("UPDATE queue_snapshots SET payload=%s WHERE snapshot_id=%s", (Jsonb(payload), sid))
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO queue_items (snapshot_id, dma_id, rank, priority, priority_live, degraded, rank_frozen,
                                        suggested_crew) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(sid, i["dma_id"], i["rank"], i["priority"], i["priority_live"], i["degraded"], i["rank_frozen"],
              i["suggested_crew"]) for i in payload["items"]])
    conn.commit()
    log.info(json.dumps({"event": "queue_ranked", "snapshot_id": sid, "run_id": payload["run_id"],
                         "ranker_mode": payload["ranker_mode"], "data_as_of": payload["data_as_of"],
                         "degraded_dmas": payload["degraded_dmas"],
                         "top": [(i["dma_id"], i["priority"]) for i in payload["items"][:3]]}))
    return sid


# ---------- Redis cache ----------

def _key() -> str:
    return f"{settings.queue_cache_key}:{settings.db_schema}"


_REDIS_CLIENT: redis.Redis | None = None


def _redis() -> redis.Redis:
    global _REDIS_CLIENT
    if _REDIS_CLIENT is None:
        _REDIS_CLIENT = redis.Redis.from_url(settings.redis_url, socket_timeout=1, socket_connect_timeout=1)
    return _REDIS_CLIENT


def redis_call(fn, default=None):
    """Run fn(client) through the Redis breaker. The cache is optional: any failure returns `default`."""
    if not REDIS.allow():
        return default
    try:
        out = fn(_redis())
    except Exception as exc:  # noqa: BLE001
        REDIS.fail(exc)
        return default
    REDIS.ok()
    return out


def cache_set(payload: dict) -> bool:
    return bool(redis_call(lambda r: r.set(_key(), json.dumps(payload, default=str)), default=False))


def cache_get() -> dict | None:
    raw = redis_call(lambda r: r.get(_key()))
    return json.loads(raw) if raw else None


def cache_clear() -> None:
    redis_call(lambda r: r.delete(_key()))


# ---------- entry points ----------

def _finish(conn: Connection, payload: dict) -> dict:
    persist(conn, payload)
    cache_set(payload)
    return payload


def rerank(conn: Connection | None = None) -> tuple[engine.RoleRun, dict]:
    """Full refresh at the data clock: roles -> fusion -> ranking -> snapshot (+ cache)."""
    own = conn is None
    conn = conn or db.connect()
    try:
        cases_wf.sync_work_orders(conn)
        s = snap.load(conn)
        run = engine.run_roles(s)
        engine.persist(conn, run)
        payload = build_queue(conn, {d: f.to_dict() for d, f in run.fusion.items()},
                              crew_availability(s.crews, s.as_of), s.dmas, run.status, run.run_id, s.as_of)
        return run, _finish(conn, payload)
    finally:
        if own:
            conn.close()


def rerank_from_db(conn: Connection) -> dict:
    """Rank the newest stored fusion run again, without re-running the roles."""
    r = conn.execute("SELECT run_id, as_of, role_status FROM role_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    if not r:
        raise LookupError("no analysis run yet")
    cases_wf.sync_work_orders(conn)
    fusion = {x["dma_id"]: x["result"] for x in
              conn.execute("SELECT dma_id, result FROM fusion_results WHERE run_id=%s", (r["run_id"],)).fetchall()}
    crews = crew_availability(conn.execute("SELECT * FROM crews ORDER BY crew_id").fetchall(), r["as_of"])
    dmas = {x["dma_id"]: x for x in conn.execute("SELECT dma_id, name, zone_code FROM dma").fetchall()}
    return _finish(conn, build_queue(conn, fusion, crews, dmas, r["role_status"], r["run_id"], r["as_of"]))


def rerank_safe() -> dict:
    """Used after ingest/replay/reset: never fails the request that triggered it."""
    try:
        _, q = rerank()
        return {"rerank_triggered": True, "queue": summary(q)}
    except LookupError as exc:
        cache_clear()  # never keep serving a queue for data that is gone
        return {"rerank_triggered": False, "rerank_error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        log.exception(json.dumps({"event": "rerank_failed"}))
        return {"rerank_triggered": False, "rerank_error": f"{type(exc).__name__}"}


def refresh_safe() -> dict | None:
    """After a case change: rank the stored fusion run again so case_id / crew load show at once."""
    try:
        with db.connect() as conn:
            return summary(rerank_from_db(conn))
    except Exception:  # noqa: BLE001 - the case change itself already succeeded
        log.exception(json.dumps({"event": "queue_refresh_failed"}))
        return None


def seed_demo_case_safe(only_if_no_cases: bool = False) -> dict | None:
    """After reset: open the demo case on rank #1 (config `seed_demo_case`) and refresh the queue.
    `only_if_no_cases` (first `seed` on a new machine): do it only while the database has no case at all,
    so re-seeding never adds a second demo case or touches real work."""
    if not settings.seed_demo_case:
        return None
    try:
        with db.connect() as conn:
            if only_if_no_cases and conn.execute("SELECT 1 FROM cases LIMIT 1").fetchone():
                return None
            c = cases_wf.seed_demo_case(conn)
            if c:
                rerank_from_db(conn)
        return c and {"case_id": c["case_id"], "dma_id": c["dma_id"], "status": c["status"],
                      "owner": c["owner"], "assigned_to": c["assigned_to"], "assigned_role": c["assigned_role"],
                      "linked_wo": c["linked_wo"]}
    except Exception:  # noqa: BLE001
        log.exception(json.dumps({"event": "demo_case_failed"}))
        return None


def summary(q: dict) -> dict:
    return {"snapshot_id": q["snapshot_id"], "data_as_of": q["data_as_of"], "ranker_mode": q["ranker_mode"],
            "degraded_dmas": q["degraded_dmas"],
            "top": [{"rank": i["rank"], "dma_id": i["dma_id"], "priority": i["priority"], "pattern": i["pattern"],
                     "suggested_crew": i["suggested_crew"], "case_id": i["case_id"]} for i in q["items"][:3]]}


_check_lock = threading.Lock()
_last_check = 0.0


def _maybe_recheck_ranker(payload: dict) -> dict:
    """If the ranker came back (or went away) since this snapshot, rank the stored fusion run again.
    Throttled to once per `ranker_recheck_seconds`; never blocks other requests."""
    global _last_check
    if settings.ranker_recheck_seconds <= 0 or time.monotonic() - _last_check < settings.ranker_recheck_seconds:
        return payload
    if not _check_lock.acquire(blocking=False):
        return payload
    try:
        _last_check = time.monotonic()
        want = "model" if client.health()["ok"] else "fallback"
        if want == payload.get("ranker_mode"):
            return payload
        with db.connect() as conn:
            fresh = rerank_from_db(conn)
        log.info(json.dumps({"event": "ranker_mode_changed", "from": payload.get("ranker_mode"), "to": fresh["ranker_mode"]}))
        return {**fresh, "served_from": "rerank"}
    except Exception as exc:  # noqa: BLE001 - serving the existing snapshot is always fine
        log.warning(json.dumps({"event": "ranker_recheck_failed", "error": type(exc).__name__}))
        return payload
    finally:
        _check_lock.release()


def get_queue() -> dict:
    """Cache first (works with the DB down), then the newest DB snapshot, then compute."""
    payload = cache_get()
    if payload:
        payload["served_from"] = "cache"
    else:
        with db.connect() as conn:
            row = conn.execute("SELECT payload FROM queue_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
            if row:
                payload = {**row["payload"], "served_from": "db"}
                cache_set(row["payload"])
            else:
                has_run = conn.execute("SELECT 1 FROM role_runs LIMIT 1").fetchone()
                payload = rerank_from_db(conn) if has_run else rerank(conn)[1]
                payload["served_from"] = "computed"
    from app.resilience import DB
    return {**_maybe_recheck_ranker(payload), "read_only": DB.is_open}
