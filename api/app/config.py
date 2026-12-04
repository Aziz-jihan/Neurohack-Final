"""Central configuration.

Every threshold, weight and version lives here so the fusion policy, ranker and
docs all read from one place. Values can be overridden with environment variables
(prefix NH_), e.g. NH_CONFIDENCE_REVIEW_THRESHOLD=0.55.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NH_", env_file=".env", extra="ignore")

    # --- Versions (exposed in every API response) ---
    api_version: str = "0.10.0"
    policy_version: str = "fusion-1.0.0"
    model_version: str = "roles-1.0.0"

    # --- Connections (no secrets hard-coded; real values come from env) ---
    database_url: str = "postgresql://neurahack:neurahack@db:5432/neurahack"
    redis_url: str = "redis://redis:6379/0"
    ranker_url: str = "http://ranker:8001"
    ranker_timeout_ms: int = 500
    breaker_base_backoff_s: float = 1.0   # Phase 10: first wait after a DB/Redis failure, doubled each time
    breaker_max_backoff_s: float = 10.0
    health_probe_interval_s: float = 5.0  # background DB/Redis probe while they are up (0 = off)
    ranker_recheck_seconds: float = 15.0  # GET /api/queue re-checks the ranker at most this often
    queue_cache_key: str = "nh:queue:latest"  # Redis key (schema name appended, so tests never collide)
    db_schema: str = "public"  # tests use an isolated schema
    data_pack_dir: str = "/data/Data_Pack"  # mounted read-only by docker compose
    max_upload_bytes: int = 5_000_000
    generated_dir: str = "/data/generated"  # writable; validation-set exports

    # --- History extension (Phase 2) ---
    history_days: int = 35  # generated days before each DMA's earliest real row
    history_seed: int = 2026

    # --- Analysis clock ---
    # Data time, not wall-clock time: defaults to the newest timestamp in the data.
    as_of: str | None = None
    disabled_roles: str = ""  # comma-separated role names, e.g. "hydraulic" (resilience demo)

    # --- R1 temporal (daily data) ---
    baseline_days: int = 28
    recent_days: int = 3  # days just before "today" kept out of the baseline (drift lives there)
    uplift_alert_pct: float = 10.0
    uplift_full_score_pct: float = 30.0
    metric_fresh_hours: float = 36.0  # a daily row is fresh for this long
    metric_stale_hours: float = 96.0
    demand_surge_pct: float = 5.0             # consumption rise that means demand, when night flow is flat
    demand_surge_with_leak_pct: float = 12.0  # ... and when night flow is also up (leak explains smaller rises)
    cusum_k: float = 0.5  # slack, in baseline-MAD units
    cusum_h: float = 5.0  # decision threshold, in baseline-MAD units
    isolation_forest_contamination: float = 0.05

    # --- R2 hydraulic ---
    low_pressure_window_hours: int = 6
    stale_full_decay_minutes: int = 120  # freshness falls linearly to 0 over this window
    default_wo_sla_days: int = 7

    # --- R3 reports ---
    report_window_hours: int = 6
    viral_min_reports: int = 5
    dedup_cosine_threshold: float = 0.80
    dedup_time_window_hours: int = 6
    gazetteer_fuzzy_threshold: int = 85

    # --- R4 impact ---
    critical_site_radius_m: int = 400

    # --- Fusion ---
    confidence_review_threshold: float = 0.60
    stale_confidence_cap: float = 0.50
    missing_role_confidence_cap: float = 0.60

    # --- Ranking weights (fallback ranker uses the same defaults) ---
    w_loss_risk: float = 0.35
    w_impact: float = 0.25
    w_sla_urgency: float = 0.15
    w_report_signal: float = 0.25

    # --- Crew suggestion (Phase 5): which crew types can do which next step, best first ---
    # A suggestion only; a human always confirms. "monitor" needs no crew.
    crew_skills_for_step: dict[str, list[str]] = {
        "acoustic_survey": ["acoustic_survey"],
        "verify_on_site": ["acoustic_survey", "pressure_survey", "meter_audit"],
        "pressure_check": ["pressure_survey", "acoustic_survey"],
        "dma_data_review": ["meter_audit"],
    }

    # --- Cases (Phase 6) ---
    seed_demo_case: bool = True   # `reset` (API/CLI) opens a demo case on queue rank #1 with a full owner chain

    # --- Display ---
    local_tz: str = "Asia/Dhaka"


settings = Settings()
