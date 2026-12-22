#!/usr/bin/env python3
"""Binary Star hub: one page on port 80 listing every service in the lab, with live status.

    http://pollux.local   or   http://castor.local   (over Tailscale: http://pollux)

Shows whether anything needs attention, a live diagram of how a request flows through the lab,
both boxes (GPU memory, power, disk, downloads, updates), every model with its id and speed, every
web page and API with who can reach it and its login, and the commands worth remembering. Live
numbers (tokens per second, requests, power, versions, backups) come from Prometheus on pollux. The same facts are tools for
the chat page at /mcp (an MCP server). Its only controls are Load and Unload buttons for the image and video
models (CONTROL), the switch for the chat tools' VPN (host/vpn.py), the switch for DeepSeek cluster
mode (host/cluster.py) and the Upgrade and Deploy buttons
of the Upgrades list (host/upgrades.py). It also serves the Models page
(models/fetcher.py) at /models/, and asks one password for both (make password; see "Sign-in" below).
Runs on both boxes ("hub" in hub/compose.yaml); each checks its own services and asks the other box's
hub over the cable.

Standard library only.
"""
import base64
import getpass
import gzip
import hashlib
import hmac
import http.client
import http.server
import ipaddress
import json
import math
import os
import pathlib
import re
import secrets
import socket
import socketserver
import struct
import sys
import threading
import time
import urllib.parse
import urllib.request

BOX = os.environ.get("BOX", "box")
PEER = os.environ.get("PEER", "")            # e.g. pollux=http://10.77.0.2:80
OTHER = (PEER.split("=", 1)[0] if "=" in PEER else "") or ("castor" if BOX == "pollux" else "pollux")   # the other box
PORT = int(os.environ.get("PORT", "80"))
NAS_HOST = os.environ.get("NAS_HOST", "")    # the NAS's address, from NAS_HOST in .env; empty: no NAS card status
GiB = 2**30
TEXTFILE = pathlib.Path("/textfile")       # ops/textfile: what host/updates.py found (updates, vulnerabilities)
NETDEV = TEXTFILE / "bstar_memory.prom"     # host/memory.py: each container's veth on the host

# The models the page's Load and Unload buttons may switch: pollux's image, video and music models
# (README, "Images" and "Video"; docs, "Music"), which hold up to ~53 GiB while loaded. Nothing else,
# even signed in. A button on the other box's hub is passed on to this box's over the cable.
CONTROL = {"qwen-image-edit", "qwen-rapid-sfw", "qwen-rapid-nsfw", "z-image-turbo", "qwen-image-2.1", "qwen-image-2.1-nsfw", "ideogram-4.6", "chroma-uncanny", "minimax-h3", "minimax-h3-nsfw", "ltx-2.5", "ace-music"}
# NordVPN for the chat page's tools (gateway/compose.vpn.yaml), on the box whose .env has its key. The
# switch is one word in a file that host/vpn.py's path unit applies. Each tool has its own tunnel;
# their state and exit addresses come from their Gluetun control servers, which allow those two reads
# without a key (gateway/gluetun-auth.toml), and when each last moved from host/vpn.py's rotate log.
VPN = os.environ.get("VPN") == "yes"
VPN_TUNNELS = [("vpn-search", "search", "10.77.10.53"), ("vpn-read", "page reading", "10.77.10.54"),
               ("vpn-code", "code", "10.77.10.55")]
VPN_STATE = pathlib.Path("/vpn-state/vpn")
# The private exit (gateway/compose.private.yaml): a fifth tunnel, to the owner's own WireGuard server,
# for the sites on its list. The hub keeps the list (the models' use_private_exit tool and the Private
# exit row write it); each tool's network reads it every 5 s (gateway/vpn-net.sh).
PRIVATE_EXIT = VPN and os.environ.get("PRIVATE_EXIT") == "yes"
PX_SITES = pathlib.Path("/vpn-state/private-exit/sites")
PX_CTL = "10.77.10.60"       # tunnel-private's control server
PX_MAX = 100
# Names the list refuses: the lab's own, and suffixes under which anyone has a name (the whole of
# github.io would take every site there along).
PX_LOCAL = (".local", ".lan", ".home", ".internal", ".arpa", ".ts.net", ".localhost", ".test", ".invalid")
PX_SHARED = {"co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "co.jp", "ne.jp", "com.cn", "com.br",
             "co.nz", "co.in", "com.mx", "co.kr", "com.tw", "com.hk", "com.sg", "github.io", "gitlab.io",
             "herokuapp.com", "vercel.app", "netlify.app", "pages.dev", "workers.dev", "web.app",
             "firebaseapp.com", "appspot.com", "blogspot.com", "cloudfront.net", "amazonaws.com",
             "azurewebsites.net", "fly.dev", "onrender.com", "ngrok.io", "ngrok-free.app"}
# The tools' networks (compose.vpn.yaml): Playwright and SearXNG fetch pages from anywhere, so
# whatever they send to /mcp may not write the list.
TOOL_NETS = {"10.77.10.53", "10.77.10.54", "10.77.10.55"}
VPN_ROTATE = pathlib.Path("/vpn-state/rotate/vpn.json")
# The Upgrades section: host/upgrades.py lists what is waiting with a verdict for each, and does what a
# button asks as root (the hub writes a request and never gets Docker or the repo).
UPG_ASK = pathlib.Path("/vpn-state/upgrade")
UPG_LIST = pathlib.Path("/vpn-state/upgrades.json")
UPG_RUN = pathlib.Path("/vpn-state/upgrade-run.json")
# DeepSeek cluster mode's switch (host/cluster.py, on both boxes): the hub writes deepseek or off, passes
# it on to the other box's hub, and reads what cluster.py did from cluster.json.
CLUSTER_SWITCH = pathlib.Path("/vpn-state/cluster")
CLUSTER_STATUS = pathlib.Path("/vpn-state/cluster.json")
CLUSTER_HALF_PORTS = {50052, 50060}   # pollux's half: llama.cpp's rpc-server, DeepSeek's rank 1 (cluster/)
UPG_MAX_S = 3 * 3600          # bstar-upgrades.service's TimeoutStartSec: a run quiet longer than this died
PENDING = {}    # model -> when its Load was pressed: "loading" before llama-swap lists it as starting
# The assistant's Gmail (host/gmail.py, pollux): each account on the chat page connects its own, in its
# Settings (open-webui/webpush.py); the hub shows only how many have, from gmail.json.
GMAIL_PUBLIC = pathlib.Path("/vpn-state/gmail.json")
# Counts across the assistant's accounts, and one line per account for the Assistant page
# (gateway/assistant/public.py): what each has set up, never what it holds
ACCOUNTS_PUBLIC = pathlib.Path("/vpn-state/assistant/accounts.json")
CHECK_NOW = pathlib.Path("/vpn-state/assistant/check-now")    # Check now: the assistant runs its checks
# Each account's Gmail as host/gmail.py keeps it (connected, the address, drafts, a refusal), and where the
# Assistant page's Disconnect goes: the same folder of asks as the chat page's (host/gmail.py request)
GMAIL_USERS = pathlib.Path("/vpn-state/gmail/users.json")
GMAIL_ASKS = pathlib.Path("/vpn-state/gmail-asks")
ACCOUNT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# The chat page owner's reminders and follow-ups (gateway/assistant/public.py writes what and when, nothing more)
REMINDERS_PUBLIC = pathlib.Path("/vpn-state/assistant/reminders.json")
# What the chat page remembers for its accounts: how many memories and when one last changed, never what they say
MEMORY_PUBLIC = pathlib.Path("/vpn-state/assistant/memory.json")

# ---- Sign-in -------------------------------------------------------------------------------------
# The hub and the Models page behind it (/models/, models/fetcher.py on 127.0.0.1:8090) ask for one
# password per box. make password stores only its PBKDF2 hash, as HUB_PASSWORD_HASH in .env. A signed-in
# browser holds a cookie signed with a key made from that hash, so a new password signs every browser
# out. With no hash set, nobody gets in: the sign-in page says how to set one. Machines get in without
# the password, each only where it needs to:
#   the other box's hub, over the link      /api/local, and the Load, Unload, VPN, Cluster and Upgrades buttons it passes on
#   this box's containers                   /mcp, the lab tools for the chat page (read-only)
#   Open WebUI's VPN badge                  /api/vpn, with the key the hub keeps in gateway/state/hub-key;
#                                           the code and terminal containers can reach the hub, so being
#                                           a container is not enough to switch the VPN
PASSWORD_HASH = os.environ.get("HUB_PASSWORD_HASH", "")
COOKIE = "bstar_hub"
SESSION_S = 30 * 86400
SESSION_KEY = hmac.new(PASSWORD_HASH.encode(), b"binarystar hub session", hashlib.sha256).digest()
KEY_FILE = pathlib.Path("/vpn-state/hub-key")
FETCHER = ("127.0.0.1", int(os.environ.get("FETCHER_PORT", "8090")))
PBKDF2_ROUNDS = 600_000
FAILS = {}                      # client address -> (wrong passwords in a row, when the last came)
CHECKING = threading.Lock()     # one password check at a time: each costs ~0.3 s of CPU


def hash_password(pw):
    salt = secrets.token_bytes(16)
    return f"pbkdf2_sha256:{PBKDF2_ROUNDS}:{salt.hex()}:{hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, PBKDF2_ROUNDS).hex()}"


def password_ok(pw):
    try:
        algo, rounds, salt, want = PASSWORD_HASH.split(":")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(rounds)).hex()
    except ValueError:
        return False
    return algo == "pbkdf2_sha256" and hmac.compare_digest(got, want)


def wait_before_try(ip):
    """Seconds this address must wait before its next try: none for the first five wrong passwords,
    then 15 s, doubling to at most 15 min."""
    n, last = FAILS.get(ip, (0, 0))
    return 0 if n < 5 else max(0, last + min(15 * 2 ** (n - 5), 900) - time.time())


def session_cookie():
    exp = str(int(time.time()) + SESSION_S)
    return exp + "." + hmac.new(SESSION_KEY, exp.encode(), hashlib.sha256).hexdigest()


def session_ok(value):
    exp, _, sig = (value or "").partition(".")
    return (bool(PASSWORD_HASH) and exp.isdigit() and int(exp) > time.time()
            and hmac.compare_digest(sig, hmac.new(SESSION_KEY, exp.encode(), hashlib.sha256).hexdigest()))


def hub_key():
    """The key Open WebUI's VPN badge sends with its switch (gateway/open-webui/vpn_status.py), made
    once and kept in gateway/state, which Open WebUI mounts read-only and no tool container mounts."""
    try:
        return KEY_FILE.read_text().strip()
    except OSError:
        pass
    key = secrets.token_hex(32)
    try:
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
        return key
    except FileExistsError:
        return KEY_FILE.read_text().strip()
    except OSError as e:
        print(f"no key for the VPN badge ({e}): only this page can switch the VPN", flush=True)
        return ""


HUB_KEY = ""
PEER_IP = (urllib.parse.urlsplit(PEER.split("=", 1)[1]).hostname or "") if "=" in PEER else ""   # its link address
BRIDGES = {"t": 0, "nets": []}


def bridges():
    """This box's Docker networks (docker0 and the compose networks, br-*), from the host's routes."""
    if time.time() - BRIDGES["t"] > 60:
        nets = []
        try:
            for line in open("/proc/net/route").read().splitlines()[1:]:
                f = line.split()
                if f[0] == "docker0" or f[0].startswith("br-"):
                    dest, mask = (socket.inet_ntoa(struct.pack("<I", int(x, 16))) for x in (f[1], f[7]))
                    nets.append(ipaddress.ip_network(f"{dest}/{mask}", strict=False))
        except (OSError, ValueError, IndexError):
            pass
        BRIDGES.update(t=time.time(), nets=nets)
    return BRIDGES["nets"]


def host_ok(host):
    """Turn away a name that isn't one of the box's own: a site that points its own name at this
    box's address (DNS rebinding) would otherwise read the page as if it were that site."""
    name = urllib.parse.urlsplit("//" + (host or "").strip().lower()).hostname or ""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return bool(name) and ("." not in name or name.endswith((".local", ".ts.net")))


def esc_html(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def set_password():
    """make password: ask for the password twice and store its hash in this box's .env."""
    env = pathlib.Path(__file__).resolve().parent.parent / ".env"
    pw = getpass.getpass("New password for the hub and the Models page on this box: ")
    if len(pw) < 10:
        raise SystemExit("Use at least 10 characters.")
    if getpass.getpass("Again: ") != pw:
        raise SystemExit("The two didn't match; nothing changed.")
    line = "HUB_PASSWORD_HASH=" + hash_password(pw)
    text = env.read_text() if env.exists() else ""
    if re.search(r"(?m)^HUB_PASSWORD_HASH=.*$", text):
        text = re.sub(r"(?m)^HUB_PASSWORD_HASH=.*$", lambda m: line, text)
    else:
        text += ("" if text.endswith("\n") or not text else "\n") + line + "\n"
    env.write_text(text)
    print(f"Saved its hash in {env}. Restarting the hub signs every browser out.")

# What each box runs: (port, path for the link). Status is a plain TCP check of the port.
PORTS = {"castor": [8080, 8081, 8090], "pollux": [3000, 3001, 4000, 8080, 8090, 9090]}


def tcp(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def listening(ports):
    """Which of these local ports are listening, or connected to the other box, read from the kernel's
    table: connecting to see would be taken as the peer by a cluster half waiting on its port. A
    connection to anything else is an outgoing one that happened to get that port."""
    found = set()
    for f in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            for line in pathlib.Path(f).read_text().splitlines()[1:]:
                p = line.split()
                port = int(p[1].rsplit(":", 1)[1], 16)
                if port not in ports:
                    continue
                if p[3] == "0A":                                  # LISTEN
                    found.add(port)
                elif p[3] == "01" and f.endswith("tcp") and PEER_IP:   # ESTABLISHED, from the other box
                    if socket.inet_ntoa(struct.pack("<I", int(p[2].split(":")[0], 16))) == PEER_IP:
                        found.add(port)
        except (OSError, ValueError, IndexError, struct.error):
            continue
    return found


def get_json(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def updates():
    """A summary of host/updates.py's last check and scan (README, "Updates"), or None before the first."""
    vals = {}
    for name in ("bstar_updates.prom", "bstar_vulns.prom", "bstar_models.prom"):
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
            "checked": vals.get("bstar_updates_last_run_seconds"), "scanned": vals.get("bstar_vulnscan_last_run_seconds"),
            # host/updates.py models: copies with newer files upstream, and copies that differ otherwise
            "models": total("bstar_model_upstream_status{", 'status="updated"'),
            "models_odd": total("bstar_model_upstream_status{", 'status="removed"') + total("bstar_model_upstream_status{", 'status="differs"'),
            "models_checked": vals.get("bstar_modelcheck_last_run_seconds")}


def local():
    """Facts about this box, also served to the other box's hub."""
    out = {"box": BOX, "time": int(time.time())}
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
    # castor serves the cluster model on :8081; pollux lends its GPU through a half that listens for castor
    out["cluster"] = tcp("127.0.0.1", 8081, 0.5) or bool(listening(CLUSTER_HALF_PORTS))
    out["cluster_mode"] = cluster_mode()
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
    out["vpn"] = vpn()
    out["gmail"] = gmail()
    out["reminders"] = reminders()
    out["memory"] = memory()
    out["assistant"] = assistant_page()
    out["traffic"] = traffic()
    out["inflight"] = open_requests()
    try:
        out["downloads"] = [{"model": j["repo"], "have": j["have"], "total": j["total"], "status": j["status"],
                             "rate": j.get("rate", 0), "eta": j.get("eta")}
                            for j in get_json("http://127.0.0.1:8090/api/jobs", 3)
                            if j["status"] not in ("done", "failed", "cancelled", "deleted")]
    except Exception:
        out["downloads"] = []
    out["updates"] = updates()
    out["upgrades"] = upgrades()
    out.update(host())
    return out


# Traffic through each container's network, for the diagram's lines: host/memory.py names each running
# container's veth (every 15 s), and the hub reads those counters itself on each pass (every ~3 s; it
# shares the host's network, so /sys/class/net is the host's). Containers sharing a network (a tool
# and its tunnel) report the same bytes.
TRAFFIC = {"mtime": 0.0, "map": {}, "last": {}, "rates": {}}


def traffic():
    """{container: bytes a second in and out}: the larger of the last two readings, so a line stays
    lit across the short gaps between a stream's chunks."""
    try:
        mtime = NETDEV.stat().st_mtime
        if mtime != TRAFFIC["mtime"]:
            found = {}
            for line in NETDEV.read_text().splitlines():
                if line.startswith("bstar_container_netdev{"):
                    lab = dict(re.findall(r'(\w+)="([^"]*)"', line))
                    if re.fullmatch(r"[\w.-]+", lab.get("device", "")):
                        found.setdefault(lab.get("container", ""), []).append(lab["device"])
            TRAFFIC["mtime"], TRAFFIC["map"] = mtime, found
    except OSError:
        return {}
    now, out = time.monotonic(), {}
    for name, devs in TRAFFIC["map"].items():
        try:
            total = sum(int((pathlib.Path("/sys/class/net", d, "statistics") / f).read_text())
                        for d in devs for f in ("rx_bytes", "tx_bytes"))
        except (OSError, ValueError):
            continue        # the container restarted since memory.py looked: a new veth soon
        prev, TRAFFIC["last"][name] = TRAFFIC["last"].get(name), (now, total)
        if not prev or now - prev[0] < 0.5 or total < prev[1]:
            continue        # first reading, too soon after the last one, or a new veth
        rates = (TRAFFIC["rates"].get(name, [])[-1:] + [(total - prev[1]) / (now - prev[0])])
        TRAFFIC["rates"][name] = rates
        out[name] = int(max(rates))
    return out


# Requests llama-swap is passing to a model right now, from its own event stream (/api/events, the
# feed behind its activity view): each request as it starts and as it ends, whatever engine answers
# it, so a Halogen model counts too. The stream's first event is a snapshot of what is open. A
# finished request stays listed for LINGER seconds, so one shorter than the hub's 3-s pass still shows.
INFLIGHT = {}       # request id -> {"model", "path", "t": when it was first seen, "end": when it finished}
LINGER = 4
QUIET_PATHS = re.compile(r"/(metrics|health|props|slots|models|running)$")    # polls, not requests


def collect_inflight():
    def seen(q):
        path = q.get("req_path") or ""
        if q.get("id") is not None and not QUIET_PATHS.search(path):
            INFLIGHT.setdefault(str(q["id"]), {"t": time.time()}).update(model=q.get("model") or "", path=path)
    while True:
        try:
            # a long quiet spell ends the read; reconnecting gets a fresh snapshot
            with urllib.request.urlopen("http://127.0.0.1:8080/api/events", timeout=300) as r:
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    ev = json.loads(line[5:])
                    if ev.get("type") != "inflight":
                        continue
                    d = ev.get("data")
                    d = json.loads(d) if isinstance(d, str) else d or {}
                    if d.get("operation") == "snapshot":
                        INFLIGHT.clear()
                        for q in d.get("requests") or []:
                            seen(q)
                    elif d.get("operation") == "upsert":
                        seen(d.get("request") or {})
                    elif d.get("operation") == "remove" and str(d.get("id")) in INFLIGHT:
                        INFLIGHT[str(d.get("id"))]["end"] = time.time()
                        for k, q in list(INFLIGHT.items()):
                            if time.time() - q.get("end", time.time()) > LINGER:
                                INFLIGHT.pop(k, None)
        except Exception:
            pass
        INFLIGHT.clear()        # llama-swap restarted or reloaded its config: nothing is open
        time.sleep(3)


# The writing speed now, not Prometheus' minute-long average (which also moves only when a reply
# ends: the engines add a reply's tokens to their totals as it finishes). While llama-swap has a
# request open on a loaded model, this reads that model's /slots once a second: llama.cpp and Halogen
# count each slot's tokens as they are written (llama.cpp under next_token, Halogen at the top). A
# slot counted with no token yet is reading its prompt: both count the prompt's tokens read so far as
# they go (n_prompt_tokens_processed, in steps of a batch, 1–2k tokens) and those taken from the prompt
# cache, but neither says how long the prompt is, so the hub shows how far it has read, not a share.
# Image, video and music models have no /slots.
SLOTS_ENGINES = ("llama.cpp", "Halogen", "Gufo")
LIVE_TOK = {}       # model -> {"tps", "written", "reading": slots, "read", "cached", "read_tps"}: see collect_live
LIVE_SEEN = {}      # (model, slot) -> (task, tokens written, prompt tokens read) at the last look
LIVE_RATE = {}      # model -> [(time, tokens written, prompt tokens read: each counted since first seen)], ~3 s
NO_SLOTS = {}       # model -> when its /slots last failed: not asked again for a minute
LIVE_TOTAL = {}     # model -> [tokens written, prompt tokens read] since the hub started, for /metrics


def slots(model):
    """(slot, task, tokens written, reading its prompt, prompt tokens read, from the cache) for each
    slot of model that is working."""
    out = []
    for s in get_json(f"http://127.0.0.1:8080/upstream/{urllib.parse.quote(model, safe='')}/slots", 2) or []:
        if not isinstance(s, dict) or not s.get("is_processing"):
            continue
        nt = s.get("next_token")
        nt = (nt[0] if isinstance(nt, list) and nt else nt) if nt else {}
        n = int(s.get("n_decoded", (nt or {}).get("n_decoded", 0)) or 0)
        out.append((s.get("id"), s.get("id_task"), n, n == 0, int(s.get("n_prompt_tokens_processed") or 0),
                    int(s.get("n_prompt_tokens_cache") or 0)))
    return out


def collect_live():
    while True:
        t0 = time.time()
        try:
            snap = SNAP["local"] or {}
            ready, engines = set(snap.get("loaded") or []), snap.get("engines") or {}
            busy = {q["model"] for q in list(INFLIGHT.values()) if "end" not in q and q.get("model")}
            for m in list(LIVE_TOK):
                if m not in busy:
                    LIVE_TOK.pop(m, None)
                    LIVE_RATE.pop(m, None)
            for k in [k for k in LIVE_SEEN if k[0] not in busy]:
                LIVE_SEEN.pop(k, None)
            for m in busy & ready:
                if engines.get(m) not in SLOTS_ENGINES or t0 - NO_SLOTS.get(m, 0) < 60:
                    continue
                try:
                    working = slots(m)
                except Exception:
                    NO_SLOTS[m] = time.time()
                    LIVE_TOK.pop(m, None)
                    continue
                now, new, new_read = time.time(), 0, 0
                for sid, task, n, _, rd, _ in working:
                    last = LIVE_SEEN.get((m, sid))
                    if last and last[0] == task and n >= last[1] and rd >= last[2]:
                        new, new_read = new + n - last[1], new_read + rd - last[2]
                    elif last:           # a new reply on this slot since the last look: all of it is new
                        new, new_read = new + n, new_read + rd
                    LIVE_SEEN[(m, sid)] = (task, n, rd)
                tot = LIVE_TOTAL.setdefault(m, [0, 0])
                tot[0], tot[1] = tot[0] + new, tot[1] + new_read
                for k in [k for k in LIVE_SEEN if k[0] == m and k[1] not in {w[0] for w in working}]:
                    LIVE_SEEN.pop(k, None)
                rate = LIVE_RATE.setdefault(m, [])
                rate.append((now, (rate[-1][1] if rate else 0) + new, (rate[-1][2] if rate else 0) + new_read))
                while len(rate) > 2 and now - rate[1][0] >= 3:
                    rate.pop(0)
                span = rate[-1][0] - rate[0][0]
                per_s = lambda k: round((rate[-1][k] - rate[0][k]) / span, 1) if span >= 0.8 else None
                reading = [w for w in working if w[3]]
                LIVE_TOK[m] = {"tps": per_s(1), "written": sum(w[2] for w in working), "reading": len(reading),
                               "read": sum(w[4] for w in reading), "cached": sum(w[5] for w in reading),
                               "read_tps": per_s(2) if reading else None, "slots": len(working)}
        except Exception as e:
            print("hub: live tokens:", e, flush=True)
        time.sleep(max(0.2, 1 - (time.time() - t0)))


def open_requests():
    """llama-swap's open requests now (and those finished in the last LINGER seconds)."""
    now = time.time()
    return [{"model": q["model"], "path": q["path"], "age": int(now - q["t"]), "done": "end" in q}
            for q in list(INFLIGHT.values()) if now - q["t"] < 3600 and now - q.get("end", now) <= LINGER]


def live_metrics():
    """The live counts for Prometheus (ops/prometheus.yml, job hub, every 2 s): tokens written and
    prompt tokens read as the engines count them, so Grafana's rate of them is the speed of the last
    seconds, not the minute-late average of the totals llama.cpp adds to only when a reply ends."""
    q = lambda v: str(v).replace("\\", "\\\\").replace('"', '\\"')
    out = ["# HELP bstar_live_tokens_written_total Tokens written, counted by the engine as it writes (hub, /slots).",
           "# TYPE bstar_live_tokens_written_total counter"]
    out += [f'bstar_live_tokens_written_total{{model="{q(m)}"}} {t[0]}' for m, t in sorted(LIVE_TOTAL.items())]
    out += ["# HELP bstar_live_prompt_tokens_read_total Prompt tokens read, counted by the engine as it reads (hub, /slots).",
            "# TYPE bstar_live_prompt_tokens_read_total counter"]
    out += [f'bstar_live_prompt_tokens_read_total{{model="{q(m)}"}} {t[1]}' for m, t in sorted(LIVE_TOTAL.items())]
    open_ = {}
    for r in open_requests():
        if not r["done"]:
            open_[r["model"]] = open_.get(r["model"], 0) + 1
    out += ["# HELP bstar_live_requests_open Requests llama-swap is passing to the model now.",
            "# TYPE bstar_live_requests_open gauge"]
    out += [f'bstar_live_requests_open{{model="{q(m)}"}} {open_.get(m, 0)}' for m in sorted(set(open_) | set(LIVE_TOTAL))]
    return "\n".join(out) + "\n"


def live_status():
    """What each box's models are doing this second, for the Models page (its box cards): the live
    token counts, the models with a request open, and those loaded."""
    def pick(b):
        return {"live": b.get("live") or {}, "open": [q["model"] for q in b.get("inflight") or [] if not q.get("done")],
                "loaded": b.get("loaded") or [], "llm": b.get("llm"), "cluster": b.get("cluster")}
    out = {BOX: pick(local_now())}
    if "=" in PEER:
        name = PEER.split("=", 1)[0]
        out[name] = pick(SNAP["peer"]) if SNAP["peer"] and time.time() - SNAP["peer_t"] < 20 else {"down": True}
    return out


def local_now():
    """The last snapshot of this box, with what changes by the second read now: open requests, live tokens."""
    return {**(SNAP["local"] or local()), "inflight": open_requests(), "live": dict(LIVE_TOK), "live_t": time.time()}


def engine(cmd):
    """Which engine a llama-swap entry runs, from the first word of its command."""
    word = (cmd.split() or [""])[0].rsplit("/", 1)[-1]
    for prefix, name in (("llama-server", "llama.cpp"), ("sd-server", "sd.cpp"), ("halogen", "Halogen"),
                         ("comfyui", "ComfyUI"), ("gufo", "Gufo"), ("loom", "Loom"), ("whisper", "whisper.cpp")):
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
    ("mem_age", "time() - bstar_memory_last_run_seconds"),
]
# The last hour, one point a minute, for the sparklines.
SERIES = [
    ("gen", "sum by (instance) (rate(bstar_llm_tokens_predicted_total[2m]))"),
    ("watts", "sum by (instance) (llamaswap_gpu_power_draw_watts)"),
    ("gpu", "bstar_gpu_memory_used_bytes"),
    # traffic on the port this box's internet traffic leaves by, in and out, bits per second
    ("net", 'sum by (instance) ((rate(node_network_receive_bytes_total[2m]) + rate(node_network_transmit_bytes_total[2m]))'
            ' * on(instance, device) bstar_net_port{internet="1"}) * 8'),
]
# Network ports, per box and device: (key, PromQL), bits per second. The role (router cable, link,
# Wi-Fi) comes from bstar-exporter; speeds, traffic and Wi-Fi signal from node_exporter.
NICS = '{device=~"enp.*|wlp.*"}'
NET = [
    ("rx", f"rate(node_network_receive_bytes_total{NICS}[1m]) * 8"),
    ("tx", f"rate(node_network_transmit_bytes_total{NICS}[1m]) * 8"),
    ("speed", f"node_network_speed_bytes{NICS} * 8 > 0"),
    ("wrx", "node_wifi_station_receive_bits_per_second"),
    ("wtx", "node_wifi_station_transmit_bits_per_second"),
    ("dbm", "node_wifi_station_signal_dbm"),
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
    # host/memory.py: GPU memory per model (and other GPU users), RAM per container.
    for key, q, label in (("gmem", "bstar_model_gpu_memory_bytes", "model"),
                          ("gother", "bstar_gpu_memory_other_bytes", "process"),
                          ("cmem", "bstar_container_memory_bytes", "container")):
        for r in pq(q):
            box(r["metric"]).setdefault(key, {})[r["metric"].get(label, "")] = num(r["value"][1])
    # Every container (host/memory.py, every 15 s), with host/updates.py's image checks (hourly) and
    # vulnerability scan (weekly) beside it.
    for r in pq("bstar_container_info"):
        m = r["metric"]
        box(m).setdefault("ct", {})[m.get("container", "")] = {k: m.get(k, "") for k in ("image", "state", "health", "project", "policy")}
    for key, q in (("started", "bstar_container_started_seconds"), ("finished", "bstar_container_finished_seconds"),
                   ("exit", "bstar_container_exit_code"), ("restarts", "bstar_container_restarts"),
                   ("restarts_1h", "delta(bstar_container_restarts[1h])"),
                   ("cpu", "rate(bstar_container_cpu_seconds_total[1m])"), ("ram", "bstar_container_memory_bytes"),
                   ("newer", "bstar_image_outdated"), ("stale", "bstar_container_restart_needed")):
        for r in pq(q):
            c = box(r["metric"]).get("ct", {}).get(r["metric"].get("container", ""))
            if c is not None:
                c[key] = num(r["value"][1])
    for r in pq("bstar_container_image_info"):
        c = box(r["metric"]).get("ct", {}).get(r["metric"].get("container", ""))
        if c is not None and r["metric"].get("version"):
            c["version"] = r["metric"]["version"]
    for r in pq('bstar_image_vulnerabilities{severity=~"CRITICAL|HIGH"} > 0'):
        m = r["metric"]
        box(m).setdefault("vuln", {}).setdefault(m.get("image", ""), {})[m.get("severity", "").lower()] = num(r["value"][1])
    for r in pq("bstar_net_port"):
        d = box(r["metric"]).setdefault("net", {}).setdefault(r["metric"].get("device", ""), {})
        d["role"], d["inet"] = r["metric"].get("role", ""), r["metric"].get("internet") == "1"
    for key, q in NET:
        for r in pq(q):
            box(r["metric"]).setdefault("net", {}).setdefault(r["metric"].get("device", ""), {})[key] = num(r["value"][1])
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
        p = SNAP["peer"] or {}
        # every second while the other box is answering, so its live tokens are as fresh as this box's
        time.sleep(1 if p.get("live") or any(not q.get("done") for q in p.get("inflight") or []) else 3)


def status():
    boxes = {BOX: local_now()}
    if "=" in PEER:
        name = PEER.split("=", 1)[0]
        fresh = SNAP["peer"] and time.time() - SNAP["peer_t"] < 20
        boxes[name] = SNAP["peer"] if fresh else {"box": name, "down": True, "error": SNAP["peer_err"]}
    peer_age = int(time.time() - SNAP["peer_t"]) if SNAP["peer_t"] else None
    return {"self": BOX, "boxes": boxes, "nas": SNAP["nas"], "nas_host": NAS_HOST, "time": int(time.time()),
            "peer_age": peer_age, "prom": SNAP["prom"]}


# The same facts as tools for the chat page (Open WebUI connects to /mcp as an MCP server), so a
# model can answer "what's loaded?" or "is castor busy?". MCP's Streamable HTTP transport, the
# plain-JSON half of it: each POST carries one JSON-RPC message and gets one JSON answer.
SERVICES = {3000: "chat page (Open WebUI)", 3001: "Grafana", 4000: "LiteLLM gateway", 8080: "llama-swap", 8090: "model fetcher",
            9090: "Prometheus"}     # 8081, the cluster model, is "cluster mode"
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
# Only on the box with the private exit (PRIVATE_EXIT).
PX_TOOLS = [
    {"name": "use_private_exit",
     "description": "Send one website through the private exit: the user's own server, whose address sites trust, "
                    "instead of the rotating NordVPN addresses that web search, page reading, the terminal and its "
                    "browser use. Use it when a site walls you off: a CAPTCHA or 'verify you are human' page, a "
                    "Cloudflare or bot check, 403 or 429 'access denied', 'unusual activity', or a sign-in that asks "
                    "to confirm a new device. Use it also before signing in, ordering, booking or paying on a site, "
                    "so the account always sees one steady address. Not for searching or for sites that work. The "
                    "site and all its subdomains move within 5 seconds and stay until removed; then reload the page. "
                    "If the page still fails, or parts of it don't load, add the domain they come from too (a "
                    "separate sign-in or checkout domain).",
     "inputSchema": {"type": "object", "properties": {
         "site": {"type": "string", "description": "The site's domain, e.g. example.com (a web address works too)."},
         "reason": {"type": "string", "description": "What walled you off, or what you are about to do there."}},
         "required": ["site"]}},
    {"name": "stop_private_exit",
     "description": "Take a website off the private exit: it goes through the rotating NordVPN addresses again.",
     "inputSchema": {"type": "object", "properties": {
         "site": {"type": "string", "description": "The site's domain, as private_exit_sites lists it."}},
         "required": ["site"]}},
    {"name": "private_exit_sites",
     "description": "The websites that go through the private exit (the user's own server) instead of NordVPN, "
                    "and whether the private exit is up.",
     "inputSchema": {"type": "object", "properties": {}}},
]
PX_WRITES = {"use_private_exit", "stop_private_exit"}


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
        cm = b.get("cluster_mode") or {}
        lines.append("  cluster mode: " + (("on" + (" (DeepSeek V4.1 Flash)" if cm.get("model") == "deepseek" and cm.get("state") == "on" else ""))
                                           if b.get("cluster") else "starting DeepSeek V4.1 Flash" if cm.get("state") == "starting" else "off"))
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


def px_sites():
    """The private exit's list: [{site, t, by, why}], oldest first."""
    out = []
    try:
        for line in PX_SITES.read_text().splitlines():
            f = line.split("\t")
            if f and f[0]:
                out.append({"site": f[0], "t": int(f[1]) if len(f) > 1 and f[1].isdigit() else 0,
                            "by": f[2] if len(f) > 2 else "", "why": f[3] if len(f) > 3 else ""})
    except OSError:
        pass
    return out


def px_save(sites):
    PX_SITES.parent.mkdir(parents=True, exist_ok=True)
    tmp = PX_SITES.with_suffix(".tmp")
    tmp.write_text("".join(f"{x['site']}\t{x['t']}\t{x['by']}\t{x['why']}\n" for x in sites))
    tmp.chmod(0o644)
    os.replace(tmp, PX_SITES)


def px_name(site):
    """A site as the list keeps it (example.com), or ValueError saying why not."""
    s = (site or "").strip().lower()
    s = re.sub(r"^[a-z][a-z0-9+.-]*://", "", s)
    s = re.split(r"[/?#]", s, 1)[0].rsplit("@", 1)[-1]
    s = re.sub(r":\d+$", "", s).strip(".")
    s = re.sub(r"^(\*\.|www\.)", "", s)
    try:
        s = s.encode("idna").decode() if s else s
    except UnicodeError:
        raise ValueError(f"{site!r} isn't a domain")
    if not s:
        raise ValueError("give a domain, e.g. example.com")
    try:
        ipaddress.ip_address(s)
    except ValueError:
        pass
    else:
        raise ValueError("give the site's domain, not an address")
    if (len(s) > 253 or "." not in s
            or not re.fullmatch(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}", s) or s.split(".")[-1].isdigit()):
        raise ValueError(f"{site!r} isn't a domain")
    if s.endswith(PX_LOCAL) or s.split(".")[0] in ("castor", "pollux") and s.count(".") == 1:
        raise ValueError(f"{s} is a name inside the home network, not a website")
    if s in PX_SHARED:
        raise ValueError(f"{s} is shared by many sites; give the site's own name under it")
    return s


def px_change(action, site, by="you", why=""):
    """Add a site to the private exit's list or take one off: (code, answer)."""
    if not PRIVATE_EXIT:
        return 404, {"error": "no private exit on this box"}
    try:
        name = px_name(site)
    except ValueError as e:
        return 400, {"error": str(e)}
    sites = px_sites()
    have = next((x for x in sites if x["site"] == name), None)
    if action == "add":
        if have:
            return 200, {"ok": True, "site": name, "already": True}
        if any(name.endswith("." + x["site"]) for x in sites):
            return 200, {"ok": True, "site": name, "already": True}
        if len(sites) >= PX_MAX:
            return 409, {"error": f"the list holds {PX_MAX} sites; remove some first"}
        why = re.sub(r"\s+", " ", why or "").strip()[:160]
        sites = [x for x in sites if not x["site"].endswith("." + name)]   # example.com covers shop.example.com
        sites.append({"site": name, "t": int(time.time()), "by": by, "why": why})
    elif action == "remove":
        if not have:
            return 404, {"error": f"{name} isn't on the list"}
        sites = [x for x in sites if x is not have]
    else:
        return 400, {"error": "action is add or remove"}
    px_save(sites)
    return 200, {"ok": True, "site": name}


def px_status():
    """The private exit: its tunnel's state and exit, and the list; None on a box without it."""
    if not PRIVATE_EXIT:
        return None
    out = {"status": None, "sites": px_sites()}
    if vpn_want() == "off":      # no tunnels: the hub wouldn't get an answer, only wait for one
        return out
    try:
        out["status"] = get_json(f"http://{PX_CTL}:8000/v1/vpn/status", 1)["status"]
        ip = get_json(f"http://{PX_CTL}:8000/v1/publicip/ip", 1)
        out.update(ip=ip.get("public_ip"), city=ip.get("city"), country=ip.get("country"))
    except Exception:
        pass
    return out


def px_state_text(p):
    if vpn_want() == "off":
        return "The VPN is off right now, so every site, listed or not, uses the home connection; the list applies once it is on."
    if p["status"] == "running" and p.get("ip"):
        return f"The private exit is up ({', '.join(x for x in (p.get('city'), p.get('country')) if x) or 'connected'})."
    return "The private exit is down right now: the listed sites can't be reached until it is back (they never fall back to NordVPN or the home connection)."


def use_private_exit(site="", reason=""):
    code, out = px_change("add", site, "model", reason)
    if code != 200:
        raise ValueError(out["error"])
    name, p = out["site"], px_status()
    head = (f"{name} was already on the private exit." if out.get("already") else
            f"{name} and its subdomains now go through the private exit, for new connections within 5 seconds.")
    return (f"{head} {px_state_text(p)} Reload the page (a page already open keeps its old connections until "
            f"then). If it still walls you off or parts don't load, add the domain they come from with this tool.")


def stop_private_exit(site=""):
    code, out = px_change("remove", site)
    if code != 200:
        raise ValueError(out["error"])
    return f"{out['site']} goes through the rotating NordVPN addresses again, for new connections within 5 seconds."


def private_exit_sites():
    p = px_status()
    lines = [px_state_text(p)]
    lines += [f"{x['site']} (added by {'the model' if x['by'] == 'model' else 'the user'}"
              f"{', ' + time.strftime('%Y-%m-%d', time.localtime(x['t'])) if x['t'] else ''}"
              f"{': ' + x['why'] if x['why'] else ''})" for x in p["sites"]] or ["No sites on the list."]
    return "\n".join(lines)


def mcp(msg, may_write=True):
    """One JSON-RPC message in, its answer out (None for a notification). may_write: the request may
    change the private exit's list (it came from Open WebUI, not from a tool that fetches web pages)."""
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "binarystar", "title": "Binary Star", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS + (PX_TOOLS if PRIVATE_EXIT else [])}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        fns = {"lab_status": lab_status, "list_models": list_models}
        if PRIVATE_EXIT:
            fns.update(use_private_exit=use_private_exit, stop_private_exit=stop_private_exit,
                       private_exit_sites=private_exit_sites)
        fn = fns.get(name)
        if not fn:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"no tool {name}"}}
        if name in PX_WRITES and not may_write:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": "not from here"}}
        try:
            kw = {k: str(args[k]) for k in ("site", "reason") if k in args and name in PX_WRITES}
            result = {"content": [{"type": "text", "text": fn(**kw)}], "isError": False}
        except Exception as e:
            result = {"content": [{"type": "text", "text": f"failed: {e}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def vpn_want():
    try:
        return "off" if VPN_STATE.read_text().strip() == "off" else "on"
    except OSError:
        return "on"


def vpn():
    """The VPN switch and what the tunnel does now; None on a box without the VPN."""
    if not VPN:
        return None
    try:
        log = json.loads(VPN_ROTATE.read_text())
    except (OSError, ValueError):
        log = {}
    tunnels = []
    for name, tool, addr in VPN_TUNNELS:
        t = {"name": name, "tool": tool, "status": None}
        try:
            t["status"] = get_json(f"http://{addr}:8000/v1/vpn/status", 1)["status"]
            ip = get_json(f"http://{addr}:8000/v1/publicip/ip", 1)
            t.update(ip=ip.get("public_ip"), city=ip.get("city"), country=ip.get("country"))
        except Exception:
            pass      # no tunnel: switched off, or still starting
        r = log.get("tunnels", {}).get(name) or {}
        if r.get("ip") and r.get("ip") == t.get("ip"):
            t.update(since=r.get("since"), due=r.get("due"), via=r.get("via"))
        tunnels.append(t)
    # the four Gluetun tunnels behind the three tools (gateway/compose.vpn.yaml): which one is the spare
    spare = [{"name": k, **v} for k, v in (log.get("pool") or {}).items() if v.get("use") in ("spare", "draining")]
    up = sum(1 for t in tunnels if t["status"] == "running" and t.get("ip"))
    return {"want": vpn_want(), "tunnels": tunnels, "up": up, "any": any(t["status"] for t in tunnels),
            "moves": log.get("moves", [])[-5:], "spare": spare, "private": px_status()}


def vpn_switch(want):
    """Turn the VPN on or off on whichever box has it: write the switch, host/vpn.py does the rest."""
    if want not in ("on", "off"):
        return 400, {"error": "want on or off"}
    if not VPN:
        if "=" not in PEER:
            return 404, {"error": "no VPN on this box"}
        base = PEER.split("=", 1)[1].rstrip("/")
        req = urllib.request.Request(base + "/api/vpn", method="POST", data=json.dumps({"want": want}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            out = r.status, json.load(r)
        try:
            SNAP["peer"], SNAP["peer_t"] = get_json(base + "/api/local", 6), time.time()
        except Exception:
            pass
        return out
    tmp = VPN_STATE.with_suffix(".tmp")
    tmp.write_text(want + "\n")
    os.replace(tmp, VPN_STATE)
    SNAP["local"] = local()
    return 200, {"ok": True, "want": want}


def px_api(action, site, passed_on=False):
    """The Private exit row's Add and Remove: here, or passed on to the box that has it."""
    if PRIVATE_EXIT or passed_on or "=" not in PEER:
        return px_change(action, site)
    base = PEER.split("=", 1)[1].rstrip("/")
    req = urllib.request.Request(base + "/api/private-exit", method="POST",
                                 data=json.dumps({"action": action, "site": site}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            out = r.status, json.load(r)
    except urllib.error.HTTPError as e:
        out = e.code, json.load(e)
    try:
        SNAP["peer"], SNAP["peer_t"] = get_json(base + "/api/local", 6), time.time()
    except Exception:
        pass
    return out


def gmail():
    """How many accounts connected Gmail (host/gmail.py's gmail.json), how many with drafts, how many Google
    refuses now, and how many accounts use the assistant; None on a box where it isn't installed."""
    try:
        g = json.loads(GMAIL_PUBLIC.read_text())
    except (OSError, ValueError):
        return None
    try:
        a = json.loads(ACCOUNTS_PUBLIC.read_text())
    except (OSError, ValueError):
        a = {}
    return {"client": bool(g.get("client_id") and g.get("redirect_uri")), "accounts": int(g.get("accounts") or 0),
            "drafts": int(g.get("drafts") or 0), "errors": int(g.get("errors") or 0),
            "users": int(a.get("accounts") or 0), "phones": int(a.get("devices") or 0)}


def reminders():
    """The assistant's reminders and follow-ups, soonest first; None on a box without the assistant."""
    try:
        r = json.loads(REMINDERS_PUBLIC.read_text())
    except (OSError, ValueError):
        return None
    return [{"kind": x.get("kind"), "text": str(x.get("text") or "")[:200], "at": int(x.get("at") or 0),
             "repeat": x.get("repeat") or ""} for x in (r.get("items") or [])[:20]]


def gmail_pending():
    """Accounts with a Connect or Disconnect that host/gmail.py hasn't carried out yet."""
    busy = set()
    for f in GMAIL_ASKS.glob("*.ask"):
        try:
            busy.add(json.loads(f.read_text()).get("user"))
        except (OSError, ValueError):
            pass
    return busy


def assistant_page():
    """The Assistant page: each chat page account, what its Assistant has (Gmail, phones, reminders, watcher,
    memories, brief: states and counts, never mail or what a reminder or memory says), and the setup. None
    on a box without the assistant."""
    try:
        a = json.loads(ACCOUNTS_PUBLIC.read_text())
    except (OSError, ValueError):
        return None
    try:
        g = json.loads(GMAIL_USERS.read_text())
    except (OSError, ValueError):
        g = {}
    try:
        pub = json.loads(GMAIL_PUBLIC.read_text())
    except (OSError, ValueError):
        pub = {}
    mail, busy = g.get("users") or {}, gmail_pending()
    people = []
    for r in a.get("people") or []:
        if not ACCOUNT_ID.fullmatch(str(r.get("id") or "")):
            continue
        m = mail.get(r["id"]) or {}
        people.append({**{k: r.get(k) for k in ("id", "name", "role", "owner", "active", "brief", "brief_next", "uses",
                                                  "devices", "reminders", "next_reminder", "watcher", "paused_until",
                                                  "quiet", "mail_watch", "meetings", "sent_today", "daily_limit",
                                                  "last_check", "memories", "about_you")},
                       "check": check_view(r.get("check")),
                       "gmail": {"connected": bool(m.get("connected")), "account": str(m.get("account") or "")[:120],
                                 "drafts": bool(m.get("drafts")), "calendar": str(m.get("calendar") or "")[:8], "drive": bool(m.get("drive")),
                                 "error": str(m.get("error") or "")[:200],
                                 "since": int(m.get("t") or 0), "busy": r["id"] in busy}})
    c = g.get("client") or {}
    return {"people": people, "updated": int(a.get("updated") or 0),
            "client": bool(c.get("client_id") or pub.get("client_id")),
            "redirect_uri": str(c.get("redirect_uri") or pub.get("redirect_uri") or "")[:200],
            "gmail_t": int(pub.get("t") or 0)}


def check_view(c):
    """An account's last check, as the assistant published it: when, ok, how many calls, what failed."""
    if not isinstance(c, dict):
        return None
    return {"t": int(c.get("t") or 0), "ok": bool(c.get("ok")), "calls": int(c.get("calls") or 0),
            "failed": [{"name": str(f.get("name") or "")[:40], "note": str(f.get("note") or "")[:160]}
                       for f in (c.get("failed") or [])[:8] if isinstance(f, dict)]}


def assistant_change(want, user, passed_on=False):
    """The Assistant page's buttons. Disconnect: revoke one account's Gmail at Google and delete it from
    pollux (host/gmail.py, as the chat page's own Disconnect does). Check now: the assistant runs each
    account's check within 30 seconds. On castor, pass it on to pollux's hub."""
    if want not in ("disconnect", "check") or (want == "disconnect" and not ACCOUNT_ID.fullmatch(str(user or ""))):
        return 400, {"error": "want disconnect and an account, or check"}
    if assistant_page() is None:
        if passed_on or "=" not in PEER:
            return 404, {"error": "the assistant isn't on this box"}
        base = PEER.split("=", 1)[1].rstrip("/")
        req = urllib.request.Request(base + "/api/assistant", method="POST",
                                     data=json.dumps({"want": want, "user": user}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    if want == "check":
        CHECK_NOW.write_text(str(int(time.time())))
        return 200, {"ok": True}
    nonce = secrets.token_hex(8)
    tmp = GMAIL_ASKS / f".{nonce}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"action": "disconnect", "user": user, "nonce": nonce}, f)
    os.replace(tmp, GMAIL_ASKS / f"{nonce}.ask")
    return 200, {"ok": True}


def memory():
    """How many memories the chat page keeps for the assistant's accounts (it counts them); None without it."""
    try:
        m = json.loads(MEMORY_PUBLIC.read_text())
    except (OSError, ValueError):
        return None
    return {"count": int(m.get("count") or 0), "about_you": int(m.get("about_you") or 0),
            "changed": int(m.get("changed") or 0), "updated": int(m.get("updated") or 0)}


def cluster_mode():
    """The cluster switch and what host/cluster.py did with it; None before cluster.py is installed."""
    try:
        st = json.loads(CLUSTER_STATUS.read_text())
    except (OSError, ValueError):
        return None
    try:
        st["switch"] = "deepseek" if CLUSTER_SWITCH.read_text().strip() == "deepseek" else "off"
    except OSError:
        st["switch"] = "off"
    return st


def cluster_switch(want, passed_on=False):
    """DeepSeek mode on or off on both boxes: pass it on to the other box's hub, then write this box's
    switch; host/cluster.py does the rest. Turning it on takes every model on both boxes offline, so
    it is refused while a model is answering (the page asks twice before it sends this)."""
    if want not in ("deepseek", "off"):
        return 400, {"error": "want deepseek or off"}
    if not passed_on:
        if want == "deepseek":
            busy = [q["model"] for q in open_requests() if not q["done"]]
            busy += [q["model"] for q in (SNAP.get("peer") or {}).get("inflight") or [] if not q.get("done")]
            if busy:
                return 409, {"error": f"{len(busy)} running", "busy": busy}
        if "=" in PEER:
            base = PEER.split("=", 1)[1].rstrip("/")
            req = urllib.request.Request(base + "/api/cluster", method="POST", data=json.dumps({"want": want}).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    r.read()
            except Exception as e:
                return 502, {"error": f"{OTHER} didn't take it: {e}"}
            try:
                SNAP["peer"], SNAP["peer_t"] = get_json(base + "/api/local", 6), time.time()
            except Exception:
                pass
    if cluster_mode() is None:
        return 404, {"error": f"no cluster switch on {BOX}: make cluster-switch"}
    tmp = CLUSTER_SWITCH.with_suffix(".tmp")
    tmp.write_text(want + "\n")
    os.replace(tmp, CLUSTER_SWITCH)
    SNAP["local"] = local()
    return 200, {"ok": True, "want": want}


def upgrades():
    """host/upgrades.py's list of what is waiting on this box and its last run; None before the first list."""
    try:
        lst = json.loads(UPG_LIST.read_text())
    except (OSError, ValueError):
        return None
    try:
        run = json.loads(UPG_RUN.read_text())
    except (OSError, ValueError):
        run = {}
    try:
        asked, req = UPG_ASK.stat().st_mtime, json.loads(UPG_ASK.read_text())
    except (OSError, ValueError):
        asked, req = 0, {}
    now = time.time()
    if asked > run.get("asked", 0) + 1:         # pressed, and host/upgrades.py hasn't picked it up yet
        run = ({"id": req.get("id"), "state": "starting", "note": "starting", "t": int(asked)} if now - asked < 60 else
               {"id": req.get("id"), "state": "failed", "t": int(asked), "note": "nothing picked up the request: run make upgrades on this box"})
    elif run.get("state") == "running" and now - run.get("t", 0) > UPG_MAX_S:
        run.update(state="failed", note="stopped without finishing: see journalctl -u bstar-upgrades")
    keep = ("id", "kind", "name", "dep", "frm", "to", "jump", "stage", "verdict", "why", "affects", "hits", "notes_url",
            "url", "restarts", "make", "action", "blocked", "left", "also", "files", "env", "title", "wait")
    return {"t": lst.get("t"), "errors": lst.get("errors", []), "run": run,
            "items": [{k: i[k] for k in keep if i.get(k)} for i in lst.get("items", [])]}


def upgrade(box, uid):
    """An Upgrade or Deploy button: ask host/upgrades.py on that box to do one item of its list."""
    if not isinstance(uid, str) or not 0 < len(uid) < 200:
        return 400, {"error": "which upgrade?"}
    if box != BOX:
        if "=" not in PEER or box != PEER.split("=", 1)[0]:
            return 404, {"error": f"no box {box}"}
        base = PEER.split("=", 1)[1].rstrip("/")
        req = urllib.request.Request(base + "/api/upgrade", method="POST", data=json.dumps({"box": box, "id": uid}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                out = r.status, json.load(r)
        except urllib.error.HTTPError as e:
            out = e.code, json.load(e)
        try:
            SNAP["peer"], SNAP["peer_t"] = get_json(base + "/api/local", 6), time.time()
        except Exception:
            pass
        return out
    u = upgrades() or {}
    if (u.get("run") or {}).get("state") in ("starting", "running"):
        return 409, {"error": "busy with another"}
    if not any(i["id"] == uid and i.get("action") for i in u.get("items", [])):
        return 400, {"error": "not waiting here"}
    tmp = UPG_ASK.with_name("upgrade.tmp")
    tmp.write_text(json.dumps({"id": uid, "t": int(time.time())}) + "\n")
    os.replace(tmp, UPG_ASK)
    SNAP["local"] = local()
    return 200, {"ok": True}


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

    def send_page(self, view="status"):
        """The page with the latest status already in it, gzipped. The first paint then has the
        final layout: drawn empty and filled by a later fetch, the page grew by ~900 px and jumped.
        view (VIEWS) is marked in it, its tab and its title, so the first paint is that view alone."""
        snap = json.dumps(status()).replace("<", "\\u003c")    # no "</script>" inside the script
        data = (PAGE.replace("/*STATUS*/null", snap, 1).replace('<html lang="en">', f'<html lang="en" data-page="{view}">', 1)
                .replace(f'data-nav="{view}"', f'data-nav="{view}" aria-current="page"', 1)
                .replace("<title>Binary Star</title>", f"<title>{VIEWS[view] + ' · ' if view != 'status' else ''}Binary Star</title>", 1)
                .encode())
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

    # ---- Who is asking ------------------------------------------------------------------------
    def source(self):
        """self (this box), peer (the other box's hub, over the link), container (one of this box's
        Docker networks) or person (a browser on the home network or Tailscale)."""
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
        except ValueError:
            return "person"
        if ip.is_loopback:
            # tailscale serve passes requests on from 127.0.0.1 with these headers: that is a person
            if self.headers.get("X-Forwarded-For") or self.headers.get("Tailscale-User-Login"):
                return "person"
            return "self"
        if PEER_IP and str(ip) == PEER_IP:
            return "peer"
        if ip.version == 4 and any(ip in n for n in bridges()):
            return "container"
        return "person"

    def signed_in(self):
        if not host_ok(self.headers.get("Host")):
            return False
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and session_ok(v):
                return True
        return False

    def redirect(self, where, cookie=None, code=303):
        self.send_response(code)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        if cookie is not None:
            self.send_header("Set-Cookie", f"{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Lax; "
                             f"Max-Age={SESSION_S if cookie else 0}")
        self.end_headers()

    def refuse(self, path):
        """Not signed in: pages go to the sign-in page and come back after; calls get a 401."""
        if "/api/" in path or self.command == "POST":
            return self.send(401, json.dumps({"error": "sign in again", "signin": "/login"}), "application/json")
        nxt = self.path if self.path.startswith("/") and not self.path.startswith("//") else "/"
        self.redirect("/login?" + urllib.parse.urlencode({"next": nxt}), code=302)

    def login_page(self, code=200, error="", nxt="/"):
        msg = error or ("" if PASSWORD_HASH else f"No password is set on {BOX} yet. On {BOX}, in ~/binarystar, run make password.")
        html = (LOGIN.replace("%BOX%", BOX).replace("%NEXT%", esc_html(nxt)).replace("%MSG%", esc_html(msg))
                .replace("%OFF%", "" if PASSWORD_HASH else " disabled"))
        self.send(code, html, "text/html; charset=utf-8")

    def login(self):
        form = urllib.parse.parse_qs(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 4096)).decode(errors="replace"))
        nxt = (form.get("next") or ["/"])[0]
        if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
            nxt = "/"
        origin = self.headers.get("Origin")
        if not host_ok(self.headers.get("Host")) or (origin and origin != "null"
                                                    and urllib.parse.urlsplit(origin).netloc.lower() != (self.headers.get("Host") or "").lower()):
            return self.login_page(403, "Open this page by the box's name or address, then sign in.", nxt)
        if not PASSWORD_HASH:
            return self.login_page(503, nxt=nxt)
        ip = self.client_address[0]
        wait = wait_before_try(ip)
        if wait:
            return self.login_page(429, f"Too many wrong passwords. Try again in {math.ceil(wait)} s.", nxt)
        with CHECKING:
            ok = password_ok((form.get("password") or [""])[0])
        if not ok:
            n = FAILS.get(ip, (0, 0))[0] + 1
            FAILS[ip] = (n, time.time())
            print(f"wrong hub password from {ip} ({n} in a row)", flush=True)
            return self.login_page(401, "Wrong password.", nxt)
        FAILS.pop(ip, None)
        self.redirect(nxt, session_cookie())

    def proxy(self, path):
        """The Models page (models/fetcher.py) at /models/: the request goes to it on this box
        unchanged but for the path, with the browser's Host and Origin, which its own checks read."""
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if self.command == "POST" else None
        hdr = {k: self.headers[k] for k in ("Host", "Origin", "Content-Type", "Accept-Encoding", "If-None-Match")
               if self.headers.get(k)}
        c = http.client.HTTPConnection(*FETCHER, timeout=120)     # its slowest calls (a model card) take up to 60 s
        try:
            c.request(self.command, path, body=body, headers=hdr)
            r = c.getresponse()
            data = r.read()
        except OSError as e:
            return self.send(502, json.dumps({"error": f"the Models page did not answer: {e}"}), "application/json")
        finally:
            c.close()
        self.send_response(r.status)
        for k in ("Content-Type", "Content-Encoding", "ETag", "Cache-Control", "Vary"):
            if r.getheader(k):
                self.send_header(k, r.getheader(k))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- Routes --------------------------------------------------------------------------------
    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            # The sign-in page and the proxied Models page share the hub's icon.
            if path == "/favicon.svg":
                icon = pathlib.Path(__file__).resolve().parents[1] / "assets/logo/favicon.svg"
                return self.send(200, icon.read_bytes(), "image/svg+xml")
            if path == "/favicon.ico":
                return self.redirect("/favicon.svg", code=302)
            if path == "/login":
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                nxt = (q.get("next") or ["/"])[0]
                if self.signed_in() and nxt.startswith("/") and not nxt.startswith("//"):
                    return self.redirect(nxt, code=302)
                return self.login_page(nxt=nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
            if path == "/logout":
                return self.redirect("/login", cookie="")
            if path == "/metrics" and self.source() in ("self", "peer", "container"):   # Prometheus, not people
                return self.send(200, live_metrics(), "text/plain; version=0.0.4")
            if path == "/api/local" and self.source() in ("self", "peer"):
                return self.send(200, json.dumps(local_now()), "application/json")
            if path == "/mcp":     # no server-sent event stream: every answer comes back on its POST
                return self.send(405, "use POST", "text/plain")
            if not self.signed_in():
                return self.refuse(path)
            if path in VIEW_PATHS:
                return self.send_page(VIEW_PATHS[path])
            if path == "/api/local":
                return self.send(200, json.dumps(local_now()), "application/json")
            if path == "/api/status":
                return self.send(200, json.dumps(status()), "application/json")
            if path == "/api/live":
                return self.send(200, json.dumps(live_status()), "application/json")
            if path == "/models":
                return self.redirect("/models/", code=301)
            if path.startswith("/models/"):
                return self.proxy(self.path[len("/models"):])
            self.send(404, "not found", "text/plain")
        except Exception as e:
            self.send(500, json.dumps({"error": str(e)}), "application/json")

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/login":
            return self.login()
        if path == "/mcp":
            if self.source() == "person":
                return self.send(403, json.dumps({"error": "the lab tools answer this box's containers only"}), "application/json")
            return self.mcp_call()
        if path in ("/api/model", "/api/vpn", "/api/upgrade", "/api/cluster", "/api/private-exit", "/api/assistant"):
            src = self.source()
            key = self.headers.get("X-Hub-Key") or ""
            if not (self.signed_in() or src == "peer"
                    or (path == "/api/vpn" and src in ("self", "container") and HUB_KEY and hmac.compare_digest(key, HUB_KEY))):
                return self.refuse(path)
            # JSON only: a web page elsewhere cannot send that here without a CORS preflight, which
            # this server does not answer, so only this page's own buttons get through.
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, json.dumps({"error": "send JSON"}), "application/json")
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if path == "/api/vpn":
                    code, out = vpn_switch(req.get("want"))
                elif path == "/api/cluster":
                    code, out = cluster_switch(req.get("want"), passed_on=src == "peer")
                elif path == "/api/private-exit":
                    code, out = px_api(req.get("action"), req.get("site"), passed_on=src == "peer")
                elif path == "/api/upgrade":
                    code, out = upgrade(req.get("box"), req.get("id"))
                elif path == "/api/assistant":
                    code, out = assistant_change(req.get("want"), req.get("user"), passed_on=src == "peer")
                else:
                    code, out = control(req.get("action"), req.get("model"))
            except Exception as e:
                code, out = 502, {"error": str(e)}
            return self.send(code, json.dumps(out), "application/json")
        if path.startswith("/models/"):
            if not self.signed_in():
                return self.refuse(path)
            return self.proxy(self.path[len("/models"):])
        self.send(404, "not found", "text/plain")

    def mcp_call(self):
        # Writes only in JSON (a page elsewhere can't send that without a CORS preflight, which this
        # server doesn't answer), and never from the tools that fetch web pages.
        may = ((self.headers.get("Content-Type") or "").startswith("application/json")
               and self.client_address[0].removeprefix("::ffff:") not in TOOL_NETS)
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
            out = [r for r in (mcp(m, may) for m in msg) if r] if isinstance(msg, list) else mcp(msg, may)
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
<meta name="color-scheme" content="light">
<title>Binary Star</title>
<!-- Chrome: paint nothing until the script below has drawn every section (no half-drawn first frame). -->
<link rel="expect" href="#drawn" blocking="render">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
/* A printed operations sheet: paper, carbon ink, 1px rules, square corners. Red marks faults and
   nothing else; amber and blue only identify pollux and castor. Every row holding a live value has
   a fixed height and updates change text in place, so nothing moves when a value changes. */
:root{--paper:#F2F1EC;--paper2:#E8E6DF;--ink:#111110;--ink2:#2E2E2B;--mute:#6B6963;--faint:#A19E96;--hair:rgba(17,17,16,.14);--red:#D3241A;
--pollux:#D9821A;--castor:#2E74C2;
--grot:"Helvetica Neue","Neue Haas Grotesk Text","Arial Nova",Helvetica,Arial,sans-serif;
--mono:"JetBrains Mono","IBM Plex Mono","SF Mono",ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}
html{-webkit-font-smoothing:antialiased;scrollbar-gutter:stable;background:var(--paper)}
html:not(.drawn) main{visibility:hidden}
/* The page's views (Pages, in the script): only the current one's sections show. */
html[data-page=status] [data-pg]:not([data-pg=status]),html[data-page=connect] [data-pg]:not([data-pg=connect]),
html[data-page=containers] [data-pg]:not([data-pg=containers]),html[data-page=upkeep] [data-pg]:not([data-pg=upkeep]),
html[data-page=assistant] [data-pg]:not([data-pg=assistant]){display:none}
body{margin:0;background:var(--paper);color:var(--ink2);font:14px/1.45 var(--grot);font-variant-numeric:tabular-nums}
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:1;opacity:.55;
 background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/%3E%3CfeColorMatrix values='0 0 0 0 .07 0 0 0 0 .07 0 0 0 0 .06 0 0 0 .06 0'/%3E%3C/filter%3E%3Crect width='160' height='160' filter='url(%23n)'/%3E%3C/svg%3E")}
/* The page's width, shared with the Models page (models/fetcher.py) so the bar and the columns line up
   on both: 1320 px; 1760 px on a large screen, where sections pair up side by side; 2200 px on a very
   wide one. */
:root{--page:1320px}@media(min-width:1800px){:root{--page:1760px}}@media(min-width:2400px){:root{--page:2200px}}
main{position:relative;max-width:var(--page);margin:0 auto;padding:30px 36px 80px}
/* The bar shared with the Models page (models/fetcher.py): which page, which box, sign out. Full
   width, its links at the same place on both pages (their columns differ). */
.bar{position:relative;z-index:2;border-bottom:1px solid var(--hair)}
.bar>div{display:flex;align-items:stretch;gap:24px;height:40px;max-width:var(--page);margin:0 auto;padding:0 36px}
.bar a{display:flex;align-items:center;color:var(--mute);text-decoration:none;border-bottom:2px solid transparent;margin-bottom:-1px}
.bar a:hover{color:var(--ink)}.bar a[aria-current]{color:var(--ink);border-bottom-color:var(--ink)}
/* The two boxes, right of the tabs: this one in ink, the other a link to the same page on it. */
.bar .who{margin-left:auto;display:flex;align-items:stretch;gap:18px}
.bar .who>*{display:flex;align-items:center;gap:7px;border-bottom:2px solid transparent;margin-bottom:-1px}
.bar .who>*::before{content:"";width:7px;height:7px;flex:none}
.bar .who .cur{color:var(--ink);border-bottom-color:var(--ink)}.bar .who .cur::before{background:var(--%BOX%)}
.bar .who a::before{background:var(--%PEER%)}
.bar a{flex:none;white-space:nowrap}
/* The pages' tabs. On a phone they leave the top bar for a tab bar fixed at the bottom of the screen,
   in thumb's reach: one row of equal tabs, however many pages there are, the current one under a
   heavy rule. A tab whose page has an Attention item carries its mark (the hub sets data-sev). */
.bar .pgs{display:contents}
.bar .pgs a[data-sev]::after{content:"";width:6px;height:6px;margin-left:7px;flex:none;background:var(--red)}
.bar .pgs a[data-sev=warn]::after{background:none;border:1.5px solid var(--ink);width:4px;height:4px}
@media(max-width:860px){.bar>div{padding:0 20px;gap:16px}}
@media(max-width:720px){.bar>div{padding:0 16px;gap:18px}
 .bar .pgs{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);position:fixed;left:0;right:0;bottom:0;z-index:20;background:var(--paper);border-top:1px solid var(--ink);padding-bottom:env(safe-area-inset-bottom)}
 .bar .pgs a{justify-content:center;height:56px;min-width:0;margin:0;border:0;font-size:9.5px;letter-spacing:.04em;color:var(--mute)}
 .bar .pgs a[aria-current]{color:var(--ink);font-weight:700;box-shadow:inset 0 3px 0 var(--ink)}
 .bar .pgs a[data-sev]::after{margin-left:4px}
 body{padding-bottom:calc(57px + env(safe-area-inset-bottom))}}
@media(max-width:360px){.bar .pgs a{font-size:8.5px;letter-spacing:.02em}}
a.flag{text-decoration:none}a.flag:hover{text-decoration:underline;text-underline-offset:3px}
a{color:inherit}
:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
.m{font-family:var(--mono);font-size:12px;letter-spacing:.01em}
.cap{font:500 10.5px/1.2 var(--mono);letter-spacing:.09em;text-transform:uppercase}
.mute{color:var(--mute)}.faint{color:var(--faint)}.red{color:var(--red)}.ink{color:var(--ink)}
.ell{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}

/* Masthead */
.mast{display:grid;grid-template-columns:auto 1fr auto;align-items:end;gap:28px;padding-bottom:16px;border-bottom:3px solid var(--ink)}
.word{display:flex;align-items:center;gap:16px}
.word h1{margin:0;font:800 46px/.9 var(--grot);letter-spacing:-.045em;color:var(--ink);text-transform:uppercase;white-space:nowrap}
.spec{align-self:end;color:var(--mute);padding-bottom:3px}
.spec b{color:var(--ink);font-weight:500}
.verdict{text-align:right;white-space:nowrap}
.verdict .v{font:800 30px/1 var(--grot);letter-spacing:-.035em;text-transform:uppercase;color:var(--ink);display:block;height:30px}
.verdict.bad .v{color:var(--red)}
.verdict .t{display:block;margin-top:7px;color:var(--mute);height:13px}
.attn{height:38px;display:flex;align-items:center;gap:22px;overflow-x:auto;overflow-y:hidden;white-space:nowrap;scrollbar-width:none;border-bottom:1px solid var(--ink)}
.attn::-webkit-scrollbar{display:none}
.attn .lbl{color:var(--ink);font-weight:700;flex:none}
.flag{display:inline-flex;align-items:center;gap:8px;flex:none;color:var(--ink)}
.flag::before{content:"";width:8px;height:8px;background:currentColor;flex:none}
.flag.crit{color:var(--red)}.flag.warn::before{background:none;border:1.5px solid currentColor}.flag.info{color:var(--mute)}
.flag.ok{color:var(--mute)}.flag.ok::before{background:none;border:1.5px solid var(--ink);border-radius:50%}

/* Numbered sections, like a manual */
.sec{margin-top:46px}
.sh{display:grid;grid-template-columns:40px auto minmax(0,1fr);align-items:baseline;gap:0 14px;padding-bottom:9px;border-bottom:2px solid var(--ink);height:38px}
.sh .no{font:500 12px var(--mono);color:var(--mute)}
.sh h2{margin:0;font:800 22px/1 var(--grot);letter-spacing:-.03em;text-transform:uppercase;color:var(--ink);white-space:nowrap}
.sh .note{justify-self:end;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}

/* Readouts: one ruled strip, the rules drawn by a 1px gap over ink */
.strip{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:1px;background:var(--ink);border-bottom:1px solid var(--ink)}
.cell{background:var(--paper);height:150px;padding:14px 16px 12px;display:flex;flex-direction:column;overflow:hidden;min-width:0}
.cell:first-child{padding-left:0}
.cell .num{font:800 46px/1 var(--grot);letter-spacing:-.05em;color:var(--ink);margin-top:12px;height:46px;white-space:nowrap}
.cell .num small{font:500 12px var(--mono);letter-spacing:.02em;color:var(--mute);margin-left:6px}
.cell .num.red{color:var(--red)}
.cell .sub{margin-top:8px;color:var(--mute);height:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cell .viz{margin-top:auto;height:30px}
.cell .viz svg{display:block;width:100%;height:30px}
.duo{display:grid;grid-template-columns:48px minmax(0,1fr) 54px;gap:8px;align-items:center;height:13px;color:var(--mute)}

/* Meters: an ink outline with quarter ticks */
.meter{position:relative;height:9px;border:1px solid var(--ink);background:repeating-linear-gradient(90deg,transparent 0 calc(25% - 1px),var(--hair) calc(25% - 1px) 25%)}
.meter i{position:absolute;left:0;top:0;bottom:0;background:var(--ink);transition:width .5s cubic-bezier(.2,.8,.2,1)}
.meter.hot i{background:var(--red)}
.meter.thin{height:7px}
.spark path{fill:none;stroke-width:1.4;vector-effect:non-scaling-stroke;stroke-linejoin:round}
.spark .castor{stroke:var(--castor)}.spark .pollux{stroke:var(--pollux)}
.spark .base{stroke:var(--hair);stroke-width:1}
.spark .none{stroke:var(--faint);stroke-dasharray:2 3}

/* Diagram */
.dgw{overflow-x:auto;border-bottom:1px solid var(--ink)}
/* The diagram is drawn at least at its own size (viewBox 1200 × 1172), so its labels stay readable on
   a desktop, and as tall as the window allows beyond that; Full screen fits the whole of it. */
:root{--dgh:max(1172px,calc(100vh - 72px))}
/* The whole drawing in one screen: no taller than the window (less room for the section's heading), so
   it shrinks with a short window, but never below 844 px (0.72 of its size), where its smallest labels
   are still 7 px. Drawn from the left edge; a short window leaves room on its right. */
.dgw svg{display:block;width:100%;min-width:940px;height:auto;max-height:var(--dgh);max-width:calc(var(--dgh) * 300 / 293)}
/* Full screen (fullDiagram): the live diagram over the whole page, fitted to the screen; on a phone,
   the full-size wide diagram to pan and pinch. The page under it keeps its place (a spacer). */
#dgsec.full{position:fixed;inset:0;z-index:60;margin:0;padding:18px 28px calc(18px + env(safe-area-inset-bottom));background:var(--paper);display:flex;flex-direction:column}
#dgsec.full .dgw{flex:1;min-height:0;overflow:auto;border-bottom:0;margin-top:12px}
#dgsec.full .dgw svg{width:100%;height:100%;min-width:0;max-width:none;max-height:none}
@media(max-width:980px){#dgsec.full{padding:12px 14px calc(12px + env(safe-area-inset-bottom))}#dgsec.full .dgw svg{width:940px;height:auto}}
.dg text{font-family:var(--grot)}
.dg .lane{fill:none;stroke:var(--ink);stroke-width:1}
.dg .lanetab.pollux{fill:var(--pollux)}.dg .lanetab.castor{fill:var(--castor)}
.dg .ln{font-weight:800;font-size:17px;letter-spacing:-.02em;fill:var(--ink);text-transform:uppercase}
.dg .lr{font-family:var(--mono);font-size:10.5px;letter-spacing:.08em;fill:var(--mute);text-transform:uppercase}
.dg .halo{paint-order:stroke;stroke:var(--paper);stroke-width:8px;stroke-linejoin:round}
.dg .n rect.box{fill:var(--paper);stroke:var(--ink);stroke-width:1}
.dg .n .t{font-weight:700;font-size:13.5px;letter-spacing:-.01em;fill:var(--ink)}
.dg .n .s{font-family:var(--mono);font-size:10px;letter-spacing:.03em;fill:var(--mute)}
.dg .n rect.st{fill:var(--ink)}
.dg .n[data-st=down] rect.box{stroke:var(--red);stroke-width:2}
.dg .n[data-st=down] rect.st{fill:var(--red)}.dg .n[data-st=down] .t{fill:var(--red)}
.dg .n[data-st=off] rect.box{fill:url(#hatch)}.dg .n[data-st=off] rect.st{fill:none;stroke:var(--mute)}
.dg .n[data-st=off] .t,.dg .n[data-st=off] .s{fill:var(--mute)}
.dg .n[data-st=ext] rect.box{fill:none;stroke-dasharray:3 3}.dg .n[data-st=ext] rect.st{display:none}
.dg a:hover rect.box{stroke-width:2}
.dg .e{fill:none;stroke:var(--ink);stroke-width:1;marker-end:url(#arw)}
.dg .e.scrape{stroke:var(--mute);stroke-dasharray:1 3;marker-end:url(#arwm)}
.dg .e.on{stroke-width:2.5;stroke-dasharray:6 4;animation:flow .7s linear infinite;marker-end:url(#arwo)}
@keyframes flow{to{stroke-dashoffset:-10}}
@media(prefers-reduced-motion:reduce){.dg .e.on{animation:none}}
.dg .wire{stroke:var(--ink);stroke-width:1}
.dg .net{fill:none;stroke:var(--mute);stroke-dasharray:4 3}
.dg .netl{font-family:var(--mono);font-size:9.5px;letter-spacing:.08em;text-transform:uppercase;fill:var(--mute)}
.dg .e.bus{marker-end:none}.dg .e.dim{stroke:var(--faint);stroke-dasharray:3 3;marker-end:url(#arwm)}.dg .eu{fill:none;stroke:var(--paper);stroke-width:7}
.dg .tool rect{fill:var(--paper);stroke:var(--ink)}.dg .tool text{font-family:var(--mono);font-size:11px;fill:var(--ink)}
.dg .tool[data-st=down] rect{stroke:var(--red);stroke-width:2}.dg .tool[data-st=down] text{fill:var(--red)}
.dg .n[data-st=idle] rect.st{fill:none;stroke:var(--ink)}
.dg .tun .tsq{fill:var(--ink)}.dg .tun[data-st=down] .tsq{fill:var(--red)}.dg .tun[data-st=off] .tsq{fill:none;stroke:var(--mute)}
.dg .tun text{font-family:var(--mono);font-size:11px}.dg .tnm{fill:var(--ink)}.dg .tus{fill:var(--ink2)}
.dg .tun[data-st=down] text{fill:var(--red)}.dg .tun[data-st=off] text{fill:var(--mute)}
.dg .n .lv{font-family:var(--mono);font-size:11px;fill:var(--ink2)}
.dg .wirel{font-family:var(--mono);font-size:10.5px;letter-spacing:.06em;fill:var(--ink);text-transform:uppercase}
.dg .d1{font-weight:800;font-size:14px;letter-spacing:-.01em;text-transform:uppercase;fill:var(--ink)}
.dg .d1.bad{fill:var(--red)}.dg .d1.idle{fill:var(--mute)}
.dg .d2{font-family:var(--mono);font-size:11px;fill:var(--ink2)}
.dg .mh{font-family:var(--mono);font-size:10.5px;letter-spacing:.09em;text-transform:uppercase;fill:var(--ink)}
.dg .mhr{font-family:var(--mono);font-size:11px;fill:var(--mute)}
.dg .mid{font-family:var(--mono);font-size:12px;fill:var(--ink)}
.dg .meng{font-size:12px;fill:var(--mute)}.dg .mwt{font-family:var(--mono);font-size:11.5px;fill:var(--ink)}
.dg .mspd{font-family:var(--mono);font-size:11.5px;fill:var(--mute)}.dg .mspd.wr{fill:var(--ink);font-weight:700}
.dg .mgb{font-family:var(--mono);font-size:11.5px;fill:var(--ink)}.dg .mid.oth{fill:var(--mute)}
.dg .n .ram{font-family:var(--mono);font-size:10px;letter-spacing:.03em;fill:var(--mute)}
/* a service's version, a revision mark on its box's top edge (and on a tool's, in the tunnel rows),
   on a paper patch that stops the lines it crosses */
.dg .ver,.dg .tool .ver{font-family:var(--mono);font-size:9px;letter-spacing:.04em;fill:var(--ink2)}
.dg .verbg,.dg .tool .verbg{fill:var(--paper);stroke:none}
.dg .mk.pollux{fill:var(--pollux)}.dg .mk.castor{fill:var(--castor)}
.dg .rule{stroke:var(--ink);stroke-width:1}.dg .hair{stroke:var(--hair)}
.dg .lg text{font-family:var(--mono);font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;fill:var(--mute)}

/* Boxes */
.boxes{display:grid;grid-template-columns:1fr 1fr;gap:0 40px}
.boxes>*,.cols>*{min-width:0}
.bxh{display:flex;align-items:center;justify-content:space-between;gap:14px;height:62px;border-bottom:1px solid var(--ink)}
.bxh .id{display:flex;align-items:center;gap:12px;min-width:0}
.bxh h3{margin:0;font:800 26px/1 var(--grot);letter-spacing:-.04em;text-transform:uppercase;color:var(--ink)}
.bxh .role{color:var(--mute)}
.bxh .rt{display:flex;align-items:center;gap:16px;white-space:nowrap}
.kv{display:grid;grid-template-columns:104px minmax(0,1fr) 120px;gap:16px;align-items:center;height:50px;border-bottom:1px solid var(--hair)}
.kv .k{color:var(--mute)}
.kv .top{display:flex;justify-content:space-between;gap:12px;white-space:nowrap;margin-bottom:6px}
.kv .top span:first-child{color:var(--ink)}
.kv .x svg{display:block;width:120px;height:28px}
.kv .one{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--ink)}
.kv.svc{cursor:pointer}.kv.svc.open{height:auto;min-height:50px;padding:8px 0}.kv.svc.open .two{-webkit-line-clamp:unset;max-height:none}
.kv .two{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;line-height:17px;max-height:34px;color:var(--ink)}
.kv .flags{display:flex;gap:16px;white-space:nowrap;overflow:hidden}
.kv .x.cap{text-align:right}
.kv .x.b{display:flex;justify-content:flex-end}
.kv .x.b button.act,.kv .x.b a.act{width:96px}
.kv .nps{display:flex;gap:18px;overflow:hidden;white-space:nowrap}
.kv .np{flex:none}.kv .np .h{display:block;margin-bottom:3px}.kv .np .sp{text-transform:none;letter-spacing:0}.kv .np .m{color:var(--ink)}
.mk{flex:none}.mk.pollux{color:var(--pollux)}.mk.castor{color:var(--castor)}.mk.idle{opacity:.4}.mk.down{color:var(--faint)}

/* Ruled tables from fixed-height grid rows */
.tbl{overflow-x:auto}
.tr{display:grid;align-items:center;gap:16px;border-bottom:1px solid var(--hair);min-width:900px}
.tr.th{height:34px;border-bottom:1px solid var(--ink);color:var(--mute)}
.models .tr{grid-template-columns:10px minmax(0,2.2fr) minmax(0,1.8fr) 78px 62px 62px 96px 74px;padding-left:0;transition:background .15s}
.models .tr:not(.th){height:48px;cursor:pointer}
/* the kinds of model above the list (drawModels): one kind at a time */
.kt{display:flex;gap:26px;height:40px;align-items:stretch;border-bottom:1px solid var(--hair);overflow-x:auto;scrollbar-width:none}.kt::-webkit-scrollbar{display:none}
.kt button{flex:none;font:inherit;letter-spacing:inherit;text-transform:inherit;background:none;border:0;border-bottom:2px solid transparent;margin-bottom:-1px;padding:0;color:var(--mute);cursor:pointer}
.kt button:hover{color:var(--ink)}.kt button[aria-selected=true]{color:var(--ink);border-bottom-color:var(--ink)}.kt button i{font-style:normal;color:var(--faint);margin-left:7px}
.models .tr:not(.th):hover{background:rgba(17,17,16,.035)}
.models .tr.sel{background:var(--paper2);box-shadow:inset 3px 0 0 var(--ink)}
.sq{width:8px;height:8px;border:1.5px solid var(--faint);margin-left:1px}
.sq.on{background:var(--ink);border-color:var(--ink)}.sq.ld{border-color:var(--ink);background:linear-gradient(90deg,var(--ink) 50%,transparent 50%)}.sq.down{background:var(--red);border-color:var(--red)}
.models .tr.sel .sq{margin-left:7px}
.nm2{min-width:0}
.nm2 b{display:block;font-weight:700;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nm2 b em{font:500 10px var(--mono);font-style:normal;letter-spacing:.08em;text-transform:uppercase;color:var(--mute);margin-left:10px}
.nm2 span{display:block;font-size:12.5px;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px}
.idc{display:flex;align-items:center;gap:10px;min-width:0}
.idc code{font:12px var(--mono);color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.boxc{display:flex;align-items:center;gap:7px}
.r{text-align:right}
.state{font:500 10.5px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute)}
.state.on{color:var(--ink);font-weight:700}.state.bad{color:var(--red)}
button.lnk{font:500 10.5px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute);background:none;border:0;padding:2px 0;cursor:pointer;white-space:nowrap;border-bottom:1px solid transparent;transition:color .15s,border-color .15s}
button.lnk:hover{color:var(--ink);border-bottom-color:var(--ink)}
button.act,a.act{display:inline-flex;align-items:center;justify-content:center;text-decoration:none;box-sizing:border-box;font:600 10.5px var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--ink);background:transparent;border:1px solid var(--ink);height:26px;width:74px;cursor:pointer;transition:background .15s,color .15s}
button.act:hover,a.act:hover{background:var(--ink);color:var(--paper)}button.act:active{transform:translateY(1px)}
button.act:disabled{color:var(--faint);border-color:var(--faint);background:transparent;cursor:default;transform:none}
/* The private exit's sites: a dialog over the page (pxDraw) */
dialog.pxd{width:min(560px,calc(100vw - 32px));max-height:calc(100vh - 48px);padding:0;border:1px solid var(--ink);background:var(--paper);color:var(--ink);overflow:hidden;flex-direction:column}
dialog.pxd[open]{display:flex}dialog.pxd::backdrop{background:rgba(17,17,16,.32)}
.pxd .pxh{display:flex;justify-content:space-between;align-items:center;gap:12px;flex:none;height:56px;padding:0 20px;border-bottom:1px solid var(--ink)}
.pxd h4{margin:0;font:800 20px/1 var(--grot);letter-spacing:-.03em;text-transform:uppercase}
.pxd .pxs{flex:none;margin:0;padding:14px 20px;line-height:1.55;color:var(--ink2);border-bottom:1px solid var(--hair)}
.pxd .pxl{flex:1 1 auto;min-height:46px;overflow:auto}
.pxd .pr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:14px;align-items:center;min-height:46px;padding:7px 20px;border-bottom:1px solid var(--hair)}
.pxd .w{overflow-wrap:anywhere;line-height:1.5}
.pxd .pxa{display:flex;gap:10px;flex:none;padding:14px 20px 6px}
.pxd input{flex:1;min-width:0;height:26px;padding:0 10px;font:12px var(--mono);color:var(--ink);background:transparent;border:1px solid var(--ink);border-radius:0}
.pxd input:focus{outline:2px solid var(--ink);outline-offset:-2px}
.pxd .pxe{flex:none;margin:0;padding:0 20px 14px;min-height:18px}
.call{display:grid;grid-template-columns:300px minmax(0,1fr);height:220px;border-bottom:1px solid var(--ink)}
/* under the chosen model's row (drawModels moves it there): one piece with it */
.models .call{min-width:900px;background:var(--paper2);box-shadow:inset 3px 0 0 var(--ink);padding-left:21px;border-bottom:1px solid var(--hair)}
.call>*{min-width:0;overflow:hidden}
.ci{padding:16px 22px 0 0;border-right:1px solid var(--ink);font-size:13px;color:var(--ink2)}
.ci b{display:block;font:800 17px/1.1 var(--grot);letter-spacing:-.02em;color:var(--ink);margin-bottom:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ci p{margin:0 0 8px;text-wrap:pretty}
.ci code{font:11.5px var(--mono);color:var(--ink);background:var(--paper2);padding:1px 4px}
.tabs{display:flex;height:38px;align-items:stretch;border-bottom:1px solid var(--hair);margin-left:22px}
.tabs button{font:500 10.5px var(--mono);letter-spacing:.09em;text-transform:uppercase;background:none;border:0;border-bottom:2px solid transparent;margin-bottom:-1px;padding:0;margin-right:24px;color:var(--mute);cursor:pointer}
.tabs button:hover{color:var(--ink)}
.tabs button.on{color:var(--ink);border-bottom-color:var(--ink)}
.tabs .sp{flex:1}
.tabs button.cp{margin-right:0}
pre.code{margin:0 0 0 22px;height:180px;overflow:auto;padding:12px 0 14px;font:12.5px/1.65 var(--mono);color:var(--ink);white-space:pre}
.eps .tr{grid-template-columns:10px minmax(0,1fr) minmax(0,1.9fr) 78px minmax(0,1.5fr) 180px 72px 48px}
.eps .tr:not(.th){height:46px}
.eps a{font-weight:700;color:var(--ink);text-decoration:none;border-bottom:1px solid var(--hair)}.eps a:hover{border-bottom-color:var(--ink)}
.ctrs .tr{grid-template-columns:10px minmax(0,1.3fr) minmax(0,1.7fr) minmax(0,1fr) 92px 62px 58px 72px minmax(0,1.3fr)}
.ctrs .tr:not(.th):not(.grp){height:38px}.ctrs .tr:not(.th)>:nth-child(5){white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ctrs .tr>div{min-width:0}.ctrs .l{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:17px}
.ctrs .l2{font-size:12px;color:var(--mute)}.ctrs .l2.cap{font-size:10.5px}.ctrs .l>.l2{margin-left:8px}
.ups .tr{grid-template-columns:10px minmax(0,1.5fr) 92px minmax(0,1.3fr) minmax(0,2fr) minmax(0,1.6fr) 88px}
.ups .tr:not(.th){height:46px}
/* the upgrades that need nothing from you, folded into one row (drawUpgrades) */
.ups .tr.more{cursor:pointer;transition:background .15s}.ups .tr.more:hover{background:rgba(17,17,16,.035)}.ups .tr.more .act{pointer-events:none}
.ups .tr>div{min-width:0}.ups .l{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:17px}
.ups .l2{font-size:12px;color:var(--mute)}.ups .l2.cap{font-size:10.5px}.ups .r{text-align:right}
.ups .two{font-size:12px;color:var(--mute);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:17px}
.ctrs code{font:12px var(--mono);color:var(--ink)}
.ctrs .tr .flags{display:flex;gap:8px;white-space:nowrap;overflow:hidden}.ctrs .tr .flags .flag{flex:none}
.ctrs .grp{display:flex;align-items:center;gap:9px;height:40px;border-bottom:1px solid var(--ink);min-width:900px}
.ctrs .grp b{font:800 15px var(--grot);letter-spacing:-.02em;text-transform:uppercase;color:var(--ink)}
.auth{font:500 10.5px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute)}
.auth.none{color:var(--ink);font-weight:700}

/* Upkeep, versions, runbook */
.cols{display:grid;grid-template-columns:1.15fr 1fr;gap:0 40px}
.hy .tr,.vs .tr{min-width:0;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) minmax(0,1fr);height:38px}
.hy .tr.th,.vs .tr.th{height:34px}
.hy .tr>div,.vs .tr>div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tr .ph{display:none}
.hy .tr>div:first-child,.vs .tr>div:first-child{color:var(--mute)}
.hy .bad{color:var(--red);font-weight:600}.hy .hm{color:var(--ink);font-weight:700}.hy .good{color:var(--mute)}
.vs .diff{color:var(--red)}
/* The Assistant page: one line per chat page account, then the setup and its commands */
.accts .tr{grid-template-columns:10px minmax(0,1.3fr) minmax(0,1.8fr) 56px minmax(0,1fr) minmax(0,1.2fr) 74px minmax(0,1fr) minmax(0,1fr) 118px}
.accts .tr:not(.th){height:50px}.accts .tr>div{min-width:0}
.accts .l{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:18px}
.accts .l2{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:12px;line-height:16px;color:var(--mute)}
.accts .l2.cap{font-size:10.5px}.accts .red{color:var(--red)}.accts div.act{justify-self:end}.accts button.act{width:108px}
.aset .tr{min-width:0;grid-template-columns:minmax(0,.8fr) minmax(0,2fr);height:38px}
.aset .tr>div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.aset .tr>div:first-child{color:var(--mute)}
.aset .bad{color:var(--red);font-weight:600}.aset .good{color:var(--mute)}
.acmds .tr{grid-template-columns:minmax(0,1.1fr) minmax(0,1.4fr)}
.cmds .tr{min-width:0;grid-template-columns:minmax(0,1.2fr) minmax(0,2fr) 96px;min-height:44px;padding:7px 0}
@media(min-width:1800px){.cmds{display:grid;grid-template-columns:1fr 1fr;column-gap:56px}}
.cmds kbd{font:12.5px var(--mono);color:var(--ink);cursor:pointer;border-bottom:1px solid var(--hair);padding-bottom:1px;transition:border-color .15s}
.cmds kbd:hover{border-bottom-color:var(--ink)}
.cmds kbd::before{content:"$ ";color:var(--faint)}
footer{margin-top:48px;padding-top:12px;border-top:3px solid var(--ink);display:flex;justify-content:space-between;gap:20px;color:var(--mute)}

/* The mark plays the start of the intro (assets/logo/animated/intro-on-light.svg) once. It starts
   visible (no fade-in), each part's own style is the last frame, and after 5 s (at once with reduced
   motion) the script after the mark swaps the animated parts for a still drawing of that frame. iPhone
   Safari lost the mark on a real phone, never in the simulator: whatever its animation engine does,
   nothing animated is left to lose. */
/* The logo's intro, the same as assets/logo/animated: pollux's disc fades in, castor's ring draws round
   it from 12 o'clock, then slides right into place, its mask cutting the disc as it goes. 1.65 s, inside
   the mark's own box, once per tab (the bar's links don't replay it), and not at all with reduced motion. */
.bsl{overflow:hidden;flex:none}
.bsl-play .disc{animation:bsl-in .4s cubic-bezier(.2,0,0,1) .1s backwards}
.bsl-play .mv{animation:bsl-draw .6s cubic-bezier(.45,0,.15,1) .2s backwards,bsl-slide .8s cubic-bezier(.7,0,.3,1) .85s backwards}
@keyframes bsl-in{from{opacity:0}}@keyframes bsl-draw{from{stroke-dasharray:0 101}to{stroke-dasharray:101 0}}
@keyframes bsl-slide{from{transform:translate(-44px,0)}}
@media(prefers-reduced-motion:reduce){.bsl *{animation:none!important}}

/* Below 1180 px each container is three lines instead of a table row:
     ■ name  project ............ state  health
       image  tag
       uptime · restarts · cpu · ram ........ updates */
@media(max-width:1180px){.tbl.ctrs{overflow-x:visible}.ctrs .tr,.ctrs .grp{min-width:0}.ctrs .tr.th{display:none}
 .ctrs .tr:not(.th):not(.grp){display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 0;height:auto;padding:10px 0 11px}
 .ctrs .tr>*{order:3;flex:none}
 .ctrs .tr>.sq{order:0;align-self:flex-start;margin:5px 14px 0 0}
 .ctrs .tr>:nth-child(2){order:0;flex:1 1 0}
 .ctrs .tr>:nth-child(4){order:1;margin-left:14px;text-align:right}
 .ctrs .tr>:nth-child(3){order:2;flex:0 0 100%;padding-left:24px}
 .ctrs .tr>:nth-child(5){padding-left:24px}
 .ctrs .l{display:inline}.ctrs .l2{margin-left:8px}
 .ctrs .tr>.r{text-align:left}.ctrs .tr>.z{display:none}   /* no restarts: left out, so the line fits a phone */
 .ctrs .tr>:nth-child(n+6):not(.flags)::before{content:"·";color:var(--faint);margin:0 7px}
 .ctrs .tr>:nth-child(6)::after{content:" restarts"}.ctrs .tr>:nth-child(7)::after{content:" cpu"}.ctrs .tr>:nth-child(8)::after{content:" ram"}
 .ctrs .tr>:nth-child(6)::after,.ctrs .tr>:nth-child(7)::after,.ctrs .tr>:nth-child(8)::after{color:var(--mute)}
 .ctrs .tr .flags{margin-left:auto;padding-left:14px;max-height:none;justify-content:flex-end}}
/* Large screens: the containers in two halves. */
@media(min-width:1800px){
 .ctrs.two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0 48px;align-items:start;overflow-x:visible}
 .ctrs.two .tr,.ctrs.two .grp{min-width:0}
 .ctrs.two .tr{grid-template-columns:10px minmax(0,1.25fr) minmax(0,1.6fr) 66px 90px 50px 46px 62px minmax(0,1.1fr);gap:12px}}
/* Very large screens: the diagram, at its own size or larger, and the two boxes beside it, one above
   the other. Narrower, the boxes go under the diagram, which then keeps its size. */
@media(min-width:2400px){
 .pair{display:grid;grid-template-columns:minmax(0,calc(var(--dgh) * 300 / 293)) minmax(604px,1fr);gap:0 48px;align-items:start}
 .pair>*{min-width:0}.pair .boxes{grid-template-columns:1fr;row-gap:30px}
 .pair .bxh{display:grid;grid-template-columns:auto minmax(0,1fr) auto;grid-template-rows:34px 28px;column-gap:12px;height:auto;padding:10px 0 8px}
 .pair .bxh .id{display:contents}.pair .bxh .role{grid-area:2/1/3/4;align-self:start;white-space:normal;line-height:13px;max-height:26px}}
@media(max-width:1180px){.strip{grid-template-columns:repeat(3,minmax(0,1fr))}.cell:nth-child(3n+1){padding-left:0}.mast{grid-template-columns:auto 1fr;row-gap:12px}.spec{grid-column:1/-1;grid-row:2;padding-bottom:0}}
@media(max-width:980px){.bxh{display:grid;grid-template-columns:auto minmax(0,1fr) auto;grid-template-rows:34px 28px;column-gap:12px;height:auto;padding:10px 0 8px} .bxh .id{display:contents}.bxh .role{grid-area:2/1/3/4;align-self:start;white-space:normal;line-height:13px;max-height:26px}
 .boxes,.cols{grid-template-columns:1fr}.cols{row-gap:46px}.call{grid-template-columns:1fr;height:auto}.ci{border-right:0;border-bottom:1px solid var(--hair);height:150px}.tabs,pre.code{margin-left:0}
 .dgw svg{min-width:0;max-width:440px;max-height:none}
 .sh{grid-template-columns:40px minmax(0,1fr);grid-template-rows:24px auto;row-gap:6px;height:auto}
 .sh .note{grid-column:1/-1;justify-self:start;white-space:normal;line-height:13px}
 .models .call{min-width:0;padding-left:14px}
 .kt{gap:18px}
 .tbl.models,.tbl.eps{overflow-x:visible}.models .tr,.eps .tr{min-width:0}.models .tr.th,.eps .tr.th{display:none}
 .models .tr:not(.th){height:auto;grid-template-columns:10px auto auto minmax(0,1fr) auto;gap:5px 14px;padding:12px 0;align-items:center}
 .models .tr>.sq{grid-area:1/1;align-self:start;margin-top:5px}.models .tr>.nm2{grid-area:1/2/3/5}
 .models .tr>:nth-child(7){grid-area:1/5;justify-self:end;align-self:start}.models .tr>:nth-child(8){grid-area:2/5;align-self:end}
 .models .tr>.idc{grid-area:3/2/4/6}.models .tr>.boxc{grid-area:4/2}.models .tr>:nth-child(5){grid-area:4/3;text-align:left}.models .tr>:nth-child(6){grid-area:4/4;text-align:left}
 .models .tr>:nth-child(5)::after{content:" ctx"}.models .tr>:nth-child(6)::after{content:" tok/s"}.models .tr>:nth-child(5)::after,.models .tr>:nth-child(6)::after{color:var(--mute)}
 .nm2 b{white-space:normal}.nm2 b em{display:inline-block;margin-left:8px}
 .nm2 span{white-space:normal;line-height:16px}
 .eps .tr:not(.th){height:auto;grid-template-columns:10px minmax(0,1fr) auto;gap:5px 14px;padding:12px 0}
 .eps .tr>.sq{grid-area:1/1}.eps .tr>:nth-child(2){grid-area:1/2}.eps .tr>:nth-child(4){grid-area:1/3}
 .eps .tr>:nth-child(3){grid-area:2/2/3/4;white-space:normal}.eps .tr>:nth-child(5){grid-area:3/2;white-space:normal;overflow-wrap:anywhere}.eps .tr>:nth-child(8){grid-area:3/3}
 .eps .tr>:nth-child(6){grid-area:4/2}.eps .tr>:nth-child(7){grid-area:4/3;justify-self:end}
 .eps .tr>:nth-child(6)::before{content:"from "}.eps .tr>:nth-child(7) .auth::before{content:"auth: ";font-weight:500;color:var(--mute)}}
@media(max-width:720px){main{padding:18px 16px 56px}.mast{grid-template-columns:1fr;gap:12px}.verdict{text-align:left}.word h1{font-size:34px}
 .strip{grid-template-columns:repeat(2,minmax(0,1fr))}.cell:nth-child(n){padding-left:12px}.cell:nth-child(2n+1){padding-left:0}.cell .num{font-size:36px}
 .mast{grid-template-columns:1fr}.spec{grid-row:3}
 .attn{height:70px;align-items:flex-start;align-content:flex-start;flex-wrap:wrap;gap:6px 16px;padding:9px 0;white-space:normal;overflow-x:hidden;overflow-y:auto}
 .attn .flag{flex:0 1 auto;align-items:flex-start}.attn .flag::before{margin-top:2px}
 #mmeta{height:26px}
 .cell{height:156px}.cell .num{margin-top:8px}.cell .sub{height:30px;line-height:15px;white-space:normal;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2}
 .kv{grid-template-columns:minmax(0,1fr) auto;grid-template-rows:26px 36px;gap:2px 12px;height:78px;align-content:center}
 .kv>.k{grid-area:1/1}.kv>.x{grid-area:1/2;justify-self:end}.kv>:nth-child(2){grid-area:2/1/3/3;align-self:start}
 .kv .x svg{width:96px;height:22px}.kv .one{white-space:normal;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-height:17px;max-height:34px}
 .kv .flags{flex-wrap:wrap;row-gap:4px;white-space:normal;max-height:34px}
 .kv.svc{grid-template-rows:26px 68px;height:110px}.kv .two{-webkit-line-clamp:4;max-height:68px}.kv.svc.open{grid-template-rows:26px auto;height:auto}
 .ci{height:190px;padding-right:0} pre.code{height:auto;white-space:pre-wrap;overflow-wrap:anywhere}
 footer{flex-direction:column}
 .hy .tr,.vs .tr,.hy .tr.th,.vs .tr.th{grid-template-columns:minmax(0,112px) minmax(0,1fr);grid-template-rows:20px 20px;gap:2px 12px;align-content:center;height:58px}
 .hy .tr>div:first-child,.vs .tr>div:first-child,.hy .tr.th>span:first-child,.vs .tr.th>span:first-child{grid-row:1/3;white-space:normal;line-height:1.25}
 .hy .tr>div,.vs .tr>div{display:flex;align-items:center;gap:7px}.hy .tr>div.m,.vs .tr>div.m{display:block}.tr .ph{display:inline;vertical-align:-1px;margin-right:7px}
 .cmds .tr{grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;padding:11px 0}.cmds .tr>div:nth-child(2){grid-row:2;grid-column:1/-1}
 .cmds kbd{overflow-wrap:anywhere}}
</style></head><body>
<nav class="bar cap" aria-label="Binary Star pages"><div><div class="pgs"><a href="/" data-nav="status">Status</a><a href="/connect" data-nav="connect">Connect</a><a href="/containers" data-nav="containers">Containers</a><a href="/upkeep" data-nav="upkeep">Upkeep</a><a href="/assistant" data-nav="assistant">Assistant</a><a href="/models/">Models</a></div><span class="who"><span class="cur" title="This page is served by %BOX%">%BOX%</span><a data-peer="%PEER%" href="/" title="The same page on %PEER%">%PEER%</a></span><a href="/logout">Sign out</a></div></nav>
<script>document.querySelectorAll('[data-peer]').forEach(a=>{const set=()=>{const m=location.hostname.match(/^(castor|pollux)(.*)$/);
 a.href=location.protocol+'//'+a.dataset.peer+(m?m[2]:'.local')+(location.port?':'+location.port:'')+location.pathname+location.search};
 set();a.addEventListener('pointerdown',set);a.addEventListener('focus',set)})</script>
<main>
<header class="mast">
 <div class="word"><svg class="bsl" viewBox="26 4 150 112" width="58" height="43" aria-hidden="true"><mask id="bsl-cut" maskUnits="userSpaceOnUse" x="26" y="4" width="150" height="112"><rect x="26" y="4" width="150" height="112" fill="#fff"/><path class="mv" d="M122 16a44 44 0 1 1 0 88a44 44 0 1 1 0-88Z" fill="none" stroke="#000" stroke-width="14" pathLength="100"/></mask><g mask="url(#bsl-cut)"><circle class="disc" cx="78" cy="60" r="46" fill="#D9821A"/></g><path class="mv" d="M122 16a44 44 0 1 1 0 88a44 44 0 1 1 0-88Z" fill="none" stroke="#2E74C2" stroke-width="6" pathLength="100"/></svg><script>{const s=document.currentScript.previousElementSibling;try{if(!sessionStorage.getItem('bsl')){sessionStorage.setItem('bsl','1');requestAnimationFrame(()=>s.classList.add('bsl-play'))}}catch(e){}}</script><h1>Binary Star</h1></div>
 <div class="spec cap"><b>pollux + castor</b> · two Ryzen AI Max+ 395 boxes · 2 × 128 GB unified memory · one API</div>
 <div class="verdict" id="verdict"><span class="v" id="verdict-t">All clear</span><span class="t cap" id="age">checking</span></div>
</header>
<div class="attn cap" id="attn"></div>

<section class="sec" data-pg="status"><div class="sh"><span class="no">01</span><h2>Readouts</h2><span class="note cap" id="clock"></span></div>
 <div class="strip" id="kpis"></div></section>

<div class="pair" data-pg="status">
<section class="sec" id="dgsec"><div class="sh"><span class="no">02</span><h2>How it connects</h2><span class="note cap">every container, by network · a line moves while traffic crosses it · <button class="lnk" type="button" data-full="1" id="dgfull" title="Show the diagram on the whole screen (Esc closes it)">Full screen</button></span></div>
 <div class="dgw" id="diagram"></div></section>

<section class="sec"><div class="sh"><span class="no">03</span><h2>Boxes</h2><span class="note cap">the GPU may use 114 GiB of each box's 128 GB</span></div>
 <div class="boxes" id="boxes"></div></section>
</div>
<dialog class="pxd" id="pxd" aria-labelledby="pxt"><div class="pxh"><h4 id="pxt">Private exit</h4><button class="act" type="button" data-pxc="1">Close</button></div>
 <p class="pxs m" id="pxs"></p><div class="pxl" id="pxl"></div>
 <form class="pxa" id="pxa"><input id="pxi" type="text" inputmode="url" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="example.com" aria-label="A site to send through the private exit"><button class="act">Add</button></form>
 <p class="pxe m red" id="pxe"></p></dialog>

<section class="sec" data-pg="containers"><div class="sh"><span class="no">01</span><h2>Containers</h2><span class="note cap" id="cmeta"></span></div>
 <div class="tbl ctrs" id="ctrs"></div></section>

<section class="sec" data-pg="connect"><div class="sh"><span class="no">01</span><h2>Models</h2><span class="note cap" id="mmeta"></span></div>
 <div class="kt cap" id="ktabs" role="tablist" aria-label="Kind of model"></div>
 <div class="tbl models" id="models"></div>
 <div class="call" id="call"><div class="ci" id="callinfo"></div><div><div class="tabs" id="tabs"></div><pre class="code" id="code"></pre></div></div></section>

<section class="sec" data-pg="connect"><div class="sh"><span class="no">02</span><h2>Endpoints</h2><span class="note cap">home network: pages with a login, the hub, ssh · the rest: Tailscale and the link</span></div>
 <div class="tbl eps" id="eps"></div></section>

<section class="sec cols" data-pg="upkeep">
 <div><div class="sh"><span class="no">01</span><h2>Upkeep</h2><span class="note cap" id="hymeta"></span></div><div class="tbl hy" id="hygiene"></div></div>
 <div><div class="sh"><span class="no">02</span><h2>Versions</h2><span class="note cap">red: the boxes differ</span></div><div class="tbl vs" id="versions"></div></div>
</section>

<section class="sec" data-pg="upkeep"><div class="sh"><span class="no">03</span><h2>Upgrades</h2><span class="note cap" id="upmeta"></span></div>
 <div class="tbl ups" id="upgs"></div></section>

<section class="sec" data-pg="upkeep"><div class="sh"><span class="no">04</span><h2>Runbook</h2><span class="note cap">click a command to copy it</span></div><div class="tbl cmds" id="cmds"></div></section>

<section class="sec" data-pg="assistant"><div class="sh"><span class="no">01</span><h2>Accounts</h2><span class="note cap" id="ameta"></span></div>
 <div class="tbl accts" id="accts"></div></section>

<section class="sec cols" data-pg="assistant">
 <div><div class="sh"><span class="no">02</span><h2>Setup</h2><span class="note cap">pollux</span></div><div class="tbl aset" id="asetup"></div></div>
 <div><div class="sh"><span class="no">03</span><h2>Commands</h2><span class="note cap">on pollux · click one to copy it</span></div><div class="tbl cmds acmds" id="acmds"></div></div>
</section>

<footer class="cap"><span>Never forward these ports to the internet. From outside, use Tailscale.</span><span id="foot"></span></footer>
</main>
<noscript><style>main{visibility:visible!important}</style></noscript>
<script>
// The hub writes its latest status in here, so the first frame is drawn with real data.
let ST=/*STATUS*/null;
const $=id=>document.getElementById(id);
const HOST=location.hostname;
const BOXES=['pollux','castor'];   // pollux first, as in the diagram: the box people start at
const ROLE={castor:'coding and agent models · cluster-mode head',pollux:'chat · embeddings · images · video · gateway · monitoring'};
// Reach each box by the same kind of name this page was opened with: pollux.local, pollux (Tailscale), ...
function host(box){const m=HOST.match(/^(castor|pollux)(.*)$/);return m?box+m[2]:box+'.local'}
// The model servers and Prometheus have no login, so the firewall (host/firewall.sh) keeps them to
// Tailscale and the link: from a .local page they open by the box's Tailscale name. The Models page
// (:8090) answers only this box and the other one; people open it through the hub, at /models/.
const TAILNET_ONLY=[8080,8081,9090];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const GiB=2**30;
const gib=b=>b==null?'—':(b/GiB).toFixed(b>=100*GiB?0:1)+' GiB';
const mib=b=>b==null?'':b<GiB?Math.max(1,Math.round(b/2**20))+' MiB':gib(b);
const gb=b=>b==null?'—':b>=1e12?(b/1e12).toFixed(2)+' TB':b>=1e9?(b/1e9).toFixed(b>=1e11?0:1)+' GB':b>=1e6?(b/1e6).toFixed(1)+' MB':Math.round(b/1e3)+' kB';
const tps=v=>v==null?'—':v>=100?Math.round(v)+'':v.toFixed(1);
const ago=s=>s==null?'—':s<60?Math.round(s)+' s':s<3600?Math.round(s/60)+' min':s<172800?(s/3600).toFixed(s<36000?1:0)+' h':Math.round(s/86400)+' d';
const upt=s=>s==null?'—':s<3600?Math.round(s/60)+' min':s<86400?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':Math.floor(s/86400)+' d '+Math.floor(s%86400/3600)+' h';
const cnt=(n,a,b)=>n+' '+(n===1?a:(b||a+'s'));
const pct=(a,b)=>a!=null&&b?Math.max(0,Math.min(100,100*a/b)):0;
// Only touch the DOM when the markup really changed: keeps hover, focus and running animations.
const SEEN={};function put(id,html){if(SEEN[id]===html)return;SEEN[id]=html;const el=$(id);if(el)el.innerHTML=html}
function setText(id,t){const el=$(id);if(el&&el.textContent!==t)el.textContent=t}
// An SVG text of name+tail no wider than w: the name cut short with "…" if need be. Measured once per
// name, so an unchanged name never touches the drawing again.
const FIT={};function fitText(id,name,tail,w){const el=$(id),k=name+tail+'|'+w;if(!el||FIT[id]===k)return;FIT[id]=k;
 el.textContent=name+tail;for(let n=name.length-1;n>0&&el.getComputedTextLength()>w;n--)el.textContent=name.slice(0,n)+'…'+tail}
const meter=(p,cls)=>`<div class="meter ${cls||''}${p>92?' hot':''}"><i style="width:${p.toFixed(1)}%"></i></div>`;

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
// host/memory.py's readings for a box: GPU memory per model and other GPU user, RAM per container.
// Older than two minutes (the timer stopped, or the box is down): none, rather than stale numbers.
function MEM(n){const p=PB(n);return p.mem_age!=null&&p.mem_age<120?{g:p.gmem||{},o:p.gother||{},c:p.cmem||{}}:{g:{},o:{},c:{}}}

// Where every page and API lives. [name, what, box, port, path, login, flags]
const EP=[
 ['Chat','Open WebUI: chat, web search, documents, voice, images, video','pollux',3000,'/','login'],
 ['Gateway API','OpenAI- and Anthropic-compatible; one key per app (make key APP=name)','pollux',4000,'/v1','key',{nolink:1}],
 ['Gateway admin','LiteLLM: keys, spend and request logs','pollux',4000,'/ui','login'],
 ['Grafana','Dashboards over 90 days, email alerts','pollux',3001,'/d/binarystar','login'],
 ['llama-swap','pollux\'s model server; its page shows what is loaded and the logs','pollux',8080,'/ui','none'],
 ['llama-swap','castor\'s model server','castor',8080,'/ui','none'],
 ['Cluster mode','One huge model across both boxes, while switched on','castor',8081,'/','none',{optional:1}],
 ['Models page','The library on the NAS and both boxes; paste a Hugging Face link to download','pollux',8090,'/models/','login',{via:1}],
 ['Models page','The same page, served by castor\'s hub','castor',8090,'/models/','login',{via:1}],
 ['Prometheus','Raw metrics behind Grafana, kept 90 days','pollux',9090,'/','none'],
 ['Hub MCP','lab_status and list_models tools for the chat page; answers the box\'s containers only','pollux',80,'/mcp','none',{nolink:1,hub:1}],
 ['NAS','Synology DSM; models in /volume1/models, nightly backups','nas',5000,'/','login'],
 ['Tailscale','Machines, keys, SSH','ext','https://login.tailscale.com/admin/machines','','login'],
 ['Hugging Face','Tokens and gated-model licenses for the boxes\' account','ext','https://huggingface.co/settings/tokens','','login']];
function epUrl(e){if(e[2]==='ext')return e[3];
 if((e[6]||{}).via)return `http://${host(e[2])}${e[4]}`;   // through the hub: port 80, the hub's sign-in
 const b=B(e[2]);if(e[3]===3000&&b.chat_https)return b.chat_https+e[4];   // the microphone works only on HTTPS
 if(e[2]==='nas'){return ST&&ST.nas_host?`http://${ST.nas_host}:5000/`:''}
 let h=host(e[2]);if(TAILNET_ONLY.includes(e[3])&&h.endsWith('.local'))h=e[2];
 return `http://${h}${e[3]===80?'':':'+e[3]}${e[4]}`}
function epState(e){if(e[2]==='ext')return 'ext';if(e[2]==='nas')return ST.nas==null?'ext':ST.nas?'up':'down';
 if(!isUp(e[2]))return 'down';if((e[6]||{}).hub)return 'up';return portUp(e[2],e[3])?'up':(e[6]||{}).optional?'off':'down'}
const epReach=e=>e[2]==='ext'?'internet':(e[6]||{}).hub?'the box\'s containers':e[2]==='nas'?'home network':TAILNET_ONLY.includes(e[3])&&!(e[6]||{}).via?'tailscale · link':'home network · tailscale';

// ---- What needs attention ------------------------------------------------------------------
// Each issue names the view with its detail (pg), and links there from the other views.
function issues(){const out=[],add=(sev,text,pg='status')=>out.push({sev,text,pg}),pm=PM();
 for(const n of BOXES){const b=B(n);
  if(b.down){add('crit',`${n} is not answering`);continue}
  for(const p of (b.assistant||{}).people||[])if(p.uses&&p.check&&!p.check.ok)add('bad',`${p.name||'an account'}: the Assistant's check failed · ${p.check.failed.map(f=>f.name).join(', ')}`,'assistant');
  for(const p of (b.assistant||{}).people||[])if(p.gmail.connected&&p.gmail.error)add('warn',`${p.name||'an account'}: Google refused its Gmail · Connect again in their Settings`,'assistant');
  if(!b.llm&&!b.cluster)add('crit',`${n}: model server down`);
  const g=gpu(n);if(g.total&&g.used/g.total>.97)add('warn',`${n}: GPU memory ${Math.round(100*g.used/g.total)}% full`);
  if(b.disk_size&&b.disk_free/b.disk_size<.08)add('warn',`${n}: drive ${Math.round(100*(1-b.disk_free/b.disk_size))}% full`);
  const u=b.updates;if(u){if(u.critical)add('crit',`${n}: ${cnt(u.critical,'critical vulnerability','critical vulnerabilities')} with a fix`,'upkeep');
   if(u.security)add('warn',`${n}: ${cnt(u.security,'security update')} waiting`,'upkeep');if(u.reboot)add('info',`${n}: reboot needed`,'upkeep');
   if(u.checked&&ST.time-u.checked>3*3600)add('warn',`${n}: update check last ran ${ago(ST.time-u.checked)} ago`,'upkeep')}
  const q=PB(n).queued;if(q)add('info',`${n}: ${cnt(q,'request')} queued`);
  const ea=PB(n).exporter_age;if(ea!=null&&ea>300)add('warn',`${n}: exporter silent for ${ago(ea)}`)}
 for(const n of BOXES){if(B(n).down)continue;const ct=CT(n);if(!ct)continue;   // containers (drawContainers)
  for(const [k,c] of Object.entries(ct)){const bad=ctBad(c);if(bad)add(bad[0],`${n}: ${k} ${bad[1]}`,'containers')}}
 for(const n of BOXES){const a=PB(n).mem_age;if(a!=null&&a>300&&!B(n).down)add('warn',`${n}: container readings ${ago(a)} old · make memory`,'containers')}
 for(const e of EP){const s=epState(e);if(s==='down'&&!(e[2]!=='nas'&&!isUp(e[2])))add(e[2]==='nas'?'warn':'crit',`${e[0]}${e[2]==='castor'||e[2]==='pollux'?' on '+e[2]:''} is down`,'connect')}
 for(const n of BOXES){const v=B(n).vpn;if(!v||B(n).down||VPNP)continue;   // the chat tools' VPN (vpnRow)
  if(v.want==='off')add('warn','VPN off: web search, page reading and code use the home connection');
  else if(v.up<v.tunnels.length)add('crit','VPN down: '+v.tunnels.filter(t=>!(t.status==='running'&&t.ip)).map(t=>t.tool).join(', ')+' stopped')}
 if(!pm.ok)add('warn','Prometheus not answering: live numbers are stale');
 else{for(const t of pm.targets||[])if(!t.up&&t.job!=='cluster')add('warn',`Prometheus can't scrape ${t.instance}`);
  const bt=(pm.backup||{}).ts;if(bt&&ST.time-bt>36*3600)add('warn',`last backup ${ago(ST.time-bt)} ago`,'upkeep')}
 const order={crit:0,warn:1,info:2};return out.sort((a,b)=>order[a.sev]-order[b.sev])}
function drawAttention(){const is=issues(),real=is.filter(i=>i.sev!=='info'),crit=is.some(i=>i.sev==='crit');
 const v=$('verdict'),cls='verdict'+(crit?' bad':'');if(v.className!==cls)v.className=cls;
 setText('verdict-t',real.length?cnt(real.length,'issue'):'All clear');
 put('attn',`<span class="lbl">Attention</span>`+(is.length?is.map(i=>i.pg!==PAGE?`<a class="flag ${i.sev}" href="${PATH[i.pg]}" data-nav="${i.pg}" title="${esc(NAME[i.pg])}">${esc(i.text)} →</a>`
  :`<span class="flag ${i.sev}">${esc(i.text)}</span>`).join(''):
  `<span class="flag ok">nothing needs you · both boxes, every endpoint and the backups are fine</span>`));
 // each page's tab carries the mark of its worst Attention item
 const worst={};for(const i of is)if(i.sev==='crit'||i.sev==='warn'&&worst[i.pg]!=='crit')worst[i.pg]=i.sev;
 document.querySelectorAll('.bar .pgs [data-nav]').forEach(a=>{const s=worst[a.dataset.nav];if((a.dataset.sev||'')!==(s||''))s?a.dataset.sev=s:delete a.dataset.sev})}

// ---- Sparklines: thin lines on one shared scale, no fill ------------------------------------
function spark(lines,w,h,max){const all=lines.flatMap(([,v])=>v||[]).filter(x=>x!=null);
 if(!all.length)return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path class="none" d="M0 ${h-1}H${w}"/></svg>`;
 const top=Math.max(max||0,...all)||1;let out=`<path class="base" d="M0 ${h-.5}H${w}"/>`;
 for(const [cls,v] of lines){if(!v||!v.length)continue;const dx=w/(v.length-1);let d='',pen=false;
  v.forEach((y,i)=>{if(y==null){pen=false;return}d+=(pen?'L':'M')+(i*dx).toFixed(1)+' '+(h-1-(h-3)*y/top).toFixed(1);pen=true});
  out+=`<path class="${cls}" d="${d}"/>`}
 return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${out}</svg>`}
const SER=k=>((PM().series||{})[k])||{};

// ---- Readouts ------------------------------------------------------------------------------
function drawKpis(){const pm=PM();
 const eps=EP.filter(e=>e[2]!=='ext'&&!(e[6]||{}).optional&&!(e[2]==='nas'&&ST.nas==null)),upN=eps.filter(e=>epState(e)==='up').length;
 const sum=k=>BOXES.reduce((a,n)=>a+(PB(n)[k]||0),0),gen=BOXES.reduce((a,n)=>a+nowTps(n),0),t24=sum('tok24h'),nopen=n=>OPEN(n)?OPEN(n).length:PB(n).inflight||0,infl=BOXES.reduce((a,n)=>a+nopen(n),0),qd=sum('queued'),W=sum('gpu_watts'),bk=pm.backup||{};
 const t24s=t24>=1e6?(t24/1e6).toFixed(2)+'M':t24>=1e3?(t24/1e3).toFixed(1)+'k':Math.round(t24)+'';
 const tg=pm.targets||[],cap=t=>`<div class="cap mute" style="height:30px;display:flex;align-items:flex-end">${t}</div>`;
 const duo=n=>{const g=gpu(n),p=pct(g.used,g.total);return `<div class="duo cap"><span>${n}</span>${meter(p,'thin')}<span class="r">${g.used!=null?Math.round(g.used/GiB):'—'}/${g.total?Math.round(g.total/GiB):'—'}</span></div>`};
 const used=BOXES.reduce((a,n)=>a+(gpu(n).used||0),0),tot=BOXES.reduce((a,n)=>a+(gpu(n).total||0),0);
 const old=bk.ts&&ST.time-bk.ts>36*3600,ba=bk.ts?ago(ST.time-bk.ts).split(' '):null;
 const cells=[
  ['Endpoints up',`<div class="num${upN<eps.length?' red':''}">${upN}<small>/ ${eps.length}</small></div>`,`${BOXES.filter(isUp).length} of 2 boxes${ST.nas==null?'':' · NAS '+(ST.nas?'up':'down')}`,
   cap(pm.ok?`${tg.filter(t=>t.up).length}/${tg.length} scrape targets up`:'prometheus not answering')],
  ['Writing now',`<div class="num">${tps(gen)}<small>tok/s</small></div>`,`${t24s} tokens in 24 h`,spark(BOXES.map(n=>[n,SER('gen')[n]]),200,30)],
  ['Requests',`<div class="num">${infl}<small>running</small></div>`,((wn,rn)=>wn?`${fmtN(wn)} tokens written · ${qd} queued`:rn?`${fmtN(rn)} prompt tokens read · ${qd} queued`:`${qd} queued`)(BOXES.reduce((a,n)=>a+(writtenBox(n)||0),0),BOXES.reduce((a,n)=>a+((readBox(n)||{}).read||0),0)),cap(BOXES.map(n=>`${n} ${nopen(n)}`).join(' · '))],
  ['GPU memory',`<div class="num">${tot?Math.round(used/GiB):'—'}<small>/ ${tot?Math.round(tot/GiB):'—'} GiB</small></div>`,tot?gib(tot-used)+' free':'—',`<div style="display:grid;gap:4px;align-content:end;height:30px">${duo('pollux')}${duo('castor')}</div>`],
  ['GPU power',`<div class="num">${Math.round(W)}<small>W</small></div>`,BOXES.map(n=>`${n} ${PB(n).gpu_temp!=null?Math.round(PB(n).gpu_temp)+' °C':'—'}`).join(' · '),spark(BOXES.map(n=>[n,SER('watts')[n]]),200,30)],
  ['Last backup',`<div class="num${old?' red':''}">${ba?`${ba[0]}<small>${ba[1]} ago</small>`:'—'}</div>`,bk.ts?`${gb(bk.bytes)} to the NAS`:'none recorded yet',cap('nightly · keeps 14')]];
 put('kpis',cells.map(([k,v,s,viz])=>`<div class="cell"><div class="cap ink">${k}</div>${v}<div class="sub m">${s}</div><div class="viz">${viz}</div></div>`).join(''))}

// ---- How it connects -----------------------------------------------------------------------
// One lane per box. In each, its Docker networks (dashed outlines) and the containers on them; the
// host network holds what runs with the box's own ports. Clients come in from the left, over the
// home network or Tailscale. The chat tools (search, page reading, code) run inside their own
// network, which sends out through one of the four Gluetun tunnels (the vpn-link network) and leaves
// home at the top, through NordVPN, or, for the sites on the private exit's list, through the owner's
// own WireGuard server (tunnel-private, the Tunnels box's last row). The assistant's Gmail and web push leave on the left, over the
// home line. Pictures, music and video skip LiteLLM: Open WebUI and the videos container ask pollux's
// llama-swap directly. Every node has a wide place (x, y,
// w, h) and a narrow one (nx: below 980 px, one 400-wide column), and keeps its id in both, so
// drawDiagram updates either drawing.
const NARROW=matchMedia('(max-width:980px)');
const WIDE=matchMedia('(min-width:1800px)');     // a large screen: the containers in two halves
const LP=84,LC=812,NP=100,NC=1778;   // the top of pollux's and castor's lane: wide, narrow
const N=[
 {id:'browser',x:16,y:LP+66,w:150,h:56,nx:[22,0,170,56],t:'Browser',s:'chat · hub · grafana',ext:1},
 {id:'apps',x:16,y:LP+146,w:150,h:56,nx:[208,0,170,56],t:'Apps and agents',s:'api · own key each',ext:1},
 {id:'nas',x:16,y:LP+688,w:150,h:52,nx:[208,NC+734,170,52],t:'NAS',s:'models · backups',ext:1},
 {id:'privexit',x:776,y:12,w:224,h:52,nx:[208,NC+794,170,52],t:'Private exit → the web',s:'your own wireguard server',nt:'Private exit',ns:'your server → web',ext:1},
 {id:'nordvpn',x:1010,y:12,w:160,h:52,nx:[22,NC+734,170,52],t:'NordVPN → the web',s:'a city per tunnel',nt:'NordVPN',ns:'wireguard → the web',ext:1},
 {id:'google',x:16,y:LP+324,w:150,h:52,nx:[22,NC+794,170,52],t:'Gmail · web push',s:'over the home line',ext:1},
 // pollux: the gateway network
 {id:'owui',x:248,y:LP+66,w:170,h:56,nx:[22,NP+66,170,56],t:'Open WebUI',s:':3000 · chat page',box:'pollux',port:3000,ep:0,ct:['open-webui']},
 {id:'litellm',x:248,y:LP+146,w:170,h:56,nx:[208,NP+66,170,56],t:'LiteLLM',s:':4000 · keys · logs',box:'pollux',port:4000,ep:2,ct:['litellm']},
 {id:'postgres',x:248,y:LP+226,w:120,h:52,nx:[208,NP+134,170,48],t:'Postgres',s:'keys · usage',box:'pollux',ct:['litellm-db']},
 {id:'vpn-search',x:470,y:LP+66,w:420,h:50,nx:[22,NP+194,356,50],t:'vpn-search',box:'pollux',tunnel:'search',tools:['searxng'],ct:['vpn-search','searxng']},
 {id:'vpn-read',x:470,y:LP+124,w:420,h:50,nx:[22,NP+252,356,50],t:'vpn-read',box:'pollux',tunnel:'page reading',tools:['playwright'],ct:['vpn-read','playwright']},
 {id:'vpn-code',x:470,y:LP+182,w:420,h:50,nx:[22,NP+310,356,50],t:'vpn-code',box:'pollux',tunnel:'code',tools:['jupyter','open-terminal'],ct:['vpn-code','jupyter','open-terminal']},
 {id:'docling',x:470,y:LP+256,w:99,h:48,nx:[22,NP+372,170,48],t:'Docling',s:'reads files',box:'pollux',ct:['docling']},
 {id:'kokoro',x:577,y:LP+256,w:99,h:48,nx:[208,NP+372,170,48],t:'Voice',s:'stt · kokoro',box:'pollux',ct:['kokoro','stt']},
 {id:'videos',x:684,y:LP+256,w:99,h:48,nx:[22,NP+428,170,48],t:'Videos',s:'makes video',box:'pollux',ct:['videos']},
 {id:'resolver',x:791,y:LP+256,w:99,h:48,nx:[208,NP+428,170,48],t:'Resolver',s:'dns → tunnel',box:'pollux',ct:['resolver']},
 {id:'assistant',x:248,y:LP+326,w:140,h:48,nx:[208,NP+484,170,48],t:'Assistant',s:'mail · push',box:'pollux',ct:['assistant']},
 {id:'approvals',x:470,y:LP+326,w:130,h:48,nx:[22,NP+484,170,48],t:'Approvals',s:'judges tool use',box:'pollux',ct:['approvals']},
 // pollux: the four Gluetun tunnels and the private exit's, on their own internal network (vpn-link)
 {id:'tunnels',x:920,y:LP+66,w:250,h:164,nx:[22,NP+580,356,152],t:'Tunnels',s:'',box:'pollux',gl:1,ct:['tunnel-1','tunnel-2','tunnel-3','tunnel-4']},
 // pollux: the model server
 {id:'swap-pollux',x:248,y:LP+422,w:170,h:150,nx:[22,NP+900,356,150],t:'llama-swap',s:':8080 · loads on demand',box:'pollux',port:8080,ep:4,swap:'pollux',ct:['llm']},
 {id:'ctl-pollux',x:470,y:LP+422,w:170,h:52,nx:[22,NP+1062,170,66],t:'halogen-ctl',s:'has the docker socket',ns:'docker socket',box:'pollux',ct:['halogen-ctl']},
 {id:'eng-pollux',x:470,y:LP+486,w:170,h:86,nx:[208,NP+1062,170,66],t:'Halogen · ComfyUI',s:'one container per model',ns:'one per model',box:'pollux',engine:1},
 // pollux: monitoring, and the host network
 {id:'prom',x:248,y:LP+624,w:170,h:52,nx:[22,NP+1410,170,52],t:'Prometheus',s:':9090 · scrapes both',box:'pollux',port:9090,ep:9,ct:['prometheus']},
 {id:'graf',x:470,y:LP+624,w:170,h:52,nx:[208,NP+1410,170,52],t:'Grafana',s:':3001 · email alerts',box:'pollux',port:3001,ep:3,ct:['grafana']},
 {id:'hub-pollux',x:680,y:LP+624,w:118,h:52,nx:[22,NP+1502,170,52],t:'Hub',s:':80 · lab tools',box:'pollux',hub:1,ct:['hub']},
 {id:'fetch-pollux',x:802,y:LP+624,w:118,h:52,nx:[208,NP+1502,170,52],t:'Models page',s:':8090 · hf↔nas',box:'pollux',port:8090,ep:7,ct:['fetcher']},
 {id:'exp-pollux',x:924,y:LP+624,w:118,h:52,nx:[22,NP+1566,170,52],t:'Exporters',s:':9100 metrics',box:'pollux',ct:['node-exporter','bstar-exporter','bstar-nas-exporter']},
 {id:'backup',x:1046,y:LP+624,w:118,h:52,nx:[208,NP+1566,170,52],t:'Backups',s:'nightly → nas',backup:1},
 // castor
 {id:'swap-castor',x:248,y:LC+66,w:170,h:150,nx:[22,NC+66,356,150],t:'llama-swap',s:':8080 · as memory allows',box:'castor',port:8080,ep:5,swap:'castor',ct:['llm']},
 {id:'ctl-castor',x:470,y:LC+66,w:170,h:52,nx:[22,NC+228,170,66],t:'halogen-ctl',s:'has the docker socket',ns:'docker socket',box:'castor',ct:['halogen-ctl']},
 {id:'eng-castor',x:470,y:LC+130,w:170,h:86,nx:[208,NC+228,170,66],t:'Halogen engine',s:'one container per model',ns:'one per model',box:'castor',engine:1},
 {id:'cluster',x:248,y:LC+272,w:170,h:52,nx:[208,NC+576,170,52],t:'Cluster mode',s:':8081 · when needed',box:'castor',port:8081,ep:6,optional:1,ct:['binarystar-cluster']},
 {id:'hub-castor',x:470,y:LC+272,w:118,h:52,nx:[22,NC+576,170,52],t:'Hub',s:':80 · status',box:'castor',hub:1,ct:['hub']},
 {id:'fetch-castor',x:594,y:LC+272,w:118,h:52,nx:[22,NC+640,170,52],t:'Models page',s:':8090 · hf↔nas',box:'castor',port:8090,ep:8,ct:['fetcher']},
 {id:'exp-castor',x:718,y:LC+272,w:118,h:52,nx:[208,NC+640,170,52],t:'Exporters',s:':9100 metrics',box:'castor',ct:['node-exporter','bstar-exporter','bstar-nas-exporter']}];
// The networks: [label, wide x y w h, narrow x y w h]
const NETS=[
 ['docker network · gateway · 10.77.10.0/24',[232,LP+42,672,344],[10,NP+42,380,502]],
 ['vpn-link',[912,LP+42,258,200],[10,NP+556,380,188]],
 ['docker network · llm',[232,LP+398,938,188],[10,NP+876,380,496]],
 ['docker network · ops',[232,LP+600,424,86],[10,NP+1386,380,86]],
 ['host network',[664,LP+600,506,86],[10,NP+1478,380,152]],
 ['docker network · llm',[232,LC+42,938,188],[10,NC+42,380,496]],
 ['host network',[232,LC+248,614,88],[10,NC+552,380,152]]];
const TUN=['vpn-search','vpn-read','vpn-code'],HELP=['docling','kokoro','videos','resolver'];
const GLX=[1040,1066,1092,1118],PXX=990;   // where each tunnel's line leaves the Tunnels box for NordVPN, and the private exit's (wide)
// A box's version: what host/updates.py learns each hour from the service itself (README, "Versions"),
// written short: no "v" before a dotted number, SearXNG's date without its commit.
const VER=s=>String(s||'').replace(/^1\.1\.1-dev /,'').replace(/^v(?=\d+\.)/,'').replace(/^(\d{4}\.\d+\.\d+)-\w+$/,'$1');
const verOf=n=>{const p=PB(n.box),vs=p.versions||{},ct=p.ct||{};
 if(n.swap)return VER(vs['llama-swap']);if(n.engine)return VER(vs.halogen);if(n.id==='cluster'){const c=B('castor').cluster_mode||{};return c.model==='deepseek'&&c.state!=='off'&&c.engine?'strix '+c.engine:VER(vs['llama.cpp'])}
 return VER(((n.ct&&ct[n.ct[0]])||{}).version)};   // its own container's: a tunnel's tools have theirs
function setVer(id,t){const el=$(id),bg=$(id+'-bg');if(!el||el.textContent===t)return;el.textContent=t;if(!bg)return;
 const b=t?el.getBBox():{x:0,y:0,width:0,height:0};bg.setAttribute('x',b.x-3);bg.setAttribute('y',b.y);bg.setAttribute('width',b.width&&b.width+6);bg.setAttribute('height',b.height)}
const E=[ // [id, wide path, narrow path (none: wide only), kind, what moves it (flows below)]
 ['browser-owui',`M166 ${LP+94}H246`,`M107 56V${NP+64}`,'req','owui'],
 ['apps-litellm',`M166 ${LP+174}H246`,`M293 56V${NP+64}`,'req','apps'],
 ['owui-litellm',`M333 ${LP+122}V${LP+144}`,`M192 ${NP+94}H206`,'req','owui-llm'],
 ['litellm-db',`M308 ${LP+202}V${LP+224}`,`M293 ${NP+122}V${NP+132}`,'req','db'],
 ['owui-tools',`M418 ${LP+94}H452V${LP+244}H840.5`,null,'bus','tools'],
 ...[91,149,207].map((d,i)=>['owui-t'+i,`M452 ${LP+d}H468`,null,'req',TUN[i]]),
 ...[519.5,626.5,733.5,840.5].map((x,i)=>['owui-h'+i,`M${x} ${LP+244}V${LP+254}`,null,'req',HELP[i]]),
 // each tool's network into the tunnels (whichever carries it now), each tunnel out to NordVPN, and
 // the private exit's out to the owner's server
 ...[91,149,207].map((d,i)=>['vpn-out'+i,`M890 ${LP+d}H918`,null,'req',TUN[i]]),
 ...GLX.map((x,i)=>['tun-out'+i,`M${x} ${LP+66}V66`,null,'req','tunnel-'+(i+1)]),
 ['tun-outp',`M${PXX} ${LP+66}V66`,null,'req','tunnel-private'],
 // the assistant: Open WebUI's tool calls in, its mail and pushes out on the left, the watcher's
 // sorting through LiteLLM; approvals: Open WebUI asks it whether a tool call may run
 ['owui-tools2',`M452 ${LP+244}V${LP+358}`,null,'bus','tools2'],
 ['owui-appr',`M452 ${LP+358}H468`,null,'req','approvals'],
 ['asst-out',`M248 ${LP+350}H168`,null,'req','assistant'],
 ['asst-llm',`M380 ${LP+326}V${LP+204}`,null,'req','asst-llm'],
 // pictures, music and video: straight to pollux's llama-swap, not through LiteLLM
 ['owui-direct',`M452 ${LP+358}V${LP+432}H420`,null,'req','direct'],
 ['p-swap-ctl',`M418 ${LP+448}H468`,`M107 ${NP+1050}V${NP+1060}`,'req','pollux:start'],
 ['p-swap-eng',`M418 ${LP+529}H468`,`M293 ${NP+1050}V${NP+1060}`,'req','pollux:eng'],
 ['p-ctl-eng',`M555 ${LP+474}V${LP+484}`,`M192 ${NP+1095}H206`,'req','pollux:start'],
 ['c-swap-ctl',`M418 ${LC+92}H468`,`M107 ${NC+216}V${NC+226}`,'req','castor:start'],
 ['c-swap-eng',`M418 ${LC+173}H468`,`M293 ${NC+216}V${NC+226}`,'req','castor:eng'],
 ['c-ctl-eng',`M555 ${LC+118}V${LC+128}`,`M192 ${NC+261}H206`,'req','castor:start'],
 ['prom-pollux',`M333 ${LP+624}V${LP+574}`,null,'scrape'],
 ['prom-castor',`M300 ${LP+676}V${LC+64}`,null,'scrape'],
 ['graf-prom',`M470 ${LP+650}H420`,`M208 ${NP+1436}H194`,'scrape'],
 ['litellm-out',`M400 ${LP+202}V${LP+392}`,`M378 ${NP+108}H386V${NP+975}`,'bus','models'],
 ['litellm-pollux',`M400 ${LP+392}V${LP+420}`,`M386 ${NP+975}H380`,'req','pollux'],
 // over: drawn last, on a paper-coloured underlay, so the lines it crosses pass under it
 ['owui-asst',`M452 ${LP+340}H390`,null,'req over','owui-asst'],
 ['litellm-castor',`M400 ${LP+392}H436V${LC+150}H420`,`M386 ${NP+975}V${NC+141}H380`,'req over','castor'],
 ['litellm-cluster',`M436 ${LC+150}V${LC+298}H420`,`M386 ${NC+141}V${NC+602}H380`,'req over','cluster']];
// What leaves home, and how (the panel beside the tunnels): wide lines, narrow lines.
const OUT=[['Each tool leaves by a tunnel; every','1–3 h the spare takes one over,','and listed sites the private exit.','A tunnel down stops its tool: no','fallback. Mail and push: home line.'],
 ['Each tool leaves by a tunnel; every 1–3 h the','spare takes one over, and listed sites take the','private exit. A tunnel down stops its tool: no','fallback. Mail and push use the home line.']];
// The one-column diagram is for narrow screens, but not in full screen, which shows the wide one.
let FULL=false;const NAR=()=>NARROW.matches&&!FULL;
const pos=n=>{if(!NAR())return n;const [x,y,w,h]=n.nx;return {...n,x,y,w,h,t:n.nt||n.t,s:n.ns||n.s}};
// The In memory panel beside (wide) or under (narrow) each llama-swap: x, y, width, and the most rows it lists.
const memBox=box=>{const sw=pos(N.find(n=>n.swap===box));return NAR()?{X:22,Y:sw.y+240,W:356,max:5,two:1}:{X:656,Y:sw.y,W:514,max:5}};
// The model containers halogen-ctl started: halogen-<model> (Halogen, Gufo) and comfyui-<model> (ComfyUI).
const ENG=box=>Object.entries(CT(box)||{}).filter(([k,c])=>/^(halogen|comfyui)-/.test(k)&&!/^halogen-(ctl|quant)/.test(k)&&c.state==='running').map(([k])=>k.replace(/^(halogen|comfyui)-/,''));
function ctUp(box,k){const c=CT(box);if(!c)return true;const x=c[k];return !!x&&x.state==='running'&&x.health!=='unhealthy'}
function nodeState(n){if(n.ext)return 'ext';
 if(n.backup){const t=(PM().backup||{}).ts;return !t?'off':ST.time-t<36*3600?'up':'down'}
 if(!isUp(n.box))return 'down';if(n.hub)return 'up';
 if(n.swap)return B(n.box).llm?'up':B(n.box).cluster?'off':'down';
 if(n.tunnel){const v=B(n.box).vpn;if(!v||v.want==='off')return 'off';const t=v.tunnels.find(t=>t.name===n.id);return t&&t.status==='running'&&t.ip?'up':'down'}
 if(n.gl){const v=B(n.box).vpn;if(!v||v.want==='off')return 'off';return n.ct.every(k=>ctUp(n.box,k))&&v.up===v.tunnels.length?'up':'down'}
 if(n.engine)return ENG(n.box).length?'up':'idle';
 if(n.port)return portUp(n.box,n.port)?'up':n.optional?'off':'down';
 return n.ct.every(k=>ctUp(n.box,k))?'up':'down'}
function nodeUrl(n){if(n.ep!=null)return epUrl(EP[n.ep]);if(n.hub)return `http://${host(n.box)}/`;return ''}
function drawDiagramOnce(){const nar=NAR();for(const k in FIT)delete FIT[k];   // its texts are new
 const node=n0=>{const n=pos(n0),u=nodeUrl(n),R=n.x+n.w;let tools='';
  if(n.tools){let r=R-30;tools=n.tools.slice().reverse().map(k=>{const w=Math.round(k.length*6.7+24);r-=w;const g=`<g class="tool" id="tool-${k}"><rect x="${r+.5}" y="${n.y+10.5}" width="${w}" height="29"/><text x="${r+w/2}" y="${n.y+29}" text-anchor="middle">${k}</text><rect class="verbg" id="ver-tool-${k}-bg" width="0" height="0"/><text class="ver" id="ver-tool-${k}" x="${r+w-5}" y="${n.y+14}" text-anchor="end"></text></g>`;r-=8;return g}).join('')}
  const inner=`<g class="n" id="n-${n.id}" data-st="${nodeState(n)}"><title id="tt-${n.id}">${esc(n.t)}${u?' · '+esc(u):''}</title>
  <rect class="box" x="${n.x+.5}" y="${n.y+.5}" width="${n.w}" height="${n.h}"/><rect class="st" x="${R-16}" y="${n.y+12}" width="7" height="7"/>
  <text class="t" x="${n.x+14}" y="${n.y+23}">${esc(n.t)}</text><text class="s" id="s-${n.id}" x="${n.x+14}" y="${n.y+40}">${esc(n.s||'')}</text>${tools}
  ${n.engine?`<text class="lv" id="lv-${n.id}" x="${n.x+14}" y="${n.y+58}"></text>`:''}
  ${n.gl?[1,2,3,4,'p'].map((i,j)=>{const y=n.y+(nar?40:42)+(j+1)*(nar?20:22);return `<g class="tun" id="tun-${i}"><rect class="tsq" x="${n.x+14.5}" y="${y-8.5}" width="7" height="7"/><text class="tnm" x="${n.x+30}" y="${y}">${i==='p'?'private':'tunnel-'+i}</text><text class="tus" id="tus-${i}" x="${n.x+96}" y="${y}"></text></g>`}).join(''):''}
  ${n.ct&&n.w>=150&&!n.tools?`<text class="ram" id="ram-${n.id}" x="${R-24}" y="${n.y+23}" text-anchor="end"></text>`:''}
  ${n.swap?`<g id="dsw-${n.swap}"></g>`:''}${n.ct||n.swap||n.engine||n.id==='cluster'?`<rect class="verbg" id="ver-${n.id}-bg" width="0" height="0"/><text class="ver" id="ver-${n.id}" x="${R-8}" y="${n.y+3.5}" text-anchor="end"></text>`:''}</g>`;return u?`<a href="${esc(u)}" target="_blank" rel="noopener">${inner}</a>`:inner};
 const mem=box=>{const m=memBox(box);return `<g><rect x="${m.X+.5}" y="${m.Y+.5}" width="${m.W}" height="${m.two?40+m.max*36:150}" fill="var(--paper)" stroke="var(--ink)"/><g id="dmem-${box}"></g></g>`};
 const nets=NETS.map(([l,w,nw])=>{const [x,y,ww,h]=nar?nw:w;return `<rect class="net" x="${x+.5}" y="${y+.5}" width="${ww}" height="${h}"/><text class="netl halo" x="${x+12}" y="${y+13}">${l}</text>`}).join('');
 const out=(X,Y,W,lines,step)=>`<rect x="${X+.5}" y="${Y+.5}" width="${W}" height="${54+(lines.length-1)*step+16}" fill="var(--paper)" stroke="var(--ink)"/>
  <text class="mh" x="${X+16}" y="${Y+23}">Leaving home</text><line class="rule" x1="${X}" y1="${Y+34.5}" x2="${X+W}" y2="${Y+34.5}"/>
  ${lines.map((l,i)=>`<text class="meng" x="${X+16}" y="${Y+54+i*step}">${esc(l)}</text>`).join('')}`;
 const edges=E.filter(e=>nar?e[2]:1).sort((a,b)=>/over/.test(a[3])-/over/.test(b[3]))
  .map(([id,w,nw,k])=>(/over/.test(k)?`<path class="eu" d="${nar?nw:w}"/>`:'')+`<path class="e ${k}" id="e-${id}" d="${nar?nw:w}"/>`).join('');
 const defs=`<defs><marker id="arw" viewBox="0 0 8 8" refX="7.5" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--ink)"/></marker>
  <marker id="arwm" viewBox="0 0 8 8" refX="7.5" refY="4" markerWidth="6" markerHeight="6" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--mute)"/></marker>
  <!-- a busy line's head: the same size whatever the line's width (userSpaceOnUse), and its tip 2.5 past the line's end, so the 2.5-wide line ends inside it -->
  <marker id="arwo" viewBox="0 0 8 8" refX="5.5" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--ink)"/></marker>
  <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="var(--paper)"/><line x1="0" y1="0" x2="0" y2="6" stroke="var(--hair)" stroke-width="2"/></pattern></defs>`;
 const legend=[['<path class="e req" d="M0 4H34"/>','request'],['<path class="e scrape" d="M0 4H34"/>','metrics scrape'],['<path class="e on" d="M0 4H34" style="animation:none"/>','traffic now'],
  ['<rect class="net" x="0.5" y="-3.5" width="34" height="14"/>','docker network'],
  ['<rect x="0.5" y="-3.5" width="34" height="14" fill="url(#hatch)" stroke="var(--mute)"/>','switched off'],['<rect x="0.5" y="-3.5" width="34" height="14" fill="none" stroke="var(--ink)" stroke-dasharray="3 3"/>','outside the boxes'],
  ['<rect x="0.5" y="-3.5" width="34" height="14" fill="none" stroke="var(--red)" stroke-width="2"/>','down']];
 const link=(x1,x2,y,lx,lw)=>`<line class="wire" x1="${x1}" y1="${y}" x2="${x2}" y2="${y}"/><line class="wire" x1="${x1}" y1="${y+4}" x2="${x2}" y2="${y+4}"/>
  <rect x="${lx-lw/2}" y="${y-7}" width="${lw}" height="18" fill="var(--paper)"/><text class="wirel" x="${lx}" y="${y+6}" text-anchor="middle">10 GbE direct link · 10.77.0.0/30 · jumbo frames</text>`;
 const aria='How Binary Star connects: clients, each box and its Docker networks, the VPN tunnels, the private exit and the link between the boxes';
 if(nar){
  const nlane=(n,y,h)=>`<rect class="lane" x="0.5" y="${y+.5}" width="399" height="${h}"/><rect class="lanetab ${n}" x="0" y="${y}" width="5" height="${h+1}"/><text class="ln halo" x="18" y="${y+28}">${n}</text>`;
  $('diagram').innerHTML=`<svg class="dg" viewBox="0 0 400 ${NC+958}" role="img" aria-label="${aria}">${defs}
  <line class="wire" x1="0" y1="78.5" x2="400" y2="78.5"/><rect x="62" y="71" width="276" height="16" fill="var(--paper)"/><text class="lr" x="200" y="82" text-anchor="middle">home network · tailscale · firewall</text>
  ${nlane('pollux',NP,1644)}${nlane('castor',NC,718)}${link(0,400,NP+1658,200,356)}${nets}
  <text class="netl" x="22" y="${NP+150}">open webui reaches</text><text class="netl" x="22" y="${NP+164}">each of these by name</text>
  <text class="netl" x="22" y="${NP+178}">↓</text>
  ${out(22,NP+752,356,OUT[1],15)}
  ${edges}${N.map(node).join('')}${mem('pollux')}${mem('castor')}
  <g class="lg" transform="translate(22 ${NC+862})">${legend.map(([g,s],i)=>`<g transform="translate(${i<4?0:186} ${(i%4)*25})">${g}<text x="44" y="8">${s}</text></g>`).join('')}</g>
  </svg>`;return}
 const lane=(n,y,h)=>`<rect class="lane" x="218.5" y="${y+.5}" width="965" height="${h}"/><rect class="lanetab ${n}" x="218" y="${y}" width="5" height="${h+1}"/>`;
 const label=(n,y)=>`<text class="ln halo" x="236" y="${y+28}">${n}</text><text class="lr halo" x="${n==='pollux'?314:322}" y="${y+27}">${ROLE[n]}</text>`;
 $('diagram').innerHTML=`<svg class="dg" viewBox="0 0 1200 1172" preserveAspectRatio="xMinYMin meet" role="img" aria-label="${aria}">${defs}
 <line class="wire" x1="196.5" y1="${LP}" x2="196.5" y2="${LC+348}"/>
 <text transform="translate(190 ${LP+476}) rotate(-90)" text-anchor="middle" class="lr">home network · tailscale · firewall</text>
 ${lane('pollux',LP,698)}${lane('castor',LC,348)}${link(218,1184,LP+711,875,370)}${nets}
 <text class="netl halo" x="890" y="${LP+55}" text-anchor="end">each tool runs in a network of its own</text>
 ${GLX.map((x,i)=>`<text class="netl" x="${x+4}" y="${LP+37}">${i+1}</text>`).join('')}<text class="netl" x="${PXX+4}" y="${LP+37}">p</text>
 <text class="netl halo" x="460" y="${LP+411}">pictures · music · video skip litellm</text>
 ${out(920,LP+254,250,OUT[0],15)}
 ${edges}${label('pollux',LP)}${label('castor',LC)}${N.map(node).join('')}${mem('pollux')}${mem('castor')}
 <g class="lg" transform="translate(862 ${LC+262})">${legend.map(([g,s],i)=>`<g transform="translate(${i<4?0:150} ${(i%4)*19})">${g}<text x="44" y="8">${s}</text></g>`).join('')}</g>
 </svg>`}
function busy(n){const p=PB(n);return (p.inflight||0)>0||(p.gen_tps||0)>.5}
// What crosses each line now, in bytes a second (1: moving, amount unknown). Two live sources from
// each box's hub: traffic, the bytes through each container's network over the last ~6 s (less than
// QUIET is background: health checks, the hubs' polls, a tunnel's keepalives), and inflight, the
// requests llama-swap is passing to a model, from its event stream. A tool shares its tunnel's
// network, so a tunnel's bytes are its tool's. Open WebUI and apps both reach LiteLLM; while both
// are busy at once, apps light only when LiteLLM moves clearly more than Open WebUI does. Cluster
// mode bypasses llama-swap, so its line follows Prometheus. A hub too old to send these falls back
// to Prometheus' requests and tokens for the model lines.
const QUIET={'vpn-search':8e3,'vpn-read':8e3,'vpn-code':8e3,'tunnel-1':8e3,'tunnel-2':8e3,'tunnel-3':8e3,'tunnel-4':8e3,'tunnel-private':8e3,resolver:200},HAL=['Halogen','Gufo','ComfyUI'];   // the engines halogen-ctl starts
// Requests that skip LiteLLM: Open WebUI's pictures (/v1/images/...), its music and the videos
// container's jobs (/upstream/<model>/...), all to pollux's llama-swap.
const DIRECT=/\/v1\/images\/|^\/upstream\//;
const TR=(box,c)=>{const v=((B(box).traffic||{})[c])||0;return v>(QUIET[c]??3e3)?v:0};
const LIVE=n=>B(n).inflight;
// Writing speed now, from the box's live token counts (hub.py, collect_live: each busy model's slots,
// read every second). Prometheus' average, a minute long and late, only where there is no count:
// cluster mode, which bypasses llama-swap, a request whose model has no slots yet (or never: images
// and video), or a hub too old to send one.
const OPEN=n=>LIVE(n)?LIVE(n).filter(q=>!q.done):null;
function nowTps(n){const b=B(n),lv=b.live,o=OPEN(n);
 if(!lv||!o||(n==='castor'&&b.cluster))return PB(n).gen_tps||0;
 if(!o.length)return 0;
 const ms=Object.values(lv).filter(m=>m.tps!=null);
 return ms.length?ms.reduce((a,m)=>a+m.tps,0):o.some(q=>!lv[q.model])?PB(n).gen_tps||0:0}
const liveOf=(n,id)=>(B(n).live||{})[id];
// Tokens written so far by the replies being written now: one model's, or a box's (null: no live count).
const fmtN=v=>v>=1e5?Math.round(v/1e3)+'k':Math.round(v).toLocaleString('en-US');   // 99,999 at most: fits the row
const writtenBox=n=>{const lv=B(n).live;return lv?Object.values(lv).reduce((a,m)=>a+(m.written||0),0):null};
// A prompt being read: tokens read so far and how fast, over the slots reading one (the engines do not
// say how long the prompt is, so no share of it).
const readBox=n=>{const ms=Object.values(B(n).live||{}).filter(m=>m.reading);
 return ms.length?{read:ms.reduce((a,m)=>a+(m.read||0),0),tps:ms.some(m=>m.read_tps!=null)?ms.reduce((a,m)=>a+(m.read_tps||0),0):null}:null};
const writing=n=>{const l=LIVE(n),b=B(n);return l?l.some(q=>(b.loaded||[]).includes(q.model)):busy(n)};
function flows(){const f={},cl=!!B('castor').cluster,o=TR('pollux','open-webui'),mx=a=>Math.max(0,...a);
 const viaGw=n=>{const l=LIVE(n);return l?l.filter(q=>!DIRECT.test(q.path||'')):null};
 const srv=n=>{const l=viaGw(n);return (l?l.length:busy(n))?Math.max(((B(n).traffic||{}).llm)||0,1):0};
 f.pollux=srv('pollux');f.castor=cl?0:srv('castor');f.cluster=cl&&busy('castor')?1:0;f.models=mx([f.pollux,f.castor,f.cluster]);
 f.direct=(LIVE('pollux')||[]).some(q=>DIRECT.test(q.path||''))?Math.max(o,TR('pollux','videos'),1):0;
 // LiteLLM's own bytes, less its Postgres writes (usage logs, after each request), which have their own
 // line; a model's open request is open through LiteLLM too, even while it moves no bytes (a long prompt)
 const raw=c=>((B('pollux').traffic||{})[c])||0,lb=raw('litellm')-raw('litellm-db'),l=(lb>3e3?lb:0)||(f.models?1:0);
 f.assistant=TR('pollux','assistant');f.approvals=TR('pollux','approvals');const inner=mx([o,f.assistant,f.approvals]);
 f.owui=o;f['owui-llm']=o&&l?Math.min(o,l):0;f.apps=l&&(!inner||l>3*inner)?l:0;f.db=TR('pollux','litellm-db');
 f['asst-llm']=f.assistant&&l?Math.min(f.assistant,l):0;f['owui-asst']=f.assistant&&o?Math.min(f.assistant,o):0;
 f.tools2=mx([f['owui-asst'],f.approvals,f.direct]);for(let i=1;i<=4;i++)f['tunnel-'+i]=TR('pollux','tunnel-'+i);f['tunnel-private']=TR('pollux','tunnel-private');
 for(const k of TUN.concat(HELP))f[k]=TR('pollux',k);f.kokoro=Math.max(f.kokoro,TR('pollux','stt'));f.tools=mx(TUN.concat(HELP).map(k=>f[k]));
 for(const n of BOXES){const b=B(n),hal=m=>HAL.includes((b.engines||{})[m]);
  f[n+':start']=(b.starting||[]).some(hal)?1:0;f[n+':eng']=(LIVE(n)||[]).some(q=>hal(q.model))?f[n]||1:0}
 return f}
function drawDiagram(){
 const v=B('pollux').vpn,nar=NAR();
 for(const n of N){const el=$('n-'+n.id),s=nodeState(n);if(el&&el.getAttribute('data-st')!==s)el.setAttribute('data-st',s);
  if(n.tunnel){const t=v&&v.tunnels.find(t=>t.name===n.id),city=t&&t.ip?t.city||'connected':'';
   setText('s-'+n.id,!v?'no vpn set up':v.want==='off'?(nar?'off':`${n.tunnel} · off: home line`):city?(nar?city:`${n.tunnel} · ${city}`):(nar?'down':`${n.tunnel} · down: tool offline`));
   for(const k of n.tools){const g=$('tool-'+k),st=isUp(n.box)&&ctUp(n.box,k)?'up':'down';if(g&&g.getAttribute('data-st')!==st)g.setAttribute('data-st',st);
    setVer('ver-tool-'+k,VER(((PB(n.box).ct||{})[k]||{}).version))}}
  if(n.ct||n.swap||n.engine||n.id==='cluster')setVer('ver-'+n.id,verOf(n));
  if(n.engine){const e=ENG(n.box);fitText('lv-'+n.id,e[0]||'none running',e.length>1?` +${e.length-1}`:'',pos(n).w-28)}
  if(!n.ct)continue;const c=MEM(n.box).c,have=n.ct.filter(k=>c[k]!=null),u=nodeUrl(n);
  setText('ram-'+n.id,have.length?mib(have.reduce((a,k)=>a+c[k],0)):'');
  setText('tt-'+n.id,n.t+(u?' · '+u:'')+(have.length?'\nRAM: '+have.sort((a,b)=>c[b]-c[a]).map(k=>k+' '+mib(c[k])).join(', '):''))}
 const fl=flows();
 // the Tunnels box: the VPN's state, then what each Gluetun tunnel carries (host/vpn.py's pool:
 // a tool's tunnel, the spare, or one still finishing a tool's open connections after a move)
 {const on=!!(v&&v.want!=='off'),spare=(v&&v.spare)||[];
  setText('s-tunnels',!v?'no vpn: NORDVPN_PRIVATE_KEY not set':!on?'vpn off: tools use the home line':`vpn on · ${v.up} of ${v.tunnels.length} tools connected`);
  for(let i=1;i<=4;i++){const k='tunnel-'+i,t=on&&v.tunnels.find(t=>t.via===k),sp=on&&spare.find(t=>t.name===k),g=$('tun-'+i);
   const st=!on?'off':ctUp('pollux',k)?'up':'down',use=!on?'off':t?t.tool:sp?(sp.use==='draining'?'finishing a move':'spare'):st==='up'?'idle':'down';
   if(g&&g.getAttribute('data-st')!==st)g.setAttribute('data-st',st);fitText('tus-'+i,use,'',pos(N.find(n=>n.gl)).w-108);
   const el=$('e-tun-out'+(i-1));if(el)el.classList.toggle('dim',!on||!t)}
  for(let i=0;i<3;i++){const el=$('e-vpn-out'+i);if(el)el.classList.toggle('dim',!on)}
  // the private exit's row: whether it is set up and up, and how many sites it carries
  const px=v&&v.private,pup=!!(on&&px&&px.status==='running'&&px.ip),g=$('tun-p'),k=px?px.sites.length:0;
  const st=!on||!px?'off':pup?'up':'down';if(g&&g.getAttribute('data-st')!==st)g.setAttribute('data-st',st);
  fitText('tus-p',!px?'not set up':!on?'off':pup?`${k} site${k===1?'':'s'} · ${px.city||'connected'}`:`down · ${k} site${k===1?'':'s'} unreachable`,'',pos(N.find(n=>n.gl)).w-108);
  const el=$('e-tun-outp');if(el)el.classList.toggle('dim',!pup);
  setText('s-privexit',px?(nar?'your server → web':'your own wireguard server'):(nar?'not set up':'not set up · make private-exit'))}
 // the assistant without Gmail still pushes and reminds; say so on its box
 {const gm=B('pollux').gmail;setText('s-assistant',gm&&!gm.accounts?'no gmail · push':'mail · push')}
 // the more bytes, the faster the dashes run
 for(const [id,,,,by] of E){const el=$('e-'+id),v=by?fl[by]||0:0;if(!el)continue;el.classList.toggle('on',v>0);
  const d=v>=2e5?'.35s':v>=2e4?'.55s':'.9s';if(v>0&&el.style.animationDuration!==d)el.style.animationDuration=d}
 for(const box of BOXES){const b=B(box),p=PB(box),sw=pos(N.find(n=>n.swap===box)),x=sw.x+14,y=sw.y;
  const st=b.down?['bad','No answer']:!b.llm?(b.cluster?['idle','Lent to cluster']:['bad','Down']):writing(box)?(Object.values(b.live||{}).some(m=>m.reading&&!m.written)&&!Object.values(b.live||{}).some(m=>m.written)?['gen','Reading']:['gen','Writing']):(b.starting||[]).length?['ld','Loading']:['idle','Idle'];
  const engines=[...new Set((b.loaded||[]).concat(b.starting||[]).map(m=>(b.engines||{})[m]).filter(Boolean))];
  put('dsw-'+box,`<line class="hair" x1="${sw.x}" y1="${y+54}" x2="${sw.x+sw.w}" y2="${y+54}"/>
   <text class="d1 ${st[0]}" x="${x}" y="${y+78}">${st[1]}</text>
   <text class="d2" x="${x}" y="${y+100}">${st[1]==='Reading'&&readBox(box)?(r=>`${fmtN(r.read)} read`+(r.tps!=null?` · ${tps(r.tps)}/s`:''))(readBox(box)):tps(nowTps(box))+' tok/s out'}</text>
   <text class="d2" x="${x}" y="${y+118}">${LIVE(box)?LIVE(box).filter(q=>!q.done).length:p.inflight||0} running · ${p.queued||0} queued</text>
   <text class="d2" id="dse-${box}" x="${x}" y="${y+138}" style="fill:var(--mute)">${esc(engines.join(' · ')||'no engine running')}</text>`);
  // as many engines as fit inside the box, then how many more
  const el=$('dse-'+box);if(el)for(let k=engines.length-1;k>0&&el.getComputedTextLength()>sw.w-28;k--)el.textContent=engines.slice(0,k).join(' · ')+` +${engines.length-k}`;
  const g=gpu(box);
  let rows=(b.loaded||[]).map(id=>({id,on:1})).concat((b.starting||[]).filter(id=>!(b.loaded||[]).includes(id)).map(id=>({id,ld:1})));
  const ceng=(b.cluster_mode||{}).model==='deepseek'&&(b.cluster_mode||{}).state!=='off'?'strix pair':'llama.cpp RPC';
  if(box==='castor'&&b.cluster)rows.unshift({id:'cluster',on:1,eng:ceng});
  const mem=MEM(box);
  for(const id of Object.keys(mem.g))if(!rows.some(r=>r.id===id))rows.push({id,on:1,eng:id==='cluster'?ceng:''});
  for(const [pn,v] of Object.entries(mem.o))rows.push({id:pn,on:1,eng:'not a model',gb:v,other:1});
  const {X,Y,W,max,two}=memBox(box),R=X+W-16,more=rows.length>max?rows.length-(max-1):0,shown=more?rows.slice(0,max-1):rows,rh=two?36:22;
  let h=`<text class="mh" x="${X+16}" y="${Y+23}">In memory</text><text class="mhr" x="${R}" y="${Y+23}" text-anchor="end">${g.used!=null?gib(g.used)+' / '+gib(g.total):''}</text>
   <line class="rule" x1="${X}" y1="${Y+34.5}" x2="${X+W}" y2="${Y+34.5}"/>`;
  if(b.down)h+=two?`<text class="meng" x="${X+16}" y="${Y+60}">${esc(box)} is not answering:</text><text class="meng" x="${X+16}" y="${Y+78}">${esc((b.error||'').slice(0,48))}</text>`
   :`<text class="meng" x="${X+16}" y="${Y+60}">${esc(box)} is not answering: ${esc((b.error||'').slice(0,70))}</text>`;
  else if(!rows.length)h+=two?`<text class="meng" x="${X+16}" y="${Y+60}">Nothing loaded. The first request for a model</text><text class="meng" x="${X+16}" y="${Y+78}">loads it (5–60 s).</text>`
   :`<text class="meng" x="${X+16}" y="${Y+60}">Nothing loaded. The first request for a model loads it (5–60 s).</text>`;
  shown.forEach((r,i)=>{const yy=Y+58+i*rh,spd=p.speed&&p.speed[r.id],kv=p.kv&&p.kv[r.id],wr=(p.busy&&p.busy[r.id])||(LIVE(box)||[]).some(q=>q.model===r.id),
    gm=r.gb??mem.g[r.id],eng=r.eng||(b.engines||{})[r.id]||'',lv=liveOf(box,r.id),rd=lv&&lv.reading&&!lv.written,sp=r.ld?'loading…':lv&&lv.tps!=null&&lv.written?tps(lv.tps)+' tok/s':rd?(lv.read_tps!=null&&lv.read?tps(lv.read_tps)+' tok/s in':'reading…'):spd?tps(spd)+' tok/s':'',gt=gm!=null?gib(gm):'',wt=lv&&lv.written?fmtN(lv.written)+' tokens':rd&&lv.read?fmtN(lv.read)+' read':'',ch=rd&&lv.cached?fmtN(lv.cached)+' cached':'';
   h+=`<g><title>${esc([r.id,eng,gm!=null?gib(gm)+' of GPU memory':'',rd?`reading its prompt: ${fmtN(lv.read||0)} tokens read`+(lv.cached?`, ${fmtN(lv.cached)} from the prompt cache`:''):wr?'writing'+(lv&&lv.written?`: ${lv.written} tokens so far`:''):'',kv?`KV cache ${Math.round(kv*100)}% full`:''].filter(Boolean).join(' · '))}</title>
   <rect class="mk ${box}" x="${X+16}" y="${yy-8}" width="7" height="7" ${r.ld?'opacity=".35"':''}${r.other?' style="fill:var(--faint)"':''}/><text class="mid${r.other?' oth':''}" x="${X+32}" y="${yy}">${esc(r.id)}</text>`+
   (two?`<text class="mspd${wr?' wr':''}" x="${R}" y="${yy}" text-anchor="end">${sp}</text>
   <text class="meng" x="${X+32}" y="${yy+16}">${esc(eng)}${wt?` · <tspan class="mwt">${wt}</tspan>`:''}${ch?` · ${ch}`:''}</text><text class="mgb" x="${R}" y="${yy+16}" text-anchor="end">${gt}</text></g>`
   :`<text class="meng${wt?' mwt':''}" x="${X+244}" y="${yy}">${wt||esc(eng)}</text>
   <text class="mgb" x="${X+392}" y="${yy}" text-anchor="end">${gt}</text>
   <text class="mspd${wr?' wr':''}" x="${R}" y="${yy}" text-anchor="end">${sp}</text></g>`)+
   (i<shown.length-1?`<line class="hair" x1="${X+16}" y1="${yy+rh-14}" x2="${R}" y2="${yy+rh-14}"/>`:'')});
  if(more){const rest=rows.slice(max-1).map(r=>r.id).join(', ');h+=`<text class="meng" x="${X+32}" y="${Y+58+(max-1)*rh}">+ ${more} more: ${esc(two&&rest.length>40?rest.slice(0,39)+'…':rest)}</text>`}
  put('dmem-'+box,h)}}

// ---- Boxes ---------------------------------------------------------------------------------
// Network: each connected port, router cable first. Its link speed, then traffic now, both in bits
// per second (the units link speeds come in). The arrow marks the port internet traffic leaves by.
const NETR={router:['Router',0],link:['Link',1],cable:['Cable',2],wifi:['Wi-Fi',3]};
const bits=v=>v==null?'—':v>=1e9?+(v/1e9).toFixed(v>=1e10?0:1)+'G':v>=1e6?+(v/1e6).toFixed(v>=1e8?0:1)+'M':v>=1e3?Math.round(v/1e3)+'k':Math.round(v)+'';
function net(n){const ps=Object.entries(PB(n).net||{}).filter(([,d])=>NETR[d.role]).sort((a,b)=>NETR[a[1].role][1]-NETR[b[1].role][1]);
 if(!ps.length)return `<div class="one m mute">${isUp(n)?'not measured yet':'—'}</div><div class="x"></div>`;
 return `<div class="nps">${ps.map(([dev,d])=>{const w=d.role==='wifi',sp=w?d.wrx:d.speed,
  t=[dev,NETR[d.role][0],sp?'link '+bits(sp)+'b/s'+(w&&d.wtx?' down, '+bits(d.wtx)+'b/s up':''):'',w&&d.dbm!=null?d.dbm+' dBm':'',
     'in '+bits(d.rx)+'b/s','out '+bits(d.tx)+'b/s',d.inet?'internet traffic leaves here':''].filter(Boolean).join(' · ');
  return `<div class="np${w&&!d.inet?' aux':''}" title="${esc(t)}"><span class="h cap mute">${NETR[d.role][0]}${d.inet?' ↗':''} <span class="sp">${sp?bits(sp)+'b/s':'no link'}</span></span><span class="m">↓${bits(d.rx)} ↑${bits(d.tx)}</span></div>`}).join('')}</div>
  <div class="x">${spark([[n,SER('net')[n]]],120,28)}</div>`}
// Each container's RAM (host/memory.py), largest first; the whole list is in the tooltip.
function svc(n){const c=MEM(n).c,ks=Object.keys(c).sort((a,b)=>c[b]-c[a]),all=ks.map(k=>`${k} ${mib(c[k])}`).join(' · '),two=ks.map(k=>`${esc(k)}&nbsp;${mib(c[k]).replace(' ','&nbsp;')}`).join(' · ');
 if(!ks.length)return `<div class="one m mute">${isUp(n)?'not measured yet · make memory':'—'}</div><div class="x"></div>`;
 return `<div class="two m" title="${esc(all)}">${two}</div><div class="x cap mute">${gib(ks.reduce((a,k)=>a+c[k],0))} in all</div>`}
// NordVPN for the chat page's tools (search, page reading, code), on the box that has it. A click
// writes the switch (POST /api/vpn); host/vpn.py restarts the tools and Open WebUI's resolver, 10-30 s, so the
// row says Switching until the tunnel matches the switch, and for at least 15 s: switching off is done in a
// second, and a Turn on button in the same spot at once would catch a second click and switch straight back.
let VPNP=null;
const SVC={};   // box -> its Services row shows every container (a click toggles it)   // {want, t}: a click not yet carried out
function vpnRow(n){const b=B(n),v=b.vpn,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!v)return none(n==='pollux'?'not set up · NORDVPN_PRIVATE_KEY in .env':'none · the chat tools run on pollux');
 const done=v.want==='on'?v.up===v.tunnels.length:!v.any;
 if(VPNP&&(VPNP.want===v.want&&done&&Date.now()-VPNP.t>15000||Date.now()-VPNP.t>180000))VPNP=null;
 const busy=VPNP||!done,ago=s=>{const m=Math.max(0,Math.round((Date.now()/1000-s)/60));return m<60?m+' min':Math.floor(m/60)+' h '+m%60+' min'};
 const cities=v.tunnels.map(t=>t.ip?esc(t.city||'connected'):'<span class="red">down</span>').join(' · ');
 const tip=v.tunnels.map(t=>`${t.tool}: ${t.ip?`${t.city||''}, ${t.country||''} · ${t.ip}${t.via?' · '+t.via:''}${t.since?' · since '+ago(t.since)+' ago':''}`:'not connected'}`)
  .concat((v.spare||[]).map(s=>`${s.use==='draining'?'spare, finishing its last connections':'spare'}: ${s.name}${s.city?' · '+s.city:''}`))
  .concat(v.moves.length?['','last moves:'].concat(v.moves.slice().reverse().map(m=>`${new Date(m.t*1000).toTimeString().slice(0,5)} ${m.tunnel.replace('vpn-','')}: ${m.from} → ${m.to}`)):[]).join('\n');
 const txt=v.want==='off'?(busy?'switching off':`<span class="ink">off</span><span class="mute"> · tools use the home connection</span>`)
  :done?`<span class="ink">on</span><span class="mute"> · ${cities}</span>`:busy&&VPNP?'switching on':`<span class="red">on · ${v.up} of ${v.tunnels.length} up</span><span class="mute"> · ${cities}</span>`;
 const btn=VPNP?'<button class="act" disabled>Switching</button>'
  :`<button class="act" data-vpn="${v.want==='off'?'on':'off'}" title="Restarts the chat page's tools (10-30 s); the chat page stays up">${v.want==='off'?'Turn on':'Turn off'}</button>`;
 return `<div class="one m mute" title="${esc(tip)}">${txt}</div><div class="x b">${btn}</div>`}
// The private exit (gateway/compose.private.yaml): the owner's own WireGuard server, for the sites on its
// list; everything else keeps NordVPN. Sites opens the list in a dialog over the page: the cards are
// redrawn every few seconds, which would wipe out a field being typed into, and a dialog moves nothing.
function pxRow(n){const b=B(n),v=b.vpn,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!v)return none(n==='pollux'?'needs the VPN · NORDVPN_PRIVATE_KEY':'none · the chat tools run on pollux');
 const p=v.private;if(!p)return none('not set up · make private-exit');
 const k=p.sites.length,ns=k+' site'+(k===1?'':'s'),up=p.status==='running'&&p.ip;
 const tip=(k?p.sites.map(x=>x.site+(x.by==='model'?' · added by the model':'')+(x.why?' · '+x.why:'')).join('\n'):'no sites yet')
  +'\n\nThese sites go out through your own server, everything else through NordVPN.'+(up?`\n${[p.city,p.country].filter(Boolean).join(', ')} · ${p.ip}`:'');
 const txt=v.want==='off'?`<span class="ink">off</span><span class="mute"> · the VPN is off · ${ns} waiting</span>`
  :up?`<span class="ink">on</span><span class="mute"> · ${esc(p.city||'connected')} · ${ns}</span>`
  :`<span class="red">down · ${ns} can't be reached</span>`;
 return `<div class="one m mute" title="${esc(tip)}">${txt}</div><div class="x b"><button class="act" data-px="1" title="See and change which sites use it">Sites</button></div>`}
function pxDraw(){const d=$('pxd');if(!d||!d.open)return;const v=B('pollux').vpn,p=v&&v.private;
 if(!p){put('pxl','');setText('pxs','No private exit: run make private-exit on pollux.');return}
 const up=p.status==='running'&&p.ip;
 setText('pxs',(v.want==='off'?'The VPN is off: every site uses the home connection until it is on. '
  :up?`Up · ${[p.city,p.country].filter(Boolean).join(', ')} · ${p.ip}. `:'Down: the listed sites can\'t be reached until it is back. ')
  +'These sites and their subdomains go out through your own server, from search, page reading and the models\' browser; everything else through NordVPN. The models add a site when it walls them off.');
 put('pxl',pxList(p.sites))}
const pxList=sites=>sites.length?sites.slice().reverse().map(x=>`<div class="pr"><div><div class="m ink w">${esc(x.site)}</div><div class="m mute w">${x.by==='model'?'added by the model':'added by you'}${x.t?' · '+new Date(x.t*1000).toLocaleDateString():''}${x.why?' · '+esc(x.why):''}</div></div><button class="act" type="button" data-pxr="${esc(x.site)}">Remove</button></div>`).join('')
 :'<div class="pr"><div class="m mute">No sites yet.</div></div>';
async function pxSet(action,site,el){setText('pxe','');if(el)el.disabled=true;
 try{const r=await fetch('/api/private-exit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,site})});if(signin(r))return;
  const o=await r.json();if(!r.ok){setText('pxe',o.error||'failed');if(el)el.disabled=false;return}
  if(action==='add')$('pxi').value=''}catch(e){setText('pxe','failed: '+e.message);if(el)el.disabled=false;return}
 await refresh()}
document.addEventListener('submit',ev=>{if(ev.target.id!=='pxa')return;ev.preventDefault();const s=$('pxi').value.trim();if(s)pxSet('add',s,null)});
document.addEventListener('click',ev=>{if(ev.target.id==='pxd')ev.target.close()});   // the backdrop
async function vpnSet(want,el){el.disabled=true;el.textContent='Switching';VPNP={want,t:Date.now()};
 try{const r=await fetch('/api/vpn',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want})});if(signin(r))return;
  if(!r.ok){VPNP=null;el.textContent=((await r.json()).error||'failed').slice(0,10)}}catch(e){VPNP=null;el.textContent='failed'}setTimeout(refresh,1500)}
// The assistant's Gmail (host/gmail.py, pollux): each account on the chat page connects its own in its
// Settings, Preferences (open-webui/webpush.py), so the hub only counts: how many accounts have, with drafts
// or read-only, how many Google refuses now (they Connect again there), and how many use the assistant.
function gmailRow(n){const b=B(n),g=b.gmail,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!g)return none(n==='pollux'?'not set up · make gmail-client':'none · the assistant runs on pollux');
 if(!g.client)return none('no Google client yet · make gmail-client');
 const tip='Each account connects its own Gmail on the chat page: Settings, Preferences, Gmail. Nobody else sees it.';
 const pl=(k,w)=>k+' '+w+(k===1?'':'s');
 const txt=!g.accounts?`<span class="ink">none connected</span><span class="mute"> · each account connects in the chat page's Settings</span>`
  :`<span class="ink">${pl(g.accounts,'account')}</span><span class="mute"> · ${g.drafts===g.accounts?'read · drafts':g.drafts?g.drafts+' with drafts':'read-only'}</span>`+
   (g.errors?`<span class="red"> · ${g.errors} refused</span>`:'');
 return `<div class="one m ell" title="${tip}">${txt}</div><div class="x b"><a class="act" href="/assistant" data-nav="assistant" title="Each account's Assistant: Gmail, phones, reminders, watcher, brief">Accounts</a></div>`}
// The chat page owner's reminders and follow-ups (gateway/assistant/public.py, pollux), set and cancelled by asking the
// Assistant in a chat: how many, and the next one; the rest in the tooltip. Other accounts' stay theirs.
function whenAt(t){const d=new Date(t*1000),n=new Date(),day=(new Date(d).setHours(0,0,0,0)-new Date(n).setHours(0,0,0,0))/864e5;
 const hm=d.toTimeString().slice(0,5);return (day===0?'today':day===1?'tomorrow':d.toLocaleDateString('en-US',{weekday:'short',month:'short',day:'numeric'}))+' '+hm}
function remindersRow(n){const b=B(n),r=b.reminders,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!r)return none(n==='pollux'?'none yet · ask the Assistant: "remind me at 3pm to …"':'none · the assistant runs on pollux');
 if(!r.length)return none('none set · ask the Assistant: "remind me at 3pm to …"');
 const line=x=>`${whenAt(x.at)}${x.repeat?' ('+x.repeat+')':''} · ${x.kind==='follow'?'follow-up: ':''}${x.text}`;
 return `<div class="one m ell" title="${esc(r.map(line).join('\n'))}"><span class="ink">${esc(line(r[0]))}</span></div>`+
  `<div class="x cap m mute">${r.length} set</div>`}
// What the chat page remembers for the assistant's accounts (Settings > Personalization > Memory), counted by
// the assistant (gateway/assistant/public.py, pollux): how many, how many are about the person, when one last
// changed. What they say stays on the chat page.
function memoryRow(n){const b=B(n),m=b.memory,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!m)return none(n==='pollux'?'none yet · tell the Assistant: "remember that …"':'none · the assistant runs on pollux');
 const tip='Across every account. Each sees, edits or deletes its own on the chat page: Settings, Personalization, Memory. The Assistant saves one only with that person\'s Allow.';
 if(!m.count)return `<div class="one m mute" title="${tip}">none saved · tell the Assistant: "remember that …"</div><div class="x"></div>`;
 return `<div class="one m ell" title="${tip}"><span class="ink">${m.count} saved</span><span class="mute"> · ${m.about_you} about you</span></div>`+
  `<div class="x cap m mute">${m.changed?ago(Date.now()/1000-m.changed)+' ago':''}</div>`}
// DeepSeek cluster mode, on both boxes (host/cluster.py). Turn on asks twice: the second click within 6 s
// sends it (POST /api/cluster), and the hub passes it on to the other box. Each box's half stops its
// models, then the two find each other on the link and load (~10 min). Each card shows its own half.
let CLP=null,CLC=0;   // CLP {want,t}: a click not yet carried out; CLC: when Turn on was clicked once
function clusterRow(n){const b=B(n),c=b.cluster_mode,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!c)return none('not set up · make cluster-switch');
 if(CLP&&(BOXES.every(m=>(B(m).cluster_mode||{}).switch===CLP.want)||Date.now()-CLP.t>60000))CLP=null;
 const mins=t=>Math.max(0,Math.round((Date.now()/1000-t)/60))+' min',head=n==='castor',ds=c.model==='deepseek';
 // pollux's half is "on" once castor's has connected, ~9 min before castor's is ready: until then it loads
 const hc=B('castor').cluster_mode||{},early=!head&&c.state==='on'&&ds&&hc.state==='starting';
 let txt,btn;
 if(early){txt=`starting DeepSeek · ${mins(hc.since)}<span class="mute"> · loading with castor</span>`;btn='off'}
 else if(c.state==='starting'){txt=head?`starting DeepSeek · ${mins(c.since)}<span class="mute"> · ready in about 10</span>`
   :b.cluster?`starting DeepSeek · ${mins(c.since)}<span class="mute"> · loading with castor</span>`:`starting DeepSeek<span class="mute"> · waiting for castor</span>`;btn='off'}
 else if(c.state==='stopping')txt='switching off';
 else if(b.cluster){txt=c.state==='on'&&ds?`<span class="ink">DeepSeek V4.1 Flash</span><span class="mute"> · ${head?'ready on :8081, since '+mins(c.since):'second half, for castor'}</span>`
   :`<span class="ink">on</span><span class="mute"> · started by hand (./cluster/)</span>`;btn='off'}
 else if(Date.now()-CLC<6000){txt='<span class="red">takes every model on both boxes offline</span>';btn='confirm'}
 else{txt=`<span class="ink">off</span><span class="mute"> · ${c.error?`<span class="red">last try: ${esc(c.error)}</span>`:'DeepSeek V4.1 Flash on both boxes'}</span>`;btn='on'}
 const tip=c.error?'Last try: '+c.error:'DeepSeek V4.1 Flash across both boxes: ~57 tok/s on code for one chat, the gateway\'s cluster model. Its models are offline meanwhile.';
 const bt=CLP||c.state==='stopping'||!btn?'<button class="act" disabled>Switching</button>'
  :btn==='on'?`<button class="act" data-cl="ask" title="Stops every model on both boxes for DeepSeek (about 10 min to load)">Turn on</button>`
  :btn==='confirm'?'<button class="act" data-cl="deepseek">Confirm</button>'
  :`<button class="act" data-cl="off" title="Both boxes go back to their models in a few seconds; each loads at its first chat">Turn off</button>`;
 return `<div class="one m mute ell" title="${esc(tip)}">${txt}</div><div class="x b">${bt}</div>`}
async function clusterSet(want,el){if(want==='ask'){CLC=Date.now();drawBoxes();return setTimeout(drawBoxes,6100)}
 CLC=0;el.disabled=true;el.textContent='Switching';CLP={want,t:Date.now()};
 try{const r=await fetch('/api/cluster',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want})});if(signin(r))return;
  if(!r.ok){CLP=null;el.textContent=((await r.json()).error||'failed').slice(0,10);setTimeout(drawBoxes,4000)}}catch(e){CLP=null;el.textContent='failed'}setTimeout(refresh,1500)}
function drawBoxes(){put('boxes',BOXES.map(n=>{const b=B(n),p=PB(n),g=gpu(n),down=!!b.down;
 const gp=pct(g.used,g.total),dp=b.disk_size?100*(1-b.disk_free/b.disk_size):0,mp=b.mem_total?100*(1-b.mem_avail/b.mem_total):0;
 const state=down?'<span class="cap red">■ not answering</span>':!b.llm&&!b.cluster?'<span class="cap red">■ model server down</span>':b.cluster?'<span class="cap ink">□ cluster mode</span>':'<span class="cap ink">■ up</span>';
 const dl=(b.downloads||[]),d0=dl[0],dlp=d0&&d0.total?100*d0.have/d0.total:0;
 const side=t=>`<div class="x cap mute">${t}</div>`;
 return `<section><div class="bxh"><div class="id">${mark(n,down?'down':'',26)}<h3>${n}</h3><span class="role cap ell">${ROLE[n]}</span></div>
  <div class="rt"><span class="cap mute">${uptime(n)!=null?'up '+upt(uptime(n)):''}</span>${state}</div></div>
  <div class="kv"><span class="k">GPU memory</span><div><div class="top m"><span>${gib(g.used)} / ${gib(g.total)}</span><span class="mute">${g.total?gib(g.total-g.used)+' free':''}</span></div>${meter(gp)}</div>
   <div class="x">${spark([[n,SER('gpu')[n]]],120,28,g.total)}</div></div>
  <div class="kv"><span class="k">GPU</span><div class="one m">${p.gpu_busy!=null?Math.round(p.gpu_busy)+'% busy':'—'} · ${p.gpu_temp!=null?Math.round(p.gpu_temp)+' °C':'—'} · ${p.gpu_watts!=null?p.gpu_watts.toFixed(0)+' W':'—'}<span class="mute"> · ${tps(p.gen_tps)} out · ${tps(p.prompt_tps)} in tok/s</span></div>
   <div class="x">${spark([[n,SER('watts')[n]]],120,28)}</div></div>
  <div class="kv"><span class="k">Memory</span><div><div class="top m"><span>${gib(b.mem_avail)} free / ${gib(b.mem_total)}</span><span class="mute">load ${b.load!=null?b.load.toFixed(2):'—'}</span></div>${meter(mp)}</div>${side('shared with gpu')}</div>
  <div class="kv svc${SVC[n]?' open':''}" data-svc="${n}" title="${SVC[n]?'Show less':'Show every container'}"><span class="k">Services <span class="faint">${SVC[n]?'−':'+'}</span></span>${svc(n)}</div>
  <div class="kv"><span class="k">Model drive</span><div><div class="top m"><span>${gb(b.disk_free)} free / ${gb(b.disk_size)}</span><span class="mute">${dp?dp.toFixed(0)+'% used':''}</span></div>${meter(dp)}</div>${side('/srv/models')}</div>
  <div class="kv"><span class="k">Downloads</span><div>${d0?`<div class="top m"><span class="ell">${esc(d0.model.split('/').pop())}${dl.length>1?` <span class="mute">+${dl.length-1}</span>`:''}</span><span class="mute">${dlp.toFixed(1)}% of ${gb(d0.total)}${d0.eta?' · '+ago(d0.eta)+' left':''}</span></div>${meter(dlp)}`:'<span class="mute">none</span>'}</div><div class="x"></div></div>
  <div class="kv"><span class="k">Network</span>${net(n)}</div>
  <div class="kv"><span class="k">VPN</span>${vpnRow(n)}</div>
  <div class="kv"><span class="k">Private exit</span>${pxRow(n)}</div>
  <div class="kv"><span class="k">Gmail</span>${gmailRow(n)}</div>
  <div class="kv"><span class="k">Reminders</span>${remindersRow(n)}</div>
  <div class="kv"><span class="k">Memory</span>${memoryRow(n)}</div>
  <div class="kv"><span class="k">Cluster</span>${clusterRow(n)}</div>
 </section>`}).join(''))}

// ---- Models --------------------------------------------------------------------------------
const CLUSTER={id:'cluster',ctx:65536,name:'Cluster: one huge model on both boxes',desc:'Answers only while cluster mode is on (the Cluster row of each box): DeepSeek V4.1 Flash, Qwen3.5 397B or MiniMax REAP 139B across both boxes.'};
// Same order as the chat menu (gateway/webui-models.py, ORDER): the usual first choice first.
const ORDER=['qwen4-35b-a3b','qwen4-35b-thinkingcap','qwen3.8-flash-next','nemochonk-nano-95b','gpt-oss-120b','qwen4-35b','qwen3.8-flash-next-uncensored','qwen4-35b-cyber','qwen4-35b-a3b-pollux','qwen4-35b-pollux','qwen4-35b-pi','qwen4-35b-pi-uncensored','qwen4-35b-pi-pollux','qwen4-35b-pi-uncensored-pollux','qwen3.8-flash-next-1m','minimax-m2.5','cluster','qwen-image-edit','qwen-rapid-sfw','qwen-rapid-nsfw','z-image-turbo','qwen-image-2.1','qwen-image-2.1-nsfw','ideogram-4.6','chroma-uncanny','minimax-h3','minimax-h3-nsfw','ltx-2.5','ace-music','qwen3-embedding-0.6b','qwen3-reranker-0.6b','qwen3.5-4b'];
const rank=id=>{const i=ORDER.indexOf(id);return i<0?ORDER.length:i};
// Load and Unload buttons for the image, video and music models (CONTROL in hub.py).
const CONTROL=['qwen-image-edit','qwen-rapid-sfw','qwen-rapid-nsfw','z-image-turbo','qwen-image-2.1','qwen-image-2.1-nsfw','ideogram-4.6','chroma-uncanny','minimax-h3','minimax-h3-nsfw','ltx-2.5','ace-music'];
const kind=id=>/embedding/.test(id)?'embed':/rerank/.test(id)?'rerank':/image|chroma|rapid|ideogram/.test(id)?'image':/minimax-h3|ltx/.test(id)?'video':'chat';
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
// The list shows one kind of model at a time (KINDS), chat first: the choice is kept in this browser.
const KINDS=[['chat','Chat'],['image','Images'],['video','Video'],['search','Search'],['all','All']];
const kindOf=id=>{const k=kind(id);return k==='embed'||k==='rerank'?'search':k};
let KIND='chat';try{KIND=localStorage.getItem('bstar-kind')||'chat'}catch(e){}
function drawModels(){const every=allModels(),bench=PM().bench||{};
 const n=k=>k==='all'?every.length:every.filter(m=>kindOf(m.id)===k).length;
 if(!KINDS.some(([k])=>k===KIND)||!n(KIND))KIND='all';
 const ms=KIND==='all'?every:every.filter(m=>kindOf(m.id)===KIND);
 if(!SEL||!ms.find(m=>m.id===SEL))SEL=(ms.find(m=>kind(m.id)==='chat')||ms[0]||{}).id;
 setText('mmeta',`${every.length} models · ${every.filter(m=>m.on).length} in memory · click one for how to call it, under it`);
 put('ktabs',KINDS.filter(([k])=>k==='all'||n(k)).map(([k,l])=>`<button role="tab" aria-selected="${k===KIND}" data-kind="${k}">${l}<i>${n(k)}</i></button>`).join(''));
 const head=`<div class="tr th cap"><span></span><span>Model</span><span>API id</span><span>Box</span><span class="r">Context</span><span class="r">tok/s</span><span>State</span><span></span></div>`;
 const rows=ms.map(m=>{const p=PB(m.box),lt=liveOf(m.box,m.id),live=lt&&lt.tps!=null&&lt.written?lt.tps:m.on&&p.speed&&p.speed[m.id],bn=bench[m.id]&&bench[m.id].generation,c=CONTROL.includes(m.id);
  const spd=live?`<span class="ink" title="${lt&&lt.tps!=null&&lt.written?'writing now':'last request'}">${tps(live)}</span>`:bn?`<span class="mute" title="make bench">${tps(bn)}</span>`:'<span class="faint">—</span>';
  const caps=[m.tools?'tools':'',m.vision?'sees images':''].filter(Boolean).join(' · ');
  const st=m.gone?'<span class="state bad">unreachable</span>':m.on?'<span class="state on">in memory</span>':m.ld?'<span class="state on">loading…</span>':m.id==='cluster'?'<span class="state">cluster only</span>':'<span class="state">on disk</span>';
  const btn=!c||m.gone?'':m.ld?'<button class="act" disabled>Loading</button>':`<button class="act" data-ctl="${m.on?'unload':'load'}" data-id="${esc(m.id)}">${m.on?'Unload':'Load'}</button>`;
  return `<div class="tr${m.id===SEL?' sel':''}" data-sel="${esc(m.id)}"><span class="sq ${m.gone?'':m.on?'on':m.ld?'ld':''}"></span>
   <div class="nm2"><b>${esc(m.name)}${caps?`<em>${caps}</em>`:''}</b><span title="${esc(m.desc)}">${esc(m.desc)}</span></div>
   <div class="idc"><code>${esc(m.id)}</code><button class="lnk" data-copy="${esc(m.id)}">Copy</button></div>
   <div class="boxc cap">${mark(m.box,m.on?'':'idle',13)}${m.box}</div>
   <div class="r m">${m.ctx?(m.ctx>=1048576?Math.round(m.ctx/1048576)+'M':Math.round(m.ctx/1024)+'k'):'<span class="faint">—</span>'}</div>
   <div class="r m">${spd}</div><div>${st}</div><div class="r">${btn}</div></div>`});
 // The rows are rebuilt only when the list itself changes; otherwise each row alone, when its own
 // markup does (its speed, every second while it writes). The how-to-call panel (CALL) sits under the
 // chosen row and is moved there, never rebuilt, so a selection in its code survives the live numbers.
 const box=$('models'),key=ms.map(m=>m.id).join('\n');
 if(box.dataset.key!==key){box.innerHTML=head+rows.join('');box.dataset.key=key;box.querySelectorAll(':scope>.tr[data-sel]').forEach((el,i)=>el._h=rows[i])}
 else box.querySelectorAll(':scope>.tr[data-sel]').forEach((el,i)=>{if(el._h===rows[i])return;
  const t=document.createElement('template');t.innerHTML=rows[i];const n=t.content.firstElementChild;n._h=rows[i];el.replaceWith(n)});
 const sel=box.querySelector(':scope>.tr.sel');if(sel&&sel.nextElementSibling!==CALL)sel.after(CALL);
 drawCall(ms)}
const CALL=$('call');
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
 put('callinfo',`<b>${esc(m.name||m.id)}</b><p>${m.box==='castor'&&m.id!=='cluster'?'Runs on castor; the gateway reaches it over the link.':'Runs on '+esc(m.box)+'.'} ${m.on?'In memory: answers at once.':'Not in memory: the first request loads it (5–60 s'+(m.box==='castor'?', and unloads what castor has loaded)':')')+'.'}</p>
  <p>Key: on pollux, <code>make key APP=name</code>. One per app, so its usage is logged apart.</p><p>No key, Tailscale only: <code>http://${esc(m.box)}:8080/v1</code></p>`);
 put('tabs',['curl','python','env'].map(t=>`<button class="${t===TAB?'on':''}" data-tab="${t}">${{curl:'curl',python:'Python',env:'Agent settings'}[t]}</button>`).join('')+`<span class="sp"></span><button class="cp" data-copycode="1">Copy</button>`);
 setText('code',code[TAB])}
async function ctl(action,id,el){el.disabled=true;el.textContent=action==='load'?'Loading':'Unloading';
 try{const r=await fetch('/api/model',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,model:id})});if(signin(r))return;
  if(!r.ok)el.textContent=((await r.json()).error||'failed').slice(0,10)}catch(e){el.textContent='failed'}setTimeout(refresh,1500)}

// ---- Containers ----------------------------------------------------------------------------
// Every container on both boxes: host/memory.py every 15 s (state, health, uptime, restarts, CPU,
// RAM), host/updates.py hourly (a newer image, a restart to use one) and weekly (vulnerabilities).
const CT=n=>{const p=PB(n);return p.mem_age!=null&&p.mem_age<120?p.ct||null:null};
// A container worth an Attention line: [severity, what]. A stop by hand exits 0, 137 or 143.
function ctBad(c){if(c.state==='restarting')return ['crit','is restarting'];if(c.state==='dead')return ['crit','is dead'];
 if(c.health==='unhealthy')return ['crit','is unhealthy'];
 if(c.restarts_1h>0)return ['warn',`restarted ${cnt(Math.round(c.restarts_1h),'time')} in the last hour`];
 if(c.state==='exited'&&![0,137,143].includes(c.exit))return ['warn',`exited with code ${c.exit}`];return null}
// The table keeps the tallest height it has had in this browser, per layout, so a container that
// comes and goes (Halogen's engine, cluster mode) never moves what is below it.
let CTH={};try{CTH=JSON.parse(localStorage.getItem('bstar-ctr-h3')||'{}')}catch(e){}
function drawContainers(){const groups=[];let all=0,run=0;
 for(const n of BOXES){const ct=CT(n),vu=PB(n).vuln||{};if(!ct)continue;
  const rows=Object.entries(ct).map(([k,c])=>({k,c,v:vu[c.image]||{}})).sort((a,b)=>a.c.project.localeCompare(b.c.project)||a.k.localeCompare(b.k));
  const r=rows.filter(x=>x.c.state==='running').length;all+=rows.length;run+=r;groups.push({n,rows,r})}
 setText('cmeta',all?`${cnt(all,'container')} · ${run} running · cpu in % of one core`:'');
 // an image reference: registry host (tooltip only), repository, then tag and the version it says it is
 const img=c=>{const ref=c.image.replace(/@sha256:[0-9a-f]+$/,''),m=ref.match(/^(?:([^/]+[.:][^/]*)\/)?([^:]+)(?::(.+))?$/)||[],tag=m[3]||'',
   ver=c.version&&!tag.includes(c.version)?c.version:'';return [m[2]||ref,[tag,ver].filter(Boolean).join(' · ')]};
 const head=`<div class="tr th cap"><span></span><span>Container</span><span>Image</span><span>State</span><span>Uptime</span><span class="r">Restarts</span><span class="r">CPU</span><span class="r">RAM</span><span>Updates</span></div>`,
  grp=({n,rows,r},more)=>`<div class="grp">${mark(n,'',15)}<b>${n}</b><span class="cap mute">${more?'continued':`${cnt(rows.length,'container')} · ${r} running`}</span></div>`,
  row=({k,c,v})=>{const on=c.state==='running',bad=ctBad(c),[repo,tag]=img(c);
   const fl=[];if(v.critical)fl.push(['crit',cnt(v.critical,'critical CVE')]);if(v.high)fl.push(['warn',cnt(v.high,'high CVE')]);
   if(c.newer)fl.push(['info','newer image']);if(c.stale)fl.push(['warn','restart to update']);fl.sort((a,b)=>'cwi'.indexOf(a[0][0])-'cwi'.indexOf(b[0][0]));
   const r1=c.restarts_1h>0,ttl=[k,c.image,c.version?'version '+c.version:'','compose project '+(c.project||'none'),'restart policy '+c.policy,c.health?'health check: '+c.health:'',...fl.map(f=>f[1])].filter(Boolean).join(' · ');
   return `<div class="tr" title="${esc(ttl)}"><span class="sq ${bad&&bad[0]==='crit'?'down':on?'on':''}"></span>
    <div><span class="l"><code>${esc(k)}</code><span class="l2 cap">${esc(c.project||'no compose project')}</span></span></div>
    <div class="m"><span class="l">${esc(repo)}<span class="l2">${esc(tag||(repo.startsWith('binarystar/')?'built here':'latest'))}</span></span></div>
    <div><span class="l state${c.health==='unhealthy'||!on&&bad?' bad':on?' on':''}">${on?esc(c.health||'running'):esc(c.state)+(c.state==='exited'?' '+c.exit:'')}</span></div>
    <div class="m mute">${on?(c.started?upt(ST.time-c.started):'—'):c.finished?ago(ST.time-c.finished)+' ago':'—'}</div>
    <div class="r m${r1?' red':''}${!r1&&!c.restarts?' z':''}"${r1?` title="${Math.round(c.restarts_1h)} in the last hour"`:''}>${c.restarts??'—'}</div>
    <div class="r m">${on&&c.cpu!=null?(c.cpu*100).toFixed(c.cpu<.1?1:0)+'%':'<span class="faint">—</span>'}</div>
    <div class="r m">${on&&c.ram!=null?mib(c.ram):'<span class="faint">—</span>'}</div>
    <div class="flags cap">${fl.length?`<span class="flag ${fl[0][0]}">${esc(fl[0][1])}</span>${fl.length>1?`<span class="mute">+${fl.length-1}</span>`:''}`:'<span class="mute">current</span>'}</div></div>`};
 // One list: each box's heading, then its containers. On a large screen it goes in two halves side by
 // side, each with the column heads; a box whose list goes on in the second half gets its heading again.
 const items=groups.flatMap(g=>[{g},...g.rows.map(x=>({g,x}))]);
 let html;
 if(!items.length)html=head+`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">No container readings: host/memory.py writes them every 15 s (make memory).</div></div>`;
 else if(WIDE.matches&&items.length>8){let cut=Math.ceil((items.length+1)/2);if(!items[cut-1].x)cut--;   // +1: the repeated heading
  const a=items.slice(0,cut),b=items.slice(cut),one=t=>t.x?row(t.x):grp(t.g);
  html=`<div class="half">${head}${a.map(one).join('')}</div><div class="half">${head}${b[0].x?grp(b[0].g,1):''}${b.map(one).join('')}</div>`}
 else html=head+items.map(t=>t.x?row(t.x):grp(t.g)).join('');
 put('ctrs',html);$('ctrs').classList.toggle('two',html.startsWith('<div class="half">'));
 // Keep the table's height while a box's readings are missing (host/memory.py late, a box down), so the
// page below doesn't jump; with both boxes in, the height is the real one, so a removed container
// leaves no gap. Kept per screen width: rows are taller on a narrow screen.
 const el=$('ctrs'),key=String(Math.round(innerWidth/40)),hs=[...el.children].map(c=>c.offsetHeight),
  h=el.classList.contains('two')?Math.max(0,...hs):hs.reduce((a,b)=>a+b,0);
 const full=groups.length===BOXES.length,keep=full?h:Math.max(h,CTH[key]||0);
 if(keep!==CTH[key]){CTH[key]=keep;try{localStorage.setItem('bstar-ctr-h3',JSON.stringify(CTH))}catch(e){}}
 el.style.minHeight=keep+'px'}

// ---- Endpoints -----------------------------------------------------------------------------
function drawEndpoints(){put('eps',`<div class="tr th cap"><span></span><span>Service</span><span>What</span><span>Box</span><span>Address</span><span>Reachable from</span><span>Login</span><span></span></div>`+
 EP.map(e=>{const u=epUrl(e),s=epState(e),shown=u.replace(/^https?:\/\//,'').replace(/\/$/,'');
 const name=(e[6]||{}).nolink||!u?`<b class="ink">${esc(e[0])}</b>`:`<a href="${esc(u)}" target="_blank" rel="noopener">${esc(e[0])}</a>`;
 return `<div class="tr"><span class="sq ${s==='up'?'on':s==='down'?'down':''}" title="${s}"></span><div class="ell">${name}${s==='off'?' <span class="cap mute">· off</span>':s==='down'?' <span class="cap red">· down</span>':''}</div>
  <div class="ell mute" title="${esc(e[1])}">${esc(e[1])}</div><div>${e[2]==='castor'||e[2]==='pollux'?`<span class="boxc cap">${mark(e[2],'',12)}${e[2]}</span>`:'<span class="faint">—</span>'}</div>
  <div class="ell m ink" title="${esc(u)}">${esc(shown||'not set')}</div><div class="cap mute">${epReach(e)}</div>
  <div><span class="auth ${e[5]}">${e[5]==='key'?'api key':e[5]}</span></div>
  <div class="r">${u?`<button class="lnk" data-copy="${esc(u)}">Copy</button>`:''}</div></div>`}).join(''))}

// ---- Upkeep and versions -------------------------------------------------------------------
// ---- Upgrades ------------------------------------------------------------------------------
// host/upgrades.py on each box: every upgrade waiting, how big a step it is, what its release notes
// say (quoted, and read by the helper model against how the lab uses it), and what it restarts. A
// version update from Renovate is merged on GitHub (Review), then deployed here (Deploy); a newer
// build of an image's tag is pulled here (Upgrade). Either rolls itself back if something that
// worked before stops working.
const UPP={};   // box+id -> when its button was pressed, until the box reports the run
const UPW={approving:'approving',looking:'starting',starting:'starting',pulling:'pulling',waiting:'waiting',writing:'writing',running:'make',restarting:'restarting',checking:'checking',rolling:'rolling back'};
const VSEV={breaking:'crit',check:'warn',safe:'ok'};
// An upgrade that needs nothing from you: Renovate brings it by itself (on its schedule, or once its
// checks finish), nothing in its notes breaks what the lab uses, and nothing is running for it. These
// fold into one row, opened on a click; the browser keeps the choice. So does one already approved,
// whose pull request Renovate is opening; Get now stays a click away on the folded ones.
const quiet=r=>(!r.it.action||r.it.action==='approve')&&['schedule','checks','approved'].includes(r.it.wait)
 &&r.it.verdict!=='breaking'&&!(r.run&&ST.time-(r.run.t||0)<3600)&&!UPP[r.key];
let UPALL=false;try{UPALL=localStorage.getItem('bstar-upg-all')==='1'}catch(e){}
let UPH={};try{UPH=JSON.parse(localStorage.getItem('bstar-upg-h')||'{}')}catch(e){}
function upRows(){const rows=[],byId={};
 for(const n of BOXES){const u=B(n).upgrades;if(!u)continue;
  for(const it of u.items||[]){const mine=(it.make||[]).length>0;
   if(it.kind==='pending'){let r=byId[it.id];if(!r){r=byId[it.id]={it,boxes:[],rs:{},key:it.id};rows.push(r)}
    if(mine){r.boxes.push(n);r.rs[n]=it.restarts}
    // One row for both boxes, at the furthest stage either reports (a box's list can be hours old);
    // at the same stage, the button goes to a box with the token.
    const far=w=>({pr:3,approved:2}[w]||0);
    if(far(it.wait)>far(r.it.wait)){r.it=it;r.box=it.action?n:undefined}
    else if(far(it.wait)===far(r.it.wait)&&it.action&&!r.box){r.it=it;r.box=n}
    const ru=u.run||{};if(ru.id===it.id&&(!r.run||(ru.t||0)>(r.run.t||0)))r.run=ru}
   else rows.push({it,boxes:[n],box:n,key:n+'|'+it.id,run:(u.run||{}).id===it.id?u.run:null,rs:{[n]:it.restarts}})}}
 const rank=r=>({deploy:0,rebuild:1}[r.it.kind]??(/\/pull\//.test(r.it.url||'')?2:3))*10-({breaking:2,check:1,safe:0}[r.it.verdict]||0);
 return rows.sort((a,b)=>rank(a)-rank(b)||(a.it.name||'').localeCompare(b.it.name||''))}
function upAct(r){const it=r.it,run=r.run||{},p=UPP[r.key];
 if(p&&(['starting','running'].includes(run.state)||Date.now()-p>20000))delete UPP[r.key];
 if(UPP[r.key]||['starting','running'].includes(run.state))return `<span class="cap hm" title="${esc(run.note||'starting')}">${UPW[(run.note||'').split(' ')[0]]||'working'}…</span>`;
 if(it.action)return `<button class="act" data-up="${esc(r.box)}" data-uid="${esc(it.id)}" title="${esc(it.kind==='deploy'
   ?'Write the merged files here, set the pin in .env, run make '+(it.make||[]).join(', make ')+' at a quiet moment; rolls back if anything stops working'
   :it.kind==='pending'?'Tick it on Renovate\'s dashboard and run Renovate now: its pull request opens in a few minutes. Then merge it on GitHub, and Deploy here. Nothing on the boxes changes yet.'
   :'Pull the newer build and restart '+(it.restarts||'')+' at a quiet moment; rolls back if anything stops working')}">${it.kind==='deploy'?'Deploy':it.kind==='pending'?(it.wait==='schedule'?'Get now':'Approve'):'Upgrade'}</button>`;
 if(it.blocked)return `<span class="cap bad" title="${esc(it.blocked.join('\n'))}">by hand</span>`;
 return it.url?`<a class="cap" href="${esc(it.url)}" target="_blank" rel="noopener" title="${esc(it.wait==='pr'?'Review and merge the pull request; then Deploy here':it.wait==='approved'?'Approved: Renovate is opening its pull request, and this row turns into Review within minutes':'Tick its box on the dashboard: Renovate opens the pull request at its next run (daily, about 5 am), or at once if you run its workflow on GitHub (Actions, Renovate, Run workflow)')}">${{pr:'Review',approval:'Approve',schedule:'Get now',checks:'Checking',approved:'Approved'}[it.wait]||'Open'} ↗</a>`:''}
function drawUpgrades(){const rows=upRows(),now=ST.time;
 const ts=BOXES.map(n=>(B(n).upgrades||{}).t).filter(Boolean),errs=BOXES.flatMap(n=>((B(n).upgrades||{}).errors||[]).map(e=>n+': '+e));
 setText('upmeta',ts.length?`${cnt(rows.length,'upgrade')} · listed ${ago(now-Math.min(...ts))} ago · rolls back by itself`+(errs.length?' · '+errs[0]:''):'');
 const head=`<div class="tr th cap"><span></span><span>Upgrade</span><span>Box</span><span>Version</span><span>Verdict</span><span>Restarts</span><span></span></div>`;
 let html;
 if(!ts.length)html=head+`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">No list yet: make upgrades, on each box.</div></div>`;
 else if(!rows.length)html=head+`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">Nothing waiting: every image, pin and engine is current.</div></div>`;
 else{const fold=rows.filter(quiet),names=fold.map(r=>r.it.name||r.it.dep),due=fold.map(r=>(/^due ([^;]+)/.exec(r.it.stage||'')||[])[1]).find(Boolean);
  const more=!fold.length?'':`<div class="tr more" data-upall="1" title="${esc(names.join('\n'))}"><span class="sq"></span>
   <div style="grid-column:2/6"><span class="l"><b class="ink">${UPALL?'Fold the '+cnt(fold.length,'upgrade')+' that need':cnt(fold.length,'more upgrade')+(fold.length>1?' need':' needs')} nothing from you</b></span>
   <span class="l l2">${UPALL?'shown above':esc(names.join(' · '))} · Renovate brings ${fold.length>1?'them':'it'} by itself${due?', due '+esc(due):''}</span></div>
   <div></div><div class="r"><button class="act" type="button">${UPALL?'Fold':'Show'}</button></div></div>`;
  html=head+(UPALL?rows:rows.filter(r=>!quiet(r))).map(r=>{const it=r.it,run=r.run||{},sev=VSEV[it.verdict]||'warn';
  const failed=run.state==='failed'&&now-run.t<86400,done=run.state==='done'&&now-run.t<3600;
  const tip=[it.title||it.dep,'',...(it.why||[]).map(w=>'· '+w),it.affects?'· helper model: '+it.affects:'',
   ...(it.hits||[]).length?['','from the notes:',...it.hits.map(h=>'  '+h)]:[],
   ...(it.also||[]).length?['','also brings:',...it.also.map(h=>'  '+h)]:[],...(it.left||[]).map(l=>'left alone: '+l),
   ...(it.blocked||[]),run.state?'':'',run.note&&(failed||done)?'last run: '+run.note:''].filter((x,i,a)=>x!==''||a[i-1]!=='').join('\n');
  const ver=it.jump==='restart'?'already here':it.frm||it.to?`${esc(it.frm||'?')} → ${esc(it.to||'?')}`:'new builds';
  const line2=failed?`<span class="bad">last run failed: ${esc(run.note||'')}</span>`:done?`done: ${esc(run.note||'')}`
   :esc(it.verdict!=='safe'&&(it.why||[])[0]||it.affects||(it.why||[])[0]||'nothing in the notes touches what the lab uses');
  const rv=Object.entries(r.rs||{}),same=rv.every(([,t])=>t===(rv[0]||[])[1]);
  const rs=!rv.length?'nothing on either box':same?rv[0][1]:rv.map(([n,t])=>n+': '+t).join(' · ');
  return `<div class="tr" title="${esc(tip)}"><span class="sq ${it.verdict==='breaking'||failed?'down':it.action?'on':''}"></span>
   <div><span class="l"><b class="ink">${esc(it.name||it.dep)}</b></span><span class="l l2 cap">${esc(it.stage||'')}</span></div>
   <div class="cap">${r.boxes.length?r.boxes.map(n=>`<span class="boxc">${mark(n,'',12)}${n}</span>`).join(' '):'<span class="mute">repo</span>'}</div>
   <div class="m"><span class="l">${ver}</span><span class="l l2">${esc(it.jump||'')}${it.notes_url?` · <a href="${esc(it.notes_url)}" target="_blank" rel="noopener">notes ↗</a>`:''}</span></div>
   <div><span class="l"><span class="flag ${sev} cap">${esc(it.verdict||'check')}</span></span><span class="l l2">${line2}</span></div>
   <div class="l2 two">${esc(rs)}</div>
   <div class="r">${upAct(r)}</div></div>`}).join('')+more}
 put('upgs',html);
 const el=$('upgs'),key=String(Math.round(innerWidth/40))+(UPALL?'a':''),h=[...el.children].reduce((a,c)=>a+c.offsetHeight,0),
  full=BOXES.every(n=>B(n).upgrades),keep=full?h:Math.max(h,UPH[key]||0);
 if(keep!==UPH[key]){UPH[key]=keep;try{localStorage.setItem('bstar-upg-h',JSON.stringify(UPH))}catch(e){}}
 el.style.minHeight=keep+'px'}
async function upGo(box,id,el){el.disabled=true;el.textContent='Starting';const key=box+'|'+id;UPP[key]=Date.now();
 try{const r=await fetch('/api/upgrade',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({box,id})});if(signin(r))return;
  if(!r.ok){delete UPP[key];el.textContent=((await r.json()).error||'failed').slice(0,16)}}catch(e){delete UPP[key];el.textContent='failed'}setTimeout(refresh,1500)}

function drawUpkeep(){const bk=PM().backup||{};
 const cell=(n,f)=>{const b=B(n);return b.down?'<span class="faint">—</span>':f(n,b.updates||null,PB(n))};
 const rows=[
  ['Up for',(n)=>uptime(n)!=null?upt(uptime(n)):'—'],
  ['Ubuntu updates',(n,u)=>!u?'—':u.security?`<span class="bad">${u.security} security</span>${u.other?` · ${u.other} other`:''}`:u.other?`${u.other} other`:'<span class="good">none</span>'],
  ['Reboot needed',(n,u)=>!u?'—':u.reboot?'<span class="hm">yes</span>':'<span class="good">no</span>'],
  ['Vulnerabilities',(n,u)=>!u?'—':u.critical||u.high?`<span class="${u.critical?'bad':'hm'}">${u.critical} critical · ${u.high} high</span>`:'<span class="good">none fixable</span>'],
  ['Newer images',(n,u)=>!u?'—':u.images||u.restart?`<span class="hm">${u.images}</span>${u.restart?` · ${u.restart} to restart`:''} <span class="mute">· see Upgrades</span>`:'<span class="good">none</span>'],
  ['Firmware',(n,u)=>!u?'—':u.firmware?`<span class="hm">${u.firmware} waiting</span>`:'<span class="good">current</span>'],
  ['Models upstream',(n,u)=>!u||u.models_checked==null?'<span class="mute">not checked yet</span>':u.models||u.models_odd?`<span class="hm">${[u.models?u.models+' newer':'',u.models_odd?u.models_odd+' differ':''].filter(Boolean).join(' · ')}</span>`:'<span class="good">all current</span>'],
  ['Last check · scan',(n,u)=>!u?'—':`${u.checked?ago(ST.time-u.checked):'—'} · ${u.scanned?ago(ST.time-u.scanned):'—'} ago`],
  ['Exporter',(n,u,p)=>p.exporter_age==null?'—':p.exporter_age>300?`<span class="bad">silent ${ago(p.exporter_age)}</span>`:'<span class="good">reporting</span>']];
 setText('hymeta',bk.ts?`backup ${ago(ST.time-bk.ts)} ago · ${gb(bk.bytes)}`:'');
 put('hygiene',`<div class="tr th cap"><span></span>${BOXES.map(n=>`<span>${mark(n,'ph',11)}${n}</span>`).join('')}</div>`+rows.map(([k,f])=>`<div class="tr"><div>${k}</div>${BOXES.map(n=>`<div class="m ink">${mark(n,'ph',11)}${cell(n,f)}</div>`).join('')}</div>`).join(''));
 const pref=['ubuntu','kernel','docker','tailscale','llama-swap','llama.cpp','llama.cpp toolbox','halogen','gufo','loom','stable-diffusion.cpp'];
 const vs=BOXES.map(n=>PB(n).versions||{}),keys=[...new Set(vs.flatMap(v=>Object.keys(v)))].sort((a,b)=>{const i=pref.indexOf(a),j=pref.indexOf(b);return (i<0?99:i)-(j<0?99:j)||a.localeCompare(b)});
 put('versions',`<div class="tr th cap"><span>Component</span>${BOXES.map(n=>`<span>${mark(n,'ph',11)}${n}</span>`).join('')}</div>`+(keys.length?keys.map(k=>{const a=vs[0][k],b=vs[1][k],d=a&&b&&a!==b;
  return `<div class="tr"><div>${esc(k)}</div>${[a,b].map((v,i)=>`<div class="m ${d?'diff':'ink'}" title="${esc(v||'')}">${mark(BOXES[i],'ph',11)}${esc(v||'—')}</div>`).join('')}</div>`}).join(''):'<div class="tr"><div>Prometheus not answering</div><div></div><div></div></div>'))}

const CMDS=[["./host/status.py","Everything at a glance: boxes, downloads, NAS copies, jobs. Add --watch to refresh.","Mac"],
 ["ssh castor","Log in. Same for pollux. The repo is in ~/binarystar.","Mac"],
 ["make key APP=zed","New gateway key for an app.","pollux"],
 ["make bench MODEL=gpt-oss-120b","Speed test a model; the result appears in Grafana and the Models table.","either box"],
 ["./cluster/rpc-worker.sh","Lend pollux's GPU to cluster mode, then on castor: ./cluster/serve.sh reap. DeepSeek: the Cluster row's button.","pollux"],
 ["./cluster/down.sh","Leave cluster mode and go back to normal, on both boxes.","both"],
 ["./models/nas.sh list","What is on this box and on the NAS; push and pull copy models.","either box"],
 ["./host/updates.py status","What the last update check and vulnerability scan found.","either box"],
 ["sudo ./host/firewall.sh status","Firewall on or off, and how much it dropped.","either box"]];
// ---- The Assistant page (pollux's assistant, gateway/assistant/) ----------------------------------
// One line per chat page account: its Gmail (host/gmail.py), the phones that take its notifications, its
// reminders, its watcher, its memories and its Morning brief. States and counts only: no mail, and never
// what a reminder or memory says. Each person changes their own on the chat page; Disconnect here revokes
// an account's Gmail at Google (asks twice: a second click within 6 s sends it).
let ADIS=null;   // {id,t}: the first click of a Disconnect
const AWHO=n=>B(n).assistant?n:null;
function inS(s){return s<=0?'now':'in '+ago(s)}
function hm(t){return new Date(t*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}
function drawAssistant(){const n=BOXES.find(AWHO),a=n?B(n).assistant:null,now=Date.now()/1000-SKEW;
 if(ADIS&&now-ADIS.t>6)ADIS=null;
 const ppl=a?a.people:[],uses=ppl.filter(p=>p.uses).length,gm=ppl.filter(p=>p.gmail.connected).length;
 setText('ameta',a?`${cnt(ppl.length,'account')} on the chat page · ${uses} using the Assistant · ${gm} with Gmail${a.updated?' · '+ago(now-a.updated)+' ago':''}`:'');
 const head=`<div class="tr th cap"><span></span><span>Account</span><span>Google</span><span class="r">Phones</span><span>Reminders</span><span>Watcher</span><span class="r">Memories</span><span>Brief</span><span>Check</span><span></span></div>`;
 const dash='<span class="faint">—</span>';
 const row=p=>{const g=p.gmail,u=p.uses;
  const who=(p.owner?'owner':p.role==='admin'?'admin':p.role||'user')+(p.active?' · active '+ago(now-p.active)+' ago':'');
  const mail=g.busy?['<span class="ink">working</span>','host/gmail.py is carrying it out']
   :g.connected&&g.error?[`<span class="red">refused</span>`,esc(g.error)]
   :g.connected?[`<span class="ink">${['read',g.drafts?'drafts':'',g.calendar==='write'?'calendar':g.calendar?'calendar (view)':'',g.drive?'drive (read)':''].filter(Boolean).join(' · ')}</span>`,esc(g.account)]
   :g.error?[`<span class="red">off</span>`,esc(g.error)]:['<span class="mute">not connected</span>','Connect is in their Settings'];
  const rem=!u?[dash,'']:p.reminders?[`${p.reminders} set`,p.next_reminder?'next '+inS(p.next_reminder-now):'']:['<span class="mute">none</span>',''];
  const wt=!u?[dash,'']:p.watcher==='paused'?['<span class="ink">paused</span>','until '+hm(p.paused_until)]:p.watcher==='off'?['<span class="mute">off</span>','']
   :[`<span class="ink">on</span><span class="mute"> · quiet ${esc(p.quiet)}</span>`,[p.mail_watch&&g.connected?'mail':'',p.meetings?'meetings':''].filter(Boolean).join(' · ')+` · ${p.sent_today}/${p.daily_limit} today`];
  const br=p.brief?[p.brief_next?hm(p.brief_next):'on',p.brief_next?inS(p.brief_next-now):'']:['<span class="mute">off</span>',g.connected?'':'made at Connect'];
  const c=p.check,ck=!u?[dash,'']:!c?['<span class="mute">not yet</span>','a minute after start']
   :c.ok?[`<span class="ink">ok</span><span class="mute"> · ${c.calls} calls</span>`,ago(now-c.t)+' ago']
   :[`<span class="red">${c.failed.length} failed</span>`,esc(c.failed.map(f=>f.name).join(', '))];
  const sure=ADIS&&ADIS.id===p.id;
  const btn=g.busy?'<button class="act" disabled>Working</button>':g.connected?`<button class="act" data-adis="${esc(p.id)}" title="Revokes ${esc(p.name||'this account')}'s Gmail at Google and deletes it from pollux. They can Connect again in their Settings.">${sure?'Sure?':'Disconnect'}</button>`:'';
  const two=(x,y,cls='')=>`<div class="${cls}"><span class="l">${x}</span><span class="l2">${y||'&nbsp;'}</span></div>`;
  return `<div class="tr"><span class="sq ${g.connected&&g.error?'down':g.connected?'on':''}"></span>`+
   two(`<span class="ink">${esc(p.name||p.id.slice(0,8))}</span>`,`<span class="cap">${esc(who)}</span>`)+two(mail[0],mail[1])+
   `<div class="r m">${u?p.devices:dash}</div>`+two(rem[0],rem[1],'m')+two(wt[0],wt[1],'m')+
   `<div class="r m" title="${u?`${p.about_you} about them`:''}">${u?p.memories:dash}</div>`+two(br[0],br[1],'m')+`<div class="m" title="${c&&!c.ok?esc(c.failed.map(f=>f.name+': '+f.note).join('\n')):''}"><span class="l">${ck[0]}</span><span class="l2">${ck[1]||'&nbsp;'}</span></div><div class="act">${btn}</div></div>`};
 put('accts',head+(a?(ppl.length?ppl.map(row).join(''):`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">No accounts yet: the assistant lists the chat page's accounts every 5 minutes.</div></div>`)
  :`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">${BOXES.every(x=>B(x).down)?'—':'The assistant runs on pollux: make gateway there (docs: Assistant).'}</div></div>`));
 const ok=(t)=>`<span class="good">${t}</span>`,bad=t=>`<span class="bad">${t}</span>`;
 const rows=!a?[]:[
  ['Google OAuth client',a.client?ok('set · kept encrypted on pollux'):bad('none · make gmail-client')],
  ['Redirect URI',a.redirect_uri?`<code>${esc(a.redirect_uri)}</code>`:'—'],
  ['Who can connect','any Google account · the app must be In production'],
  ['User cap','each new Google account uses one of 100, for good'],
  ['Tokens renewed',a.gmail_t?ago(now-a.gmail_t)+' ago · every 30 min':'—'],
  ['Refused now',(()=>{const r=ppl.filter(p=>p.gmail.connected&&p.gmail.error).length;return r?bad(cnt(r,'account')):ok('none')})()],
  ['Daily check',`each account's read-only tools at 06:30, and a minute after each start · <button class="act" data-acheck${ACHK&&now-ACHK<45?' disabled>Checking':'>Check now'}</button>`],
  ['Where people change theirs','chat page Settings: Preferences (Gmail, notifications) · Personalization (Memory)']];
 put('asetup',rows.map(([k,v])=>`<div class="tr"><div>${k}</div><div class="m ink">${v}</div></div>`).join(''));
 put('acmds',ACMDS.map(c=>`<div class="tr"><div><kbd data-copy="${esc(c[0])}" title="Copy">${esc(c[0])}</kbd></div><div class="mute">${esc(c[1])}</div></div>`).join(''))}
const ACMDS=[["sudo ./host/gmail.py status","Each account's Gmail, and how long its token has left"],
 ["make gmail-client","Set or replace the Google OAuth client (prints the redirect URI)"],
 ["make gmail-logout","Disconnect every account's Gmail"],
 ["docker logs assistant","Tool calls by name and time, never mail or whose"]];
let ACHK=0;
async function assistantCheck(el){ACHK=Date.now()/1000-SKEW;drawAssistant();
 try{const r=await fetch('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want:'check'})});if(signin(r))return;
  if(!r.ok){ACHK=0;drawAssistant();return}}catch(e){ACHK=0;drawAssistant();return}
 for(const t of [15000,35000,50000])setTimeout(()=>{refresh();if(PAGE==='assistant')drawAssistant()},t)}
async function assistantDisconnect(id,el){const now=Date.now()/1000-SKEW;
 if(!ADIS||ADIS.id!==id||now-ADIS.t>6){ADIS={id,t:now};drawAssistant();setTimeout(()=>{if(PAGE==='assistant')drawAssistant()},6100);return}
 ADIS=null;el.disabled=true;el.textContent='Working';
 try{const r=await fetch('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want:'disconnect',user:id})});if(signin(r))return;
  if(!r.ok){el.textContent=((await r.json()).error||'failed').slice(0,10);return setTimeout(drawAssistant,4000)}}catch(e){el.textContent='failed'}setTimeout(refresh,1500)}

function drawCmds(){put('cmds',CMDS.map(c=>`<div class="tr"><div><kbd data-copy="${esc(c[0])}" title="Copy">${esc(c[0])}</kbd></div><div class="mute">${esc(c[1])}</div><div class="cap mute r">${esc(c[2])}</div></div>`).join(''))}

// ---- Clock and freshness -------------------------------------------------------------------
let SKEW=0;
function tick(){const now=Date.now()/1000,age=ST?Math.max(0,now-ST.time-SKEW):null;
 setText('clock',new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})+' · '+HOST);
 setText('age',age==null?'checking':age>20?`stale · last update ${Math.round(age)} s ago`:`live · updated ${Math.round(age)} s ago`)}

// ---- Clicks: copy, select a model, tabs, load and unload -----------------------------------
function copy(t,el){const was=el.textContent,done=()=>{el.textContent='Copied';setTimeout(()=>el.textContent=was,1200)};
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(done);
 const ta=document.createElement('textarea');ta.value=t;ta.style.cssText='position:fixed;opacity:0';document.body.appendChild(ta);ta.select();   // plain HTTP: no clipboard API
 try{document.execCommand('copy');done()}finally{ta.remove()}}
document.addEventListener('click',ev=>{const t=ev.target.closest('[data-copy],[data-ctl],[data-vpn],[data-adis],[data-cl],[data-up],[data-tab],[data-copycode],[data-sel],[data-svc],[data-kind],[data-upall],[data-full],[data-px],[data-pxr],[data-pxc],[data-acheck]');if(!t)return;
 if(t.dataset.px){ev.stopPropagation();setText('pxe','');$('pxd').showModal();return pxDraw()}
 if(t.dataset.pxc)return $('pxd').close();
 if(t.dataset.pxr)return pxSet('remove',t.dataset.pxr,t);
 if(t.dataset.full)return fullDiagram(!FULL);
 if(t.dataset.adis){ev.stopPropagation();return assistantDisconnect(t.dataset.adis,t)}
 if('acheck' in t.dataset){ev.stopPropagation();if(!t.disabled)assistantCheck(t);return}
 if(t.dataset.upall){UPALL=!UPALL;try{localStorage.setItem('bstar-upg-all',UPALL?'1':'0')}catch(e){}return drawUpgrades()}
 if(t.dataset.kind){KIND=t.dataset.kind;try{localStorage.setItem('bstar-kind',KIND)}catch(e){}return drawModels()}
 if(t.dataset.copy!=null){ev.stopPropagation();return copy(t.dataset.copy,t)}
 if(t.dataset.ctl){ev.stopPropagation();return ctl(t.dataset.ctl,t.dataset.id,t)}
 if(t.dataset.vpn){ev.stopPropagation();return vpnSet(t.dataset.vpn,t)}
 if(t.dataset.cl){ev.stopPropagation();return clusterSet(t.dataset.cl,t)}
 if(t.dataset.up){ev.stopPropagation();return upGo(t.dataset.up,t.dataset.uid,t)}
 if(t.dataset.tab){TAB=t.dataset.tab;return drawCall()}
 if(t.dataset.copycode)return copy($('code').textContent,t);
 if(t.dataset.sel){if(t.dataset.sel===SEL)return;const y=t.getBoundingClientRect().top;SEL=t.dataset.sel;drawModels();
  const r=$('models').querySelector(`:scope>.tr[data-sel="${CSS.escape(SEL)}"]`);if(r)scrollBy(0,r.getBoundingClientRect().top-y)}
 if(t.dataset.svc){SVC[t.dataset.svc]=!SVC[t.dataset.svc];drawBoxes()}});

// ---- Pages: five views of this one page (VIEWS in hub.py), one status feed ----------------
// Only the current view is drawn: the others are hidden, and some parts measure their text to fit
// it (the diagram, the upgrades' height), which a hidden part would measure as nothing. A switch
// draws the new view at once from the status already here, with no reload; the address, the tab,
// the title and Back follow.
const PATH={status:'/',connect:'/connect',containers:'/containers',upkeep:'/upkeep',assistant:'/assistant'};
const NAME={status:'Status',connect:'Connect',containers:'Containers',upkeep:'Upkeep',assistant:'Assistant'};
const VIEW={status:()=>{drawKpis();drawDiagram();drawBoxes()},connect:()=>{drawModels();drawEndpoints()},
            containers:()=>drawContainers(),upkeep:()=>{drawUpkeep();drawUpgrades()},assistant:()=>drawAssistant()};
let PAGE=VIEW[document.documentElement.dataset.page]?document.documentElement.dataset.page:'status';
function draw(){drawAttention();VIEW[PAGE]();pxDraw();tick()}
function go(pg,push){if(!VIEW[pg])pg='status';if(FULL&&pg!=='status')fullDiagram(false);
 if(pg!==PAGE){PAGE=pg;document.documentElement.dataset.page=pg;
  document.title=(pg==='status'?'':NAME[pg]+' · ')+'Binary Star';
  document.querySelectorAll('.bar [data-nav]').forEach(a=>a.dataset.nav===pg?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current'));
  for(const k in SEEN)delete SEEN[k];for(const k in FIT)delete FIT[k];   // drawn afresh, measured while shown
  if(ST)draw()}
 if(push){history.pushState(null,'',PATH[pg]);scrollTo(0,0)}}
document.addEventListener('click',ev=>{const a=ev.target.closest('a[data-nav]');
 if(!a||ev.button||ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey)return;ev.preventDefault();go(a.dataset.nav,true)});
addEventListener('popstate',()=>go({'/':'status','/index.html':'status','/connect':'connect','/containers':'containers','/upkeep':'upkeep','/assistant':'assistant'}[location.pathname]||'status',false));
// Signed out (the 30 days ran out, or a new password): back through the sign-in page to here.
function signin(r){if(r.status!==401)return false;location.href='/login?next='+encodeURIComponent(location.pathname+location.search);return true}
async function refresh(){try{const r=await fetch('/api/status',{cache:'no-store'});if(signin(r))return;ST=await r.json();SKEW=Date.now()/1000-ST.time}catch(e){}draw()}
setText('foot','served by '+HOST);
try{if(ST)SKEW=Date.now()/1000-ST.time;drawDiagramOnce();drawCmds();if(ST)draw()}finally{document.documentElement.classList.add('drawn')}
if(!ST)refresh();
WIDE.addEventListener('change',()=>{if(ST&&PAGE==='containers')drawContainers()});
function redrawDiagram(){drawDiagramOnce();for(const k in SEEN)if(/^d(sw|mem)-/.test(k))delete SEEN[k];if(ST&&PAGE==='status')drawDiagram()}
NARROW.addEventListener('change',redrawDiagram);
// Full screen: the section is lifted over the page (a spacer keeps its place), in the browser's own
// full screen where it has one (not on an iPhone); Esc, Close, the browser leaving full screen, or
// another page closes it.
let DGSP=null;
function fullDiagram(on){if(on===FULL)return;const sec=$('dgsec');
 if(on){DGSP=document.createElement('div');DGSP.style.height=sec.offsetHeight+'px';DGSP.style.marginTop=getComputedStyle(sec).marginTop;sec.before(DGSP);FULL=true;sec.classList.add('full');
  document.documentElement.style.overflow='hidden';try{const r=document.documentElement.requestFullscreen;if(r&&!document.fullscreenElement)r.call(document.documentElement).catch(()=>{})}catch(e){}}
 else{FULL=false;sec.classList.remove('full');if(DGSP){DGSP.remove();DGSP=null}document.documentElement.style.overflow='';
  if(document.fullscreenElement&&document.exitFullscreen)document.exitFullscreen().catch(()=>{})}
 $('dgfull').textContent=on?'Close':'Full screen';redrawDiagram()}
addEventListener('keydown',e=>{if(e.key==='Escape'&&FULL)fullDiagram(false)});
document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement&&FULL)fullDiagram(false)});
// every second while a box is answering (its live tokens change by the second), every 3 s otherwise
(function poll(){setTimeout(()=>{if(!document.hidden)refresh();poll()},BOXES.some(n=>(OPEN(n)||[]).length)?1000:3000)})();setInterval(tick,1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
</script><div id="drawn"></div></body></html>
"""


PAGE = PAGE.replace("%BOX%", BOX).replace("%PEER%", OTHER)
# The page's five views (Pages, in its script): one page and one status feed, so switching is instant
# and the live numbers keep running. Each path serves it with its view marked.
VIEWS = {"status": "Status", "connect": "Connect", "containers": "Containers", "upkeep": "Upkeep",
         "assistant": "Assistant"}
VIEW_PATHS = {"/": "status", "/index.html": "status", "/connect": "connect", "/containers": "containers",
              "/upkeep": "upkeep", "/assistant": "assistant"}

# The sign-in page: the hub's masthead, the form, and what the password covers. %BOX%, %NEXT%, %MSG%
# and %OFF% are filled in per request (login_page).
LOGIN = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>Sign in · Binary Star</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
:root{--paper:#F2F1EC;--paper2:#E8E6DF;--ink:#111110;--ink2:#2E2E2B;--mute:#6B6963;--faint:#A19E96;--hair:rgba(17,17,16,.14);--red:#D3241A;
--pollux:#D9821A;--castor:#2E74C2;
--grot:"Helvetica Neue","Neue Haas Grotesk Text","Arial Nova",Helvetica,Arial,sans-serif;
--mono:"JetBrains Mono","IBM Plex Mono","SF Mono",ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}
html{-webkit-font-smoothing:antialiased;background:var(--paper)}
body{margin:0;background:var(--paper);color:var(--ink2);font:14px/1.5 var(--grot)}
main{max-width:1320px;margin:0 auto;padding:30px 36px 80px}
.cap{font:500 10.5px/1.2 var(--mono);letter-spacing:.09em;text-transform:uppercase}
.mast{display:grid;grid-template-columns:auto 1fr;align-items:end;gap:28px;padding-bottom:16px;border-bottom:3px solid var(--ink)}
.word{display:flex;align-items:center;gap:16px}
.word h1{margin:0;font:800 46px/.9 var(--grot);letter-spacing:-.045em;color:var(--ink);text-transform:uppercase;white-space:nowrap}
.spec{justify-self:end;color:var(--mute);padding-bottom:3px}
.spec b{font-weight:500}.bx{color:var(--%BOX%)}
.gate{display:grid;grid-template-columns:minmax(0,440px) minmax(0,1fr);gap:64px;margin-top:46px}
.sh{display:grid;grid-template-columns:40px auto;align-items:baseline;gap:0 14px;padding-bottom:9px;border-bottom:2px solid var(--ink);min-height:38px}
.sh .no{font:500 12px var(--mono);color:var(--mute)}
.sh h2{margin:0;font:800 22px/1 var(--grot);letter-spacing:-.03em;text-transform:uppercase;color:var(--ink)}
form{padding-top:24px}
label{display:block;color:var(--mute);margin-bottom:9px}
.row{display:flex}
#pw{flex:1;min-width:0;height:46px;padding:0 13px;border:1px solid var(--ink);border-right:0;border-radius:0;background:#FBFAF7;color:var(--ink);font:15px var(--mono);letter-spacing:.04em}
button{flex:none;height:46px;padding:0 24px;border:1px solid var(--ink);border-radius:0;background:var(--ink);color:var(--paper);font:800 13px/1 var(--grot);letter-spacing:.08em;text-transform:uppercase;cursor:pointer}
button:hover{background:#000}
:disabled{cursor:not-allowed}button:disabled{background:var(--faint);border-color:var(--faint)}#pw:disabled{border-color:var(--faint);background:var(--paper2)}
:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
.msg{height:34px;margin:0;padding-top:12px;color:var(--red)}
.u{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.notes{padding-top:24px;max-width:60ch}
.notes p{margin:0 0 14px;text-wrap:pretty}
code{font:12.5px var(--mono);color:var(--ink);background:var(--paper2);padding:1px 5px}
@media(max-width:860px){.gate{grid-template-columns:1fr;gap:40px}}
@media(max-width:600px){main{padding:18px 16px 56px}.mast{grid-template-columns:1fr;gap:12px}.spec{justify-self:start}.word h1{font-size:34px}}
</style></head><body><main>
<header class="mast">
 <div class="word"><svg viewBox="26 4 150 112" width="58" height="43" aria-hidden="true" style="overflow:visible;flex:none"><path fill="#D9821A" fill-rule="evenodd" d="M94.49 17.06A46 46 0 1 0 94.49 102.94A51 51 0 0 1 94.49 17.06ZM108.49 25.56A46 46 0 0 1 108.49 94.44A37 37 0 0 1 108.49 25.56Z"/><circle cx="122" cy="60" r="44" fill="none" stroke="#2E74C2" stroke-width="6"/></svg><h1>Binary Star</h1></div>
 <div class="spec cap"><b class="bx">%BOX%</b> · status and models</div>
</header>
<div class="gate">
 <section><div class="sh"><span class="no">01</span><h2>Sign in</h2></div>
  <form method="post" action="/login">
   <input class="u" type="text" name="username" value="binarystar" autocomplete="username" tabindex="-1" aria-hidden="true">
   <input type="hidden" name="next" value="%NEXT%">
   <label class="cap" for="pw">Password for %BOX%</label>
   <div class="row"><input id="pw" type="password" name="password" autocomplete="current-password" required autofocus%OFF%><button%OFF%>Sign in</button></div>
   <p class="msg cap" role="alert">%MSG%</p>
  </form></section>
 <section><div class="sh"><span class="no">02</span><h2>This password</h2></div>
  <div class="notes">
   <p>It opens this box's hub and its Models page, and keeps this browser signed in for 30 days. castor and pollux each keep their own, so sign in on each.</p>
   <p>To set or change it, run <code>make password</code> in <code>~/binarystar</code> on the box. A new password signs every browser out.</p>
   <p>Over Tailscale it travels encrypted. On the home network it goes as plain HTTP, like Open WebUI's sign-in, so use Tailscale on a network you don't trust.</p>
  </div></section>
</div>
</main></body></html>
"""

if __name__ == "__main__":
    if sys.argv[1:] == ["password"]:
        raise SystemExit(set_password())
    HUB_KEY = hub_key()
    if not PASSWORD_HASH:
        print("no HUB_PASSWORD_HASH in .env: nobody can sign in until make password sets one", flush=True)
    threading.Thread(target=collect_local, daemon=True).start()
    threading.Thread(target=collect_inflight, daemon=True).start()
    threading.Thread(target=collect_live, daemon=True).start()
    if 3000 in PORTS.get(BOX, []):
        threading.Thread(target=collect_chat_https, daemon=True).start()
    if "=" in PEER:
        threading.Thread(target=collect_peer, daemon=True).start()
    if PROM:
        threading.Thread(target=collect_prom, daemon=True).start()
    print(f"hub for {BOX} on :{PORT}; peer {PEER}; prometheus {PROM or 'none'}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
