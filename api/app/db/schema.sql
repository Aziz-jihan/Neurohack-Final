-- NeuraHack data model (Phase 1: ingest tables).
-- Idempotent: safe to run on every start. Field names follow Data_Pack/schemas.

CREATE TABLE IF NOT EXISTS ingest_runs (
    run_id       BIGSERIAL PRIMARY KEY,
    source       TEXT NOT NULL,
    file_name    TEXT NOT NULL,
    origin       TEXT NOT NULL,
    accepted     INT  NOT NULL DEFAULT 0,
    rejected     INT  NOT NULL DEFAULT 0,
    warnings     JSONB NOT NULL DEFAULT '[]',
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS ingest_rejections (
    id           BIGSERIAL PRIMARY KEY,
    run_id       BIGINT REFERENCES ingest_runs(run_id) ON DELETE CASCADE,
    source       TEXT NOT NULL,
    file_name    TEXT NOT NULL,
    row_no       INT,
    reason       TEXT NOT NULL,
    redacted_raw JSONB,
    rejected_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS dma (
    dma_id         TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    zone_code      TEXT NOT NULL,
    centroid_lat   DOUBLE PRECISION NOT NULL,
    centroid_lon   DOUBLE PRECISION NOT NULL,
    population_est INT,
    pipe_km_est    DOUBLE PRECISION,
    parent_dma_id  TEXT,
    geometry       JSONB,            -- GeoJSON geometry; NULL when no polygon was provided
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Daily metrics. ts = start of the UTC day (or an intraday point-in-time check).
-- ground_truth_tag is deliberately NOT stored here: see validation_labels.
CREATE TABLE IF NOT EXISTS dma_metrics (
    dma_id                 TEXT NOT NULL REFERENCES dma(dma_id),
    ts                     TIMESTAMPTZ NOT NULL,
    metered_consumption_kl DOUBLE PRECISION NOT NULL,
    night_flow_kl_h        DOUBLE PRECISION NOT NULL,
    inflow_kl              DOUBLE PRECISION,
    apparent_loss_kl       DOUBLE PRECISION,   -- inflow_kl - metered_consumption_kl
    quality_flags          TEXT[] NOT NULL,
    origin                 TEXT NOT NULL,      -- original | generated | scenario_X
    ingest_run_id          BIGINT,
    ingested_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (dma_id, ts)
);

-- Offline validation only. Production code (roles, fusion, ranker) must never read this table.
CREATE TABLE IF NOT EXISTS validation_labels (
    dma_id           TEXT NOT NULL,
    ts               TIMESTAMPTZ NOT NULL,
    ground_truth_tag TEXT NOT NULL,
    origin           TEXT NOT NULL,
    PRIMARY KEY (dma_id, ts)
);

-- Flag-only overlays (Scenario C): last known metric values stay as they are;
-- these flags say from when the data must be treated as stale/estimated.
CREATE TABLE IF NOT EXISTS dma_quality_overlay (
    dma_id     TEXT NOT NULL REFERENCES dma(dma_id),
    ts         TIMESTAMPTZ NOT NULL,
    flags      TEXT[] NOT NULL,
    origin     TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (dma_id, ts, origin)
);

CREATE TABLE IF NOT EXISTS sensor_status (
    sensor_id    TEXT PRIMARY KEY,
    dma_id       TEXT NOT NULL REFERENCES dma(dma_id),
    feed_status  TEXT NOT NULL,        -- live | stale | offline
    last_live_at TIMESTAMPTZ NOT NULL,
    origin       TEXT NOT NULL,
    applied_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS feed_state (
    key        TEXT PRIMARY KEY,
    value      JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS pressure_events (
    event_id     TEXT PRIMARY KEY,
    dma_id       TEXT NOT NULL REFERENCES dma(dma_id),
    ts_start     TIMESTAMPTZ NOT NULL,
    ts_end       TIMESTAMPTZ,
    severity     TEXT NOT NULL,
    pressure_kpa DOUBLE PRECISION NOT NULL,
    sensor_id    TEXT,
    feed_status  TEXT,
    origin       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS citizen_reports (
    report_id         TEXT PRIMARY KEY,
    ts                TIMESTAMPTZ NOT NULL,
    channel           TEXT NOT NULL,
    text              TEXT NOT NULL,
    lang_label        TEXT NOT NULL,       -- as supplied (may be wrong)
    landmark          TEXT,
    dma_id_hint       TEXT,
    lat               DOUBLE PRECISION,
    lon               DOUBLE PRECISION,
    duplicate_of      TEXT,
    origin            TEXT NOT NULL,
    -- filled by R3 (Phase 3)
    lang_detected     TEXT,
    dma_resolved      TEXT,
    resolution_method TEXT,
    cluster_id        TEXT,
    category          TEXT
);

CREATE TABLE IF NOT EXISTS work_orders (
    wo_id               TEXT PRIMARY KEY,
    dma_id              TEXT NOT NULL REFERENCES dma(dma_id),
    opened_at           TIMESTAMPTZ NOT NULL,
    type                TEXT NOT NULL,
    status              TEXT NOT NULL,
    priority_hint       TEXT,
    sla_hours_remaining DOUBLE PRECISION,
    assignee_role       TEXT,
    closed_at           TIMESTAMPTZ,
    resolution_code     TEXT,
    notes               TEXT,
    origin              TEXT NOT NULL,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS work_order_history (
    id      BIGSERIAL PRIMARY KEY,
    wo_id   TEXT NOT NULL,
    at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    changes JSONB NOT NULL,   -- {field: {"from": old, "to": new}}
    origin  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS critical_sites (
    site_id   TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    site_type TEXT NOT NULL,
    dma_id    TEXT NOT NULL REFERENCES dma(dma_id),
    lat       DOUBLE PRECISION NOT NULL,
    lon       DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS crews (
    crew_id            TEXT PRIMARY KEY,
    crew_name          TEXT NOT NULL,
    crew_type          TEXT NOT NULL,
    assignee_role      TEXT,
    shift              TEXT NOT NULL,
    shift_start        TIMESTAMPTZ NOT NULL,
    shift_end          TIMESTAMPTZ NOT NULL,
    status             TEXT NOT NULL,
    base_zone_code     TEXT,
    max_jobs_per_shift INT
);

CREATE TABLE IF NOT EXISTS landmarks (
    landmark_id TEXT PRIMARY KEY,
    landmark    TEXT NOT NULL,
    aliases     TEXT[] NOT NULL,
    dma_id      TEXT NOT NULL REFERENCES dma(dma_id),
    lat         DOUBLE PRECISION NOT NULL,
    lon         DOUBLE PRECISION NOT NULL
);

-- Phase 3: intelligence role outputs (one run = all roles over all DMAs at one as_of time)
CREATE TABLE IF NOT EXISTS role_runs (
    run_id        BIGSERIAL PRIMARY KEY,
    as_of         TIMESTAMPTZ NOT NULL,
    model_version TEXT NOT NULL,
    role_status   JSONB NOT NULL,            -- {role: "ok" | "failed: ..." | "disabled"}
    summary       JSONB NOT NULL DEFAULT '{}',
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS role_outputs (
    run_id        BIGINT NOT NULL REFERENCES role_runs(run_id) ON DELETE CASCADE,
    role          TEXT NOT NULL,
    dma_id        TEXT NOT NULL,
    score         DOUBLE PRECISION NOT NULL,
    confidence    DOUBLE PRECISION NOT NULL,
    freshness     DOUBLE PRECISION NOT NULL,
    pattern_tags  TEXT[] NOT NULL,
    evidence      JSONB NOT NULL,
    model_version TEXT NOT NULL,
    PRIMARY KEY (run_id, role, dma_id)
);

-- Phase 4: fused decision per DMA per run (the queue is built from these)
CREATE TABLE IF NOT EXISTS fusion_results (
    run_id          BIGINT NOT NULL REFERENCES role_runs(run_id) ON DELETE CASCADE,
    dma_id          TEXT NOT NULL,
    pattern         TEXT NOT NULL,
    next_step       TEXT NOT NULL,
    confidence      DOUBLE PRECISION NOT NULL,
    review_required BOOLEAN NOT NULL,
    priority        DOUBLE PRECISION NOT NULL,
    degraded        BOOLEAN NOT NULL,
    frozen_at       TEXT,
    rules_fired     TEXT[] NOT NULL,
    result          JSONB NOT NULL,
    policy_version  TEXT NOT NULL,
    PRIMARY KEY (run_id, dma_id)
);

-- Phase 5: ranked queue snapshots (one per re-rank). The newest is also cached in Redis.
-- queue_items lets rank freezing look back for a DMA's last non-degraded priority.
CREATE TABLE IF NOT EXISTS queue_snapshots (
    snapshot_id    BIGSERIAL PRIMARY KEY,
    run_id         BIGINT REFERENCES role_runs(run_id) ON DELETE CASCADE,
    data_as_of     TIMESTAMPTZ NOT NULL,
    computed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    ranker_mode    TEXT NOT NULL,          -- model | fallback
    ranker_version TEXT NOT NULL,
    payload        JSONB NOT NULL          -- the full /api/queue response
);

CREATE TABLE IF NOT EXISTS queue_items (
    snapshot_id    BIGINT NOT NULL REFERENCES queue_snapshots(snapshot_id) ON DELETE CASCADE,
    dma_id         TEXT NOT NULL,
    rank           INT NOT NULL,
    priority       DOUBLE PRECISION NOT NULL,   -- as shown (frozen value when rank_frozen)
    priority_live  DOUBLE PRECISION NOT NULL,   -- what this run computed
    degraded       BOOLEAN NOT NULL,
    rank_frozen    BOOLEAN NOT NULL,
    suggested_crew TEXT,
    PRIMARY KEY (snapshot_id, dma_id)
);

-- Phase 6: cases (a human-owned investigation of one DMA) and their append-only audit trail.
CREATE TABLE IF NOT EXISTS cases (
    case_no            BIGSERIAL PRIMARY KEY,
    case_id            TEXT GENERATED ALWAYS AS ('CASE-' || lpad(case_no::text, 4, '0')) STORED UNIQUE,
    dma_id             TEXT NOT NULL REFERENCES dma(dma_id),
    status             TEXT NOT NULL,
    owner              TEXT NOT NULL,          -- who is accountable (e.g. night coordinator)
    assigned_to        TEXT,                   -- crew id or person, set only by a human 'assign'
    assigned_role      TEXT,                   -- e.g. crew_lead_night (from the crew / work order)
    next_step          TEXT,
    pattern_at_open    TEXT,
    linked_wo          TEXT,
    linked_wo_status   TEXT,                   -- last WO status seen; changes are audited
    priority_at_open   DOUBLE PRECISION,
    confidence_at_open DOUBLE PRECISION,
    snapshot_at_open   BIGINT,
    data_as_of_at_open TIMESTAMPTZ,
    resolution_code    TEXT,
    close_reason       TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- At most one open case per DMA.
CREATE UNIQUE INDEX IF NOT EXISTS cases_one_open_per_dma ON cases (dma_id)
    WHERE status NOT IN ('RESOLVED', 'CLOSED_FALSE_POSITIVE');

CREATE TABLE IF NOT EXISTS case_audit (
    id          BIGSERIAL PRIMARY KEY,
    case_id     TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),   -- wall-clock time of the action
    data_as_of  TIMESTAMPTZ,                          -- data clock when it happened
    actor       TEXT NOT NULL,
    actor_role  TEXT,
    action      TEXT NOT NULL,
    from_status TEXT,
    to_status   TEXT,
    note        TEXT,
    details     JSONB NOT NULL DEFAULT '{}'
);
