"""A read-only snapshot of everything the roles need, taken at one `as_of` time.

Roles are pure functions of a Snapshot, so they can be tested and validated without a
database (validation builds snapshots in memory from the injected dataset).
Only data with a timestamp <= as_of is visible: replaying "the past" never leaks the future.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime

from psycopg import Connection

from app.config import settings
from app.ingest.normalize import parse_ts


@dataclass
class Snapshot:
    as_of: datetime
    dmas: dict[str, dict]
    metrics: dict[str, list[dict]] = field(default_factory=dict)     # per DMA, sorted by ts
    overlays: dict[str, list[dict]] = field(default_factory=dict)    # flag-only overlays
    sensors: dict[str, list[dict]] = field(default_factory=dict)     # sensor feed status
    pressure_events: dict[str, list[dict]] = field(default_factory=dict)
    work_orders: dict[str, list[dict]] = field(default_factory=dict)
    reports: list[dict] = field(default_factory=list)
    sites: list[dict] = field(default_factory=list)
    crews: list[dict] = field(default_factory=list)
    landmarks: list[dict] = field(default_factory=list)
    global_status: str = "ok"

    def at(self, as_of: datetime) -> "Snapshot":
        """The same data seen at an earlier time (used by validation to replay day by day)."""
        cut = lambda rows, key: [r for r in rows if r[key] <= as_of]
        return replace(
            self, as_of=as_of,
            metrics={d: cut(rs, "ts") for d, rs in self.metrics.items()},
            overlays={d: cut(rs, "ts") for d, rs in self.overlays.items()},
            pressure_events={d: cut(rs, "ts_start") for d, rs in self.pressure_events.items()},
            reports=cut(self.reports, "ts"),
        )


def _group(rows: list[dict], key: str = "dma_id") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return dict(out)


def data_clock(conn: Connection) -> datetime | None:
    """Newest timestamp anywhere in the operational data."""
    row = conn.execute(
        """SELECT greatest(
             (SELECT max(ts) FROM dma_metrics),
             (SELECT max(ts) FROM citizen_reports),
             (SELECT max(greatest(ts_start, coalesce(ts_end, ts_start))) FROM pressure_events),
             (SELECT max(ts) FROM dma_quality_overlay)) AS t""").fetchone()
    return row["t"]


def load(conn: Connection, as_of: datetime | None = None) -> Snapshot:
    if as_of is None:
        as_of = parse_ts(settings.as_of) if settings.as_of else data_clock(conn)
    if as_of is None:
        raise LookupError("no data loaded: run `make seed` first")
    q = lambda sql, *a: conn.execute(sql, a).fetchall()
    metrics = q("""SELECT dma_id, ts, metered_consumption_kl AS consumption, night_flow_kl_h AS night_flow,
                          inflow_kl AS inflow, apparent_loss_kl AS loss, quality_flags AS flags, origin
                   FROM dma_metrics WHERE ts <= %s ORDER BY dma_id, ts""", as_of)
    sensors = q("SELECT * FROM sensor_status")
    gs = conn.execute("SELECT value FROM feed_state WHERE key='global_ingest_status'").fetchone()
    return Snapshot(
        as_of=as_of,
        dmas={r["dma_id"]: r for r in q("SELECT dma_id, name, zone_code, centroid_lat, centroid_lon, "
                                         "population_est, geometry FROM dma ORDER BY dma_id")},
        metrics=_group(metrics),
        overlays=_group(q("SELECT dma_id, ts, flags, origin FROM dma_quality_overlay WHERE ts <= %s ORDER BY ts", as_of)),
        sensors=_group(sensors),
        pressure_events=_group(q("SELECT * FROM pressure_events WHERE ts_start <= %s ORDER BY ts_start", as_of)),
        work_orders=_group(q("SELECT * FROM work_orders ORDER BY opened_at")),
        reports=q("SELECT * FROM citizen_reports WHERE ts <= %s ORDER BY ts, report_id", as_of),
        sites=q("SELECT * FROM critical_sites ORDER BY site_id"),
        crews=q("SELECT * FROM crews ORDER BY crew_id"),
        landmarks=q("SELECT * FROM landmarks ORDER BY landmark_id"),
        global_status=(gs["value"]["status"] if gs else "ok"),
    )
