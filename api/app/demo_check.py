"""Pre-demo check (Phase 15): walk the demo path against the running stack and print one line per step.

    make demo-check            (= docker compose exec api python -m app.demo_check)

It resets the data at the start and again at the end, so the demo starts from the baseline. Scenarios B and C,
the judge's pick, are each run twice from a reset. Exit code 0 only if every step passed.
Talks to the API over HTTP like the UI does, so it checks the real running process, not a test copy.
"""

import sys
import time

import httpx

API = "http://localhost:8000"
TOP2 = ["DMA-GUL-014", "DMA-MDP-007"]
results: list[tuple[bool, str]] = []
c = httpx.Client(base_url=API, timeout=60)


def check(ok: bool, what: str, detail: str = "") -> bool:
    results.append((bool(ok), what))
    print(f"  {'PASS' if ok else 'FAIL'}  {what}{('  (' + detail + ')') if detail and not ok else ''}", flush=True)
    return bool(ok)


def step(title: str) -> None:
    print(f"\n{title}", flush=True)


def queue() -> dict:
    return c.get("/api/queue").json()


def item(q: dict, dma: str) -> dict:
    return next(i for i in q["items"] if i["dma_id"] == dma)


def picture(q: dict) -> list:
    return [(i["dma_id"], i["priority"], i["confidence"], i["pattern"]) for i in q["items"]]


def reset() -> float:
    t = time.monotonic()
    r = c.post("/api/reset")
    took = time.monotonic() - t
    check(r.status_code == 200 and r.json().get("rejected") == 0, f"reset ({took:.1f} s)", r.text[:200])
    return took


def replay(s: str) -> None:
    t = time.monotonic()
    r = c.post(f"/api/replay/{s}")
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and body.get("rejected") == 0 and body.get("accepted", 0) > 0,
          f"replay {s}: {body.get('accepted')} rows accepted, {body.get('rejected')} rejected "
          f"({time.monotonic() - t:.1f} s)", r.text[:200])


def scenario_b() -> None:
    q = queue()
    dhn = item(q, "DMA-DHN-003")
    check(dhn["pattern"] == "report_driven" and dhn["next_step"] == "verify_on_site",
          "DHN-003 is report-driven, next step verify on site", f"{dhn['pattern']} / {dhn['next_step']}")
    check(dhn["review_required"] and dhn["confidence"] < 0.6 and not dhn["auto_dispatch"],
          f"DHN-003 needs review, low confidence ({dhn['confidence']:.2f}), no auto-dispatch")
    check([i["dma_id"] for i in q["items"][:2]] == TOP2, "the two real leaks stay on top")
    ev = c.get("/api/dma/DMA-DHN-003").json()["roles"]["reports"]["evidence"]
    check(ev["raw_reports_window"] == 10 and ev["unique_clusters"] == 6,
          f"reports: {ev['raw_reports_window']} raw, {ev['unique_clusters']} distinct")


def scenario_c() -> None:
    q = queue()
    check(q["degraded_dmas"] == TOP2 and [b["code"] for b in q["banners"]] == ["stale_data"],
          "banner: feeds delayed in GUL-014 and MDP-007", str(q["degraded_dmas"]))
    for dma in TOP2:
        i = item(q, dma)
        check(i["rank_frozen"] and i["review_required"] and i["confidence"] <= 0.5,
              f"{dma[4:]}: rank frozen, confidence capped ({i['confidence']:.2f}), needs review")
    check(not item(q, "DMA-DHN-003")["degraded"], "DHN-003 unaffected")


def main() -> int:
    t0 = time.monotonic()
    step("1. Stack")
    try:
        h = c.get("/health").json()
    except httpx.HTTPError as e:
        check(False, "API answers", str(e))
        return 1
    check(h.get("status") == "ok", f"API up (version {h.get('api_version')})")
    r = c.get("/ready")
    checks = r.json().get("checks", {}) if r.status_code == 200 else {}
    check(r.status_code == 200, "database, Redis and ranker reachable", r.text[:200])
    check(checks.get("ranker", {}).get("mode") == "model", "ranker in model mode (not backup)")

    step("2. Baseline")
    reset()
    base = queue()
    check(base["data_as_of"] == "2025-12-01T16:14:00Z" and not base["banners"], "data clock 1 Dec 16:14Z, no banners")
    check([i["dma_id"] for i in base["items"][:2]] == TOP2, "GUL-014 #1, MDP-007 #2")
    case = c.get("/api/cases/CASE-0001").json()
    check(case.get("status") == "ACKNOWLEDGED", f"demo case CASE-0001 is {case.get('status')}")
    bn = c.get("/api/dma/DMA-GUL-014/explain?lang=bn").json()
    check(len(bn.get("sentences", [])) >= 3, "Bangla explanation for GUL-014")

    for n in (1, 2):
        step(f"3.{n} Scenario B (report flood), run {n}")
        replay("B")
        scenario_b()
        reset()
        check(picture(queue()) == picture(base), "back to the exact baseline")

    for n in (1, 2):
        step(f"4.{n} Scenario C (stale pressure), run {n}")
        replay("C")
        scenario_c()
        reset()
        check(picture(queue()) == picture(base), "back to the exact baseline")

    step("5. Case flow")
    r = c.post("/api/cases/CASE-0001/transition",
               json={"action": "start", "actor": "demo-check", "actor_role": "coordinator", "note": "pre-demo check"})
    check(r.status_code == 200 and r.json().get("status") == "IN_PROGRESS", "CASE-0001: start work", r.text[:200])
    audit = c.get("/api/cases/CASE-0001/audit").json()["items"]
    check(audit and audit[-1]["actor"] == "demo-check", "audit row written with the actor")
    check(c.get("/api/cases/audit.csv").status_code == 200, "audit CSV export")

    step("6. Rejections")
    rej = c.get("/api/rejections?limit=5")
    check(rej.status_code == 200, "rejection log answers")

    step("7. Back to the baseline for the demo")
    reset()
    check(c.get("/api/cases/CASE-0001").json().get("status") == "ACKNOWLEDGED", "CASE-0001 back to ACKNOWLEDGED")

    failed = [w for ok, w in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed in {time.monotonic() - t0:.0f} s"
          + (": READY for the demo" if not failed else ": NOT READY"))
    for w in failed:
        print(f"  failed: {w}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
