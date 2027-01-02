#!/usr/bin/env python3
"""Writes the Binary Star Grafana dashboards: python3 ops/grafana/dashboard.py
Output: ops/grafana/provisioning/dashboards/*.json, one file per page (Grafana loads them within a minute).
Overview says whether all is well and what the boxes are doing; each other page has one subject in detail."""
import json
import re
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from hub.cost import WALL_IDLE, WALL_PER_WATT          # noqa: E402  chip watts -> watts at the wall

OUT = pathlib.Path(__file__).parent / "provisioning/dashboards"
DS = {"type": "prometheus", "uid": "${ds}"}
GiB = 2**30
_id = iter(range(1, 1000))


def box(q):  # add a "box" label (castor / pollux) taken from the scrape address
    return f'label_replace({q}, "box", "$1", "instance", "([a-z]+):.*")'


def B(q, b):  # limit every metric in q to one box
    sel = f'instance=~"{b}:.*"'
    def one(m):
        name, brace = m.group(1), m.group(2)
        return f"{name}{{{sel}," if brace else f"{name}{{{sel}}}"
    done, n = re.subn(r"\b((?:bstar|llamaswap|node)_[a-zA-Z0-9_]+|up)\b(\{)?(?!\()", one, q)
    if not n:     # an unlimited query would add the other box in without a word
        raise ValueError(f"no metric to limit to {b} in: {q}")
    return done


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


def row(title):  # a heading across the page
    global y
    P.append({"id": next(_id), "type": "row", "title": title, "collapsed": False, "panels": [],
              "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}})
    y += 1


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
BY_NAME = {"color": {"mode": "palette-classic-by-name"}}     # a container keeps its colour in every panel
# A model's colour says what it is for, the same in every panel. The first pattern found in its id wins; a
# model none of them matches gets a colour from its name. The hues are told apart by colour-blind readers too.
KINDS = [("Helpers", "#8E939C", "embedding|reranker|qwen3.5-4b|^router"),
         ("Music", "#00A888", "music"),
         ("Video", "#0AAC23", "minimax-h3|ltx|wan-"),
         ("Pictures", "#E76624", "image|rapid|ideogram|chroma"),
         ("Agents and special jobs", "#9887EF", "-pi|cyber|thinkingcap"),
         ("Large models", "#D28E05", "flash-next|nemochonk|minimax-m|gpt-oss|deepseek|coder-next"),
         ("Everyday", "#338CED", "35b-a3b|35b-code"),
         ("No refusals", "#E24D8B", "qwen4-35b")]


def by_kind():  # Grafana applies every override that matches, and the last one wins
    return [{"matcher": {"id": "byRegexp", "options": f"/{pat}/"},
             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]}
            for _, c, pat in reversed(KINDS)]


KIND_KEY = "Colour: " + ", ".join(f"{n.lower()} {w}" for n, w in (
    ("Everyday", "blue"), ("No refusals", "pink"), ("Agents and special jobs", "violet"), ("Large models", "yellow"),
    ("Pictures", "orange"), ("Video", "green"), ("Music", "teal"), ("Helpers", "grey"))) + "."
# Names and their highest value in a column beside the graph, so a long list scrolls there and the graph keeps its height
SIDE = {"displayMode": "table", "placement": "right", "calcs": ["max"], "sortBy": "Max", "sortDesc": True, "width": 260}
WATTS = 'node_hwmon_power_average_watt{chip=~"0000:00:08_1.*"}'
GPU_TEMP = 'node_hwmon_temp_celsius{chip=~"0000:00:08_1.*",sensor="temp1"}'
CPU_TEMP = 'node_hwmon_temp_celsius{chip="pci0000:00_0000:00:18_3",sensor="temp1"}'
DRIVE_FULL = '100 * (1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})'
WALL = f"({WALL_IDLE} + {WALL_PER_WATT} * {WATTS})"
DAILY = {"custom": {"drawStyle": "bars", "lineWidth": 0, "fillOpacity": 80, "barAlignment": 1, "barWidthFactor": 0.7,
                    "showPoints": "never", "stacking": {"mode": "normal"}}, "min": 0}
BOXES = ("castor", "pollux")      # castor is always on the left, pollux on the right


def dashed(pattern, dash=(6, 4)):  # draw the lines this pattern matches dashed
    return {"matcher": {"id": "byRegexp", "options": pattern},
            "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": list(dash)}}]}


# ---------------------------------------------------------------- pages
PAGES = [("binarystar", "Overview", "Binary Star"), ("bstar-models", "Models", "Models"),
         ("bstar-hardware", "Hardware and power", "Hardware and power"), ("bstar-services", "Services", "Services"),
         ("bstar-storage", "Storage", "Storage"), ("bstar-network", "Network", "Network"),
         ("bstar-updates", "Updates", "Updates and security"), ("bstar-board", "Banana Pi", "Banana Pi")]
NAV = [{"title": name, "url": f"/d/{uid}", "type": "link", "keepTime": True, "targetBlank": False, "icon": "dashboard",
        "tooltip": title} for uid, name, title in PAGES]
NAV += [{"title": name, "url": url, "type": "link", "targetBlank": True, "icon": "external link"}
        for name, url in (("Hub", "http://pollux/"), ("Chat", "http://pollux:3000"), ("Gateway", "http://pollux:4000/ui"))]


def page(uid, about, refresh="30s", since="now-24h"):
    """Write one dashboard from the panels gathered in P, then start the next with an empty page."""
    global P, y, _id
    dash = {"uid": uid, "title": next(t for u, _, t in PAGES if u == uid), "tags": ["binarystar"], "schemaVersion": 39,
            "refresh": refresh, "time": {"from": since, "to": "now"}, "graphTooltip": 1, "description": about,
            "templating": {"list": [{"name": "ds", "label": "Data source", "type": "datasource", "query": "prometheus", "hide": 2}]},
            "links": NAV, "panels": P}
    (OUT / f"{uid}.json").write_text(json.dumps(dash, indent=1) + "\n")
    print("wrote", f"{uid}.json", len(P), "panels")
    P, y, _id = [], 0, iter(range(1, 1000))


def more(uid):  # the panel's title links to the page with the details
    return [{"title": f"Open {next(n for u, n, _ in PAGES if u == uid)}", "url": f"/d/{uid}?${{__url_time_range}}"}]


P = []
y = 0

# ================================================================ Overview: is anything wrong, and what is running?
def issue(cond, text, level=1):  # 1: look at it; 2: fix it now
    return f'max by (box, issue) (label_replace({box(f"({cond}) * 0 + {level}")}, "issue", "{text}", "", ""))'


def late(metric, hours):
    return f"time() - {metric} > {hours * 3600}"


ISSUES = " or ".join([
    issue('up{job="node"} == 0', "is down", 2),
    issue('(up{job="llama-swap"} == 0) unless on () (max(bstar_cluster_serving) == 1)', "model server stopped"),
    issue(f"avg_over_time({GPU_TEMP}[10m]) > 95", "GPU over 95 °C for 10 minutes", 2),
    issue(f"{DRIVE_FULL} > 85", "drive over 85% full"),
    issue(f"{DRIVE_FULL} > 95", "drive over 95% full", 2),
    issue("node_memory_MemAvailable_bytes < 2 * 2^30", "under 2 GiB of memory left", 2),
    issue("increase(node_vmstat_oom_kill[1d]) > 0", "ran out of memory in the last day"),
    'max by (box, issue) (label_replace(' + box('bstar_container_info{state!="running", container!="llm"} * 0 + 1')
    + ', "issue", "$1 is not running", "container", "(.*)"))',
    'max by (box, issue) (label_replace(' + box("(increase(bstar_container_restarts[1h]) > 2) * 0 + 1")
    + ', "issue", "$1 keeps restarting", "container", "(.*)"))',
    issue('node_network_speed_bytes * 8 < 1e9 and node_network_speed_bytes > 0 and on (instance, device) bstar_net_port{role="router"}',
          "router cable slower than 1 Gb/s"),
    issue('node_network_speed_bytes * 8 < 1e10 and node_network_speed_bytes > 0 and on (instance, device) bstar_net_port{role="link"}',
          "link slower than 10 Gb/s"),
    issue('bstar_download_state{state="failed"} == 1 unless on (instance, model, pattern) bstar_download_state{state="failed"} offset 1d == 1',
          "a download failed"),
    issue('min_over_time(bstar_apt_upgradable{kind="security"}[2d]) > 0', "security updates stuck for 2 days"),
    issue('bstar_image_vulnerabilities{severity="CRITICAL"} > 0', "critical vulnerability with a fix"),
    issue("bstar_reboot_required == 1", "needs a reboot"),
    issue("bstar_autoupdate_held > 0", "automatic updates stopped"),
    issue(late("bstar_updates_last_run_seconds", 3), "update check is late"),
    issue(late("bstar_exporter_last_run_seconds", 0.25), "readings are over 15 minutes old"),
    issue(late("bstar_backup_last_success_timestamp_seconds", 36), "no backup for 36 hours"),
    # What goes outside (host/egress.py): the same rules as the emails in alerting/outside.yaml
    'max by (box, issue) (label_replace(' + box("(sum by (instance, app) (increase(bstar_outside_refused_total[1h])) > 0) * 0 + 1")
    + ', "issue", "$1 tried to reach the internet (blocked)", "app", "(.*)"))',
    'max by (box, issue) (label_replace(' + box("(sum by (instance, app) (increase(bstar_outside_sent_bytes_total[1h])) > 1e5 "
                                                "and on (instance, app) bstar_outside_unlisted) * 0 + 2")
    + ', "issue", "unknown app $1 sends data outside", "app", "(.*)"))',
    'max by (box, issue) (label_replace(' + box("(sum by (instance, app) (increase(bstar_outside_sent_bytes_total[1d])) > 5e8 and "
                                                "sum by (instance, app) (increase(bstar_outside_sent_bytes_total[1d])) > 4 * "
                                                "sum by (instance, app) (increase(bstar_outside_sent_bytes_total[7d] offset 1d)) / 7 "
                                                "and on (instance, app) count by (instance, app) (bstar_outside_sent_bytes_total offset 7d)) * 0 + 1")
    + ', "issue", "$1 sent far more outside than usual", "app", "(.*)"))',
    issue("time() - last_over_time(bstar_outside_last_run_seconds[1d]) > 600", "outside traffic not watched"),
    'label_replace(label_replace((100 * (1 - max(bstar_nas_avail_bytes) / max(bstar_nas_size_bytes)) > 90) * 0 + 1, '
    '"box", "NAS", "", ""), "issue", "over 90% full", "", "")'])

# The logo is baked into Grafana by ops/grafana/Dockerfile, and so is each box's mark.
P.append({"id": next(_id), "type": "text", "title": "", "transparent": True, "gridPos": {"x": 0, "y": y, "w": 5, "h": 3},
          "options": {"mode": "html", "content": '<img src="/public/img/binarystar-lockup.svg" alt="Binary Star" height="56">'}})
P.append(stat("Needs attention", (5, y, 19, 3),
              targets((ISSUES, "{{box}}: {{issue}}"), # all clear only while both boxes report: no readings is not good news
                      (f'(count(up{{job="node"}}) >= {len(BOXES)}) * 0 unless on () ({ISSUES})', "Nothing needs attention"), instant=True),
              desc="Boxes, memory, temperature, drives, containers, cables, downloads, updates, vulnerabilities and backups. "
                   "Yellow: look at it. Red: fix it now. The page for each subject has the details.",
              text="name", options={"orientation": "vertical", "text": {"titleSize": 18, "valueSize": 18}},
              defaults={"noValue": "No readings", "thresholds": thresholds(("green", None), ("yellow", 1), ("red", 2))}))
y += 3
for i, b in enumerate(BOXES):
    x, colour = 12 * i, (CASTOR, POLLUX)[i]
    P.append({"id": next(_id), "type": "text", "title": "", "transparent": True, "gridPos": {"x": x, "y": y, "w": 2, "h": 4},
              "options": {"mode": "html", "content": f'<img src="/public/img/node-{b}.svg" alt="{b}" width="72" height="72">'}})
    P.append(stat(b, (x + 2, y, 3, 4),
                  [target(B('max(up{job="node"})', b) + " * (1 + " + B('max(up{job="llama-swap"})', b) + ")", instant=True)],
                  desc="Up when the box and its model server answer. No models: the box is up and its model server is stopped "
                       "(cluster mode, or a test that needs the whole GPU).",
                  options={"text": {"valueSize": 28}},
                  defaults={"mappings": [{"type": "value", "options": {"0": {"text": "Down", "color": "red"},
                                                                       "1": {"text": "No models", "color": "orange"},
                                                                       "2": {"text": "Up", "color": "green"}}}],
                            "noValue": "Down", "thresholds": thresholds(("red", None), ("orange", 1), ("green", 2))}))
    P.append(stat("Loaded now", (x + 5, y, 7, 4),
                  targets((B("bstar_model_loaded", b) + " == 1", "{{name}}"),
                          (B("bstar_cluster_serving", b) + " == 1", "Cluster mode: one model on both boxes"),
                          (B("bstar_llamaswap_up", b) + " == 0", "Model server stopped"),
                          (f'sum({B("bstar_model_loaded", b)}) == 0', "Nothing loaded"), instant=True),
                  desc="Models in memory. One loads on its first request and unloads when idle.", links=more("bstar-models"),
                  text="name", options={"orientation": "horizontal", "text": {"titleSize": 16, "valueSize": 16}},
                  defaults={"noValue": "Nothing loaded", "color": {"mode": "fixed", "fixedColor": "text"}}))
y += 4
for i, b in enumerate(BOXES):
    x, colour = 12 * i, (CASTOR, POLLUX)[i]
    own = {"color": {"mode": "fixed", "fixedColor": colour}}
    small = {"text": {"valueSize": 26}}
    P.append(stat("Writing now", (x, y, 3, 3), [target(f'sum({B("rate(bstar_live_tokens_written_total[10s])", b)})')],
                  desc="Tokens per second over the last 10 seconds, counted while the reply is written.", options=small,
                  defaults={"noValue": "idle", "decimals": 0, "unit": "suffix: tok/s", **own,
                            "mappings": [{"type": "range", "options": {"from": 0, "to": 0.05, "result": {"text": "idle"}}}]}))
    P.append(stat("GPU memory", (x + 3, y, 3, 3), [target(B("bstar_gpu_memory_used_bytes", b))], "bytes",
                  "Of the 114 GiB the kernel lets the GPU use. Orange over 100 GiB, red over 110.", options=small,
                  defaults={"min": 0, "max": 114 * GiB, "decimals": 0,
                            "thresholds": thresholds((colour, None), ("orange", 100 * GiB), ("red", 110 * GiB))}))
    P.append(stat("GPU temperature", (x + 6, y, 3, 3), [target(B(GPU_TEMP, b))], "celsius",
                  "Orange over 85 °C, normal under full load. Red over 95 °C.", options=small, links=more("bstar-hardware"),
                  defaults={"min": 20, "max": 100, "decimals": 0,
                            "thresholds": thresholds((colour, None), ("orange", 85), ("red", 95))}))
    P.append(stat("GPU power", (x + 9, y, 3, 3), [target(B(WATTS, b))], "watt", "The chip's own sensor.",
                  options=small, links=more("bstar-hardware"), defaults={"decimals": 0, "min": 0, **own}))
y += 3


def loaded(b, pos, n):  # which models were in memory, one line each
    return panel("state-timeline", f"{b}: models in memory", pos,
                 [target(B("bstar_model_loaded", b) + f' == 1 and on (model) topk({n}, sum by (model) '
                         f'(sum_over_time({B("bstar_model_loaded", b)}[$__range] @ end())))', "{{model}}"),
                  target(B("bstar_cluster_serving", b) + " == 1", "cluster mode", ref="B")],
                 desc=f"The {n} models loaded longest in this time range. A gap: not loaded. {KIND_KEY}",
                 defaults={"noValue": "Nothing was loaded", "custom": {"fillOpacity": 85, "lineWidth": 0},
                           "mappings": [{"type": "value", "options": {"1": {"text": "loaded"}}}], **BY_NAME},
                 overrides=by_kind(),
                 options={"showValue": "never", "rowHeight": 0.6, "mergeValues": True, "legend": {"showLegend": False}})


for i, b in enumerate(BOXES):
    P.append(loaded(b, (12 * i, y, 12, 7), 7))
y += 7
P.append(ts("GPU power", (0, y, 8, 6), [target(box(WATTS), "{{box}}")], "watt", "The chip's own sensor.", links=more("bstar-hardware"),
            defaults={"min": 0}, overrides=by_box()))
P.append(ts("GPU temperature", (8, y, 8, 6), [target(box(GPU_TEMP), "{{box}}")], "celsius", "Up to about 90 °C is normal under full load.",
            links=more("bstar-hardware"), defaults={"min": 20, "max": 100}, overrides=by_box()))
P.append(ts("GPU memory", (16, y, 8, 6), [target(box("bstar_gpu_memory_used_bytes"), "{{box}}")], "bytes",
            "The top of the axis is the GPU's 114 GiB limit. The Models page shows which model holds what.", links=more("bstar-models"),
            defaults={"min": 0, "max": 114 * GiB, "decimals": 0}, overrides=by_box()))
y += 6


def tokens_per_day(title, metric, pos, desc):
    return ts(title, pos, [target(box(f"sum by (instance) (increase({metric}[1d] offset -1d))"), "{{box}}")],
              "short", desc + " Today's bar is still growing.", defaults=DAILY, overrides=by_box(), interval="1d", timeFrom="14d")


def energy_per_day(pos):
    return ts("Electricity used per day", pos,
              [target(box(f"sum by (instance) (sum_over_time({WALL}[1d:5m] offset -1d)) * 300 / 3.6e6"), "{{box}}")],
              "kwatth", "The last two weeks, estimated at the wall from the chip's power sensor. Today's bar is still growing.",
              defaults={**DAILY, "decimals": 1}, overrides=by_box(), interval="1d", timeFrom="14d")


def cost(pos):
    return stat("Electricity a month", pos,
                targets(("sum(bstar_power_month_dollars)", "both"), (box("bstar_power_month_dollars"), "{{box}}"), instant=True),
                "currencyUSD", "What the last 30 days cost at the peak and off-peak prices in .env, estimated at the wall "
                "(hub/cost.py). Without taxes and fixed charges.", text="value_and_name",
                defaults={"decimals": 0, "noValue": "no prices set", "color": {"mode": "fixed", "fixedColor": "text"}},
                overrides=by_box(), options={"orientation": "horizontal", "text": {"titleSize": 16, "valueSize": 26}})


def space(pos):
    return panel("bargauge", "Space used", pos,
                 targets((box(DRIVE_FULL), "{{box}} drive"),
                         ("100 * (1 - max(bstar_nas_avail_bytes) / max(bstar_nas_size_bytes))", "NAS"), instant=True),
                 "percent", "Yellow over 75%, orange over 85%, red over 95%.", links=more("bstar-storage"),
                 defaults={"min": 0, "max": 100, "decimals": 0,
                           "thresholds": thresholds(("green", None), ("yellow", 75), ("orange", 85), ("red", 95))},
                 options={"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True, "namePlacement": "top",
                          "valueMode": "color", "reduceOptions": {"calcs": ["lastNotNull"]}})


P.append(tokens_per_day("Tokens written per day", "bstar_llm_tokens_predicted_total", (0, y, 8, 7), "The last two weeks, every model."))
P.append(energy_per_day((8, y, 8, 7)))
P.append(cost((16, y, 4, 7)))
P.append(space((20, y, 4, 7)))
y += 7
page("binarystar", "Whether anything needs attention, and what both boxes are doing now.", refresh="10s")

# ================================================================ Models
USED = "and on (instance, model) (sum by (instance, model) (sum_over_time(bstar_model_loaded[$__range])) > 0)"


def used(expr):  # one column of the table: a figure per box and model, for models loaded in the range and still offered
    return box(f"({expr}) {USED}{OFFERED}")


def grown(name):
    return f"sum by (instance, model) (increase({name}[$__range]))"


WROTE, READ, CACHED = (grown(f"bstar_llm_{n}_total") for n in ("tokens_predicted", "prompt_tokens", "prompt_tokens_cached"))
KEPT, GUESSED = (grown(f"bstar_llm_spec_decode_num_{n}_tokens_total") for n in ("accepted", "draft"))
COLUMNS = [  # heading, query, how it is shown
    ("Known as", "max by (instance, model, name) (bstar_model_loaded) * 0", None),
    ("Loaded for", "sum by (instance, model) (sum_over_time(bstar_model_loaded[$__range])) * 15", dict(unit="dtdurations", decimals=0, custom__width=105)),
    ("Written", f"{WROTE} > 0", dict(unit="short", decimals=1, custom__width=85)),
    ("Read", f"{READ} > 0", dict(unit="short", decimals=1, custom__width=85)),
    ("Writes at", f"{WROTE} / ({grown('bstar_llm_tokens_predicted_seconds_total')} > 0)", dict(unit="suffix: tok/s", decimals=0, custom__width=95)),
    ("Bench", 'avg by (instance, model) (bstar_bench_tokens_per_second{phase="generation"})', dict(unit="suffix: tok/s", decimals=0, custom__width=90)),
    ("Reads at", f"{READ} / ({grown('bstar_llm_prompt_seconds_total')} > 0)", dict(unit="suffix: tok/s", decimals=0, custom__width=105)),
    ("From cache", f"100 * {CACHED} / ({CACHED} + {READ} > 0)", dict(unit="percent", decimals=0, custom__width=100)),
    ("Guesses kept", f"100 * {KEPT} / ({GUESSED} > 0)", dict(unit="percent", decimals=0, custom__width=110)),
    ("Memory, peak", "max by (instance, model) (max_over_time(bstar_model_gpu_memory_bytes[$__range]))", dict(unit="bytes", decimals=0, custom__width=115))]
VALUES = {h: f"Value #{chr(65 + i)}" for i, (h, _, _) in enumerate(COLUMNS)}
P.append(panel("table", "Models used", (0, y, 24, 10), targets(*((used(q), "") for _, q, _ in COLUMNS), instant=True, table=True),
               desc="Models loaded in the time range at the top right and still in the configuration. Writes at, Reads at: tokens per second "
                    "while the engine worked, in real use, so many short replies pull them down. Bench: writing speed in the latest make bench. "
                    "From cache: the share of prompts it didn't have to read again. Guesses kept: how many of the drafted tokens were right "
                    "(more is faster). Only llama.cpp reports those two. Picture, video and music models write no tokens.",
               defaults={"noValue": "–", "custom": {"align": "auto"}},
               overrides=[ovr("Box", custom__width=90, custom__filterable=True), ovr("Model", custom__width=290, custom__filterable=True), ovr("Known as", custom__minWidth=250)]
                         + [ovr(h, **how) for h, _, how in COLUMNS if how],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "Loaded for", "desc": True}]},
               transformations=[{"id": "merge", "options": {}},
                                {"id": "organize", "options": {
                                    "excludeByName": {"Time": True, "instance": True, VALUES["Known as"]: True},
                                    "renameByName": {"box": "Box", "model": "Model", "name": "Known as",
                                                     **{v: h for h, v in VALUES.items() if h != "Known as"}},
                                    "indexByName": {"box": 0, "model": 1, "name": 2, **{v: i + 3 for i, v in enumerate(VALUES.values())}}}}]))
y += 10
row("Memory")
for i, b in enumerate(BOXES):
    P.append(loaded(b, (12 * i, y, 12, 9), 12))
    P.append(ts(f"{b}: GPU memory by model", (12 * i, y + 9, 12, 8),
                targets((B("bstar_model_gpu_memory_bytes", b) + " > 0", "{{model}}"),
                        (B("bstar_gpu_memory_other_bytes", b) + " > 0", "other: {{process}}")),
                "bytes", "What each loaded model holds, stacked. The top of the axis is the GPU's 114 GiB limit. "
                         f"Other: not llama-swap's, so cluster mode or a test started by hand (white). {KIND_KEY}",
                stack=True, legend=SIDE,
                overrides=by_kind() + [{"matcher": {"id": "byRegexp", "options": "/^other:/"},
                                        "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "#D5D8DD"}}]}],
                defaults={"min": 0, "max": 114 * GiB, "decimals": 0, **BY_NAME,
                          "custom": {"lineWidth": 0, "fillOpacity": 75, "showPoints": "never", "stacking": {"mode": "normal"}}}))
y += 17
row("Speed")
for i, b in enumerate(BOXES):
    for j, (what, tokens, secs, least, desc) in enumerate((
            ("writing speed", "tokens_predicted", "tokens_predicted_seconds", 20, "Tokens per second while it was writing; idle time doesn't count. One dot per step in which it wrote 20 tokens or more."),
            ("prompt reading speed", "prompt_tokens", "prompt_seconds", 200, "Tokens per second while it was reading prompts. One dot per step in which it read 200 tokens or more. Long prompts read faster than short ones."))):
        n = f"sum by (model) (increase({B(f'bstar_llm_{tokens}_total', b)}[$__rate_interval]))"
        t = f"sum by (model) (increase({B(f'bstar_llm_{secs}_total', b)}[$__rate_interval]))"
        P.append(ts(f"{b}: {what}", (12 * i, y + 8 * j, 12, 8), [target(f"({n} >= {least}) / ({t} > 0)", "{{model}}")], "none",
                    f"{desc} {KIND_KEY}", legend={**SIDE, "calcs": ["mean"], "sortBy": "Mean"}, overrides=by_kind(), interval="1m",
                    defaults={"unit": "suffix: tok/s", "min": 0, "decimals": 0, "noValue": "Nothing in this time range", **BY_NAME,
                              "custom": {"drawStyle": "points", "pointSize": 7, "showPoints": "always"}}))
y += 16
row("How much they are used")
P.append(tokens_per_day("Tokens written per day", "bstar_llm_tokens_predicted_total", (0, y, 8, 8), "The last two weeks, every model."))
P.append(tokens_per_day("Tokens read per day", "bstar_llm_prompt_tokens_total", (8, y, 8, 8),
                        "The last two weeks: prompts the models had to read, without what they had cached."))
P.append(ts("Requests at once", (16, y, 8, 8),
            targets((box("sum by (instance) (bstar_live_requests_open)"), "{{box}} running"),
                    (box("sum by (instance) (bstar_llm_requests_deferred) > 0"), "{{box}} waiting")),
            "short", "Requests the model servers are answering, and those waiting for a free slot (dashed).", fill=20,
            defaults={"min": 0, "decimals": 0}, overrides=by_box() + [dashed(".* waiting")]))
y += 8
page("bstar-models", "Every model used: memory, speed and how much it wrote.")

# ================================================================ Hardware and power
row("Power")
P.append(cost((0, y, 5, 8)))
P.append(stat("Used in 30 days", (5, y, 4, 8), targets(("sum(bstar_power_month_kwh)", "both"), (box("bstar_power_month_kwh"), "{{box}}"), instant=True),
              "kwatth", "Estimated at the wall.", text="value_and_name", defaults={"decimals": 0, "noValue": "–", "color": {"mode": "fixed", "fixedColor": "text"}},
              overrides=by_box(), options={"orientation": "horizontal", "text": {"titleSize": 16, "valueSize": 26}}))
P.append(energy_per_day((9, y, 7, 8)))
P.append(ts("Power at the wall, estimated", (16, y, 8, 8), [target(box(WALL), "{{box}}")], "watt",
            f"{WALL_IDLE} W + {WALL_PER_WATT} x the chip's own sensor. About 35 W idle and 170 W at full load.",
            defaults={"min": 0}, overrides=by_box()))
y += 8
row("Temperature")
LIMIT = {"custom": {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never", "thresholdsStyle": {"mode": "dashed"}}}
for i, (title, q, lo, hi, limit, desc) in enumerate((
        ("GPU", GPU_TEMP, 20, 105, 95, "Up to about 90 °C is normal under full load."),
        ("CPU", CPU_TEMP, 20, 105, 95, "It shares a chip with the GPU, so the two rise together."),
        ("Drive", 'node_hwmon_temp_celsius{chip="nvme_nvme0",sensor="temp1"}', 20, 80, 70, "It spikes while a model loads."),
        ("10 GbE port", 'node_hwmon_temp_celsius{chip=~"r8169.*6200.*"}', 20, 110, None, "The network chip on the link between the boxes."))):
    P.append(ts(title, (6 * i, y, 6, 7), [target(box(q), "{{box}}")], "celsius",
                desc + (f" The dashed line is {limit} °C: staying above it needs a look." if limit else ""),
                defaults={"min": lo, "max": hi, **(LIMIT if limit else {}),
                          "thresholds": thresholds(("transparent", None), *([("red", limit)] if limit else []))}, overrides=by_box()))
y += 7
row("Load")
P.append(ts("GPU use", (0, y, 8, 7), [target(box("bstar_gpu_busy_percent"), "{{box}}")], "percent",
            defaults={"min": 0, "max": 100}, overrides=by_box()))
P.append(ts("CPU use", (8, y, 8, 7),
            [target(box('100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[$__rate_interval])))'), "{{box}}")],
            "percent", "Across all 32 threads: one busy thread is 3%.", defaults={"min": 0, "max": 100}, overrides=by_box()))
P.append(ts("Time lost waiting", (16, y, 8, 7),
            targets((box("100 * rate(node_pressure_memory_waiting_seconds_total[$__rate_interval])"), "{{box}} for memory"),
                    (box("100 * rate(node_pressure_io_waiting_seconds_total[$__rate_interval])"), "{{box}} for the drive")),
            "percent", "The share of time some program was held up for memory (solid) or the drive (dashed). The drive's rises while a model loads; "
                       "memory's should stay near 0.", fill=0, defaults={"min": 0}, overrides=by_box() + [dashed(".*drive")]))
y += 7
row("Memory")
MEMORY = [("GPU", "bstar_gpu_memory_used_bytes", "#338CED"),
          ("Programs", "node_memory_AnonPages_bytes", "#E76624"),
          ("File cache", "node_memory_Cached_bytes + node_memory_Buffers_bytes", "#00A888"),
          ("Free", "node_memory_MemFree_bytes", "#4A4E57")]
for i, b in enumerate(BOXES):
    P.append(ts(f"{b}: where the memory goes", (8 * i, y, 8, 8), targets(*((B(q, b), n) for n, q, _ in MEMORY)), "bytes",
                "GPU and programs share the box's 128 GB. File cache is given back when something needs it, except the weights "
                "Halogen locks there.", stack=True,
                defaults={"min": 0, "max": 128 * GiB, "decimals": 0, "custom": {"lineWidth": 0, "fillOpacity": 75, "showPoints": "never", "stacking": {"mode": "normal"}}},
                overrides=[ovr(n, color={"mode": "fixed", "fixedColor": c}) for n, _, c in MEMORY]))
P.append(ts("Memory left, and swap used", (16, y, 8, 8),
            targets((box("node_memory_MemAvailable_bytes"), "{{box}} left"),
                    (box("node_memory_SwapTotal_bytes - node_memory_SwapFree_bytes"), "{{box}} swap")),
            "bytes", "Left (solid): what programs could still take. Swap (dashed): memory moved to the drive; a steady amount is harmless, a rising one isn't.",
            fill=0, defaults={"min": 0, "decimals": 0}, overrides=by_box() + [dashed(".*swap")]))
y += 8
page("bstar-hardware", "Electricity, temperatures, load and memory of both boxes.")

# ================================================================ Services
P.append(panel("state-timeline", "Answering", (0, y, 18, 7),
               targets(*((box(f'up{{job="{j}"}}'), "{{box}} " + n) for j, n in (("node", "itself"), ("llama-swap", "model server"), ("hub", "hub")))),
               desc="Whether Prometheus reached each service, every few seconds. The model server is off on purpose during cluster mode and some tests.",
               defaults={"custom": {"fillOpacity": 70, "lineWidth": 0}, "color": {"mode": "thresholds"},
                         "thresholds": thresholds(("red", None), ("green", 1)),
                         "mappings": [{"type": "value", "options": {"0": {"text": "No answer", "color": "red"}, "1": {"text": "Answering", "color": "green"}}}]},
               options={"showValue": "never", "rowHeight": 0.6, "mergeValues": True, "legend": {"showLegend": False}}))
P.append(stat("Box running for", (18, y, 6, 7), [target(box("time() - node_boot_time_seconds"), "{{box}}", instant=True)], "dtdurations",
              "Since the last start.", text="value_and_name", defaults={"decimals": 0, "color": {"mode": "fixed", "fixedColor": "text"}},
              overrides=by_box(), options={"orientation": "horizontal", "text": {"titleSize": 16, "valueSize": 24}}))
y += 7
P.append(panel("table", "Every container", (0, y, 24, 13),
               targets((box("max by (instance, container, state) (bstar_container_info)"), ""),
                       (box("max by (instance, container) (bstar_container_memory_bytes)"), ""),
                       (box("100 * sum by (instance, container) (rate(bstar_container_cpu_seconds_total[5m])) and on (instance, container) bstar_container_info"), ""),
                       (box("round(sum by (instance, container) (increase(bstar_container_restarts[1d]))) and on (instance, container) bstar_container_info"), ""),
                       (box("time() - max by (instance, container) (bstar_container_started_seconds) and on (instance, container) bstar_container_info"), ""),
                       (box("max by (instance, container, version) (bstar_container_image_info)"), ""),
                       instant=True, table=True),
               desc="Anything not running comes first, then the largest. CPU: 100% is one core. Version: what the image says it is.",
               defaults={"noValue": "–"},
               overrides=[ovr("Box", custom__width=90, custom__filterable=True), ovr("Container", custom__minWidth=170, custom__filterable=True),
                          ovr("State", custom__width=90, custom__cellOptions={"type": "color-text"},
                              mappings=[{"type": "value", "options": {"running": {"color": "green"}, "exited": {"color": "red"},
                                                                       "restarting": {"color": "red"}, "dead": {"color": "red"}}}]),
                          ovr("Memory", unit="bytes", decimals=1, custom__width=100),
                          ovr("Running for", unit="dtdurations", decimals=0, custom__width=120),
                          ovr("CPU", unit="percent", decimals=1, custom__width=90),
                          {"matcher": {"id": "byName", "options": "Restarts, 1 day"}, "properties": [
                              {"id": "custom.width", "value": 125}, {"id": "decimals", "value": 0},
                              {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                              {"id": "color", "value": {"mode": "thresholds"}},
                              {"id": "thresholds", "value": thresholds(("text", None), ("orange", 1))}]}],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "State", "desc": False}, {"displayName": "Memory", "desc": True}]},
               transformations=[{"id": "merge", "options": {}},
                                {"id": "organize", "options": {
                                    "excludeByName": {"Time": True, "instance": True, "Value #A": True, "Value #F": True},
                                    "renameByName": {"box": "Box", "container": "Container", "state": "State", "Value #B": "Memory",
                                                     "Value #C": "CPU", "Value #D": "Restarts, 1 day", "Value #E": "Running for", "version": "Version"},
                                    "indexByName": {"box": 0, "container": 1, "state": 2, "Value #B": 3, "Value #C": 4,
                                                    "Value #D": 5, "Value #E": 6, "version": 7}}}]))
y += 13
TOP = "{{box}} {{container}}"
LINES = {"min": 0, "decimals": 1, **BY_NAME, "custom": {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never", "spanNulls": 3600000}}
P.append(ts("Memory: the eight largest", (0, y, 12, 10),
            [target(box("bstar_container_memory_bytes and on (instance, container) "
                        "topk(8, max by (instance, container) (avg_over_time(bstar_container_memory_bytes[$__range] @ end())))"), TOP)],
            "bytes", "Over this time range. One that only climbs is leaking.", fill=0, legend=SIDE, defaults=LINES))
P.append(ts("CPU: the eight busiest", (12, y, 12, 10),
            [target(box("100 * sum by (instance, container) (rate(bstar_container_cpu_seconds_total[$__rate_interval])) and on (instance, container) "
                        "topk(8, sum by (instance, container) (rate(bstar_container_cpu_seconds_total[$__range] @ end())))"), TOP)],
            "percent", "Over this time range. 100% is one core.", fill=0, legend=SIDE, defaults=LINES, interval="1m"))
y += 10
page("bstar-services", "Whether each service answers, and what every container uses.")

# ================================================================ Storage
P.append(space((0, y, 6, 8)))
P.append(stat("Free now", (6, y, 5, 8),
              targets((box('node_filesystem_avail_bytes{mountpoint="/"}'), "{{box}}"), ("max(bstar_nas_avail_bytes)", "NAS"), instant=True),
              "bytes", text="value_and_name", defaults={"decimals": 1, "color": {"mode": "fixed", "fixedColor": "text"}},
              overrides=by_box(), options={"orientation": "horizontal", "text": {"titleSize": 16, "valueSize": 26}}))
P.append(ts("Free space on the drives", (11, y, 13, 8), [target(box('node_filesystem_avail_bytes{mountpoint="/"}'), "{{box}}")],
            "bytes", "The last 30 days. A steady fall means models or caches are piling up.", fill=0, timeFrom="30d",
            defaults={"min": 0, "decimals": 0}, overrides=by_box()))
y += 8
row("Models on disk")
P.append(panel("table", "Every model, and where it is stored", (0, y, 12, 12),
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
P.append(panel("bargauge", "What fills the drives", (12, y, 12, 12),
               [target("sort_desc(topk(14, " + box('bstar_model_bytes{where="local"}') + "))", "{{box}} · {{model}}", instant=True)], "bytes",
               "The 14 largest models on the two drives. The table above has them all.",
               defaults={"min": 0, "decimals": 0, "color": {"mode": "continuous-GrYlRd"}}, overrides=by_box(),
               options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                        "namePlacement": "left", "valueMode": "color", "reduceOptions": {"calcs": ["lastNotNull"]}}))
y += 12
row("Downloads and drive activity")
# Downloads: what is running or failed, not the finished ones. A note that has waited a day is one whose
# files were moved or deleted since, not a queue.
LIVE_DL = ('bstar_download_state{state=~"downloading|stalled|waiting|failed"} == 1 unless on (instance, model, pattern) '
           'bstar_download_state{state=~"waiting|failed"} offset 1d == 1')
ACTIVE = f"and on (instance, model, pattern) ({LIVE_DL})"
P.append(panel("table", "Downloads", (0, y, 24, 6),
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
y += 6
P.append(ts("Drive reads and writes", (0, y, 12, 8),
            targets((box('rate(node_disk_read_bytes_total{device=~"nvme.n."}[1m])'), "{{box}} read"),
                    (box('rate(node_disk_written_bytes_total{device=~"nvme.n."}[1m])'), "{{box}} write")),
            "Bps", "Reads spike when a model loads; writes come from downloads and copies.",
            overrides=by_box() + [{"matcher": {"id": "byRegexp", "options": ".* write"},
                                   "properties": [{"id": "custom.transform", "value": "negative-Y"}]}]))
P.append(ts("Download speed and Wi-Fi traffic", (12, y, 12, 8),
            targets((box("rate(bstar_download_bytes[$__rate_interval]) > 0"), "{{box}} · {{model}}"),
                    (box('rate(node_network_receive_bytes_total{device=~"wlp.*"}[$__rate_interval])'), "{{box}} Wi-Fi in (everything)")),
            "Bps", "If Wi-Fi in is high but downloads are slow, something else on the box is using the network.",
            overrides=by_box() + [{"matcher": {"id": "byRegexp", "options": ".*Wi-Fi.*"},
                        "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 4]}},
                                       {"id": "custom.fillOpacity", "value": 0}]}]))
y += 8
page("bstar-storage", "Space on the drives and the NAS, where each model is stored, and downloads.")

# ================================================================ Network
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
for i, b in enumerate(BOXES):
    P.append(ts(f"{b}: traffic per port", (9 * i, y, 9, 11),
                targets((B(f"rate(node_network_receive_bytes_total{PORTS}[2m]) * 8" + ROLE, b), "{{role}} in"),
                        (B(f"rate(node_network_transmit_bytes_total{PORTS}[2m]) * 8" + ROLE, b), "{{role}} out")),
                "bps", "Above the line: in. Below: out. On pollux, castor's internet traffic shows twice, in on the link and out on the "
                       "router cable, because pollux passes it on.", fill=0,
                overrides=[{"matcher": {"id": "byRegexp", "options": f"/^{r}/"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]}
                           for r, c in (("link", "#338CED"), ("router", "#E76624"), ("wifi", "#00A888"))]
                          + [{"matcher": {"id": "byRegexp", "options": ".* out$"}, "properties": [{"id": "custom.transform", "value": "negative-Y"}]}]))
P.append(stat("Link speed", (18, y, 6, 11),
              targets((box(f'(node_network_speed_bytes{PORTS} * 8 > 0)' + ROLE), "{{box}} {{role}}"),
                      (box('max by (instance, device) (node_wifi_station_receive_bits_per_second)'), "{{box}} Wi-Fi")),
              "bps", "What each connected port negotiated: 10 Gb/s on the link, 1 Gb/s on a router cable, and Wi-Fi's "
                     "current receive rate. A router cable at 100 Mb/s means a damaged cable or port.",
              text="value_and_name", defaults={"decimals": 0, "color": {"mode": "fixed", "fixedColor": "text"}},
              overrides=by_box(), options={"orientation": "horizontal"}))
y += 11
P.append(ts("How full each port is", (0, y, 8, 10),
            targets((box(f'100 * rate(node_network_receive_bytes_total{PORTS}[2m]) * 8 / (node_network_speed_bytes{PORTS} * 8 > 0)' + ROLE),
                     "{{box}} {{role}} in"),
                    (box(f'100 * rate(node_network_transmit_bytes_total{PORTS}[2m]) * 8 / (node_network_speed_bytes{PORTS} * 8 > 0)' + ROLE),
                     "{{box}} {{role}} out"),
                    (box('100 * rate(node_network_receive_bytes_total{device=~"wlp.*"}[2m]) * 8 / on(instance, device) '
                         'max by (instance, device) (node_wifi_station_receive_bits_per_second)'), "{{box}} Wi-Fi in")),
            "percent", "Traffic as a share of the port's link speed. Near 100%, that port is what limits downloads and copies.",
            fill=0, defaults={"min": 0, "max": 100}, overrides=by_box() + STYLE))
P.append(ts("Wi-Fi signal", (8, y, 8, 10),
            [target(box('max by (instance) (node_wifi_station_signal_dbm)'), "{{box}}")],
            "dBm", "Above -50 is excellent, -67 still good; below -70 Wi-Fi gets slow and drops out.",
            fill=0, defaults={"min": -90, "max": -10}, overrides=by_box()))
P.append(ts("Cable drops and errors", (16, y, 8, 10),
            targets((box('increase(node_network_carrier_changes_total{device=~"enp.*"}[10m]) / 2 > 0'), "{{box}} {{device}} drops"),
                    (box(f'increase(node_network_transmit_errs_total{PORTS}[10m]) + increase(node_network_receive_errs_total{PORTS}[10m]) > 0'),
                     "{{box}} {{device}} errors")),
            "short", "Per 10 minutes. A drop is the cable losing its link (unplugging counts too). Drops or errors that keep "
                     "coming on a cable nobody touched mean a bad cable or port.",
            fill=40, defaults={"min": 0, "noValue": "None", "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 40,
                                                    "showPoints": "never", "stacking": {"mode": "none"}}},
            overrides=by_box()))
y += 10
# What leaves the home, by app (host/egress.py): only data sent, and never where the search, page reading,
# code and chat page apps sent it.
row("What goes outside")
P.append(ts("Sent outside, by app", (0, y, 14, 10),
            [target(box("sum by (instance, app) (increase(bstar_outside_sent_bytes_total[1h])) > 1000"), "{{box}} {{app}}")],
            "bytes", "Data each app sent to the internet in the hour before, without what it downloaded. The tools that use the "
                     "VPN show as the tunnels'. Traffic at home, on the link and between your own Tailscale devices is left out, "
                     "but tailscale's own line holds what a device away from home reads.",
            fill=0, defaults={"min": 0, **BY_NAME}, legend=SIDE))
P.append(ts("Blocked", (14, y, 10, 10),
            [target(box("sum by (instance, app) (increase(bstar_outside_refused_total[10m])) > 0"), "{{box}} {{app}}")],
            "short", "Packets refused to an app that must stay at home: the model engines, speech, the document reader and the "
                     "databases. None is normal; an email goes out when there are some.",
            defaults={"min": 0, "decimals": 0, "noValue": "None", "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 40,
                                                    "showPoints": "never", "stacking": {"mode": "none"}}, **BY_NAME}))
y += 10
P.append(panel("table", "Who got it", (0, y, 24, 10),
               [target(box("sum by (instance, app, to) (increase(bstar_outside_sent_bytes_total[$__range])) > 1000"), instant=True, table=True)],
               "bytes", "Over this time range: each app and the company that owns the address it sent to, often a hosting company "
                        "such as Cloudflare or Amazon. \"Not recorded\": search, page reading, code and the chat page, whose sites "
                        "are private.",
               transformations=[{"id": "organize", "options": {
                   "excludeByName": {"Time": True, "instance": True},
                   "indexByName": {"box": 0, "app": 1, "to": 2, "Value": 3},
                   "renameByName": {"box": "Box", "app": "App", "to": "Sent to", "Value": "Sent"}}},
                   {"id": "sortBy", "options": {"sort": [{"field": "Sent", "desc": True}]}}]))
y += 10
page("bstar-network", "Traffic, link speeds, Wi-Fi and cables, and what goes outside.")

# ================================================================ Updates and security (host/updates.py)
GREEN = ("green", None)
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
row("Vulnerabilities and newer images")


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
row("Models and versions")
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
               defaults={"noValue": "They agree"}, options={"cellHeight": "sm"},
               transformations=[{"id": "organize", "options": {
                   "excludeByName": HIDE, "renameByName": {"box": "Box", "key": "Setting", "env": "In the box's .env", "repo": "In .env.example"},
                   "indexByName": {"box": 0, "key": 1, "env": 2, "repo": 3}}}]))
y += 10
row("Automatic updates and backups")
P.append(panel("table", "Installed by the nightly update", (0, y, 12, 8),
               [target("max by (box, package, version) (" + box("bstar_autoupdate_package") + ") * 1000", instant=True, table=True)],
               desc="The version of each package the nightly update (host/autoupdate.py) put on, and when.",
               defaults={"noValue": "–"}, overrides=[ovr("Installed", unit="dateTimeFromNow", custom__width=130), ovr("Box", custom__width=80)],
               options={"cellHeight": "sm", "sortBy": [{"displayName": "Installed", "desc": True}]},
               transformations=[{"id": "organize", "options": {
                   "excludeByName": {"Time": True}, "renameByName": {"box": "Box", "package": "Package", "version": "Version", "Value": "Installed"},
                   "indexByName": {"box": 0, "package": 1, "version": 2, "Value": 3}}}]))
P.append(ts("Backup size", (12, y, 12, 8), [target("max(bstar_backup_bytes)", "nightly backup")], "bytes",
            "The last 30 days. A sudden drop means something is missing from it.", timeFrom="30d",
            defaults={"min": 0, "decimals": 0, "color": {"mode": "fixed", "fixedColor": POLLUX}}, legend={"showLegend": False}))
y += 8
page("bstar-updates", "Updates waiting, vulnerabilities, backups and versions.", refresh="1m")

# ---------------------------------------------------------------- Banana Pi
# The BPI-R3 router board on trial: does it stay up? Its metrics are board_* (ops/prometheus.yml).
ENDED = {"clean": ("restarted", "#338CED"), "power": ("lost power", "#8E939C"), "hang": ("hung", "#D28E05"), "panic": ("crashed", "#E02F44")}
P.append(stat("Now", (0, y, 4, 5), [target('up{job="board"}', instant=True)], desc="Whether Prometheus reaches the board.",
              color="background", defaults={"mappings": [{"type": "value", "options": {
                  "0": {"text": "No answer", "color": "red"}, "1": {"text": "Up", "color": "green"}}}]}))
P.append(stat("Up for", (4, y, 4, 5), [target("board_time_seconds - board_boot_time_seconds", instant=True)], "s",
              "Since its last start.", defaults={"decimals": 1}))
P.append(stat("Hangs and crashes", (8, y, 5, 5), [target('sum(board_boots_total{previous=~"hang|panic"})', instant=True)],
              desc="All of them since the board was set up. A hang is ended by its watchdog after 30 seconds. The logs are in "
                   "/root/crash on the board.", color="background",
              defaults={"thresholds": thresholds(("green", None), ("red", 1))}))
P.append(stat("Reached", (13, y, 5, 5), [target('100 * avg_over_time(up{job="board"}[$__range])', instant=True)], "percent",
              "Share of checks it answered in this time range.",
              defaults={"decimals": 2, "thresholds": thresholds(("red", None), ("orange", 99), ("green", 99.9))}))
P.append(stat("Temperature", (18, y, 6, 5), [target("max(board_thermal_zone_temp)")], "celsius", graph="area",
              desc="The processor. The fan goes to full speed at 60 \u00b0C.",
              defaults={"decimals": 0, "thresholds": thresholds(("green", None), ("orange", 60), ("red", 85))}))
y += 5
P.append(ts("Uptime", (0, y, 12, 8), [target("board_time_seconds - board_boot_time_seconds", "up for")], "s",
            "Each fall to zero is a restart.", defaults={"min": 0}, legend={"showLegend": False}))
P.append(ts("Starts, by how the time before ended", (12, y, 12, 8),
            [target("increase(board_boots_total[10m]) > 0", "{{previous}}")], "short",
            "Restarted: on purpose. Lost power: unplugged. Hung: it stopped, and the watchdog restarted it. Crashed: the "
            "system reported an error and restarted.",
            defaults={"min": 0, "decimals": 0, "noValue": "None", "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 60,
                                                    "showPoints": "never", "stacking": {"mode": "none"}}},
            overrides=[ovr(k, displayName=n, color={"mode": "fixed", "fixedColor": c}) for k, (n, c) in ENDED.items()]))
y += 8
P.append(ts("Temperature", (0, y, 8, 8), [target("max(board_thermal_zone_temp)", "processor")], "celsius", defaults={"min": 0},
            legend={"showLegend": False}))
P.append(ts("Memory in use", (8, y, 8, 8), [target("board_memory_MemTotal_bytes - board_memory_MemAvailable_bytes", "in use")],
            "bytes", "Of 2 GB. A line that only climbs is a leak.", defaults={"min": 0}, legend={"showLegend": False}))
P.append(ts("Processor", (16, y, 8, 8), [target('100 * (1 - avg(rate(board_cpu_seconds_total{mode="idle"}[2m])))', "busy")],
            "percent", defaults={"min": 0, "max": 100}, legend={"showLegend": False}))
y += 8
WIRED = '{device=~"wan|lan[1-4]|sfp[12]"}'
P.append(ts("Traffic per port", (0, y, 12, 8),
            targets((f"rate(board_network_receive_bytes_total{WIRED}[2m]) * 8 and on (device) board_network_carrier == 1", "{{device}} in"),
                    (f"rate(board_network_transmit_bytes_total{WIRED}[2m]) * 8 and on (device) board_network_carrier == 1", "{{device}} out")),
            "bps", "Ports with a cable.", fill=0, defaults={"min": 0}))
P.append(ts("Cable drops and errors", (12, y, 12, 8),
            targets((f"increase(board_network_carrier_down_changes_total{WIRED}[10m]) > 0", "{{device}} drops"),
                    (f"increase(board_network_receive_errs_total{WIRED}[10m]) + increase(board_network_transmit_errs_total{WIRED}[10m]) > 0",
                     "{{device}} errors")),
            "short", "Per 10 minutes. Unplugging a cable counts as a drop.",
            defaults={"min": 0, "noValue": "None", "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 40,
                                                    "showPoints": "never", "stacking": {"mode": "none"}}}))
y += 8
page("bstar-board", "The Banana Pi router board on trial: uptime, hangs, temperature and network.", since="now-7d")
