# API Contract (frozen at Phase 0)

Version: **contract-0.1.0**. The UI and backend both build against this. Changes need
the whole team's agreement and a version bump here.

> Field names for source data (metrics, reports, work orders) are provisional until
> the Data_Pack schemas are read. Response shapes below are the contract the UI depends on.

## Conventions
- JSON, UTF-8. All timestamps are ISO-8601 **UTC** with `Z`. The UI converts to Bangladesh time (UTC+6) for display and labels it.
- Scores, priorities and confidences are floats in **[0, 1]**.
- Every list/queue response carries `policy_version`, `model_version` and `data_as_of`.
- While an endpoint is still mocked, its response includes `"mock": true`.
- Errors always look like:
  ```json
  {"detail": {"error": "invalid_transition", "message": "Cannot go from RESOLVED to ASSIGNED"}}
  ```
  Codes: 400 bad input · 404 not found · 409 invalid transition/conflict · 422 schema validation · 503 dependency down.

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
| GET | `/ready` | 200 `{"status":"ready","checks":{"db":{"ok":true},"redis":{"ok":true},"ranker":{"ok":true}}}`, or 503 with the same shape |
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
`rerank_triggered` is added in Phase 5.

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

### Queue
**GET `/api/queue`** — see `mocks/queue.json`.
```
{
  data_as_of, computed_at, policy_version, model_version, ranker_mode,
  degraded_dmas: [dma_id],
  items: [{
    rank, dma_id, dma_name, priority, confidence, review_required,
    pattern, next_step, headline,
    factors: {loss_risk, impact, sla_urgency, report_signal},   // each 0-1, weighted contributions
    roles: {temporal|hydraulic|reports|impact: {score, confidence, freshness, status}},
    caveats: [string], conflicts: [string],
    frozen_at: ts|null,          // set when rank is frozen due to stale data
    case_id: string|null,
    suggested_crew: string|null   // suggestion only; a human confirms
  }]
}
```

### DMA detail
**GET `/api/dma/{dma_id}`** — see `mocks/dma_detail.json`. Contains the full queue item plus:
- `roles.<role>.evidence`: role-specific evidence fields (all numbers come from stored data)
- `alternatives`: other explanations considered
- `human_decides`: what the system does **not** decide
- `series.night_flow`: `[{t, value, origin}]` + `series.baseline`: `{median, low, high}`
- `reports.clusters`: `[{cluster_id, size, sample_text, lang, landmarks, first_at, last_at}]`
- `critical_sites`: `[{type, name, distance_m}]`
- `sensors`: `[{sensor, status, last_live_at}]`
- `geometry`: GeoJSON or `null`

**GET `/api/dma/{dma_id}/explain?lang=en|bn`**
```json
{"lang":"bn","text":"…","fields_used":["roles.temporal.evidence.uplift_pct","…"],"generator":"template"}
```

### Status
**GET `/api/status`** — see `mocks/status.json`: feeds (status per DMA and sensor), `ranker_mode`, role health, versions, last refresh.

### Cases
| Method | Path | Body / Response |
|---|---|---|
| GET | `/api/cases?status=&dma_id=` | `{"items":[case]}` |
| POST | `/api/cases` | `{dma_id, owner, note}` → case |
| GET | `/api/cases/{id}` | case + `audit` |
| POST | `/api/cases/{id}/transition` | `{action, actor, note, assignee?, reason?}` → updated case. 409 on invalid transition. `close_false_positive` requires `reason`. |
| GET | `/api/cases/{id}/audit` | `{"items":[audit]}` |
| GET | `/api/cases/{id}/audit.csv` | CSV export |

**case:**
```
{case_id, dma_id, status, owner, assigned_to, assigned_role, next_step,
 linked_wo, priority_at_open, confidence_at_open, created_at, updated_at, audit?: [audit]}
```
**audit:** `{at, actor, action, from_status, to_status, note}`

**Allowed transitions:**
```
NEW          --assign-->              ASSIGNED
ASSIGNED     --acknowledge-->         ACKNOWLEDGED
ACKNOWLEDGED --start-->               IN_PROGRESS
IN_PROGRESS  --resolve-->             RESOLVED
any open     --escalate-->            ESCALATED
ESCALATED    --assign-->              ASSIGNED
any open     --close_false_positive-> CLOSED_FALSE_POSITIVE   (reason required)
RESOLVED / CLOSED_FALSE_POSITIVE --reopen--> NEW
```
"Open" = NEW, ASSIGNED, ACKNOWLEDGED, IN_PROGRESS, ESCALATED.

### Crews
**GET `/api/crews`**: `{"items":[{crew_id, name, skill, shift, available}], "suggestions":[{dma_id, crew_id, reason}]}`
