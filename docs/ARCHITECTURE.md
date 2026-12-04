# Architecture

How a reading in a data file becomes a ranked, explained item that a person decides on.

![Architecture](diagrams/architecture.png)

The source is [`diagrams/architecture.svg`](diagrams/architecture.svg). Re-render the PNG with
`rsvg-convert -w 1600 docs/diagrams/architecture.svg -o docs/diagrams/architecture.png`.

## Containers

`docker-compose.yml` defines seven containers. `make up` starts all of them.

| Container | Port | What it does | Needed? |
|---|---|---|---|
| `api` | 8000 | FastAPI: ingest, analysis, fusion, queue, cases, explanations, health, metrics | yes |
| `db` | (internal) | PostgreSQL 16: every record, role run, fusion result, queue snapshot and case | yes, but the API stays read-only without it ([RESILIENCE](RESILIENCE.md)) |
| `redis` | (internal) | Redis 7: newest queue snapshot, area detail per snapshot, last good copies | no, the API falls back to Postgres |
| `ranker` | 8001 | Weighted priority ranking service (`ranker/ranker.py`, `weights.json`) | no, the API has a backup with the same formula |
| `ui` | 8080 | React 19 + Vite + Tailwind v4 + Leaflet, served by nginx, which proxies `/api` | yes, for operators |
| `prometheus` | 9090 | Scrapes the API and ranker every 5 s; alert rules | no |
| `grafana` | 3000 | Dashboard "NeuraHack: platform health" | no |

## Data flow

1. **Inputs.** The provided `Data_Pack/` files (mounted read-only at `/data/Data_Pack`), the scenario replays
   A–E (`make replay SCENARIO=B` or `POST /api/replay/B`), and uploads (`POST /api/ingest/{source}`).
   `app/history/generator.py` extends the short baselines; every generated row is labelled `generated`
   ([DATA_NOTE](DATA_NOTE.md)).
2. **Ingest** (`app/ingest/`). Every row is checked against a JSON schema and its types. A row with an unknown
   area or a bad timestamp is rejected with its row number and reason, logged, and stored in
   `ingest_rejections`; the good rows still load. Phone numbers and e-mail addresses in free text are masked.
   Ingest is idempotent: a replay run twice does not double anything.
3. **Store** (`app/db/schema.sql`). Metrics with origin labels, sensor and feed state, pressure events,
   citizen reports, work orders and their history, crews, critical sites, landmarks, then role runs and
   outputs, fusion results, queue snapshots and items, cases and the append-only `case_audit`.
   `ground_truth_tag` is split off into `validation_labels` and never read by the analysis
   ([VALIDATION](VALIDATION.md)).
4. **Snapshot at the data clock** (`app/analysis/snapshot.py`). Analysis runs at the time of the newest data,
   not the wall clock, so a replay of 1 Dec 2025 behaves the same on any day.
5. **Four roles** (`app/roles/`), each with its own evidence and confidence:

   | Role | File | Looks at |
   |---|---|---|
   | R1 Temporal | `temporal.py` | night flow against the area's own baseline, CUSUM drift, isolation forest, billing artifacts |
   | R2 Hydraulic | `hydraulic.py` | low-pressure events, sensor freshness; a last value keeps its own time |
   | R3 Reports | `reports.py`, `text.py` | language (Bangla, English, mixed), place lookup in the gazetteer, near-duplicates and viral bursts, distinct complaints |
   | R4 Impact | `impact.py` | people served, clinics and schools nearby, work-order SLA, crews on shift |

   A role that fails, or is switched off with `NH_DISABLED_ROLES`, is reported as unavailable; the other roles
   still run and every item needs review.
6. **Fusion** (`app/fusion/policy.py`, rules F1–F8, [FUSION](FUSION.md)). Combines the roles into a pattern,
   a next step, a headline, caveats, alternatives and `review_required`.
   Confidence = agreement × freshness × coverage × lead confidence, then capped on stale or conflicting data.
   Below 0.60 an item always needs review.
7. **Ranking** (`app/ranking/`, [RANKING](RANKING.md)).
   Priority = 0.35 × loss risk + 0.25 × impact + 0.15 × SLA urgency + 0.25 × report signal.
   The API calls the ranker; if it is down, slow (> 500 ms) or answers badly, the API ranks with the same
   formula itself and marks the queue `ranker_mode: "fallback"`. An area with stale inputs keeps the rank it had
   at its last live data. Crews are *suggested* per item (shift, skills, load), never assigned.
8. **Queue snapshot.** The ranked queue is stored in Postgres and cached in Redis. Analysis runs when data
   changes (ingest, replay, reset, case change, rerank), not when someone looks, so reads are one Redis lookup
   ([LOADTEST](LOADTEST.md): p95 9 ms at 50 users).
9. **Serve** (`app/routers/`, `app/views/`, [API_CONTRACT](API_CONTRACT.md)). Queue, area detail, map, crews,
   status, plain explanations in English and Bangla (`app/explain/templates.py`), cases, analysis and demo
   controls. One error format; `/health` and `/ready`.
10. **A person decides.** The UI ([UI](UI.md)) has three views: coordinator (queue, map, evidence), crew lead
    (phone view, Bangla), analyst (feeds, roles, demo controls). Every crew commitment is a case transition by
    a named person, recorded in the audit log.

## Cases

`app/cases/workflow.py` is the only place a case changes state:
NEW → ASSIGNED → ACKNOWLEDGED → IN_PROGRESS → RESOLVED, plus ESCALATED, CLOSED_FALSE_POSITIVE (a reason is
required) and reopen. Each change writes an audit row with actor, role, from, to, note and the data clock.
A work-order update from the data is recorded as `wo_update` by `system:work_order_sync`, but it never
closes a case: a person does ([SCENARIOS](SCENARIOS.md), scenario E).

## Resilience and observability

- **Breakers** for Postgres, Redis and the ranker (`app/resilience.py`): once a dependency fails, calls fail at
  once and a background thread retries it. A monitor probes all three every 5 s.
- **Read-only mode** (`app/lastgood.py`): with the database down, reads come from the last good copy and
  writes answer 503 with `Retry-After`. Details in [RESILIENCE](RESILIENCE.md).
- **Metrics** at `/metrics/` on the API and ranker; Prometheus alerts and a Grafana dashboard. Logs are one
  JSON object per line, with personal data masked. Details in [OBSERVABILITY](OBSERVABILITY.md).

## Repository layout

```
api/                      FastAPI service
  app/
    main.py               app, lifespan (schema, warm map, monitor), error handlers, access log
    config.py             every threshold, weight and version (overridable with NH_* env vars)
    ingest/               schema checks, normalising, masking, writers, CLI
    history/              baseline generator, validation set
    analysis/             snapshot at the data clock, features, engine that runs the roles
    roles/                R1 temporal, R2 hydraulic, R3 reports (+ text), R4 impact
    fusion/               policy F1–F8
    ranking/              ranker client + backup, queue snapshot and cache, crew suggestion
    cases/                case workflow and audit
    explain/              plain-language sentences, English and Bangla
    validation/           evaluation against the validation labels
    views/, routers/      HTTP endpoints
    resilience.py, lastgood.py, observability.py, health.py
    db/schema.sql
  tests/                  pytest (unit, API, scenarios, resilience)
ranker/                   ranking service, weights.json, tests
ui/                       React UI, nginx.conf
observability/            prometheus/ (config, alerts), grafana/ (provisioning, dashboard + generator)
loadtest/                 Locust scenario, run script, results
Data_Pack/                provided data (read-only): samples/, scenarios/ A–E, schemas/
generated/                exported mock responses (mocks/) and validation results (validation/)
docs/                     this documentation, diagrams, screenshots, scenes deck
Makefile                  every command used in the docs (`make help`)
```
