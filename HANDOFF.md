# Session handoff: NeuraHack 2026 NRW platform

> **For the next Claude session:** read this file first, then `PLAN.md` (the master checklist +
> progress log) and the docs it links. Phases 0–15 are done, committed and pushed. All planned phases are complete; **only the optional `PLAN.md` §8 items remain: ask the user first.**
> Last updated: 2026-12-04, end of Phase 8.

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
| Push state | **local `main` is ahead of origin (Phases 1–7 + handoff not pushed). Ask the user before pushing.** |
| Original Data_Pack (zip extract) | `/home/jihan/Desktop/NeroHack Finals/Data_Pack/Data_Pack/` (also has `__MACOSX` junk). A copy lives in the repo at `Data_Pack/` and is committed |
| Master plan + checklist + progress log | `PLAN.md` (tick items, add a progress-log row at the end of each phase) |
| Docs written so far | `docs/API_CONTRACT.md`, `docs/DATA_NOTE.md`, `docs/VALIDATION.md`, `docs/FUSION.md`, `docs/RANKING.md`, `docs/mocks/*.json` |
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
- **Frontend:** the UI ("WASA control") was designed with the user over 3 rounds on a Claude Design canvas
  and built in Phase 8 (`docs/UI.md`). The user will polish or change it later: keep the design tokens in
  `ui/src/index.css` (`@theme`) and all strings in `ui/src/lib/i18n.jsx`, and ask before redesigning anything.
  Their design feedback so far: minimal header, red for importance (not only shades of blue), a real street map,
  tables to structure information.

## 4. Running it

```bash
make up                    # build + start db, redis, ranker (:8001), api (:8000), ui (:8080), prometheus (:9090), grafana (:3000)
make reset                 # clear data, load baseline + 280 generated history rows, re-rank, open demo CASE-0001
make replay SCENARIO=B     # apply scenario A-E on top (reset first for a clean demo), re-rank
make analyze               # roles + fusion + ranking; prints role table, fused results, queue
make queue                 # print the ranked queue with crew suggestions
make cases                 # list cases with their audit trail
make export-mocks          # regenerate docs/mocks/*.json from real API output (demo data untouched)
make rerank                # rank the newest fusion run again
make ranker-down / ranker-up   # fallback-ranker demo (stop / start the ranker container + re-rank)
make test                  # pytest in api (158 tests, ~80 s) and ranker (4 tests) containers
make validate              # offline validation -> generated/validation/report.json
make ingest-invalid        # demo: invalid_ingest.csv -> 6/6 rows rejected with reasons
make rejections            # rejection log
make export-validation     # write the validation-only injected dataset to generated/validation/
```
API: `POST /api/ingest/{source}`, `POST /api/replay/{A-E}`, `POST /api/reset`, `GET /api/rejections`,
`GET /api/ingest/runs`, `GET /api/history/summary`, `POST /api/analysis/run`,
`GET /api/analysis/latest?dma_id=`, `GET /api/queue`, `POST /api/queue/rerank`, `GET /api/crews`,
`/api/cases` (+ `/{id}`, `/transition`, `/audit`, `/audit.csv`, `/api/cases/audit.csv`), `/health`, `/ready`, `/metrics/`.
`GET /api/dma/{id}`, `GET /api/dma/{id}/explain` (stub), `GET /api/status`. **No mock endpoints remain.**
`docs/mocks/*.json` are now samples of real output (baseline + B/C/E variants) for the UI work.

Role-down demo: `docker compose exec -e NH_DISABLED_ROLES=hydraulic api python -m app.ingest.cli analyze`.

## 5. What is built (Phases 0–7)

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
                                                                    ▼
     ranker container (POST /rank) ─fails─► fallback in API ─► rank freeze ─► crew suggestion
                                                                    ▼
                         queue_snapshots/queue_items (Postgres) + Redis cache ─► GET /api/queue
```

| Area | Files | Notes |
|---|---|---|
| Config | `api/app/config.py` | every threshold/weight/version, `NH_*` env overrides. Versions: api 0.7.0, `fusion-1.0.0`, `roles-1.0.0`; crew skill map `crew_skills_for_step` |
| DB | `api/app/db/schema.sql`, `db/__init__.py` | plain psycopg, schema applied idempotently at startup; `DATA_TABLES` list drives `reset` |
| Ingest | `api/app/ingest/{normalize,pipeline,writers,cli}.py`, `routers/ingest.py` | schema-driven coercion + jsonschema; bad rows → `ingest_rejections` (PII redacted); idempotent upserts; Scenario C = flag overlays + sensor status; Scenario E = WO merge with `work_order_history` |
| History | `api/app/history/{generator,validation_set}.py` | 35 days/DMA anchored on earliest `ok` real row, seed 2026; validation set = 12 synthetic `DMA-VAL-*` DMAs with injected patterns |
| Analysis | `api/app/analysis/{snapshot,features,engine}.py`, `routers/analysis.py` | `Snapshot.at(t)` hides the future; features = robust baseline (median/MAD), uplift, CUSUM |
| Roles | `api/app/roles/{base,temporal,hydraulic,reports,text,impact}.py` | output `{role,dma_id,score,confidence,freshness,pattern_tags,evidence,model_version}` |
| Fusion | `api/app/fusion/policy.py` | `fuse()` → `FusionResult` (pattern, next_step, headline, confidence + parts, review_required, factors, preliminary priority, caveats, conflicts, alternatives, rules_fired, degraded, frozen_at, human_decides, auto_dispatch=false) |
| Ranker service | `ranker/{ranker.py,weights.json,tests/}` | FastAPI :8001, `POST /rank`, `/health`; `ranker-weighted-1.0.0` |
| Ranking | `api/app/ranking/{client,queue,crews}.py`, `routers/queue.py` | client + fallback (500 ms), freeze, greedy crews, snapshots + Redis, auto re-check every 15 s on `GET /api/queue`. Details: `docs/RANKING.md` |
| Cases | `api/app/cases/workflow.py`, `routers/cases.py` | state machine, audit, CSV, WO sync (`sync_work_orders`, run before every re-rank), `seed_demo_case` |
| Read models | `api/app/views/{dma,status,mocks}.py`, `routers/dma.py` | DMA detail (Redis per snapshot+computed_at), status (each part isolated, `problems`), mock exporter |
| Errors | `api/app/main.py` | handlers: HTTPException / validation / `psycopg.OperationalError` → 503 / any → 500, all `{"detail": {"error","message"}}` |
| Validation | `api/app/validation/evaluate.py` | leak precision 1.00 / recall 0.93, holdout BRD-005 rank 3/8 |
| Tests | `api/tests/test_{phase0,ingest,history,roles,fusion,ranking}.py`, `ranker/tests/` | DB tests use an **isolated Postgres schema** per test module (fixture sets `settings.db_schema`), never the demo data |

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
  (`fusion.policy.weighted_priority`) — the ranker service and the fallback use the same weights, so
  the order is identical; fallback only changes mode/version/review flags and adds a banner.
- **Rank freeze** = priority from the newest snapshot where the DMA was not degraded (`queue_items`).
- **Crew suggestion** is greedy in rank order and never assigns; a case `assign` (named actor) is the human
  confirmation. Crews assigned in active cases count against capacity in later suggestions.
- **Cases are never changed by the system**: the only system audit entry is `wo_update` (status unchanged).
- Ranker is **non-critical** in `/ready` (API keeps serving with the fallback).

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

Queue (Phase 5–6, verified live): after `make reset`, GUL-014 #1 carries demo CASE-0001 (ACKNOWLEDGED, CREW-N1
assigned), MDP-007 #2 is suggested CREW-N1 (2/2). Scenario E: CASE-0001 gets a `wo_update` audit entry (WO-8831
closed, leak_repaired), stays ACKNOWLEDGED, GUL drops to #2 (0.32). Without cases, both are suggested CREW-N1 (1/2, 2/2);
B puts DHN-003 at #3 (0.33, verify_on_site, "no crew free: CREW-N1 already has 2/2"); C keeps GUL/MDP at
0.72/0.53 with `rank_frozen` and a `stale_data` banner; ranker stopped → `fallback`, review on all items.

Data facts worth remembering: metrics are **daily**; crews: only `CREW-N1` (acoustic_survey, night,
16:00–02:00Z, max 2 jobs) is available on the demo evening, `CREW-N2` busy, day crews off shift;
polygons only for GUL-014 and MDP-007; SLA = `work_orders.sla_hours_remaining`.

## 7. Next: nothing planned; optional extras only — **ask the user before starting**

Phase 15 is done: `docs/DEMO.md` (runbook: setup, timed script, fallbacks, likely questions), `make demo-check`
(`api/app/demo_check.py`, 42 checks against the live stack, ends on the baseline), demo-path screenshots in
`docs/screenshots/demo/`, fresh-clone test passed. The first `make seed` on an empty database now opens the demo
case (`seed_demo_case_safe(only_if_no_cases=True)`).

Left for the team, not code: a spoken rehearsal with a timer, presenter/driver/Q&A names in `docs/DEMO.md`,
a backup screen recording. Optional extras are in `PLAN.md` §8 (GitHub Actions running pytest is the cheapest).
Known UI nit for the user's polish: in the evidence chart the "1 Dec"/"2 Dec" axis labels and the last point's
value label overlap after a replay moves the data clock to 2 Dec (`ui/src/components/NightFlowChart.jsx`).

## 8. Later phases (see `PLAN.md` §5 for full checklists)

| Phase | What | Notes |
|---|---|---|
| 6 | Case workflow & audit | states NEW→ASSIGNED→ACKNOWLEDGED→IN_PROGRESS→RESOLVED / CLOSED_FALSE_POSITIVE, ESCALATED; 409 on bad transitions; `case_audit`; Scenario E merges WO-8831 (owner `crew_lead_night` preserved); CSV audit export |
| 7 | Real API | replace the 4 mock endpoints with real data in the `docs/API_CONTRACT.md` shapes (queue item fields are listed there); keep `mock` key absent |
| 8 | Operator UI (done) | `docs/UI.md`; React 19 + Vite + Tailwind v4 + Leaflet; left: map critical sites/clusters, disagreement section, ingest panel |
| 9 | Explanations EN + বাংলা (done) | `api/app/explain/templates.py`; sentences carry their source fields |
| 10 | Resilience demos (done) | `docs/RESILIENCE.md`; breakers + read-only mode |
| 11 | Observability (done) | `docs/OBSERVABILITY.md`; Prometheus :9090, Grafana :3000 |
| 12 | Load test (done) | `docs/LOADTEST.md`, `make loadtest` |
| 13 | Scenario verification (done) | `docs/SCENARIOS.md`, `tests/test_scenarios.py` |
| 14 | Docs (done) | README, `docs/ARCHITECTURE.md` (+ diagram), `docs/RESPONSIBLE_DESIGN.md` |
| 15 | Demo prep (done) | `docs/DEMO.md`, `make demo-check`, `docs/screenshots/demo/` |

## 9. Known gaps and gotchas

- GitHub Codespaces (`docs/CODESPACES.md`): pip in the python:3.12-slim image (OpenSSL 3.5) failed every download there, because its post-quantum TLS handshake is too large for one packet and that network drops it. The Dockerfiles' pip step uses classic groups (`OPENSSL_CONF=/tmp/pip-tls.cnf`). Don't remove it. `gh codespace ssh` works (sshd feature).
- Fresh-clone test: use `COMPOSE_PROJECT_NAME=<other>` so it does not share the `neurahack` volume, and stop the main stack first (same ports).
- Breaker state is per process: CLI commands (`make queue`, `make replay`) can pay one slow first failure (~8 s DNS).
- Ranker metrics (`ranker_mode`, `ranker_requests_total`) count only the API process; CLI re-ranks
  (`make replay` etc.) run in a separate process.
- In Scenario C the frozen priorities equal the live ones (priority factors don't use the stale
  pressure value), so the freeze shows as labels/caveats rather than a changed order.
- DMA detail Redis entries expire after 1 h; keyed by snapshot id + computed_at (ids restart after reset).
- Case audit `at` is wall-clock (2026), `data_as_of` is the data clock (2025-12-01): both are stored on purpose.
- Every case create/transition calls `rerank_from_db` (a new queue snapshot each time; cheap with 8 DMAs).
- A degraded, low-confidence item can still take the only free crew in the greedy suggestion
  (e.g. C: GUL-014 conf 0.34 gets CREW-N1); the reason says it needs review first. Revisit if judges object.
- Optional folder watcher for ingest not built.
- Map tiles: CARTO basemaps now answer "API key required", so the UI uses `tile.openstreetmap.org` (attribution
  kept; fine for a demo, not for heavy use). Tiles need internet; without it the map shows the grid and the marks.
  The Claude Design canvas still references CARTO tiles.
- The dev-server preview config lives in the parent folder: `../.claude/launch.json` (`ui-dev`, port 5173).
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
