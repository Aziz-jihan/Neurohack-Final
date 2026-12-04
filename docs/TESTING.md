# Testing guide

How to check that the platform works, from a two-minute smoke test to a full manual pass.
Every command here was run against the stack; the expected results are what it actually prints.

## Which test for what

| You have | Run | It tells you |
|---|---|---|
| 1 minute | `make health` | All parts are up and reachable |
| 1 minute | `make demo-check` | The demo path works end to end (42 checks, about 5 s) |
| 3 minutes | `make test` | All 159 API and 4 ranker automated tests pass |
| 15 minutes | [Manual UI pass](#4-manual-ui-pass) | What a person sees is right, in English and Bangla |
| 10 minutes | [Failure tests](#5-failure-tests) | The system degrades safely when a part fails |
| 8 minutes | `make loadtest` | Speed and errors under load |
| 20 minutes | [Fresh-clone test](#9-fresh-clone-test) | It runs on a machine that has never seen it |

Before a demo: `make health`, `make test`, `make demo-check`. Before merging a change: `make test`.

## 0. Setup

```bash
make up        # build and start the 7 containers
make seed      # first run: load the baseline and open the demo case
make health    # expect "status":"ok" and "status":"ready" with db, redis, ranker ok
```

`make reset` brings the data back to the baseline at any time. It is safe: the data is demo data, and
`Data_Pack/` is mounted read-only.

## 1. Automated tests

```bash
make test
```

Expected: `159 passed` (API), then `4 passed` (ranker), in about 80 seconds.

The tests run inside the containers against the real Postgres and Redis. **Each test file uses its own
database schema** (`test_cases`, `test_scenarios`, …) and drops it afterwards, so running them never touches the
demo data. If the database is down, the database tests are skipped, not failed.

Run part of the suite:

```bash
docker compose exec api pytest -q tests/test_scenarios.py                  # one file
docker compose exec api pytest -q tests/test_scenarios.py -k scenario_b    # tests whose name matches
docker compose exec api pytest -q -x                                       # stop at the first failure
docker compose exec api pytest -q --lf                                     # only last run's failures (all, if none failed)
```

What each file covers:

| File | Tests | Covers |
|---|---:|---|
| `test_phase0.py` | 4 | Health endpoints; the contract-shaped mocks the UI was built against |
| `test_ingest.py` | 22 | Schema and type checks, every rejection reason, idempotent re-ingest, phone/e-mail masking, ground truth kept apart (and a code scan that nothing else reads it) |
| `test_history.py` | 13 | Generated baseline history (labelled, never overwrites real rows), the validation-only dataset |
| `test_roles.py` | 18 | Language detection, report categories, the four roles on replayed data, validation floors (leak precision ≥ 0.9, recall ≥ 0.8) |
| `test_fusion.py` | 20 | One test per rule F1–F8, confidence caps, role-down handling, no auto-dispatch, a scan of all output wording for accusations |
| `test_ranking.py` | 16 | Ranker service and backup formula, timeout and re-check, rank freezing, crew suggestion, re-rank after ingest, cache |
| `test_cases.py` | 14 | Case state machine, 409 on bad transitions, reason for false alarm, audit and CSV, scenario E work-order sync, demo case on seed and reset |
| `test_api.py` | 17 | Area detail, status, explanations, one error format, serving while degraded, personal data masked in responses |
| `test_resilience.py` | 9 | Breakers fail fast, background retry, read-only without the database, Redis down, metrics |
| `test_scenarios.py` | 9 | Baseline, A–E, B + C in either order, replay twice, reset restores the exact baseline |
| `ranker/tests/test_ranker.py` | 4 | The ranking service on its own |

Some tests are parametrized, so 142 test functions make 159 tests.

## 2. Validation of the analysis

```bash
make validate
```

Scores the roles against a labelled validation set that the analysis never sees (ground truth is split off at
ingest). Writes `generated/validation/report.json` and prints it. Method, results and limits are in
[VALIDATION](VALIDATION.md). The pass/fail floors are enforced by `test_roles.py`, so `make test` already
fails if the scores drop.

## 3. Pre-demo check

```bash
make demo-check
```

Walks the demo path through the live API, the same way the UI does:

1. API, database, Redis and ranker reachable; ranker in model mode.
2. Baseline: data clock 1 Dec 16:14Z, GUL-014 #1, MDP-007 #2, CASE-0001 acknowledged, Bangla explanation.
3. Scenario B twice: DHN-003 report-driven, 10 raw / 6 distinct reports, confidence 0.27, real leaks stay on top.
4. Scenario C twice: banner for 2 delayed feeds, ranks frozen, confidence capped (0.34, 0.14).
5. Case flow: start work, audit row with the actor, CSV export.
6. Rejection log.
7. Reset, so the demo starts from the baseline.

Expected last line: `42/42 passed in 5 s: READY for the demo`. Any `FAIL` line names the step; the exit code
is 1.

## 4. Manual UI pass

Open http://localhost:8080. The header switches role (Coordinator, Crew lead, Analyst) and language (EN, বাংলা).
A URL like `http://localhost:8080/?role=crew&lang=bn` opens a role and language directly, and
`#/dma/DMA-GUL-014` opens an area's evidence. Start with `make reset`.

### Baseline

| Check | Expected |
|---|---|
| Header | "22:14, 1 Dec" (Dhaka time) and "All live" |
| Queue | #1 Mohammadpur Beribadh (GUL-014), #2 Mirpur-10 Block A (MDP-007); the other six "nothing unusual" |
| Lead card | Priority 0.72, confidence high 0.95, the factor bar (suspected loss, impact, citizen reports, work order deadline), "Case 0001, acknowledged", "CREW-N1 on it" |
| Map | Area outlines for GUL-014 and MDP-007 (the only areas with polygons in the data) |
| Evidence (Review evidence) | Headline, "In plain words" (hover a sentence to see which evidence it came from), night-flow chart with the usual range and "Drift starts 29 Nov", four signals table, citizen reports, case timeline (opened, assigned, acknowledged) |
| Bangla | Every label, number (Bangla digits) and explanation in Bangla; citizen reports stay in their own language |
| Crew lead | Phone-width view; GUL-014 with **Start work** and **Escalate**; MDP-007 shown as suggested, waiting for the coordinator |
| Analyst | Feeds, roles and versions, sources and rejections, Replay A–E buttons, Reset to baseline |

### Scenarios

Use the analyst view's buttons (or `make replay SCENARIO=X`), and **Reset to baseline** between scenarios.
What each should show, from [SCENARIOS](SCENARIOS.md):

| Scenario | Expected |
|---|---|
| **A** billing spike | JTR-002: "metering artifact suspected", next step data review, confidence lowered (0.575 → 0.553), review required, no crew. Never called a leak or theft |
| **B** report flood | DHN-003 (Dhanmondi Rd 27 West) at #3: "10 reports, 6 separate complaints", "check on site first", confidence low 0.27, "A person must review first"; 4 reports marked "same person as …". GUL-014 and MDP-007 stay #1 and #2 |
| **C** stale pressure | Banner "Feeds delayed in 2 areas"; GUL-014 and MDP-007 "Rank frozen", confidence low (0.34, 0.14) with a dashed line, "Pressure sensor SNS-GUL-14A silent since 20:32"; last reading shown with its own time; DHN-003 unaffected |
| **B then C** | Both at once; the same in the other order |
| **D** combined stress | MDP-007: night flow up **and** demand up, both in the headline and the plain explanation, the demand-only alternative shown, next step acoustic survey |
| **E** case closure | WO-8831 closed as leak repaired; GUL-014 drops from #1 (0.72) to #2 (0.32); CASE-0001 gets a "Work order updated" entry by `system:work_order_sync` but **stays acknowledged**: a person resolves it |

### Case actions

| Do | Expected |
|---|---|
| Crew lead → Start work on GUL-014 | Case moves to in progress; the timeline adds a row with the actor and time |
| Coordinator → Close as false alarm | Asks for a reason; the confirm button stays disabled until one is typed (the API also refuses an empty reason) |
| Any action on a case | Only the actions allowed for that role and state are shown |
| Analyst → Reset to baseline | CASE-0001 back to acknowledged |

### Things that must never appear

- The words theft, illegal, steal or fraud, anywhere.
- A crew sent without a person confirming it.
- High confidence on an area whose feed is delayed.
- A time without its source: every last-known value carries its own timestamp.

## 5. Failure tests

Each is a `make` target; the expected behaviour is detailed in [RESILIENCE](RESILIENCE.md). Run
`make reset` first, and `make deps` at any point to see the API's view of each dependency.

| Test | Do | Expected | Recover |
|---|---|---|---|
| Ranking service down | `make ranker-down` | Header "Backup ranking" and a banner; same order (same formula); every item needs review | `make ranker-up`: back to the model within about 15 s |
| Database down | `make db-down`, wait 15 s | Red "Database unreachable: read-only" banner, "Read-only" in the header; queue, map, cases, opened areas still shown; case actions refused (503 with `Retry-After`) | `make db-up`: the banner clears by itself within about 10 s |
| Redis down | `make redis-down` | Nothing changes for the operator (served from Postgres); analyst view lists Redis as unavailable | `make redis-up` |
| One analysis role off | `NH_DISABLED_ROLES=hydraulic make up`, then `make reset` | "Part of the analysis is unavailable"; every item says "Hydraulic role unavailable" and needs review | `make up`, then `make reset` |
| Invalid rows | `make ingest-invalid`, then `make rejections` | 0 accepted, 6 rejected, each with its row number and reason | nothing to recover |

Check the ranker and database cases in Grafana too (next section): the tiles turn red and alerts fire.

## 6. Observability

| Check | Where | Expected |
|---|---|---|
| Dashboard | http://localhost:3000 | "NeuraHack: platform health" opens without a login; top row green (database, Redis, ranker in model mode) |
| Targets | http://localhost:9090/targets | `api` and `ranker` both up |
| Alerts | http://localhost:9090/alerts | Nothing firing; after `make db-down`, `ApiReadOnly` and `DependencyDown` fire within about 15 s |
| Raw metrics | http://localhost:8000/metrics/ | `http_requests_total`, `dependency_up`, `dma_priority`, … |
| Logs | `docker compose logs api` | One JSON object per line; no phone numbers or e-mail addresses |

Details in [OBSERVABILITY](OBSERVABILITY.md).

## 7. API by hand

The full contract is [API_CONTRACT](API_CONTRACT.md); interactive docs at http://localhost:8000/docs.
Useful checks with `curl`, with what they return on the baseline:

```bash
curl -s localhost:8000/api/queue                                  # ranked queue: items, banners, ranker_mode
curl -s localhost:8000/api/dma/DMA-GUL-014                        # evidence for one area
curl -s "localhost:8000/api/dma/DMA-GUL-014/explain?lang=bn"      # plain explanation in Bangla
curl -s -X POST localhost:8000/api/replay/B                       # {"scenario":"B","accepted":11,"rejected":0,...}
curl -s -X POST localhost:8000/api/reset                          # back to the baseline
```

The error cases, each with one error format `{"detail": {"error", "message"}}`:

```bash
# 409: a step the state machine does not allow
curl -s -X POST localhost:8000/api/cases/CASE-0001/transition \
  -H 'Content-Type: application/json' -d '{"action":"resolve","actor":"tester"}'
# -> invalid_transition: "Cannot resolve a case in status ACKNOWLEDGED; allowed: ['start', 'escalate', 'close_false_positive']"

# 400: false alarm without a reason
curl -s -X POST localhost:8000/api/cases/CASE-0001/transition \
  -H 'Content-Type: application/json' -d '{"action":"close_false_positive","actor":"tester"}'
# -> reason_required

# 422: no actor (every change needs a named person)
curl -s -X POST localhost:8000/api/cases/CASE-0001/transition \
  -H 'Content-Type: application/json' -d '{"action":"start"}'
# -> validation_error, fields: [{"loc": ["body","actor"], ...}]

# 404: unknown area or scenario
curl -s localhost:8000/api/dma/DMA-NOPE        # -> not_found
curl -s -X POST localhost:8000/api/replay/Z     # -> unknown_scenario

# Upload a file: every bad row rejected with a reason
curl -s -X POST localhost:8000/api/ingest/dma_metrics -F file=@Data_Pack/samples/invalid_ingest.csv
# -> "accepted": 0, "rejected": 6
curl -s "localhost:8000/api/rejections?limit=6"
```

Run `make reset` afterwards.

## 8. Load test

```bash
make loadtest                          # 10, 25 and 50 users, 2 minutes each (about 7 minutes)
make loadtest DURATION=30s USERS="10"  # a quick run
```

Results in `loadtest/results/` (`summary.md` and an HTML report per run). Expected on a laptop: 0 errors, p95
under 20 ms. Method and the measured numbers are in [LOADTEST](LOADTEST.md). It resets the data first.

## 9. Fresh-clone test

Checks that a new machine can run it from the repository alone. Stop the main stack first (same ports), and
use another Compose project name so the clone gets its own empty database:

```bash
make down
git clone https://github.com/Aziz-jihan/Neurohack-Final.git /tmp/nh-fresh
cd /tmp/nh-fresh
export COMPOSE_PROJECT_NAME=nhfresh
make up && make seed && make health && make test && make demo-check
docker compose down -v      # removes only the clone's containers and database
unset COMPOSE_PROJECT_NAME
```

Last measured: build 66 s (base images already downloaded), start 11 s, seed 2 s, all tests pass, demo check
42/42. Then go back to the repo folder and `make up`.

## 10. When something fails

| Symptom | Likely cause | Do |
|---|---|---|
| `make test`: many tests skipped | Database not reachable | `make ps`; `make up` |
| A scenario test fails after editing thresholds | `api/app/config.py` values change results | Check [SCENARIOS](SCENARIOS.md) for the numbers the tests expect |
| UI shows old screens after a rebuild | Browser cache | Hard reload; nginx already sends `no-cache` for the page |
| A request takes about 8 s once after stopping a container | Docker DNS lookup before the breaker notices | Expected once; see [RESILIENCE](RESILIENCE.md) limits |
| `demo-check` fails on "ranker in model mode" | Ranker stopped | `make ranker-up` |
| `make validate` cannot write its report | `generated/` owned by root | It fixes ownership itself; on another machine check `HOST_UID` in the `Makefile` |
| `pip` or `npm` certificate errors during the build | TLS-inspecting proxy | See "Building behind a TLS-inspecting proxy" in the [README](../README.md) |
