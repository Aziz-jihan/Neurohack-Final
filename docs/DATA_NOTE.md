# Data note

What data the platform uses, what we generated, how it is labelled, and the limits.
All Data_Pack data is synthetic; DMA ids, zone codes and coordinates are invented.

## 1. Provided data (Data_Pack)

| File | Rows | Notes |
|---|---|---|
| `dma_master.csv` | 8 DMAs | centroids for all; population and pipe km estimates |
| `dma_boundaries.geojson` | 2 polygons | only DMA-GUL-014 and DMA-MDP-007; other DMAs are shown at their centroid |
| `dma_metrics.csv` | 17 | **daily** rows; 1–4 days per DMA (2025-11-28 → 2025-12-01) |
| `citizen_reports.csv` | 5 | Bangla, English, Banglish; language labels can be wrong; some rows lack lat/lon |
| `work_orders.csv` | 4 | `sla_hours_remaining` is the SLA; `assignee_role` contains the literal string `"null"` |
| `pressure_events.csv` | 3 | `pressure_kpa`, `severity`, `feed_status` |
| `critical_sites.csv`, `crews.csv`, `landmark_gazetteer.csv` | 5 / 5 / 8 | crew skill = `crew_type`; gazetteer `aliases` are pipe-separated |
| `invalid_ingest.csv` | 6 | every row must be rejected |
| `holdout_injection.csv` | 2 | optional offline self-test (Phase 3 validation) |
| `scenarios/` | A–E | replayed with `make replay SCENARIO=X` |

## 2. Data-quirk handling at ingest (Phase 1)

| Quirk | Handling |
|---|---|
| `data_quality_flags` is a string in CSV, an array in the schema | split on `\|` into an array; unknown flags → row rejected |
| literal `"null"` / empty cells | stored as real NULL |
| timestamps | parsed to UTC; offsets converted; naive values taken as UTC (README: all ts are UTC); unparseable → rejected |
| unknown or missing DMA | rejected (reports: an unknown `dma_id_hint` is cleared with a warning and the report kept, to be located by landmark/coordinates) |
| negative or non-numeric values | rejected with the field and value in the reason |
| `billing_batch` rows | **accepted**: valid data that shows an artifact (apparent loss goes negative). Detecting it is the temporal role's job |
| `ground_truth_tag` | split into `validation_labels` at ingest; analysis code never reads it (enforced by a test) |
| Scenario C overlays | flags only, stored in `dma_quality_overlay`; last known metric values and their original timestamps are kept |
| Scenario E work-order update | merged by `wo_id`; unchanged fields (owner) preserved; field diff written to `work_order_history` |

## 3. Generated baseline history (Phase 2)

**Why.** 1–4 days of real history is too short for a baseline (median, spread, drift). The problem
statement (section 12) asks teams to extend it and label generated rows.

**What.** `settings.history_days` = **35 days** of daily rows per DMA, ending the day before that DMA's
earliest real row. 8 DMAs × 35 = 280 rows. Generator: `api/app/history/generator.py` (`history-1.1.0`).

**How.**
- **Anchor:** each DMA's earliest real row whose flags are exactly `ok`. In this pack that row precedes
  any anomaly (e.g. DHN-003's billing row on 11-30 is skipped). Ground-truth tags are not used.
- **Level:** the anchor's consumption, loss (`inflow − consumption`) and night flow are the typical level.
- **Weekly pattern:** a small day-of-week factor on consumption (Fri −3 %, Sat −1.5 %, Thu/Sun +1 %;
  Bangladesh weekend). No de-seasonalising of the anchor: the real rows show no weekly pattern, and
  doing so created a ~4 % step at the generated/real boundary (found and fixed during Phase 2).
- **No intraday pattern:** metrics are daily, so the plan's "daily seasonality" does not apply.
- **Noise:** Gaussian, relative: consumption σ 1.5 %, loss σ 6 %, night flow σ 2 %.
- **Physics kept:** `inflow = consumption + loss` with loss ≥ 0 (normal days never look like a billing
  artifact); night flow < inflow / 24 (README invariant).
- **Reproducible:** seeded by `settings.history_seed` (2026) + `dma_id`; same output on every run.

**Labelling.** Generated rows have `origin = 'generated'` (real rows: `original`; scenario rows:
`scenario_A`…`scenario_E`; uploads: `upload`). The generator never overwrites real rows
(`ON CONFLICT DO NOTHING`), runs are logged in `ingest_runs` (`source = history_generator`), and
`GET /api/history/summary` reports real vs generated rows per DMA so the UI can shade generated history.

**Commands.** `make seed` / `make reset` load the baseline and generate history; `make history`
fills any missing history; `--no-history` skips it.

## 4. Validation-only injected dataset (Phase 2, used in Phase 3)

A **separate copy**, never loaded into the live tables or shown to operators:
`api/app/history/validation_set.py`, exported with `make export-validation` to `generated/validation/`
(`validation_metrics.csv`, `validation_reports.csv`, `manifest.json`).

12 synthetic DMAs (`DMA-VAL-001`…`012`, so they cannot be mistaken for real ones), each with 35 normal
days plus 14 evaluation days in which one pattern may be injected:

| Pattern | DMAs | Injection | Label |
|---|---|---|---|
| leak onset | 3 | night flow ramps +15–30 % over 3–5 days; inflow rises with it; consumption flat; plus a 3–5 report cluster | `physical_leak_onset` |
| billing artifact | 2 | one day consumption +25–40 %, inflow flat, flag `billing_batch` | `billing_batch_artifact` |
| demand surge | 2 | 2–3 days consumption and inflow +6–10 % together, night flow flat | `heat_demand_surge` |
| stale data | 2 | 1–2 days repeat the last good values, flag `stale` | `stale_data` |
| report flood | 1 | metrics flat; 15 identical social-media reports, half pre-marked as duplicates | `report_flood_no_loss` |
| control | 2 | nothing | `ok` |

## 5. Assumptions and limitations

- Generated history is *normal by construction*: it gives a baseline, not evidence. Any alert is driven
  by real or scenario rows compared against it.
- Noise levels are assumptions, not fitted from real utility data; detection thresholds tuned on this
  baseline may need retuning on real data.
- Five DMAs have one real row, so their level comes from a single day.
- Validation-set results measure the roles on *our own* injected patterns: useful for catching
  regressions, not proof of real-world accuracy.
