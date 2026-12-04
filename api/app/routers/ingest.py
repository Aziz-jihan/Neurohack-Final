"""Ingest endpoints: upload a file, replay a scenario, reset, read the rejection log."""

from fastapi import APIRouter, HTTPException, Query, UploadFile

from app import db
from app.config import settings
from app.history.generator import generate_history
from app.ingest import pipeline
from app.ranking import queue as rq

router = APIRouter(prefix="/api", tags=["ingest"])


def _bad(code: str, message: str, status: int = 400):
    raise HTTPException(status_code=status, detail={"error": code, "message": message})


def _summary(results):
    return {
        "accepted": sum(r.accepted for r in results),
        "rejected": sum(r.rejected for r in results),
        "runs": [r.to_dict() for r in results],
    }


@router.post("/ingest/{source}")
async def ingest_upload(source: str, file: UploadFile):
    """Upload one file. Response: {accepted, rejected, rejections[], warnings[], run_id}."""
    if source not in pipeline.SOURCES:
        _bad("unknown_source", f"expected one of {sorted(pipeline.SOURCES)}", 404)
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        _bad("file_too_large", f"limit is {settings.max_upload_bytes} bytes", 413)
    res = pipeline.ingest_bytes(source, data, file.filename or "upload", origin="upload").to_dict()
    # Re-rank only when something new was accepted (a fully rejected file changes nothing).
    rr = rq.rerank_safe() if res["accepted"] else {"rerank_triggered": False}
    return {**res, **rr}


@router.post("/replay/{scenario}")
def replay(scenario: str):
    try:
        out = {"scenario": scenario.upper(), **_summary(pipeline.replay(scenario))}
    except pipeline.UnknownSource as exc:
        _bad("unknown_scenario", str(exc), 404)
    return {**out, **rq.rerank_safe()}


@router.post("/reset")
def reset():
    """Demo only: clear everything and reload the baseline plus generated history."""
    results = pipeline.reset(with_history=False)
    out = {"reset": True, **_summary(results), "history": generate_history(), **rq.rerank_safe()}
    out["demo_case"] = rq.seed_demo_case_safe()
    from app import lastgood
    lastgood.clear()  # last good copies belong to the data that was just cleared
    try:
        from app.views import dma as dma_view
        dma_view.map_layer()  # and start a fresh one for the map
    except Exception:  # noqa: BLE001
        pass
    return out


@router.get("/history/summary")
def history_summary():
    """Real vs generated metric rows per DMA, so the UI can label generated history."""
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT dma_id, origin, count(*) AS rows, min(ts) AS first_ts, max(ts) AS last_ts
               FROM dma_metrics GROUP BY dma_id, origin ORDER BY dma_id, origin""").fetchall()
    return {"history_days": settings.history_days, "seed": settings.history_seed, "items": rows}


@router.get("/rejections")
def rejections(limit: int = Query(100, ge=1, le=1000), source: str | None = None):
    sql = "SELECT id, run_id, source, file_name, row_no, reason, redacted_raw, rejected_at FROM ingest_rejections"
    args: list = []
    if source:
        sql += " WHERE source=%s"
        args.append(source)
    sql += " ORDER BY id DESC LIMIT %s"
    args.append(limit)
    with db.connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return {"count": len(rows), "items": rows}


@router.get("/ingest/runs")
def runs(limit: int = Query(50, ge=1, le=500)):
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM ingest_runs ORDER BY run_id DESC LIMIT %s", (limit,)).fetchall()
    return {"count": len(rows), "items": rows}
