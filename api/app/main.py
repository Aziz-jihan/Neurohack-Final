"""FastAPI entry point.

Health/readiness, Prometheus /metrics, real ingest endpoints (Phase 1), plus mock endpoints that follow docs/API_CONTRACT.md,
so the UI can be built against the frozen contract before the real pipeline exists.
Mock responses carry "mock": true and are replaced phase by phase.
"""

import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import make_asgi_app

from app import db
from app.config import settings
from app.health import check_db, check_redis
from app.routers import analysis as analysis_router
from app.routers import ingest as ingest_router

logging.basicConfig(level=logging.INFO, format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)s}')
log = logging.getLogger("api")

MOCKS = Path(__file__).parent / "mocks"



@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Create tables if needed. If the DB is down the API still starts; /ready reports it.
    if not db.init_schema_with_retry():
        log.error(json.dumps({"event": "db_init_failed"}))
    yield


app = FastAPI(title="NeuraHack NRW Command Platform API", version=settings.api_version, lifespan=lifespan)
app.include_router(ingest_router.router)
app.include_router(analysis_router.router)
app.mount("/metrics", make_asgi_app())
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def access_log(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    log.info(json.dumps({"event": "http", "method": request.method, "path": request.url.path,
                         "status": response.status_code, "ms": round(ms, 1)}))
    return response


def _mock(name: str):
    return json.loads((MOCKS / f"{name}.json").read_text(encoding="utf-8"))


@app.get("/health")
def health():
    """Liveness: the process is up."""
    return {"status": "ok", "api_version": settings.api_version}


@app.get("/ready")
def ready():
    """Readiness: dependencies reachable. Ranker check is added in Phase 5."""
    checks = {"db": check_db(), "redis": check_redis()}
    ok = all(c["ok"] for c in checks.values())
    if not ok:
        raise HTTPException(status_code=503, detail={"status": "degraded", "checks": checks})
    return {"status": "ready", "checks": checks}


# ---- Mock endpoints (contract-shaped) ----

@app.get("/api/queue")
def queue():
    return _mock("queue")


@app.get("/api/status")
def status():
    return _mock("status")


@app.get("/api/dma/{dma_id}")
def dma_detail(dma_id: str):
    data = _mock("dma_detail")
    if dma_id != data["dma_id"]:
        raise HTTPException(status_code=404, detail={"error": "not_found", "message": f"No mock for {dma_id}"})
    return data


@app.get("/api/cases")
def cases():
    return _mock("cases")
