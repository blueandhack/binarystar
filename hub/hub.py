#!/usr/bin/env python3
"""Binary Star hub: one page on port 80 listing every service in the lab, with live status.

    http://pollux.local   or   http://castor.local   (over Tailscale: http://pollux)

Shows whether anything needs attention, a live diagram of how a request flows through the lab,
both boxes (GPU memory, power, disk, downloads, updates), every model with its id and speed, every
web page and API with who can reach it and its login, and the commands worth remembering. Live
numbers (tokens per second, requests, power, versions, backups) come from Prometheus on pollux. The same facts are tools for
the chat page at /mcp (an MCP server). Its only controls are Load and Unload buttons for the image and video
models (CONTROL), so the page needs no login. Runs on both boxes ("hub"
in hub/compose.yaml); each checks its own services and asks the other box's hub over the cable.

Standard library only.
"""
import gzip
import http.server
import json
import math
import os
import pathlib
import socket
import socketserver
import struct
import threading
import time
import urllib.parse
import urllib.request

BOX = os.environ.get("BOX", "box")
PEER = os.environ.get("PEER", "")            # e.g. pollux=http://10.77.0.2:80
PORT = int(os.environ.get("PORT", "80"))
NAS_HOST = os.environ.get("NAS_HOST", "")    # the NAS's address, from NAS_HOST in .env; empty: no NAS card status
GiB = 2**30
TEXTFILE = pathlib.Path("/textfile")       # ops/textfile: what host/updates.py found (updates, vulnerabilities)

# The models the page's Load and Unload buttons may switch: pollux's image and video models (README,
# "Images" and "Video"), which hold up to ~33 GiB while loaded. Nothing else: the page has no login on the home network. A button
# on the other box's hub is passed on to this box's over the cable.
CONTROL = {"qwen-image-edit", "z-image-turbo", "minimax-h3", "ltx-2.3"}
IMAGES_EXCLUSIVE = os.environ.get("IMAGES_EXCLUSIVE", "true").lower() == "true"
PENDING = {}    # model -> when its Load was pressed: "loading" before llama-swap lists it as starting

# What each box runs: (port, path for the link). Status is a plain TCP check of the port.
PORTS = {"castor": [8080, 8081, 8090], "pollux": [3000, 3001, 4000, 8080, 8090, 9090]}


def tcp(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def get_json(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def updates():
    """A summary of host/updates.py's last check and scan (README, "Updates"), or None before the first."""
    vals = {}
    for name in ("bstar_updates.prom", "bstar_vulns.prom"):
        try:
            text = (TEXTFILE / name).read_text()
        except OSError:
            continue
        for line in text.splitlines():
            if line and not line.startswith("#"):
                key, _, v = line.rpartition(" ")
                try:
                    vals[key] = float(v)
                except ValueError:
                    pass
    if not vals:
        return None
    def total(prefix, also=""):
        return int(sum(v for k, v in vals.items() if k.startswith(prefix) and also in k))
    return {"security": total('bstar_apt_upgradable{kind="security"}'), "other": total('bstar_apt_upgradable{kind="other"}'),
            "reboot": bool(vals.get("bstar_reboot_required")), "firmware": total("bstar_firmware_updates"),
            "images": total("bstar_image_outdated{"), "restart": total("bstar_container_restart_needed{"),
            "critical": total("bstar_image_vulnerabilities{", 'severity="CRITICAL"'),
            "high": total("bstar_image_vulnerabilities{", 'severity="HIGH"'),
            "checked": vals.get("bstar_updates_last_run_seconds"), "scanned": vals.get("bstar_vulnscan_last_run_seconds")}


def local():
    """Facts about this box, also served to the other box's hub."""
    out = {"box": BOX, "time": int(time.time()), "images_exclusive": IMAGES_EXCLUSIVE}
    try:
        running = get_json("http://127.0.0.1:8080/running")["running"]
        out["engines"] = {m["model"]: engine(m.get("cmd") or "") for m in running}
        out["ttl"] = {m["model"]: m.get("ttl") for m in running}
        out["loaded"] = [m["model"] for m in running if m.get("state") == "ready"]
        out["starting"] = [m["model"] for m in running if m.get("state") == "starting"]
        for model, t in list(PENDING.items()):
            if model in out["loaded"] or time.time() - t > 120:
                PENDING.pop(model, None)
            elif model not in out["starting"]:
                out["starting"].append(model)
        out["llm"] = True
    except Exception:
        out["loaded"], out["llm"] = [], False
    try:
        out["models"] = [{"id": m["id"], "name": m.get("name") or m["id"], "desc": m.get("description") or "",
                          "ctx": m.get("context_length"),
                          "tools": bool((m.get("capabilities") or {}).get("function_calling")),
                          "vision": "image" in ((m.get("architecture") or {}).get("input_modalities") or [])}
                         for m in get_json("http://127.0.0.1:8080/v1/models")["data"]]
    except Exception:
        out["models"] = []
    out["cluster"] = tcp("127.0.0.1", 8081, 0.5)
    for dev in sorted(pathlib.Path("/sys/class/drm").glob("card[0-9]/device")):
        try:
            out["gpu_used"] = int((dev / "mem_info_gtt_used").read_text())
            out["gpu_total"] = int((dev / "mem_info_gtt_total").read_text())
            break
        except OSError:
            continue
    st = os.statvfs("/host-models") if os.path.isdir("/host-models") else os.statvfs("/")
    out["disk_free"], out["disk_size"] = st.f_bavail * st.f_frsize, st.f_blocks * st.f_frsize
    out["ports"] = {p: tcp("127.0.0.1", p, 0.5) for p in PORTS.get(BOX, [])}
    out["chat_https"] = SNAP["chat_https"]
    try:
        out["downloads"] = [{"model": j["repo"], "have": j["have"], "total": j["total"], "status": j["status"],
                             "rate": j.get("rate", 0), "eta": j.get("eta")}
                            for j in get_json("http://127.0.0.1:8090/api/jobs", 3)
                            if j["status"] not in ("done", "failed", "cancelled")]
    except Exception:
        out["downloads"] = []
    out["updates"] = updates()
    out.update(host())
    return out


def engine(cmd):
    """Which engine a llama-swap entry runs, from the first word of its command."""
    word = (cmd.split() or [""])[0].rsplit("/", 1)[-1]
    for prefix, name in (("llama-server", "llama.cpp"), ("sd-server", "sd.cpp"), ("halogen", "Halogen"),
                         ("gufo", "Gufo"), ("loom", "Loom"), ("whisper", "whisper.cpp")):
        if word.startswith(prefix):
            return name
    return word


def host():
    """Uptime, memory and load of the box (the hub shares the host's network, and /proc's
    uptime, meminfo and loadavg are the host's)."""
    out = {}
    try:
        out["uptime"] = int(float(pathlib.Path("/proc/uptime").read_text().split()[0]))
        mem = dict(line.split(":", 1) for line in pathlib.Path("/proc/meminfo").read_text().splitlines() if ":" in line)
        out["mem_total"] = int(mem["MemTotal"].split()[0]) * 1024
        out["mem_avail"] = int(mem["MemAvailable"].split()[0]) * 1024
        out["load"] = round(os.getloadavg()[0], 2)
    except (OSError, KeyError, ValueError):
        pass
    return out


# Gathered in the background every 3s, so a page request never waits on a slow box, port
# check or fetcher: it gets the latest snapshot at once.
SNAP = {"local": None, "nas": False, "peer": None, "peer_t": 0.0, "peer_err": "no answer yet", "chat_https": None,
        "prom": None}


def dns_name(r, i):
    """The name at offset i of DNS message r, and the offset just past it (follows compression)."""
    labels, end = [], None
    while r[i]:
        if r[i] >= 0xC0:
            end = end or i + 2
            i = ((r[i] & 0x3F) << 8) | r[i + 1]
            continue
        labels.append(r[i + 1:i + 1 + r[i]].decode())
        i += 1 + r[i]
    return ".".join(labels), end or i + 1


def tailnet_name():
    """This box's MagicDNS name (pollux.<tailnet>.ts.net), asked of Tailscale's own resolver by its
    Tailscale address, so the tailnet's name never has to be written down anywhere."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(2)
        s.connect(("100.100.100.100", 53))
        ip = s.getsockname()[0]
        q = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
        s.send(struct.pack(">HHHHHH", 0x6273, 0x0100, 1, 0, 0, 0)
               + b"".join(bytes([len(p)]) + p.encode() for p in q.split(".")) + b"\0" + struct.pack(">HH", 12, 1))
        r = s.recv(512)
    i = dns_name(r, 12)[1] + 4                          # past the question
    for _ in range(struct.unpack(">H", r[6:8])[0]):     # the answers
        i = dns_name(r, i)[1]
        rtype, _, _, rdlen = struct.unpack(">HHIH", r[i:i + 10])
        i += 10
        if rtype == 12:
            return dns_name(r, i)[0]
        i += rdlen
    return None


def collect_chat_https():
    """The chat page's HTTPS address, when it is served over Tailscale HTTPS (README, "Chat page settings":
    tailscale serve). Browsers allow the microphone only there, so the hub links it."""
    while True:
        url = None
        try:
            name = tailnet_name()
            if name and get_json(f"https://{name}/health", 5).get("status"):
                url = f"https://{name}"
        except Exception:
            pass
        SNAP["chat_https"] = url
        time.sleep(60)


def prom_base():
    """Prometheus runs on pollux. pollux's hub asks it on localhost, castor's over the link."""
    if os.environ.get("PROM"):
        return os.environ["PROM"].rstrip("/")
    if 9090 in PORTS.get(BOX, []):
        return "http://127.0.0.1:9090"
    if "=" in PEER:
        return f"http://{urllib.parse.urlsplit(PEER.split('=', 1)[1]).hostname}:9090"
    return ""


PROM = prom_base()


def num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 4) if math.isfinite(f) else None


def pq(q):
    return get_json(f"{PROM}/api/v1/query?" + urllib.parse.urlencode({"query": q}), 4)["data"]["result"]


def box_of(metric):
    return metric.get("instance", "").split(":")[0]


# Instant readings, one value per box: (key, PromQL).
PER_BOX = [
    ("gen_tps", "sum by (instance) (rate(bstar_llm_tokens_predicted_total[1m]))"),
    ("prompt_tps", "sum by (instance) (rate(bstar_llm_prompt_tokens_total[1m]))"),
    ("inflight", "sum by (instance) (bstar_llm_requests_processing)"),
    ("queued", "sum by (instance) (bstar_llm_requests_deferred)"),
    ("tok24h", "sum by (instance) (increase(bstar_llm_tokens_predicted_total[24h]))"),
    ("gpu_busy", "bstar_gpu_busy_percent"),
    ("gpu_temp", "max by (instance) (llamaswap_gpu_temperature_celsius)"),
    ("gpu_watts", "sum by (instance) (llamaswap_gpu_power_draw_watts)"),
    ("gpu_used", "bstar_gpu_memory_used_bytes"),
    ("gpu_limit", "bstar_gpu_memory_limit_bytes"),
    ("boot", "node_boot_time_seconds"),
    ("exporter_age", "time() - bstar_exporter_last_run_seconds"),
]
# The last hour, one point a minute, for the sparklines.
SERIES = [
    ("gen", "sum by (instance) (rate(bstar_llm_tokens_predicted_total[2m]))"),
    ("watts", "sum by (instance) (llamaswap_gpu_power_draw_watts)"),
    ("gpu", "bstar_gpu_memory_used_bytes"),
]
SPAN, STEP = 3600, 60


def metrics():
    """What Prometheus knows that the hub can't see itself: speeds, requests, power, versions, backups."""
    out = {"ok": True, "t": int(time.time()), "box": {}, "targets": [], "bench": {}, "backup": {}}
    box = lambda m: out["box"].setdefault(box_of(m), {})
    for key, q in PER_BOX:
        for r in pq(q):
            box(r["metric"])[key] = num(r["value"][1])
    for key, q in (("speed", "bstar_llm_predicted_tokens_seconds"), ("kv", "bstar_llm_kv_cache_usage_ratio"),
                   ("busy", "bstar_llm_requests_processing")):
        for r in pq(q):
            box(r["metric"]).setdefault(key, {})[r["metric"].get("model", "")] = num(r["value"][1])
    for r in pq("bstar_version_info"):
        box(r["metric"]).setdefault("versions", {})[r["metric"].get("component", "")] = r["metric"].get("version", "")
    out["targets"] = [{"job": r["metric"].get("job"), "instance": r["metric"].get("instance"), "up": r["value"][1] == "1"}
                      for r in pq("up")]
    for r in pq("avg by (model, phase) (bstar_bench_tokens_per_second)"):
        out["bench"].setdefault(r["metric"].get("model", ""), {})[r["metric"].get("phase", "")] = num(r["value"][1])
    for key, q in (("ts", "bstar_backup_last_success_timestamp_seconds"), ("bytes", "bstar_backup_bytes")):
        for r in pq(q):
            out["backup"][key] = num(r["value"][1])
    return out


def series():
    end = int(time.time()) // STEP * STEP
    start = end - SPAN
    out = {"start": start, "step": STEP}
    for key, q in SERIES:
        res = get_json(f"{PROM}/api/v1/query_range?" + urllib.parse.urlencode(
            {"query": q, "start": start, "end": end, "step": STEP}), 6)["data"]["result"]
        for r in res:
            pts = [None] * (SPAN // STEP + 1)
            for t, v in r["values"]:
                i = round((float(t) - start) / STEP)
                if 0 <= i < len(pts):
                    pts[i] = num(v)
            out.setdefault(key, {})[box_of(r["metric"])] = pts
    return out


def collect_prom():
    n = 0
    while True:
        try:
            m = metrics()
            if n % 3 == 0 or "series" not in (SNAP["prom"] or {}):
                m["series"] = series()
            else:
                m["series"] = SNAP["prom"]["series"]
            SNAP["prom"] = m
        except Exception as e:
            if SNAP["prom"]:
                SNAP["prom"]["ok"] = False
            else:
                SNAP["prom"] = {"ok": False, "error": str(e)}
            print("hub: prometheus:", e, flush=True)
        n += 1
        time.sleep(10)


def collect_local():
    while True:
        try:
            SNAP["local"] = local()
            SNAP["nas"] = tcp(NAS_HOST, 5000) if NAS_HOST else None
        except Exception as e:
            print("hub: local status failed:", e, flush=True)
        time.sleep(3)


def collect_peer():
    name, url = PEER.split("=", 1)
    while True:
        try:
            SNAP["peer"], SNAP["peer_t"] = get_json(url.rstrip("/") + "/api/local", 6), time.time()
        except Exception as e:
            SNAP["peer_err"] = str(e)
        time.sleep(3)


def status():
    boxes = {BOX: SNAP["local"] or local()}
    if "=" in PEER:
        name = PEER.split("=", 1)[0]
        fresh = SNAP["peer"] and time.time() - SNAP["peer_t"] < 20
        boxes[name] = SNAP["peer"] if fresh else {"box": name, "down": True, "error": SNAP["peer_err"]}
    peer_age = int(time.time() - SNAP["peer_t"]) if SNAP["peer_t"] else None
    return {"self": BOX, "boxes": boxes, "nas": SNAP["nas"], "nas_host": NAS_HOST, "time": int(time.time()),
            "peer_age": peer_age, "prom": SNAP["prom"], "images_exclusive": IMAGES_EXCLUSIVE}


# The same facts as tools for the chat page (Open WebUI connects to /mcp as an MCP server), so a
# model can answer "what's loaded?" or "is castor busy?". MCP's Streamable HTTP transport, the
# plain-JSON half of it: each POST carries one JSON-RPC message and gets one JSON answer.
SERVICES = {3000: "chat page (Open WebUI)", 3001: "Grafana", 4000: "LiteLLM gateway", 8080: "llama-swap",
            8090: "model fetcher", 9090: "Prometheus"}     # 8081, the cluster model, is "cluster mode"
TOOLS = [
    {"name": "lab_status",
     "description": "Live status of the Binary Star home lab (castor and pollux): whether each box is up, the models "
                    "loaded on it, GPU memory in use, free disk, cluster mode, model downloads, and which services are up.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_models",
     "description": "Every model the lab serves: its API id, name, what it is for, context length, which box serves it "
                    "and whether it is loaded now. Loading a model that isn't loaded takes 5-60 seconds.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def lab_status():
    st, lines = status(), []
    for name, b in st["boxes"].items():
        if b.get("down"):
            lines.append(f"{name}: no answer ({b.get('error', '')})")
            continue
        names = {m["id"]: m["name"] for m in b.get("models", [])}
        lines.append(f"{name}: up")
        lines.append("  loaded: " + (", ".join(f"{i} ({names.get(i, i)})" for i in b.get("loaded", [])) or "nothing"))
        if b.get("gpu_total"):
            lines.append(f"  GPU memory: {b['gpu_used'] / GiB:.0f} of {b['gpu_total'] / GiB:.0f} GiB in use")
        if b.get("disk_size"):
            lines.append(f"  model disk: {b['disk_free'] / GiB:.0f} GiB free of {b['disk_size'] / GiB:.0f}")
        lines.append("  cluster mode: " + ("on" if b.get("cluster") else "off"))
        u = b.get("updates")
        if u:
            lines.append(f"  updates: {u['security']} security and {u['other']} other Ubuntu updates waiting"
                         + (", reboot needed" if u["reboot"] else "") + (f", {u['firmware']} firmware" if u["firmware"] else "")
                         + f"; {u['images']} images with a newer build; fixable vulnerabilities: {u['critical']} critical, {u['high']} high")
        for d in b.get("downloads", []):
            lines.append(f"  downloading {d['model']}: {d['have'] / GiB:.1f} of {d['total'] / GiB:.1f} GiB ({d['status']})")
        ports = b.get("ports", {})
        lines.append("  services: " + ", ".join(f"{SERVICES[int(p)]} {'up' if up else 'DOWN'}"
                                               for p, up in ports.items() if int(p) in SERVICES))
    if st["nas"] is not None:
        lines.append("NAS: " + ("up" if st["nas"] else "no answer"))
    return "\n".join(lines)


def list_models():
    lines = []
    for name, b in status()["boxes"].items():
        if b.get("down"):
            lines.append(f"{name}: no answer, its models are unknown right now")
            continue
        for m in b.get("models", []):
            ctx = f", {m['ctx'] // 1024}k context" if m.get("ctx") else ""
            loaded = ", loaded" if m["id"] in b.get("loaded", []) else ""
            lines.append(f"{m['id']} on {name}{ctx}{loaded}: {m['name']}. {m['desc']}")
    return "\n".join(lines)


def mcp(msg):
    """One JSON-RPC message in, its answer out (None for a notification)."""
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "binarystar", "title": "Binary Star", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        fn = {"lab_status": lab_status, "list_models": list_models}.get(params.get("name"))
        if not fn:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"no tool {params.get('name')}"}}
        try:
            result = {"content": [{"type": "text", "text": fn()}], "isError": False}
        except Exception as e:
            result = {"content": [{"type": "text", "text": f"failed: {e}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def control(action, model):
    """Load or unload one of CONTROL on whichever box serves it. Loading returns at once and goes on in
    the background (it takes 10-40 s); the page shows "loading" until llama-swap reports it ready."""
    if model not in CONTROL or action not in ("load", "unload"):
        return 400, {"error": "only the image and video models can be loaded or unloaded here"}
    mine = {m["id"] for m in (SNAP["local"] or local()).get("models") or []}
    if model not in mine:
        if "=" not in PEER:
            return 404, {"error": f"{model} is not on this box"}
        req = urllib.request.Request(PEER.split("=", 1)[1].rstrip("/") + "/api/model", method="POST",
                                     data=json.dumps({"action": action, "model": model}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            out = r.status, json.load(r)
        try:     # this page shows the other box from SNAP["peer"]: refresh it now, not at the next poll
            SNAP["peer"], SNAP["peer_t"] = get_json(PEER.split("=", 1)[1].rstrip("/") + "/api/local", 6), time.time()
        except Exception:
            pass
        return out
    if action == "unload":
        PENDING.pop(model, None)
        req = urllib.request.Request(f"http://127.0.0.1:8080/api/models/unload/{model}", method="POST", data=b"")
        urllib.request.urlopen(req, timeout=30).read()
    else:
        PENDING[model] = time.time()

        def load():
            try:     # any request through /upstream/<model>/ makes llama-swap start it
                urllib.request.urlopen(f"http://127.0.0.1:8080/upstream/{model}/v1/models", timeout=600).read()
            except Exception as e:
                print(f"load {model}: {e}", flush=True)
            PENDING.pop(model, None)
        threading.Thread(target=load, daemon=True).start()
    SNAP["local"] = local()
    return 200, {"ok": True, "action": action, "model": model}


class Handler(http.server.BaseHTTPRequestHandler):
    # Keep connections open between requests: over a busy Wi-Fi each new connection costs a
    # full round trip (300 ms+). Every reply sets Content-Length, which HTTP/1.1 needs.
    protocol_version = "HTTP/1.1"
    timeout = 60          # close idle connections so they don't hold threads forever

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        data = body.encode() if isinstance(body, str) else body
        gz = len(data) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:     # /api/status is ~10 KB every 5 s; gzipped it is a quarter of that
            data = gzip.compress(data, 6)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.end_headers()
        self.wfile.write(data)

    def send_page(self):
        """The page with the latest status already in it, gzipped. The first paint then has the
        final layout: drawn empty and filled by a later fetch, the page grew by ~900 px and jumped."""
        snap = json.dumps(status()).replace("<", "\\u003c")    # no "</script>" inside the script
        data = PAGE.replace("/*STATUS*/null", snap, 1).encode()
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            data = gzip.compress(data, 6)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Vary", "Accept-Encoding")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path in ("/", "/index.html"):
                return self.send_page()
            if path == "/api/local":
                return self.send(200, json.dumps(SNAP["local"] or local()), "application/json")
            if path == "/api/status":
                return self.send(200, json.dumps(status()), "application/json")
            if path == "/mcp":     # no server-sent event stream: every answer comes back on its POST
                return self.send(405, "use POST", "text/plain")
            self.send(404, "not found", "text/plain")
        except Exception as e:
            self.send(500, json.dumps({"error": str(e)}), "application/json")

    def do_POST(self):
        if self.path.split("?")[0] == "/api/model":
            # JSON only: a web page elsewhere cannot send that here without a CORS preflight, which
            # this server does not answer, so only this page's own buttons get through.
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, json.dumps({"error": "send JSON"}), "application/json")
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                code, out = control(req.get("action"), req.get("model"))
            except Exception as e:
                code, out = 502, {"error": str(e)}
            return self.send(code, json.dumps(out), "application/json")
        if self.path.split("?")[0] != "/mcp":
            return self.send(404, "not found", "text/plain")
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
            out = [r for r in map(mcp, msg) if r] if isinstance(msg, list) else mcp(msg)
        except Exception as e:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}
        if not out:
            return self.send(202, "", "text/plain")
        self.send(200, json.dumps(out), "application/json")

    def do_DELETE(self):   # a client ending its session: there is none to end
        self.send(405, "no sessions", "text/plain")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Binary Star</title>
<!-- Chrome: paint nothing until the script below has drawn every section (no half-drawn first frame). -->
<link rel="expect" href="#drawn" blocking="render">
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='64' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%230B0D12'/%3E%3Cg transform='translate(6.00 12.59) scale(0.34667) translate(-26 -4)'%3E%3Cmask id='m' maskUnits='userSpaceOnUse' x='26' y='4' width='150' height='112'%3E%3Crect x='26' y='4' width='150' height='112' fill='%23fff'/%3E%3Ccircle cx='122' cy='60' r='44' fill='none' stroke='%23000' stroke-width='22'/%3E%3C/mask%3E%3Ccircle cx='78' cy='60' r='46' fill='%23F5A742' mask='url(%23m)'/%3E%3Ccircle cx='122' cy='60' r='44' fill='none' stroke='%238CCBFF' stroke-width='12'/%3E%3C/g%3E%3C/svg%3E">
<style>
/* Every row that holds a live value has a fixed height, and updates change text in place, so nothing
   on the page moves when a value changes. Until the script has drawn, the page stays hidden. */
:root{--bg:#F6F5F2;--surface:#FFFFFF;--sunken:#F0EFEB;--line:#E7E5E0;--line2:#D6D3CC;--text:#2B2F33;--muted:#73716B;--faint:#A9A69F;--ink:#111214;
--ok:#2E7D4B;--okbg:#E7F2EA;--warn:#9A6200;--warnbg:#FBF0D6;--crit:#B3372E;--critbg:#FBE8E6;--info:#1F6C9F;--infobg:#E3F0FA;
--pollux:#E08A1E;--castor:#2B7BD0;--bar:#2B2F33;--flow:#2E7D4B;
--sans:-apple-system,BlinkMacSystemFont,"SF Pro Text","Inter","Helvetica Neue",Helvetica,Arial,sans-serif;
--serif:"New York","Iowan Old Style",Charter,Georgia,serif;--mono:"SF Mono",ui-monospace,"JetBrains Mono",Menlo,Consolas,monospace}
@media(prefers-color-scheme:dark){:root{--bg:#0B0D12;--surface:#12151C;--sunken:#0E1117;--line:#212631;--line2:#2D3341;--text:#C7CCD6;--muted:#8A92A3;--faint:#566072;--ink:#F1F3F7;
--ok:#5CC285;--okbg:rgba(92,194,133,.12);--warn:#E3B04B;--warnbg:rgba(227,176,75,.13);--crit:#F07A6E;--critbg:rgba(240,122,110,.13);--info:#72B7F0;--infobg:rgba(114,183,240,.12);
--pollux:#F5A742;--castor:#8CCBFF;--bar:#C7CCD6;--flow:#5CC285}}
*{box-sizing:border-box}
html{-webkit-font-smoothing:antialiased;scrollbar-gutter:stable;background:var(--bg)}
html:not(.drawn) main{visibility:hidden}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 var(--sans);font-variant-numeric:tabular-nums}
main{max-width:1280px;margin:0 auto;padding:28px 28px 72px}
a{color:inherit}
.mono{font-family:var(--mono);font-size:12.5px}
.muted{color:var(--muted)}.faint{color:var(--faint)}
.ell{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}

/* Header */
header{display:grid;grid-template-columns:auto 1fr auto;align-items:center;gap:20px;height:64px}
.brand{display:flex;align-items:center;gap:14px}
.brand h1{font:400 30px/1 var(--serif);letter-spacing:-.025em;margin:0;color:var(--ink);white-space:nowrap}
.brand .sub{color:var(--muted);font-size:13px;white-space:nowrap}
.hstat{display:flex;align-items:center;justify-content:flex-end;gap:16px;white-space:nowrap}
.verdict{display:inline-flex;align-items:center;gap:8px;height:30px;padding:0 13px;border-radius:999px;font-weight:600;font-size:13px;min-width:188px;justify-content:center}
.verdict i{width:8px;height:8px;border-radius:50%;background:currentColor;flex:none}
.v-ok{background:var(--okbg);color:var(--ok)}.v-warn{background:var(--warnbg);color:var(--warn)}.v-crit{background:var(--critbg);color:var(--crit)}
.live{font:12px var(--mono);color:var(--muted);text-align:right;line-height:1.35;width:178px}
.live b{font-weight:500;color:var(--text)}
.pulse{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--ok);margin-right:6px;vertical-align:1px}
.pulse.stale{background:var(--warn)}

/* What needs attention: one line, fixed height; more issues scroll sideways */
.attn{height:40px;margin:14px 0 22px;display:flex;align-items:center;gap:8px;overflow-x:auto;overflow-y:hidden;white-space:nowrap;scrollbar-width:none;
 border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.attn::-webkit-scrollbar{display:none}
.attn .lbl{font:600 11px var(--sans);letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-right:6px;flex:none}
.chip{display:inline-flex;align-items:center;gap:6px;height:24px;padding:0 10px;border-radius:6px;font-size:12.5px;font-weight:500;flex:none}
.chip i{width:6px;height:6px;border-radius:50%;background:currentColor}
.c-crit{background:var(--critbg);color:var(--crit)}.c-warn{background:var(--warnbg);color:var(--warn)}.c-info{background:var(--infobg);color:var(--info)}.c-ok{background:var(--okbg);color:var(--ok)}.c-off{background:var(--sunken);color:var(--muted)}

/* Sections */
h2{font:600 11px/1 var(--sans);letter-spacing:.09em;text-transform:uppercase;color:var(--muted);margin:0}
.sec{margin-top:34px}
.sech{display:flex;justify-content:space-between;align-items:baseline;gap:16px;margin-bottom:12px;height:16px}
.sech .meta{font-size:12.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card{background:var(--surface);border:1px solid var(--line);border-radius:10px}
.grid{display:grid;gap:14px}

/* KPI tiles */
.kpis{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:14px}
.kpi{height:126px;padding:14px 16px 12px;display:flex;flex-direction:column;overflow:hidden}
.kpi .k{font-size:12px;color:var(--muted);height:18px}
.kpi .v{font:500 26px/1.15 var(--mono);color:var(--ink);letter-spacing:-.02em;height:32px;white-space:nowrap;overflow:hidden}
.kpi .v small{font:500 13px var(--mono);color:var(--muted);letter-spacing:0;margin-left:4px}
.kpi .s{font-size:12px;color:var(--muted);height:18px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kpi .viz{margin-top:auto;height:33px}
.kpi .viz svg{display:block;width:100%;height:30px}
.mini{display:grid;grid-template-columns:44px 1fr 52px;align-items:center;gap:8px;height:15px;font:11.5px var(--mono);color:var(--muted)}
.note{height:30px;display:flex;align-items:flex-end;font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mini .bar{height:5px}

/* Meters and sparklines */
.bar{height:6px;background:var(--line);border-radius:3px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--bar);border-radius:3px;transition:width .5s cubic-bezier(.16,1,.3,1)}
.bar.pollux i{background:var(--pollux)}.bar.castor i{background:var(--castor)}
.bar.hi i{background:var(--warn)}.bar.full i{background:var(--crit)}
.spark path.l{fill:none;stroke-width:1.5;vector-effect:non-scaling-stroke}
.spark path.a{opacity:.12}
.spark .castor{stroke:var(--castor);fill:var(--castor)}.spark .pollux{stroke:var(--pollux);fill:var(--pollux)}
.spark .none{stroke:var(--line2);stroke-dasharray:2 3}

/* Diagram */
.diagram{padding:6px 6px 2px;overflow-x:auto}
.diagram svg{display:block;width:100%;min-width:900px;height:auto}
.dg text{font-family:var(--sans)}
.dg .lane rect.bg{fill:var(--sunken);stroke:var(--line)}
.dg .lane rect.tab{opacity:.9}
.dg .lane.pollux rect.tab{fill:var(--pollux)}.dg .lane.castor rect.tab{fill:var(--castor)}
.dg .halo{paint-order:stroke;stroke:var(--sunken);stroke-width:7px;stroke-linejoin:round}
.dg .lt{font-weight:600;font-size:15px;fill:var(--ink)}.dg .lr{font-size:12px;fill:var(--muted)}
.dg .n rect.box{fill:var(--surface);stroke:var(--line2);stroke-width:1}
.dg .n .t{font-weight:600;font-size:13px;fill:var(--ink)}
.dg .n .s{font-family:var(--mono);font-size:10.5px;fill:var(--muted)}
.dg .n circle.st{fill:var(--faint)}
.dg .n[data-st=up] circle.st{fill:var(--ok)}
.dg .n[data-st=down] rect.box{stroke:var(--crit);stroke-width:1.5}
.dg .n[data-st=down] circle.st{fill:var(--crit)}
.dg .n[data-st=off]{opacity:.5}.dg .n[data-st=off] rect.box{stroke-dasharray:4 3}
.dg .n[data-st=ext] rect.box{fill:transparent;stroke-dasharray:4 3}
.dg .n[data-st=ext] circle.st{display:none}
.dg a .n:hover rect.box{stroke:var(--ink)}
.dg .e{fill:none;stroke:var(--line2);stroke-width:1.5}
.dg .e.req{marker-end:url(#arw)}
.dg .e.scrape{stroke-dasharray:2 4;marker-end:url(#arw)}
.dg .e.on{stroke:var(--flow);stroke-width:2;stroke-dasharray:7 6;animation:flow .8s linear infinite;marker-end:url(#arwon)}
@keyframes flow{to{stroke-dashoffset:-13}}
.dg .link line{stroke:var(--line2);stroke-width:1}
.dg .link rect{fill:var(--bg);stroke:var(--line2)}
.dg .link text{font-family:var(--mono);font-size:11px;fill:var(--muted)}
.dg .d1{font-size:12.5px;font-weight:600}.dg .d2{font-family:var(--mono);font-size:11px;fill:var(--muted)}
.dg .gen{fill:var(--ok)}.dg .idle{fill:var(--muted)}.dg .bad{fill:var(--crit)}.dg .ld{fill:var(--warn)}
.dg .mh{font-weight:600;font-size:12px;fill:var(--ink)}.dg .mhr{font-family:var(--mono);font-size:11px;fill:var(--muted)}
.dg .mid{font-family:var(--mono);font-size:12px;fill:var(--ink)}.dg .meng{font-size:11.5px;fill:var(--muted)}
.dg .mspd{font-family:var(--mono);font-size:11.5px;fill:var(--text)}
.dg .mdot.pollux{fill:var(--pollux)}.dg .mdot.castor{fill:var(--castor)}
.dg .rule{stroke:var(--line)}
.dg .lg text{font-size:11.5px;fill:var(--muted)}
@media(prefers-reduced-motion:reduce){.dg .e.on{animation:none}}

/* Boxes */
.boxes{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.boxes>*,.ops>*,.kpis>*{min-width:0}
.bx{padding:6px 20px 8px}
.bxh{display:flex;align-items:center;justify-content:space-between;height:58px;gap:12px}
.bxh .nm{display:flex;align-items:center;gap:11px;min-width:0}
.bxh h3{font:400 24px/1 var(--serif);letter-spacing:-.02em;margin:0;color:var(--ink)}
.bxh .role{font-size:12.5px;color:var(--muted)}
.bxh .rt{display:flex;align-items:center;gap:10px;font:12px var(--mono);color:var(--muted);white-space:nowrap}
.kv{display:grid;grid-template-columns:104px minmax(0,1fr) 128px;align-items:center;gap:14px;height:48px;border-top:1px solid var(--line)}
.kv .k{color:var(--muted);font-size:13px}
.kv .v{min-width:0}
.kv .v .top{display:flex;justify-content:space-between;gap:10px;font-size:13px;white-space:nowrap;margin-bottom:5px}
.kv .v .top span:last-child{color:var(--muted);font:12px var(--mono)}
.kv .x{height:30px}.kv .x svg{width:128px;height:30px;display:block}
.kv .one{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13px}
.kv .tags{display:flex;gap:6px;overflow:hidden;white-space:nowrap}
.kv .tags .chip{height:22px;font-size:12px}
.mk{flex:none}.mk.pollux{color:var(--pollux)}.mk.castor{color:var(--castor)}.mk.idle{opacity:.45}.mk.down{color:var(--faint)}

/* Tables built from fixed-height grid rows */
.tbl{overflow-x:auto}
.tr{display:grid;align-items:center;gap:14px;padding:0 18px;border-top:1px solid var(--line);min-width:860px}
.tr.th{height:36px;border-top:0;font:600 11px var(--sans);letter-spacing:.07em;text-transform:uppercase;color:var(--muted)}
.models .tr{grid-template-columns:14px minmax(0,2.1fr) minmax(0,1.9fr) 74px 64px 84px 88px 76px}
.models .tr:not(.th){height:58px;cursor:pointer}
.models .tr.sel{background:var(--sunken);box-shadow:inset 3px 0 0 var(--ink)}
.models .tr:not(.th):hover{background:var(--sunken)}
.nm2 b{display:block;font-weight:600;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nm2 .cap{font:500 11px var(--sans);font-style:normal;color:var(--faint);margin-left:8px}
.nm2 span{display:block;font-size:12.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.idc{display:flex;align-items:center;gap:8px;min-width:0}
.idc code{font:12px var(--mono);color:var(--text);background:var(--sunken);border:1px solid var(--line);border-radius:5px;padding:2px 6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.boxc{display:flex;align-items:center;gap:7px;font-size:13px}
.r{text-align:right}
.st{display:inline-flex;align-items:center;justify-content:center;height:22px;width:84px;border-radius:6px;font-size:12px;font-weight:500}
.sd{width:8px;height:8px;border-radius:50%;background:var(--line2)}
.sd.on{background:var(--ok)}.sd.ld{background:var(--warn)}.sd.down{background:var(--crit)}
button.lnk{font:500 12.5px var(--sans);color:var(--muted);background:none;border:0;padding:0;cursor:pointer;white-space:nowrap}
button.lnk:hover{color:var(--ink)}button.lnk:disabled{cursor:default;color:var(--faint)}
button.act{font:500 12px var(--sans);color:var(--ink);background:var(--surface);border:1px solid var(--line2);border-radius:6px;height:26px;width:72px;cursor:pointer}
button.act:hover{border-color:var(--ink)}button.act:disabled{color:var(--faint);border-color:var(--line);cursor:default}
.call{display:grid;grid-template-columns:260px minmax(0,1fr);border-top:1px solid var(--line);height:216px}
.call>*{min-width:0;overflow:hidden}
.call .ci{padding:16px 18px;border-right:1px solid var(--line);font-size:13px}
.call .ci b{display:block;color:var(--ink);font-weight:600;margin-bottom:4px}
.call .ci p{margin:0 0 8px;color:var(--muted)}
.call .ci code{font:12px var(--mono);background:var(--sunken);border:1px solid var(--line);border-radius:4px;padding:1px 5px;color:var(--text)}
.tabs{display:flex;gap:2px;padding:10px 14px 0;height:42px}
.tabs button{font:500 12.5px var(--sans);background:none;border:0;padding:6px 10px;border-radius:6px;color:var(--muted);cursor:pointer}
.tabs button.on{background:var(--sunken);color:var(--ink)}
.tabs .sp{flex:1}
pre.code{margin:0;height:156px;overflow:auto;padding:8px 18px 16px;font:12.5px/1.6 var(--mono);color:var(--text);white-space:pre}
.eps .tr{grid-template-columns:14px minmax(0,1fr) minmax(0,1.8fr) 76px minmax(0,1.5fr) 166px 70px 44px}
.eps .tr:not(.th){height:50px}
.eps a{font-weight:600;color:var(--ink);text-decoration:none}.eps a:hover{text-decoration:underline}
.reach{font-size:12.5px;color:var(--muted);white-space:nowrap}
.auth{font-size:12px;font-weight:500;padding:3px 8px;border-radius:5px;white-space:nowrap}
.a-login{background:var(--okbg);color:var(--ok)}.a-key{background:var(--infobg);color:var(--info)}.a-none{background:var(--warnbg);color:var(--warn)}

/* Ops */
.ops{display:grid;grid-template-columns:1.2fr 1fr;gap:14px}
.hy .tr{grid-template-columns:minmax(0,1.3fr) minmax(0,1fr) minmax(0,1fr);min-width:0;height:40px}
.hy .tr.th{height:36px}
.hy .tr div:first-child{color:var(--muted);font-size:13px}
.hy .tr div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13px}
.hy .bad{color:var(--crit);font-weight:500}.hy .hm{color:var(--warn);font-weight:500}.hy .good{color:var(--ok)}
.vs .tr{grid-template-columns:minmax(0,1fr) minmax(0,1.3fr) minmax(0,1.3fr);min-width:0;height:36px}
.vs .tr div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.vs .diff{color:var(--warn)}
.cmds .tr{grid-template-columns:minmax(0,1.25fr) minmax(0,2fr) 84px;min-width:0;height:auto;min-height:46px;padding-top:8px;padding-bottom:8px}
.cmds kbd{font:12.5px var(--mono);color:var(--ink);background:var(--sunken);border:1px solid var(--line);border-radius:5px;padding:3px 7px;white-space:nowrap;cursor:pointer}
.cmds .where{font:600 10.5px var(--sans);letter-spacing:.06em;text-transform:uppercase;color:var(--muted);text-align:right}
footer{margin-top:40px;padding-top:16px;border-top:1px solid var(--line);color:var(--muted);font-size:12.5px;display:flex;justify-content:space-between;gap:20px}

/* The header mark plays the start of the intro (assets/logo/animated/intro-on-light.svg) once. */
.ix-a{animation-duration:8s;animation-iteration-count:1;animation-fill-mode:both}.ix-all{animation-name:ix-all}@keyframes ix-all{0%{opacity:0}5%{opacity:1}}.ix-orbit{animation-name:ix-orbit}@keyframes ix-orbit{0%{transform:translate(100px,60px) rotate(-300deg) translate(-100px,-60px);animation-timing-function:cubic-bezier(.3,.15,.25,1)}44%,100%{transform:translate(100px,60px) rotate(0deg) translate(-100px,-60px)}}.ix-pol{animation-name:ix-pol}@keyframes ix-pol{0%{transform:translate(-48px,0);animation-timing-function:cubic-bezier(.6,0,.3,1)}44%,100%{transform:translate(0,0)}}.ix-cas{animation-name:ix-cas}@keyframes ix-cas{0%{transform:translate(48px,0);animation-timing-function:cubic-bezier(.6,0,.3,1)}44%,100%{transform:translate(0,0)}}.ix-ring{stroke-width:6px;animation-name:ix-ring}@keyframes ix-ring{0%,40%{stroke-width:10px}50%,100%{stroke-width:6px}}.ix-hand{opacity:0;animation-name:ix-hand}@keyframes ix-hand{0%,43%{opacity:1;transform:translate(124px,0) scaleX(1) translate(-124px,0);animation-timing-function:cubic-bezier(.5,0,.75,0)}51%{opacity:1;transform:translate(124px,0) scaleX(0) translate(-124px,0)}52%,100%{opacity:0;transform:translate(124px,0) scaleX(0) translate(-124px,0)}}.ix-echo{opacity:0;animation-name:ix-echo}@keyframes ix-echo{0%,44%{opacity:0;transform:translate(122px,60px) scale(1) translate(-122px,-60px)}45%{opacity:.6}58%,100%{opacity:0;transform:translate(122px,60px) scale(1.5) translate(-122px,-60px)}}@media(prefers-reduced-motion:reduce){.ix-a{animation:none}}

@media(max-width:1180px){.kpis{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:980px){.boxes,.ops{grid-template-columns:1fr}.call{grid-template-columns:1fr;height:auto}.call .ci{height:190px}.call .ci{border-right:0;border-bottom:1px solid var(--line)}}
@media(max-width:720px){main{padding:18px 14px 56px}header{grid-template-columns:1fr;height:auto;row-gap:10px}.brand .sub{display:none}.hstat{justify-content:space-between}.live{width:auto}
 .sech .meta,.bxh .role{display:none}.verdict{min-width:0}
 .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.kv{grid-template-columns:92px minmax(0,1fr)}.kv .x{display:none}footer{flex-direction:column}}
</style></head><body><main>
<header>
 <div class="brand"><svg viewBox="26 4 150 112" width="44" height="33" aria-hidden="true" style="overflow:visible;flex:none"><g class="ix-a ix-all"><g class="ix-a ix-orbit"><g class="ix-a ix-pol"><path fill="#E08A1E" fill-rule="evenodd" d="M94.49 17.06A46 46 0 1 0 94.49 102.94A51 51 0 0 1 94.49 17.06ZM108.49 25.56A46 46 0 0 1 108.49 94.44A37 37 0 0 1 108.49 25.56Z"/></g><g class="ix-a ix-cas"><path class="ix-a ix-hand" fill="#2B7BD0" d="M110.91 27.86A46 46 0 0 1 110.91 92.14A34 34 0 0 1 110.91 27.86Z"/><circle class="ix-a ix-ring" cx="122" cy="60" r="44" fill="none" stroke="#2B7BD0"/></g></g><circle class="ix-a ix-echo" cx="122" cy="60" r="44" fill="none" stroke="#2B7BD0" stroke-width="1.5"/></g></svg>
  <div><h1>Binary Star</h1></div></div>
 <div class="brand"><span class="sub">Two MS-S1 MAX boxes, 2 × 128 GB unified memory, serving local models behind one API</span></div>
 <div class="hstat"><span class="verdict v-ok" id="verdict"><i></i><span id="verdict-t">All systems normal</span></span>
  <div class="live"><div><span class="pulse" id="pulse"></span><b id="clock">--:--:--</b></div><div id="age">served by …</div></div></div>
</header>
<div class="attn" id="attn"></div>

<div class="kpis" id="kpis"></div>

<section class="sec"><div class="sech"><h2>How a request flows</h2><span class="meta" id="dgmeta">Live: paths turn green while a box is writing tokens</span></div>
 <div class="card diagram" id="diagram"></div></section>

<section class="sec"><div class="sech"><h2>Boxes</h2><span class="meta">GPU memory is shared with the OS: 114 GiB of each box's 128 GB is the GPU's limit</span></div>
 <div class="boxes" id="boxes"></div></section>

<section class="sec"><div class="sech"><h2>Models</h2><span class="meta" id="mmeta"></span></div>
 <div class="card"><div class="tbl models" id="models"></div>
  <div class="call"><div class="ci" id="callinfo"></div>
   <div><div class="tabs" id="tabs"></div><pre class="code" id="code"></pre></div></div></div></section>

<section class="sec"><div class="sech"><h2>Endpoints</h2><span class="meta">The firewall lets the home network reach only pages with a login, the hub and ssh; everything else is Tailscale and the link only</span></div>
 <div class="card tbl eps" id="eps"></div></section>

<section class="sec ops">
 <div><div class="sech"><h2>Upkeep</h2><span class="meta" id="hymeta"></span></div><div class="card tbl hy" id="hygiene"></div></div>
 <div><div class="sech"><h2>Versions</h2><span class="meta">differences between the boxes in amber</span></div><div class="card tbl vs" id="versions"></div></div>
</section>

<section class="sec"><div class="sech"><h2>Runbook</h2><span class="meta">click a command to copy it</span></div><div class="card tbl cmds" id="cmds"></div></section>

<footer><span>Never forward any of these ports to the internet; reach the boxes from outside over Tailscale.</span><span id="foot"></span></footer>
</main>
<noscript><style>main{visibility:visible!important}</style></noscript>
<script>
// The hub writes its latest status in here, so the first frame is drawn with real data.
let ST=/*STATUS*/null;
const $=id=>document.getElementById(id);
const HOST=location.hostname;
const BOXES=['castor','pollux'];
const ROLE={castor:'Coding and agent models · cluster-mode head',pollux:'Chat, embeddings, images, video · gateway · monitoring'};
// Reach each box by the same kind of name this page was opened with: pollux.local, pollux (Tailscale), ...
function host(box){const m=HOST.match(/^(castor|pollux)(.*)$/);return m?box+m[2]:box+'.local'}
// The model servers, the Models page and Prometheus have no login, so the firewall (host/firewall.sh) keeps
// them to Tailscale and the link: from a .local page they open by the box's Tailscale name.
const TAILNET_ONLY=[8080,8081,8090,9090];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const GiB=2**30;
const gib=b=>b==null?'—':(b/GiB).toFixed(b>=100*GiB?0:1)+' GiB';
const gb=b=>b==null?'—':b>=1e12?(b/1e12).toFixed(2)+' TB':b>=1e9?(b/1e9).toFixed(b>=1e11?0:1)+' GB':b>=1e6?(b/1e6).toFixed(1)+' MB':Math.round(b/1e3)+' kB';
const tps=v=>v==null?'—':v>=100?Math.round(v)+'':v.toFixed(1);
const ago=s=>s==null?'—':s<60?Math.round(s)+' s':s<3600?Math.round(s/60)+' min':s<172800?(s/3600).toFixed(s<36000?1:0)+' h':Math.round(s/86400)+' d';
const upt=s=>s==null?'—':s<3600?Math.round(s/60)+' min':s<86400?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':Math.floor(s/86400)+' d '+Math.floor(s%86400/3600)+' h';
const cnt=(n,a,b)=>n+' '+(n===1?a:(b||a+'s'));
const pct=(a,b)=>a!=null&&b?Math.max(0,Math.min(100,100*a/b)):0;
// Only touch the DOM when the markup really changed: keeps hover, focus and running animations.
const SEEN={};function put(id,html){if(SEEN[id]===html)return;SEEN[id]=html;const el=$(id);if(el)el.innerHTML=html}
function setText(id,t){const el=$(id);if(el&&el.textContent!==t)el.textContent=t}

// Node marks (assets/logo/*-small-mono.svg): pollux is the disc split by the ring, castor the ring holding the sliver.
const MARK={pollux:{vb:"30 12 96 96",d:"M92.12 16.22A46 46 0 1 0 92.12 103.78A53 53 0 0 1 92.12 16.22ZM110.12 27.08A46 46 0 0 1 110.12 92.92A35 35 0 0 1 110.12 27.08Z"},castor:{vb:"70 9 104 104",d:"M71 60a51 51 0 1 0 102 0a51 51 0 1 0 -102 0ZM85 60a37 37 0 1 0 74 0a37 37 0 1 0 -74 0ZM113.12 30.3A46 46 0 0 1 113.12 89.7A31 31 0 0 1 113.12 30.3Z"}};
function mark(n,st,px){const m=MARK[n];return m?`<svg class="mk ${n} ${st||''}" viewBox="${m.vb}" width="${px}" height="${px}" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="${m.d}"/></svg>`:''}

// ---- Reading the status -------------------------------------------------------------------
const B=n=>(ST&&ST.boxes&&ST.boxes[n])||{down:true,error:'no answer yet'};
const PM=()=>(ST&&ST.prom)||{};
const PB=n=>((PM().box||{})[n])||{};
const isUp=n=>!B(n).down;
const uptime=n=>B(n).uptime??(PB(n).boot&&ST?ST.time-PB(n).boot:null);
function portUp(n,p){const b=B(n);return !b.down&&!!(b.ports&&b.ports[p])}
function gpu(n){const b=B(n),p=PB(n);return {used:b.gpu_used??p.gpu_used,total:b.gpu_total??p.gpu_limit}}

// Where every page and API lives. [name, what, box, port, path, auth, flags]
const EP=[
 ['Chat','Open WebUI: chat, web search, documents, voice, images, video','pollux',3000,'/','login'],
 ['Gateway API','OpenAI- and Anthropic-compatible; one key per app (make key APP=name)','pollux',4000,'/v1','API key',{nolink:1}],
 ['Gateway admin','LiteLLM: keys, spend and request logs','pollux',4000,'/ui','login'],
 ['Grafana','Dashboards over 90 days, email alerts','pollux',3001,'/d/binarystar','login'],
 ['llama-swap','castor\'s model server; its page shows what is loaded and the logs','castor',8080,'/ui','none'],
 ['llama-swap','pollux\'s model server','pollux',8080,'/ui','none'],
 ['Cluster mode','One huge model across both boxes, while switched on','castor',8081,'/','none',{optional:1}],
 ['Models page','The library on the NAS and both boxes; paste a Hugging Face link to download','pollux',8090,'/','none'],
 ['Models page','The same page, served by castor','castor',8090,'/','none'],
 ['Prometheus','Raw metrics behind Grafana, kept 90 days','pollux',9090,'/','none'],
 ['Hub MCP','lab_status and list_models tools for the chat page','pollux',80,'/mcp','none',{nolink:1,hub:1}],
 ['NAS','Synology DSM; models in /volume1/models, nightly backups','nas',5000,'/','login'],
 ['Tailscale','Machines, keys, SSH','ext','https://login.tailscale.com/admin/machines','','login'],
 ['Hugging Face','Tokens and gated-model licenses for the boxes\' account','ext','https://huggingface.co/settings/tokens','','login']];
function epUrl(e){if(e[2]==='ext')return e[3];
 const b=B(e[2]);if(e[3]===3000&&b.chat_https)return b.chat_https+e[4];   // the microphone works only on HTTPS
 if(e[2]==='nas'){return ST&&ST.nas_host?`http://${ST.nas_host}:5000/`:''}
 let h=host(e[2]);if(TAILNET_ONLY.includes(e[3])&&h.endsWith('.local'))h=e[2];
 return `http://${h}${e[3]===80?'':':'+e[3]}${e[4]}`}
function epState(e){if(e[2]==='ext')return 'ext';if(e[2]==='nas')return ST.nas==null?'ext':ST.nas?'up':'down';
 if(!isUp(e[2]))return 'down';if((e[6]||{}).hub)return 'up';return portUp(e[2],e[3])?'up':(e[6]||{}).optional?'off':'down'}
const epReach=e=>e[2]==='ext'?'internet':e[2]==='nas'?'home network':TAILNET_ONLY.includes(e[3])?'Tailscale, link':'home network, Tailscale';

// ---- What needs attention ------------------------------------------------------------------
function issues(){const out=[],add=(sev,text)=>out.push({sev,text}),pm=PM();
 for(const n of BOXES){const b=B(n);
  if(b.down){add('crit',`${n} is not answering`);continue}
  if(!b.llm&&!b.cluster)add('crit',`${n}: model server down`);
  const g=gpu(n);if(g.total&&g.used/g.total>.97)add('warn',`${n}: GPU memory ${Math.round(100*g.used/g.total)}% full`);
  if(b.disk_size&&b.disk_free/b.disk_size<.08)add('warn',`${n}: drive ${Math.round(100*(1-b.disk_free/b.disk_size))}% full`);
  const u=b.updates;if(u){if(u.critical)add('crit',`${n}: ${cnt(u.critical,'critical vulnerability','critical vulnerabilities')} with a fix`);
   if(u.security)add('warn',`${n}: ${cnt(u.security,'security update')} waiting`);if(u.reboot)add('info',`${n}: reboot needed`);
   if(u.checked&&ST.time-u.checked>3*3600)add('warn',`${n}: update check last ran ${ago(ST.time-u.checked)} ago`)}
  const q=PB(n).queued;if(q)add('info',`${n}: ${cnt(q,'request')} queued`);
  const ea=PB(n).exporter_age;if(ea!=null&&ea>300)add('warn',`${n}: exporter silent for ${ago(ea)}`)}
 for(const e of EP){const s=epState(e);if(s==='down'&&!(e[2]!=='nas'&&!isUp(e[2])))add(e[2]==='nas'?'warn':'crit',`${e[0]}${e[2]==='castor'||e[2]==='pollux'?' on '+e[2]:''} is down`)}
 if(!pm.ok)add('warn','Prometheus not answering: live numbers are stale');
 else{for(const t of pm.targets||[])if(!t.up&&t.job!=='cluster')add('warn',`Prometheus can't scrape ${t.instance}`);
  const bt=(pm.backup||{}).ts;if(bt&&ST.time-bt>36*3600)add('warn',`last backup ${ago(ST.time-bt)} ago`)}
 const order={crit:0,warn:1,info:2};return out.sort((a,b)=>order[a.sev]-order[b.sev])}
function drawAttention(){const is=issues(),worst=is.length?is[0].sev:'ok';
 const v=$('verdict');v.className='verdict v-'+(worst==='info'?'ok':worst);
 setText('verdict-t',is.filter(i=>i.sev!=='info').length?cnt(is.filter(i=>i.sev!=='info').length,'issue')+' need attention':'All systems normal');
 put('attn',`<span class="lbl">Attention</span>`+(is.length?is.map(i=>`<span class="chip c-${i.sev}"><i></i>${esc(i.text)}</span>`).join(''):
  `<span class="chip c-ok"><i></i>Nothing needs you: both boxes, every endpoint and the backups are fine</span>`))}

// ---- Sparklines ----------------------------------------------------------------------------
function spark(lines,w,h,max){// lines: [[cls, values]]; one shared scale
 const all=lines.flatMap(([,v])=>v||[]).filter(x=>x!=null);if(!all.length)return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path class="l none" d="M0 ${h-1}H${w}"/></svg>`;
 const top=Math.max(max||0,...all)||1;let out='';
 for(const [cls,v] of lines){if(!v||!v.length)continue;const dx=w/(v.length-1);let d='',a='',pen=false,first=null,last=null;
  v.forEach((y,i)=>{if(y==null){pen=false;return}const X=(i*dx).toFixed(1),Y=(h-1-(h-3)*y/top).toFixed(1);d+=(pen?'L':'M')+X+' '+Y;pen=true;if(first==null)first=X;last=X});
  if(first!=null)a=d.replace(/^M/,'M')+`L${last} ${h}L${first} ${h}Z`;
  out+=`<path class="a ${cls}" d="${a}"/><path class="l ${cls}" d="${d}"/>`}
 return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${out}</svg>`}
const SER=k=>((PM().series||{})[k])||{};

// ---- KPI tiles -----------------------------------------------------------------------------
function drawKpis(){const pm=PM();
 const eps=EP.filter(e=>e[2]!=='ext'&&!(e[6]||{}).optional&&!(e[2]==='nas'&&ST.nas==null)),upN=eps.filter(e=>epState(e)==='up').length;
 const gen=BOXES.reduce((a,n)=>a+(PB(n).gen_tps||0),0),pr=BOXES.reduce((a,n)=>a+(PB(n).prompt_tps||0),0);
 const t24=BOXES.reduce((a,n)=>a+(PB(n).tok24h||0),0),infl=BOXES.reduce((a,n)=>a+(PB(n).inflight||0),0),qd=BOXES.reduce((a,n)=>a+(PB(n).queued||0),0);
 const W=BOXES.reduce((a,n)=>a+(PB(n).gpu_watts||0),0),bk=pm.backup||{};
 const memRow=n=>{const g=gpu(n),p=pct(g.used,g.total);return `<div class="mini"><span>${n}</span><div class="bar ${n}${p>95?' full':p>85?' hi':''}"><i style="width:${p.toFixed(1)}%"></i></div><span class="r">${g.used!=null?Math.round(g.used/GiB):'—'}/${g.total?Math.round(g.total/GiB):'—'}</span></div>`};
 const t24s=t24>=1e6?(t24/1e6).toFixed(2)+'M':t24>=1e3?(t24/1e3).toFixed(1)+'k':Math.round(t24)+'';
 const tg=(pm.targets||[]),note=t=>`<div class="note">${t}</div>`;
 const tiles=[
  ['Health',`${upN}<small>/ ${eps.length} up</small>`,`${BOXES.filter(isUp).length} of 2 boxes${ST.nas==null?'':' · NAS '+(ST.nas?'up':'down')}`,
   note(pm.ok?`${tg.filter(t=>t.up).length} of ${tg.length} scrape targets up`:'Prometheus not answering')],
  ['Writing now',`${tps(gen)}<small>tok/s</small>`,`${t24s} tokens in 24 h`,spark(BOXES.map(n=>[n,SER('gen')[n]]),200,30)],
  ['Requests',`${infl}<small>running</small>`,`${qd} queued`,note(BOXES.map(n=>`${n} ${PB(n).inflight||0}`).join(' · '))],
  ['GPU memory',`${gib(BOXES.reduce((a,n)=>a+(gpu(n).used||0),0))}`,`of ${gib(BOXES.reduce((a,n)=>a+(gpu(n).total||0),0))}`,
   `<div style="display:grid;gap:3px">${memRow('castor')}${memRow('pollux')}</div>`],
  ['GPU power',`${Math.round(W)}<small>W</small>`,BOXES.map(n=>`${n} ${PB(n).gpu_temp!=null?Math.round(PB(n).gpu_temp)+' °C':'—'}`).join(' · '),
   spark(BOXES.map(n=>[n,SER('watts')[n]]),200,30)],
  ['Last backup',bk.ts?`${ago(ST.time-bk.ts)}<small>ago</small>`:'—',bk.ts?`${gb(bk.bytes)} to the NAS`:'none recorded yet',note('nightly · keeps 14')]];
 put('kpis',tiles.map(([k,v,s,viz])=>`<div class="card kpi"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s}</div><div class="viz">${viz}</div></div>`).join(''))}

// ---- Diagram -------------------------------------------------------------------------------
// Two lanes, one per box. Requests go left to right: client, gateway, llama-swap, the models in memory.
const LP=20,LC=330;    // the top of pollux's and castor's lane
const N=[
 {id:'browser',x:16,y:LP+42,w:150,h:56,t:'Browser',s:'chat · hub · Grafana',ext:1},
 {id:'apps',x:16,y:LP+122,w:150,h:56,t:'Apps and agents',s:'API, own key each',ext:1},
 {id:'owui',x:236,y:LP+42,w:170,h:56,t:'Open WebUI',s:':3000 · chat page',box:'pollux',port:3000,ep:0},
 {id:'litellm',x:236,y:LP+122,w:170,h:56,t:'LiteLLM gateway',s:':4000 · keys · logs',box:'pollux',port:4000,ep:2},
 {id:'swap-pollux',x:446,y:LP+42,w:170,h:150,t:'llama-swap',s:':8080 · loads on demand',box:'pollux',port:8080,ep:5,swap:'pollux'},
 {id:'hub-pollux',x:236,y:LP+218,w:172,h:52,t:'Hub',s:':80 · status · MCP tools',box:'pollux',hub:1},
 {id:'prom',x:426,y:LP+218,w:172,h:52,t:'Prometheus',s:':9090 · scrapes both',box:'pollux',port:9090,ep:9},
 {id:'graf',x:616,y:LP+218,w:172,h:52,t:'Grafana',s:':3001 · email alerts',box:'pollux',port:3001,ep:3},
 {id:'fetch-pollux',x:806,y:LP+218,w:172,h:52,t:'Models page',s:':8090 · HF ↔ disk ↔ NAS',box:'pollux',port:8090,ep:7},
 {id:'backup',x:996,y:LP+218,w:172,h:52,t:'Backups',s:'nightly → NAS',backup:1},
 {id:'cluster',x:236,y:LC+42,w:170,h:56,t:'Cluster mode',s:':8081 · off until needed',box:'castor',port:8081,ep:6,optional:1},
 {id:'swap-castor',x:446,y:LC+42,w:170,h:150,t:'llama-swap',s:':8080 · one model at a time',box:'castor',port:8080,ep:4,swap:'castor'},
 {id:'hub-castor',x:236,y:LC+218,w:172,h:52,t:'Hub',s:':80 · status',box:'castor',hub:1},
 {id:'fetch-castor',x:426,y:LC+218,w:172,h:52,t:'Models page',s:':8090 · HF ↔ disk ↔ NAS',box:'castor',port:8090,ep:8}];
const E=[ // [id, path, kind, lights up while ...]
 ['browser-owui',`M166 ${LP+70}H234`,'req','any'],
 ['apps-litellm',`M166 ${LP+150}H234`,'req','any'],
 ['owui-litellm',`M321 ${LP+98}V${LP+120}`,'req','any'],
 ['litellm-pollux',`M406 ${LP+150}H444`,'req','pollux'],
 ['litellm-castor',`M406 ${LP+166}H417V${LC+100}H444`,'req','castor'],
 ['litellm-cluster',`M417 ${LP+166}V${LC+70}H408`,'req','cluster'],
 ['pollux-mem',`M616 ${LP+117}H654`,'req','pollux'],
 ['castor-mem',`M616 ${LC+117}H654`,'req','castor'],
 ['prom-pollux',`M512 ${LP+218}V${LP+194}`,'scrape'],
 ['prom-castor',`M540 ${LP+270}V${LC+40}`,'scrape'],
 ['graf-prom',`M616 ${LP+244}H600`,'scrape']];
function nodeState(n){if(n.ext)return 'ext';
 if(n.backup){const t=(PM().backup||{}).ts;return !t?'off':ST.time-t<36*3600?'up':'down'}
 if(!isUp(n.box))return 'down';if(n.hub)return 'up';
 if(n.swap)return B(n.box).llm?'up':B(n.box).cluster?'off':'down';
 return portUp(n.box,n.port)?'up':n.optional?'off':'down'}
function nodeUrl(n){if(n.ep!=null)return epUrl(EP[n.ep]);if(n.hub)return `http://${host(n.box)}/`;return ''}
function drawDiagramOnce(){
 const lane=(n,y)=>`<g class="lane ${n}"><rect class="bg" x="218" y="${y}" width="966" height="286" rx="12"/><rect class="tab" x="218" y="${y+14}" width="3" height="40" rx="1.5"/></g>`;
 const label=(n,y)=>`<g class="lane ${n}"><text class="lt halo" x="236" y="${y+28}">${n}</text><text class="lr halo" x="${n==='pollux'?288:286}" y="${y+28}">${ROLE[n]}</text></g>`;
 const node=n=>{const u=nodeUrl(n),inner=`<g class="n" id="n-${n.id}" data-st="${nodeState(n)}"><title>${esc(n.t)}${u?' · '+esc(u):''}</title>
  <rect class="box" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="8"/><circle class="st" cx="${n.x+n.w-14}" cy="${n.y+17}" r="4"/>
  <text class="t" x="${n.x+14}" y="${n.y+23}">${esc(n.t)}</text><text class="s" x="${n.x+14}" y="${n.y+40}">${esc(n.s)}</text>
  ${n.swap?`<g id="dsw-${n.swap}"></g>`:''}</g>`;return u?`<a href="${esc(u)}" target="_blank" rel="noopener">${inner}</a>`:inner};
 const mem=(box,y)=>`<g><rect x="656" y="${y}" width="512" height="150" rx="8" fill="var(--surface)" stroke="var(--line2)"/><g id="dmem-${box}"></g></g>`;
 $('diagram').innerHTML=`<svg class="dg" viewBox="0 0 1200 624" role="img" aria-label="How a request flows through Binary Star">
 <defs><marker id="arw" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--line2)"/></marker>
  <marker id="arwon" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--flow)"/></marker></defs>
 <rect x="182" y="34" width="22" height="556" rx="6" fill="var(--sunken)" stroke="var(--line)"/>
 <text transform="translate(197 312) rotate(-90)" text-anchor="middle" font-size="11" fill="var(--muted)" font-family="var(--mono)">home network · Tailscale · firewall</text>
 ${lane('pollux',LP)}${lane('castor',LC)}
 <g class="link"><line x1="218" y1="${LP+297}" x2="1184" y2="${LP+297}"/><line x1="218" y1="${LP+299}" x2="1184" y2="${LP+299}"/>
  <rect x="676" y="${LP+287}" width="400" height="22" rx="11"/><text x="876" y="${LP+302}" text-anchor="middle">10 GbE direct link · 10.77.0.0/30 · jumbo frames</text></g>
 ${E.map(([id,d,k])=>`<path class="e ${k}" id="e-${id}" d="${d}"/>`).join('')}
 ${label('pollux',LP)}${label('castor',LC)}
 ${N.map(node).join('')}
 ${mem('pollux',LP+42)}${mem('castor',LC+42)}
 <g class="lg" transform="translate(640 ${LC+236})"><path class="e req" d="M0 4H34" style="stroke:var(--line2)" marker-end="url(#arw)"/><text x="44" y="8">request</text>
  <path class="e scrape" d="M110 4H144" marker-end="url(#arw)"/><text x="154" y="8">metrics scrape</text>
  <path class="e on" d="M262 4H296" style="animation:none"/><text x="306" y="8">tokens flowing now</text>
  <rect x="0" y="24" width="34" height="14" rx="4" fill="none" stroke="var(--line2)" stroke-dasharray="4 3"/><text x="44" y="35">outside the boxes, or switched off</text></g>
 </svg>`}
function busy(n){const p=PB(n);return (p.inflight||0)>0||(p.gen_tps||0)>.5}
function drawDiagram(){
 for(const n of N){const el=$('n-'+n.id),s=nodeState(n);if(el&&el.getAttribute('data-st')!==s)el.setAttribute('data-st',s)}
 const lit={any:BOXES.some(busy)||!!B('castor').cluster&&busy('castor'),pollux:busy('pollux'),castor:busy('castor')&&!B('castor').cluster,cluster:!!B('castor').cluster&&busy('castor')};
 for(const [id,,,when] of E){const el=$('e-'+id);if(el)el.classList.toggle('on',!!(when&&lit[when]))}
 for(const box of BOXES){const b=B(box),p=PB(box),sw=N.find(n=>n.swap===box),x=sw.x+14,y=sw.y;
  const st=b.down?['bad','No answer']:!b.llm?(b.cluster?['idle','Lent to cluster']:['bad','Down']):busy(box)?['gen','Writing']:(b.starting||[]).length?['ld','Loading…']:['idle','Idle'];
  const engines=[...new Set((b.loaded||[]).concat(b.starting||[]).map(m=>(b.engines||{})[m]).filter(Boolean))];
  put('dsw-'+box,`<text class="d1 ${st[0]}" x="${x}" y="${y+72}">${st[1]}</text>
   <text class="d2" x="${x}" y="${y+94}">${tps(p.gen_tps)} tok/s out</text>
   <text class="d2" x="${x}" y="${y+112}">${p.inflight||0} running · ${p.queued||0} queued</text>
   <text class="d2" x="${x}" y="${y+136}">${esc(engines.join(' · ')||'no engine running')}</text>`);
  const g=gpu(box),models=(b.models||[]),name=id=>(models.find(m=>m.id===id)||{}).name||id;
  let rows=(b.loaded||[]).map(id=>({id,on:1})).concat((b.starting||[]).filter(id=>!(b.loaded||[]).includes(id)).map(id=>({id,ld:1})));
  if(box==='castor'&&b.cluster)rows.unshift({id:'cluster',on:1,eng:'llama.cpp RPC'});
  const X=656,Y=sw.y,max=5,more=rows.length>max?rows.length-(max-1):0,shown=more?rows.slice(0,max-1):rows;
  let h=`<text class="mh" x="${X+16}" y="${Y+24}">In memory</text><text class="mhr" x="${X+496}" y="${Y+24}" text-anchor="end">${g.used!=null?gib(g.used)+' of '+gib(g.total):''}</text>
   <line class="rule" x1="${X+16}" y1="${Y+34}" x2="${X+496}" y2="${Y+34}"/>`;
  if(b.down)h+=`<text class="meng" x="${X+16}" y="${Y+60}">${esc(box)} is not answering: ${esc((b.error||'').slice(0,70))}</text>`;
  else if(!rows.length)h+=`<text class="meng" x="${X+16}" y="${Y+60}">Nothing loaded. The first request for a model loads it (5–60 s).</text>`;
  shown.forEach((r,i)=>{const yy=Y+56+i*22,spd=p.speed&&p.speed[r.id],kv=p.kv&&p.kv[r.id];
   h+=`<circle class="mdot ${box}" cx="${X+20}" cy="${yy-4}" r="3.5" ${r.ld?'opacity=".4"':''}/><text class="mid" x="${X+32}" y="${yy}">${esc(r.id)}</text>
   <text class="meng" x="${X+262}" y="${yy}">${esc(r.eng||(b.engines||{})[r.id]||'')}</text>
   <text class="mspd" x="${X+496}" y="${yy}" text-anchor="end">${r.ld?'loading…':[(p.busy&&p.busy[r.id]?'writing':''),(spd?tps(spd)+' tok/s':''),(kv?`KV ${Math.round(kv*100)}%`:'')].filter(Boolean).join(' · ')}</text>`});
  if(more)h+=`<text class="meng" x="${X+32}" y="${Y+56+(max-1)*22}">+ ${more} more: ${esc(rows.slice(max-1).map(r=>r.id).join(', '))}</text>`;
  put('dmem-'+box,h)}}

// ---- Boxes ---------------------------------------------------------------------------------
function drawBoxes(){put('boxes',BOXES.map(n=>{const b=B(n),p=PB(n),g=gpu(n),down=!!b.down;
 const gp=pct(g.used,g.total),dp=b.disk_size?100*(1-b.disk_free/b.disk_size):0,mp=b.mem_total?100*(1-b.mem_avail/b.mem_total):0;
 const chip=down?'<span class="chip c-crit"><i></i>not answering</span>':!b.llm&&!b.cluster?'<span class="chip c-crit"><i></i>model server down</span>':b.cluster?'<span class="chip c-info"><i></i>cluster mode</span>':'<span class="chip c-ok"><i></i>up</span>';
 const dl=(b.downloads||[]),d0=dl[0];
 const u=b.updates,tags=[];if(u){if(u.security)tags.push(['crit',cnt(u.security,'security update')]);if(u.critical)tags.push(['crit',cnt(u.critical,'critical CVE')]);
  if(u.reboot)tags.push(['warn','reboot needed']);if(u.high)tags.push(['warn',cnt(u.high,'high CVE')]);if(u.firmware)tags.push(['warn',cnt(u.firmware,'firmware update')]);
  if(u.images)tags.push(['info',cnt(u.images,'newer image')]);if(u.restart)tags.push(['info',cnt(u.restart,'container')+' to restart']);if(u.other)tags.push(['off',cnt(u.other,'other update')])}
 const vs=p.versions||{};
 return `<section class="card bx"><div class="bxh"><div class="nm">${mark(n,down?'down':'',26)}<div><h3>${n}</h3></div><span class="role ell">${ROLE[n]}</span></div>
  <div class="rt">${uptime(n)!=null?'up '+upt(uptime(n)):''}${chip}</div></div>
  <div class="kv"><span class="k">GPU memory</span><div class="v"><div class="top"><span>${gib(g.used)} of ${gib(g.total)}</span><span>${g.total?gib(g.total-g.used)+' free':''}</span></div>
   <div class="bar ${n}${gp>95?' full':gp>85?' hi':''}"><i style="width:${gp.toFixed(1)}%"></i></div></div><div class="x">${spark([[n,SER('gpu')[n]]],128,30,g.total)}</div></div>
  <div class="kv"><span class="k">GPU</span><div class="v one">${p.gpu_busy!=null?Math.round(p.gpu_busy)+'% busy':'—'} · ${p.gpu_temp!=null?Math.round(p.gpu_temp)+' °C':'—'} · ${p.gpu_watts!=null?p.gpu_watts.toFixed(0)+' W':'—'}
   <span class="muted"> · ${tps(p.gen_tps)} tok/s out, ${tps(p.prompt_tps)} in</span></div><div class="x">${spark([[n,SER('watts')[n]]],128,30)}</div></div>
  <div class="kv"><span class="k">Memory</span><div class="v"><div class="top"><span>${gib(b.mem_avail)} free of ${gib(b.mem_total)}</span><span>load ${b.load!=null?b.load.toFixed(2):'—'}</span></div>
   <div class="bar"><i style="width:${mp.toFixed(1)}%"></i></div></div><div class="x mono muted" style="font-size:11.5px;line-height:30px">shared with GPU</div></div>
  <div class="kv"><span class="k">Model drive</span><div class="v"><div class="top"><span>${gb(b.disk_free)} free of ${gb(b.disk_size)}</span><span>${dp?dp.toFixed(0)+'% used':''}</span></div>
   <div class="bar${dp>92?' full':dp>80?' hi':''}"><i style="width:${dp.toFixed(1)}%"></i></div></div><div class="x mono muted" style="font-size:11.5px;line-height:30px">/srv/models</div></div>
  <div class="kv"><span class="k">Downloads</span><div class="v">${d0?`<div class="top"><span class="mono ell">${esc(d0.model.split('/').pop())}${dl.length>1?` <span class="muted">+${dl.length-1}</span>`:''}</span><span>${(100*(d0.total?d0.have/d0.total:0)).toFixed(1)}% of ${gb(d0.total)}${d0.eta?' · '+ago(d0.eta)+' left':''}</span></div>
   <div class="bar"><i style="width:${(100*(d0.total?d0.have/d0.total:0)).toFixed(1)}%"></i></div>`:'<span class="muted">none</span>'}</div><div class="x"></div></div>
  <div class="kv"><span class="k">Updates</span><div class="v tags">${u?(tags.length?tags.map(([c,s])=>`<span class="chip c-${c}">${esc(s)}</span>`).join(''):'<span class="good" style="color:var(--ok)">all current</span>'):'<span class="muted">not checked yet (make updates)</span>'}</div>
   <div class="x mono muted" style="font-size:11.5px;line-height:30px">${u&&u.checked?'checked '+ago(ST.time-u.checked)+' ago':''}</div></div>
  <div class="kv"><span class="k">Software</span><div class="v one mono muted" style="font-size:12px">${['llama-swap','llama.cpp','kernel','tailscale'].map(c=>vs[c]?`${c} ${esc(String(vs[c]).replace(/^1\.1\.1-dev /,''))}`:'').filter(Boolean).join(' · ')||'—'}</div><div class="x"></div></div>
 </section>`}).join(''))}

// ---- Models --------------------------------------------------------------------------------
const CLUSTER={id:'cluster',name:'Cluster: one huge model on both boxes',desc:'Answers only while cluster mode is on: Qwen3.5 397B or MiniMax REAP 139B across both boxes.'};
// Same order as the chat menu (gateway/webui-models.py, ORDER): the usual first choice first.
const ORDER=['qwen4-35b-a3b','qwen3.8-flash-next','qwen3.8-flash-next-1m','qwen3-coder-next','qwen3.6-35b-a3b','gpt-oss-120b','qwen4-35b','qwen3.8-flash-next-uncensored','minimax-m2.5','cluster','qwen-image-edit','z-image-turbo','minimax-h3','ltx-2.3','qwen3-embedding-0.6b','qwen3-reranker-0.6b','qwen3.5-4b'];
const rank=id=>{const i=ORDER.indexOf(id);return i<0?ORDER.length:i};
// Load and Unload buttons for the image and video models (CONTROL in hub.py).
const CONTROL=['qwen-image-edit','z-image-turbo','minimax-h3','ltx-2.3'];
const kind=id=>/embedding/.test(id)?'embed':/rerank/.test(id)?'rerank':/image|z-image/.test(id)?'image':/minimax-h3|ltx/.test(id)?'video':'chat';
let SEL=null,TAB='curl';
// Each box's model list as last seen, so a box that stops answering keeps its rows (marked unreachable)
// instead of the table, and everything under it, shrinking.
let KNOWN={};try{KNOWN=JSON.parse(localStorage.getItem('bstar-models')||'{}')}catch(e){}
function known(n){const b=B(n);if(b.models&&b.models.length){const keep=JSON.stringify(b.models);
  if(JSON.stringify(KNOWN[n])!==keep){KNOWN[n]=b.models;try{localStorage.setItem('bstar-models',JSON.stringify(KNOWN))}catch(e){}}return [b.models,false]}
 return [KNOWN[n]||[],true]}
function allModels(){const out=[];for(const n of BOXES){const b=B(n),[list,stale]=known(n);let ms=list.slice();if(n==='castor')ms.push(CLUSTER);
 for(const m of ms){const on=!stale&&(m.id==='cluster'?!!b.cluster:(b.loaded||[]).includes(m.id)),ld=!stale&&(b.starting||[]).includes(m.id);out.push({...m,box:n,on,ld,gone:stale&&m.id!=='cluster'||b.down})}}
 return out.sort((a,b)=>rank(a.id)-rank(b.id)||a.id.localeCompare(b.id))}
function drawModels(){const ms=allModels(),bench=PM().bench||{};
 if(!SEL||!ms.find(m=>m.id===SEL))SEL=(ms.find(m=>kind(m.id)==='chat')||ms[0]||{}).id;
 const loaded=ms.filter(m=>m.on).length;setText('mmeta',`${ms.length} models · ${loaded} in memory · click one to see how to call it`);
 put('models',`<div class="tr th"><span></span><span>Model</span><span>API id</span><span>Box</span><span class="r">Context</span><span class="r">Speed</span><span>State</span><span></span></div>`+
  ms.map(m=>{const p=PB(m.box),live=m.on&&p.speed&&p.speed[m.id],bn=bench[m.id]&&bench[m.id].generation,c=CONTROL.includes(m.id);
  const spd=live?`<span title="last request">${tps(live)}</span>`:bn?`<span class="muted" title="make bench">${tps(bn)}</span>`:'<span class="faint">—</span>';
  const caps=[m.tools?'tools':'',m.vision?'sees images':''].filter(Boolean).join(' · ');
  const st=m.gone?'<span class="st c-crit">unreachable</span>':m.on?'<span class="st c-ok">in memory</span>':m.ld?'<span class="st c-warn">loading</span>':m.id==='cluster'?'<span class="st c-off">cluster only</span>':'<span class="st c-off">on disk</span>';
  const btn=!c||m.gone?'':m.ld?'<button class="act" disabled>Loading…</button>':`<button class="act" data-ctl="${m.on?'unload':'load'}" data-id="${esc(m.id)}">${m.on?'Unload':'Load'}</button>`;
  return `<div class="tr${m.id===SEL?' sel':''}" data-sel="${esc(m.id)}"><span class="sd ${m.on?'on':m.ld?'ld':''}"></span>
   <div class="nm2"><b>${esc(m.name)}${caps?`<em class="cap">${caps}</em>`:''}</b><span title="${esc(m.desc)}">${esc(m.desc)}</span></div>
   <div class="idc"><code>${esc(m.id)}</code><button class="lnk" data-copy="${esc(m.id)}">Copy</button></div>
   <div class="boxc">${mark(m.box,m.on?'':'idle',14)}${m.box}</div>
   <div class="r mono">${m.ctx?(m.ctx>=1048576?Math.round(m.ctx/1048576)+'M':Math.round(m.ctx/1024)+'k'):'<span class="faint">—</span>'}</div>
   <div class="r mono">${spd}</div>
   <div>${st}</div><div class="r">${btn}</div></div>`}).join(''));
 drawCall(ms)}
function drawCall(ms){const m=(ms||allModels()).find(x=>x.id===SEL)||{id:'qwen4-35b-a3b',box:'castor'},k=kind(m.id),gw=`http://${host('pollux')}:4000`;
 const ep={chat:'/v1/chat/completions',embed:'/v1/embeddings',rerank:'/v1/rerank',image:'/v1/images/generations',video:'/v1/videos'}[k];
 const body={chat:`{"model": "${m.id}", "messages": [{"role": "user", "content": "Hello"}]}`,embed:`{"model": "${m.id}", "input": ["some text to embed"]}`,
  rerank:`{"model": "${m.id}", "query": "which is about GPUs?", "documents": ["a poem", "GPU memory limits"]}`,image:`{"model": "${m.id}", "prompt": "a lighthouse at dusk", "size": "1024x1024"}`,
  video:`{"model": "${m.id}", "prompt": "waves on a beach at sunset"}`}[k];
 const py={chat:`client.chat.completions.create(\n    model="${m.id}",\n    messages=[{"role": "user", "content": "Hello"}],\n)`,embed:`client.embeddings.create(model="${m.id}", input=["some text to embed"])`,
  rerank:`# reranking has no OpenAI SDK call: POST ${gw}/v1/rerank (see curl)`,image:`client.images.generate(model="${m.id}", prompt="a lighthouse at dusk")`,video:`# videos are easiest from the chat page: + menu, Video`}[k];
 const code={curl:`curl ${gw}${ep} \\\n  -H "Authorization: Bearer $LITELLM_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '${body}'`,
  python:`import os\nfrom openai import OpenAI\n\nclient = OpenAI(base_url="${gw}/v1", api_key=os.environ["LITELLM_KEY"])\n${py}`,
  env:`# OpenAI-style tools (Codex, Aider, Continue, OpenCode, pi)\nexport OPENAI_BASE_URL=${gw}/v1\nexport OPENAI_API_KEY=$LITELLM_KEY\n\n# Anthropic-style tools (Claude Code)\nexport ANTHROPIC_BASE_URL=${gw}\nexport ANTHROPIC_AUTH_TOKEN=$LITELLM_KEY\nexport ANTHROPIC_MODEL=${m.id}`};
 put('callinfo',`<b>${esc(m.name||m.id)}</b><p>${m.box==='castor'&&m.id!=='cluster'?'Runs on castor; the gateway reaches it over the link.':'Runs on '+esc(m.box)+'.'} ${m.on?'In memory now: answers at once.':'Not in memory: the first request loads it (5–60 s'+(m.box==='castor'?', and unloads what castor has loaded)':')')+'.'}</p>
  <p>Key: on pollux, <code>make key APP=name</code>. Every app gets its own, so its usage is logged apart.</p><p>Without a key, over Tailscale only: <code>http://${esc(m.box)}:8080/v1</code></p>`);
 put('tabs',['curl','python','env'].map(t=>`<button class="${t===TAB?'on':''}" data-tab="${t}">${{curl:'curl',python:'Python',env:'Agent settings'}[t]}</button>`).join('')+`<span class="sp"></span><button data-copycode="1">Copy</button>`);
 setText('code',code[TAB])}
async function ctl(action,id,el){el.disabled=true;el.textContent=action==='load'?'Loading…':'Unloading…';
 try{const r=await fetch('/api/model',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,model:id})});
  if(!r.ok)el.textContent=((await r.json()).error||'failed').slice(0,12)}catch(e){el.textContent='failed'}setTimeout(refresh,1500)}

// ---- Endpoints -----------------------------------------------------------------------------
function drawEndpoints(){put('eps',`<div class="tr th"><span></span><span>Service</span><span>What</span><span>Box</span><span>Address</span><span>Reachable from</span><span>Login</span><span></span></div>`+
 EP.map(e=>{const u=epUrl(e),s=epState(e),shown=u.replace(/^https?:\/\//,'').replace(/\/$/,'');
 const name=(e[6]||{}).nolink||!u?`<b style="color:var(--ink)">${esc(e[0])}</b>`:`<a href="${esc(u)}" target="_blank" rel="noopener">${esc(e[0])}</a>`;
 return `<div class="tr"><span class="sd ${s==='up'?'on':s==='down'?'down':''}" title="${s}"></span><div class="ell">${name}${s==='off'?' <span class="muted">· off</span>':''}</div>
  <div class="ell muted" title="${esc(e[1])}">${esc(e[1])}</div><div>${e[2]==='castor'||e[2]==='pollux'?`<span class="boxc">${mark(e[2],'',13)}${e[2]}</span>`:'<span class="muted">—</span>'}</div>
  <div class="ell mono" title="${esc(u)}">${esc(shown||'not set')}</div><div class="reach">${epReach(e)}</div>
  <div><span class="auth ${e[5]==='login'?'a-login':e[5]==='API key'?'a-key':'a-none'}">${e[5]==='none'?'none':esc(e[5])}</span></div>
  <div class="r">${u?`<button class="lnk" data-copy="${esc(u)}">Copy</button>`:''}</div></div>`}).join(''))}

// ---- Upkeep and versions -------------------------------------------------------------------
function drawUpkeep(){const pm=PM(),bk=pm.backup||{};
 const cell=(n,f)=>{const b=B(n);return b.down?'<span class="faint">—</span>':f(b,b.updates||null,PB(n))};
 const rows=[
  ['Up for',(b)=>uptime(b.box)!=null?upt(uptime(b.box)):'—'],
  ['Ubuntu updates',(b,u)=>!u?'—':u.security?`<span class="bad">${u.security} security</span>${u.other?` · ${u.other} other`:''}`:u.other?`${u.other} other`:'<span class="good">none</span>'],
  ['Reboot needed',(b,u)=>!u?'—':u.reboot?'<span class="hm">yes</span>':'<span class="good">no</span>'],
  ['Vulnerabilities',(b,u)=>!u?'—':u.critical||u.high?`<span class="${u.critical?'bad':'hm'}">${u.critical} critical · ${u.high} high</span>`:'<span class="good">none fixable</span>'],
  ['Newer images',(b,u)=>!u?'—':u.images?`<span class="hm">${u.images}</span>${u.restart?` · ${u.restart} to restart`:''}`:'<span class="good">none</span>'],
  ['Firmware',(b,u)=>!u?'—':u.firmware?`<span class="hm">${u.firmware} waiting</span>`:'<span class="good">current</span>'],
  ['Last check, scan',(b,u)=>!u?'—':`${u.checked?ago(ST.time-u.checked):'—'} · ${u.scanned?ago(ST.time-u.scanned):'—'} ago`],
  ['Exporter',(b,u,p)=>p.exporter_age==null?'—':p.exporter_age>300?`<span class="bad">silent ${ago(p.exporter_age)}</span>`:'<span class="good">reporting</span>']];
 setText('hymeta',bk.ts?`backup ${ago(ST.time-bk.ts)} ago, ${gb(bk.bytes)}`:'');
 put('hygiene',`<div class="tr th"><span></span><span>castor</span><span>pollux</span></div>`+rows.map(([k,f])=>`<div class="tr"><div>${k}</div>${BOXES.map(n=>`<div>${cell(n,f)}</div>`).join('')}</div>`).join(''));
 const pref=['ubuntu','kernel','docker','tailscale','llama-swap','llama.cpp','llama.cpp toolbox','halogen','gufo','loom','stable-diffusion.cpp'];
 const vs=BOXES.map(n=>PB(n).versions||{}),keys=[...new Set(vs.flatMap(v=>Object.keys(v)))].sort((a,b)=>{const i=pref.indexOf(a),j=pref.indexOf(b);return (i<0?99:i)-(j<0?99:j)||a.localeCompare(b)});
 put('versions',`<div class="tr th"><span>Component</span><span>castor</span><span>pollux</span></div>`+(keys.length?keys.map(k=>{const a=vs[0][k],b=vs[1][k],d=a&&b&&a!==b;
  return `<div class="tr"><div class="muted">${esc(k)}</div>${[a,b].map(v=>`<div class="mono${d?' diff':''}" title="${esc(v||'')}">${esc(v||'—')}</div>`).join('')}</div>`}).join(''):'<div class="tr"><div class="muted">Prometheus not answering</div><div></div><div></div></div>'))}

const CMDS=[["./host/status.py","Everything at a glance: boxes, downloads, NAS copies, jobs. Add --watch to refresh.","Mac"],
 ["ssh castor","Log in. Same for pollux. The repo is in ~/binarystar.","Mac"],
 ["make key APP=zed","New gateway key for an app.","pollux"],
 ["make bench MODEL=gpt-oss-120b","Speed test a model; the result appears in Grafana and the Models table.","either box"],
 ["./cluster/rpc-worker.sh","Lend pollux's GPU to cluster mode, then on castor: ./cluster/serve.sh reap","pollux"],
 ["./cluster/down.sh","Leave cluster mode and go back to normal, on both boxes.","both"],
 ["./models/nas.sh list","What is on this box and on the NAS; push and pull copy models.","either box"],
 ["./host/updates.py status","What the last update check and vulnerability scan found.","either box"],
 ["sudo ./host/firewall.sh status","Firewall on or off, and how much it dropped.","either box"]];
function drawCmds(){put('cmds',CMDS.map(c=>`<div class="tr"><div><kbd data-copy="${esc(c[0])}" title="Copy">${esc(c[0])}</kbd></div><div class="muted">${esc(c[1])}</div><div class="where">${esc(c[2])}</div></div>`).join(''))}

// ---- Header --------------------------------------------------------------------------------
function tick(){const now=Date.now()/1000,age=ST?Math.max(0,now-ST.time-SKEW):null;
 setText('clock',new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'}));
 setText('age',age==null?'checking':`updated ${Math.round(age)} s ago · ${HOST}`);
 const pl=$('pulse');if(pl)pl.classList.toggle('stale',age==null||age>20)}

// ---- Clicks: copy, select a model, tabs, load and unload -----------------------------------
function copy(t,el){const was=el.textContent,done=()=>{el.textContent='Copied';setTimeout(()=>el.textContent=was,1200)};
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(done);
 const ta=document.createElement('textarea');ta.value=t;ta.style.cssText='position:fixed;opacity:0';document.body.appendChild(ta);ta.select();   // plain HTTP: no clipboard API
 try{document.execCommand('copy');done()}finally{ta.remove()}}
document.addEventListener('click',ev=>{const t=ev.target.closest('[data-copy],[data-ctl],[data-tab],[data-copycode],[data-sel]');if(!t)return;
 if(t.dataset.copy!=null){ev.stopPropagation();return copy(t.dataset.copy,t)}
 if(t.dataset.ctl){ev.stopPropagation();return ctl(t.dataset.ctl,t.dataset.id,t)}
 if(t.dataset.tab){TAB=t.dataset.tab;return drawCall()}
 if(t.dataset.copycode)return copy($('code').textContent,t);
 if(t.dataset.sel){SEL=t.dataset.sel;drawModels()}});

let SKEW=0;
function draw(){drawAttention();drawKpis();drawDiagram();drawBoxes();drawModels();drawEndpoints();drawUpkeep();tick()}
async function refresh(){try{const r=await fetch('/api/status',{cache:'no-store'});ST=await r.json();SKEW=Date.now()/1000-ST.time}catch(e){}draw()}
setText('foot','served by '+HOST);
try{if(ST)SKEW=Date.now()/1000-ST.time;drawDiagramOnce();drawCmds();if(ST)draw()}finally{document.documentElement.classList.add('drawn')}
if(!ST)refresh();
setInterval(()=>{if(!document.hidden)refresh()},5000);setInterval(tick,1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
</script><div id="drawn"></div></body></html>
"""


if __name__ == "__main__":
    threading.Thread(target=collect_local, daemon=True).start()
    if 3000 in PORTS.get(BOX, []):
        threading.Thread(target=collect_chat_https, daemon=True).start()
    if "=" in PEER:
        threading.Thread(target=collect_peer, daemon=True).start()
    if PROM:
        threading.Thread(target=collect_prom, daemon=True).start()
    print(f"hub for {BOX} on :{PORT}; peer {PEER}; prometheus {PROM or 'none'}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
