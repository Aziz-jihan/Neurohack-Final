"""Phase 11: metrics beyond the counters each module keeps for itself.

* `http_requests_total{method,route,status}` and `http_request_seconds{method,route}`: per route *template*
  (`/api/dma/{dma_id}`), so the number of series stays small.
* A scrape-time collector that reads current state instead of counting events: dependency breakers
  (`dependency_up`, `dependency_failures`), `api_read_only`, and the newest queue snapshot from the cache
  (`queue_items`, `queue_review_required`, `queue_degraded_dmas`, `queue_data_as_of_timestamp_seconds`,
  `dma_priority`, `dma_confidence`, `dma_data_freshness_seconds`). Reading the queue goes through the Redis
  breaker, so a scrape never waits on a stopped Redis.
"""

from __future__ import annotations

from datetime import datetime

from prometheus_client import REGISTRY, Counter, Histogram
from prometheus_client.core import GaugeMetricFamily

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_SECONDS = Histogram("http_request_seconds", "HTTP request latency", ["method", "route"],
                         buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))


def route_of(request) -> str:
    r = request.scope.get("route")
    return getattr(r, "path", None) or "unmatched"


def observe(method: str, route: str, status: int, seconds: float) -> None:
    HTTP_REQUESTS.labels(method, route, str(status)).inc()
    HTTP_SECONDS.labels(method, route).observe(seconds)


def _ts(s: str | None) -> float | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


class StateCollector:
    def collect(self):
        from app import resilience
        from app.ranking import queue as rq

        up = GaugeMetricFamily("dependency_up", "1 = the API can reach the dependency (breaker closed)",
                               labels=["dependency"])
        fails = GaugeMetricFamily("dependency_failures", "Failed attempts in the current outage (0 when up)",
                                  labels=["dependency"])
        for b in (resilience.DB, resilience.REDIS, resilience.RANKER):
            up.add_metric([b.name], 0 if b.is_open else 1)
            fails.add_metric([b.name], b.failures)
        yield up
        yield fails
        yield GaugeMetricFamily("api_read_only", "1 = database down, API serving last saved copies",
                                value=1 if resilience.DB.is_open else 0)

        q = rq.cache_get()
        if not q:
            return
        items = q.get("items", [])
        yield GaugeMetricFamily("queue_items", "Areas in the newest queue snapshot", value=len(items))
        yield GaugeMetricFamily("queue_review_required", "Areas a person must review before any crew goes out",
                                value=sum(1 for i in items if i.get("review_required")))
        yield GaugeMetricFamily("queue_degraded_dmas", "Areas with stale or offline input",
                                value=len(q.get("degraded_dmas", [])))
        as_of = _ts(q.get("data_as_of"))
        if as_of is not None:
            yield GaugeMetricFamily("queue_data_as_of_timestamp_seconds", "Data clock of the newest snapshot",
                                    value=as_of)
        pr = GaugeMetricFamily("dma_priority", "Priority in the newest snapshot", labels=["dma_id"])
        cf = GaugeMetricFamily("dma_confidence", "Confidence in the newest snapshot", labels=["dma_id"])
        fr = GaugeMetricFamily("dma_data_freshness_seconds",
                               "Seconds between the data clock and this area's last live input (0 = live)",
                               labels=["dma_id"])
        for i in items:
            pr.add_metric([i["dma_id"]], i["priority"])
            cf.add_metric([i["dma_id"]], i["confidence"])
            frozen = _ts(i.get("frozen_at"))
            fr.add_metric([i["dma_id"]], max(0.0, as_of - frozen) if (frozen and as_of) else 0.0)
        yield pr
        yield cf
        yield fr


_registered = False


def register() -> None:
    global _registered
    if not _registered:
        REGISTRY.register(StateCollector())
        _registered = True
