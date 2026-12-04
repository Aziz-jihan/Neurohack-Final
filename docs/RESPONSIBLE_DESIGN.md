# Responsible design

This platform helps a control room decide **where to look first**. It does not decide what happens to a pipe,
a customer or a crew. Each rule below is built into the code and checked by a test where one can be.

## What the system must not do

| It must not | How that is enforced | Checked by |
|---|---|---|
| Accuse anyone of theft or illegal connections | Soft wording only: "suspected", "unusual pattern", "needs verification". Billing gaps are a *metering or billing artifact suspected* (scenario A), sent to data review, not to a crew | `test_fusion.py::test_safe_wording_everywhere` scans every headline, caveat, conflict and alternative in all scenarios |
| Change a bill, a connection or a customer's service | There is no endpoint that does. The system reads billing data; it writes nothing back | API contract ([API_CONTRACT](API_CONTRACT.md)) |
| Open or close a valve, or control any equipment | No control interface exists. The output is a queue and suggestions | by design |
| Send a crew on its own | `auto_dispatch` is always `false`; every crew suggestion carries `needs_human_confirmation: true`. A crew is committed only when a named person assigns it through a case | `test_fusion.py::test_f8_low_confidence_requires_review_and_never_auto_dispatches` |
| Show high confidence on stale or missing data | Confidence includes freshness and coverage, and is capped (0.50 on stale pressure, 0.60–0.65 on conflicts). Stale areas keep their last live rank. Every last value shows its own timestamp | `test_fusion.py`, `test_scenarios.py::test_scenario_c_stale_pressure` |
| Let a viral post outrank a real leak | Near-duplicate reports are grouped: scenario B shows 10 raw reports as 6 distinct, confidence 0.27, next step "verify on site first" | `test_scenarios.py::test_scenario_b_report_flood` |
| Close a case because the data says so | A closed work order is recorded (`wo_update` by `system:work_order_sync`), but the case stays open for a person to resolve | `test_scenarios.py::test_scenario_e_case_closure` |

## A person decides, and it is recorded

- Every item below the 0.60 confidence threshold, degraded by stale feeds, ranked by the backup formula, or
  missing an analysis role is marked **review required**.
- Every case change is made by a named actor with a role and written to the append-only `case_audit` table:
  who, when, from which state to which, the note, and the data clock at that moment. The audit can be exported
  as CSV (`GET /api/cases/audit.csv`).
- Closing a case as a false alarm needs a written reason.
- Each item shows what it is based on (the evidence from each role), what argues against it (conflicts), and
  what else it could be (alternatives), so the person can disagree with it.

## Personal data

- Citizen report text has phone numbers and e-mail addresses masked at ingest, before it is stored, logged,
  kept as a rejection or returned by the API (Bangla digits included). `test_ingest.py::test_redaction_masks_phone_in_free_text_only`,
  `test_api.py::test_detail_report_clusters_and_pii_redaction`.
- The system works per area (DMA), not per household or customer.
- Logs carry no report text beyond the masked form ([OBSERVABILITY](OBSERVABILITY.md)).

## Honest data

- **Ground truth stays apart.** The `ground_truth_tag` in the data is split off at ingest into
  `validation_labels`. Only the three validation modules may read it; a test scans the code and fails if
  anything else does (`test_ingest.py::test_production_code_never_reads_ground_truth`). Scores in
  [VALIDATION](VALIDATION.md) are therefore not inflated by the answers.
- **Generated data is labelled.** The provided baselines are short, so history is extended by a generator;
  every generated row carries the origin `generated` and is described in [DATA_NOTE](DATA_NOTE.md).
- **Numbers in text come from evidence.** Headlines and caveats only quote values the roles measured. A sentence
  whose fields are missing is left out, never filled with a guess.

## Access

- The UI and every explanation are available in **Bangla** and English, switched with one button and remembered;
  the crew lead's phone view is built for Bangla. Citizen reports in Bangla, English or a mix are all understood.
- Banners say plainly what is missing ("Feeds delayed in 2 areas", "Database unreachable: read-only",
  "Backup ranking") instead of hiding it.
- Colour is never the only signal: confidence also has a solid or dashed line and the words "needs review".

## Limitations

- The analysis is tuned on one city's sample data, eight areas, and a generated history. Thresholds in
  `api/app/config.py` would need re-tuning on real data before any operational use.
- Validation uses an injected dataset, not confirmed field outcomes ([VALIDATION](VALIDATION.md)).
- There is no login: actors and roles are typed in, which is enough for a demo audit trail but not for real
  accountability.
- The category classifier for reports is small and can misread unusual phrasing; reports are evidence, not proof.
- A suggestion that is never acted on is not tracked. Whether the queue helps depends on how people use it.
