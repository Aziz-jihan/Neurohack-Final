# Ranking, rank freezing and crew suggestion (Phase 5)

The fusion layer (`docs/FUSION.md`) gives one decision per DMA with four factors in [0, 1].
This step turns those into an ordered queue for the control room. It only orders work and
suggests crews; **a human confirms every assignment and nothing is dispatched automatically.**

```
fusion_results ──► ranker service (container :8001) ──ok──► priority + factor breakdown   ranker_mode=model
                         │ timeout 500 ms / down / bad answer
                         └──────► fallback ranker in the API (same formula) ──► ranker_mode=fallback
                                                                                + review_required on every item + banner
            ──► rank freezing for degraded DMAs ──► sort ──► greedy crew suggestion ──► queue snapshot (Postgres + Redis)
```

## Priority

`priority = 0.35·loss_risk + 0.25·impact + 0.15·sla_urgency + 0.25·report_signal`

* Weights live in `ranker/weights.json` (version `ranker-weighted-1.0.0`) for the service and in
  `api/app/config.py` (`w_*`) for the fallback. They are hand-set and identical on purpose, so the
  fallback reproduces the same order; only the mode, version and review flags change.
* Each item carries `contributions` (weight × factor), which add up to the priority: this is the
  factor breakdown the UI shows. Every role reaches the priority: R1 + R2 through `loss_risk`,
  R3 through `report_signal`, R4 through `impact` and `sla_urgency`.
* Ties: higher confidence first, then DMA id.
* LightGBM-tuned weights were not built (optional item); there are no real outcome labels to learn from.

## Fallback ranker

`api/app/ranking/client.py` calls `POST {ranker_url}/rank` with `ranker_timeout_ms` (500 ms). On a
timeout, connection error, non-2xx answer, or an answer that misses a DMA / has a priority outside
[0, 1], it ranks locally and:

* sets `ranker_mode="fallback"`, `ranker_version="fallback-weighted-1.0.0"`, `ranker_error`;
* sets `review_required=true` on **every** item (`review_reasons` gets `ranker_fallback`);
* adds a `ranker_fallback` banner.

`GET /api/queue` re-checks the ranker's `/health` at most every 15 s (`ranker_recheck_seconds`);
when the mode should change it ranks the stored fusion run again, so restarting the ranker
returns the queue to `model` mode without any other action. `/ready` reports the ranker as
`critical: false`: the API stays ready because it can still serve.

Demo: `make ranker-down` → fallback banner; `make ranker-up` → back to model mode.
Metrics: `ranker_mode` (1 model / 0 fallback), `ranker_requests_total{result}`, `ranker_request_seconds`.

## Rank freezing

A DMA is *degraded* when fusion rule F4 fired (pressure feed stale/offline or metrics flagged stale).
Its priority is then taken from the newest earlier snapshot in which that DMA was **not**
degraded (`queue_items` table), so delayed data can neither push it up nor bury it:

* `rank_frozen: true`, `frozen_from: {snapshot_id, rank, data_as_of, priority}`, `priority_live`
  still shows what the current run computed;
* `frozen_at` (from fusion) is the last good data time, with original timestamps in the caveats;
* if there is no earlier live-data snapshot (e.g. Scenario C replayed before any ranking) the live
  value is shown and a caveat says so.

Scenario C: GUL-014 (stale since 14:32Z) and MDP-007 (offline since 10:05Z) keep their baseline
priorities 0.72 / 0.53; confidence is capped (0.34 / 0.14) and both need review. DHN-003 stays live.
In this dataset the live priority happens to equal the frozen one (priority factors do not depend on
the stale pressure value); the freeze is what guarantees that.

## Crew suggestion

Greedy over the ranked queue (`api/app/ranking/crews.py`):

| next_step | crew types that can do it (best first) |
|---|---|
| acoustic_survey | acoustic_survey |
| verify_on_site | acoustic_survey, pressure_survey, meter_audit |
| pressure_check | pressure_survey, acoustic_survey |
| dma_data_review | meter_audit |
| monitor | none (`status: not_needed`) |

Only crews with `status=available` whose shift contains the data clock are used, never more than
`max_jobs_per_shift`, preferring crews based in the DMA's zone. Items that need review still get a
suggestion, with "needs human review before any crew is committed" in the reason. When no crew is
free the reason names each candidate and why (full, off shift, busy).

Baseline and Scenario B evening: only CREW-N1 (acoustic, max 2) is free, so ranks 1–2 (GUL-014,
MDP-007) get it and DHN-003's "verify on site" in B shows *no crew free: CREW-N1 already has 2/2 …*.

## Re-ranking and cache

Every accepted ingest, replay and reset (API and CLI) runs roles → fusion → ranking and stores a
`queue_snapshots` row (full payload) plus `queue_items`; the newest payload is cached in Redis
(`nh:queue:latest:<schema>`). `GET /api/queue` reads Redis first, then the DB, then computes.
Because of the cache, the queue can still be served while Postgres is down (Phase 10 demo).
