# NRW / Leak Prioritization Command Platform (NeuraHack 2026)

Decision support for a water utility control room: fuses DMA metrics, pressure,
work orders and citizen reports into a ranked, explained, human-owned investigation queue.

> Status: **Phase 0 skeleton.** The API serves contract-shaped mock data (`"mock": true`).
> See [PLAN.md](PLAN.md) for the full plan and progress.

## Prerequisites
- Docker 24+ with Compose v2
- ~4 GB free RAM, ports 8000 (API) and 8080 (UI) free
- `make` and `curl` (optional; the raw `docker compose` commands work too)

## Run
```bash
make up        # docker compose up -d --build
make health    # liveness + readiness (db, redis)
make test      # API tests inside the container
```

| URL | What |
|---|---|
| http://localhost:8080 | Operator UI |
| http://localhost:8000/docs | API docs (OpenAPI) |
| http://localhost:8000/health | Liveness |
| http://localhost:8000/ready | Readiness (503 with details if a dependency is down) |

### Loading the Data_Pack
Put the provided `Data_Pack/` folder in the repo root (it is mounted read-only into the API
at `/data/Data_Pack`). Then:

```bash
make seed                  # load the baseline (safe to re-run)
make replay SCENARIO=B     # apply a scenario on top
make reset                 # back to a clean baseline
make ingest-invalid        # demo: every bad row rejected with a reason
make rejections            # latest rejection log
```

### Building behind a TLS-inspecting proxy
Only if `pip`/`npm` fail with certificate errors during the build: copy
`docker-compose.override.example.yml` to `docker-compose.override.yml` and set the CA bundle path.
Not needed on a normal machine.

## Repository layout
See [PLAN.md §3](PLAN.md#3-repository-layout). API contract: [docs/API_CONTRACT.md](docs/API_CONTRACT.md).

## Team workflow
- `main` is always runnable. Each person works on a branch (`p1-ingest`, `p2-intel`, `p3-ui`, `p4-platform`).
- Merge into `main` at least every hour; run `make test` before merging.
- Contract changes (`docs/API_CONTRACT.md`) need team agreement and a version bump.
- Thresholds and weights live in `api/app/config.py` (overridable via `NH_*` env vars), never inline.
