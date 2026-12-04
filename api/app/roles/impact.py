"""R4 Impact & constraints role.

Question it answers: "If something is wrong here, who is hurt, how urgent is it, and can
we actually send anyone?"

  * critical sites (hospital, clinic, school) in the DMA or within the configured radius of
    its centroid, weighted by type
  * population served (relative to the largest DMA)
  * SLA urgency from open work orders (sla_hours_remaining, priority hint)
  * crew availability at as_of (status, shift window, skill = crew_type, home zone)
Impact never says there IS a problem; it says how much a problem here would matter.
"""

from __future__ import annotations

from app.analysis.snapshot import Snapshot
from app.config import settings
from app.roles.base import RoleOutput, clip01
from app.roles.reports import haversine_m

ROLE = "impact"
VERSION = "impact-1.0.0"
SITE_W = {"hospital": 0.9, "clinic": 0.8, "school": 0.6, "other": 0.3}
OPEN_WO = {"open", "assigned", "in_progress", "escalated"}
SLA_HORIZON_H = 72.0


def crew_availability(crews: list[dict], as_of) -> list[dict]:
    """Crews as seen at `as_of`: available = status 'available' AND inside the shift window."""
    out = []
    for c in crews:
        on_shift = c["shift_start"] <= as_of <= c["shift_end"]
        out.append({"crew_id": c["crew_id"], "crew_name": c.get("crew_name"), "crew_type": c["crew_type"],
                    "status": c["status"], "shift": c.get("shift"), "on_shift": on_shift,
                    "available": c["status"] == "available" and on_shift,
                    "base_zone_code": c["base_zone_code"], "max_jobs_per_shift": c["max_jobs_per_shift"],
                    "assignee_role": c["assignee_role"]})
    return out


def crews_at(snapshot: Snapshot) -> list[dict]:
    return crew_availability(snapshot.crews, snapshot.as_of)


def assess(snapshot: Snapshot, dma_id: str, max_pop: int, crews: list[dict]) -> RoleOutput:
    dma = snapshot.dmas[dma_id]
    sites = []
    for s in snapshot.sites:
        dist = haversine_m(s["lat"], s["lon"], dma["centroid_lat"], dma["centroid_lon"])
        if s["dma_id"] == dma_id or dist <= settings.critical_site_radius_m:
            sites.append({"site_id": s["site_id"], "name": s["name"], "type": s["site_type"],
                          "distance_m": round(dist), "in_dma": s["dma_id"] == dma_id})
    miss = 1.0
    for s in sites:
        miss *= 1 - SITE_W.get(s["type"], 0.3)
    s_sites = 1 - miss
    s_pop = (dma["population_est"] or 0) / max_pop if max_pop else 0.0

    wos, sla = [], 0.0
    for w in snapshot.work_orders.get(dma_id, []):
        if w["status"] not in OPEN_WO:
            continue
        u = 0.0
        if w["sla_hours_remaining"] is not None:
            u = clip01(1 - w["sla_hours_remaining"] / SLA_HORIZON_H)
        if w["priority_hint"] == "high":
            u = clip01(u + 0.15)
        sla = max(sla, u)
        wos.append({"wo_id": w["wo_id"], "type": w["type"], "priority_hint": w["priority_hint"],
                    "sla_hours_remaining": w["sla_hours_remaining"], "urgency": round(u, 2)})

    available = [c for c in crews if c["available"]]
    nearby = [c["crew_id"] for c in available if c["base_zone_code"] == dma["zone_code"]]
    score = 0.65 * s_sites + 0.35 * s_pop
    tags = []
    if any(s["type"] in ("hospital", "clinic") for s in sites):
        tags.append("health_site_nearby")
    if any(s["type"] == "school" for s in sites):
        tags.append("school_nearby")
    if sla >= 0.5:
        tags.append("sla_at_risk")
    if not available:
        tags.append("no_crew_available")
    evidence = {
        "critical_sites": sites, "population_est": dma["population_est"],
        "sla_urgency": round(sla, 2), "open_work_orders": wos,
        "crews_available": [c["crew_id"] for c in available],
        "crews_available_detail": [{k: c[k] for k in ("crew_id", "crew_type", "base_zone_code", "max_jobs_per_shift")}
                                   for c in available],
        "crews_in_home_zone": nearby,
        "components": {"critical_sites": round(s_sites, 2), "population": round(s_pop, 2)},
    }
    return RoleOutput(ROLE, dma_id, score, 0.9, 1.0, tags, evidence, VERSION)


def run(snapshot: Snapshot) -> dict[str, RoleOutput]:
    max_pop = max((d["population_est"] or 0 for d in snapshot.dmas.values()), default=0)
    crews = crews_at(snapshot)
    return {d: assess(snapshot, d, max_pop, crews) for d in snapshot.dmas}
