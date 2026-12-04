# Observability

`make up` starts Prometheus and Grafana with the rest of the stack.

| What | Where |
|---|---|
| Grafana dashboard "NeuraHack: platform health" (home page, no login needed to view) | http://localhost:3000 |
| Prometheus (targets, queries, alerts) | http://localhost:9090, alerts at `/alerts` |
| API metrics | http://localhost:8000/metrics/ |
| Ranker metrics | http://localhost:8001/metrics/ |
| Liveness / readiness | `/health`, `/ready` (`make deps`) |

Grafana's admin password is `GRAFANA_ADMIN_PASSWORD` (default `admin`, demo only). The dashboard is provisioned
from `observability/grafana/dashboards/neurahack.json`, which `observability/grafana/make_dashboard.py`
generates. Edit the script, run it, then `docker compose restart grafana`.

## The dashboard

The top row answers one question: **can the operator trust what they see right now?**
It shows the database (down = read-only), Redis, the ranking mode (model or backup), areas with delayed feeds,
areas needing review, and the data clock.

![Grafana: healthy](screenshots/16-grafana.png)

The other rows:
- **Areas:** priority, confidence (ochre below the 0.6 review threshold) and input delay per area.
- **API traffic:** requests per second and p95 latency by route, latency p50/p95/p99, and responses by status
  (503 is the planned read-only answer, ochre; 500 is red).
- **Pipeline:** ingest rows by result, role run time, ranker calls by result, fusion decisions by pattern,
  case transitions, and dependency outages (failed attempts in the current outage).

With the database stopped (`make db-down`), the Database tile turns red, writes show up as 503s, and two alerts
fire:

![Grafana: database down](screenshots/17-grafana-db-down.png)

![Prometheus alerts](screenshots/18-prometheus-alerts.png)

## Metrics

| Metric | Type | Labels | From |
|---|---|---|---|
| `http_requests_total` | counter | method, route (template, e.g. `/api/dma/{dma_id}`), status | `app/observability.py` |
| `http_request_seconds` | histogram | method, route | `app/observability.py` |
| `dependency_up`, `dependency_failures` | gauge | dependency = db, redis, ranker | breakers, read at scrape time |
| `api_read_only` | gauge | | 1 while the DB is down |
| `queue_items`, `queue_review_required`, `queue_degraded_dmas`, `queue_data_as_of_timestamp_seconds` | gauge | | newest queue snapshot (via the Redis cache) |
| `dma_priority`, `dma_confidence`, `dma_data_freshness_seconds` | gauge | dma_id | newest queue snapshot; freshness = data clock minus last live input |
| `ranker_mode` | gauge | | 1 model, 0 backup formula |
| `ranker_requests_total`, `ranker_request_seconds` | counter, histogram | result | API's calls to the ranker |
| `ingest_rows_total` | counter | source, result | ingest pipeline |
| `role_run_seconds`, `role_failures_total` | histogram, counter | role | analysis engine |
| `fusion_decisions_total` | counter | pattern, review_required | fusion |
| `case_transitions_total` | counter | action, to_status | case workflow |
| `ranker_rank_requests_total`, `ranker_ranked_items_total`, `ranker_rank_seconds` | counter, histogram | | ranker service |

Scrapes of `/metrics` are neither counted nor logged. Counters belong to the API process: CLI commands
(`make replay`, `make queue`) run in their own process, so their ingest and role counts don't appear.

## Alerts

There is no Alertmanager in the demo; firing alerts show in Prometheus (`/alerts`).
The rules are in `observability/prometheus/alerts.yml`.

| Alert | When |
|---|---|
| `ApiReadOnly` | database unreachable for 10 s: the API is serving the last saved picture |
| `DependencyDown` | any of db, redis, ranker unreachable for 10 s |
| `RankerFallback` | queue ranked by the backup formula for 30 s |
| `ApiDown` | Prometheus cannot scrape the API for 15 s |
| `ServerErrors` | any 5xx other than the planned 503 for 30 s |
| `SlowQueue` | p95 of `GET /api/queue` above 1 s for 1 min |

## Logs

The API logs one JSON object per line: `{"ts", "level", "logger", "msg": {"event", …}}` (`docker compose logs api`).

| Event | Fields |
|---|---|
| `http` | method, route, path, status, ms |
| `ingest_rejected` | run_id, source, file, row_no, reason, raw (free text with phone numbers and e-mails masked) |
| `queue_ranked`, `ranker_fallback`, `ranker_mode_changed` | snapshot_id, run_id, ranker_mode, data_as_of, degraded_dmas, top |
| `case_created`, `case_transition` | case_id, dma_id and owner (created); action, from, to, actor (transition) |
| `dependency_down`, `dependency_recovered` | dependency, error, failures, retry_in_s / down_since |
| `db_unavailable`, `unhandled_error` | path, error |

Citizen report text is masked (phone numbers, e-mail addresses) before it is logged, stored as a rejection, or
returned by the API.
