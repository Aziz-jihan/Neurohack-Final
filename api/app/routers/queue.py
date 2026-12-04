"""Ranked queue and crew suggestions (Phase 5)."""

from fastapi import APIRouter, HTTPException, Query

from app import db
from app.ranking import queue as rq

router = APIRouter(prefix="/api", tags=["queue"])


def _unavailable(exc: Exception):
    raise HTTPException(503, {"error": "queue_unavailable",
                              "message": f"no cached queue and the database is unreachable ({type(exc).__name__})"})


@router.get("/queue")
def queue():
    """Ranked items, newest snapshot. Served from Redis when possible."""
    try:
        return rq.get_queue()
    except LookupError as exc:
        raise HTTPException(409, {"error": "no_data", "message": str(exc)})
    except Exception as exc:  # noqa: BLE001
        _unavailable(exc)


@router.post("/queue/rerank")
def rerank(full: bool = Query(False, description="also re-run the roles and fusion (default: ranking only)")):
    """Rank again now. Ranking-only is what you want after restarting the ranker."""
    try:
        if full:
            _, q = rq.rerank()
        else:
            with db.connect() as conn:
                q = rq.rerank_from_db(conn)
    except LookupError as exc:
        raise HTTPException(409, {"error": "no_data", "message": str(exc)})
    return rq.summary(q) | {"ranker_mode": q["ranker_mode"], "ranker_error": q["ranker_error"]}


@router.get("/crews")
def crews():
    """Crew availability at the data clock plus the queue's suggestions. Suggestions only: a human assigns."""
    try:
        q = rq.get_queue()
    except LookupError as exc:
        raise HTTPException(409, {"error": "no_data", "message": str(exc)})
    except Exception as exc:  # noqa: BLE001
        _unavailable(exc)
    return {
        "data_as_of": q["data_as_of"], "snapshot_id": q["snapshot_id"],
        "items": [{"crew_id": c["crew_id"], "name": c["crew_name"], "skill": c["crew_type"], "shift": c["shift"],
                   "status": c["status"], "on_shift": c["on_shift"], "available": c["available"],
                   "base_zone_code": c["base_zone_code"], "max_jobs_per_shift": c["max_jobs_per_shift"],
                   "suggested_jobs": c["suggested_jobs"]} for c in q["crews"]],
        "suggestions": [{"rank": i["rank"], "dma_id": i["dma_id"], "next_step": i["next_step"],
                         "crew_id": i["suggested_crew"], "status": i["crew_suggestion"]["status"],
                         "reason": i["crew_suggestion"]["reason"], "needs_human_confirmation": True}
                        for i in q["items"] if i["crew_suggestion"]["status"] != "not_needed"],
    }
