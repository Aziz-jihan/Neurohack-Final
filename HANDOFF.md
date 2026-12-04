# Session handoff: NeuraHack 2026 NRW platform

> **For the next Claude session:** read this file first, then `PLAN.md` (the master checklist +
> progress log) and the docs it links. Phases 0–4 are done and committed. **Start at Phase 5.**
> Last updated: 2026-12-04, end of Phase 4 (commit `bf61b6d`).

---

## 1. What we are building

A hackathon entry (NeuraHack 2026, problem statement PDF at
`/home/jihan/Downloads/NeuraHack_2026___AI_Hackathon_Problem_Statement.pdf`): a **decision-support
platform for a city water utility control room** (Dhaka-WASA-like). It ranks which DMA (District
Metering Area) to investigate first for Non-Revenue Water (leaks / apparent loss), fusing imperfect
signals: night-flow drift, SCADA pressure events, open work orders, and noisy citizen reports in
Bangla / English / Banglish. A human always decides; the system only suggests.

**Hard rules (problem statement):** never accuse anyone of theft, never change bills, never control
valves, never auto-dispatch, never show high confidence on stale/missing data. Wording stays soft:
"suspected loss", "needs verification", "unusual pattern".

**Format:** 7 hours, CPU only. Judge picks **Scenario B (report flood) or C (stale pressure)** for
the live demo, so both must be perfect. Score weights: Intelligence & fusion 25, Operator app 20,
Ingest & scenarios 15, Resilience 15, Deploy/observe/load test 15, Docs 10.

**Approach chosen:** "hybrid": one FastAPI backend with each intelligence role as a separate module
behind a common interface, a fusion policy layer, a ranker in its own container (so it can be killed
to demo the fallback), React UI. Templates for explanations (no LLM training; LLM rephrasing is
optional polish at the very end, if ever).

## 2. Where things are

| What | Where |
|---|---|
| Repo (work here) | `/home/jihan/Desktop/NeroHack Finals/Neurohack-Final` |
| GitHub | `https://github.com/Aziz-jihan/Neurohack-Final` (branch `main`) |
| Push state | **local `main` is 4 commits ahead of origin (Phases 1–4 not pushed). Ask the user before pushing.** |
| Original Data_Pack (zip extract) | `/home/jihan/Desktop/NeroHack Finals/Data_Pack/Data_Pack/` (also has `__MACOSX` junk). A copy lives in the repo at `Data_Pack/` and is committed |
| Master plan + checklist + progress log | `PLAN.md` (tick items, add a progress-log row at the end of each phase) |
| Docs written so far | `docs/API_CONTRACT.md`, `docs/DATA_NOTE.md`, `docs/VALIDATION.md`, `docs/FUSION.md`, `docs/mocks/*.json` |
| Generated files (gitignored) | `generated/validation/` (validation set export + `report.json`) |

Environment: Arch Linux, Docker + Compose v5 work locally (no proxy needed). Host Python is 3.14
but **everything runs in the `api` container (Python 3.12)**. The `.venv` in the parent folder is unused.

## 3. How the user likes to work

- Explain results in short, plain paragraphs and tables; say clearly what is not done or not verified.
- **Do one phase per turn**, then stop and ask before the next phase.
- At the end of each phase: update `PLAN.md` (tick items + progress-log row), update
  `docs/API_CONTRACT.md` if endpoints changed, and **commit locally** (author = the repo's existing
  author, message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`).
  **Do not push without asking.**
- **Frontend checkpoint:** the user wants to customise the UI themselves. **Stop and check with the
  user before starting Phase 8 (Operator UI)**, and before touching `ui/` at all.
  The UI is built against `docs/API_CONTRACT.md` + `docs/mocks/`.

## 4. Running it

```bash
make up                    # build + start db, redis, api (:8000), ui (:8080)
make reset                 # clear data, load baseline (57 rows) + 280 generated history rows
make replay SCENARIO=B     # apply scenario A-E on top (reset first for a clean demo)
make analyze               # run 4 roles + fusion; prints role table and fused ranking
make test                  # pytest inside the api container (84 tests, ~20 s)
make validate              # offline validation -> generated/validation/report.json
make ingest-invalid        # demo: invalid_ingest.csv -> 6/6 rows rejected with reasons
make rejections            # rejection log
make export-validation     # write the validation-only injected dataset to generated/validation/
```
API: `POST /api/ingest/{source}`, `POST /api/replay/{A-E}`, `POST /api/reset`, `GET /api/rejections`,
`GET /api/ingest/runs`, `GET /api/history/summary`, `POST /api/analysis/run`,
`GET /api/analysis/latest?dma_id=`, `/health`, `/ready`, `/metrics/`.
**Still mock (`"mock": true`, from `docs/mocks/`):** `GET /api/queue`, `/api/status`, `/api/dma/{id}`,
`/api/cases`. Phases 5–7 replace them.

Role-down demo: `docker compose exec -e NH_DISABLED_ROLES=hydraulic api python -m app.ingest.cli analyze`.

## 5. What is built (Phases 0–4)

```
Data_Pack files ──► ingest (validate, normalise, reject+log) ──► Postgres
                                   │                                │
          history generator (35 d/DMA, origin=generated) ──────────┘
                                                                    ▼
                        Snapshot at the DATA CLOCK (newest data timestamp)
                                                                    ▼
      R1 temporal · R2 hydraulic · R3 reports · R4 impact   (isolated; failures recorded)
                                                                    ▼
                         Fusion policy F1–F8 ──► fusion_results (per run, per DMA)
```

| Area | Files | Notes |
|---|---|---|
| Config | `api/app/config.py` | every threshold/weight/version, `NH_*` env overrides. Versions: api 0.4.0, `fusion-1.0.0`, `roles-1.0.0` |
| DB | `api/app/db/schema.sql`, `db/__init__.py` | plain psycopg, schema applied idempotently at startup; `DATA_TABLES` list drives `reset` |
| Ingest | `api/app/ingest/{normalize,pipeline,writers,cli}.py`, `routers/ingest.py` | schema-driven coercion + jsonschema; bad rows → `ingest_rejections` (PII redacted); idempotent upserts; Scenario C = flag overlays + sensor status; Scenario E = WO merge with `work_order_history` |
| History | `api/app/history/{generator,validation_set}.py` | 35 days/DMA anchored on earliest `ok` real row, seed 2026; validation set = 12 synthetic `DMA-VAL-*` DMAs with injected patterns |
| Analysis | `api/app/analysis/{snapshot,features,engine}.py`, `routers/analysis.py` | `Snapshot.at(t)` hides the future; features = robust baseline (median/MAD), uplift, CUSUM |
| Roles | `api/app/roles/{base,temporal,hydraulic,reports,text,impact}.py` | output `{role,dma_id,score,confidence,freshness,pattern_tags,evidence,model_version}` |
| Fusion | `api/app/fusion/policy.py` | `fuse()` → `FusionResult` (pattern, next_step, headline, confidence + parts, review_required, factors, preliminary priority, caveats, conflicts, alternatives, rules_fired, degraded, frozen_at, human_decides, auto_dispatch=false) |
| Validation | `api/app/validation/evaluate.py` | leak precision 1.00 / recall 0.93, holdout BRD-005 rank 3/8 |
| Tests | `api/tests/test_{phase0,ingest,history,roles,fusion}.py` | DB tests use an **isolated Postgres schema** per test module (fixture sets `settings.db_schema`), never the demo data |

### Key design decisions (keep them)

- **Data clock:** "now" = newest timestamp in the data (baseline 2025-12-01 16:14Z; B and C → 18:00Z;
  A/E → 12-02 00:00Z; D → 12-03). `NH_AS_OF` overrides. Never use wall-clock time for analysis.
- **Ground truth isolation:** `ground_truth_tag` goes only to `validation_labels`; a test fails if any
  module other than `ingest/writers.py`, `history/validation_set.py`, `validation/evaluate.py` mentions it.
- **Origins:** `dma_metrics.origin` ∈ original / generated / scenario_X / upload. Generated rows never overwrite real ones.
- **Stale data:** last known values keep their **original timestamps** (hydraulic evidence
  `last_known_pressure_kpa/_at`); freshness live 1.0, stale decays to 0.25 floor, offline 0.0.
- **Ambiguous places** (e.g. "Mirpur") are flagged, never guessed.
- **Pressure normal alone is not a conflict** with a night-flow rise (F6 only when night flow AND reports are up).
- **Confidence** = agreement × (0.5 + 0.5·min freshness) × coverage × lead confidence, then caps
  (F2 0.5, F4 0.5, F5 0.6, F6 0.65). Review threshold 0.6. Details: `docs/FUSION.md`.
- **Preliminary priority** = 0.35 loss_risk + 0.25 impact + 0.15 sla_urgency + 0.25 report_signal
  (`fusion.policy.weighted_priority`) — this is also the intended **fallback ranker formula**.

## 6. Current scenario behaviour (fused, verified by tests)

| Scenario | DMA | Pattern → next step | Conf | Review | Rules |
|---|---|---|---|---|---|
| Baseline | GUL-014 (#1, prio 0.72) | night_flow_uplift+pressure_stress+report_cluster → acoustic_survey | 0.95 | no | F3 |
| Baseline | MDP-007 (#2, 0.53) | night_flow_uplift+pressure_stress → acoustic_survey | 0.82 | no | |
| A | JTR-002 | metering_artifact_suspected → dma_data_review | 0.55 | yes | F1, F8 |
| **B** | DHN-003 | report_driven → verify_on_site; "10 reports, 6 distinct; meters and pressure normal" | 0.27 | yes | F2, F8 |
| **C** | GUL-014 | frozen_at 2025-12-01T14:32Z; last 142 kPa @ 14:00Z | 0.34 | yes | F3, F4, F8 |
| **C** | MDP-007 | frozen_at 2025-12-01T10:05Z (offline) | 0.14 | yes | F4, F8 |
| **C** | DHN-003 | live, unaffected | 0.80 | no | |
| D | MDP-007 | night_flow_uplift+demand_surge (both causes named) | 0.69 | no | F7 |
| E | GUL-014 | drops 0.72 → 0.32 (pressure_stress only; PE-4401 has no end time in the data) | 0.57 | yes | F8 |
| Role down | GUL-014 | fused from 3 roles, "Hydraulic role unavailable" | 0.60 | yes | F3, F5 |

Data facts worth remembering: metrics are **daily**; crews: only `CREW-N1` (acoustic_survey, night,
16:00–02:00Z, max 2 jobs) is available on the demo evening, `CREW-N2` busy, day crews off shift;
polygons only for GUL-014 and MDP-007; SLA = `work_orders.sla_hours_remaining`.

## 7. Next: Phase 5 (ranking & crew suggestion)

Checklist in `PLAN.md` §Phase 5. Suggested design, fitting the existing code:

1. **Ranker service** `ranker/` (new tiny FastAPI container in `docker-compose.yml`, port 8001,
   `settings.ranker_url`): `POST /rank` takes the fused items' factors, returns priority + factor
   breakdown (weighted contributions) + `model_version`. LightGBM is optional; weights from config is fine.
2. **Fallback ranker** in the API (`api/app/ranking/`): call the service with `ranker_timeout_ms`
   (500 ms); on timeout/error use `weighted_priority` locally → `ranker_mode="fallback"`,
   `review_required=true` on all items, banner flag. Add the ranker to `/ready` checks.
3. **Rank freezing:** for a fused item with `degraded`/`frozen_at`, keep its rank (and priority)
   from the last run where it was not degraded (look back in `fusion_results` / a new `queue_snapshots`
   table) and show `frozen_at`.
4. **Crew suggestion:** greedy over the ranked list: match `next_step` to `crew_type`
   (acoustic_survey → acoustic_survey crew; dma_data_review → meter_audit; pressure_check →
   pressure_survey; verify_on_site → acoustic or any field crew), only crews available at the data
   clock, respect `max_jobs_per_shift`; output `suggested_crew` or "no crew available" — never assign.
   Items with `review_required` get a suggestion but stay "needs human confirmation".
5. **Re-rank after every ingest/replay/reset** (call roles → fusion → rank) and cache the queue
   snapshot in **Redis** (also the "DB down → read-only snapshot" resilience demo later).
6. Every item: `model_version`, `policy_version`, `ranker_mode`, `computed_at`, `data_as_of`.
7. Tests: ranker up vs down (mock the HTTP call), freeze behaviour in Scenario C, crew limits
   (only CREW-N1, max 2 jobs), re-rank after replay.

## 8. Later phases (see `PLAN.md` §5 for full checklists)

| Phase | What | Notes |
|---|---|---|
| 6 | Case workflow & audit | states NEW→ASSIGNED→ACKNOWLEDGED→IN_PROGRESS→RESOLVED / CLOSED_FALSE_POSITIVE, ESCALATED; 409 on bad transitions; `case_audit`; Scenario E merges WO-8831 (owner `crew_lead_night` preserved); CSV audit export |
| 7 | Real API | replace the 4 mock endpoints with real data in the `docs/API_CONTRACT.md` shapes (queue item fields are listed there); keep `mock` key absent |
| **8** | **Operator UI** | **STOP and ask the user first — they will customise it.** Queue, Leaflet map (2 polygons + centroids), evidence drawer, case actions, degraded banners, Bangla toggle (bundle Noto Sans Bengali) |
| 9 | Explanations EN + বাংলা | templates from evidence fields only; Bangla digits; Asia/Dhaka time labelled |
| 10 | Resilience demos | ranker down, invalid ingest, stale sensor, role down (done), DB/Redis down → read-only snapshot; `docs/RESILIENCE.md` |
| 11 | Observability | Prometheus + Grafana containers, provisioned dashboard; metrics already emitted: `ingest_rows_total`, `role_run_seconds`, `role_failures_total`, `fusion_decisions_total` |
| 12 | Load test | Locust on `/api/queue` etc., 10/25/50 users, p50/p95/p99 + errors → `docs/LOADTEST.md` |
| 13 | Scenario verification | make each of A–E replay cleanly from `make reset`; automated B and C assertions (mostly exist in `test_fusion.py`) |
| 14 | Docs | README, ARCHITECTURE (+ diagram), RESPONSIBLE_DESIGN, RESILIENCE, LOADTEST; DATA_NOTE/VALIDATION/FUSION exist |
| 15 | Demo prep | fresh-clone test, rehearsal script in `PLAN.md` §9 |

## 9. Known gaps and gotchas

- `make help` only lists targets without a hyphen (regex `^[a-z]+:`), so `ingest-invalid` and
  `export-validation` don't show. Easy fix: `^[a-z-]+:`.
- Optional folder watcher for ingest not built.
- `/metrics` `ingest_rows_total` counts only API-process ingests (CLI runs are separate processes; they log instead).
- `/metrics` is mounted as an ASGI sub-app: `/metrics` redirects to `/metrics/`.
- Files written into `generated/` by the container are root-owned; the `make validate` /
  `make export-validation` targets `chown` them back (`HOST_UID` in the Makefile).
- A shell command containing `chown -R $(id -u)...` inside `docker run` was blocked by Claude Code's
  safety check; keep such commands simple (the Makefile variable approach works).
- The first `docker compose build` once failed on a transient pip network error; a retry fixed it.
- Starlette prints a deprecation warning about `httpx` in tests: harmless.
- Scenario replays move the data clock forward (A/E to 12-02, D to 12-03), so report windows
  (6 h) and pressure events (24 h) age out for other DMAs: expected, not a bug.
- `docs/mocks/*.json` predate the real field names; Phase 7 should regenerate them from real output
  so the UI work stays aligned.
