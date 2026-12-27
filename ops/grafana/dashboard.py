#!/usr/bin/env python3
"""Writes the Binary Star Grafana dashboard: python3 ops/grafana/dashboard.py
Output: ops/grafana/provisioning/dashboards/binarystar.json (Grafana loads it at startup)."""
import json
import re
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from hub.cost import WALL_IDLE, WALL_PER_WATT          # noqa: E402  chip watts -> watts at the wall

OUT = pathlib.Path(__file__).parent / "provisioning/dashboards/binarystar.json"
DS = {"type": "prometheus", "uid": "${ds}"}
GiB = 2**30
_id = iter(range(1, 1000))


def box(q):  # add a "box" label (castor / pollux) taken from the scrape address
    return f'label_replace({q}, "box", "$1", "instance", "([a-z]+):.*")'


def B(q):  # limit every metric in q to this repeated row's box
    sel = 'instance=~"$box:.*"'
    def one(m):
        name, brace = m.group(1), m.group(2)
        return f"{name}{{{sel}," if brace else f"{name}{{{sel}}}"
    return re.sub(r"\b((?:bstar|llamaswap|node)_[a-z_]+|up)\b(\{)?(?!\()", one, q)


def target(expr, legend="", instant=False, table=False, ref=None):
    t = {"refId": ref or "A", "expr": expr, "legendFormat": legend}
    if instant:
        t["instant"] = True
        t["range"] = False
    if table:
        t["format"] = "table"
    return t


def targets(*pairs, **kw):
    return [target(e, l, ref=chr(65 + i), **kw) for i, (e, l) in enumerate(pairs)]


def thresholds(*steps):  # ("green", None), ("orange", 70), ...
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}


def panel(kind, title, pos, tg, unit=None, desc="", **extra):
    p = {"id": next(_id), "type": kind, "title": title, "description": desc, "datasource": DS,
         "gridPos": dict(zip("xywh", pos)), "targets": tg,
         "fieldConfig": {"defaults": {}, "overrides": []}, "options": {}}
    if unit:
        p["fieldConfig"]["defaults"]["unit"] = unit
    for k, v in extra.items():
        if k == "defaults":
            p["fieldConfig"]["defaults"].update(v)
        elif k == "overrides":
            p["fieldConfig"]["overrides"] = v
        else:
            p[k] = v
    return p


def ts(title, pos, tg, unit, desc="", fill=12, stack=False, legend=None, **extra):
    d = {"custom": {"lineWidth": 2, "fillOpacity": fill, "gradientMode": "opacity", "showPoints": "never",
                    "stacking": {"mode": "normal" if stack else "none"}}}
    d.update(extra.pop("defaults", {}))
    return panel("timeseries", title, pos, tg, unit, desc, defaults=d,
                 options={"legend": legend or {"displayMode": "list", "placement": "bottom"},
                          "tooltip": {"mode": "multi", "sort": "desc"}}, **extra)


def stat(title, pos, tg, unit=None, desc="", graph="none", color="value", text="auto", **extra):
    o = {"reduceOptions": {"calcs": ["lastNotNull"], "values": False}, "colorMode": color,
         "graphMode": graph, "textMode": text, "justifyMode": "center", "wideLayout": True}
    o.update(extra.pop("options", {}))
    return panel("stat", title, pos, tg, unit, desc, options=o, **extra)


def row(title, y, repeat=None):
    r = {"id": next(_id), "type": "row", "title": title, "collapsed": False, "panels": [],
         "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}}
    if repeat:
        r["repeat"] = repeat
    return r


def ovr(name, **props):  # field override by display name
    return {"matcher": {"id": "byName", "options": name},
            "properties": [{"id": k.replace("__", "."), "value": v} for k, v in props.items()]}


# Brand colours from the logo (assets/logo/): Castor is the blue ring, Pollux the amber disc.
CASTOR, POLLUX, CASTOR_DEEP = "#8CCBFF", "#F5A742", "#2B7BD0"


def by_box(fmt="/^{}/"):  # colour each series by its box; without the slashes Grafana wants the whole name to match
    return [{"matcher": {"id": "byRegexp", "options": fmt.format(b)},
             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]}
            for b, c in (("castor", CASTOR), ("pollux", POLLUX))]



# Models come and go. A panel that adds up a time range counts only the models a box still offers (in
# llama-swap's list in the last two days, so a stopped model server doesn't empty it); a graph draws only
# the lines that have something to show. So a model that was only tried leaves the page by itself.
OFFERED = " and on (instance, model) last_over_time(bstar_model_loaded[2d])"
BY_NAME = {"color": {"mode": "palette-classic-by-name"}}     # a model keeps its colour in every panel
# The figures beside each line's name: a long legend scrolls in its own column instead of eating the graph
SIDE = {"displayMode": "table", "placement": "bottom", "calcs": ["max"], "sortBy": "Max", "sortDesc": True}
WATTS = 'node_hwmon_power_average_watt{chip=~"0000:00:08_1.*"}'


P = []
y = 0

# ---------------------------------------------------------------- header: the logo
# The image is baked into Grafana by ops/grafana/Dockerfile.
P.append({"id": next(_id), "type": "text", "title": "", "transparent": True,
          "gridPos": {"x": 0, "y": y, "w": 24, "h": 3},
          "options": {"mode": "html",
                      "content": '<img src="/public/img/binarystar-lockup.svg" alt="Binary Star" height="64">'}})
y += 3

# ---------------------------------------------------------------- one row per box
P.append(row("$box", y, repeat="box")); y += 1
# The box's own mark (assets/logo/<box>-on-dark.svg, baked into Grafana by ops/grafana/Dockerfile)
P.append({"id": next(_id), "type": "text", "title": "", "transparent": True, "gridPos": {"x": 0, "y": y, "w": 2, "h": 5},
          "options": {"mode": "html", "content": '<img src="/public/img/node-$box.svg" alt="$box" width="80" height="80">'}})
P.append(stat("Status", (2, y, 3, 5),
              [target(B('max(up{job="node"})') + " * (1 + " + B('max(up{job="llama-swap"})') + ")", instant=True)],
              desc="Up when the box and its model server answer. No models: the box is up and its model server is stopped "
                   "(cluster mode, or a test that needs the whole GPU).", color="background",
              defaults={"mappings": [{"type": "value", "options": {"0": {"text": "DOWN", "color": "red"},
                                                                   "1": {"text": "NO MODELS", "color": "orange"},
                                                                   "2": {"text": "UP", "color": "green"}}}],
                        "noValue": "DOWN", "thresholds": thresholds(("red", None), ("orange", 1), ("green", 2))}))
P.append(stat("Loaded now", (5, y, 6, 5),
              targets((B("bstar_model_loaded") + " == 1", "{{name}}"),
                      (B("bstar_cluster_serving") + " == 1", "Cluster mode: one model on both boxes"),
                      (B("bstar_llamaswap_up") + " == 0", "Model server stopped"),
                      (f'sum({B("bstar_model_loaded")}) == 0', "Nothing loaded"), instant=True),
              desc="Models llama-swap has in memory. It loads one on the first request and unloads it when idle.",
              color="background", text="name", options={"orientation": "horizontal"},
              defaults={"noValue": "Nothing loaded", "color": {"mode": "fixed", "fixedColor": CASTOR_DEEP}}))
P.append(panel("gauge", "GPU memory", (11, y, 3, 5), [target(B('bstar_gpu_memory_used_bytes'))], "bytes",
               "Of the 114 GiB the kernel lets the GPU use (host/setup.sh, GTT_GB).",
               defaults={"min": 0, "max": 114 * GiB, "decimals": 0,
                         "thresholds": thresholds(("green", None), ("orange", 100 * GiB), ("red", 110 * GiB))},
               options={"showThresholdMarkers": True, "reduceOptions": {"calcs": ["lastNotNull"]}}))
P.append(panel("gauge", "GPU temperature", (14, y, 3, 5), [target(B('node_hwmon_temp_celsius{chip=~"0000:00:08_1.*",sensor="temp1"}'))],
               "celsius", defaults={"min": 20, "max": 100,
                                    "thresholds": thresholds(("green", None), ("orange", 75), ("red", 90))},
               options={"reduceOptions": {"calcs": ["lastNotNull"]}}))
P.append(stat("GPU power", (17, y, 3, 5), [target(B(WATTS))], "watt", graph="area",
              defaults={"color": {"mode": "fixed", "fixedColor": POLLUX}, "decimals": 0}))
P.append(stat("Writing now", (20, y, 4, 5),
              [target(f'sum({B("rate(bstar_live_tokens_written_total[10s])")})')],
              "none", "Tokens per second written over the last 10 seconds, as the engines count them "
                      "(the hub reads them every second while a model works; Prometheus collects them every 2 s).",
              graph="area", defaults={"noValue": "idle", "decimals": 1, "unit": "suffix: tok/s",
                                      "mappings": [{"type": "range", "options": {"from": 0, "to": 0.05, "result": {"text": "idle"}}}],
                                      "color": {"mode": "fixed", "fixedColor": CASTOR}}))
y += 5
# The hub's live counts (bstar_live_*, every 2 s) where it has them; before it did (and for models
# it has no count for) the engines' totals, a minute's average that moves only when a reply ends.
P.append(ts("Writing speed", (0, y, 8, 9),
            [target(f'(sum by (model) ({B("rate(bstar_live_tokens_written_total[$__rate_interval])")}) or '
                    f'sum by (model) ({B("rate(bstar_llm_tokens_predicted_total[$__rate_interval])")})) > 0', "{{model}}")],
            "none", "Tokens written per second, idle time included, so over days it shows how much was written rather than how "
                    "fast. The Models table has each model's own speed. Only models that wrote something are drawn.",
            legend=SIDE, defaults={"unit": "suffix: tok/s", "min": 0, "decimals": 0, **BY_NAME}, interval="6s"))
P.append(ts("GPU memory by model", (8, y, 8, 9),
            targets((B("bstar_model_gpu_memory_bytes") + " > 0", "{{model}}"),
                    (B("bstar_gpu_memory_other_bytes") + " > 0", "outside llama-swap: {{process}}")),
            "bytes", "What each loaded model holds, stacked. The top of the axis is the GPU's 114 GiB limit. "
                     "Outside llama-swap: cluster mode, or a test started by hand.",
            stack=True, fill=45, legend=SIDE,
            defaults={"min": 0, "max": 114 * GiB, "decimals": 0, **BY_NAME}))
P.append(panel("state-timeline", "Which model was loaded", (16, y, 8, 9),
               [target(B("bstar_model_loaded") + f' == 1 and on (model) topk(10, sum by (model) '
                       f'(sum_over_time({B("bstar_model_loaded")}[$__range] @ end())))', "{{model}}"),
                target(B("bstar_cluster_serving") + " == 1", "cluster mode", ref="B")],
               desc="The ten models loaded longest in this time range. A gap: not loaded.",
               defaults={"noValue": "Nothing was loaded", "custom": {"fillOpacity": 80, "lineWidth": 0},
                         "mappings": [{"type": "value", "options": {"1": {"text": "loaded"}}}], **BY_NAME},
               options={"showValue": "never", "rowHeight": 0.7, "mergeValues": True, "legend": {"showLegend": False}}))
y += 9

# ---------------------------------------------------------------- models
P.append(row("Models", y)); y += 1


def used(expr):  # one column of the table: a figure per box and model, for the models still offered
    return box(f"({expr}){OFFERED}")


def grown(name):
    return f"sum by (instance, model) (increase({name}[$__range]))"


P.append(panel("table", "Every model we used", (0, y, 16, 12),
               targets((used("sum by (instance, model) (sum_over_time(bstar_model_loaded[$__range])) * 15 > 0"), ""),
                       (used(grown("bstar_llm_tokens_predicted_total") + " > 0"), ""),
                       (used(grown("bstar_llm_prompt_tokens_total") + " > 0"), ""),
                       (used(f'{grown("bstar_llm_tokens_predicted_total")} / ({grown("bstar_llm_tokens_predicted_seconds_total")} > 0)'), ""),
                       (used(f'{grown("bstar_llm_prompt_tokens_total")} / ({grown("bstar_llm_prompt_seconds_total")} > 0)'), ""),
                       (used("max by (instance, model) (max_over_time(bstar_model_gpu_memory_bytes[$__range]))"), ""),
                       (used('avg by (instance, model) (bstar_bench_tokens_per_second{phase="generation"})'), ""),
                       instant=True, table=True),
               desc="Over the time range at the top right, for models still in the configuration. Writing and reading speed: "
                    "tokens over the time the engine spent on them, in real use, so many short replies pull them down. "
                    "Image, video and music models write no tokens. Bench: the latest make bench, if there was one.",
               defaults={"noValue": "–", "custom": {"align": "auto"}},
               overrides=[ovr("Box", custom__width=70), ovr("Model", custom__minWidth=230),
                          ovr("Loaded for", unit="dtdurations", decimals=0, custom__width=130),
                          ovr("Written", unit="short", decimals=1, custom__width=90),
                          ovr("Read", unit="short", decimals=1, custom__width=90),
                          ovr("Writing", unit="suffix: tok/s", decimals=0, color={"mode": "fixed", "fixedColor": CASTOR},
                              custom__cellOptions={"type": "color-text"}, custom__width=110),
                          ovr("Reading", unit="suffix: tok/s", decimals=0, custom__width=110),
                          ovr("Memory, peak", unit="bytes", decimals=0, custom__width=115),
                          ovr("Bench", unit="suffix: tok/s", decimals=0, custom__width=90)],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "Loaded for", "desc": True}]},
               transformations=[{"id": "merge", "options": {}},
                                {"id": "organize", "options": {
                                    "excludeByName": {"Time": True, "instance": True},
                                    "renameByName": {"box": "Box", "model": "Model", "Value #A": "Loaded for", "Value #B": "Written",
                                                     "Value #C": "Read", "Value #D": "Writing", "Value #E": "Reading",
                                                     "Value #F": "Memory, peak", "Value #G": "Bench"},
                                    "indexByName": {"box": 0, "model": 1, "Value #A": 2, "Value #B": 3, "Value #C": 4,
                                                    "Value #D": 5, "Value #E": 6, "Value #F": 7, "Value #G": 8}}}]))
DAILY = {"custom": {"drawStyle": "bars", "lineWidth": 0, "fillOpacity": 80, "barAlignment": 1, "barWidthFactor": 0.7,
                    "showPoints": "never", "stacking": {"mode": "normal"}}, "min": 0}
P.append(ts("Tokens written per day", (16, y, 8, 6),
            [target(box("sum by (instance) (increase(bstar_llm_tokens_predicted_total[1d] offset -1d))"), "{{box}}")],
            "short", "The last two weeks, every model. Today's bar is still growing.", defaults=DAILY, overrides=by_box(),
            interval="1d", timeFrom="14d", hideTimeOverride=False))
P.append(ts("Requests at once", (16, y + 6, 8, 6),
            targets((box("sum by (instance) (bstar_live_requests_open)"), "{{box}} running"),
                    (box("sum by (instance) (bstar_llm_requests_deferred) > 0"), "{{box}} waiting")),
            "short", "Requests the model servers are answering, and those waiting for a free slot.", fill=20,
            defaults={"min": 0, "decimals": 0}, overrides=by_box() + [
                {"matcher": {"id": "byRegexp", "options": ".* waiting"},
                 "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 4]}}]}]))
y += 12

# ---------------------------------------------------------------- power and hardware
P.append(row("Power and hardware", y)); y += 1
WALL = f"({WALL_IDLE} + {WALL_PER_WATT} * {WATTS})"
P.append(stat("Electricity a month", (0, y, 5, 7),
              targets(("sum(bstar_power_month_dollars)", "both"), (box("bstar_power_month_dollars"), "{{box}}"), instant=True),
              "currencyUSD", "What the last 30 days cost at the peak and off-peak prices in .env, estimated at the wall "
              "(hub/cost.py). Without taxes and fixed charges.", text="value_and_name",
              defaults={"decimals": 0, "noValue": "no prices set", "color": {"mode": "fixed", "fixedColor": "text"}},
              overrides=by_box(), options={"orientation": "horizontal"}))
P.append(ts("Energy per day", (5, y, 7, 7),
            [target(box(f"sum by (instance) (sum_over_time({WALL}[1d:5m] offset -1d)) * 300 / 3.6e6"), "{{box}}")],
            "kwatth", "The last two weeks, estimated at the wall from the chip's power sensor. Today's bar is still growing.",
            defaults={**DAILY, "decimals": 1}, overrides=by_box(), interval="1d", timeFrom="14d"))
P.append(ts("GPU power", (12, y, 6, 7), [target(box(WATTS), "{{box}}")], "watt",
            "The chip's own sensor.", defaults={"min": 0}, overrides=by_box()))
P.append(ts("GPU use", (18, y, 6, 7), [target(box('bstar_gpu_busy_percent'), "{{box}}")], "percent",
            defaults={"min": 0, "max": 100}, overrides=by_box()))
y += 7
P.append(ts("GPU and CPU temperature", (0, y, 6, 7),
            targets((box('node_hwmon_temp_celsius{chip=~"0000:00:08_1.*",sensor="temp1"}'), "{{box}} GPU"),
                    (box('node_hwmon_temp_celsius{chip="pci0000:00_0000:00:18_3",sensor="temp1"}'), "{{box}} CPU")),
            "celsius", fill=0, overrides=by_box() + [
                {"matcher": {"id": "byRegexp", "options": ".* CPU"},
                 "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 4]}}]}]))
P.append(ts("Drive and 10 GbE temperature", (6, y, 6, 7),
            targets((box('node_hwmon_temp_celsius{chip="nvme_nvme0",sensor="temp1"}'), "{{box}} drive"),
                    (box('node_hwmon_temp_celsius{chip=~"r8169.*6200.*"}'), "{{box}} 10 GbE")),
            "celsius", fill=0, overrides=by_box() + [
                {"matcher": {"id": "byRegexp", "options": ".* 10 GbE"},
                 "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 4]}}]}]))
P.append(ts("System memory available", (12, y, 6, 7), [target(box("node_memory_MemAvailable_bytes"), "{{box}}")],
            "bytes", "What the GPU's share leaves for the OS and containers.", defaults={"min": 0}, overrides=by_box()))
P.append(ts("CPU use", (18, y, 6, 7),
            [target(box('100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[$__rate_interval])))'), "{{box}}")],
            "percent", defaults={"min": 0, "max": 100}, overrides=by_box()))
y += 7

# ---------------------------------------------------------------- containers (host/memory.py, every 15 s)
P.append(row("Containers", y)); y += 1
P.append(panel("table", "Every container", (0, y, 14, 11),
               targets((box("max by (instance, container, state) (bstar_container_info)"), ""),
                       (box("max by (instance, container) (bstar_container_memory_bytes)"), ""),
                       (box("100 * sum by (instance, container) (rate(bstar_container_cpu_seconds_total[5m])) and on (instance, container) bstar_container_info"), ""),
                       (box("round(sum by (instance, container) (increase(bstar_container_restarts[1d]))) and on (instance, container) bstar_container_info"), ""),
                       (box("max by (instance, container, version) (bstar_container_image_info)"), ""),
                       instant=True, table=True),
               desc="Anything not running comes first, then the largest. CPU: 100% is one core. Version: what the image says it is.",
               defaults={"noValue": "–"},
               overrides=[ovr("Box", custom__width=70), ovr("Container", custom__minWidth=170),
                          ovr("State", custom__width=90, custom__cellOptions={"type": "color-text"},
                              mappings=[{"type": "value", "options": {"running": {"color": "green"}, "exited": {"color": "red"},
                                                                       "restarting": {"color": "red"}, "dead": {"color": "red"}}}]),
                          ovr("RAM", unit="bytes", decimals=1, custom__width=100),
                          ovr("CPU", unit="percent", decimals=1, custom__width=90),
                          {"matcher": {"id": "byName", "options": "Restarts, 1 day"}, "properties": [
                              {"id": "custom.width", "value": 125}, {"id": "decimals", "value": 0},
                              {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                              {"id": "color", "value": {"mode": "thresholds"}},
                              {"id": "thresholds", "value": thresholds(("text", None), ("orange", 1))}]}],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "State", "desc": False}, {"displayName": "RAM", "desc": True}]},
               transformations=[{"id": "merge", "options": {}},
                                {"id": "organize", "options": {
                                    "excludeByName": {"Time": True, "instance": True, "Value #A": True, "Value #E": True},
                                    "renameByName": {"box": "Box", "container": "Container", "state": "State", "Value #B": "RAM",
                                                     "Value #C": "CPU", "Value #D": "Restarts, 1 day", "version": "Version"},
                                    "indexByName": {"box": 0, "container": 1, "state": 2, "Value #B": 3, "Value #C": 4,
                                                    "Value #D": 5, "version": 6}}}]))
P.append(ts("RAM by container", (14, y, 10, 11),
            [target(box("bstar_container_memory_bytes and on (instance, container) "
                        "topk(8, max by (instance, container) (avg_over_time(bstar_container_memory_bytes[$__range] @ end())))"),
                    "{{box}} {{container}}")],
            "bytes", "The eight largest over this time range. One that only climbs is leaking.", fill=0, legend=SIDE,
            defaults={"min": 0, "decimals": 1, **BY_NAME,
                      "custom": {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never", "spanNulls": 3600000}}))
y += 11

# ---------------------------------------------------------------- storage
P.append(row("Storage", y)); y += 1
P.append(panel("gauge", "Space used", (0, y, 7, 8),
               targets((box('100 * (1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})'), "{{box}} drive"),
                       ("100 * (1 - max(bstar_nas_avail_bytes) / max(bstar_nas_size_bytes))", "NAS")),
               "percent", defaults={"min": 0, "max": 100, "decimals": 0,
                                    "thresholds": thresholds(("green", None), ("orange", 75), ("red", 90))},
               options={"reduceOptions": {"calcs": ["lastNotNull"]}, "showThresholdMarkers": True}))
P.append(stat("Free space", (7, y, 5, 8),
              targets((box('node_filesystem_avail_bytes{mountpoint="/"}'), "{{box}}"),
                      ("max(bstar_nas_avail_bytes)", "NAS")),
              "bytes", graph="area", text="value_and_name", defaults={"decimals": 1, "color": {"mode": "fixed", "fixedColor": "green"}},
              overrides=by_box(), options={"orientation": "horizontal"}))
P.append(panel("table", "Every model, and where it is stored", (12, y, 12, 8),
               [target('sum by (model, loc) (label_replace(bstar_model_bytes{where="local"}, "loc", "$1", "instance", "([a-z]+):.*"))'
                       ' or label_replace(max by (model) (bstar_model_bytes{where="nas"}), "loc", "NAS", "", "")',
                       instant=True, table=True)],
               "bytes", "Sizes on each box's drive and on the NAS. An empty cell: not there.",
               transformations=[{"id": "groupingToMatrix", "options": {"columnField": "loc", "rowField": "model",
                                                                        "valueField": "Value", "emptyValue": "null"}},
                                {"id": "organize", "options": {"renameByName": {"model\\loc": "Model"},
                                                               "indexByName": {"model\\loc": 0, "castor": 1, "pollux": 2, "NAS": 3}}}],
               defaults={"decimals": 1, "noValue": "–", "custom": {"cellOptions": {"type": "color-text"}},
                         "color": {"mode": "fixed", "fixedColor": "text"}},
               overrides=[ovr("NAS", color={"mode": "fixed", "fixedColor": "green"}), ovr("Model", custom__width=430)],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "castor", "desc": True}]}))
y += 8
P.append(panel("bargauge", "What fills the drives", (0, y, 12, 11),
               [target("sort_desc(topk(14, " + box('bstar_model_bytes{where="local"}') + "))", "{{box}} · {{model}}", instant=True)], "bytes",
               "The 14 largest models on the two drives. The table above has them all.",
               defaults={"min": 0, "decimals": 0, "color": {"mode": "continuous-GrYlRd"}}, overrides=by_box(),
               options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                        "namePlacement": "left", "valueMode": "color", "reduceOptions": {"calcs": ["lastNotNull"]}}))
P.append(ts("Drive reads and writes", (12, y, 12, 11),
            targets((box('rate(node_disk_read_bytes_total{device=~"nvme.n."}[1m])'), "{{box}} read"),
                    (box('rate(node_disk_written_bytes_total{device=~"nvme.n."}[1m])'), "{{box}} write")),
            "Bps", "Reads spike when a model loads; writes come from downloads and copies.",
            overrides=by_box() + [{"matcher": {"id": "byRegexp", "options": ".* write"},
                                   "properties": [{"id": "custom.transform", "value": "negative-Y"}]}]))
y += 11
# Downloads: what is running or failed, not the finished ones. A note that has waited a day is one whose
# files were moved or deleted since, not a queue.
LIVE_DL = ('bstar_download_state{state=~"downloading|stalled|waiting|failed"} == 1 unless on (instance, model, pattern) '
           'bstar_download_state{state=~"waiting|failed"} offset 1d == 1')
ACTIVE = f"and on (instance, model, pattern) ({LIVE_DL})"
P.append(panel("table", "Downloads", (0, y, 14, 7),
               targets((box(LIVE_DL), ""),
                       (box(f"100 * bstar_download_bytes / bstar_download_total_bytes {ACTIVE}"), ""),
                       (box(f"bstar_download_total_bytes {ACTIVE}"), ""),
                       (box(f"rate(bstar_download_bytes[5m]) {ACTIVE}"), ""),
                       (box(f"(bstar_download_total_bytes - bstar_download_bytes) / (rate(bstar_download_bytes[10m]) > 0) {ACTIVE}"), ""),
                       instant=True, table=True),
               desc="Downloads that are running, waiting or failed in the last day. Stalled: partial files untouched for 5 minutes; "
                    "pull.sh retries by itself. Failed: gave up or was stopped; run it again to resume.",
               transformations=[
                   {"id": "merge", "options": {}},
                   {"id": "organize", "options": {
                       "excludeByName": {"Time": True, "instance": True, "job": True, "pattern": True, "__name__": True, "Value #A": True},
                       "indexByName": {"box": 0, "model": 1, "state": 2, "Value #B": 3, "Value #C": 4, "Value #D": 5, "Value #E": 6},
                       "renameByName": {"box": "Box", "model": "Model", "state": "State", "Value #B": "Progress",
                                        "Value #C": "Size", "Value #D": "Speed", "Value #E": "Time left"}}}],
               defaults={"noValue": "No downloads running"},
               overrides=[ovr("State", custom__cellOptions={"type": "color-text"}, custom__width=110,
                              mappings=[{"type": "value", "options": {
                                  "downloading": {"text": "Downloading", "color": "blue"}, "stalled": {"text": "Stalled", "color": "red"},
                                  "waiting": {"text": "Waiting", "color": "text"}, "failed": {"text": "Failed", "color": "orange"}}}]),
                          ovr("Progress", unit="percent", min=0, max=100, decimals=1, color={"mode": "continuous-BlPu"},
                              custom__cellOptions={"type": "gauge", "mode": "gradient", "valueDisplayMode": "text"}),
                          ovr("Size", unit="bytes", decimals=1, custom__width=100), ovr("Speed", unit="Bps", decimals=1, custom__width=100),
                          ovr("Time left", unit="s", decimals=0, custom__width=100), ovr("Box", custom__width=80)],
               options={"showHeader": True, "cellHeight": "sm"}))
P.append(ts("Download speed and Wi-Fi traffic", (14, y, 10, 7),
            targets((box("rate(bstar_download_bytes[$__rate_interval]) > 0"), "{{box}} · {{model}}"),
                    (box('rate(node_network_receive_bytes_total{device=~"wlp.*"}[$__rate_interval])'), "{{box}} Wi-Fi in (everything)")),
            "Bps", "If Wi-Fi in is high but downloads are slow, something else on the box is using the network.",
            overrides=by_box() + [{"matcher": {"id": "byRegexp", "options": ".*Wi-Fi.*"},
                        "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 4]}},
                                       {"id": "custom.fillOpacity", "value": 0}]}]))
y += 7

# ---------------------------------------------------------------- network
# Ports by what they are (bstar_net_port from bstar-exporter: router cable, link, Wi-Fi), not by
# name: the link and the router cable can be in either Ethernet port. Bits per second throughout,
# like link speeds.
PORTS = '{device=~"enp.*|wlp.*"}'
# One role per port at a time: a cable that changed port has two for a moment, which fails the whole graph.
ROLE = (' * on(instance, device) group_left(role) topk by (instance, device) (1, '
        'max by (instance, device, role) (bstar_net_port{role!="unplugged"}))')
# A box's lines share its colour, so the port tells them apart: link solid, router dashed, Wi-Fi dotted
STYLE = [{"matcher": {"id": "byRegexp", "options": f"/ {name} /i"},
          "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": dash}}]}
         for name, dash in (("router", [10, 6]), ("wi-?fi", [2, 5]))]
P.append(row("Network", y)); y += 1
P.append(ts("Traffic per port", (0, y, 16, 8),
            targets((box(f'rate(node_network_receive_bytes_total{PORTS}[2m]) * 8' + ROLE), "{{box}} {{role}} in"),
                    (box(f'rate(node_network_transmit_bytes_total{PORTS}[2m]) * 8' + ROLE), "{{box}} {{role}} out")),
            "bps", "Above the line: in. Below: out. Link solid, router dashed, Wi-Fi dotted. On pollux, castor's internet traffic shows twice, in on the link "
                   "and out on the router cable, because pollux passes it on.", fill=0,
            overrides=by_box() + STYLE + [{"matcher": {"id": "byRegexp", "options": ".* out$"},
                                   "properties": [{"id": "custom.transform", "value": "negative-Y"}]}]))
P.append(stat("Link speed", (16, y, 8, 8),
              targets((box(f'(node_network_speed_bytes{PORTS} * 8 > 0)' + ROLE), "{{box}} {{role}}"),
                      (box('max by (instance, device) (node_wifi_station_receive_bits_per_second)'), "{{box}} Wi-Fi")),
              "bps", "What each connected port negotiated: 10 Gb/s on the link, 1 Gb/s on a router cable, and Wi-Fi's "
                     "current receive rate. A router cable at 100 Mb/s means a damaged cable or port.",
              text="value_and_name", defaults={"decimals": 0, "color": {"mode": "fixed", "fixedColor": "text"}},
              overrides=by_box(), options={"orientation": "horizontal"}))
y += 8
P.append(ts("How full each port is", (0, y, 8, 7),
            targets((box(f'100 * rate(node_network_receive_bytes_total{PORTS}[2m]) * 8 / (node_network_speed_bytes{PORTS} * 8 > 0)' + ROLE),
                     "{{box}} {{role}} in"),
                    (box(f'100 * rate(node_network_transmit_bytes_total{PORTS}[2m]) * 8 / (node_network_speed_bytes{PORTS} * 8 > 0)' + ROLE),
                     "{{box}} {{role}} out"),
                    (box('100 * rate(node_network_receive_bytes_total{device=~"wlp.*"}[2m]) * 8 / on(instance, device) '
                         'max by (instance, device) (node_wifi_station_receive_bits_per_second)'), "{{box}} Wi-Fi in")),
            "percent", "Traffic as a share of the port's link speed. Near 100%, that port is what limits downloads and copies.",
            fill=0, defaults={"min": 0, "max": 100}, overrides=by_box() + STYLE))
P.append(ts("Wi-Fi signal", (8, y, 8, 7),
            [target(box('max by (instance) (node_wifi_station_signal_dbm)'), "{{box}}")],
            "dBm", "Above -50 is excellent, -67 still good; below -70 Wi-Fi gets slow and drops out.",
            fill=0, defaults={"min": -90, "max": -10}, overrides=by_box()))
P.append(ts("Cable drops and errors", (16, y, 8, 7),
            targets((box('increase(node_network_carrier_changes_total{device=~"enp.*"}[10m]) / 2 > 0'), "{{box}} {{device}} drops"),
                    (box(f'increase(node_network_transmit_errs_total{PORTS}[10m]) + increase(node_network_receive_errs_total{PORTS}[10m]) > 0'),
                     "{{box}} {{device}} errors")),
            "short", "Per 10 minutes. A drop is the cable losing its link (unplugging counts too). Drops or errors that keep "
                     "coming on a cable nobody touched mean a bad cable or port.",
            fill=40, defaults={"min": 0, "noValue": "None", "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 40,
                                                    "showPoints": "never", "stacking": {"mode": "none"}}},
            overrides=by_box()))
y += 7

# ---------------------------------------------------------------- updates and security (host/updates.py)
GREEN = ("green", None)
P.append(row("Updates and security", y)); y += 1
P.append(stat("Security updates waiting", (0, y, 5, 5), [target(box('bstar_apt_upgradable{kind="security"}'), "{{box}}", instant=True)],
              desc="Ubuntu packages whose waiting update is a security fix. unattended-upgrades installs these every day, "
                   "so more than a day or two means it is stuck (an email goes out after two days).",
              text="value_and_name", defaults={"decimals": 0, "noValue": "–", "thresholds": thresholds(GREEN, ("red", 1))}))
P.append(stat("Other updates waiting", (5, y, 5, 5), [target(box('bstar_apt_upgradable{kind="other"}'), "{{box}}", instant=True)],
              desc="Bug-fix updates that wait for sudo apt upgrade.",
              text="value_and_name", defaults={"decimals": 0, "noValue": "–", "thresholds": thresholds(GREEN, ("yellow", 20))}))
P.append(stat("Reboot needed", (10, y, 4, 5), [target(box("bstar_reboot_required"), "{{box}}", instant=True)],
              desc="An installed update (often the kernel) takes effect only after a reboot. An email goes out after a week.",
              text="value_and_name", defaults={"noValue": "–", "thresholds": thresholds(GREEN, ("orange", 1)),
                                               "mappings": [{"type": "value", "options": {"0": {"text": "no"}, "1": {"text": "yes"}}}]}))
P.append(stat("Firmware updates", (14, y, 4, 5), [target(box("bstar_firmware_updates"), "{{box}}", instant=True)],
              desc="Devices with a firmware update (fwupdmgr get-upgrades).",
              text="value_and_name", defaults={"decimals": 0, "noValue": "–", "thresholds": thresholds(GREEN, ("yellow", 1))}))
P.append(stat("Last checked", (18, y, 6, 5),
              targets((box("time() - bstar_updates_last_run_seconds"), "{{box}} check"),
                      (box("time() - bstar_vulnscan_last_run_seconds"), "{{box}} scan"),
                      ("time() - max(bstar_backup_last_success_timestamp_seconds)", "backup"), instant=True),
              "dtdurations", "How long ago the hourly update check and the weekly vulnerability scan last finished on each box, and the nightly backup to the NAS. "
              "An email goes out if a check is 3 hours late or a scan 9 days.",
              text="value_and_name", defaults={"noValue": "–", "thresholds": thresholds(GREEN, ("orange", 3 * 3600))},
              overrides=[{"matcher": {"id": "byRegexp", "options": ".* scan"},
                          "properties": [{"id": "thresholds", "value": thresholds(GREEN, ("orange", 9 * 86400))}]},
                         {"matcher": {"id": "byName", "options": "backup"},
                          "properties": [{"id": "thresholds", "value": thresholds(GREEN, ("orange", 36 * 3600))}]}]))
y += 5


def sev(s):  # fixable vulnerabilities of one severity, per box and image
    return "max by (box, image) (" + box('bstar_image_vulnerabilities{severity="' + s + '"} > 0') + ")"


def flag(n):  # a count over 0 coloured, 0 plain
    return [{"id": "color", "value": {"mode": "thresholds"}},
            {"id": "thresholds", "value": thresholds(("text", None), (n, 1))}]


HIDE = {"Time": True, "Value": True, "__name__": True, "instance": True, "job": True}
P.append(panel("table", "Fixable vulnerabilities, by image", (0, y, 14, 9),
               targets((sev("CRITICAL"), ""), (sev("HIGH"), ""), (sev("MEDIUM"), ""), instant=True, table=True),
               desc="Only images that have any. Known vulnerabilities in each running image that a newer package already fixes (Trivy, every Sunday night). "
                    "Usually fixed by a newer build of the image: see the Renovate pull requests on GitHub. "
                    "Details on each box in /var/lib/bstar-updates/trivy/. An email goes out for any critical one.",
               defaults={"noValue": "–", "custom": {"cellOptions": {"type": "color-text"}},
                         "color": {"mode": "fixed", "fixedColor": "text"}},
               overrides=[{"matcher": {"id": "byName", "options": "Critical"}, "properties": flag("red")},
                          {"matcher": {"id": "byName", "options": "High"}, "properties": flag("orange")},
                          ovr("Image", custom__width=380)],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "Critical", "desc": True}]},
               transformations=[{"id": "merge", "options": {}},
                                {"id": "organize", "options": {
                                    "excludeByName": {"Time": True},
                                    "renameByName": {"box": "Box", "image": "Image", "Value #A": "Critical", "Value #B": "High", "Value #C": "Medium"},
                                    "indexByName": {"box": 0, "image": 1, "Value #A": 2, "Value #B": 3, "Value #C": 4}}}]))
P.append(panel("table", "Images with a newer build, or waiting for a restart", (14, y, 10, 9),
               targets(("max by (box, container, image) (" + box("bstar_image_outdated == 1") + ")", ""),
                       ("max by (box, container, image) (" + box("bstar_container_restart_needed == 1") + ")", ""),
                       instant=True, table=True),
               overrides=[ovr("Box", custom__width=70), ovr("Container", custom__width=130), ovr("Newer upstream", custom__width=125),
                          ovr("Restart needed", custom__width=120)],
               desc="Newer upstream: the registry has a newer build of the tag the box runs (checked every 6 hours, without pulling). "
                    "Restart needed: the newer image is already on the box, but the container still runs the old one.",
               defaults={"noValue": "–", "mappings": [{"type": "value", "options": {"1": {"text": "yes"}}}]},
               options={"cellHeight": "sm"},
               transformations=[{"id": "merge", "options": {}},
                                {"id": "organize", "options": {
                                    "excludeByName": {"Time": True},
                                    "renameByName": {"box": "Box", "container": "Container", "image": "Image",
                                                     "Value #A": "Newer upstream", "Value #B": "Restart needed"},
                                    "indexByName": {"box": 0, "container": 1, "image": 2, "Value #A": 3, "Value #B": 4}}}]))
y += 9
# host/updates.py models (daily): each model folder against its Hugging Face repo.
DIFFERS = 'bstar_model_upstream_status{status=~"updated|removed|differs|no_access|error"} == 1'     # the rest need nothing
TOO = f"and on (instance, model) ({DIFFERS})"
MSTATUS = {"updated": ("Newer upstream", "orange"), "removed": ("File gone upstream", "orange"),
           "differs": ("Differs from upstream", "red"), "current": ("Current", "green"), "other_source": ("From another repo", "text"), "local": ("Local only", "text"),
           "not_on_hf": ("Not on Hugging Face", "text"), "no_access": ("No access", "text"), "error": ("Check failed", "red")}
P.append(panel("table", "Models that differ from Hugging Face", (0, y, 24, 7),
               targets(("max by (box, model, status) (" + box(DIFFERS) + ")", ""),
                       ("max by (box, model) (" + box(f"bstar_model_upstream_changed_files {TOO}") + ")", ""),
                       ("max by (box, model) (" + box(f"bstar_model_downloaded_seconds {TOO}") + ") * 1000", ""),
                       ("max by (box, model) (" + box(f"bstar_model_upstream_updated_seconds {TOO}") + ") * 1000", ""),
                       ("max by (box, model, base) (" + box(f"bstar_model_base_updated_seconds > 0 {TOO}") + ") * 1000", ""),
                       instant=True, table=True),
               desc="Empty: every copy is current. Checked daily, file by file: same size and SHA-256 as the repo on Hugging Face. Newer upstream: the repo "
                    "changed a file after this copy was written (download it again from the fetcher page). Differs: the copy is "
                    "not what upstream has and upstream is not newer. Original model: base_model links followed to the start. "
                    "Details: sudo ./host/updates.py status.",
               defaults={"noValue": "–"},
               overrides=[ovr("Status", mappings=[{"type": "value", "options": {
                              k: {"text": t, "color": c} for k, (t, c) in MSTATUS.items()}}],
                              custom__cellOptions={"type": "color-text"}, custom__width=170),
                          ovr("Changed files", custom__width=110),
                          ovr("Downloaded", unit="dateTimeFromNow", custom__width=120),
                          ovr("Repo changed", unit="dateTimeFromNow", custom__width=120),
                          ovr("Original changed", unit="dateTimeFromNow", custom__width=130),
                          ovr("Box", custom__width=80)],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "Box", "desc": False}]},
               transformations=[{"id": "merge", "options": {}},
                                {"id": "organize", "options": {
                                    "excludeByName": {"Time": True, "Value #A": True},
                                    "renameByName": {"box": "Box", "model": "Model", "status": "Status", "base": "Original model",
                                                     "Value #B": "Changed files", "Value #C": "Downloaded",
                                                     "Value #D": "Repo changed", "Value #E": "Original changed"},
                                    "indexByName": {"box": 0, "model": 1, "status": 2, "Value #B": 3, "Value #C": 4,
                                                    "Value #D": 5, "base": 6, "Value #E": 7}}}]))
y += 7
P.append(panel("table", "Versions", (0, y, 10, 10), [target(box("bstar_version_info"), instant=True, table=True)],
               desc='The main pieces on each box. Renovate (GitHub, the "Versions and updates" issue) says which have a newer release.',
               defaults={"noValue": "–"}, options={"cellHeight": "sm"},
               transformations=[{"id": "groupingToMatrix", "options": {"columnField": "box", "rowField": "component",
                                                                       "valueField": "version", "emptyValue": "null"}},
                                {"id": "organize", "options": {"renameByName": {"component\\box": "Component"},
                                                               "indexByName": {"component\\box": 0, "castor": 1, "pollux": 2}}}]))
P.append(panel("table", "Versions a box's .env pins differently from the repo", (10, y, 14, 10),
               [target(box("bstar_pin_drift == 1"), instant=True, table=True)],
               desc="Renovate keeps .env.example in the repo current; each box's .env sets what that box actually builds and runs. "
                    "Empty: they agree.",
               defaults={"noValue": "–"}, options={"cellHeight": "sm"},
               transformations=[{"id": "organize", "options": {
                   "excludeByName": HIDE, "renameByName": {"box": "Box", "key": "Setting", "env": "In the box's .env", "repo": "In .env.example"},
                   "indexByName": {"box": 0, "key": 1, "env": 2, "repo": 3}}}]))

dash = {
    "uid": "binarystar", "title": "Binary Star", "tags": ["binarystar"], "schemaVersion": 39,
    "refresh": "10s", "time": {"from": "now-3h", "to": "now"}, "graphTooltip": 1,
    "description": "Two MS-S1 MAX boxes serving local LLMs: what is loaded, how fast, what it costs, storage, network, updates and vulnerabilities.",
    "templating": {"list": [
        {"name": "ds", "label": "Data source", "type": "datasource", "query": "prometheus", "hide": 2},
        {"name": "box", "label": "Box", "type": "custom", "query": "castor,pollux", "multi": True,
         "includeAll": True, "current": {"selected": True, "text": ["All"], "value": ["$__all"]},
         "options": []}]},
    "links": [{"title": "Hub", "url": "http://pollux/", "type": "link", "targetBlank": True, "icon": "external link"},
              {"title": "Open WebUI", "url": "http://pollux:3000", "type": "link", "targetBlank": True, "icon": "external link"},
              {"title": "Gateway", "url": "http://pollux:4000/ui", "type": "link", "targetBlank": True, "icon": "external link"}],
    "panels": P,
}
OUT.write_text(json.dumps(dash, indent=1) + "\n")
print("wrote", OUT, len(P), "panels")
