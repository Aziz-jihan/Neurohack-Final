"""Per-DMA metric features shared by the temporal and hydraulic roles.

Daily data. "Today" is the DMA's newest metric row at or before as_of. The baseline is
the `baseline_days` before that, excluding the `recent_days` just before today (that is
where a slow drift lives, so it must not pollute the baseline) and excluding rows that are
not clean (billing batches, stale, estimated).
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.analysis.snapshot import Snapshot
from app.config import settings

CLEAN = {"ok"}
MAD_TO_SIGMA = 1.4826


@dataclass
class MetricFeatures:
    dma_id: str
    current: dict | None
    current_ts: datetime | None = None
    baseline_n: int = 0
    baseline_generated_share: float = 0.0
    real_days: int = 0
    nf_median: float | None = None
    nf_sigma: float | None = None
    nf_now: float | None = None
    uplift_pct: float = 0.0
    nf_z: float = 0.0
    loss_median: float | None = None
    loss_now: float | None = None
    excess_loss_kl: float = 0.0
    inflow_median: float | None = None
    cons_median: float | None = None
    cons_dev_pct: float = 0.0
    inflow_dev_pct: float = 0.0
    cusum_value: float = 0.0
    cusum_alarm: bool = False
    cusum_since: datetime | None = None
    current_flags: list[str] = field(default_factory=list)
    overlay_flags: list[str] = field(default_factory=list)   # flags applied after the current row
    overlay_since: datetime | None = None
    recent_artifact_days: list[str] = field(default_factory=list)
    age_hours: float | None = None

    @property
    def data_flags(self) -> list[str]:
        flags = set(self.current_flags) | set(self.overlay_flags)
        return sorted(flags - {"ok"}) or ["ok"]

    @property
    def demand_surge(self) -> bool:
        """Consumption and inflow up together. With flat night flow a small rise is enough;
        with night flow also up, a leak explains small rises, so only a large one counts."""
        if self.current is None or self.inflow_dev_pct < 4:
            return False
        if abs(self.uplift_pct) < 8:
            return self.cons_dev_pct >= settings.demand_surge_pct
        return self.cons_dev_pct >= settings.demand_surge_with_leak_pct

    @property
    def usable(self) -> bool:
        return self.current is not None and self.baseline_n >= 7 and self.nf_median is not None


def _robust(values: list[float]) -> tuple[float, float]:
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    sigma = max(MAD_TO_SIGMA * mad, 0.01 * abs(med), 1e-6)  # floor: avoid divide-by-zero on flat data
    return med, sigma


def _pct(now: float | None, base: float | None) -> float:
    if now is None or not base:
        return 0.0
    return (now - base) / base * 100


def compute(snapshot: Snapshot, dma_id: str) -> MetricFeatures:
    rows = snapshot.metrics.get(dma_id, [])
    if not rows:
        return MetricFeatures(dma_id, None)
    cur = rows[-1]
    day0 = cur["ts"].replace(hour=0, minute=0, second=0, microsecond=0)
    base_end = day0 - timedelta(days=settings.recent_days)
    base_start = base_end - timedelta(days=settings.baseline_days)
    baseline = [r for r in rows if base_start <= r["ts"] < base_end and set(r["flags"]) <= CLEAN]
    f = MetricFeatures(dma_id, cur, current_ts=cur["ts"], baseline_n=len(baseline),
                       current_flags=list(cur["flags"]))
    f.real_days = len({r["ts"].date() for r in rows if r["origin"] != "generated"})
    f.age_hours = (snapshot.as_of - cur["ts"]).total_seconds() / 3600
    later = [o for o in snapshot.overlays.get(dma_id, []) if o["ts"] >= cur["ts"]]
    if later:
        f.overlay_flags = sorted({fl for o in later for fl in o["flags"]})
        f.overlay_since = min(o["ts"] for o in later)
    f.recent_artifact_days = [r["ts"].date().isoformat() for r in rows
                              if "billing_batch" in r["flags"] and r["ts"] >= day0 - timedelta(days=settings.recent_days)]
    if len(baseline) < 7:
        return f
    f.baseline_generated_share = round(sum(r["origin"] == "generated" for r in baseline) / len(baseline), 2)
    f.nf_median, f.nf_sigma = _robust([r["night_flow"] for r in baseline])
    f.nf_now = cur["night_flow"]
    f.uplift_pct = _pct(f.nf_now, f.nf_median)
    f.nf_z = (f.nf_now - f.nf_median) / f.nf_sigma
    with_inflow = [r for r in baseline if r["inflow"] is not None]
    if with_inflow:
        f.loss_median = statistics.median(r["loss"] for r in with_inflow)
        f.inflow_median = statistics.median(r["inflow"] for r in with_inflow)
    f.cons_median = statistics.median(r["consumption"] for r in baseline)
    f.loss_now = cur["loss"]
    if f.loss_now is not None and f.loss_median is not None:
        f.excess_loss_kl = f.loss_now - f.loss_median
    f.cons_dev_pct = _pct(cur["consumption"], f.cons_median)
    f.inflow_dev_pct = _pct(cur["inflow"], f.inflow_median)
    _cusum(f, [r for r in rows if r["ts"] >= base_end - timedelta(days=7) and "billing_batch" not in r["flags"]])
    return f


def _cusum(f: MetricFeatures, series: list[dict]) -> None:
    """One-sided upper CUSUM on night flow, in baseline-sigma units. Records when the current
    positive run started, which is the 'drifting since' date shown to operators."""
    s, start = 0.0, None
    for r in series:
        z = (r["night_flow"] - f.nf_median) / f.nf_sigma
        s_new = max(0.0, s + z - settings.cusum_k)
        if s == 0.0 and s_new > 0.0:
            start = r["ts"]
        if s_new == 0.0:
            start = None
        s = s_new
    f.cusum_value = round(s, 2)
    f.cusum_alarm = s > settings.cusum_h
    f.cusum_since = start if f.cusum_alarm else None


def compute_all(snapshot: Snapshot) -> dict[str, MetricFeatures]:
    return {d: compute(snapshot, d) for d in snapshot.dmas}
