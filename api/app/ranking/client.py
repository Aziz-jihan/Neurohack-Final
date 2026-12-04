"""HTTP client for the ranker service, plus the local fallback ranker.

The ranker runs in its own container. If it is slow (> ranker_timeout_ms) or down, the
API ranks with the same documented formula locally (`fusion.policy.weighted_priority`
weights from config), marks the queue `ranker_mode="fallback"` and asks for human review.
"""

from __future__ import annotations

import time

import httpx
from prometheus_client import Counter, Gauge, Histogram

from app.config import settings

FACTORS = ("loss_risk", "impact", "sla_urgency", "report_signal")
FALLBACK_VERSION = "fallback-weighted-1.0.0"

RANKER_CALLS = Counter("ranker_requests_total", "Calls to the ranker service", ["result"])  # ok|timeout|error
RANKER_SECONDS = Histogram("ranker_request_seconds", "Ranker service latency")
RANKER_MODE = Gauge("ranker_mode", "1 = ranker service in use (model), 0 = fallback ranker")


class RankerUnavailable(Exception):
    """The ranker service could not give a usable answer in time."""


def _timeout() -> float:
    return settings.ranker_timeout_ms / 1000


def rank_remote(items: list[dict]) -> dict:
    """POST /rank. Raises RankerUnavailable on timeout, connection error, bad status or bad body."""
    from app.resilience import RANKER
    if not RANKER.allow():
        RANKER_CALLS.labels("error").inc()
        raise RankerUnavailable(f"ranker unavailable ({RANKER.last_error}), retrying in the background")
    t0 = time.perf_counter()
    try:
        r = httpx.post(f"{settings.ranker_url}/rank", json={"items": items}, timeout=_timeout())
        r.raise_for_status()
        body = r.json()
        got = {x["dma_id"] for x in body["items"]}
        if got != {i["dma_id"] for i in items} or not all(0 <= x["priority"] <= 1 for x in body["items"]):
            raise ValueError("incomplete or out-of-range ranking")
    except httpx.TimeoutException as exc:
        RANKER.fail(exc)
        RANKER_CALLS.labels("timeout").inc()
        raise RankerUnavailable(f"timeout after {settings.ranker_timeout_ms} ms") from exc
    except Exception as exc:  # noqa: BLE001 - any failure means: use the fallback
        if isinstance(exc, httpx.TransportError):
            RANKER.fail(exc)
        RANKER_CALLS.labels("error").inc()
        raise RankerUnavailable(f"{type(exc).__name__}: {exc}"[:160]) from exc
    finally:
        RANKER_SECONDS.observe(time.perf_counter() - t0)
    RANKER.ok()
    RANKER_CALLS.labels("ok").inc()
    return body


def rank_local(items: list[dict]) -> dict:
    """Fallback ranker: same weighted formula, computed in the API process."""
    w = {"loss_risk": settings.w_loss_risk, "impact": settings.w_impact,
         "sla_urgency": settings.w_sla_urgency, "report_signal": settings.w_report_signal}
    out = []
    for it in items:
        c = {f: round(w[f] * min(1.0, max(0.0, float(it["factors"].get(f, 0.0)))), 4) for f in FACTORS}
        out.append({"dma_id": it["dma_id"], "priority": round(sum(c.values()), 3), "contributions": c})
    return {"model_version": FALLBACK_VERSION, "weights": w, "items": out}


def health() -> dict:
    """Used by /ready and by the queue's automatic ranker re-check. While the ranker is known to be down this
    answers at once from the breaker; a background thread keeps retrying it (app.resilience)."""
    from app.resilience import RANKER
    if not RANKER.allow():
        return {"ok": False, "error": RANKER.last_error, **RANKER.state()}
    try:
        r = httpx.get(f"{settings.ranker_url}/health", timeout=_timeout())
        r.raise_for_status()
        version = r.json().get("model_version")
    except Exception as exc:  # noqa: BLE001
        RANKER.fail(exc)
        return {"ok": False, "error": type(exc).__name__, **RANKER.state()}
    RANKER.ok()
    return {"ok": True, "model_version": version}
