"""Baseline history extension (problem statement section 12).

The Data_Pack has only 1-4 days of daily metrics per DMA, too short for a baseline.
This module generates `settings.history_days` days of *normal* daily history before
each DMA's earliest real row and stores it with origin='generated'.

Method (all documented in docs/DATA_NOTE.md):
  * Anchor  = the DMA's earliest real row whose flags are exactly ["ok"]
              (earliest = before any anomaly in this pack). Ground-truth tags are NOT used.
  * Weekly  = small day-of-week factor on consumption (Bangladesh weekend Fri/Sat lower),
              averaging ~1.0. The anchor is used as the typical level as-is: the real rows
              show no weekly pattern, so de-seasonalising them would create a step at the
              generated/real boundary.
  * Noise   = Gaussian, relative: consumption 1.5 %, loss 6 %, night flow 2 %.
  * Physics = inflow = consumption + loss (apparent loss small, steady, >= 0);
              night flow < inflow / 24 (Data_Pack README invariant).
  * Seed    = settings.history_seed + dma_id -> identical output on every run.

Real rows are never modified: generated rows are inserted with ON CONFLICT DO NOTHING.
"""

from __future__ import annotations

import json
import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from psycopg import Connection

from app import db
from app.config import settings

log = logging.getLogger("history")

ORIGIN = "generated"
GENERATOR_VERSION = "history-1.1.0"

# Day-of-week consumption factor (Mon=0 .. Sun=6). Fri/Sat = Bangladesh weekend.
WEEKLY = {0: 1.00, 1: 1.00, 2: 1.00, 3: 1.01, 4: 0.97, 5: 0.985, 6: 1.01}
NOISE = {"consumption": 0.015, "loss": 0.06, "night_flow": 0.02}
MIN_LOSS_SHARE = 0.01  # floor for apparent loss when the anchor shows ~0 loss


@dataclass(frozen=True)
class Anchor:
    dma_id: str
    ts: datetime
    consumption: float
    inflow: float
    night_flow: float


def rng_for(dma_id: str, seed: int | None = None) -> random.Random:
    return random.Random(f"{settings.history_seed if seed is None else seed}:{dma_id}")


def generate_rows(anchor: Anchor, days: int, seed: int | None = None) -> list[dict]:
    """Pure function: `days` daily rows ending the day before the anchor."""
    rng = rng_for(anchor.dma_id, seed)
    base_c = anchor.consumption
    base_loss = max(anchor.inflow - anchor.consumption, MIN_LOSS_SHARE * anchor.consumption)
    base_nf = anchor.night_flow
    rows = []
    for k in range(days, 0, -1):
        ts = anchor.ts - timedelta(days=k)
        c = base_c * WEEKLY[ts.weekday()] * (1 + rng.gauss(0, NOISE["consumption"]))
        loss = max(0.0, base_loss * (1 + rng.gauss(0, NOISE["loss"])))
        inflow = c + loss
        nf = base_nf * (1 + rng.gauss(0, NOISE["night_flow"]))
        nf = min(nf, 0.95 * inflow / 24)  # keep the README invariant
        rows.append({
            "dma_id": anchor.dma_id, "ts": ts,
            "metered_consumption_kl": round(c, 1), "inflow_kl": round(inflow, 1),
            "night_flow_kl_h": round(nf, 2),
        })
    for r in rows:
        r["apparent_loss_kl"] = round(r["inflow_kl"] - r["metered_consumption_kl"], 3)
    return rows


def anchors(conn: Connection) -> list[Anchor]:
    rows = conn.execute(
        """SELECT DISTINCT ON (dma_id) dma_id, ts, metered_consumption_kl, inflow_kl, night_flow_kl_h
           FROM dma_metrics
           WHERE origin = 'original' AND quality_flags = ARRAY['ok'] AND inflow_kl IS NOT NULL
           ORDER BY dma_id, ts""").fetchall()
    return [Anchor(r["dma_id"], r["ts"], r["metered_consumption_kl"], r["inflow_kl"], r["night_flow_kl_h"])
            for r in rows]


def generate_history(conn: Connection | None = None, days: int | None = None) -> dict:
    """Generate and store history for every DMA with an anchor. Idempotent."""
    days = days or settings.history_days
    own = conn is None
    conn = conn or db.connect()
    try:
        run_id = conn.execute(
            "INSERT INTO ingest_runs (source, file_name, origin) VALUES ('history_generator', %s, %s) RETURNING run_id",
            (GENERATOR_VERSION, ORIGIN)).fetchone()["run_id"]
        inserted, per_dma = 0, {}
        for a in anchors(conn):
            n = 0
            for r in generate_rows(a, days):
                cur = conn.execute(
                    """INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl,
                                                apparent_loss_kl, quality_flags, origin, ingest_run_id)
                       VALUES (%s, %s, %s, %s, %s, %s, ARRAY['ok'], %s, %s)
                       ON CONFLICT (dma_id, ts) DO NOTHING""",
                    (r["dma_id"], r["ts"], r["metered_consumption_kl"], r["night_flow_kl_h"], r["inflow_kl"],
                     r["apparent_loss_kl"], ORIGIN, run_id))
                n += cur.rowcount
            per_dma[a.dma_id] = n
            inserted += n
        conn.execute("UPDATE ingest_runs SET accepted=%s, finished_at=now() WHERE run_id=%s", (inserted, run_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if own:
            conn.close()
    summary = {"run_id": run_id, "generator_version": GENERATOR_VERSION, "days": days,
               "seed": settings.history_seed, "inserted": inserted, "per_dma": per_dma}
    log.info(json.dumps({"event": "history_generated", **summary}))
    return summary
