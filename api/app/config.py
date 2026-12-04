"""Central configuration.

Every threshold, weight and version lives here so the fusion policy, ranker and
docs all read from one place. Values can be overridden with environment variables
(prefix NH_), e.g. NH_CONFIDENCE_REVIEW_THRESHOLD=0.55.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NH_", env_file=".env", extra="ignore")

    # --- Versions (exposed in every API response) ---
    api_version: str = "0.1.0"
    policy_version: str = "fusion-0.1.0"
    model_version: str = "roles-0.1.0"

    # --- Connections (no secrets hard-coded; real values come from env) ---
    database_url: str = "postgresql://neurahack:neurahack@db:5432/neurahack"
    redis_url: str = "redis://redis:6379/0"
    ranker_url: str = "http://ranker:8001"
    ranker_timeout_ms: int = 500
    db_schema: str = "public"  # tests use an isolated schema
    data_pack_dir: str = "/data/Data_Pack"  # mounted read-only by docker compose
    max_upload_bytes: int = 5_000_000
    generated_dir: str = "/data/generated"  # writable; validation-set exports

    # --- History extension (Phase 2) ---
    history_days: int = 35  # generated days before each DMA's earliest real row
    history_seed: int = 2026

    # --- R1 temporal ---
    baseline_days: int = 28
    night_hours_utc: tuple[int, ...] = (20, 21, 22, 23)  # 02:00-05:59 BD time (UTC+6)
    uplift_alert_pct: float = 10.0
    cusum_k: float = 0.5  # slack, in baseline-MAD units
    cusum_h: float = 5.0  # decision threshold, in baseline-MAD units
    isolation_forest_contamination: float = 0.05

    # --- R2 hydraulic ---
    low_pressure_window_hours: int = 6
    stale_full_decay_minutes: int = 120  # freshness falls linearly to 0 over this window
    default_wo_sla_days: int = 7

    # --- R3 reports ---
    report_window_hours: int = 6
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

    # --- Display ---
    local_tz: str = "Asia/Dhaka"


settings = Settings()
