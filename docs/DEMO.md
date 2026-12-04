# Demo runbook (about 7 minutes)

What to set up, what to click, what to say, and what to do if something breaks.

## Who does what

| Role | Person | Job |
|---|---|---|
| Presenter | _to fill_ | Talks; owns the time |
| Driver | _to fill_ | Clicks the UI and runs the `make` commands; keeps the terminal hidden unless needed |
| Q&A lead | _to fill_ | Takes questions; hands technical ones to the right person |

## Before the demo (30 minutes ahead)

```bash
make up            # all 7 containers
make seed          # first run on a new machine: loads the data and opens the demo case
make demo-check    # walks the demo path, B and C twice each; must end "READY for the demo"
```

`make demo-check` ends on the baseline, so nothing else needs resetting. It takes about 5 seconds and prints one line per step (42 in all).

Then open these tabs, in this order, and leave them open:

1. http://localhost:8080 (coordinator view, English)
2. http://localhost:8080/?role=crew&lang=bn (crew lead, Bangla)
3. http://localhost:3000 (Grafana)
4. [docs/LOADTEST.md](LOADTEST.md) (results table)
5. The architecture diagram, [docs/diagrams/architecture.png](diagrams/architecture.png)

Have a terminal ready in the repo folder, font large enough to read from the back of the room.
Turn off notifications. Keep the backup screenshots ([below](#if-something-breaks)) one click away.

## The script

| Time | Step | Driver does | Presenter says (the point, not a script) |
|---|---|---|---|
| 0:00 | **Context** (30 s) | Coordinator view on screen | Night shift in a Dhaka control room: eight areas, one free crew. Which leak first, and why? |
| 0:30 | **Architecture** (45 s) | Show the diagram | Four roles look at the same areas separately: night flow, pressure, citizen reports, impact. Fusion combines them and says how sure it is. A person decides; nothing is dispatched alone. |
| 1:15 | **Baseline** (45 s) | Coordinator view; open GUL-014 (Mohammadpur Beribadh) | Two suspected leaks on top, drifting since 29 Nov. Each factor is visible, confidence has its own line, evidence comes from every role. The crew is only *suggested*. |
| 2:00 | **Scenario B** (75 s) | Analyst view → Replay B; back to coordinator; open DHN-003 | A burst of social media posts about Dhanmondi: 10 reports, but 6 distinct complaints. The system says "verify on site first", low confidence, and does not let it jump above the real leaks. |
| 3:15 | **Scenario C** (75 s) | Analyst view → Reset, then Replay C; coordinator | Two pressure sensors go silent. Banner: feeds delayed in 2 areas. Those areas keep their last live rank, confidence is capped, each last value shows its own time. It doesn't pretend to know. |
| 4:30 | **Case flow** (60 s) | Reset; crew lead tab (Bangla) → **কাজ শুরু করুন** (Start work) on GUL-014; back to coordinator → open GUL-014 → case timeline | The coordinator confirmed the crew, the crew lead acknowledged and now starts work: each step has a named person, a time and a note. Closing as a false alarm needs a reason. The audit exports as CSV. |
| 5:30 | **Resilience** (45 s) | Terminal: `make ranker-down`; show the banner; `make ranker-up` | The ranking service is down: the same formula runs inside the API, the header says "Backup ranking", and every item needs review. It comes back by itself. |
| 6:15 | **Operations** (30 s) | Grafana tab; then the load-test table | Health of every part at a glance. Load test: 0 errors at 50 users, p95 9 ms; 200 users still 0 errors. |
| 6:45 | **Close** (15 s) | Coordinator view | What people still decide: every crew, every closure. Limits: one city's sample data, no login yet. |

**The judges pick B or C.** If they pick one, give it the extra time: open the evidence view, switch to Bangla
(বাংলা in the header) and show the plain explanation. If time is short, drop the Operations step first, then
Resilience.

Reset between scenarios with the analyst view's **Reset to baseline** (or `make reset`); a replay is applied on
top of whatever is loaded.

## If something breaks

| Problem | Do this |
|---|---|
| The UI does not load | `make ps`; if a container is down, `make up`. Still broken: switch to the backup screenshots |
| A scenario looks wrong | Analyst view → Reset to baseline, then replay again (replays are idempotent) |
| The ranker fails to come back | `make ranker-up`; the queue shows backup ranking until it does, which is itself the point |
| The database stops for real | Keep going: the UI turns read-only and keeps showing the last picture. Say so; it is the resilience demo |
| Grafana is empty | Its first panels need a minute of scrapes after `make up`; show http://localhost:9090/alerts instead |
| The machine fails | Open the codespace ([CODESPACES](CODESPACES.md)) from any laptop, or use the backup screenshots in [screenshots/](screenshots/), in demo order below; the scenes deck [WASA-control-scenes.pptx](WASA-control-scenes.pptx) |

Backup screenshots of the current UI, in demo order, in [screenshots/demo/](screenshots/demo/)
(retaken in Phase 15 against this version):

| Step | Screenshot |
|---|---|
| Baseline | [01-baseline](screenshots/demo/01-baseline.png), [02-evidence-gul](screenshots/demo/02-evidence-gul.png), [03-evidence-gul-bn](screenshots/demo/03-evidence-gul-bn.png) |
| Crew lead (Bangla) | [04-crew-bn](screenshots/demo/04-crew-bn.png) |
| Scenario B | [05-scenario-b](screenshots/demo/05-scenario-b.png), [06-evidence-dhn-b](screenshots/demo/06-evidence-dhn-b.png) |
| Scenario C | [07-scenario-c](screenshots/demo/07-scenario-c.png), [08-evidence-mdp-c](screenshots/demo/08-evidence-mdp-c.png) |
| Analyst view | [09-analyst](screenshots/demo/09-analyst.png) |
| Backup ranking | [12-fallback](screenshots/12-fallback.png) |
| Database down | [14-db-down-read-only](screenshots/14-db-down-read-only.png) |
| Grafana | [16-grafana](screenshots/16-grafana.png), [19-grafana-loadtest](screenshots/19-grafana-loadtest.png) |

There is no screen recording yet: record one on the demo machine after a rehearsal (see below).

## Checked in Phase 15

- **Fresh clone** (`git clone` → `make up` → `make seed` → `make test` → `make demo-check`), separate Compose
  project, new database: clean build without cache 66 s (base images already pulled; a machine without them
  also downloads Postgres, Redis, Prometheus and Grafana), start 11 s, seed 2 s, 159 API + 4 ranker tests
  pass, demo check 42/42.
- **Found and fixed:** on a new machine `make seed` loaded the data but opened no case, so the case step of
  the demo had nothing to show until someone ran `make reset`. The first seed now opens the demo case;
  re-seeding never adds another.
- **B and C twice each** from a reset: identical results each time, and reset returns the exact baseline.

Still for the team: rehearse aloud with a timer, fill in the roles above, record the backup video.

## Likely questions

| Question | Short answer | More in |
|---|---|---|
| Is this machine learning? | Mostly statistics and rules on purpose: CUSUM drift and an isolation forest on night flow, text similarity for reports, a small classifier for report categories. Every number can be traced to evidence. | [ARCHITECTURE](ARCHITECTURE.md) |
| How good is it? | Scored against an injected validation set the analysis never sees. | [VALIDATION](VALIDATION.md) |
| Where does the history come from? | The provided baselines are short; a seeded generator extends them, and every generated row is labelled. | [DATA_NOTE](DATA_NOTE.md) |
| What if the data is stale? | Confidence drops with age and is capped; the rank freezes at the last live data; the item needs review. | [FUSION](FUSION.md) |
| Could it wrongly accuse someone of theft? | It never says theft. Billing gaps become "metering artifact suspected" and go to data review, not to a crew. A test scans all output wording. | [RESPONSIBLE_DESIGN](RESPONSIBLE_DESIGN.md) |
| Why not dispatch automatically? | A wrong dispatch costs a crew's night. The system ranks and explains; a named person commits the crew, and it is audited. | [RESPONSIBLE_DESIGN](RESPONSIBLE_DESIGN.md) |
| What if a part fails? | Ranker down: backup formula. Redis down: served from Postgres. Database down: read-only with the last picture. Each was demonstrated. | [RESILIENCE](RESILIENCE.md) |
| Will it scale? | 0 errors up to 200 simulated users on a laptop; the next step is more API workers. | [LOADTEST](LOADTEST.md) |
| How are the weights chosen? | 0.35 loss risk, 0.25 impact, 0.15 SLA urgency, 0.25 report signal; documented, in one config file, and the same in the backup. | [RANKING](RANKING.md) |
| Why Bangla? | Crew leads and many citizen reports use it. Reports in Bangla, English or a mix are all understood. | [UI](UI.md) |
