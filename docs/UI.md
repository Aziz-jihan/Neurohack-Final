# Operator UI (Phase 8)

**WASA control** is the operator screen, designed for a projector at 1920×1080. Its look is a cyanotype blueprint:
Prussian blue on white, with one red for "act on this now".
The design rounds and the comments on them are on the Claude Design canvas "NRW Control Room — Cyanotype concept".
This first build is meant to be polished and changed later.

## Stack

| Part | Choice | Why |
|---|---|---|
| Framework | React 19 + Vite 6 | Already in the Phase 0 shell. Fast dev server with `/api` proxied to :8000 |
| Styling | Tailwind CSS v4 (`@tailwindcss/vite`) | All design tokens sit in one `@theme` block in `ui/src/index.css`, so a restyle means editing that one block |
| Map | Leaflet 1.9 + react-leaflet 5, OpenStreetMap tiles | No API key. Tiles are inverted and tinted Prussian in CSS. Offline, a grid background still shows and every mark is drawn from the data's own coordinates |
| Font | Anek Bangla (bundled with `@fontsource-variable`) | One family for Latin and Bangla, with weight and width axes. Works offline |
| Charts | Hand-written SVG | One chart (night flow), so no chart library |

There is no router or state library. Routes are hash routes (`#/`, `#/dma/<id>`). Data comes from `usePoll`
in `lib/api.js`, which polls the queue every 10 s and the evidence every 15 s, and keeps the last good data when
the server can't be reached.

## Files

```
ui/src/
  index.css            design tokens (@theme), map tint, hatch utilities
  App.jsx              header, banners, routing, role + language (saved in localStorage)
  lib/api.js           fetch client (one error format), usePoll
  lib/i18n.jsx         every EN / বাংলা string, Bangla digits, Dhaka time, DMA names in Bangla,
                       plainHeadline() (turns the API headline into plain EN or BN)
  lib/queue.js         isActionable, key counts, crew load, which actions each role may take
  lib/evidence.js      one plain sentence per signal, built only from evidence fields
  components/          Header, Banners, LeadCard, QueueTable, MapSheet, SideTables (Key, Crews),
                       NightFlowChart, CasePanel (timeline + actions), Marks (the drafting marks)
  views/               QueueView (coordinator), EvidenceView, CrewView (phone), AnalystView (status + demo controls)
```

## The visual language

| Mark | Meaning | Where |
|---|---|---|
| Red outline / red edge / red ring | Act on this now (next step is not "keep watching") | lead card, rows, map |
| Solid line | Confident, live data | confidence, status line |
| Dashed ochre | A person must review first | confidence, crew column, fallback banner |
| Hatched | Feed delayed, rank frozen | status line, frozen stamp, key |
| Hollow dot | Nothing unusual | map, key |

Banners, top to bottom: **Database unreachable: read-only** (red edge, `queue.read_only`, Phase 10: last saved
picture, case changes paused, "Read-only" in the header), **Feeds delayed** (hatched), **Ranking service not
answering** (dashed ochre). Strings `b_read_only*`, `readOnly`, `b_retry_auto` in `lib/i18n.jsx`.

## Views

- **Coordinator:** the ranked queue. The lead card shows why the item ranks first, its confidence, next step,
  case and crew. Below it is the rest of the queue (quiet areas collapse into one line), and beside it the map,
  the key with live counts, and the crews.
- **Evidence** (`#/dma/<id>`): "In plain words" (Phase 9 `/explain` sentences in the current language; hover a
  sentence to see the evidence fields it came from), night flow against the usual range (rebuilt history is dashed), the four signals
  in plain words, citizen reports in their own language, the case timeline, and the actions this role may take.
  "Close as false alarm" asks for a reason.
- **Crew lead:** a phone-width list of the crew's confirmed jobs with Acknowledge / Start work / Mark resolved /
  Escalate, plus suggested jobs marked "wait for the coordinator".
- **Analyst:** feeds, roles and versions, the full queue, and demo controls (replay A–E, reset).

## Running

```bash
make up                 # UI at http://localhost:8080 (nginx, /api proxied)
cd ui && npm run dev    # dev server at http://localhost:5173, proxied to the API on :8000
```

## Not done yet / to polish

- The map shows no critical sites or report clusters yet (the data is in `/api/map` and `/api/dma/{id}`).
- Audit notes and report categories come from the API in English. Phase 9 adds Bangla explanation templates.
- The optional ingest upload panel is not built.
- The DMA names in Bangla are hand-written in `lib/i18n.jsx` and should be checked by a native reader.

## Scenes deck and screenshots

`docs/WASA-control-scenes.pptx` walks through every interface scene (16 slides with speaker notes): the baseline,
Bangla, the crew phone view, the analyst view, Scenarios B, C and E, and the ranking service down. The raw
1920×1080 (and 390×844 phone) screenshots are in `docs/screenshots/`. They were taken with headless Chromium
against the running app. `?role=coordinator|crew|analyst&lang=en|bn` in the URL picks the view.
