# Scenarios A–E

Each scenario is a set of files in `Data_Pack/scenarios/` replayed on top of the baseline:
`make reset` then `make replay SCENARIO=B` (or `POST /api/reset`, `POST /api/replay/B`, or the analyst view's
buttons). Every replay is checked end to end, through the real API, by `api/tests/test_scenarios.py`.

| | What happens | What the system shows | Checked by |
|---|---|---|---|
| **Baseline** | Evening of 1 Dec 2025, data at 16:14Z | GUL-014 #1 and MDP-007 #2, both suspected physical loss drifting since 29 Nov; the rest "nothing unusual"; demo case CASE-0001 on GUL-014 | `test_baseline` |
| **A** billing spike | A billing batch lifts JTR-002's billed consumption (+38 %) while inflow stays flat (+1 %) | JTR-002 `metering_artifact_suspected`, confidence lowered (0.575 → 0.553), next step **data review**, review required, no crew | `test_scenario_a_billing_artifact` |
| **B** report flood | 10 citizen reports about DHN-003 in 18 minutes, mostly social media reposts; meters and pressure normal | DHN-003 `report_driven`: **10 raw, 6 distinct**, 4 marked duplicates; **verify on site first**; confidence 0.27 (low), review required; stays below the two real leaks | `test_scenario_b_report_flood` |
| **C** stale pressure | GUL-014's sensor goes stale (last live 14:32Z), MDP-007's goes offline (10:05Z), DHN-003 stays live | "Feeds delayed in 2 areas" banner; both areas degraded, **rank frozen**, confidence **capped** (0.34, 0.14), review required; last values shown with their **original timestamps**; DHN-003 unaffected | `test_scenario_c_stale_pressure` |
| **B + C** | Both on the same baseline | Both effects at once; same result in either order | `test_scenarios_b_and_c_together_in_either_order` |
| **D** combined stress | Heat: demand up on MDP-007 while its leak keeps growing | `night_flow_uplift+demand_surge`: **two causes told together** ("demand is up at the same time … night flow is the better leak signal"), the demand-only alternative shown, next step acoustic survey | `test_scenario_d_multi_cause` |
| **E** case closure | WO-8831 on GUL-014 closed as `leak_repaired`; metrics return to normal | WO merged by id, **owner `crew_lead_night` kept**, history recorded; CASE-0001 gets a `wo_update` audit entry by `system:work_order_sync` but **stays open for a person to resolve**; GUL-014 drops from #1 (0.72) to #2 (0.32) | `test_scenario_e_case_closure` |
| **Reset** | `POST /api/reset` after any mix of replays | The exact baseline queue and only the demo case | `test_reset_restores_baseline` |
| **Twice** | The same replay run twice | The same queue (ingest is idempotent) | `test_replay_is_idempotent` |

Every replay is accepted with 0 rejected rows.

## Found and fixed while verifying (Phase 13)

- **D lost its second cause on screen.** The fused headline said "demand also up", but the UI's headline
  translation dropped it, and the plain explanation had no sentence for it. Added the `demand_surge` sentence to
  `/explain` (English and Bangla) and kept the clause in both headline languages.
- **A and E headlines stayed English in Bangla mode** (billing artifact, pressure stress). Added both to
  `plainHeadline` in `ui/src/lib/i18n.jsx`.
- **Browsers could keep an old UI after a rebuild.** nginx sent no `Cache-Control`, so `index.html` was cached
  by guesswork. Now `index.html` is `no-cache` and the hashed `/assets/` files are cached for a year.
