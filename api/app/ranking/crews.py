"""Greedy crew suggestion over the ranked queue.

Walks the queue from rank 1 down. For each item that needs field work, it suggests the best
available crew whose type can do the next step (config `crew_skills_for_step`), preferring
crews based in the DMA's zone, and never more jobs than `max_jobs_per_shift`.
It only SUGGESTS: nothing is assigned or dispatched until a human confirms (Phase 6 cases).
"""

from __future__ import annotations

from app.config import settings


def _cap(c: dict) -> int:
    return c["max_jobs_per_shift"] or 1


def suggest(items: list[dict], crews: list[dict], zones: dict[str, str | None], as_of: str) -> list[dict]:
    """Sets item["suggested_crew"] and item["crew_suggestion"] in place (items in rank order).
    Returns the per-crew load summary."""
    avail = [c for c in crews if c["available"]]
    load = {c["crew_id"]: [] for c in avail}
    for it in items:
        skills = settings.crew_skills_for_step.get(it["next_step"])
        if not skills:
            it["suggested_crew"] = None
            it["crew_suggestion"] = {"crew_id": None, "status": "not_needed",
                                     "reason": "No field action suggested for this pattern (monitor)."}
            continue
        zone = zones.get(it["dma_id"])
        cands = [c for c in avail if c["crew_type"] in skills and len(load[c["crew_id"]]) < _cap(c)]
        cands.sort(key=lambda c: (skills.index(c["crew_type"]), c["base_zone_code"] != zone,
                                  len(load[c["crew_id"]]), c["crew_id"]))
        if cands:
            c = cands[0]
            load[c["crew_id"]].append(it["dma_id"])
            slot = f"{len(load[c['crew_id']])}/{_cap(c)}"
            reason = (f"{c['crew_type']} crew on shift and available; job {slot} this shift"
                      + ("; based in this zone" if c["base_zone_code"] == zone else
                         f"; based in zone {c['base_zone_code']}"))
            if it.get("review_required"):
                reason += ". Item needs human review before any crew is committed"
            it["suggested_crew"] = c["crew_id"]
            it["crew_suggestion"] = {"crew_id": c["crew_id"], "crew_name": c.get("crew_name"),
                                     "crew_type": c["crew_type"], "slot": slot, "status": "suggested",
                                     "needs_human_confirmation": True, "reason": reason}
            continue
        it["suggested_crew"] = None
        it["crew_suggestion"] = {"crew_id": None, "status": "no_crew_available",
                                 "needs_human_confirmation": True, "reason": _why_none(skills, crews, load, as_of)}
    return [{"crew_id": c["crew_id"], "crew_type": c["crew_type"], "suggested_jobs": load[c["crew_id"]],
             "capacity": _cap(c)} for c in avail]


def _why_none(skills: list[str], crews: list[dict], load: dict[str, list], as_of: str) -> str:
    skilled = [c for c in crews if c["crew_type"] in skills]
    if not skilled:
        return f"No crew of type {' / '.join(skills)} exists."
    full = [c for c in skilled if c["available"] and len(load[c["crew_id"]]) >= _cap(c)]
    off = [c for c in skilled if not c["available"]]
    bits = [f"{c['crew_id']} already has {_cap(c)}/{_cap(c)} suggested jobs this shift" for c in full]
    bits += [f"{c['crew_id']} {c['status'].replace('_', ' ') if c['status'] != 'available' else 'off shift'}" for c in off]
    return f"No {' / '.join(skills)} crew free at {as_of}: " + "; ".join(bits) + "."
