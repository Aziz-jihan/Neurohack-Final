"""Per-source upserts. Every writer is idempotent on the source's natural key."""

from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb


def write_dma_master(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    conn.execute(
        """INSERT INTO dma (dma_id, name, zone_code, centroid_lat, centroid_lon, population_est,
                            pipe_km_est, parent_dma_id, updated_at)
           VALUES (%(dma_id)s, %(name)s, %(zone_code)s, %(centroid_lat)s, %(centroid_lon)s,
                   %(population_est)s, %(pipe_km_est)s, %(parent_dma_id)s, now())
           ON CONFLICT (dma_id) DO UPDATE SET name=EXCLUDED.name, zone_code=EXCLUDED.zone_code,
             centroid_lat=EXCLUDED.centroid_lat, centroid_lon=EXCLUDED.centroid_lon,
             population_est=EXCLUDED.population_est, pipe_km_est=EXCLUDED.pipe_km_est,
             parent_dma_id=EXCLUDED.parent_dma_id, updated_at=now()""",
        _defaults(r, "population_est", "pipe_km_est", "parent_dma_id"),
    )


def write_dma_boundary(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    conn.execute("UPDATE dma SET geometry=%s, updated_at=now() WHERE dma_id=%s",
                 (Jsonb(r["geometry"]), r["dma_id"]))


def write_dma_metrics(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    inflow = r.get("inflow_kl")
    loss = None if inflow is None else round(inflow - r["metered_consumption_kl"], 3)
    conn.execute(
        """INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl,
                                    apparent_loss_kl, quality_flags, origin, ingest_run_id, ingested_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
           ON CONFLICT (dma_id, ts) DO UPDATE SET
             metered_consumption_kl=EXCLUDED.metered_consumption_kl,
             night_flow_kl_h=EXCLUDED.night_flow_kl_h, inflow_kl=EXCLUDED.inflow_kl,
             apparent_loss_kl=EXCLUDED.apparent_loss_kl, quality_flags=EXCLUDED.quality_flags,
             origin=EXCLUDED.origin, ingest_run_id=EXCLUDED.ingest_run_id, ingested_at=now()""",
        (r["dma_id"], r["ts"], r["metered_consumption_kl"], r["night_flow_kl_h"], inflow, loss,
         r["data_quality_flags"], origin, run_id),
    )
    # Labels are split off so inference code cannot read them by accident.
    tag = r.get("ground_truth_tag")
    if tag:
        conn.execute(
            """INSERT INTO validation_labels (dma_id, ts, ground_truth_tag, origin) VALUES (%s, %s, %s, %s)
               ON CONFLICT (dma_id, ts) DO UPDATE SET ground_truth_tag=EXCLUDED.ground_truth_tag,
                 origin=EXCLUDED.origin""",
            (r["dma_id"], r["ts"], tag, origin),
        )
    else:
        conn.execute("DELETE FROM validation_labels WHERE dma_id=%s AND ts=%s", (r["dma_id"], r["ts"]))


def write_pressure_event(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    r = _defaults(r, "ts_end", "sensor_id", "feed_status")
    conn.execute(
        """INSERT INTO pressure_events (event_id, dma_id, ts_start, ts_end, severity, pressure_kpa,
                                        sensor_id, feed_status, origin)
           VALUES (%(event_id)s, %(dma_id)s, %(ts_start)s, %(ts_end)s, %(severity)s, %(pressure_kpa)s,
                   %(sensor_id)s, %(feed_status)s, %(origin)s)
           ON CONFLICT (event_id) DO UPDATE SET dma_id=EXCLUDED.dma_id, ts_start=EXCLUDED.ts_start,
             ts_end=EXCLUDED.ts_end, severity=EXCLUDED.severity, pressure_kpa=EXCLUDED.pressure_kpa,
             sensor_id=EXCLUDED.sensor_id, feed_status=EXCLUDED.feed_status, origin=EXCLUDED.origin""",
        {**r, "origin": origin},
    )


def write_citizen_report(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    r = _defaults(r, "landmark", "dma_id_hint", "lat", "lon", "duplicate_of")
    conn.execute(
        """INSERT INTO citizen_reports (report_id, ts, channel, text, lang_label, landmark, dma_id_hint,
                                        lat, lon, duplicate_of, origin)
           VALUES (%(report_id)s, %(ts)s, %(channel)s, %(text)s, %(language)s, %(landmark)s,
                   %(dma_id_hint)s, %(lat)s, %(lon)s, %(duplicate_of)s, %(origin)s)
           ON CONFLICT (report_id) DO UPDATE SET ts=EXCLUDED.ts, channel=EXCLUDED.channel,
             text=EXCLUDED.text, lang_label=EXCLUDED.lang_label, landmark=EXCLUDED.landmark,
             dma_id_hint=EXCLUDED.dma_id_hint, lat=EXCLUDED.lat, lon=EXCLUDED.lon,
             duplicate_of=EXCLUDED.duplicate_of, origin=EXCLUDED.origin""",
        {**r, "origin": origin},
    )


WO_FIELDS = ["dma_id", "opened_at", "type", "status", "priority_hint", "sla_hours_remaining",
             "assignee_role", "closed_at", "resolution_code", "notes"]


def write_work_order(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    r = _defaults(r, *WO_FIELDS)
    conn.execute(
        """INSERT INTO work_orders (wo_id, dma_id, opened_at, type, status, priority_hint,
                                    sla_hours_remaining, assignee_role, closed_at, resolution_code,
                                    notes, origin, updated_at)
           VALUES (%(wo_id)s, %(dma_id)s, %(opened_at)s, %(type)s, %(status)s, %(priority_hint)s,
                   %(sla_hours_remaining)s, %(assignee_role)s, %(closed_at)s, %(resolution_code)s,
                   %(notes)s, %(origin)s, now())
           ON CONFLICT (wo_id) DO UPDATE SET dma_id=EXCLUDED.dma_id, opened_at=EXCLUDED.opened_at,
             type=EXCLUDED.type, status=EXCLUDED.status, priority_hint=EXCLUDED.priority_hint,
             sla_hours_remaining=EXCLUDED.sla_hours_remaining, assignee_role=EXCLUDED.assignee_role,
             closed_at=EXCLUDED.closed_at, resolution_code=EXCLUDED.resolution_code,
             notes=EXCLUDED.notes, origin=EXCLUDED.origin, updated_at=now()""",
        {**r, "origin": origin},
    )


def merge_work_order_update(conn: Connection, r: dict, run_id: int, origin: str) -> dict[str, Any]:
    """Scenario E: partial update merged by wo_id. Only fields present in the update change;
    everything else (e.g. assignee_role) is preserved. The diff is written to work_order_history."""
    cur = conn.execute("SELECT * FROM work_orders WHERE wo_id=%s FOR UPDATE", (r["wo_id"],)).fetchone()
    changes: dict[str, Any] = {}
    for field in ("status", "closed_at", "resolution_code", "notes"):
        if field not in r:
            continue
        old = cur[field]
        old_s = old.strftime("%Y-%m-%dT%H:%M:%SZ") if hasattr(old, "strftime") else old
        if old_s != r[field]:
            changes[field] = {"from": old_s, "to": r[field]}
    if changes:
        sets = ", ".join(f"{f}=%({f})s" for f in changes)
        conn.execute(f"UPDATE work_orders SET {sets}, updated_at=now() WHERE wo_id=%(wo_id)s",
                     {**{f: r[f] for f in changes}, "wo_id": r["wo_id"]})
        conn.execute("INSERT INTO work_order_history (wo_id, changes, origin) VALUES (%s, %s, %s)",
                     (r["wo_id"], Jsonb(changes), origin))
    return changes


def write_critical_site(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    conn.execute(
        """INSERT INTO critical_sites (site_id, name, site_type, dma_id, lat, lon)
           VALUES (%(site_id)s, %(name)s, %(site_type)s, %(dma_id)s, %(lat)s, %(lon)s)
           ON CONFLICT (site_id) DO UPDATE SET name=EXCLUDED.name, site_type=EXCLUDED.site_type,
             dma_id=EXCLUDED.dma_id, lat=EXCLUDED.lat, lon=EXCLUDED.lon""",
        r,
    )


def write_crew(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    r = _defaults(r, "assignee_role", "base_zone_code", "max_jobs_per_shift")
    conn.execute(
        """INSERT INTO crews (crew_id, crew_name, crew_type, assignee_role, shift, shift_start, shift_end,
                              status, base_zone_code, max_jobs_per_shift)
           VALUES (%(crew_id)s, %(crew_name)s, %(crew_type)s, %(assignee_role)s, %(shift)s,
                   %(shift_start)s, %(shift_end)s, %(status)s, %(base_zone_code)s, %(max_jobs_per_shift)s)
           ON CONFLICT (crew_id) DO UPDATE SET crew_name=EXCLUDED.crew_name, crew_type=EXCLUDED.crew_type,
             assignee_role=EXCLUDED.assignee_role, shift=EXCLUDED.shift, shift_start=EXCLUDED.shift_start,
             shift_end=EXCLUDED.shift_end, status=EXCLUDED.status, base_zone_code=EXCLUDED.base_zone_code,
             max_jobs_per_shift=EXCLUDED.max_jobs_per_shift""",
        r,
    )


def write_landmark(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    aliases = [a.strip() for a in r["aliases"].split("|") if a.strip()]
    conn.execute(
        """INSERT INTO landmarks (landmark_id, landmark, aliases, dma_id, lat, lon)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (landmark_id) DO UPDATE SET landmark=EXCLUDED.landmark, aliases=EXCLUDED.aliases,
             dma_id=EXCLUDED.dma_id, lat=EXCLUDED.lat, lon=EXCLUDED.lon""",
        (r["landmark_id"], r["landmark"], aliases, r["dma_id"], r["lat"], r["lon"]),
    )


def write_sensor_status(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    conn.execute(
        """INSERT INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, origin, applied_at)
           VALUES (%s, %s, %s, %s, %s, now())
           ON CONFLICT (sensor_id) DO UPDATE SET dma_id=EXCLUDED.dma_id, feed_status=EXCLUDED.feed_status,
             last_live_at=EXCLUDED.last_live_at, origin=EXCLUDED.origin, applied_at=now()""",
        (r["sensor_id"], r["dma_id"], r["feed_status"], r["last_live_at"], origin),
    )


def write_quality_overlay(conn: Connection, r: dict, run_id: int, origin: str) -> None:
    conn.execute(
        """INSERT INTO dma_quality_overlay (dma_id, ts, flags, origin, applied_at) VALUES (%s, %s, %s, %s, now())
           ON CONFLICT (dma_id, ts, origin) DO UPDATE SET flags=EXCLUDED.flags, applied_at=now()""",
        (r["dma_id"], r["ts"], r["data_quality_flags"], origin),
    )


def write_feed_state(conn: Connection, key: str, value: Any) -> None:
    conn.execute(
        """INSERT INTO feed_state (key, value, updated_at) VALUES (%s, %s, now())
           ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()""",
        (key, Jsonb(value)),
    )


def _defaults(r: dict, *keys: str) -> dict:
    return {**{k: None for k in keys}, **r}
