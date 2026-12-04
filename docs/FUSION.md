# Fusion policy (`fusion-1.0.0`)

Code: `api/app/fusion/policy.py`. Rules are explicit and versioned (no learned weights), so every
decision can be explained. Each item records the rules that fired (`rules_fired`), and every
decision is logged as a `fusion_decision` event and counted in `fusion_decisions_total{pattern,review_required}`.

## Inputs and outputs

**In:** the four role outputs for one DMA (any may be missing) and each role's run status.
**Out (per DMA):** `pattern`, `next_step`, `headline`, `confidence`, `review_required`,
`factors{loss_risk, impact, sla_urgency, report_signal}`, preliminary `priority`, `caveats[]`,
`conflicts[]`, `alternatives[]`, `rules_fired[]`, `degraded`, `frozen_at`, per-role summary,
`confidence_parts`, `human_decides[]`, `auto_dispatch` (always `false`), `policy_version`.

Detector roles: temporal (weight 0.45), hydraulic (0.35), reports (0.20). Impact is context
(who is affected, urgency, crews), not a detector. A role is **up** at score ≥ 0.40 and
**quiet** below 0.20.

## Rules

| # | When | Result |
|---|---|---|
| F1 | temporal tags `probable_metering_artifact` and hydraulic + reports are quiet | `metering_artifact_suspected` → `dma_data_review`; loss risk × 0.3; caveat names the billing-batch day; review required |
| F2 | reports up, temporal quiet, hydraulic quiet (or no pressure feed) | `report_driven` → `verify_on_site`; confidence ≤ 0.5; caveat "N reports → M distinct, meters and pressure normal"; extra caveat for a viral/social burst; alternatives listed; review required |
| F3 | physical-loss signal + a non-viral report cluster (optionally pressure stress) | pattern joins the agreeing signals → `acoustic_survey`; confidence +0.05 |
| F4 | any input stale / offline (sensor feed status or stale metric flags) | confidence ≤ 0.5; `degraded`; `frozen_at` = last good data time; caveat lists the last known values **with their original timestamps**; review required |
| F5 | a role is missing (disabled or failed) | fuse the rest; coverage drops; confidence ≤ 0.6; caveat "X role unavailable"; review required |
| F6 | roles disagree: artifact while pressure/reports still signal; night flow **and** reports up while a live pressure feed is quiet; physical signal plus a viral wave | conflict recorded with alternatives; confidence ≤ 0.65; review required |
| F7 | physical-loss signal and `demand_surge` together | `night_flow_uplift+demand_surge`; caveat names both causes and why night flow is the more reliable loss signal |
| F8 | confidence < 0.60 on an actionable item | review required |

Other patterns: physical signal alone → `night_flow_uplift[+pressure_stress]` → `acoustic_survey`;
pressure stress alone → `pressure_stress` → `pressure_check`; nothing up → `no_significant_signal` →
`monitor` (not pushed into review: there is nothing to act on).

Pressure staying normal is **not** by itself a conflict with a night-flow rise: many leaks never
drop pressure. That was an earlier version of F6, removed after it flagged MDP-007 just because
its last pressure event had aged out.

## Confidence

```
confidence = agreement × freshness_factor × coverage × lead_confidence, then rule caps
agreement        = 0.5 + 0.5 × (weight of detectors that are up + ½ weight of undecided ones) / weight available
freshness_factor = 0.5 + 0.5 × min(freshness of available roles)
coverage         = available roles / 4
lead_confidence  = weighted mean confidence of the detectors that are up
                   (all detectors when none is up: then they agree "nothing to see")
caps             = F2 0.5 · F4 0.5 · F5 0.6 · F6 0.65
```
`confidence_parts` is returned with every item, so the number can be explained in the UI.

## Factors and preliminary priority

```
loss_risk     = 1 − (1 − temporal) × (1 − 0.5 × hydraulic)   (noisy-OR; pressure counts half; × 0.3 under F1)
impact        = impact role score (critical sites, population)
sla_urgency   = impact role evidence (open work-order SLA)
report_signal = reports role score (unique clusters, viral bursts damped)
priority      = 0.35 loss_risk + 0.25 impact + 0.15 sla_urgency + 0.25 report_signal
```
Weights live in `config.py`. The Phase 5 ranker service uses the same factors; this formula is
also the fallback ranker.

## Safe behaviour built in

- `auto_dispatch` is always `false`; every item carries `human_decides`.
- Soft wording only ("suspected", "unusual pattern", "needs verification"); a test scans every
  headline, caveat, conflict and alternative in all scenarios for accusatory words.
- Numbers in headlines and caveats come only from role evidence.

## Scenario results

| Scenario | DMA | Pattern → next step | Confidence | Review | Rules |
|---|---|---|---|---|---|
| Baseline | GUL-014 | night_flow_uplift+pressure_stress+report_cluster → acoustic_survey | 0.95 | no | F3 |
| Baseline | MDP-007 | night_flow_uplift+pressure_stress → acoustic_survey | 0.82 | no | |
| A | JTR-002 | metering_artifact_suspected → dma_data_review | 0.55 | yes | F1, F8 |
| B | DHN-003 | report_driven → verify_on_site | 0.27 | yes | F2, F8 |
| C | GUL-014 | (unchanged pattern), frozen_at 14:32Z | 0.34 | yes | F3, F4, F8 |
| C | MDP-007 | (unchanged pattern), frozen_at 10:05Z | 0.14 | yes | F4, F8 |
| C | DHN-003 | live, unaffected | 0.80 | no | |
| D | MDP-007 | night_flow_uplift+demand_surge → acoustic_survey | 0.69 | no | F7 |
| E | GUL-014 | pressure_stress → pressure_check (priority 0.72 → 0.32) | 0.57 | yes | F8 |
| Role down | GUL-014 | fused from 3 roles, "Hydraulic role unavailable" | 0.60 | yes | F3, F5 |
