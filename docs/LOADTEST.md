# Load test

**Result:** at 10, 25 and 50 simulated operators the API answered every request (0 errors in 10,120
requests), with p95 of 9 ms and p99 of at most 21 ms across all endpoints. A stress run at 200 users
(199 requests/s, about 2,000 open operator screens) still had 0 errors and p95 15 ms. Only p99 rose, to 290 ms,
with the single API process at about 70 % of one CPU core.

## Method

- **Tool:** Locust 2.43.1 (`locustio/locust` container on the Compose network, talking to `http://api:8000`
  directly, not through the UI's nginx).
- **Scenario** (`loadtest/locustfile.py`), read-only, matching what the operator UI does:

  | Share | Request |
  |---:|---|
  | 80 % | `GET /api/queue` |
  | 10 % | `GET /api/dma/{dma_id}` (random area of 8) |
  | 5 % | `GET /api/dma/{dma_id}/explain?lang=en\|bn` |
  | 5 % | `GET /api/cases` |

- **Pacing:** each simulated user waits 0.8–1.2 s between requests. The real UI polls the queue every 10 s, so
  **one simulated user is about ten open screens**: 50 users ≈ 500 operators watching the queue.
- **Runs:** 10, 25 and 50 users, 2 minutes each, all users started at once, 10 s pause between runs. Plus one
  60 s stress run at 200 users.
- **State:** `POST /api/reset` before the runs (baseline data, 8 areas, the demo case open). Ranker up,
  Redis and Postgres up, Prometheus and Grafana scraping every 5 s.
- **Run it:** `make loadtest` (or `make loadtest DURATION=30s USERS="10"`). Output: `loadtest/results/`
  (`u<N>_stats.csv`, `u<N>_stats_history.csv`, `u<N>_failures.csv`, `u<N>.html`, and `summary.md` from
  `loadtest/summarize.py`).

## Machine

| | |
|---|---|
| CPU | Intel Core i5-1145G7 (11th gen), 4 cores / 8 threads, laptop |
| Memory | 15 GiB |
| OS | Arch Linux, kernel 7.2.3 |
| Runtime | Docker 29.7.2, Compose; all 7 containers plus Locust on the same machine |
| API | Python 3.12, FastAPI, **one uvicorn worker** (the default in `api/Dockerfile`) |
| Data | PostgreSQL 16, Redis 7 |

The load generator shares the machine with the system under test, so these numbers are conservative.

## Results

From the Locust CSVs (`loadtest/results/summary.md`). Times in milliseconds.

| Users | Endpoint | Requests | RPS | p50 | p95 | p99 | max | Errors |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | `/api/queue` | 963 | 8.1 | 3 | 5 | 21 | 31 | 0 |
| 10 | `/api/dma/{dma_id}` | 123 | 1.0 | 4 | 6 | 17 | 20 | 0 |
| 10 | `/api/dma/{dma_id}/explain` | 50 | 0.4 | 3 | 16 | 37 | 37 | 0 |
| 10 | `/api/cases` | 50 | 0.4 | 9 | 13 | 13 | 13 | 0 |
| 10 | **all** | **1,186** | **10.0** | **3** | **9** | **21** | 37 | **0** |
| 25 | `/api/queue` | 2,387 | 20.0 | 3 | 5 | 9 | 58 | 0 |
| 25 | `/api/dma/{dma_id}` | 298 | 2.5 | 4 | 6 | 37 | 46 | 0 |
| 25 | `/api/dma/{dma_id}/explain` | 157 | 1.3 | 3 | 5 | 39 | 59 | 0 |
| 25 | `/api/cases` | 143 | 1.2 | 9 | 11 | 16 | 49 | 0 |
| 25 | **all** | **2,985** | **25.1** | **3** | **9** | **11** | 59 | **0** |
| 50 | `/api/queue` | 4,773 | 40.1 | 3 | 6 | 10 | 132 | 0 |
| 50 | `/api/dma/{dma_id}` | 593 | 5.0 | 4 | 6 | 9 | 131 | 0 |
| 50 | `/api/dma/{dma_id}/explain` | 307 | 2.6 | 3 | 5 | 8 | 127 | 0 |
| 50 | `/api/cases` | 276 | 2.3 | 9 | 12 | 79 | 118 | 0 |
| 50 | **all** | **5,949** | **50.0** | **4** | **9** | **13** | 132 | **0** |
| 200 (stress, 60 s) | **all** | **11,757** | **199.1** | **4** | **15** | **290** | 524 | **0** |

Resource use, sampled during the 200-user run: API 69 % of one core and 170 MiB; Postgres 6 %; Redis 4 %.

The Grafana dashboard during the runs (the `API traffic` row): the three steps at 10, 25 and 50 users, then
the 200-user spike. The p99 spike at the very start is the `POST /api/reset` before the first run, not load.

![Grafana during the load test](screenshots/19-grafana-loadtest.png)

## Interpretation

- **Throughput follows the users one to one** (10 → 25 → 50 → 199 requests/s), so the API was not saturated
  at any planned level. Requests did not queue up.
- **Reads are cheap because they are cached.** The queue is one Redis read of the newest snapshot, and an area's
  detail is cached in Redis per snapshot. Ranking, fusion and the roles run when data changes (ingest, replay,
  reset, case change), not when someone looks. That is why `/api/queue` has p50 3 ms at every level.
- **`/api/cases` is the slowest endpoint** (p50 9 ms): it reads Postgres on every call. Still well inside budget.
- **The limit is one Python process.** At 200 users, p95 is still 15 ms, but p99 grows to 290 ms as requests
  wait for the single worker (about 70 % of a core, while Postgres and Redis sit near idle). The first step to
  scale further is more uvicorn workers. That needs Prometheus multiprocess mode, and the per-process breaker
  and last-good state (Phase 10) would then be per worker, which is acceptable.
- **The other limit is the machine.** Locust, Grafana, Prometheus and the stack all share 4 laptop cores.

## Not covered

- Writes under load (case transitions, ingest, replay): each write re-ranks the queue. They are rare in
  operation (people, not machines, make them) and were left out on purpose.
- Load while a dependency is down. With the database down, reads are served from the last good copy, which is
  the same cache path measured here.
- The UI's nginx (static files and the `/api` proxy) was not in the path.
