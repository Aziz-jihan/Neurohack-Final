"""Ingest pipeline: one code path for the CLI, the upload API and scenario replay.

    ingest_bytes(source, data, file_name, origin) -> IngestResult

Valid rows are upserted; invalid rows are rejected with a reason, written to
ingest_rejections (raw row redacted) and logged as structured JSON. One bad row
never stops the rest of the file.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from prometheus_client import Counter
from psycopg import Connection
from psycopg.types.json import Jsonb

from app import db
from app.config import settings
from app.ingest import writers as w
from app.ingest.normalize import coerce_row, load_schema, redact_row, validate_row

log = logging.getLogger("ingest")

INGEST_ROWS = Counter("ingest_rows_total", "Rows processed by ingest", ["source", "result"])


@dataclass
class Source:
    name: str
    schema: str | None                 # file name in Data_Pack/schemas
    fmt: str                           # csv | json | geojson | feed_status
    writer: Callable | None
    dma_fields: tuple[str, ...] = ()   # must reference a known DMA
    soft_dma_fields: tuple[str, ...] = ()  # unknown value -> nulled + warning, row kept


SOURCES: dict[str, Source] = {s.name: s for s in [
    Source("dma_master", "dma_master.schema.json", "csv", w.write_dma_master),
    Source("dma_boundaries", None, "geojson", w.write_dma_boundary, dma_fields=("dma_id",)),
    Source("dma_metrics", "dma_metrics.schema.json", "csv", w.write_dma_metrics, dma_fields=("dma_id",)),
    Source("citizen_reports", "citizen_reports.schema.json", "csv", w.write_citizen_report,
           soft_dma_fields=("dma_id_hint",)),
    Source("work_orders", "work_orders.schema.json", "csv", w.write_work_order, dma_fields=("dma_id",)),
    Source("work_order_update", "work_order_update.schema.json", "json", w.merge_work_order_update),
    Source("pressure_events", "pressure_events.schema.json", "csv", w.write_pressure_event,
           dma_fields=("dma_id",)),
    Source("pressure_feed_status", "pressure_feed_status.schema.json", "feed_status", None),
    Source("critical_sites", "critical_sites.schema.json", "csv", w.write_critical_site, dma_fields=("dma_id",)),
    Source("crews", "crews.schema.json", "csv", w.write_crew),
    Source("landmark_gazetteer", "landmark_gazetteer.schema.json", "csv", w.write_landmark,
           dma_fields=("dma_id",)),
]}


@dataclass
class IngestResult:
    run_id: int
    source: str
    file_name: str
    origin: str
    accepted: int = 0
    rejected: int = 0
    rejections: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class UnknownSource(ValueError):
    pass


class UnreadableFile(ValueError):
    pass


def data_pack() -> Path:
    return Path(settings.data_pack_dir)


def _schema(src: Source) -> dict | None:
    return load_schema(str(data_pack() / "schemas" / src.schema)) if src.schema else None


def _known_dmas(conn: Connection) -> set[str]:
    return {r["dma_id"] for r in conn.execute("SELECT dma_id FROM dma").fetchall()}


def _parse(src: Source, data: bytes) -> list[tuple[int | None, dict]]:
    """Turn file bytes into (row_no, raw_row) pairs. row_no is the 1-based file line for CSV."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UnreadableFile(f"file is not UTF-8: {exc}") from exc
    if src.fmt == "csv":
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise UnreadableFile("empty CSV (no header)")
        return [(i, row) for i, row in enumerate(reader, start=2) if any((v or "").strip() for v in row.values() if isinstance(v, str))]
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise UnreadableFile(f"invalid JSON: {exc.msg} at line {exc.lineno}") from exc
    if src.fmt == "geojson":
        feats = doc.get("features") if isinstance(doc, dict) else None
        if not isinstance(feats, list):
            raise UnreadableFile("GeoJSON has no features list")
        return [(i, f) for i, f in enumerate(feats, start=1)]
    if src.fmt == "json":
        items = doc if isinstance(doc, list) else [doc]
        return [(i, it) for i, it in enumerate(items, start=1)]
    return [(None, doc)]  # feed_status: one document


def _check_row(src: Source, raw: dict, schema: dict | None, known: set[str], warnings: list[str],
               row_no: int | None) -> tuple[dict | None, list[str]]:
    """Return (normalized row, reasons). Reasons non-empty => reject."""
    if src.fmt == "geojson":
        props = (raw or {}).get("properties") or {}
        geom = (raw or {}).get("geometry") or {}
        reasons = []
        if props.get("dma_id") not in known:
            reasons.append(f"dma_id: unknown DMA {props.get('dma_id')!r}")
        if geom.get("type") not in ("Polygon", "MultiPolygon") or not geom.get("coordinates"):
            reasons.append("geometry: must be a non-empty Polygon or MultiPolygon")
        return {"dma_id": props.get("dma_id"), "geometry": geom}, reasons

    row, reasons = coerce_row(raw, schema)
    bad_fields = {r.split(":", 1)[0] for r in reasons}
    # A field that failed to parse is also "missing" to the schema; report it once.
    reasons += [r for r in validate_row(row, schema)
                if not (r.endswith("required field missing") and r.split(":", 1)[0] in bad_fields)]
    for f in src.dma_fields:
        if row.get(f) is not None and row[f] not in known:
            reasons.append(f"{f}: unknown DMA {row[f]!r}")
    for f in src.soft_dma_fields:
        if row.get(f) is not None and row[f] not in known:
            warnings.append(f"row {row_no}: {f} {row[f]!r} is not a known DMA; cleared, will be resolved from landmark/location")
            row[f] = None
    if src.name == "dma_metrics" and not reasons:
        inflow = row.get("inflow_kl")
        if inflow is not None and row["night_flow_kl_h"] >= inflow / 24:
            warnings.append(f"row {row_no}: night_flow_kl_h >= inflow_kl/24 for {row['dma_id']} (unusual; kept)")
    return row, reasons


def ingest_bytes(source: str, data: bytes, file_name: str, origin: str = "original",
                 conn: Connection | None = None) -> IngestResult:
    src = SOURCES.get(source)
    if src is None:
        raise UnknownSource(f"unknown source {source!r}; expected one of {sorted(SOURCES)}")
    own = conn is None
    conn = conn or db.connect()
    try:
        run_id = conn.execute(
            "INSERT INTO ingest_runs (source, file_name, origin) VALUES (%s, %s, %s) RETURNING run_id",
            (source, file_name, origin)).fetchone()["run_id"]
        res = IngestResult(run_id=run_id, source=source, file_name=file_name, origin=origin)
        try:
            rows = _parse(src, data)
        except UnreadableFile as exc:
            _reject(conn, res, None, str(exc), None)
            rows = []

        if src.fmt == "feed_status":
            for _, doc in rows:
                _ingest_feed_status(conn, res, doc, _known_dmas(conn), origin)
        else:
            schema = _schema(src)
            known = _known_dmas(conn) if (src.dma_fields or src.soft_dma_fields) else set()
            if src.name == "work_order_update":
                known_wo = {r["wo_id"] for r in conn.execute("SELECT wo_id FROM work_orders").fetchall()}
            for row_no, raw in rows:
                row, reasons = _check_row(src, raw, schema, known, res.warnings, row_no)
                if src.name == "work_order_update" and not reasons and row["wo_id"] not in known_wo:
                    reasons.append(f"wo_id: unknown work order {row['wo_id']!r}")
                if reasons:
                    _reject(conn, res, row_no, "; ".join(reasons), raw)
                    continue
                _write(conn, res, src.writer, row, row_no, raw)

        conn.execute(
            "UPDATE ingest_runs SET accepted=%s, rejected=%s, warnings=%s, finished_at=now() WHERE run_id=%s",
            (res.accepted, res.rejected, Jsonb(res.warnings), run_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if own:
            conn.close()
    log.info(json.dumps({"event": "ingest_run", "run_id": res.run_id, "source": source, "file": file_name,
                         "origin": origin, "accepted": res.accepted, "rejected": res.rejected,
                         "warnings": len(res.warnings)}))
    return res


def ingest_path(source: str, path: Path, origin: str = "original", conn: Connection | None = None) -> IngestResult:
    return ingest_bytes(source, path.read_bytes(), path.name, origin, conn)


def _write(conn: Connection, res: IngestResult, writer: Callable, row: dict, row_no: int | None, raw: Any) -> None:
    try:
        with conn.transaction():  # savepoint: a DB error rejects this row only
            writer(conn, row, res.run_id, res.origin)
    except Exception as exc:  # noqa: BLE001 - reported as a rejection
        _reject(conn, res, row_no, f"db: {type(exc).__name__}: {str(exc).splitlines()[0][:150]}", raw)
        return
    res.accepted += 1
    INGEST_ROWS.labels(res.source, "accepted").inc()


def _reject(conn: Connection, res: IngestResult, row_no: int | None, reason: str, raw: Any) -> None:
    red = redact_row(raw) if isinstance(raw, dict) else None
    conn.execute(
        """INSERT INTO ingest_rejections (run_id, source, file_name, row_no, reason, redacted_raw)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (res.run_id, res.source, res.file_name, row_no, reason, Jsonb(red) if red is not None else None))
    res.rejected += 1
    res.rejections.append({"row_no": row_no, "reason": reason})
    INGEST_ROWS.labels(res.source, "rejected").inc()
    log.warning(json.dumps({"event": "ingest_rejected", "run_id": res.run_id, "source": res.source,
                            "file": res.file_name, "row_no": row_no, "reason": reason, "raw": red},
                           ensure_ascii=False))


def _ingest_feed_status(conn: Connection, res: IngestResult, doc: Any, known: set[str], origin: str) -> None:
    """Scenario C: sensor feed states + flag-only overlays. Metric values are never touched."""
    schema = _schema(SOURCES["pressure_feed_status"])
    reasons = validate_row(doc, schema) if isinstance(doc, dict) else ["row: document must be an object"]
    if reasons:
        _reject(conn, res, None, "; ".join(reasons), None)
        return
    w.write_feed_state(conn, "global_ingest_status",
                       {"status": doc["global_ingest_status"], "origin": origin})
    sub = {"type": "object"}
    for i, sensor in enumerate(doc["sensors"], start=1):
        row, errs = coerce_row(sensor, {**sub, "properties": schema["properties"]["sensors"]["items"]["properties"]})
        if row.get("dma_id") not in known:
            errs.append(f"dma_id: unknown DMA {row.get('dma_id')!r}")
        if errs:
            _reject(conn, res, i, "sensors: " + "; ".join(errs), sensor)
        else:
            _write(conn, res, w.write_sensor_status, row, i, sensor)
    for i, ov in enumerate(doc["dma_metric_overlay"], start=1):
        row, errs = coerce_row(ov, {**sub, "properties": schema["properties"]["dma_metric_overlay"]["items"]["properties"]})
        if row.get("dma_id") not in known:
            errs.append(f"dma_id: unknown DMA {row.get('dma_id')!r}")
        if errs:
            _reject(conn, res, i, "dma_metric_overlay: " + "; ".join(errs), ov)
        else:
            _write(conn, res, w.write_quality_overlay, row, i, ov)


# ---- Seed / replay / reset ----

SEED_ORDER = [  # dma_master first: everything else references it
    ("dma_master", "samples/dma_master.csv"),
    ("dma_boundaries", "samples/dma_boundaries.geojson"),
    ("landmark_gazetteer", "samples/landmark_gazetteer.csv"),
    ("crews", "samples/crews.csv"),
    ("critical_sites", "samples/critical_sites.csv"),
    ("dma_metrics", "samples/dma_metrics.csv"),
    ("pressure_events", "samples/pressure_events.csv"),
    ("work_orders", "samples/work_orders.csv"),
    ("citizen_reports", "samples/citizen_reports.csv"),
]

SCENARIOS: dict[str, list[tuple[str, str]]] = {
    "A": [("dma_metrics", "scenarios/scenario_a_billing_spike/dma_metrics_overlay.csv")],
    "B": [("citizen_reports", "scenarios/scenario_b_report_flood/citizen_reports_burst.csv"),
          ("dma_metrics", "scenarios/scenario_b_report_flood/dma_metrics_overlay.csv")],
    "C": [("pressure_feed_status", "scenarios/scenario_c_stale_pressure/pressure_feed_status.json")],
    "D": [("dma_metrics", "scenarios/scenario_d_combined_stress/dma_metrics_overlay.csv")],
    "E": [("work_order_update", "scenarios/scenario_e_case_closure/work_order_update.json"),
          ("dma_metrics", "scenarios/scenario_e_case_closure/dma_metrics_normalize.csv")],
}


def seed(conn: Connection | None = None, with_history: bool = True) -> list[IngestResult]:
    """Load the baseline files, then extend the metric history (labelled origin='generated')."""
    results = [ingest_path(s, data_pack() / p, "original", conn) for s, p in SEED_ORDER]
    if with_history:
        from app.history.generator import generate_history  # local import: avoids a cycle
        generate_history(conn)
    return results


def replay(scenario: str, conn: Connection | None = None) -> list[IngestResult]:
    key = scenario.strip().upper()
    if key not in SCENARIOS:
        raise UnknownSource(f"unknown scenario {scenario!r}; expected one of {sorted(SCENARIOS)}")
    return [ingest_path(s, data_pack() / p, f"scenario_{key}", conn) for s, p in SCENARIOS[key]]


def reset(conn: Connection | None = None, with_history: bool = True) -> list[IngestResult]:
    """Clear all ingested data and reload the baseline (demo only)."""
    own = conn is None
    conn = conn or db.connect()
    try:
        db.truncate_all(conn)
        conn.commit()
        return seed(conn, with_history)
    finally:
        if own:
            conn.close()
