# API Contract (frozen at Phase 0)

Version: **contract-0.5.0** (Phase 10: `read_only` flags, read-only mode while the DB is down, breaker state; Phase 9: `/explain` returns EN / Bangla template sentences; Phase 8 adds `GET /api/map`; Phase 7: every endpoint is real, no mocks remain in the API). The UI and backend
both build against this. Changes need the whole team's agreement and a version bump here.

> `docs/mocks/*.json` are **samples of real API output** (`make export-mocks`, run in a throwaway schema):
> `queue`, `dma_detail`, `status`, `crews`, `cases`, `case_detail`, `explain`, `error_invalid_transition`, plus
> Scenario variants `queue_scenario_b|c`, `dma_detail_scenario_b|c`, `status_scenario_c`, `case_detail_scenario_e`.
> Each has a `_sample` note saying which scenario it shows.

## Conventions
- JSON, UTF-8. All timestamps are ISO-8601 **UTC** with `Z`. The UI converts to Bangladesh time (UTC+6) for display and labels it.
- Scores, priorities and confidences are floats in **[0, 1]**.
- Every list/queue response carries `policy_version`, `model_version` and `data_as_of`.
- Errors always look like (framework errors too: unknown route, wrong method, validation, crashes):
  ```json
  {"detail": {"error": "invalid_transition", "message": "Cannot resolve a case in status NEW; allowed: [...]"}}
  ```
  Status codes: 400 bad input · 404 `not_found` · 405 `method_not_allowed` · 409 conflict (`invalid_transition`,
  `case_exists`, `no_data`) · 413 `file_too_large` · 422 `validation_error` (adds `fields: [{loc, msg, type}]`) ·
  500 `internal_error` (no internals in the message; details in the API log) · 503 `database_unavailable` /
  `queue_unavailable`. `database_unavailable` also carries `read_only: true` and `retry_in_s`, with a
  `Retry-After` header (Phase 10). `/ready` 503 keeps its own `{"detail": {"status", "checks"}}` shape.

## Enumerations

| Name | Values |
|---|---|
| `role` | `temporal`, `hydraulic`, `reports`, `impact` |
| `role_status` | `ok`, `degraded`, `unavailable` |
| `feed_status` | `live`, `stale`, `offline` |
| `ranker_mode` | `model`, `fallback` |
| `pattern` | `night_flow_uplift`, `report_driven`, `report_cluster`, `pressure_stress`, `metering_artifact_suspected`, `demand_surge`, `multi_cause`, `normal` (combinations joined with `+`) |
| `next_step` | `verify_on_site`, `acoustic_survey`, `dma_data_review`, `pressure_check`, `monitor` |
| `case_status` | `NEW`, `ASSIGNED`, `ACKNOWLEDGED`, `IN_PROGRESS`, `ESCALATED`, `RESOLVED`, `CLOSED_FALSE_POSITIVE` |
| `case_action` | `assign`, `acknowledge`, `start`, `escalate`, `resolve`, `close_false_positive`, `reopen` |
| `metric origin` | `original`, `generated`, `scenario_a` … `scenario_e` |

## Endpoints

### Ops
| Method | Path | Response |
|---|---|---|
| GET | `/health` | `{"status":"ok","api_version":"…"}` (liveness) |
| GET | `/ready` | 200 `{"status":"ready","checks":{"db":{"ok":true},"redis":{"ok":true},"ranker":{"ok":true,"model_version":"…","critical":false,"mode":"model"}}}`, or 503 with the same shape when **db or redis** is down. The ranker is reported but not required (`critical:false`, `mode:"fallback"` when it is down) |
| GET | `/metrics` | Prometheus text format |

### Ingest & replay
**POST `/api/ingest/{source}`** (multipart field `file`). `source` ∈ `dma_master`, `dma_boundaries`,
`dma_metrics`, `citizen_reports`, `work_orders`, `work_order_update`, `pressure_events`,
`pressure_feed_status`, `critical_sites`, `crews`, `landmark_gazetteer`. Unknown source → 404; > 5 MB → 413.
```json
{"run_id":14,"source":"dma_metrics","file_name":"invalid_ingest.csv","origin":"upload",
 "accepted":0,"rejected":6,
 "rejections":[{"row_no":4,"reason":"dma_id: unknown DMA 'DMA-XXX-999'"}],
 "warnings":[]}
```
`row_no` is the 1-based line in the CSV (header = 1), or the item index for JSON. Bad rows never stop the file.
Since Phase 5 the response also carries `rerank_triggered` (true when ≥1 row was accepted) and, when it ran,
`queue: {snapshot_id, data_as_of, ranker_mode, degraded_dmas, top:[{rank,dma_id,priority,pattern,suggested_crew}]}`
(or `rerank_error`). `/api/replay/{s}` and `/api/reset` add the same keys.

**POST `/api/replay/{scenario}`** (`A`–`E`, case-insensitive; unknown → 404):
`{"scenario":"B","accepted":11,"rejected":0,"runs":[<ingest result>, …]}`
**POST `/api/reset`** (demo only): clears all data, reloads the baseline and regenerates history.
`{"reset":true,"accepted":57,"rejected":0,"runs":[…],"history":{"inserted":280,"days":35,"seed":2026,…}}`
**GET `/api/history/summary`**: `{"history_days","seed","items":[{"dma_id","origin","rows","first_ts","last_ts"}]}` (use to shade generated history in charts)
**GET `/api/rejections?limit=100&source=`**: `{"count","items":[{"id","run_id","source","file_name","row_no","reason","redacted_raw","rejected_at"}]}`
(phone numbers / e-mails in free-text fields are masked in `redacted_raw`)
**GET `/api/ingest/runs?limit=50`**: one row per ingested file with accepted/rejected counts and warnings.

### Analysis (Phase 3; internal, the queue in Phase 4–7 is built on it)
**POST `/api/analysis/run`**: runs all roles at the data clock. `{"run_id","as_of","role_status":{"temporal":"ok",…},"unresolved_reports":[…]}` (409 if no data loaded)
**GET `/api/analysis/latest?dma_id=`**: `{"run_id","as_of","role_status","summary","dmas":{dma_id:{role:{score,confidence,freshness,pattern_tags,evidence,model_version}}}}`

### Queue (real since Phase 5)
**GET `/api/queue`** — newest queue snapshot, served from Redis (`served_from`: `cache` | `db` | `computed` | `rerank`).
Re-ranked automatically after every ingest / replay / reset. At most every `ranker_recheck_seconds` (15 s) the
API re-checks the ranker; if it has come back or gone away, the stored fusion run is ranked again.
409 `no_data` when nothing is loaded; 503 when there is no cached queue and the DB is down.
`read_only: true` while the API knows the database is down (Phase 10): the UI shows the read-only banner and
case changes are refused. See `docs/RESILIENCE.md`.
```
{
  data_as_of, computed_at, run_id, snapshot_id, served_from,
  policy_version, model_version, ranker_mode, ranker_version, ranker_error, ranker_weights,
  role_status: {role: "ok" | "disabled" | "failed: …"},
  degraded_dmas: [dma_id],
  banners: [{code: "ranker_fallback"|"stale_data"|"role_unavailable", level, message, dmas?, roles?}],
  auto_dispatch: false,
  crews: [{crew_id, crew_name, crew_type, shift, status, on_shift, available, base_zone_code,
           max_jobs_per_shift, suggested_jobs: [dma_id]}],
  items: [{
    rank, dma_id, dma_name,
    priority,          // what the queue is sorted by (the frozen value when rank_frozen)
    priority_live,     // what this run computed
    contributions: {loss_risk, impact, sla_urgency, report_signal},   // weight x factor; sums to priority_live
    factors:       {loss_risk, impact, sla_urgency, report_signal},   // raw 0-1 factors from fusion
    confidence, confidence_parts, review_required, review_reasons: ["fusion: F2, F8", "ranker_fallback"],
    pattern, next_step, headline, caveats, conflicts, alternatives, rules_fired,
    roles: {temporal|hydraulic|reports|impact: {score, confidence, freshness, status, tags}},
    degraded, frozen_at: ts|null,   // last good data time when inputs are stale/offline
    rank_frozen, frozen_from: {snapshot_id, rank, data_as_of, priority}|null,
    case_id, case_status, case_owner, case_assigned_to, case_wo_closed,   // open case on this DMA (Phase 6), else null
    suggested_crew: crew_id|null,   // suggestion only; a human confirms
    crew_suggestion: {crew_id, crew_name?, crew_type?, slot?: "1/2", case_id?,
                      status: "suggested"|"assigned"|"no_crew_available"|"not_needed",
                      needs_human_confirmation, reason},
    human_decides: [string], auto_dispatch: false,
    model_version, policy_version, ranker_mode, ranker_version, computed_at, data_as_of
  }]
}
```
In `fallback` mode every item has `review_required: true` and a `ranker_fallback` banner is present.
**POST `/api/queue/rerank?full=false`** — rank the newest fusion run again (`full=true` also re-runs roles + fusion).
Returns the snapshot summary plus `ranker_mode`, `ranker_error`.

### DMA detail (real since Phase 7)
**GET `/api/dma/{dma_id}`** — see `mocks/dma_detail.json` (+ `_scenario_b`, `_scenario_c`). `dma_id` must match
`^[A-Za-z0-9-]{3,40}$` (else 422); unknown → 404; nothing loaded → 409. Cached in Redis per queue snapshot
(`served_from`: `cache` | `db`), so a DMA already opened can be shown while Postgres is down.
Contains the DMA's **full queue item** (same rank/priority/confidence as the queue) plus:
- `roles.<role>`: `{score, confidence, freshness, status, tags, evidence, model_version}` (evidence from the same run)
- `dma`: `{zone_code, centroid_lat, centroid_lon, population_est, pipe_km_est, parent_dma_id}`; `geometry`: GeoJSON or `null`
- `series.night_flow`: `[{t, value, origin, flags}]` (origin `generated` = synthetic history: shade it);
  `series.daily`: `[{t, night_flow_kl_h, inflow_kl, metered_consumption_kl, apparent_loss_kl, origin, flags}]`;
  `series.baseline`: `{median, low, high, sigma, band, window_start, window_end, days, generated_share}` (the
  same robust baseline R1 used; band = median ± 2 robust sigma) or `null`; `series.quality_overlays`: `[{t, flags, origin}]`
- `reports.clusters`: `[{cluster_id, size, sample_text, lang, languages, landmarks, channels, categories, first_at,
  last_at, in_window, report_ids}]`; `reports.items`: last 50 reports (phones / e-mails masked); `reports.window_hours`
- `critical_sites`: `[{type, name, distance_m, in_dma, site_id}]`
- `sensors`: `[{sensor, status, last_live_at, minutes_since_live, freshness}]`; `last_known_pressure`: `{kpa, at}` (original timestamp)
- `work_orders`: `[{wo_id, type, status, priority_hint, sla_hours_remaining, assignee_role, opened_at, closed_at,
  resolution_code, notes, origin, history: [{at, changes, origin}]}]`
- `case`: the open case with `audit` (or `null`); `past_cases`: `[case_id]`
- `snapshot_id`, `run_id`, `ranker_weights`

**GET `/api/dma/{dma_id}/explain?lang=en|bn`** (Phase 9: templates, `api/app/explain/templates.py`)
```json
{"lang":"bn","requested_lang":"bn","dma_id":"DMA-GUL-014","text":"<all sentences joined>",
 "sentences":[{"id":"night_flow","text":"…","fields":["roles.temporal.evidence.night_flow_uplift_pct", "…"]}, …],
 "fields_used":["…"],"generator":"template-1.0.0","time_label":"ঢাকার সময়, UTC+6","data_as_of":"…","note":null}
```
- Built only from the `/api/dma/{id}` payload. Every sentence lists the fields it used, as dotted paths into that
  payload; a sentence whose fields are missing is left out. No model is involved.
- Sentence ids, in order (each optional): `night_flow`, `drift`, `loss_band` | `reports_only`, `social_burst` |
  `metering` | `pressure_stress` | `normal`; then `pressure`, `reports`, `sensor_silent` (one per stale sensor),
  `impact`, `work_order` (these two only when `next_step` is not `monitor`), `confidence`, `rank_frozen`,
  `ranker_fallback`, `next_step`, `data_time`. EN and BN give the same ids in the same order.
- Confidence words: ≥ 0.8 high / উচ্চ, ≥ 0.5 medium / মাঝারি, else low / কম. Times are Dhaka time (UTC+6), labelled.
  Bangla uses Bangla digits; IDs (WO-8831, SNS-GUL-14A) and units (kPa) stay as they are.

### Read-only mode (Phase 10)
While Postgres is down, read endpoints serve their last good copy (Redis, then process memory) and add
`read_only: true` and `served_from: "cache"|"memory"`: `/api/map`, `/api/cases`, `/api/cases/{id}`; the status
endpoint fills `roles`, `feeds`, `sources`, `cases` from its last good copy (`db_part_served_from`). Writes answer
503 `database_unavailable`. Copies are cleared on `POST /api/reset`. Details: `docs/RESILIENCE.md`.

### Map layer (Phase 8)
**GET `/api/map`** — everything the map needs in one call:
`{"dmas":[{dma_id, name, zone_code, centroid_lat, centroid_lon, population_est, geometry: GeoJSON|null}],
"critical_sites":[{site_id, name, type, site_type, dma_id, lat, lon}],
"report_clusters":[{dma_id, place, lat, lon, raw, distinct_complaints, first_at, last_at}], "served_from": "db"|"memory"}`.
`report_clusters` (added after Phase 15, additive): citizen reports in the report window before the data clock,
grouped per area and place; `distinct_complaints` counts R3 clusters. Placed at the reports' own point, else the
landmark, else the area centre.
The API keeps the last good copy in memory, so the map still draws while Postgres is down.

### Status (real since Phase 7)
**GET `/api/status`** — see `mocks/status.json`, `mocks/status_scenario_c.json`. Always 200 unless the code crashes:
each part is gathered on its own and failures are listed in `problems`.
```
{status: "ok"|"degraded", computed_at, data_as_of, last_refresh, snapshot_id, queue_served_from,
 api_version, policy_version, model_version,
 ranker_mode, ranker_version, ranker_error, ranker: {mode, service_ok, service_version, fallback_version, timeout_ms},
 dependencies: {db: {ok, open?, down_since?, failures?, last_error?, retry_in_s?}, redis: {…same}, ranker: {ok, model_version?, …same}},
 read_only, db_part_served_from?,
 roles: {role: {status: "ok"|"degraded"|"unavailable", raw_status, last_run_at, note}},
 feeds: [{dma_id, feed: "pressure", sensor, status, last_live_at, minutes_since_live, freshness}
       | {dma_id, feed: "dma_metrics", status: "live"|"stale"|"estimated", last_data_day, flags, freshness}],
 sources: [{source, last_ingest_at, last_file, last_origin, last_accepted, last_rejected, rejected_last_24h, newest_data_at?}],
 global_ingest_status, degraded_dmas, banners, cases: {status: count}, open_cases, problems: [string]}
```
`status` is `degraded` when anything is in `problems` or any DMA is degraded. A role is `degraded` when it ran
but some DMAs had stale/offline input.

### Cases (real since Phase 6)
| Method | Path | Body / Response |
|---|---|---|
| GET | `/api/cases?status=NEW,ASSIGNED&dma_id=` | `{"items":[case]}` (newest first) |
| POST | `/api/cases` | `{dma_id, owner, actor?, actor_role?, note?, linked_wo?}` → 201 case (+ `queue` summary). 409 `case_exists` if the DMA already has an open case; 404 unknown DMA; 400 `bad_work_order` |
| GET | `/api/cases/{id}` | case + `audit` |
| POST | `/api/cases/{id}/transition` | `{action, actor, actor_role?, note?, assignee?, reason?, resolution_code?}` → updated case (+ `queue`). 409 `invalid_transition`; 400 `reason_required` (`close_false_positive`), `assignee_required`; 422 missing actor / unknown action |
| GET | `/api/cases/{id}/audit` | `{"items":[audit]}` |
| GET | `/api/cases/{id}/audit.csv` | CSV export of one case |
| GET | `/api/cases/audit.csv` | CSV export of all cases |

**case:**
```
{case_id, dma_id, status, owner, assigned_to, assigned_role, next_step, pattern_at_open,
 linked_wo, linked_wo_status, wo_closed, priority_at_open, confidence_at_open, snapshot_at_open, data_as_of_at_open,
 resolution_code, close_reason, created_at, updated_at, allowed_actions: [action], human_decides: true, audit?: [audit]}
```
**audit:** `{id, case_id, at, data_as_of, actor, actor_role, action, from_status, to_status, note, details}`
(`at` = wall-clock time of the action, `data_as_of` = data clock at that moment; `action` also includes
`create` and the system-written `wo_update`, which never changes the status.)

* `linked_wo` is picked automatically at creation (open WO in the DMA whose type fits `next_step`, then by
  priority hint) unless given.
* `assign` without `assignee` confirms the queue's `suggested_crew` (`details.confirmed_suggestion: true`);
  naming a busy / off-shift crew is allowed (human override) and recorded as `details.warning`.
* `reopen` clears `assigned_to`/`close_reason`/`resolution_code` (old values kept in `details.previous`).
* A linked work-order change (Scenario E) adds a `wo_update` entry by `system:work_order_sync`; the case is
  **not** resolved automatically: `wo_closed: true` and the queue item says it is ready for a person to resolve.
* Queue items carry `case_id`, `case_status`, `case_owner`, `case_assigned_to`, `case_wo_closed`; a crew assigned
  in an active case shows as `crew_suggestion.status: "assigned"` and counts against that crew's capacity.
* `POST /api/reset` also opens the demo case (`demo_case` in the response; config `NH_SEED_DEMO_CASE=false` turns it off).

**Allowed transitions:**
```
NEW          --assign-->              ASSIGNED
ASSIGNED     --acknowledge-->         ACKNOWLEDGED
ACKNOWLEDGED --start-->               IN_PROGRESS
IN_PROGRESS  --resolve-->             RESOLVED
any open     --escalate-->            ESCALATED        (not from ESCALATED)
ESCALATED    --assign-->              ASSIGNED
any open     --close_false_positive-> CLOSED_FALSE_POSITIVE   (reason required)
RESOLVED / CLOSED_FALSE_POSITIVE --reopen--> NEW
```
"Open" = NEW, ASSIGNED, ACKNOWLEDGED, IN_PROGRESS, ESCALATED. At most one open case per DMA.

### Crews
**GET `/api/crews`** (real since Phase 5): crews at the data clock plus the queue's suggestions.
`{"data_as_of","snapshot_id","items":[{crew_id, name, skill, shift, status, on_shift, available, base_zone_code, max_jobs_per_shift, suggested_jobs}], "suggestions":[{rank, dma_id, next_step, crew_id|null, status, reason, needs_human_confirmation:true}]}`
(items whose next step is `monitor` are left out of `suggestions`).
