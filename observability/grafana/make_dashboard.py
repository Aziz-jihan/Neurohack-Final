# Generates dashboards/neurahack.json: python3 observability/grafana/make_dashboard.py observability/grafana/dashboards/neurahack.json
import json, sys
INK, RED, OCHRE, GOOD, MIST = "#0E3A5B", "#C0362C", "#B7791F", "#2F7D5B", "#5E9DBF"
DS = {"type": "prometheus", "uid": "prometheus"}
panels, pid = [], [0]

def nid():
    pid[0] += 1
    return pid[0]

def row(title, y):
    panels.append({"type": "row", "title": title, "id": nid(), "collapsed": False,
                   "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}, "panels": []})

def target(expr, legend="", ref="A", fmt=None, instant=False):
    t = {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": ref}
    if fmt: t["format"] = fmt
    if instant: t["instant"] = True; t["range"] = False
    return t

def stat(title, desc, expr, x, y, w=4, h=4, mappings=None, steps=None, unit=None, legend="", decimals=None):
    d = {"color": {"mode": "thresholds"},
         "thresholds": {"mode": "absolute", "steps": steps or [{"color": INK, "value": None}]}}
    if mappings: d["mappings"] = mappings
    if unit: d["unit"] = unit
    if decimals is not None: d["decimals"] = decimals
    panels.append({"type": "stat", "title": title, "description": desc, "id": nid(), "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": [target(expr, legend)],
                   "fieldConfig": {"defaults": d, "overrides": []},
                   "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                               "colorMode": "background", "graphMode": "none", "textMode": "value_and_name"
                               if legend else "value", "justifyMode": "center", "orientation": "horizontal"}})

def ts(title, desc, targets, x, y, w=12, h=8, unit=None, stack=False, overrides=None):
    d = {"color": {"mode": "palette-classic"}, "custom": {"lineWidth": 2, "fillOpacity": 10 if not stack else 60,
         "stacking": {"mode": "normal" if stack else "none"}, "showPoints": "never"}}
    if unit: d["unit"] = unit
    panels.append({"type": "timeseries", "title": title, "description": desc, "id": nid(), "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": targets,
                   "fieldConfig": {"defaults": d, "overrides": overrides or []},
                   "options": {"legend": {"displayMode": "table", "placement": "right", "calcs": ["lastNotNull"]},
                               "tooltip": {"mode": "multi"}}})

def bars(title, desc, expr, legend, x, y, w=8, h=8, unit=None, steps=None, maxv=None):
    d = {"color": {"mode": "thresholds"}, "thresholds": {"mode": "absolute",
         "steps": steps or [{"color": INK, "value": None}]}, "min": 0}
    if unit: d["unit"] = unit
    if maxv is not None: d["max"] = maxv
    panels.append({"type": "bargauge", "title": title, "description": desc, "id": nid(), "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y},
                   "targets": [target(expr, legend, instant=True)],
                   "fieldConfig": {"defaults": d, "overrides": []},
                   "options": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True,
                               "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                               "valueMode": "color", "namePlacement": "left", "sizing": "auto"}})

UPDOWN = [{"type": "value", "options": {"0": {"text": "down", "color": RED}, "1": {"text": "up", "color": GOOD}}}]
y = 0
row("Is the picture the operator sees current?", y); y += 1
stat("Database", "Read-only while 0: the API serves the last saved picture and refuses case changes.",
     'dependency_up{dependency="db"}', 0, y, mappings=UPDOWN, steps=[{"color": RED, "value": None}, {"color": GOOD, "value": 1}])
stat("Redis", "Cache. While down the API reads Postgres; the operator sees no difference.",
     'dependency_up{dependency="redis"}', 4, y, mappings=UPDOWN, steps=[{"color": OCHRE, "value": None}, {"color": GOOD, "value": 1}])
stat("Ranking", "model = ranker service; backup = same formula computed in the API, every area needs review.",
     "ranker_mode", 8, y, mappings=[{"type": "value", "options": {"0": {"text": "backup", "color": OCHRE},
     "1": {"text": "model", "color": GOOD}}}], steps=[{"color": OCHRE, "value": None}, {"color": GOOD, "value": 1}])
stat("Areas with delayed feeds", "Stale or offline sensors: rank frozen, confidence capped.",
     "queue_degraded_dmas", 12, y, steps=[{"color": GOOD, "value": None}, {"color": OCHRE, "value": 1}])
stat("Areas needing review", "A person must review these before any crew goes out.",
     "queue_review_required", 16, y, steps=[{"color": INK, "value": None}])
stat("Data clock", "Newest data time in the queue (the demo data is from 1 Dec 2025).",
     "queue_data_as_of_timestamp_seconds * 1000", 20, y, unit="dateTimeAsIso", steps=[{"color": INK, "value": None}])
y += 4
row("Areas (newest queue snapshot)", y); y += 1
bars("Priority", "Same numbers as the queue.", "sort_desc(dma_priority)", "{{dma_id}}", 0, y, maxv=1,
     steps=[{"color": MIST, "value": None}, {"color": RED, "value": 0.5}])
bars("Confidence", "Below 0.6 a person must review first (confidence_review_threshold), shown dashed in the UI.", "dma_confidence", "{{dma_id}}", 8, y, maxv=1,
     steps=[{"color": OCHRE, "value": None}, {"color": INK, "value": 0.6}])
bars("Input delay", "Data clock minus the area's last live input. 0 = live.", "dma_data_freshness_seconds",
     "{{dma_id}}", 16, y, unit="s", steps=[{"color": GOOD, "value": None}, {"color": OCHRE, "value": 1}])
y += 8
row("API traffic", y); y += 1
ts("Requests per second by route", "Route templates, so /api/dma/{dma_id} is one line.",
   [target('sum by (route) (rate(http_requests_total[1m]))', "{{route}}")], 0, y, unit="reqps")
ts("Latency p50 / p95 / p99, all routes", "From http_request_seconds.",
   [target('histogram_quantile(0.5, sum by (le) (rate(http_request_seconds_bucket[1m])))', "p50", "A"),
    target('histogram_quantile(0.95, sum by (le) (rate(http_request_seconds_bucket[1m])))', "p95", "B"),
    target('histogram_quantile(0.99, sum by (le) (rate(http_request_seconds_bucket[1m])))', "p99", "C")],
   12, y, unit="s")
y += 8
ts("p95 latency by route", "", [target('histogram_quantile(0.95, sum by (le, route) (rate(http_request_seconds_bucket[1m])))', "{{route}}")],
   0, y, unit="s")
ts("Responses by status", "503 = planned (database down, read-only); 5xx other than 503 is a bug.",
   [target('sum by (status) (rate(http_requests_total[1m]))', "{{status}}")], 12, y, unit="reqps", stack=True,
   overrides=[{"matcher": {"id": "byName", "options": "503"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": OCHRE}}]},
              {"matcher": {"id": "byName", "options": "500"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": RED}}]}])
y += 8
row("Pipeline", y); y += 1
bars("Ingest rows since the API started", "Rejected rows are logged with a reason (make rejections).",
     'sort_desc(sum by (source, result) (ingest_rows_total) > 0)', "{{source}} {{result}}", 0, y,
     steps=[{"color": INK, "value": None}])
ts("Role run time p95", "", [target('histogram_quantile(0.95, sum by (le, role) (rate(role_run_seconds_bucket[5m])))', "{{role}}")],
   8, y, w=8, unit="s")
ts("Ranker calls by result", "timeout / error mean the backup formula ranked the queue.",
   [target('sum by (result) (increase(ranker_requests_total[5m]))', "{{result}}")], 16, y, w=8)
y += 8
ts("Fusion decisions by pattern", "", [target('sum by (pattern) (increase(fusion_decisions_total[5m]))', "{{pattern}}")], 0, y, w=8)
ts("Case transitions", "Every one by a named person, audited.",
   [target('sum by (action) (increase(case_transitions_total[5m]))', "{{action}}")], 8, y, w=8)
ts("Dependency outages", "Failed attempts in the current outage; 0 when up. Retries back off 1, 2, 4, 8, then every 10 s.",
   [target('dependency_failures', "{{dependency}}")], 16, y, w=8)

dash = {"uid": "neurahack-ops", "title": "NeuraHack: platform health", "tags": ["neurahack"], "timezone": "browser",
        "refresh": "5s", "time": {"from": "now-15m", "to": "now"}, "schemaVersion": 39, "version": 1,
        "editable": False, "graphTooltip": 1, "panels": panels,
        "annotations": {"list": []}, "templating": {"list": []},
        "description": "Phase 11. Top row: can the operator trust what they see right now?"}
json.dump(dash, open(sys.argv[1], "w"), indent=2)
print(len(panels), "panels")
