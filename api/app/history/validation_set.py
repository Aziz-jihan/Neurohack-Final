"""Validation-only synthetic dataset with injected, labelled patterns.

This is a SEPARATE copy used offline to measure the intelligence roles (Phase 3
validation). It is never written to the production tables and never shown in the
operator app. DMA ids are synthetic (DMA-VAL-0xx) so they cannot be confused with
the Data_Pack DMAs.

Each synthetic DMA gets `baseline_days` of normal history (same generator as the
live baseline) followed by `eval_days` in which one pattern may be injected:

  physical_leak_onset     night flow ramps +15-30 % over 3-5 days; inflow rises with it;
                          billed consumption flat -> apparent loss widens
  billing_batch_artifact  one day: consumption +25-40 %, inflow flat, flag billing_batch
                          -> apparent loss negative (artifact, not a leak)
  heat_demand_surge       2-3 days: consumption and inflow +6-10 % together, night flow flat
  stale_data              1-2 days repeat the last good values with flag stale
  report_flood_no_loss    metrics flat; 15 near-identical citizen reports (viral flood)
  ok (control)            nothing injected

Leak DMAs also get a small genuine report cluster (3-5 distinct reports).
Output columns follow Data_Pack/schemas so the same loaders can read them.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import settings
from app.history.generator import Anchor, generate_rows, rng_for

VALIDATION_VERSION = "validation-set-1.0.0"
METRIC_COLS = ["dma_id", "ts", "metered_consumption_kl", "night_flow_kl_h", "inflow_kl",
               "data_quality_flags", "ground_truth_tag"]
REPORT_COLS = ["report_id", "ts", "channel", "text", "language", "landmark", "dma_id_hint",
               "lat", "lon", "duplicate_of", "cluster_label"]

# 12 synthetic DMAs: pattern mix chosen so every pattern appears at least twice.
PLAN = (["physical_leak_onset"] * 3 + ["billing_batch_artifact"] * 2 + ["heat_demand_surge"] * 2
        + ["stale_data"] * 2 + ["report_flood_no_loss"] * 1 + ["ok"] * 2)

LEAK_TEXTS = [
    ("bn", "রাস্তায় পাইপ ফেটে পানি পড়ছে"),
    ("en", "Water leaking from the road near the mosque"),
    ("mixed", "pipe theke pani beriye jacche road e"),
    ("bn", "রাতে পানির চাপ খুব কম"),
    ("en", "Low pressure all night in our lane"),
]
FLOOD_TEXT = ("bn", "এলাকায় পানি নেই, সবাই শেয়ার করুন")


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def build(seed: int | None = None, baseline_days: int | None = None, eval_days: int = 14,
          end: datetime = datetime(2025, 12, 1, tzinfo=timezone.utc)) -> dict:
    """Return {"metrics": [...], "reports": [...], "manifest": {...}}; deterministic for a seed."""
    seed = settings.history_seed if seed is None else seed
    baseline_days = baseline_days or settings.history_days
    metrics, reports, injections = [], [], []
    for i, pattern in enumerate(PLAN, start=1):
        dma_id = f"DMA-VAL-{i:03d}"
        rng = rng_for(dma_id + ":val", seed)
        consumption = rng.uniform(240, 700)
        inflow = consumption * (1 + rng.uniform(0.02, 0.06))
        night_flow = inflow / 24 * rng.uniform(0.6, 0.8)
        anchor = Anchor(dma_id, end + timedelta(days=1), consumption, inflow, night_flow)
        rows = generate_rows(anchor, baseline_days + eval_days, seed)
        for r in rows:
            r["data_quality_flags"] = ["ok"]
            r["ground_truth_tag"] = "ok"
        eval_rows = rows[baseline_days:]
        onset = rng.randint(2, eval_days - 6)
        info = {"dma_id": dma_id, "pattern": pattern, "onset": _ts(eval_rows[onset]["ts"])}

        if pattern == "physical_leak_onset":
            uplift, ramp = rng.uniform(0.15, 0.30), rng.randint(3, 5)
            base_nf = eval_rows[onset - 1]["night_flow_kl_h"]
            for j, r in enumerate(eval_rows[onset:]):
                extra_nf = base_nf * uplift * min(1.0, (j + 1) / ramp)
                r["night_flow_kl_h"] = round(r["night_flow_kl_h"] + extra_nf, 2)
                r["inflow_kl"] = round(r["inflow_kl"] + extra_nf * 24, 1)  # leak runs all day
                r["ground_truth_tag"] = "physical_leak_onset"
            info.update(uplift_pct=round(uplift * 100, 1), ramp_days=ramp)
            for k in range(rng.randint(3, 5)):
                lang, text = LEAK_TEXTS[k % len(LEAK_TEXTS)]
                reports.append(_report(dma_id, eval_rows[onset]["ts"] + timedelta(hours=14, minutes=17 * k),
                                       len(reports), text, lang, "leak_cluster"))
        elif pattern == "billing_batch_artifact":
            r = eval_rows[onset]
            r["metered_consumption_kl"] = round(r["metered_consumption_kl"] * (1 + rng.uniform(0.25, 0.40)), 1)
            r["data_quality_flags"] = ["billing_batch"]
            r["ground_truth_tag"] = "billing_batch_artifact"
        elif pattern == "heat_demand_surge":
            surge = rng.uniform(0.06, 0.10)
            for r in eval_rows[onset:onset + rng.randint(2, 3)]:
                add = r["metered_consumption_kl"] * surge
                r["metered_consumption_kl"] = round(r["metered_consumption_kl"] + add, 1)
                r["inflow_kl"] = round(r["inflow_kl"] + add, 1)
                r["ground_truth_tag"] = "heat_demand_surge"
            info["surge_pct"] = round(surge * 100, 1)
        elif pattern == "stale_data":
            last = eval_rows[onset - 1]
            for r in eval_rows[onset:onset + rng.randint(1, 2)]:
                for f in ("metered_consumption_kl", "inflow_kl", "night_flow_kl_h"):
                    r[f] = last[f]
                r["data_quality_flags"] = ["stale"]
                r["ground_truth_tag"] = "stale_data"
        elif pattern == "report_flood_no_loss":
            t0 = eval_rows[onset]["ts"] + timedelta(hours=11)
            first = len(reports)
            for k in range(15):
                rep = _report(dma_id, t0 + timedelta(minutes=2 * k), len(reports), FLOOD_TEXT[1], FLOOD_TEXT[0],
                              "viral_flood", channel="social")
                if k:
                    rep["duplicate_of"] = f"RPT-VAL-{first:04d}" if k % 2 else ""  # only half pre-marked
                reports.append(rep)
            for r in eval_rows[onset:onset + 1]:
                r["ground_truth_tag"] = "report_flood_no_loss"
        else:
            info["onset"] = None

        for r in rows:
            r["apparent_loss_kl"] = round(r["inflow_kl"] - r["metered_consumption_kl"], 3)
        metrics += rows
        injections.append(info)

    manifest = {
        "version": VALIDATION_VERSION, "seed": seed, "baseline_days": baseline_days, "eval_days": eval_days,
        "purpose": "offline validation only; never loaded into production tables",
        "injections": injections,
    }
    return {"metrics": metrics, "reports": reports, "manifest": manifest}


def _report(dma_id: str, ts: datetime, n: int, text: str, lang: str, cluster: str, channel: str = "app") -> dict:
    return {"report_id": f"RPT-VAL-{n:04d}", "ts": _ts(ts), "channel": channel, "text": text, "language": lang,
            "landmark": "", "dma_id_hint": dma_id, "lat": "", "lon": "", "duplicate_of": "", "cluster_label": cluster}


def export(out_dir: Path, seed: int | None = None) -> dict:
    data = build(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "validation_metrics.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=METRIC_COLS, extrasaction="ignore")
        w.writeheader()
        for r in data["metrics"]:
            w.writerow({**r, "ts": _ts(r["ts"]), "data_quality_flags": "|".join(r["data_quality_flags"])})
    with (out_dir / "validation_reports.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REPORT_COLS)
        w.writeheader()
        w.writerows(data["reports"])
    (out_dir / "manifest.json").write_text(json.dumps(data["manifest"], indent=2, ensure_ascii=False), encoding="utf-8")
    return data["manifest"]
