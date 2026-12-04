"""Fusion policy layer: turns four role outputs into one decision-support item per DMA.

Explicit, versioned rules (no learned weights), so every decision can be explained and audited.
Each rule that fires is recorded in `rules_fired`.

  F1 metering artifact, nothing else agrees  -> metering_artifact_suspected, data review, loss risk discounted
  F2 reports high, meters and pressure flat  -> report_driven, verify on site first, confidence capped
  F3 physical loss signal + report cluster   -> signals agree, confidence up, acoustic survey
  F4 any input stale / offline               -> confidence capped, rank frozen at last good time, delay caveat
  F5 a role missing (disabled / failed)      -> fuse the rest, coverage down, "role X unavailable", review
  F6 roles disagree                          -> conflict recorded with alternatives, confidence capped (medium)
  F7 leak signal + demand surge              -> both causes named (multi-cause narrative)
  F8 confidence below threshold              -> review_required (the system never dispatches by itself)

Confidence = agreement x freshness_factor x coverage x lead_confidence, then rule caps.
  agreement       = 0.5 + 0.5 x (weighted share of detector roles that point the same way as the lead)
  freshness       = 0.5 + 0.5 x min(freshness of available roles)
  coverage        = available roles / 4
  lead_confidence = weighted mean confidence of the roles carrying the leading signal

Wording is deliberately soft ("suspected", "needs verification", "unusual pattern"); a test
checks that no fused text accuses anyone.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

from app.config import settings
from app.roles.base import ROLE_NAMES, RoleOutput, clip01

POLICY_VERSION = settings.policy_version
DETECTOR_W = {"temporal": 0.45, "hydraulic": 0.35, "reports": 0.20}   # impact is context, not a detector
UP, QUIET = 0.40, 0.20
PHYSICAL_TAGS = {"night_flow_uplift", "apparent_loss_widening"}

HUMAN_DECIDES = [
    "Whether to send a crew, and which one (the system only suggests).",
    "Whether the suspected loss is real, after field verification.",
    "Any customer, billing or enforcement action: the system makes no such decision.",
]


@dataclass
class FusionResult:
    dma_id: str
    dma_name: str
    pattern: str
    next_step: str
    headline: str
    confidence: float
    review_required: bool
    factors: dict[str, float]
    priority: float                     # preliminary (fallback-ranker formula); Phase 5 ranker may override
    caveats: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)
    rules_fired: list[str] = field(default_factory=list)
    degraded: bool = False
    frozen_at: str | None = None        # last good data time when inputs are stale/offline
    roles: dict[str, dict] = field(default_factory=dict)
    confidence_parts: dict[str, float] = field(default_factory=dict)
    human_decides: list[str] = field(default_factory=lambda: list(HUMAN_DECIDES))
    auto_dispatch: bool = False         # never true: dispatch always needs a human
    policy_version: str = POLICY_VERSION

    def to_dict(self) -> dict:
        return asdict(self)


def weighted_priority(f: dict[str, float]) -> float:
    return round(settings.w_loss_risk * f["loss_risk"] + settings.w_impact * f["impact"]
                 + settings.w_sla_urgency * f["sla_urgency"] + settings.w_report_signal * f["report_signal"], 3)


def _up(o: RoleOutput | None) -> bool:
    return o is not None and o.score >= UP


def _quiet(o: RoleOutput | None) -> bool:
    return o is None or o.score < QUIET


def _iso(dt: datetime | str | None) -> str | None:
    if dt is None or isinstance(dt, str):
        return dt
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def fuse(dma_id: str, outs: dict[str, RoleOutput], role_status: dict[str, str], dma_name: str = "",
         as_of: datetime | None = None) -> FusionResult:
    T, H, R, I = (outs.get(r) for r in ROLE_NAMES)
    tT = set(T.pattern_tags) if T else set()
    tH = set(H.pattern_tags) if H else set()
    tR = set(R.pattern_tags) if R else set()
    rules: list[str] = []
    caveats: list[str] = []
    conflicts: list[str] = []
    alternatives: list[str] = []
    caps: list[float] = []

    # ---- factors (0..1, before ranking weights) ----
    t, h = (T.score if T else 0.0), (H.score if H else 0.0)
    loss_risk = 1 - (1 - t) * (1 - 0.5 * h)          # noisy-OR: pressure stress counts half
    factors = {
        "loss_risk": loss_risk,
        "impact": I.score if I else 0.0,
        "sla_urgency": float(I.evidence.get("sla_urgency", 0.0)) if I else 0.0,
        "report_signal": R.score if R else 0.0,
    }

    physical = T is not None and _up(T) and bool(tT & PHYSICAL_TAGS)
    artifact = "probable_metering_artifact" in tT
    pressure = _up(H) and "pressure_stress" in tH
    cluster = _up(R) and "report_cluster" in tR
    viral = "viral_flood" in tR

    # ---- pattern & next step ----
    if artifact and _quiet(H) and _quiet(R):                                              # F1
        rules.append("F1")
        pattern, step = "metering_artifact_suspected", "dma_data_review"
        factors["loss_risk"] *= 0.3
        days = ", ".join(T.evidence.get("recent_billing_batch_days") or []) or T.evidence.get("current_day")
        caveats.append(f"Billing batch on {days}: consumption rose with flat inflow, so apparent loss went "
                       "negative. This looks like a metering/billing artifact, not a physical leak.")
        alternatives.append("A real loss hidden by the billing batch: re-check night flow over the next days.")
    elif physical and "demand_surge" in tT:                                                # F7
        rules.append("F7")
        pattern, step = "night_flow_uplift+demand_surge", "acoustic_survey"
        caveats.append("Two causes overlap: higher consumption and inflow point to a demand surge (e.g. heat), "
                       "while rising minimum night flow points to physical loss. Night flow is the more reliable "
                       "loss signal because demand is low at night.")
        alternatives.append("Demand surge only: check whether night flow returns to baseline as demand falls.")
    elif physical:
        parts = ["night_flow_uplift" if "night_flow_uplift" in tT else "apparent_loss_widening"]
        if pressure:
            parts.append("pressure_stress")
        if cluster and not viral:
            parts.append("report_cluster")
            rules.append("F3")
        pattern, step = "+".join(parts), "acoustic_survey"
    elif _up(R) and _quiet(T) and (_quiet(H) or "no_pressure_feed" in tH):                 # F2
        rules.append("F2")
        pattern, step = "report_driven", "verify_on_site"
        caps.append(0.5)
        ev = R.evidence
        caveats.append(f"Meters and pressure show nothing unusual; {ev['raw_reports_window']} reports in the last "
                       f"{ev['window_hours']} h collapse to {ev['unique_clusters']} distinct complaints. "
                       "Needs verification before any crew is committed.")
        if viral:
            caveats.append(f"{round(ev['social_share'] * 100)}% came from social media within "
                           f"{ev['burst_span_minutes']} min: possible repost/rumour wave.")
        alternatives += ["Local supply problem below DMA-meter level (building pump, service line).",
                         "Repost or rumour wave on social media.",
                         "Scheduled supply interruption not communicated."]
    elif pressure:
        pattern, step = "pressure_stress", "pressure_check"
        if "demand_driven_pressure_drop" in tH:
            alternatives.append("Demand-driven pressure drop (consumption is up), not a network fault.")
    elif artifact:
        pattern, step = "metering_artifact_suspected", "dma_data_review"
        factors["loss_risk"] *= 0.3
    else:
        pattern, step = "no_significant_signal", "monitor"

    # ---- F6: disagreements ----
    if artifact and not (_quiet(H) and _quiet(R)):
        rules.append("F6")
        conflicts.append("Temporal role sees a billing/metering artifact, but pressure or reports still point "
                         "to a problem.")
        alternatives.append("Artifact and a separate field problem at the same time.")
        caps.append(0.65)
    # Pressure staying normal is NOT by itself evidence against a leak (many leaks never drop
    # pressure); it is a conflict only when night flow AND citizen reports both say "problem".
    if physical and cluster and H is not None and "no_pressure_feed" not in tH \
            and not tH & {"feed_stale", "feed_offline"} and _quiet(H):
        rules.append("F6")
        conflicts.append("Night flow and citizen reports suggest loss, but the live pressure feed shows no stress.")
        alternatives += ["A leak too small to drop pressure.", "Inflow meter drift."]
        caps.append(0.65)
    if physical and viral:
        rules.append("F6")
        conflicts.append("Physical loss signal plus a viral report wave: reports may exaggerate the scale.")
        caps.append(0.65)
    if (physical or pressure) and "demand_driven_pressure_drop" in tH and "F7" not in rules:
        alternatives.append("Pressure drop explained by higher demand.")

    # ---- F5: missing roles ----
    missing = [r for r in ROLE_NAMES if r not in outs]
    for r in missing:
        status = role_status.get(r, "unavailable")
        caveats.append(f"{r.capitalize()} role unavailable ({status.split(':')[0]}); fused from the remaining roles.")
    if missing:
        rules.append("F5")
        caps.append(settings.missing_role_confidence_cap)

    # ---- F4: stale / offline inputs ----
    stale_bits, frozen_at = [], None
    if H is not None and tH & {"feed_stale", "feed_offline"}:
        for s in H.evidence.get("sensor_feed", []):
            if s["status"] != "live":
                mins = s.get("minutes_since_live")
                stale_bits.append(f"pressure sensor {s['sensor_id']} {s['status']}"
                                  + (f" since {s['last_live_at']} ({mins} min)" if s.get("last_live_at") else ""))
                frozen_at = min(filter(None, [frozen_at, s.get("last_live_at")]), default=None)
    if T is not None and "stale" in T.evidence.get("data_flags", []):
        stale_bits.append(f"metrics flagged {', '.join(T.evidence['data_flags'])}")
        frozen_at = frozen_at or T.evidence.get("current_day")
    degraded = bool(stale_bits)
    if degraded:
        rules.append("F4")
        caps.append(settings.stale_confidence_cap)
        last = []
        if H is not None and H.evidence.get("last_known_pressure_kpa") is not None:
            last.append(f"last pressure {H.evidence['last_known_pressure_kpa']} kPa at {H.evidence['last_known_pressure_at']}")
        caveats.append("Data delayed: " + "; ".join(stale_bits) + ". Showing last known values with their original "
                       "timestamps" + (f" ({'; '.join(last)})" if last else "") + ". Rank frozen until data recovers.")

    # ---- confidence ----
    avail = {r: o for r, o in outs.items() if r in DETECTOR_W}
    lead = {r for r, o in avail.items() if _up(o)}
    if lead:
        agree = sum(DETECTOR_W[r] for r in lead) + 0.5 * sum(DETECTOR_W[r] for r, o in avail.items()
                                                                if r not in lead and not _quiet(o))
        agree /= sum(DETECTOR_W[r] for r in avail) or 1
        lead_conf = sum(DETECTOR_W[r] * avail[r].confidence for r in lead) / sum(DETECTOR_W[r] for r in lead)
    else:
        agree = 1.0  # all detectors quiet: they agree there is nothing to see
        lead_conf = (sum(DETECTOR_W[r] * o.confidence for r, o in avail.items()) / sum(DETECTOR_W[r] for r in avail)) \
            if avail else 0.0
    agreement = 0.5 + 0.5 * agree
    min_fresh = min((o.freshness for o in outs.values()), default=0.0)
    coverage = len(outs) / len(ROLE_NAMES)
    conf = agreement * (0.5 + 0.5 * min_fresh) * coverage * lead_conf
    if "F3" in rules:
        conf += 0.05  # independent signals agree
    for c in caps:
        conf = min(conf, c)
    conf = round(clip01(conf), 3)

    # ---- F8: review ----
    # Items with nothing to act on ("monitor") are not pushed into review; everything else
    # that is uncertain, degraded, conflicted, report-only or an artifact needs a human look.
    actionable = pattern != "no_significant_signal"
    low = conf < settings.confidence_review_threshold
    if actionable and low:
        rules.append("F8")
    review = actionable and (low or bool(set(rules) & {"F1", "F2", "F4", "F5", "F6"}))

    factors = {k: round(clip01(v), 3) for k, v in factors.items()}
    roles = {r: ({"score": o.score, "confidence": o.confidence, "freshness": o.freshness, "status": "ok",
                  "tags": o.pattern_tags} if (o := outs.get(r)) else
                 {"score": None, "confidence": None, "freshness": None, "status": role_status.get(r, "unavailable"),
                  "tags": []}) for r in ROLE_NAMES}
    return FusionResult(
        dma_id=dma_id, dma_name=dma_name, pattern=pattern, next_step=step,
        headline=headline(pattern, T, H, R), confidence=conf, review_required=review,
        factors=factors, priority=weighted_priority(factors), caveats=caveats, conflicts=conflicts,
        alternatives=_dedup(alternatives), rules_fired=_dedup(rules), degraded=degraded, frozen_at=_iso(frozen_at),
        roles=roles,
        confidence_parts={"agreement": round(agreement, 3), "freshness_factor": round(0.5 + 0.5 * min_fresh, 3),
                          "coverage": coverage, "lead_confidence": round(lead_conf, 3)},
    )


def headline(pattern: str, T, H, R) -> str:
    """One line in safe wording, numbers taken only from role evidence."""
    te = T.evidence if T else {}
    if pattern.startswith("night_flow_uplift") or pattern.startswith("apparent_loss_widening"):
        s = f"Suspected physical loss: night flow {te.get('night_flow_uplift_pct', 0):+.0f}% vs baseline"
        if te.get("drift_since"):
            s += f", drifting since {te['drift_since']}"
        if te.get("estimated_nrw_band_kl_day"):
            lo, hi = te["estimated_nrw_band_kl_day"]
            s += f"; est. {lo:.0f}–{hi:.0f} kL/day"
        if "demand_surge" in pattern:
            s += "; demand also up"
        if "report_cluster" in pattern and R:
            s += f"; {R.evidence['unique_clusters']} distinct citizen complaints"
        return s
    if pattern == "report_driven" and R:
        e = R.evidence
        return (f"Unverified report cluster: {e['raw_reports_window']} reports, {e['unique_clusters']} distinct; "
                "meters and pressure normal. Verify first")
    if pattern == "metering_artifact_suspected":
        return (f"Unusual billing pattern: consumption {te.get('consumption_change_pct', 0):+.0f}% with inflow "
                f"{te.get('inflow_change_pct', 0):+.0f}%. Probable metering artifact, needs data review")
    if pattern == "pressure_stress" and H:
        e = H.evidence
        return (f"Pressure stress: {e['low_pressure_events_24h']} low-pressure event(s), last "
                f"{e['last_known_pressure_kpa']} kPa at {e['last_known_pressure_at']}")
    return "No unusual pattern"


def _dedup(xs: list[str]) -> list[str]:
    return list(dict.fromkeys(xs))
