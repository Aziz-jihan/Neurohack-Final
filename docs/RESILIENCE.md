# Resilience

What happens when a part of the platform fails, how to trigger it for a demo, and what you should see.
Each case is covered by automated tests; timings below were measured on the Docker Compose stack.

The rule throughout: **keep showing the operator something true, say plainly what is missing, and never let a
weaker picture send a crew out on its own.**

## At a glance

| Failure | Trigger | What the operator sees | Recovers | Tests |
|---|---|---|---|---|
| Ranking service down | `make ranker-down` | "Backup ranking" in the header and a banner; same formula and weights computed in the API; every item needs review | `make ranker-up`; back to the model within ~15 s, no restart | `test_ranking.py` (fallback, timeout, recheck), `test_resilience.py::test_ranker_breaker_skips_the_network` |
| Invalid rows in a file | `make ingest-invalid`, then `make rejections` | Bad rows rejected one by one with a reason; good rows (if any) still load | n/a | `test_ingest.py` |
| Sensor goes stale (Scenario C) | `make replay SCENARIO=C` | "Feeds delayed in 2 areas" banner; those areas keep the rank they had at their last live data; confidence capped; last values shown with their own time | When fresh data arrives | `test_fusion.py`, `test_api.py::test_detail_scenario_c_*` |
| Low confidence | any item with confidence < threshold | Dashed confidence line, "needs review"; crew suggestions say "confirm after review" | n/a | `test_fusion.py::test_f8_*`, `test_phase0.py` |
| One analysis role down | `NH_DISABLED_ROLES=hydraulic make up`, then `make reset` | "Hydraulic role unavailable" on every item, review required | `make up` without it, then `make reset` | `test_fusion.py::test_role_down_demo` |
| **Database down** | `make db-down` | Red "Database unreachable: read-only" banner, "Read-only" in the header. Queue, area detail, map, cases and status keep showing the last saved picture. Case changes are refused | `make db-up`; banner clears by itself within ~10 s | `test_resilience.py` |
| **Redis down** | `make redis-down` | Nothing visible to the operator; the API reads from Postgres. Analyst view lists "redis unavailable" | `make redis-up` | `test_resilience.py::test_redis_down_serves_from_db_fast` |

Check the API's view of its dependencies at any time with `make deps` (`GET /ready`).

## Nothing goes out on its own

No path in the system dispatches a crew. The queue only *suggests* a crew; every suggestion carries
`needs_human_confirmation: true`, and a crew is committed only when a named person assigns it through a case
(`POST /api/cases/{id}/transition`, audited). Items that are degraded, low-confidence, ranked by the backup
formula or affected by a missing role are additionally marked `review_required`, and their crew suggestion says
"needs human review before any crew is committed".

## Failing fast: breakers with background retry (Phase 10)

When a container is stopped, even resolving its hostname takes several seconds inside Docker, longer than any
connect timeout. Before Phase 10, a stopped Postgres made `/api/status` hang past 10 s, and a stopped Redis made
the queue, area detail, status and crews hang too, even though Postgres was fine.

`api/app/resilience.py` keeps one breaker each for Postgres, Redis and the ranker:

1. A background monitor probes all three every 5 s (`health_probe_interval_s`). An outage is usually noticed
   there, not by a user's request.
2. Once a dependency has failed, every call to it fails **at once** without touching the network
   (Postgres: `psycopg.OperationalError`, so the usual 503 path applies; Redis: treated as a cache miss;
   ranker: backup ranking).
3. A background thread retries it after 1 s, 2 s, 4 s, 8 s, then every 10 s (`breaker_base_backoff_s`,
   `breaker_max_backoff_s`). The first success closes the breaker and logs `dependency_recovered`.
   User requests never wait on a retry.

Each change is logged as JSON (`dependency_down` with the attempt count and next wait, `dependency_recovered`).
The breaker state (`open`, `down_since`, `failures`, `last_error`, `retry_in_s`) is in `/ready` and in
`/api/status` → `dependencies`.

Only if a request arrives in the few seconds before the monitor has noticed does that one request pay the slow
first failure (~8 s with Docker DNS).

## Database down: read-only

| Endpoint | With the DB down |
|---|---|
| `GET /api/queue`, `/api/crews` | Last snapshot from Redis, `served_from: "cache"`, `read_only: true` |
| `GET /api/dma/{id}`, `/explain` | Cached per snapshot in Redis; an area not opened before the outage answers 503 |
| `GET /api/map` | Last good copy (Redis, then memory), `read_only: true`. Taken at start-up and after every reset |
| `GET /api/cases`, `/api/cases/{id}` | Last good copy of that exact request, `read_only: true` |
| `GET /api/status` | 200, `status: "degraded"`, `read_only: true`, last saved roles/feeds/sources, a problem line saying so |
| Any write (cases, ingest, replay, reset, rerank) | 503 `database_unavailable` with `read_only: true`, `retry_in_s`, and a `Retry-After` header |
| `GET /ready` | 503 with the breaker state |

Last good copies live in `app/lastgood.py` (Redis with a 24 h expiry, plus process memory) and are cleared on
`POST /api/reset`.

![Database down: coordinator queue](screenshots/14-db-down-read-only.png)

![Database down: analyst view keeps the last saved roles and feeds](screenshots/15-db-down-analyst.png)

## Ranking service down

The ranker is not required. If it is down, slow (> 500 ms) or returns a bad answer, the API ranks with the same
documented formula (`fallback-weighted-1.0.0`) and marks the queue `ranker_mode: "fallback"`. On the next queue
request after the ranker's state changes (checked at most every 15 s), the stored analysis is ranked again
without re-running the roles. Requests stay under 50 ms while it switches over.

![Ranker down: backup ranking](screenshots/12-fallback.png)

## Stale sensor (Scenario C)

Pressure sensors in Mohammadpur Beribadh and Mirpur-10 stop reporting. Those two areas are marked degraded:
confidence is capped (0.34 and 0.14 in the demo data), their rank is frozen where it was at their last live
data, every last-known value shows its own timestamp, and the explanation says
"Sensor SNS-GUL-14A has been silent since 20:32 (3 h 28 min)".

![Scenario C: feeds delayed](screenshots/10-scenario-c.png)

![Scenario C: evidence for Mirpur-10](screenshots/11-evidence-mdp-c.png)

## Invalid ingest

`make ingest-invalid` loads `Data_Pack/samples/invalid_ingest.csv`: six rows, six different faults. Each is
rejected with its row number and reason, stored in `ingest_rejections`, and logged as an `ingest_rejected` JSON
line. `make rejections` lists them; the analyst view counts rejections in the last 24 h per source.

```
[run 11] dma_metrics   invalid_ingest.csv   accepted=0   rejected=6
    REJECTED row 2: metered_consumption_kl: -50.0 is less than the minimum of 0
    REJECTED row 3: ts: invalid timestamp 'not-a-timestamp'
    REJECTED row 4: dma_id: unknown DMA 'DMA-XXX-999'
    REJECTED row 5: data_quality_flags.0: 'unknown_flag' is not an allowed value
    REJECTED row 6: metered_consumption_kl: invalid number 'abc'
    REJECTED row 7: dma_id: required field missing
```

## Demo script (about 3 minutes)

```bash
make reset                 # baseline
make db-down               # wait ~15 s: red read-only banner; open an area, open the map: still there
make deps                  # db: ok false, open true, retry_in_s …
make db-up                 # banner clears by itself within ~10 s
make ranker-down           # backup ranking banner; every item needs review
make ranker-up             # back to the model
make replay SCENARIO=C     # feeds delayed in 2 areas, frozen ranks, capped confidence
make ingest-invalid        # six rejected rows with reasons
make reset
```

## Limits

- Breaker state is per API process. CLI commands (`make queue`, `make replay`) run in their own process and
  can pay the slow first failure once.
- An area whose detail was never opened before the outage cannot be shown while the DB is down.
- Redis and Postgres down together: the API serves what is in process memory (map, cases, status parts) and
  the queue answers 503 `queue_unavailable`.
