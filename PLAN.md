# NeuraHack 2026: Build Plan & Master Checklist

> Water Loss & Leak Prioritization Command Platform (Hybrid approach)
>
> This is the living plan. Tick items as they are done (`- [x]`), and add a line to the
> **Progress log** at the bottom at the end of every work session.

**Status legend:** `- [ ]` to do · `- [x]` done · `- [~]` partial / in progress · `- [!]` blocked (say why)

---

## 0. Guiding principles

1. **Fusion is the centerpiece.** Worth 25 points; everything else feeds it.
2. **Safe and honest beats smart.** Low confidence, stale data and conflicts must be visible, never hidden.
3. **Templates before an LLM.** Explanations come only from stored evidence. An LLM is a bonus after hour 6.
4. **Demo-driven.** Scenarios B and C must replay perfectly. Everything else comes second.
5. **Cut early.** If something isn't working by its deadline, use the cut list (Section 12).

### Hard "must not" rules (from the problem statement)
- No proof or claim of illegal use / theft
- No automatic change to billing or service
- No control of physical valves
- No high confidence on stale or missing data
- No auto-dispatch: a human always confirms an assignment
- Wording: "suspected loss", "needs verification", "unusual pattern"

---

## 1. Team roles

| Person | Owns | Rubric points |
|---|---|---|
| P1 Data & Ingest | Loaders, validation, rejection log, history generator, replay CLI | Ingest & scenarios (15) |
| P2 Intelligence | Roles R1–R4, fusion policy, ranker, crew matching, validation | Intelligence & fusion (25) |
| P3 Frontend | Queue, map, case drawer, evidence panel, Bangla alert, banners | Operator app (20) |
| P4 Platform & Docs | Compose, Prometheus/Grafana, logs, Locust, resilience, docs | Deploy/observe (15), Resilience (15), Docs (10) |

With 3 people, merge P4 into P1.

---

## 2. Architecture

```
 Data_Pack/ (samples + scenarios)        Generated history (labelled)
            │                                     │
            ▼                                     ▼
   ┌──────────────────────────────────────────────────────┐
   │ INGEST: schema validation → normalize → reject+log   │
   │ (CLI: replay --scenario B | file watcher | POST API) │
   └───────────────────────┬──────────────────────────────┘
                           ▼
                 PostgreSQL (+ Redis snapshot cache)
                           │
       ┌───────────────┬───┴───────────┬────────────────┐
       ▼               ▼               ▼                ▼
  R1 Temporal     R2 Hydraulic    R3 Citizen       R4 Impact
  NRW anomaly     stress          reports NLP      & constraints
       └───────────────┴───────┬───────┴────────────────┘
                               ▼
              FUSION POLICY LAYER (versioned rules)
         agreement · freshness · coverage → confidence,
         pattern, next_step, review_required, caveats
                               ▼
     RANKER SERVICE (separate container) ──fails──► FALLBACK RANKER
                               ▼
          Ranked queue + crew suggestions (human confirms)
                               ▼
     FastAPI ──► React UI (queue · map · case · evidence · Bangla alert)
                               │
   Prometheus metrics · JSON logs (PII-redacted) · Grafana · Locust
```

**Containers:** `db` (Postgres), `redis`, `api`, `ranker`, `ui`, `prometheus`, `grafana`

---

## 3. Repository layout

```
neurahack/
├── PLAN.md, HANDOFF.md, README.md
├── docker-compose.yml       # 7 containers: api, db, redis, ranker, ui, prometheus, grafana
├── Makefile                 # every command (`make help`)
├── api/app/{main,config}.py, db/, ingest/, history/, analysis/, roles/, fusion/,
│        ranking/, cases/, explain/, validation/, views/, routers/   + api/tests/
├── ranker/                  # separate service
├── ui/                      # React + Vite + Leaflet + Tailwind, nginx
├── loadtest/                # locustfile.py, run.sh, results/
├── observability/           # prometheus/, grafana/
├── Data_Pack/               # provided, kept unchanged
├── generated/               # mocks/, validation/
└── docs/ ARCHITECTURE, RESPONSIBLE_DESIGN, DATA_NOTE, VALIDATION, FUSION, RANKING, UI,
          SCENARIOS, RESILIENCE, OBSERVABILITY, LOADTEST, API_CONTRACT, diagrams/, screenshots/
```
(Updated in Phase 14 to match the repo: history generation is `api/app/history/`, replay is
`make replay`/`POST /api/replay/{s}`.)
---

## 4. Data model

| Table | Key fields |
|---|---|
| `dma` | dma_id, name, zone_code, centroid_lat/lon, population_est, pipe_km_est, parent_dma_id, geometry (GeoJSON, 2 of 8) |
| `dma_metrics` | dma_id, **ts** (daily, UTC), inflow_kl, metered_consumption_kl, night_flow_kl_h, apparent_loss_kl, quality_flags[], **origin** (original/generated/scenario_X/upload), ingest_run_id |
| `validation_labels` | dma_id, ts, ground_truth_tag (offline validation only; never read by roles/fusion) |
| `dma_quality_overlay` | dma_id, ts, flags[] (flag-only overlays, Scenario C; metric values untouched) |
| `sensor_status` | sensor_id, dma_id, feed_status (live/stale/offline), last_live_at, applied_at |
| `feed_state` | key → JSON (e.g. global_ingest_status) |
| `pressure_events` | event_id, dma_id, ts_start, ts_end, severity, pressure_kpa, sensor_id, feed_status |
| `citizen_reports` | report_id, ts, channel, text, lang_label, landmark, dma_id_hint, lat/lon, duplicate_of; R3 fills lang_detected, dma_resolved, resolution_method, cluster_id, category |
| `work_orders` (+ `work_order_history`) | wo_id, dma_id, opened_at, type, status, priority_hint, sla_hours_remaining, assignee_role, closed_at, resolution_code, notes; history = field diffs |
| `critical_sites`, `crews`, `landmarks` | as provided (`aliases` stored as an array) |
| `ingest_runs`, `ingest_rejections` | one run per file (accepted/rejected/warnings); rejections: run_id, source, file_name, row_no, reason, redacted_raw |
| `role_outputs` | run_id, role, dma_id, score, confidence, freshness, evidence, model_version |
| `fusion_results` | run_id, dma_id, priority, confidence, review_required, pattern, next_step, caveats, factors, policy_version, frozen_at |
| `cases` | case_id, dma_id, status, owner, assigned_to, next_step, linked_wo, priority_at_open |
| `case_audit` | case_id, at, actor, action, from_status, to_status, note |

---

## 5. Phase checklists

### Phase 0: Kickoff & setup (0:00–0:30)
- [x] Read `Data_Pack/README.md` and all schemas (Data_Pack copied into the repo)
- [x] Column names, units and timestamp format noted; data model (Section 4) updated to the real names
- [x] Confirmed (see Section 13): daily metrics, `crew_type` as skill, `sla_hours_remaining`, polygons for GUL-014 and MDP-007 only
- [x] Freeze the API contract (`docs/API_CONTRACT.md`) and share mock JSON (`docs/mocks/`). Source-data field names provisional until Data_Pack is read
- [x] Repo created, branch strategy agreed (README), Makefile skeleton
- [x] `docker compose up` runs Postgres + Redis + FastAPI (health/ready + mock endpoints) + UI shell (nginx proxy to API)
- [x] Thresholds and weights in config, not hard-coded (`api/app/config.py`, `NH_*` env overrides)

### Phase 1: Ingest & validation (P1, 0:30–1:45)
- [x] Loaders: dma_master, dma_metrics, citizen_reports, work_orders, pressure_events, critical_sites, crews, landmark_gazetteer, dma_boundaries.geojson, plus scenario files pressure_feed_status (C) and work_order_update (E)
- [x] Validate each row against its JSON schema (jsonschema, Draft 2020-12) plus DMA reference checks
- [x] `data_quality_flags`: split string on `|` → array (gazetteer `aliases` too)
- [x] Literal `"null"` (and empty cells) → real NULL
- [x] Timestamps parsed as UTC (offsets converted; naive taken as UTC); unparseable rows rejected
- [x] DMA IDs checked against dma_master; unknown rejected (report `dma_id_hint` unknown → cleared + warning, row kept)
- [x] `apparent_loss_kl = inflow_kl − metered_consumption_kl` computed and stored
- [x] Rejections → `ingest_rejections` + structured JSON log with reason and redacted raw (phones/e-mails masked in free text)
- [x] `invalid_ingest.csv` run separately (`make ingest-invalid`): 6/6 rows rejected, one clear reason each
- [x] Metric `ingest_rows_total{source,result}` on `/metrics` (counts API-process ingests; CLI runs are a separate process and log instead)
- [~] Entry points sharing one code path: CLI (`make seed/replay/reset/ingest`), `POST /api/ingest/{source}`, `POST /api/replay/{s}`, `POST /api/reset`. File watcher not done (optional)
- [x] Idempotent re-runs (upsert on natural keys; WO update writes history only when something changed)
- [x] Tests: bad timestamp, unknown DMA, `"null"`, multi-flag token, billing row, plus seed/idempotency/scenarios A–E/reset (22 tests in `api/tests/test_ingest.py`, isolated DB schema)

### Phase 2: History extension (P1, 1:00–2:00)
- [x] 35 days of history per DMA before the earliest real row (280 rows; `settings.history_days`)
- [x] Method: level from each DMA's earliest `ok` real row + weekly pattern + Gaussian noise; physics invariants kept (daily data, so no intraday seasonality)
- [x] Original rows unchanged (`ON CONFLICT DO NOTHING`, tested); generated rows `origin=generated`; `GET /api/history/summary`
- [x] Validation-only injected dataset (12 `DMA-VAL-*` DMAs): leak onset, billing artifact, demand surge, stale, report flood, controls; `make export-validation`
- [x] Fixed random seed (`history_seed`=2026, per-DMA)
- [x] `docs/DATA_NOTE.md` written (provided data, quirk handling, generation method, validation set, limitations)

### Phase 3: Intelligence roles (P2, 0:30–3:00)
Common output (`roles/base.py`): `{role, dma_id, score, confidence, freshness, pattern_tags[], evidence{}, model_version}`.
Roles are pure functions of a `Snapshot` taken at the **data clock** (newest data timestamp, not wall-clock; `NH_AS_OF` overrides).
Engine (`analysis/engine.py`) runs each role in isolation (failed/disabled roles recorded); `make analyze`, `POST /api/analysis/run`, `GET /api/analysis/latest`.

**R1 Temporal / NRW anomaly** (`roles/temporal.py`)
- [x] 28-day night-flow baseline per DMA (median + MAD), excluding the 3 most recent days and non-clean rows
- [x] Night-flow uplift % and robust z vs baseline
- [x] CUSUM drift detection with "drifting since" date (GUL-014: 2025-11-29); `returned_to_baseline` after recovery (Scenario E)
- [x] Isolation Forest (pooled over all DMAs' baseline days) on normalised deltas, as a supporting vote
- [x] Artifact detector: billing_batch OR (consumption ↑, inflow flat, apparent loss < 0) → `probable_metering_artifact`, score capped at 0.15
- [x] Demand-surge tag (alone, or on top of a leak above 12 % for Scenario D)
- [x] Estimated NRW band (kL/day) from excess apparent loss and night-flow excess
- [x] Evidence fields populated

**R2 Hydraulic / stress** (`roles/hydraulic.py`)
- [x] Low-pressure events: severity, active (< 6 h) vs recent (< 24 h)
- [x] Pressure vs demand: `pressure_drop_without_demand_rise` vs `demand_driven_pressure_drop`
- [x] Open suspected-leak / pressure-survey work orders and their age
- [x] Freshness from sensor status (live 1.0 / stale decays to 0.25 floor / offline 0.0); uninstrumented DMAs tagged `no_pressure_feed`, low confidence
- [x] Stale/offline: last-known reading with its ORIGINAL timestamp, confidence ↓
- [x] Evidence fields populated

**R3 Citizen reports NLP** (`roles/reports.py`, `roles/text.py`)
- [x] Language detection (Bangla Unicode / Banglish markers / English / mixed); label mismatches counted
- [x] Bangla + Banglish + English → canonical concept lexicon (~60 terms)
- [x] DMA resolution chain: hint → polygon → gazetteer exact (longest alias, Bangla digits normalised) → gazetteer fuzzy (whole-name) → nearest centroid ≤ 1 km → unresolved; ambiguous ("Mirpur") flagged, never guessed
- [x] Dedup: `duplicate_of` + TF-IDF char cosine ≥ 0.8 + same DMA + 6 h window (union-find)
- [x] Category classifier (TF-IDF char 2–5 + LogisticRegression, seed corpus + weak labels)
- [x] Signal on unique clusters; viral floods down-weighted (×0.6) and confidence capped at 0.45
- [x] Evidence: raw count, unique clusters, dup ratio, channels, locations, categories, languages; per-report results written back to `citizen_reports`

**R4 Impact & constraints** (`roles/impact.py`)
- [x] Critical sites in DMA or within 400 m, weighted by type
- [x] Population relative to the largest DMA
- [x] SLA urgency from `sla_hours_remaining` + priority hint
- [x] Crew availability at the data clock (status + shift window + skill + home zone)

**Validation** (`validation/evaluate.py`, `make validate`)
- [x] `ground_truth_tag` used offline only: leak precision 1.00 / recall 0.93, artifact 2/2, surge 4/5, 0 leak↔artifact confusion
- [x] `holdout_injection.csv`: BRD-005 ranked 3/8 (behind two genuine leaks); UTT-011 control no alarm
- [x] Test that production code never reads `ground_truth_tag`
- [x] VALIDATION.md written (with limitations) + regression-floor test

### Phase 4: Fusion policy layer (P2, 2:00–3:30)
Full write-up: `docs/FUSION.md`.
- [x] `fusion/policy.py` with `POLICY_VERSION` (`fusion-1.0.0`); results stored in `fusion_results`, served in `/api/analysis/latest`, printed by `make analyze`
- [x] Accepts missing roles
- [x] Outputs: pattern, next_step, headline, confidence (+ parts), review_required, caveats, conflicts, alternatives, factors, preliminary priority, frozen_at, human_decides, auto_dispatch=false
- [x] F1 artifact + R2/R3 quiet → `metering_artifact_suspected`, data review, loss risk × 0.3
- [x] F2 reports high + R1/R2 flat → `report_driven`, verify on site, conf ≤ 0.5, review_required
- [x] F3 night-flow uplift + report cluster (+ stress) → agreement, conf ↑, acoustic survey
- [x] F4 any input stale/offline → conf cap ≤ 0.5, `frozen_at` = last good time, delay caveat with original timestamps (rank freeze itself: Phase 5)
- [x] F5 role missing → fuse the rest, coverage ↓, "Role X unavailable", review_required
- [x] F6 conflict → recorded with alternatives, conf ≤ 0.65 (pressure-normal alone is not a conflict)
- [x] F7 demand surge + leak → multi-cause narrative
- [x] F8 conf < threshold → review_required, `auto_dispatch` always false
- [x] Confidence = agreement × freshness × coverage × lead confidence, then caps
- [x] Fusion decision event logged + `fusion_decisions_total{pattern,review_required}`
- [x] Unit test for each rule + scenario A–E + role-down + safe-wording tests (`tests/test_fusion.py`)

### Phase 5: Ranking & crew suggestion (P2, 3:00–4:00)
Full write-up: `docs/RANKING.md`.
- [x] Ranker service (`ranker/`, container :8001): weighted priority with factor breakdown (`contributions`), versioned weights file
- [ ] (Optional) LightGBM-tuned weights: skipped (no real outcome labels); documented in RANKING.md
- [x] Fallback ranker in API on timeout (500 ms) / down / bad answer → `ranker_mode=fallback` + review_required on every item + banner; auto-switch back on the next `GET /api/queue` (≤ 15 s re-check); `make ranker-down` / `ranker-up`
- [x] Rank freezing for stale DMAs with `frozen_at` (priority from the last snapshot where the DMA was not degraded; `priority_live` still shown)
- [x] Greedy crew suggestion by skill, shift, capacity, home zone; reasons when none free; human confirms
- [x] Re-rank after every accepted ingest/replay/reset (API + CLI); snapshots in `queue_snapshots`/`queue_items`, newest cached in Redis
- [x] Versions on every item (model, policy, ranker_mode, ranker_version, computed_at, data_as_of)
- [x] Real `GET /api/queue`, `GET /api/crews`, `POST /api/queue/rerank`; ranker in `/ready` (non-critical)

### Phase 6: Case workflow & audit (3:30–4:30)
Code: `api/app/cases/workflow.py`, `api/app/routers/cases.py`; contract in `docs/API_CONTRACT.md` §Cases.
- [x] States: NEW → ASSIGNED → ACKNOWLEDGED → IN_PROGRESS → RESOLVED / CLOSED_FALSE_POSITIVE; ESCALATED from any open state; reopen
- [x] Invalid transitions → 409 (`invalid_transition`, with the allowed actions); one open case per DMA (409 `case_exists`)
- [x] Every transition writes case_audit (actor, role, from/to, note, details, wall-clock + data-clock time); `case_transitions_total`
- [x] Owner, assigned_to, assigned_role, next_step, linked WO (auto-picked by type/priority); `assign` = human confirms the suggested crew (or overrides, with a warning)
- [x] Scenario E: WO merged by wo_id, WO owner `crew_lead_night` preserved, `wo_update` audit entry by `system:work_order_sync`, metrics normalize, rank drops; case NOT auto-resolved (shown "ready for a person to resolve")
- [x] False-positive closure requires a reason
- [x] Audit CSV export (per case + all), spreadsheet-formula guard
- [x] Seeded demo case on reset: CASE-0001 GUL-014, coordinator_night → CREW-N1 (crew_lead_night) → ACKNOWLEDGED, linked WO-8831
- [x] Queue shows case_id/status; human-assigned crews count against capacity

### Phase 7: API
- [x] All endpoints from `docs/API_CONTRACT.md` are real (no mocks): `/api/dma/{id}` (`views/dma.py`, Redis-cached per snapshot), `/api/status` (`views/status.py`, never fails as a whole), `/api/dma/{id}/explain` (stub until Phase 9)
- [x] Pydantic validation on inputs (case bodies, `dma_id` pattern, `lang`, query limits)
- [x] Consistent error format for every error incl. 404/405/422/500, plus 503 `database_unavailable`
- [x] Queue response includes data_as_of, policy_version, ranker_mode, degraded_dmas
- [x] `docs/mocks/` regenerated from real output (`make export-mocks`, throwaway schema; B/C/E variants); contract-0.2.0

### Phase 8: Operator UI (P3, 0:30–5:30)
Design: 3 rounds on the Claude Design canvas (cyanotype blueprint, red = act now). Build: React 19 + Vite + Tailwind v4 + Leaflet; see `docs/UI.md`.
- [x] Status bar: data time, all live / feeds delayed / backup ranking / server unreachable in the header; per-source feeds, roles and versions in the Analyst view
- [x] Ranked queue: rank, DMA, plain headline, priority bar, confidence line (dashed = review), frozen label, factor breakdown on the lead card, crew column
- [x] Leaflet map: polygons for the 2 surveyed DMAs, centroids for the rest ("no geometry" handled), red rings for act-now, dashed for review/degraded; OSM tiles tinted, works without tiles
- [x] Map: critical sites and report clusters on the map
- [x] Evidence view: priority + factors, role-by-role table with plain sentences, "a person decides", night-flow chart (rebuilt history dashed, usual-range band), citizen reports, EN/বাংলা toggle
- [x] Evidence: explicit disagreement section (conflicts/alternatives) when roles disagree
- [x] Case actions: open case, confirm crew (assign), acknowledge, start, escalate, resolve, close false positive (reason), reopen; audit timeline; actions filtered by role
- [x] Degraded mode banners (stale data, ranker fallback, role unavailable) and frozen-rank labels
- [ ] (Optional) ingest upload panel with rejection list
- [x] Safe-wording sweep: "suspected", "a person decides", no auto-dispatch wording anywhere
- [x] Role switcher (Coordinator / Crew lead / Analyst), crew lead view works at phone width
- [x] Bangla font bundled (Anek Bangla via @fontsource-variable, chosen over Noto for its width axis)
- [x] `GET /api/map` (areas + polygons + critical sites, last good copy kept in memory) + test

### Phase 9: Explanations & Bangla
- [x] English template from evidence only; missing fields omitted (`api/app/explain/templates.py`)
- [x] Bangla template, Bangla numerals, Bangladesh time (UTC+6) labelled
- [x] Confidence words (high / medium মাঝারি / low)
- [x] Each sentence traceable to an evidence field (`sentences[].fields`, hover in the evidence view)
- [ ] (Optional, after hour 6) local small LLM rephrase with number-check guard + template fallback (skipped)

### Phase 10: Resilience
- [x] Ranker down → fallback banner → restart → normal (ranker breaker: no request waits, switch within ~15 s)
- [x] Invalid ingest → rejected + logged
- [x] Stale sensor (C) → degraded DMA, frozen rank, capped confidence
- [x] Low confidence → no auto-dispatch (nothing dispatches; every suggestion needs a person)
- [x] DB down → read-only Redis snapshot, retry with backoff (`app/resilience.py`, `app/lastgood.py`, red read-only banner)
- [x] Redis down → served from Postgres at normal speed
- [x] One role down: `NH_DISABLED_ROLES=hydraulic` → fusion F5 "Hydraulic role unavailable", review_required (tested)
- [x] RESILIENCE.md with trigger commands, expected behaviour, screenshots

### Phase 11: Observability
- [x] `/health` and `/ready` (DB, Redis required; ranker reported, non-critical). `/metrics` endpoint live
- [x] HTTP latency/error metrics per route (route templates; `/metrics` not counted)
- [x] `ingest_rows_total`, `role_run_seconds`, `role_failures_total`, `fusion_decisions_total`, `ranker_mode`, `case_transitions_total`, `dma_data_freshness_seconds` (+ `dependency_up`, `api_read_only`, queue gauges, ranker service metrics)
- [x] JSON logs with event/dma_id/case_id/run_id; PII redaction
- [x] Grafana dashboard provisioned from JSON (generated by `observability/grafana/make_dashboard.py`); Prometheus alert rules
- [x] Screenshots in docs/ (`docs/OBSERVABILITY.md`, 16–18)

### Phase 12: Load test
- [x] Locust: 80% `/api/queue`, 20% dma detail + cases (`loadtest/locustfile.py`, Locust container on the Compose network)
- [x] 10 / 25 / 50 users, 2 min each (+ 200-user stress run, 60 s)
- [x] RPS, p50/p95/p99, error % recorded; CSV + HTML exported (`loadtest/results/`)
- [x] Machine specs noted
- [x] LOADTEST.md with method, table, Grafana screenshot, interpretation

### Phase 13: Scenario replay verification
- [x] A: artifact detected, confidence lowered, data review step
- [x] **B: raw vs unique clusters, dedup visible, report_driven, verify-first, review_required, no high confidence**
- [x] **C: GUL-014 stale / MDP-007 offline / DHN-003 live; original timestamps; capped confidence; frozen rank; banner**
- [x] D: multi-cause narrative (fixed: demand sentence in `/explain`, clause kept in UI headline)
- [x] E: WO merged, owner preserved, audit, normalize, rank drops
- [x] `make reset` restores baseline
- [x] B + C replay together on the same baseline (either order, same result)
- [x] Automated tests for B and C (end-to-end for all of A–E: `api/tests/test_scenarios.py`; `docs/SCENARIOS.md`)

### Phase 14: Documentation
- [x] README: prerequisites, `make up`, `make seed`, `make replay`, URLs, health check
- [x] ARCHITECTURE.md + diagram PNG
- [x] DATA_NOTE.md
- [x] RESPONSIBLE_DESIGN.md
- [x] VALIDATION.md
- [x] LOADTEST.md
- [x] RESILIENCE.md
- [x] Fusion rule table + confidence formula documented

### Phase 15: Demo preparation
- [x] Fresh-machine test (clone → make up → make seed)
- [x] Demo script rehearsed: B ×2, C ×2 (automated: `make demo-check`; a spoken rehearsal with a timer is still the team's)
- [ ] Backup screenshots + screen recording (screenshots done in `docs/screenshots/demo/`; recording still to do)
- [ ] Presenter / driver / Q&A roles assigned (placeholders in `docs/DEMO.md`)

---

## 6. API contract (summary; full version in `docs/API_CONTRACT.md`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health`, `/ready`, `/metrics` | Ops |
| POST | `/api/ingest/{source}` | Upload → accepted/rejected/rejections |
| POST | `/api/replay/{scenario}` | Replay A–E |
| POST | `/api/reset` | Restore baseline (demo) |
| GET | `/api/queue` | Ranked items |
| GET | `/api/dma/{id}` | Role outputs, evidence, series, reports |
| GET | `/api/dma/{id}/explain?lang=en\|bn` | Explanation |
| GET | `/api/status` | Feed freshness, ranker mode, role health |
| GET/POST | `/api/cases`, `/api/cases/{id}` | Cases |
| POST | `/api/cases/{id}/transition` | State change |
| GET | `/api/cases/{id}/audit(.csv)` | Audit |
| GET | `/api/crews` | Availability + suggestions |
| GET | `/api/rejections` | Rejection log |

---

## 7. Hour-by-hour timeline

| Time | P1 Data | P2 Intelligence | P3 Frontend | P4 Platform/Docs |
|---|---|---|---|---|
| 0:00–0:30 | Everyone: read data, freeze contract, skeleton | | | |
| 0:30–1:45 | Loaders, validation, rejections | R1 temporal | Layout, queue (mocks) | Compose: db, redis, api, ui |
| 1:45–2:30 | History generator | R1 IF + artifact; R2 | Map | Health, JSON logs |
| 2:30–3:30 | Replay CLI A–E | R3; fusion v1 | Evidence drawer | Prometheus, Grafana |
| **3:30** | **Integration checkpoint** | | | |
| 3:30–4:30 | Cases + audit + E | R4, ranker, fallback | Case actions | Ranker container, fallback switch |
| 4:30–5:30 | B/C tests | F4–F8, validation | Banners, Bangla | Resilience, Locust |
| **5:30** | **Feature freeze** | | | |
| 5:30–6:15 | Fresh-machine test | VALIDATION.md | Polish, wording | Docs, diagrams |
| 6:15–7:00 | Everyone: rehearse B & C, backup video, final checklist | | | |

---

## 8. Optional (after freeze, only if ahead)
- [ ] Multilingual embedding dedup (MiniLM / ONNX)
- [ ] LightGBM-tuned weights
- [ ] Local small-LLM rephrasing with guard
- [ ] Rainfall/heat context for D
- [ ] GitHub Actions running pytest
- [ ] More DMA polygons

---

## 9. Demo script (~7 min)
1. Context (30s)
2. Architecture: 4 roles + fusion (45s)
3. Baseline queue, factors, confidence, map (45s)
4. Judge's scenario B or C (2.5 min)
5. Case flow: assign → ack → escalate/resolve → audit (1 min)
6. Resilience: stop ranker → fallback → restart (45s)
7. Ops: Grafana, load-test table, rejection log (45s)
8. Close: what humans still decide, limitations (15s)

---

## 10. Final pre-demo checklist (rubric)

**Intelligence & fusion (25)**
- [x] 4 roles visible in code, architecture and UI
- [x] All roles affect rank (factor breakdown)
- [x] Fusion handles conflict (B) and staleness (C)
- [x] confidence + review_required on every item

**Operator app (20)**
- [x] Ranked queue with visible factors
- [x] Evidence + explanation per item
- [x] Case with owner, status, ≥1 transition, audit

**Ingest & scenarios (15)**
- [x] ≥2 source types
- [x] Schema validation; invalid_ingest rejected + logged
- [x] B and C replay correctly; extended history labelled

**Resilience & safe behaviour (15)**
- [x] Per-DMA degraded mode
- [x] Fallback ranker demo
- [x] No auto-dispatch; human review
- [x] Safe wording; no theft claims

**Deploy / observe / load (15)**
- [x] One-command launch on a clean machine
- [x] Health, logs, metrics, Grafana
- [x] Load-test latency and errors

**Documentation (10)**
- [x] README, architecture, data note, responsible design, validation, load test, resilience

**Recommended extras**
- [x] Automated ingest tests
- [x] Model/policy version in API
- [x] Case audit export

---

## 11. Risk register

| Risk | Mitigation |
|---|---|
| Schema differs from expectations | Phase 0 read-through; schema-driven loaders |
| Late integration | Frozen contract + mocks; checkpoint at 3:30 |
| Ranker service trouble | Tiny service; fallback already exists |
| Missing map geometry | List view works alone; "no geometry" label |
| Docker issues on demo machine | Clean build test at 5:30; backup video |
| ML over-engineering | Stats + rules first; ML optional |
| Bangla rendering | Bundle Noto Sans Bengali |

## 12. Cut list (in this order)
1. LLM rephrasing → templates only
2. LightGBM → weighted formula
3. Embedding dedup → TF-IDF + rapidfuzz
4. Grafana → Prometheus UI + logs
5. Redis → in-memory snapshot
6. React → Streamlit (decide before hour 2 only)
7. A/D/E polish. **Never cut: B, C, fusion, case workflow, fallback ranker.**

---

## 13. Open questions (answer once Data_Pack is available)
- [x] Metric granularity: **daily** (`ts` = start of UTC day). `night_flow_kl_h` = that day's minimum night flow. Real history: 1–4 days per DMA (17 rows)
- [x] Crew skill = `crew_type` (acoustic_survey / excavation_repair / pressure_survey / meter_audit); also `status`, `max_jobs_per_shift`. Demo night: only CREW-N1 available
- [x] SLA = `sla_hours_remaining` (hours) on each work order; plus `priority_hint`
- [x] Polygons only for DMA-GUL-014 and DMA-MDP-007; the other 6 DMAs use `centroid_lat/lon`
- [x] Field names: Section 4 updated (`ts`, `night_flow_kl_h`, `pressure_kpa`, `ts_start/ts_end`, `feed_status`, `language`, `dma_id_hint`)

---

## Progress log

| Date | Phase | What was done | Next |
|---|---|---|---|
| 2026-12-04 | Plan | PLAN.md created | Phase 0 |
| 2026-12-04 | 0 | Repo + git; FastAPI skeleton (config, /health, /ready with 503 on dependency failure, mock contract endpoints); API_CONTRACT.md + 4 mocks; React/Vite UI shell behind nginx; compose (db, redis, api, ui); Makefile; 4 smoke tests passing; optional CA build secret for proxied build machines. Verified: all containers up, /ready 503 when redis stopped, UI renders mock queue with no console errors. | Upload Data_Pack → finish Phase 0 data items → Phase 1 |
| 2026-12-04 | 0 | Data_Pack copied into the repo; schemas read; open questions answered; data model updated to real field names | Phase 1 |
| 2026-12-04 | 1 | Ingest pipeline: schema-driven coercion + jsonschema validation, DMA reference checks, rejection log (DB + JSON log, PII-redacted), idempotent upserts, labels split into validation_labels, Scenario C flag overlays + sensor status, Scenario E WO merge with history. CLI (`make seed/replay/reset/ingest/ingest-invalid/rejections`) and API (`/api/ingest/{source}`, `/api/replay/{s}`, `/api/reset`, `/api/rejections`, `/api/ingest/runs`), `/metrics`. 26 tests pass. Verified: baseline 57 rows / 0 rejected; invalid_ingest 6/6 rejected; scenarios A–E replay with 0 rejections. | Phase 2 (history generator) |
| 2026-12-04 | 2 | History generator (35 days/DMA, seeded, labelled `generated`, real rows untouched), wired into seed/reset; validation-only injected dataset + export; `/api/history/summary`; DATA_NOTE.md. Fixed a ~4 % consumption step at the generated/real boundary. 39 tests pass. | Phase 3 (intelligence roles) |
| 2026-12-04 | 3 | Four roles (temporal, hydraulic, reports, impact) as pure functions of a data-clock snapshot; isolated role engine with persistence, report annotations, `/api/analysis/*`, `make analyze`; validation harness (`make validate`) + VALIDATION.md. Scenarios A–E verified. Fixed: demand-surge mislabel on MDP-007 baseline. 64 tests pass. | Phase 4 (fusion policy) |
| 2026-12-04 | 4 | Fusion policy F1–F8 with explicit confidence formula, stored per run, logged + counted; scenarios A–E and role-down verified; docs/FUSION.md. Narrowed F6 after it flagged MDP-007 on a stale pressure event. 84 tests pass. | Phase 5 (ranker service, fallback, rank freeze, crews) |
| 2026-12-04 | 5 | Ranker service container (weighted, versioned weights, factor breakdown) + API fallback (timeout/down/bad answer → fallback mode, review on every item, banner, auto-recovery); rank freezing from the last non-degraded snapshot; greedy crew suggestion (skill, shift, capacity, zone, reasons); re-rank after every ingest/replay/reset with Postgres snapshots + Redis cache; real `/api/queue`, `/api/crews`, `/api/queue/rerank`; ranker in `/ready`; RANKING.md. Verified live: baseline, B, C, ranker stop → fallback → restart → model. 100 API + 4 ranker tests pass. | Phase 6 (case workflow & audit) |
| 2026-12-04 | 6 | Case workflow (state machine per contract, 409s, one open case per DMA, reason for false positive, reopen), append-only audit with CSV export, human-confirmed crew assignment, WO sync audit for Scenario E (no auto-resolve), demo case seeded on reset, queue shows cases and assigned-crew capacity; real `/api/cases*`. 118 API + 4 ranker tests pass. | Phase 7 (real API for status / DMA detail, error format, regenerate mocks) |
| 2026-12-04 | 7 | Real `/api/dma/{id}` (queue item + same-run evidence, series with generated labels, R1's own baseline band, report clusters with PII masked, sensors with original timestamps, WOs + history, open case + audit; Redis-cached so it serves with the DB down), real `/api/status` (roles, feeds, sources, rejections, cases, problems), explain stub, one error format for all errors, mocks regenerated from real API output; contract-0.2.0. 137 API + 4 ranker tests pass. | Phase 8 (UI) |
| 2026-12-04 | 8 | Operator UI "WASA control" after 3 design rounds on the Claude Design canvas: coordinator queue (lead card, queue table, tinted OSM Leaflet map, key with live counts, crews table), evidence view (night-flow chart, four signals, reports, case timeline + role-filtered actions), crew lead phone view, analyst status + demo controls, full EN/বাংলা with Bangla digits and Dhaka time, banners for stale data / fallback. Tailwind v4 tokens in one file. New `GET /api/map`; contract-0.3.0. Checked in the browser: baseline, C, ranker down, Bangla, crew Start work, reset. 138 API + 4 ranker tests pass. | Phase 9 (explanations EN + বাংলা) |
| 2026-12-04 | 9 | `/explain` now returns template explanations in English and Bangla, built only from the DMA detail evidence: one sentence per evidence group, each listing its source fields, missing fields leave the sentence out; Bangla digits, Dhaka time labelled, confidence words high/medium/low (উচ্চ/মাঝারি/কম). Shown as "In plain words" in the evidence view (hover a sentence to see its fields). Checked A–E text and the Bangla page in the browser. contract-0.4.0, api 0.9.0. 140 API + 4 ranker tests pass. LLM rephrase skipped. | Phase 10 (resilience demos) |
| 2026-12-04 | 10 | Resilience. Found that a stopped container made requests hang 7–15 s (Docker DNS lookups ignore connect timeouts): `/api/status` with the DB down, almost everything with Redis down, the queue with the ranker down. Added breakers for Postgres, Redis and the ranker: a background monitor probes every 5 s, calls fail at once while a dependency is down, background retry with backoff 1–10 s. DB down is read-only: queue, detail, map, cases and status serve their last good copy with `read_only: true`, writes get 503 + Retry-After, red banner and "Read-only" in the UI. Redis down: served from Postgres. New `make db-down/db-up/redis-down/redis-up/deps`, `docs/RESILIENCE.md`. contract-0.5.0, api 0.10.0. 147 API + 4 ranker tests pass. | Phase 11 (observability) |
| 2026-12-04 | 11 | Observability. Prometheus (:9090, 5 s scrapes of API and ranker, 6 alert rules) and Grafana (:3000, anonymous view, provisioned dashboard "NeuraHack: platform health": trust row, per-area priority/confidence/input delay, HTTP rate/latency/status by route, pipeline). New metrics: HTTP per route template, breaker state, read-only, queue and per-DMA gauges read at scrape time, ranker service counters. Checked live: Scenario C delays (3.47 h / 7.92 h), DB down turns the tile red and fires ApiReadOnly + DependencyDown. `docs/OBSERVABILITY.md`. 149 API + 4 ranker tests pass. | Phase 12 (load test) |
| 2026-12-04 | 12 | Load test with Locust (`make loadtest`): 80 % queue, 20 % detail/explain/cases, 1 s pacing (one user ≈ ten UI screens). 10/25/50 users × 2 min: 0 errors in 10,120 requests, p95 9 ms, p99 ≤ 21 ms, throughput = users. Stress 200 users: 199 req/s, 0 errors, p95 15 ms, p99 290 ms, API at ~70 % of one core (single uvicorn worker is the limit; DB/Redis near idle). No fixes needed. `docs/LOADTEST.md`, Grafana screenshot 19. | Phase 13 (scenario replay verification) |
| 2026-12-04 | 13 | Scenario verification end to end through the API (`tests/test_scenarios.py`, 9 tests): baseline, A–E, B+C in either order, replay twice, reset restores the exact baseline. Checked every scenario in the UI in EN and বাংলা. Fixed: D's second cause (demand) was dropped from the UI headline and missing from `/explain` (new `demand_surge` sentence); A and E headlines stayed English in Bangla; nginx let browsers keep an old UI (now `no-cache` for index.html, immutable hashed assets). `docs/SCENARIOS.md`. 158 API + 4 ranker tests pass. | Phase 14 (documentation) |
| 2026-12-04 | 14 | Documentation. Architecture diagram (`docs/diagrams/architecture.svg` + PNG), `docs/ARCHITECTURE.md` (containers, data flow, roles, cases, repo layout), `docs/RESPONSIBLE_DESIGN.md` (must-not rules each tied to its enforcing code and test, audit, personal data, ground truth, access, limitations), README rewritten (run, URLs incl. Grafana/Prometheus, scenarios, five-minute demo, tests, doc index). Checked every relative link, URL and command; PLAN §3 layout corrected. 158 API + 4 ranker tests pass. | Phase 15 (demo preparation) |
| 2026-12-04 | 15 | Demo preparation. Fresh clone in a separate Compose project with a new database and a no-cache build: build 66 s, start 11 s, seed 2 s, 159 API + 4 ranker tests pass. Found and fixed: the first `make seed` on a new machine opened no demo case (only `reset` did); now it does, and re-seeding adds none (new test). New `make demo-check` (`app/demo_check.py`): walks the demo path against the live stack, B and C twice each, case flow, ends on the baseline: 42/42 in 5 s. `docs/DEMO.md` runbook (setup, timed script, fallbacks, likely questions); demo-path screenshots retaken in `docs/screenshots/demo/`. README demo steps corrected (Start work is the crew lead's). Pushed to GitHub through Phase 14. Left for the team: spoken rehearsal, roles, backup video. | Optional §8 items, or stop here |
| 2026-12-04 | 8 (finish) | The two open Phase 8 UI items. Map: clinics/hospitals (cross) and schools (triangle), citizen-report clusters (dashed ring numbered with separate complaints, tooltip with raw count and times) from a new additive `report_clusters` in `GET /api/map`; map reloads with each queue snapshot; key gains a Places group; zoom buttons on. Evidence: "Where the signals disagree" (roles pointing to a problem vs. seeing nothing, fusion conflicts, other explanations) in plain English and Bangla. 159 API + 4 ranker tests pass. | — |
| 2026-12-04 | 15+ | Testing guide `docs/TESTING.md` (which test for what, the test files, validation, demo check, manual UI pass per scenario, failure tests, observability, API error cases with real outputs, load, fresh clone, troubleshooting); every command in it run. Found and fixed: `NH_DISABLED_ROLES` was never passed to the API container, so the documented "role down" demo did nothing; now passed through `docker-compose.yml`, and the docs say to `make reset` after it (roles only re-run on data changes). | (none planned) |
