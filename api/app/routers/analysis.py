"""Role analysis endpoints (Phase 3). The queue/fusion endpoints arrive in Phases 4-7."""

from fastapi import APIRouter, HTTPException, Query

from app import db
from app.analysis import engine

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


@router.post("/run")
def run():
    """Run all roles at the data clock and store the outputs."""
    try:
        r = engine.analyze()
    except LookupError as exc:
        raise HTTPException(409, {"error": "no_data", "message": str(exc)})
    return {"run_id": r.run_id, "as_of": r.as_of, "role_status": r.status,
            "unresolved_reports": r.unresolved_reports}


@router.get("/latest")
def latest(dma_id: str | None = Query(None)):
    with db.connect() as conn:
        out = engine.latest(conn, dma_id)
    if out is None:
        raise HTTPException(404, {"error": "no_run", "message": "no analysis yet: POST /api/analysis/run"})
    return out
