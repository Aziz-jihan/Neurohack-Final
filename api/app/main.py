"""FastAPI entry point.

Health/readiness, Prometheus /metrics and the real API from docs/API_CONTRACT.md: ingest/replay/reset,
analysis, ranked queue + crews, cases + audit, DMA detail and status. No mock endpoints remain.

Every error has one shape: {"detail": {"error": <code>, "message": <text>, ...}}.
"""

import json
import logging
import time
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from prometheus_client import make_asgi_app

from app import db, observability
from app.config import settings
from app.health import check_db, check_redis
from app.routers import analysis as analysis_router
from app.routers import ingest as ingest_router
from app.routers import queue as queue_router
from app.routers import cases as cases_router
from app.routers import dma as dma_router
from app.ranking import client as ranker_client

logging.basicConfig(level=logging.INFO, format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)s}')
log = logging.getLogger("api")

HTTP_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
              405: "method_not_allowed", 409: "conflict", 413: "too_large", 422: "validation_error",
              503: "unavailable"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Create tables if needed. If the DB is down the API still starts; /ready reports it.
    from app.resilience import start_monitor
    if db.init_schema_with_retry():
        try:  # keep a last good copy of the map from the start, so it draws even if the DB goes down early
            from app.views import dma as dma_view
            dma_view.map_layer()
        except Exception:  # noqa: BLE001
            pass
    else:
        log.error(json.dumps({"event": "db_init_failed"}))
    start_monitor()  # background DB/Redis probes (Phase 10)
    yield


app = FastAPI(title="NeuraHack NRW Command Platform API", version=settings.api_version, lifespan=lifespan)
app.include_router(ingest_router.router)
app.include_router(analysis_router.router)
app.include_router(queue_router.router)
app.include_router(cases_router.router)
app.include_router(dma_router.router)
observability.register()
app.mount("/metrics", make_asgi_app())
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def access_log(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    secs = time.perf_counter() - start
    if request.url.path.startswith("/metrics"):
        return response  # scrapes every few seconds: neither logged nor counted
    route = observability.route_of(request)
    observability.observe(request.method, route, response.status_code, secs)
    log.info(json.dumps({"event": "http", "method": request.method, "route": route, "path": request.url.path,
                         "status": response.status_code, "ms": round(secs * 1000, 1)}))
    return response


# ---- one error format ----

@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    if not isinstance(detail, dict):   # framework errors (unknown route, wrong method) carry a string
        detail = {"error": HTTP_CODES.get(exc.status_code, "error"), "message": str(detail)}
    return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    fields = [{"loc": [str(x) for x in e["loc"]], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    msg = "; ".join(f"{'.'.join(f['loc'][1:]) or f['loc'][0]}: {f['msg']}" for f in fields)
    return JSONResponse({"detail": {"error": "validation_error", "message": msg, "fields": fields}}, status_code=422)


@app.exception_handler(psycopg.OperationalError)
async def db_down(request: Request, exc: psycopg.OperationalError):
    log.error(json.dumps({"event": "db_unavailable", "path": request.url.path, "error": type(exc).__name__}))
    from app.resilience import DB
    retry = max(1, round(DB.state().get("retry_in_s", 1)))
    return JSONResponse({"detail": {"error": "database_unavailable", "read_only": True, "retry_in_s": retry,
                                    "message": "The database is unreachable: read-only, changes are paused. "
                                               "Cached views still work."}},
                        status_code=503, headers={"Retry-After": str(retry)})


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    log.exception(json.dumps({"event": "unhandled_error", "path": request.url.path}))
    return JSONResponse({"detail": {"error": "internal_error",
                                    "message": f"Unexpected {type(exc).__name__}; details are in the API log."}},
                        status_code=500)


@app.get("/health")
def health():
    """Liveness: the process is up."""
    return {"status": "ok", "api_version": settings.api_version}


@app.get("/ready")
def ready():
    """Readiness: DB and Redis are required. The ranker is reported but not required:
    without it the API keeps serving with the fallback ranker."""
    rk = ranker_client.health()
    checks = {"db": check_db(), "redis": check_redis(),
              "ranker": {**rk, "critical": False, "mode": "model" if rk["ok"] else "fallback"}}
    ok = checks["db"]["ok"] and checks["redis"]["ok"]
    if not ok:
        raise HTTPException(status_code=503, detail={"status": "degraded", "checks": checks})
    return {"status": "ready", "checks": checks}
