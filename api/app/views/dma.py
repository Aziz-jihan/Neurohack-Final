"""GET /api/dma/{id}: everything the evidence drawer needs for one DMA, from stored data only.

Built around the DMA's item in the current queue snapshot, so rank / priority / confidence always
match the queue the operator is looking at. Role evidence comes from the same role run. Cached in
Redis per (snapshot, DMA), so it can be served while Postgres is down.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import timedelta

from psycopg import Connection

from app import db
from app.analysis import features as feat
from app.analysis.snapshot import Snapshot
from app.cases import workflow as cases_wf
from app.config import settings
from app.ingest.normalize import parse_ts, redact_text
from app.ranking import queue as rq
from app.roles.base import ROLE_NAMES

TIGHT = 2.0  # baseline band = median ± 2 robust sigma


def _iso(t):
    return rq._iso(t)


def _cache_key(q: dict, dma_id: str) -> str:
    # computed_at too: snapshot ids restart after a reset
    return f"nh:dma:{settings.db_schema}:{q['snapshot_id']}:{q['computed_at']}:{dma_id}"


def cached(q: dict, dma_id: str) -> dict | None:
    raw = rq.redis_call(lambda r: r.get(_cache_key(q, dma_id)))
    return json.loads(raw) if raw else None


def _cache_put(q: dict, dma_id: str, body: dict) -> None:
    rq.redis_call(lambda r: r.set(_cache_key(q, dma_id), json.dumps(body, default=str), ex=3600))


def _metrics(conn: Connection, dma_id: str, as_of) -> list[dict]:
    return conn.execute(
        """SELECT dma_id, ts, metered_consumption_kl AS consumption, night_flow_kl_h AS night_flow,
                  inflow_kl AS inflow, apparent_loss_kl AS loss, quality_flags AS flags, origin
           FROM dma_metrics WHERE dma_id=%s AND ts <= %s ORDER BY ts""", (dma_id, as_of)).fetchall()


def _baseline(rows: list[dict], overlays: list[dict], dma: dict, as_of) -> dict | None:
    """The same robust baseline R1 used (features.compute), shown as a band."""
    s = Snapshot(as_of=as_of, dmas={dma["dma_id"]: dma}, metrics={dma["dma_id"]: rows},
                 overlays={dma["dma_id"]: overlays})
    f = feat.compute(s, dma["dma_id"])
    if f.nf_median is None:
        return None
    end = f.current_ts.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=settings.recent_days)
    return {"median": round(f.nf_median, 3), "low": round(f.nf_median - TIGHT * f.nf_sigma, 3),
            "high": round(f.nf_median + TIGHT * f.nf_sigma, 3), "sigma": round(f.nf_sigma, 3),
            "band": f"median ± {TIGHT:g} robust sigma (1.4826 × MAD)",
            "window_start": _iso(end - timedelta(days=settings.baseline_days)), "window_end": _iso(end),
            "days": f.baseline_n, "generated_share": f.baseline_generated_share}


def _clusters(reports: list[dict], as_of) -> list[dict]:
    window_start = as_of - timedelta(hours=settings.report_window_hours)
    groups: dict[str, list[dict]] = {}
    for r in reports:
        groups.setdefault(r["cluster_id"] or r["report_id"], []).append(r)
    out = []
    for cid, rs in groups.items():
        rs.sort(key=lambda r: r["ts"])
        langs = Counter(r["lang_detected"] or r["lang_label"] for r in rs)
        out.append({
            "cluster_id": cid, "size": len(rs), "sample_text": redact_text(rs[0]["text"]),
            "lang": langs.most_common(1)[0][0], "languages": dict(langs),
            "landmarks": sorted({r["landmark"] for r in rs if r["landmark"]}),
            "channels": dict(Counter(r["channel"] for r in rs)),
            "categories": dict(Counter(r["category"] for r in rs if r["category"])),
            "first_at": _iso(rs[0]["ts"]), "last_at": _iso(rs[-1]["ts"]),
            "in_window": rs[-1]["ts"] >= window_start, "report_ids": [r["report_id"] for r in rs],
        })
    out.sort(key=lambda c: (not c["in_window"], -c["size"], c["first_at"]))
    return out


def build(dma_id: str) -> dict:
    """Raises LookupError (no queue / no data) or KeyError (unknown DMA). Cache first: works with the DB down."""
    q = rq.get_queue()
    item = next((i for i in q["items"] if i["dma_id"] == dma_id), None)
    if item is None:
        raise KeyError(dma_id)
    hit = cached(q, dma_id)
    if hit:
        return {**hit, "served_from": "cache"}
    with db.connect() as conn:
        body = _from_db(conn, q, item, dma_id)
    _cache_put(q, dma_id, body)
    return {**body, "served_from": "db"}


def _from_db(conn: Connection, q: dict, item: dict, dma_id: str) -> dict:
    as_of = parse_ts(q["data_as_of"])
    dma = conn.execute("SELECT dma_id, name, zone_code, centroid_lat, centroid_lon, population_est, pipe_km_est, "
                       "parent_dma_id, geometry FROM dma WHERE dma_id=%s", (dma_id,)).fetchone()
    outs = {r["role"]: r for r in conn.execute(
        "SELECT role, score, confidence, freshness, pattern_tags, evidence, model_version FROM role_outputs "
        "WHERE run_id=%s AND dma_id=%s", (q["run_id"], dma_id)).fetchall()}
    roles = {}
    for r in ROLE_NAMES:
        base = dict(item["roles"].get(r, {}))
        o = outs.get(r)
        base["evidence"] = o["evidence"] if o else {}
        base["model_version"] = o["model_version"] if o else None
        roles[r] = base

    rows = _metrics(conn, dma_id, as_of)
    overlays = conn.execute("SELECT dma_id, ts, flags, origin FROM dma_quality_overlay WHERE dma_id=%s AND ts <= %s "
                            "ORDER BY ts", (dma_id, as_of)).fetchall()
    reports = conn.execute("SELECT * FROM citizen_reports WHERE dma_resolved=%s AND ts <= %s ORDER BY ts",
                           (dma_id, as_of)).fetchall()
    wos = conn.execute("SELECT * FROM work_orders WHERE dma_id=%s ORDER BY opened_at", (dma_id,)).fetchall()
    hist = conn.execute("SELECT wo_id, at, changes, origin FROM work_order_history WHERE wo_id = ANY(%s) ORDER BY id",
                        ([w["wo_id"] for w in wos],)).fetchall()
    cases = cases_wf.list_cases(conn, dma_id=dma_id)
    open_case = next((c for c in cases if c["status"] in cases_wf.OPEN), None)
    if open_case:
        open_case["audit"] = cases_wf.audit(conn, open_case["case_id"])

    hyd = roles["hydraulic"]["evidence"]
    imp = roles["impact"]["evidence"]
    body = {
        **{k: v for k, v in item.items() if k != "roles"},
        "roles": roles,
        "snapshot_id": q["snapshot_id"], "run_id": q["run_id"], "ranker_weights": q.get("ranker_weights"),
        "dma": {k: dma[k] for k in ("zone_code", "centroid_lat", "centroid_lon", "population_est", "pipe_km_est",
                                    "parent_dma_id")},
        "geometry": dma["geometry"],
        "series": {
            "night_flow": [{"t": _iso(r["ts"]), "value": r["night_flow"], "origin": r["origin"], "flags": r["flags"]}
                           for r in rows],
            "daily": [{"t": _iso(r["ts"]), "night_flow_kl_h": r["night_flow"], "inflow_kl": r["inflow"],
                       "metered_consumption_kl": r["consumption"], "apparent_loss_kl": r["loss"],
                       "origin": r["origin"], "flags": r["flags"]} for r in rows],
            "baseline": _baseline(rows, overlays, dma, as_of),
            "quality_overlays": [{"t": _iso(o["ts"]), "flags": o["flags"], "origin": o["origin"]} for o in overlays],
            "units": {"night_flow": "kL/h (daily minimum night flow)", "daily": "kL/day"},
        },
        "reports": {
            "window_hours": settings.report_window_hours,
            "clusters": _clusters(reports, as_of),
            "items": [{"report_id": r["report_id"], "ts": _iso(r["ts"]), "channel": r["channel"],
                       "text": redact_text(r["text"]), "lang_label": r["lang_label"], "lang_detected": r["lang_detected"],
                       "landmark": r["landmark"], "cluster_id": r["cluster_id"], "category": r["category"],
                       "resolution_method": r["resolution_method"], "duplicate_of": r["duplicate_of"]}
                      for r in reports[-50:]],
        },
        "critical_sites": [{"type": s["type"], "name": s["name"], "distance_m": s["distance_m"], "in_dma": s["in_dma"],
                            "site_id": s["site_id"]} for s in imp.get("critical_sites", [])],
        "sensors": [{"sensor": s["sensor_id"], "status": s["status"], "last_live_at": s.get("last_live_at"),
                     "minutes_since_live": s.get("minutes_since_live"), "freshness": s.get("freshness")}
                    for s in hyd.get("sensor_feed", [])],
        "last_known_pressure": {"kpa": hyd.get("last_known_pressure_kpa"), "at": hyd.get("last_known_pressure_at")},
        "work_orders": [{**{k: (_iso(v) if hasattr(v, "strftime") else v) for k, v in w.items()
                            if k not in ("updated_at",)},
                         "notes": redact_text(w["notes"]) if w["notes"] else None,
                         "history": [{"at": _iso(h["at"]), "changes": h["changes"], "origin": h["origin"]}
                                     for h in hist if h["wo_id"] == w["wo_id"]]} for w in wos],
        "case": open_case, "past_cases": [c["case_id"] for c in cases if c["status"] not in cases_wf.OPEN],
    }
    return json.loads(json.dumps(body, default=str))


def explain(detail: dict, lang: str) -> dict:
    """Phase 9: EN / Bangla template explanation, built only from evidence fields (see app.explain.templates)."""
    from app.explain import templates
    return templates.build(detail, lang)


def _report_clusters(conn) -> list[dict]:
    """Citizen reports in the report window before the data clock, grouped per area and place: raw count and
    distinct complaints (R3 clusters). Placed at the report's own point, else its landmark, else the area centre."""
    r = conn.execute("SELECT as_of FROM role_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    if not r:
        return []
    rows = conn.execute(
        """SELECT cr.dma_resolved AS dma_id, COALESCE(lm.landmark, cr.landmark) AS place,
                  AVG(COALESCE(cr.lat, lm.lat, d.centroid_lat)) AS lat, AVG(COALESCE(cr.lon, lm.lon, d.centroid_lon)) AS lon,
                  COUNT(*) AS raw, COUNT(DISTINCT COALESCE(cr.cluster_id, cr.report_id)) AS distinct_complaints,
                  MIN(cr.ts) AS first_at, MAX(cr.ts) AS last_at
           FROM citizen_reports cr
           JOIN dma d ON d.dma_id = cr.dma_resolved
           LEFT JOIN landmarks lm ON lm.dma_id = cr.dma_resolved AND lm.landmark = cr.landmark
           WHERE cr.ts > %s - make_interval(hours => %s) AND cr.ts <= %s
           GROUP BY cr.dma_resolved, COALESCE(lm.landmark, cr.landmark)
           ORDER BY raw DESC""",
        (r["as_of"], settings.report_window_hours, r["as_of"])).fetchall()
    z = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731  (stored UTC)
    return [{**dict(x), "lat": round(x["lat"], 5), "lon": round(x["lon"], 5), "first_at": z(x["first_at"]),
             "last_at": z(x["last_at"])} for x in rows]


def map_layer() -> dict:
    """Areas (centroid + polygon or null) and critical sites, for the map. The last good copy is kept in Redis
    and memory (app.lastgood), so the map still draws while Postgres is down."""
    from app import lastgood

    def fn():
        with db.connect() as conn:
            dmas = conn.execute("SELECT dma_id, name, zone_code, centroid_lat, centroid_lon, population_est, geometry "
                                "FROM dma ORDER BY dma_id").fetchall()
            sites = conn.execute("SELECT site_id, name, site_type, dma_id, lat, lon FROM critical_sites "
                                 "ORDER BY site_id").fetchall()
            clusters = _report_clusters(conn)
        return {"dmas": [dict(d) for d in dmas], "critical_sites": [{**dict(s), "type": s["site_type"]} for s in sites],
                "report_clusters": clusters, "served_from": "db"}
    return json.loads(json.dumps(lastgood.read("map", fn), default=str))
