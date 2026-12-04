"""Database access: plain psycopg, one schema file applied idempotently."""

import logging
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.config import settings

log = logging.getLogger("db")
SCHEMA_SQL = Path(__file__).with_name("schema.sql")

# Tables cleared by `reset` (order respects foreign keys).
DATA_TABLES = [
    "case_audit", "cases", "queue_items", "queue_snapshots", "fusion_results", "role_outputs", "role_runs", "ingest_rejections", "ingest_runs", "work_order_history", "work_orders", "citizen_reports",
    "pressure_events", "sensor_status", "feed_state", "dma_quality_overlay", "validation_labels",
    "dma_metrics", "critical_sites", "landmarks", "crews", "dma",
]


def connect() -> psycopg.Connection:
    """Open a connection using the configured schema (tests use their own schema)."""
    return psycopg.connect(
        settings.database_url,
        row_factory=dict_row,
        connect_timeout=3,
        options=f"-c search_path={settings.db_schema}",
    )


def init_schema(conn: psycopg.Connection | None = None) -> None:
    own = conn is None
    conn = conn or connect()
    try:
        conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{settings.db_schema}"')
        conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        if own:
            conn.close()


def init_schema_with_retry(attempts: int = 15, delay_s: float = 2.0) -> bool:
    for i in range(1, attempts + 1):
        try:
            init_schema()
            return True
        except psycopg.OperationalError as exc:
            log.warning('"db not ready (attempt %d/%d): %s"', i, attempts, type(exc).__name__)
            time.sleep(delay_s)
    return False


def truncate_all(conn: psycopg.Connection) -> None:
    conn.execute("TRUNCATE " + ", ".join(DATA_TABLES) + " RESTART IDENTITY CASCADE")
