"""Offline validation of the intelligence roles. Validation-only: reads ground-truth labels.

  1. Temporal role, day by day over the 14 evaluation days of the injected dataset:
     leak detection precision/recall, detection delay, false alarms by pattern,
     artifact and demand-surge tagging, and leak-vs-artifact confusion.
  2. Reports role on the injected report clusters: viral flood vs genuine leak cluster.
  3. Data_Pack holdout_injection.csv: does the injected leak DMA rise to the top?
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from app.analysis import features as feat
from app.analysis import snapshot as snap
from app.config import settings
from app.history import validation_set
from app.ingest.normalize import parse_ts
from app.roles import reports, temporal

LEAK_ALARM_SCORE = 0.4


def _to_snapshot_rows(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        out[r["dma_id"]].append({
            "dma_id": r["dma_id"], "ts": r["ts"], "consumption": r["metered_consumption_kl"],
            "night_flow": r["night_flow_kl_h"], "inflow": r["inflow_kl"], "loss": r["apparent_loss_kl"],
            "flags": r["data_quality_flags"], "origin": "validation", "label": r["ground_truth_tag"]})
    return dict(out)


def leak_alarm(o) -> bool:
    return (o.score >= LEAK_ALARM_SCORE and "probable_metering_artifact" not in o.pattern_tags
            and bool({"night_flow_uplift", "apparent_loss_widening"} & set(o.pattern_tags)))


def evaluate_temporal(data: dict) -> dict:
    metrics = _to_snapshot_rows(data["metrics"])
    dmas = {d: {"dma_id": d, "name": d, "zone_code": "VAL", "centroid_lat": 0, "centroid_lon": 0,
                "population_est": 0, "geometry": None} for d in metrics}
    full = snap.Snapshot(as_of=max(r["ts"] for rs in metrics.values() for r in rs), dmas=dmas, metrics=metrics)
    m = data["manifest"]
    first_eval = min(r["ts"] for r in metrics[next(iter(metrics))]) + timedelta(days=m["baseline_days"])
    s0 = full.at(first_eval)
    model = temporal.fit_iforest(s0, feat.compute_all(s0))
    pattern = {i["dma_id"]: i["pattern"] for i in m["injections"]}
    onset = {i["dma_id"]: parse_ts(i["onset"]) for i in m["injections"] if i["onset"]}

    tp = fp = fn = tn = 0
    art = Counter()
    surge = Counter()
    false_alarms = Counter()
    confusion = Counter()
    first_alarm: dict[str, object] = {}
    for k in range(m["eval_days"]):
        t = first_eval + timedelta(days=k)
        s = full.at(t)
        outs = temporal.run(s, feat.compute_all(s), model=model)
        for d, o in outs.items():
            label = metrics[d][[r["ts"] for r in metrics[d]].index(t)]["label"]
            alarm = leak_alarm(o)
            is_leak = label == "physical_leak_onset"
            tp += alarm and is_leak
            fp += alarm and not is_leak
            fn += (not alarm) and is_leak
            tn += (not alarm) and not is_leak
            if alarm and not is_leak:
                false_alarms[pattern[d]] += 1
            if alarm and is_leak and d not in first_alarm:
                first_alarm[d] = t
            is_art, pred_art = label == "billing_batch_artifact", "probable_metering_artifact" in o.pattern_tags
            art[("tp" if pred_art else "fn") if is_art else ("fp" if pred_art else "tn")] += 1
            if is_art and alarm:
                confusion["billing_artifact_called_leak"] += 1
            if is_leak and pred_art:
                confusion["leak_called_artifact"] += 1
            is_surge, pred_surge = label == "heat_demand_surge", "demand_surge" in o.pattern_tags
            surge[("tp" if pred_surge else "fn") if is_surge else ("fp" if pred_surge else "tn")] += 1

    leak_dmas = [d for d, p in pattern.items() if p == "physical_leak_onset"]
    delays = {d: (first_alarm[d] - onset[d]).days if d in first_alarm else None for d in leak_dmas}
    return {
        "leak_alarm_rule": f"score >= {LEAK_ALARM_SCORE} and night_flow_uplift/apparent_loss_widening and not artifact",
        "leak_day_level": {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": _div(tp, tp + fp),
                           "recall": _div(tp, tp + fn)},
        "leak_dmas_detected": f"{sum(v is not None for v in delays.values())}/{len(leak_dmas)}",
        "detection_delay_days": delays,
        "false_alarm_days_by_pattern": dict(false_alarms),
        "artifact_tagging": {**art, "precision": _div(art["tp"], art["tp"] + art["fp"]),
                             "recall": _div(art["tp"], art["tp"] + art["fn"])},
        "demand_surge_tagging": {**surge, "precision": _div(surge["tp"], surge["tp"] + surge["fp"]),
                                 "recall": _div(surge["tp"], surge["tp"] + surge["fn"])},
        "confusion": {"billing_artifact_called_leak": confusion["billing_artifact_called_leak"],
                      "leak_called_artifact": confusion["leak_called_artifact"]},
    }


def evaluate_reports(data: dict) -> dict:
    reps = []
    for r in data["reports"]:
        reps.append({**r, "ts": parse_ts(r["ts"]), "lat": None, "lon": None, "lang_label": r["language"],
                     "duplicate_of": r["duplicate_of"] or None, "landmark": None})
    dmas = {d: {"dma_id": d, "centroid_lat": 0, "centroid_lon": 0, "geometry": None}
            for d in {r["dma_id_hint"] for r in reps}}
    out = {}
    for d in sorted(dmas):
        mine = [r for r in reps if r["dma_id_hint"] == d]
        as_of = max(r["ts"] for r in mine) + timedelta(minutes=10)
        s = snap.Snapshot(as_of=as_of, dmas=dmas, reports=mine)
        res, _ = reports.run(s)
        o = res[d]
        out[d] = {"truth": mine[0]["cluster_label"], "raw": o.evidence["raw_reports_window"],
                  "unique_clusters": o.evidence["unique_clusters"], "score": o.score, "confidence": o.confidence,
                  "tags": o.pattern_tags}
    flood = [v for v in out.values() if v["truth"] == "viral_flood"]
    leak = [v for v in out.values() if v["truth"] == "leak_cluster"]
    return {"per_dma": out,
            "viral_floods_flagged": f"{sum('viral_flood' in v['tags'] for v in flood)}/{len(flood)}",
            "genuine_clusters_not_flagged_viral": f"{sum('viral_flood' not in v['tags'] for v in leak)}/{len(leak)}"}


def evaluate_holdout(conn) -> dict:
    """Inject holdout_injection.csv rows in memory on top of the live baseline and rank by the
    temporal score. The holdout gives night flow only: consumption and inflow are carried
    from the DMA's previous day (documented assumption)."""
    s = snap.load(conn)
    path = Path(settings.data_pack_dir) / "samples" / "holdout_injection.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    truth = {}
    for h in rows:
        prev = s.metrics[h["dma_id"]][-1]
        ts = parse_ts(h["ts"])
        s.metrics[h["dma_id"]] = s.metrics[h["dma_id"]] + [{**prev, "ts": ts, "night_flow": float(h["night_flow_kl_h"]),
                                                             "origin": "holdout", "flags": ["ok"]}]
        truth[h["dma_id"]] = h["ground_truth_tag"]
    s = s.at(max(parse_ts(h["ts"]) for h in rows))
    outs = temporal.run(s, feat.compute_all(s))
    ranked = sorted(outs.values(), key=lambda o: o.score, reverse=True)
    rank = {o.dma_id: i + 1 for i, o in enumerate(ranked)}
    return {d: {"truth": t, "temporal_score": outs[d].score, "rank_by_temporal": rank[d], "of": len(ranked),
                "tags": outs[d].pattern_tags, "uplift_pct": outs[d].evidence.get("night_flow_uplift_pct")}
            for d, t in truth.items()}


def evaluate_all(conn=None) -> dict:
    data = validation_set.build()
    out = {"validation_set": data["manifest"]["version"], "seed": data["manifest"]["seed"],
           "temporal": evaluate_temporal(data), "reports": evaluate_reports(data)}
    if conn is not None:
        out["holdout"] = evaluate_holdout(conn)
    return out


def _div(a, b):
    return round(a / b, 3) if b else None
