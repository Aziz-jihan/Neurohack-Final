# NRW / Leak Prioritization Command Platform (NeuraHack 2026)

Decision support for a water utility control room. It fuses DMA flow metrics, pressure events, work orders
and citizen reports (Bangla and English) into one ranked, explained investigation queue. **A person decides
every step**: the system suggests where to look and which crew could go, never dispatches, never accuses.

![Architecture](docs/diagrams/architecture.png)

## Prerequisites

- Docker 24+ with Compose v2
- About 4 GB free RAM; ports 8000, 8001, 8080, 9090 and 3000 free
- `make` and `curl` (optional: every target is a plain `docker compose` command, see the `Makefile`)
- The provided `Data_Pack/` folder in the repo root (mounted read-only into the API)

## Run

```bash
make up        # build and start the 7 containers
make seed      # load the baseline and open the demo case (first run; safe to re-run)
make health    # liveness and readiness
```

| URL | What |
|---|---|
| http://localhost:8080 | Operator UI (coordinator, crew lead, analyst; English and Bangla) |
| http://localhost:8000/docs | API docs (OpenAPI) |
| http://localhost:8000/health, `/ready` | Liveness; readiness with each dependency's state |
| http://localhost:3000 | Grafana dashboard "NeuraHack: platform health" (no login to view) |
| http://localhost:9090 | Prometheus: targets, queries, alerts |
| http://localhost:8000/metrics/, http://localhost:8001/metrics/ | Raw metrics (API, ranker) |

No Docker on your machine? Open the repo in **GitHub Codespaces**: the stack starts by itself
([docs/CODESPACES.md](docs/CODESPACES.md)).

`make help` lists every command. `make down` stops the stack; `make clean` also deletes the database volume.

## Data and scenarios

```bash
make reset                 # clean baseline: 8 areas, demo case CASE-0001 open
make replay SCENARIO=B     # apply a scenario (A–E) on top
make queue                 # ranked queue with crew suggestions, in the terminal
make cases                 # cases and their audit trail
make ingest-invalid        # every bad row rejected with a reason
make rejections            # latest rejection log
```

The analyst view in the UI has the same replay and reset buttons. What each scenario shows is in
[docs/SCENARIOS.md](docs/SCENARIOS.md).

## A five-minute demo

Before presenting, `make demo-check` walks this path against the running stack (about 5 s). The full
runbook, with timings, fallbacks and likely questions, is [docs/DEMO.md](docs/DEMO.md).

1. Open http://localhost:8080 as **coordinator**. Mohammadpur Beribadh (GUL-014) and Mirpur-10 (MDP-007) are at
   the top: suspected physical loss, night flow drifting up since 29 Nov. Open one to see the evidence, the
   plain explanation and the suggested crew.
2. Switch the language to **বাংলা**, and the role to **crew lead** (phone view).
3. Analyst view → replay **B**: a social media burst about Dhanmondi. Ten reports, six distinct; it is marked
   "verify on site first" and stays below the real leaks.
4. Replay **C**: two pressure feeds go silent. "Feeds delayed in 2 areas"; those areas keep their rank and
   their confidence is capped.
5. Reset (analyst view). As **crew lead**, press **Start work** on Mohammadpur Beribadh. Back as coordinator,
   open it: the case timeline shows every step of CASE-0001 with who and when.
6. `make db-down`: the red read-only banner appears and the queue, map and cases are still there.
   `make db-up` clears it by itself. Grafana (http://localhost:3000) shows the outage.
7. `make reset`.

## Tests

The full testing guide, from a one-minute smoke test to a manual UI pass and failure tests, is
[docs/TESTING.md](docs/TESTING.md).

```bash
make test        # API (159) and ranker (4) tests inside their containers
make validate    # role validation against the labelled set: generated/validation/report.json
make loadtest    # Locust at 10/25/50 users (docs/LOADTEST.md)
```

## Documentation

| Document | What it covers |
|---|---|
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Containers, data flow, roles, fusion, ranking, cases, repository layout |
| [RESPONSIBLE_DESIGN](docs/RESPONSIBLE_DESIGN.md) | What the system must not do, human decisions, audit, personal data, limitations |
| [API_CONTRACT](docs/API_CONTRACT.md) | Every endpoint, field and error |
| [DATA_NOTE](docs/DATA_NOTE.md) | The provided data, its quirks, generated history, the validation set |
| [VALIDATION](docs/VALIDATION.md) | How the roles are scored, results, ground-truth discipline |
| [FUSION](docs/FUSION.md) | Fusion rules F1–F8 and confidence |
| [RANKING](docs/RANKING.md) | Priority formula, backup ranking, rank freezing, crew suggestion |
| [UI](docs/UI.md) | The operator UI, its views and visual language |
| [SCENARIOS](docs/SCENARIOS.md) | Scenarios A–E and what each one shows |
| [RESILIENCE](docs/RESILIENCE.md) | Failures, read-only mode, demo script |
| [OBSERVABILITY](docs/OBSERVABILITY.md) | Metrics, dashboard, alerts, logs |
| [LOADTEST](docs/LOADTEST.md) | Load test method and results |
| [CODESPACES](docs/CODESPACES.md) | Run it in GitHub Codespaces; share the UI with judges |
| [TESTING](docs/TESTING.md) | How to test it: automated tests, validation, manual UI pass, failures, load, fresh clone |
| [DEMO](docs/DEMO.md) | Demo runbook: setup, script, fallbacks, likely questions |
| [Scenes deck](docs/WASA-control-scenes.pptx) | The UI scene by scene |
| [PLAN](PLAN.md), [HANDOFF](HANDOFF.md) | Build plan and progress; state for whoever picks this up next |

## Configuration

Every threshold, weight and version is in `api/app/config.py` and can be overridden with an `NH_*`
environment variable (for example `NH_DISABLED_ROLES=hydraulic make up`, then `make reset`, to demo a missing role).

### Building behind a TLS-inspecting proxy

Only if `pip` or `npm` fail with certificate errors during the build: copy
`docker-compose.override.example.yml` to `docker-compose.override.yml` and set the CA bundle path.
Not needed on a normal machine.

## Team workflow

- `main` is always runnable. Run `make test` before merging.
- Contract changes (`docs/API_CONTRACT.md`) need team agreement and a version bump.
- Thresholds and weights live in `api/app/config.py`, never inline.
