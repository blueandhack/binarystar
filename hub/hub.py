#!/usr/bin/env python3
"""Binary Star hub: one page on port 80 listing every service in the lab, with live status.

    http://pollux.local   or   http://castor.local   (over Tailscale: http://pollux)

Shows both boxes (up, loaded models, GPU memory, disk, downloads), every web page and API with
its address and an up/down mark, and the commands worth remembering. The same facts are tools for
the chat page at /mcp (an MCP server). Its only controls are Load and Unload buttons for the image and video
models (CONTROL), so the page needs no login. Runs on both boxes ("hub"
in hub/compose.yaml); each checks its own services and asks the other box's hub over the cable.

Standard library only.
"""
import gzip
import http.server
import json
import os
import pathlib
import socket
import socketserver
import struct
import threading
import time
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
                          "ctx": m.get("context_length")}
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
    return out


# Gathered in the background every 3s, so a page request never waits on a slow box, port
# check or fetcher: it gets the latest snapshot at once.
SNAP = {"local": None, "nas": False, "peer": None, "peer_t": 0.0, "peer_err": "no answer yet", "chat_https": None}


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
    return {"self": BOX, "boxes": boxes, "nas": SNAP["nas"], "nas_host": NAS_HOST, "time": int(time.time())}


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
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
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
<title>Binary Star</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='64' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%230B0D12'/%3E%3Cg transform='translate(6.00 12.59) scale(0.34667) translate(-26 -4)'%3E%3Cmask id='m' maskUnits='userSpaceOnUse' x='26' y='4' width='150' height='112'%3E%3Crect x='26' y='4' width='150' height='112' fill='%23fff'/%3E%3Ccircle cx='122' cy='60' r='44' fill='none' stroke='%23000' stroke-width='22'/%3E%3C/mask%3E%3Ccircle cx='78' cy='60' r='46' fill='%23F5A742' mask='url(%23m)'/%3E%3Ccircle cx='122' cy='60' r='44' fill='none' stroke='%238CCBFF' stroke-width='12'/%3E%3C/g%3E%3C/svg%3E">
<style>
:root{--bg:#F7F6F3;--surface:#FFFFFF;--line:#EAEAEA;--text:#2F3437;--muted:#787774;--ink:#111111;
--sans:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",Helvetica,Arial,sans-serif;
--serif:"New York","Iowan Old Style",Charter,Georgia,serif;--mono:"SF Mono",ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}html{-webkit-font-smoothing:antialiased}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 var(--sans)}
main{max-width:1040px;margin:0 auto;padding:56px 24px 96px}
header{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;padding-bottom:28px;border-bottom:1px solid var(--line)}
h1{font:400 40px/1.1 var(--serif);letter-spacing:-.03em;margin:0;color:var(--ink);display:flex;align-items:center;gap:14px}
h1 .mark{flex:none}
/* The header mark plays the start of the intro (assets/logo/animated/intro-on-light.svg): pollux and castor orbit and lock into the Eclipse, once. */
.ix-a{animation-duration:8s;animation-iteration-count:1;animation-fill-mode:both}.ix-all{animation-name:ix-all}@keyframes ix-all{0%{opacity:0}5%{opacity:1}}.ix-orbit{animation-name:ix-orbit}@keyframes ix-orbit{0%{transform:translate(100px,60px) rotate(-300deg) translate(-100px,-60px);animation-timing-function:cubic-bezier(.3,.15,.25,1)}44%,100%{transform:translate(100px,60px) rotate(0deg) translate(-100px,-60px)}}.ix-pol{animation-name:ix-pol}@keyframes ix-pol{0%{transform:translate(-48px,0);animation-timing-function:cubic-bezier(.6,0,.3,1)}44%,100%{transform:translate(0,0)}}.ix-cas{animation-name:ix-cas}@keyframes ix-cas{0%{transform:translate(48px,0);animation-timing-function:cubic-bezier(.6,0,.3,1)}44%,100%{transform:translate(0,0)}}.ix-ring{stroke-width:6px;animation-name:ix-ring}@keyframes ix-ring{0%,40%{stroke-width:10px}50%,100%{stroke-width:6px}}.ix-hand{opacity:0;animation-name:ix-hand}@keyframes ix-hand{0%,43%{opacity:1;transform:translate(124px,0) scaleX(1) translate(-124px,0);animation-timing-function:cubic-bezier(.5,0,.75,0)}51%{opacity:1;transform:translate(124px,0) scaleX(0) translate(-124px,0)}52%,100%{opacity:0;transform:translate(124px,0) scaleX(0) translate(-124px,0)}}.ix-echo{opacity:0;animation-name:ix-echo}@keyframes ix-echo{0%,44%{opacity:0;transform:translate(122px,60px) scale(1) translate(-122px,-60px)}45%{opacity:.6}58%,100%{opacity:0;transform:translate(122px,60px) scale(1.5) translate(-122px,-60px)}}@media(prefers-reduced-motion:reduce){.ix-a{animation:none}}
.lede{color:var(--muted);margin:8px 0 0}
.clock{font:500 13px/1.4 var(--mono);color:var(--muted);text-align:right}
.clock b{display:block;font:400 22px/1.2 var(--mono);color:var(--ink)}
h2{font:600 11px/1 var(--sans);letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:44px 0 14px}
.grid{display:grid;gap:16px}.two{grid-template-columns:1fr 1fr}.bento{grid-template-columns:1.25fr 1fr}
@media(max-width:760px){.two,.bento{grid-template-columns:1fr}header{flex-direction:column;align-items:flex-start}.clock{text-align:left}}
.card{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:24px 26px;transition:box-shadow .2s}
.card:hover{box-shadow:0 2px 8px rgba(0,0,0,.04)}
.boxname{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:14px}
.boxname h3{font:400 26px/1.1 var(--serif);letter-spacing:-.02em;margin:0;color:var(--ink);display:flex;align-items:center;gap:12px}
.mk{flex:none}.mk.pollux{color:#E08A1E}.mk.castor{color:#2B7BD0}.mk.idle{opacity:.45}.mk.down,.mk.off{color:#C9CED8}
.facts{display:grid;grid-template-columns:110px 1fr;row-gap:8px;font-size:14px}
.facts dt{color:var(--muted)}.facts dd{margin:0;min-width:0}
.meter{height:4px;background:var(--line);border-radius:2px;overflow:hidden;margin-top:7px}
.meter i{display:block;height:100%;background:var(--ink);transition:width .6s cubic-bezier(.16,1,.3,1)}
.meter.ok i{background:#346538}
.tag{display:inline-block;font:600 10.5px/1 var(--sans);letter-spacing:.06em;text-transform:uppercase;padding:5px 8px;border-radius:999px;white-space:nowrap}
.t-up{background:#EDF3EC;color:#346538}.t-down{background:#FDEBEC;color:#9F2F2D}.t-off{background:#F1F1EF;color:var(--muted)}
.t-warn{background:#FBF3DB;color:#956400}.t-info{background:#E1F3FE;color:#1F6C9F}
.mono{font-family:var(--mono);font-size:13px}
.svc{list-style:none;margin:0;padding:0}
.svc li{display:grid;grid-template-columns:12px 1fr;gap:14px;align-items:start;padding:14px 0;border-bottom:1px solid var(--line)}
.top{display:flex;justify-content:space-between;align-items:baseline;gap:12px}
.svc li:first-child{padding-top:2px}.svc li:last-child{border-bottom:0;padding-bottom:0}
.dot{width:8px;height:8px;border-radius:2px;margin-top:7px;background:#D9D8D4}
.dot.up{background:#4E8A55}.dot.down{background:#C2554F}
.svc a{color:var(--ink);font-weight:600;text-decoration:none;border-bottom:1px solid transparent}
.svc a:hover{border-bottom-color:var(--ink)}
.desc{color:var(--muted);font-size:13.5px;margin-top:1px}
.addr{margin-top:8px}
.addr code{font:12.5px var(--mono);color:var(--text);background:#F7F6F3;border:1px solid var(--line);border-radius:4px;padding:2px 6px}
button.copy{font:500 12px var(--sans);color:var(--muted);background:none;border:0;padding:0;cursor:pointer;flex:none}
button.copy:hover{color:var(--ink)}
.cmds{display:grid;grid-template-columns:auto 1fr;column-gap:22px;row-gap:12px;align-items:baseline;font-size:14px}
kbd{font:12.5px var(--mono);background:#F7F6F3;border:1px solid var(--line);border-radius:4px;padding:3px 7px;color:var(--ink);white-space:nowrap}
.cmds span{color:var(--muted)}.where{font:500 11px var(--sans);color:var(--muted);letter-spacing:.04em;text-transform:uppercase;margin-left:6px}
.dl{margin-top:4px;font-size:13.5px}.dl+.dl{margin-top:12px}
.api{margin:-4px 0 16px;font-size:14px;max-width:820px}
.api code{font:12.5px var(--mono);color:var(--text);background:var(--surface);border:1px solid var(--line);border-radius:4px;padding:1px 5px}
.mdl{list-style:none;margin:0;padding:0}
.mdl li{display:grid;grid-template-columns:18px 1fr;gap:14px;align-items:start;padding:14px 0;border-bottom:1px solid var(--line)}
.mdl li:first-child{padding-top:2px}.mdl li:last-child{border-bottom:0;padding-bottom:0}
.mdl .mk{margin-top:3px}.mdl b{font-weight:600;color:var(--ink)}
.mdl .id{margin-top:6px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;font-size:12.5px;color:var(--muted)}
.mdl .id code{font:12.5px var(--mono);color:var(--text);background:#F7F6F3;border:1px solid var(--line);border-radius:4px;padding:2px 6px}
footer{margin-top:56px;color:var(--muted);font-size:13px;display:flex;justify-content:space-between;border-top:1px solid var(--line);padding-top:18px}
.fade{opacity:0;transform:translateY(12px);animation:in .6s cubic-bezier(.16,1,.3,1) forwards;animation-delay:calc(var(--i,0)*70ms)}
@keyframes in{to{opacity:1;transform:none}}
@media(prefers-reduced-motion:reduce){.fade{animation:none;opacity:1;transform:none}}
/* Big screens: use the width. Phones: tighter margins, commands stacked under their names. */
@media(min-width:1440px){main{max-width:1240px}}
@media(min-width:1920px){main{max-width:1440px;padding-top:72px}body{font-size:16px}.bento,.bento>.grid{grid-template-columns:1fr 1fr}}
@media(max-width:600px){main{padding:28px 14px 64px}h1{font-size:32px}.card{padding:18px 16px}
 .cmds{grid-template-columns:1fr;row-gap:4px}.cmds span{margin-bottom:12px}kbd{white-space:normal;overflow-wrap:anywhere}
 .facts{grid-template-columns:96px 1fr}footer{flex-direction:column;gap:6px}.boxname h3{font-size:23px}}
</style></head><body><main>
<header class="fade"><div><h1><svg class="mark" viewBox="26 4 150 112" width="48" height="36" aria-hidden="true" style="overflow:visible"><g class="ix-a ix-all"><g class="ix-a ix-orbit"><g class="ix-a ix-pol"><path fill="#E08A1E" fill-rule="evenodd" d="M94.49 17.06A46 46 0 1 0 94.49 102.94A51 51 0 0 1 94.49 17.06ZM108.49 25.56A46 46 0 0 1 108.49 94.44A37 37 0 0 1 108.49 25.56Z"/></g><g class="ix-a ix-cas"><path class="ix-a ix-hand" fill="#2B7BD0" d="M110.91 27.86A46 46 0 0 1 110.91 92.14A34 34 0 0 1 110.91 27.86Z"/><circle class="ix-a ix-ring" cx="122" cy="60" r="44" fill="none" stroke="#2B7BD0"/></g></g><circle class="ix-a ix-echo" cx="122" cy="60" r="44" fill="none" stroke="#2B7BD0" stroke-width="1.5"/></g></svg>Binary Star</h1><p class="lede">castor and pollux, two MS-S1 MAX boxes running local models. Everything they serve, in one place.</p></div>
<div class="clock"><b id="clock">--:--</b><span id="upd">checking</span></div></header>

<h2 class="fade" style="--i:1">Boxes</h2>
<div class="grid two" id="boxes"></div>

<h2 class="fade" style="--i:2">Models</h2>
<p class="lede api fade" style="--i:2">In an app, set <code>model</code> to the id below and send it to the gateway at <code>http://pollux:4000/v1</code>
with the app's own key, made on pollux with <code>make key APP=name</code>. <code>GET /v1/models</code> lists every id.
In Chat, pick a model by its name; the mark shows which box runs it.</p>
<div class="grid two" id="models"></div>

<h2 class="fade" style="--i:3">Services</h2>
<div class="grid bento">
 <div class="grid" style="align-content:start">
  <section class="card fade" style="--i:4"><h2 style="margin-top:0">Use</h2><ul class="svc" id="g-use"></ul></section>
  <section class="card fade" style="--i:6"><h2 style="margin-top:0">Watch</h2><ul class="svc" id="g-watch"></ul></section>
 </div>
 <div class="grid" style="align-content:start">
  <section class="card fade" style="--i:5"><h2 style="margin-top:0">Model servers</h2><ul class="svc" id="g-llm"></ul></section>
  <section class="card fade" style="--i:7"><h2 style="margin-top:0">Home network and accounts</h2><ul class="svc" id="g-net"></ul></section>
 </div>
</div>

<h2 class="fade" style="--i:8">Commands</h2>
<section class="card fade" style="--i:9"><div class="cmds" id="cmds"></div></section>

<footer><span>The hub, chat, Grafana and the gateway answer on the home network and Tailscale; the model servers, Models and Prometheus on Tailscale only. Never forward any of them to the internet.</span><span id="host"></span></footer>
</main><script>
const H=location.hostname, P=location.protocol;
// Reach each box by the same kind of name this page was opened with: pollux.local, pollux (Tailscale), ...
function host(box){const m=H.match(/^(castor|pollux)(.*)$/);return m?box+m[2]:box+'.local'}
const SVC={
 use:[["Chat","Open WebUI. Talk to any model from the browser.","pollux",3000,"/"],
      ["Models","The library on the NAS and both boxes, with model cards. Paste a Hugging Face link to get a new one.","pollux",8090,"/"],
      ["API for apps","OpenAI-compatible gateway in front of both boxes. Each app gets its own key.","pollux",4000,"/v1",true],
      ["Gateway admin","LiteLLM: keys, spend and request logs. Sign in with the master key.","pollux",4000,"/ui"]],
 llm:[["castor","Coding and agent models: qwen3-coder-next, qwen4-35b (Gufo), qwen4-35b-a3b and qwen3.8-flash-next (Halogen), minimax-m2.5. Its page shows what is loaded.","castor",8080,"/ui"],
      ["pollux","General chat, embeddings, reranking, the chat page's helper, images and video: gpt-oss-120b, qwen3.6-35b-a3b, qwen3.8-flash-next-uncensored, qwen3-embedding, qwen3-reranker, qwen3.5-4b, qwen-image-edit, z-image-turbo, minimax-h3, ltx-2.3.","pollux",8080,"/ui"],
      ["Cluster mode","One huge model across both boxes. Up only while cluster mode is switched on.","castor",8081,"/",false,true]],
 watch:[["Grafana","Dashboard: loaded models, speed, GPU, temperatures, downloads, storage.","pollux",3001,"/d/binarystar"],
        ["Prometheus","Raw metrics behind Grafana, kept for 90 days.","pollux",9090,"/"]],
 net:[["NAS","Synology DiskStation. Models are kept in /volume1/models.","nas",5000,"/"],
      ["Tailscale","Reach the boxes from anywhere: machines, keys, SSH.","ext","https://login.tailscale.com/admin/machines"],
      ["Hugging Face","Access tokens and gated-model licenses for the account on the boxes.","ext","https://huggingface.co/settings/tokens"]]};
const CMDS=[["./host/status.py","Everything at a glance: boxes, downloads, NAS copies, jobs. Add --watch to refresh.","Mac"],
 ["ssh castor","Log in. Same for pollux. The repo is in ~/binarystar.","Mac"],
 ["make key APP=zed","New gateway key for an app.","pollux"],
 ["make bench MODEL=gpt-oss-120b","Speed test a model; the result appears in Grafana.","either box"],
 ["./cluster/rpc-worker.sh","Lend pollux's GPU to cluster mode, then on castor: ./cluster/serve.sh reap","pollux"],
 ["./cluster/down.sh","Leave cluster mode and go back to normal, on both boxes.","both"],
 ["./models/nas.sh list","What is on this box and on the NAS; push and pull copy models.","either box"]];
// Node marks (assets/logo/*-small-mono.svg): pollux is the disc split by the ring, castor the ring holding the sliver.
const MARK={"pollux":{"vb":"30 12 96 96","d":"M92.12 16.22A46 46 0 1 0 92.12 103.78A53 53 0 0 1 92.12 16.22ZM110.12 27.08A46 46 0 0 1 110.12 92.92A35 35 0 0 1 110.12 27.08Z"},"castor":{"vb":"70 9 104 104","d":"M71 60a51 51 0 1 0 102 0a51 51 0 1 0 -102 0ZM85 60a37 37 0 1 0 74 0a37 37 0 1 0 -74 0ZM113.12 30.3A46 46 0 0 1 113.12 89.7A31 31 0 0 1 113.12 30.3Z"}};
function mark(n,st,px){const m=MARK[n];return m?`<svg class="mk ${n} ${st}" viewBox="${m.vb}" width="${px}" height="${px}" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="${m.d}"/></svg>`:''}
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const gb=b=>b>=1e12?(b/1e12).toFixed(2)+' TB':(b/1e9).toFixed(b>=1e11?0:1)+' GB';
const gib=b=>(b/2**30).toFixed(b>=10*2**30?0:1)+' GiB';
const dur=s=>s==null?'':s>=3600?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':Math.max(1,Math.round(s/60))+' min';
// The hub writes its latest status in here, so the first paint already has every card at full size.
let ST=/*STATUS*/null, FIRST=true;
const card=i=>FIRST?`class="card fade" style="--i:${i}"`:'class="card"';
// The model servers, the Models page and Prometheus have no login, so the firewall (host/firewall.sh) keeps them
// to Tailscale and the link: from a .local page they open by the box's Tailscale name.
const TAILNET_ONLY=[8080,8081,8090,9090];
function url(s){if(s[2]==='ext')return s[3];
 // The chat page over Tailscale HTTPS when the box serves it there: the microphone works only on HTTPS.
 if(s[3]===3000&&ST&&ST.boxes[s[2]]&&ST.boxes[s[2]].chat_https)return ST.boxes[s[2]].chat_https+s[4];if(s[2]==='nas'&&!(ST&&ST.nas_host))return '#';let h=s[2]==='nas'?ST.nas_host:host(s[2]);if(TAILNET_ONLY.includes(s[3])&&h.endsWith('.local'))h=s[2];return `http://${h}:${s[3]}${s[4]}`}
function state(s){if(!ST||s[2]==='ext')return '';if(s[2]==='nas')return ST.nas?'up':'down';
 const b=ST.boxes[s[2]];if(!b||b.down)return 'down';return b.ports&&b.ports[s[3]]?'up':(s[6]?'off':'down')}
function drawServices(){for(const [g,list] of Object.entries(SVC)){document.getElementById('g-'+g).innerHTML=list.map(s=>{
 const u=url(s),st=state(s),shown=u.replace(/^https?:\/\//,'').replace(/\/$/,'');
 return `<li><span class="dot ${st==='up'?'up':st==='down'?'down':''}" title="${st||'external'}"></span>
 <div><div class="top"><span>${s[5]?`<span style="font-weight:600;color:var(--ink)">${esc(s[0])}</span>`:`<a href="${u}" target="_blank" rel="noopener">${esc(s[0])}</a>`}
 ${st==='off'?' <span class="tag t-off">off</span>':st==='down'?' <span class="tag t-down">down</span>':''}</span>
 <button class="copy" onclick="copy('${u}',this)">Copy address</button></div>
 <div class="desc">${esc(s[1])}</div><div class="addr"><code>${esc(shown)}</code></div></div></li>`}).join('')}}
// The clipboard API needs HTTPS or localhost; this page is plain HTTP on the home network, so fall back to a hidden text box.
function copy(t,el){const was=el.textContent,done=()=>{el.textContent='Copied';setTimeout(()=>el.textContent=was,1200)};
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(done);
 const ta=document.createElement('textarea');ta.value=t;ta.style.cssText='position:fixed;opacity:0';document.body.appendChild(ta);ta.select();
 try{document.execCommand('copy');done()}finally{ta.remove()}}
function drawBoxes(){const order=['castor','pollux'];document.getElementById('boxes').innerHTML=order.map((n,i)=>{const b=(ST&&ST.boxes[n])||{};
 if(!ST)return `<section ${card(i+2)}><div class="boxname"><h3>${mark(n,'off',28)}${n}</h3><span class="tag t-off">checking</span></div></section>`;
 if(b.down)return `<section ${card(i+2)}><div class="boxname"><h3>${mark(n,'down',28)}${n}</h3><span class="tag t-down">unreachable</span></div><div class="desc">${esc(b.error||'')}</div></section>`;
 const g=b.gpu_total?b.gpu_used/b.gpu_total:0;
 const loaded=b.cluster?'<span class="tag t-info">cluster mode</span>':!b.llm?'<span class="tag t-down">model server down</span>':
  b.loaded.length?b.loaded.map(m=>`<span class="mono">${esc(m)}</span>`).join(', '):'<span style="color:var(--muted)">nothing loaded</span>';
 const dls=(b.downloads||[]).map(d=>{const f=d.total?d.have/d.total:0;return `<div class="dl"><span class="mono">${esc(d.model.split('/')[1])}</span>
  <span style="color:var(--muted)"> · ${(f*100).toFixed(1)}% of ${gb(d.total)}${d.eta?' · about '+dur(d.eta)+' left':''}</span><div class="meter"><i style="width:${(f*100).toFixed(1)}%"></i></div></div>`}).join('');
 return `<section ${card(i+2)}><div class="boxname"><h3>${mark(n,b.cluster||b.loaded.length?'ready':b.llm?'idle':'down',28)}${n}</h3><span class="tag t-up">up</span></div><dl class="facts">
 <dt>Loaded</dt><dd>${loaded}</dd>
 <dt>GPU memory</dt><dd>${gib(b.gpu_used||0)} of ${gib(b.gpu_total||0)}<div class="meter"><i style="width:${(g*100).toFixed(1)}%"></i></div></dd>
 <dt>Drive</dt><dd>${gb(b.disk_free)} free of ${gb(b.disk_size)}<div class="meter ok"><i style="width:${(100*(1-b.disk_free/b.disk_size)).toFixed(1)}%"></i></div></dd>
 ${dls?`<dt>Downloading</dt><dd>${dls}</dd>`:''}${upd(b.updates)}</dl></section>`}).join('')}
// What host/updates.py found (hourly check, weekly scan); details in Grafana's "Updates and security" row.
function upd(u){if(!u)return '';const w=[],n=(x,s,p)=>x+' '+(x===1?s:p||s+'s');
 if(u.security)w.push(['t-down',n(u.security,'security update')]);if(u.critical)w.push(['t-down',n(u.critical,'critical vulnerability','critical vulnerabilities')]);
 if(u.reboot)w.push(['t-warn','reboot needed']);if(u.high)w.push(['t-warn',n(u.high,'high vulnerability','high vulnerabilities')]);
 if(u.firmware)w.push(['t-warn',n(u.firmware,'firmware update')]);if(u.restart)w.push(['t-info',n(u.restart,'container')+' to restart']);
 if(u.images)w.push(['t-info',n(u.images,'image')+' with a newer build']);if(u.other)w.push(['t-off',n(u.other,'other update')]);
 const age=u.checked&&ST?ST.time-u.checked:0,stale=age>3*3600?` <span class="tag t-warn">checked ${dur(age)} ago</span>`:'';
 return `<dt>Updates</dt><dd>${w.length?w.map(([c,s])=>`<span class="tag ${c}">${s}</span>`).join(' '):'<span style="color:var(--muted)">all current</span>'}${stale}</dd>`}
const CLUSTER={id:'cluster',name:'Cluster: one huge model on both boxes',desc:'Answers only while cluster mode is on: Qwen3.5 397B or MiniMax REAP 139B across both boxes.'};
// Same order as the chat menu (gateway/webui-models.py, ORDER): the usual first choice first.
const ORDER=['qwen4-35b-a3b','qwen3.8-flash-next','qwen3.8-flash-next-1m','qwen3-coder-next','qwen3.6-35b-a3b','gpt-oss-120b','qwen4-35b','qwen3.8-flash-next-uncensored','minimax-m2.5','cluster','qwen-image-edit','z-image-turbo','minimax-h3','ltx-2.3','qwen3-embedding-0.6b','qwen3-reranker-0.6b','qwen3.5-4b'];
const rank=id=>{const i=ORDER.indexOf(id);return i<0?ORDER.length:i};
// Load and Unload buttons for the image and video models (CONTROL in hub.py).
const CONTROL=['qwen-image-edit','z-image-turbo','minimax-h3','ltx-2.3'];
async function ctl(action,id,el){el.disabled=true;el.textContent=action==='load'?'Loading…':'Unloading…';
 try{const r=await fetch('/api/model',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,model:id})});
  if(!r.ok)el.textContent=((await r.json()).error||'failed')}catch(e){el.textContent='failed'}setTimeout(refresh,1500)}
const ctxk=n=>n?Math.round(n/1024)+'k context':'';
function drawModels(){document.getElementById('models').innerHTML=['castor','pollux'].map((n,i)=>{const b=(ST&&ST.boxes[n])||{};
 let ms=b.models||[];if(n==='castor'&&ST)ms=ms.concat([CLUSTER]);ms=ms.slice().sort((a,b)=>rank(a.id)-rank(b.id)||a.id.localeCompare(b.id));
 const rows=ms.map(m=>{const on=m.id==='cluster'?b.cluster:(b.loaded||[]).includes(m.id);
  const starting=(b.starting||[]).includes(m.id),c=CONTROL.includes(m.id);
  const btn=!c?'':starting?'<button class="copy" disabled>Loading…</button>':
   `<button class="copy" onclick="ctl('${on?'unload':'load'}','${esc(m.id)}',this)">${on?'Unload':'Load'}</button>`;
  const note=c?(b.images_exclusive?' Loading it unloads pollux\'s chat model.':' Loads beside pollux\'s chat model.'):'';
  return `<li>${mark(n,on?'ready':'idle',18)}<div><div class="top"><b>${esc(m.name)}</b>${on?'<span class="tag t-up">loaded</span>':starting?'<span class="tag t-off">loading</span>':m.id==='cluster'?'<span class="tag t-off">cluster mode only</span>':''}</div>
  <div class="desc">${esc(m.desc)}${note}</div><div class="id"><code>${esc(m.id)}</code><span>${ctxk(m.ctx)}</span><button class="copy" onclick="copy('${esc(m.id)}',this)">Copy id</button>${btn}</div></div></li>`}).join('');
 return `<section ${card(i+3)}><div class="boxname"><h3>${mark(n,'ready',22)}${n}</h3></div>${rows?`<ul class="mdl">${rows}</ul>`:
  `<div class="desc">${!ST?'checking':b.down?'unreachable':'model server down'}</div>`}</section>`}).join('')}
document.getElementById('cmds').innerHTML=CMDS.map(c=>`<kbd>${esc(c[0])}</kbd><span>${esc(c[1])}<span class="where">${esc(c[2])}</span></span>`).join('');
const stamp=t=>document.getElementById('upd').textContent='updated '+new Date(t).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});
async function refresh(){try{ST=await (await fetch('/api/status')).json();stamp(Date.now())}
 catch(e){document.getElementById('upd').textContent='status unavailable'}drawBoxes();drawModels();drawServices()}
function tick(){document.getElementById('clock').textContent=new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}
document.getElementById('host').textContent='served by '+H;
drawBoxes();drawModels();drawServices();FIRST=false;tick();if(ST)stamp(ST.time*1000);else refresh();setInterval(()=>{if(!document.hidden)refresh()},5000);setInterval(tick,10000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
</script></body></html>"""


if __name__ == "__main__":
    threading.Thread(target=collect_local, daemon=True).start()
    if 3000 in PORTS.get(BOX, []):
        threading.Thread(target=collect_chat_https, daemon=True).start()
    if "=" in PEER:
        threading.Thread(target=collect_peer, daemon=True).start()
    print(f"hub for {BOX} on :{PORT}; peer {PEER}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
