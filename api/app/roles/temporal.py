"""R1 Temporal / NRW anomaly role.

Question it answers: "Does this DMA's own history say water is being lost?"

Signals (all against the DMA's robust baseline, see analysis/features.py):
  * night-flow uplift %        - the classic physical-leak signal (min night flow rises)
  * apparent-loss widening     - inflow minus billed consumption grows
  * CUSUM drift                - catches a slow ramp and records when it started
  * Isolation Forest           - pooled model over all DMAs' baseline days on normalised
                                 [night-flow dev, loss dev, consumption dev]; a supporting vote
Artifact guard: a billing_batch row, or consumption up while inflow is flat and apparent
loss goes negative, is a metering artifact, not a leak: the score is discounted and tagged.
Demand surge: consumption and inflow up together with flat night flow is tagged as demand.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
from sklearn.ensemble import IsolationForest

from app.analysis.features import CLEAN, MetricFeatures
from app.analysis.snapshot import Snapshot
from app.config import settings
from app.roles.base import RoleOutput, clip01

ROLE = "temporal"
VERSION = "temporal-1.0.0"
W = {"night_flow": 0.45, "loss": 0.25, "cusum": 0.15, "iforest": 0.15}
ARTIFACT_SCORE_CAP = 0.15


def _vector(row: dict, f: MetricFeatures) -> list[float]:
    loss_dev = ((row["loss"] or 0) - (f.loss_median or 0)) / (f.inflow_median or 1)
    return [row["night_flow"] / f.nf_median - 1, loss_dev, row["consumption"] / f.cons_median - 1]


def fit_iforest(snapshot: Snapshot, feats: dict[str, MetricFeatures]) -> IsolationForest | None:
    """Fit on clean baseline days of every DMA (pooled: one DMA alone has too few days)."""
    X = []
    for d, f in feats.items():
        if not f.usable:
            continue
        end = f.current_ts.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=settings.recent_days)
        X += [_vector(r, f) for r in snapshot.metrics[d]
              if r["ts"] < end and set(r["flags"]) <= CLEAN and r["inflow"] is not None]
    if len(X) < 30:
        return None
    return IsolationForest(n_estimators=150, contamination=settings.isolation_forest_contamination,
                           random_state=0).fit(np.array(X))


def _freshness(f: MetricFeatures) -> float:
    age = f.age_hours or 0.0
    if age <= settings.metric_fresh_hours:
        fr = 1.0
    else:
        span = settings.metric_stale_hours - settings.metric_fresh_hours
        fr = max(0.2, 1 - (age - settings.metric_fresh_hours) / span * 0.8)
    flags = set(f.current_flags) | set(f.overlay_flags)
    if "stale" in flags:
        fr = min(fr, 0.35)
    elif flags & {"estimated", "interpolated"}:
        fr = min(fr, 0.6)
    return fr


def assess(f: MetricFeatures, model: IsolationForest | None) -> RoleOutput:
    if f.current is None:
        return RoleOutput(ROLE, f.dma_id, 0, 0.1, 0, ["no_metric_data"], {"note": "no metrics for this DMA"}, VERSION)
    fr = _freshness(f)
    if not f.usable:
        return RoleOutput(ROLE, f.dma_id, 0, 0.2, fr, ["insufficient_baseline"],
                          {"baseline_days_available": f.baseline_n, "needed": 7}, VERSION)
    cur = f.current
    tags: list[str] = []
    s_nf = clip01(f.uplift_pct / settings.uplift_full_score_pct) if f.uplift_pct > 0 else 0.0
    loss_scale = max(0.08 * (f.inflow_median or 0), 1.0)
    s_loss = clip01(f.excess_loss_kl / loss_scale)
    recovered = f.cusum_alarm and f.uplift_pct < settings.uplift_alert_pct / 2
    s_cusum = 0.0 if recovered else (1.0 if f.cusum_alarm else 0.5 * clip01(f.cusum_value / settings.cusum_h))
    if_anomaly, if_outlier = 0.0, False
    if model is not None and cur["inflow"] is not None:
        df = float(model.decision_function(np.array([_vector(cur, f)]))[0])
        if_anomaly, if_outlier = clip01(-df / 0.15), df < 0
    score = W["night_flow"] * s_nf + W["loss"] * s_loss + W["cusum"] * s_cusum + W["iforest"] * if_anomaly

    if f.uplift_pct >= settings.uplift_alert_pct:
        tags.append("night_flow_uplift")
    if s_loss >= 0.5:
        tags.append("apparent_loss_widening")
    if f.cusum_alarm and not recovered:
        tags.append("drift")
    if recovered:
        tags.append("returned_to_baseline")
    if f.demand_surge:
        tags.append("demand_surge")  # alone, or on top of a leak (Scenario D): both causes are shown
    artifact = "billing_batch" in f.current_flags or (
        f.cons_dev_pct >= 10 and abs(f.inflow_dev_pct) < 3 and (f.loss_now or 0) < 0)
    if artifact:
        tags.append("probable_metering_artifact")
        score = min(score, ARTIFACT_SCORE_CAP)

    # Confidence: enough baseline, clean current data, and the physical signals agreeing.
    coverage = min(1.0, f.baseline_n / settings.baseline_days)
    flags = set(f.data_flags)
    quality = 0.5 if "stale" in flags else (0.7 if flags & {"estimated", "interpolated"} else 1.0)
    physical = ("night_flow_uplift" in tags) + ("apparent_loss_widening" in tags)
    agreement = 1.0 if physical == 2 else (0.8 if physical == 1 else 0.9)
    if artifact:
        agreement = 0.85  # confident it is an artifact, not confident about loss
    confidence = 0.95 * coverage * quality * agreement

    band = None
    if not artifact and ("night_flow_uplift" in tags or "apparent_loss_widening" in tags):
        est = [max(0.0, f.excess_loss_kl), max(0.0, (f.nf_now - f.nf_median) * 24)]
        band = [round(min(est), 1), round(max(est), 1)]
    evidence = {
        "current_day": cur["ts"].date().isoformat(), "current_origin": cur["origin"],
        "night_flow_kl_h": f.nf_now, "baseline_night_flow_kl_h": round(f.nf_median, 2),
        "night_flow_uplift_pct": round(f.uplift_pct, 1), "night_flow_z": round(f.nf_z, 1),
        "apparent_loss_kl_day": f.loss_now, "baseline_apparent_loss_kl_day": _r(f.loss_median),
        "excess_apparent_loss_kl_day": round(f.excess_loss_kl, 1),
        "consumption_change_pct": round(f.cons_dev_pct, 1), "inflow_change_pct": round(f.inflow_dev_pct, 1),
        "cusum": f.cusum_value, "drift_since": f.cusum_since.date().isoformat() if f.cusum_since and not recovered else None,
        "isolation_forest_outlier": if_outlier, "isolation_forest_anomaly": round(if_anomaly, 2),
        "estimated_nrw_band_kl_day": band,
        "artifact_flag": artifact, "recent_billing_batch_days": f.recent_artifact_days,
        "data_flags": f.data_flags,
        "baseline_window_days": f.baseline_n, "baseline_generated_share": f.baseline_generated_share,
        "real_history_days": f.real_days,
        "components": {"night_flow": round(s_nf, 2), "loss": round(s_loss, 2), "cusum": round(s_cusum, 2),
                       "iforest": round(if_anomaly, 2)},
    }
    return RoleOutput(ROLE, f.dma_id, score, confidence, fr, tags, evidence, VERSION)


def run(snapshot: Snapshot, feats: dict[str, MetricFeatures], model: IsolationForest | None = None,
        fit: bool = True) -> dict[str, RoleOutput]:
    if model is None and fit:
        model = fit_iforest(snapshot, feats)
    return {d: assess(f, model) for d, f in feats.items()}


def _r(x):
    return None if x is None else round(x, 1)
