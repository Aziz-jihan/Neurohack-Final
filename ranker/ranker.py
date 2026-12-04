"""Ranker service: turns fused factors into a priority with a factor breakdown.

Runs in its own container so it can be stopped to demo the API's fallback ranker.
It only orders work for a human to look at; it never assigns or dispatches anything.

POST /rank   {"items": [{"dma_id": "...", "factors": {"loss_risk": 0.7, ...}}]}
          -> {"model_version", "weights", "items": [{"dma_id", "priority", "contributions"}]}
GET  /health
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import time

from fastapi import FastAPI
from prometheus_client import Counter, Histogram, make_asgi_app
from pydantic import BaseModel, Field

FACTORS = ("loss_risk", "impact", "sla_urgency", "report_signal")
_W = json.loads((Path(__file__).with_name("weights.json")).read_text(encoding="utf-8"))
MODEL_VERSION: str = _W["version"]
# Each weight can be overridden for experiments, e.g. RANKER_W_IMPACT=0.3
WEIGHTS: dict[str, float] = {f: float(os.environ.get(f"RANKER_W_{f.upper()}", _W["weights"][f])) for f in FACTORS}


class Item(BaseModel):
    dma_id: str
    factors: dict[str, float] = Field(default_factory=dict)


class RankRequest(BaseModel):
    items: list[Item]


app = FastAPI(title="NeuraHack ranker", version=MODEL_VERSION)
app.mount("/metrics", make_asgi_app())
RANK_CALLS = Counter("ranker_rank_requests_total", "POST /rank calls served")
RANK_ITEMS = Counter("ranker_ranked_items_total", "Areas ranked")
RANK_SECONDS = Histogram("ranker_rank_seconds", "Time to rank one request")


def score(factors: dict[str, float]) -> tuple[float, dict[str, float]]:
    contrib = {f: round(WEIGHTS[f] * min(1.0, max(0.0, float(factors.get(f, 0.0)))), 4) for f in FACTORS}
    return round(sum(contrib.values()), 3), contrib


@app.get("/health")
def health():
    return {"status": "ok", "model_version": MODEL_VERSION}


@app.post("/rank")
def rank(req: RankRequest):
    t0 = time.perf_counter()
    out = []
    for it in req.items:
        p, c = score(it.factors)
        out.append({"dma_id": it.dma_id, "priority": p, "contributions": c})
    out.sort(key=lambda x: (-x["priority"], x["dma_id"]))
    RANK_CALLS.inc()
    RANK_ITEMS.inc(len(out))
    RANK_SECONDS.observe(time.perf_counter() - t0)
    return {"model_version": MODEL_VERSION, "weights": WEIGHTS, "items": out}
