"""Regenerate docs/mocks/*.json from REAL API output (so the UI is built against what the API returns).

Runs in a throwaway DB schema ("mock_export") through the actual HTTP routes (TestClient), so the
demo data in the public schema is never touched. Scenario variants: baseline, B (report flood),
C (stale pressure), E (case closure).
"""

from __future__ import annotations

import json
from pathlib import Path

from app import db
from app.config import settings

SCHEMA = "mock_export"
NOTE = ("Sample generated from real API output by `make export-mocks` ({scenario}). Timestamps such as "
        "computed_at / audit 'at' are wall-clock times of the export run.")


def export(out: Path) -> list[str]:
    from fastapi.testclient import TestClient

    from app.main import app
    from app.ranking import queue as rq

    old_schema, old_recheck = settings.db_schema, settings.ranker_recheck_seconds
    settings.db_schema, settings.ranker_recheck_seconds = SCHEMA, 0
    out.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    api = TestClient(app)

    def save(name: str, body, scenario: str):
        if isinstance(body, dict):
            body = {"_sample": NOTE.format(scenario=scenario), **body}
        (out / f"{name}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(name)

    def get(path: str):
        r = api.get(path)
        r.raise_for_status()
        return r.json()

    try:
        with db.connect() as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
            conn.commit()
            db.init_schema(conn)
        rq.cache_clear()
        api.post("/api/reset").raise_for_status()            # baseline + history + demo case CASE-0001
        save("queue", get("/api/queue"), "baseline")
        save("dma_detail", get("/api/dma/DMA-GUL-014"), "baseline, DMA-GUL-014")
        save("status", get("/api/status"), "baseline")
        save("crews", get("/api/crews"), "baseline")
        save("explain", get("/api/dma/DMA-GUL-014/explain?lang=en"), "baseline (Phase 7 stub)")
        save("cases", get("/api/cases"), "baseline")
        save("case_detail", get("/api/cases/CASE-0001"), "baseline")
        save("error_invalid_transition",
             api.post("/api/cases/CASE-0001/transition", json={"action": "resolve", "actor": "demo"}).json(),
             "invalid transition, HTTP 409")
        api.post("/api/replay/B").raise_for_status()
        save("queue_scenario_b", get("/api/queue"), "scenario B on baseline")
        save("dma_detail_scenario_b", get("/api/dma/DMA-DHN-003"), "scenario B, DMA-DHN-003")
        api.post("/api/reset").raise_for_status()
        api.post("/api/replay/C").raise_for_status()
        save("queue_scenario_c", get("/api/queue"), "scenario C on baseline")
        save("dma_detail_scenario_c", get("/api/dma/DMA-MDP-007"), "scenario C, DMA-MDP-007 (offline)")
        save("status_scenario_c", get("/api/status"), "scenario C")
        api.post("/api/reset").raise_for_status()
        api.post("/api/replay/E").raise_for_status()
        save("case_detail_scenario_e", get("/api/cases/CASE-0001"), "scenario E: WO-8831 closed")
    finally:
        rq.cache_clear()
        with db.connect() as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
            conn.commit()
        settings.db_schema, settings.ranker_recheck_seconds = old_schema, old_recheck
    return written
