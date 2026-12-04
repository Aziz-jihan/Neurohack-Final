"""R2 Hydraulic / stress role.

Question it answers: "Is the network under pressure stress here, and can we trust the feed?"

Signals:
  * low-pressure events: severity, and whether active (open or ended < 6 h ago) or recent (< 24 h)
  * pressure vs demand: a pressure drop while demand is normal points at the network;
    a drop during a demand surge has a demand explanation (recorded as an alternative)
  * open operational work orders (suspected leak / pressure survey) and their age
Freshness comes from the sensor feed status (live / stale / offline). When a feed is stale
or offline the role keeps the LAST KNOWN readings with their ORIGINAL timestamps, lowers its
confidence and says so. It never invents a current reading.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.analysis.features import MetricFeatures
from app.analysis.snapshot import Snapshot
from app.config import settings
from app.roles.base import RoleOutput, clip01

ROLE = "hydraulic"
VERSION = "hydraulic-1.0.0"
SEVERITY_W = {"low": 0.35, "medium": 0.65, "high": 1.0}
WO_TYPES = {"suspected_leak", "pressure_survey"}
OPEN_WO = {"open", "assigned", "in_progress", "escalated"}


def _iso(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def feed_state(snapshot: Snapshot, dma_id: str) -> dict:
    """Sensor status for a DMA. Explicit sensor_status rows (Scenario C) win; otherwise the
    feed_status carried on the DMA's pressure events. No sensor at all = not instrumented."""
    sensors = snapshot.sensors.get(dma_id, [])
    if sensors:
        items = [{"sensor_id": s["sensor_id"], "status": s["feed_status"], "last_live_at": s["last_live_at"]}
                 for s in sensors]
    else:
        by_sensor: dict[str, dict] = {}
        for e in snapshot.pressure_events.get(dma_id, []):
            if e["sensor_id"]:
                by_sensor[e["sensor_id"]] = {"sensor_id": e["sensor_id"], "status": e["feed_status"] or "live",
                                             "last_live_at": None}
        items = list(by_sensor.values())
    fresh = []
    for it in items:
        if it["status"] == "live":
            f = 1.0
        elif it["status"] == "stale":
            mins = ((snapshot.as_of - it["last_live_at"]).total_seconds() / 60) if it["last_live_at"] else 0
            f = max(0.25, 1 - mins / settings.stale_full_decay_minutes)
            it["minutes_since_live"] = round(mins)
        else:  # offline
            f = 0.0
            if it["last_live_at"]:
                it["minutes_since_live"] = round((snapshot.as_of - it["last_live_at"]).total_seconds() / 60)
        it["freshness"] = round(f, 2)
        fresh.append(f)
    return {"instrumented": bool(items), "sensors": items, "freshness": min(fresh) if fresh else 1.0}


def assess(snapshot: Snapshot, dma_id: str, f: MetricFeatures) -> RoleOutput:
    now = snapshot.as_of
    feed = feed_state(snapshot, dma_id)
    tags: list[str] = []

    events = []
    for e in snapshot.pressure_events.get(dma_id, []):
        end = e["ts_end"]
        if end is not None and end < now - timedelta(hours=24):
            continue
        active = end is None or end >= now - timedelta(hours=settings.low_pressure_window_hours)
        w = SEVERITY_W.get(e["severity"], 0.5) * (1.0 if active else 0.6)
        events.append((w, active, e))
    s_evt = max((w for w, _, _ in events), default=0.0)

    wos = [w for w in snapshot.work_orders.get(dma_id, []) if w["type"] in WO_TYPES and w["status"] in OPEN_WO]
    wo_ev = []
    s_wo = 0.0
    for w in wos:
        age_days = (now - w["opened_at"]).total_seconds() / 86400
        s_wo = max(s_wo, 0.5 + clip01(age_days / 30) * 0.5)
        wo_ev.append({"wo_id": w["wo_id"], "type": w["type"], "status": w["status"], "open_days": round(age_days, 1),
                      "sla_hours_remaining": w["sla_hours_remaining"], "assignee_role": w["assignee_role"]})

    score = 0.75 * s_evt + 0.25 * s_wo
    if events:
        tags.append("pressure_stress")
        tags.append("demand_driven_pressure_drop" if f.demand_surge else "pressure_drop_without_demand_rise")
    if wos:
        tags.append("open_work_order")

    if not feed["instrumented"]:
        tags.append("no_pressure_feed")
        confidence, freshness = 0.2, 1.0
    else:
        freshness = feed["freshness"]
        statuses = {s["status"] for s in feed["sensors"]}
        if "offline" in statuses:
            tags.append("feed_offline")
        if "stale" in statuses:
            tags.append("feed_stale")
        confidence = max(0.1, 0.85 * freshness)

    last = max((e for _, _, e in events), key=lambda e: e["ts_start"], default=None)
    if last is None and snapshot.pressure_events.get(dma_id):
        last = snapshot.pressure_events[dma_id][-1]
    evidence = {
        "low_pressure_events_24h": len(events),
        "active_low_pressure_events": sum(1 for _, a, _ in events if a),
        "events": [{"event_id": e["event_id"], "severity": e["severity"], "pressure_kpa": e["pressure_kpa"],
                    "ts_start": _iso(e["ts_start"]), "ts_end": _iso(e["ts_end"]), "active": a}
                   for _, a, e in events],
        # Last known reading with its ORIGINAL timestamp (never refreshed to look current).
        "last_known_pressure_kpa": last["pressure_kpa"] if last else None,
        "last_known_pressure_at": _iso(last["ts_start"]) if last else None,
        "sensor_feed": [{**s, "last_live_at": _iso(s["last_live_at"])} for s in feed["sensors"]],
        "consumption_change_pct": round(f.cons_dev_pct, 1) if f.current is not None else None,
        "open_work_orders": wo_ev,
        "global_ingest_status": snapshot.global_status,
        "components": {"pressure_events": round(s_evt, 2), "work_orders": round(s_wo, 2)},
    }
    return RoleOutput(ROLE, dma_id, score, confidence, freshness, tags, evidence, VERSION)


def run(snapshot: Snapshot, feats: dict[str, MetricFeatures]) -> dict[str, RoleOutput]:
    return {d: assess(snapshot, d, feats[d]) for d in snapshot.dmas}
