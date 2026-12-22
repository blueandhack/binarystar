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
PEER_URL = PEER.split("=", 1)[1].rstrip("/") if "=" in PEER else ""   # its hub, over the link; "" with no other box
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
PEER_IP = urllib.parse.urlsplit(PEER_URL).hostname or ""   # its link address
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


def read_json(path, default=None):
    """A JSON file another part of the lab writes (/vpn-state), or default when it is missing or half-written."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_atomic(path, text, mode=0o644, tmp=None):
    """Write a file the host's path units watch, whole or not at all: they never see half of it."""
    tmp = tmp or path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        os.fchmod(f.fileno(), mode)
        f.write(text)
    os.replace(tmp, path)


def to_peer(path, body):
    """A button for what the other box has, passed on to its hub over the link: (code, its answer). Its
    row on this page is read again at once, not at the next poll."""
    req = urllib.request.Request(PEER_URL + path, method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            out = r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            out = e.code, json.load(e)
        except ValueError:
            out = e.code, {"error": f"{OTHER} said {e.code} {e.reason}"}
    try:
        SNAP["peer"], SNAP["peer_t"] = get_json(PEER_URL + "/api/local", 6), time.time()
    except Exception:
        pass
    return out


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
    if PEER_URL:
        out[OTHER] = pick(SNAP["peer"]) if SNAP["peer"] and time.time() - SNAP["peer_t"] < 20 else {"down": True}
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
    if PEER_URL:
        return f"http://{PEER_IP}:9090"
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
    while True:
        try:
            SNAP["peer"], SNAP["peer_t"] = get_json(PEER_URL + "/api/local", 6), time.time()
        except Exception as e:
            SNAP["peer_err"] = str(e)
        p = SNAP["peer"] or {}
        # every second while the other box is answering, so its live tokens are as fresh as this box's
        time.sleep(1 if p.get("live") or any(not q.get("done") for q in p.get("inflight") or []) else 3)


def status():
    boxes = {BOX: local_now()}
    if PEER_URL:
        fresh = SNAP["peer"] and time.time() - SNAP["peer_t"] < 20
        boxes[OTHER] = SNAP["peer"] if fresh else {"box": OTHER, "down": True, "error": SNAP["peer_err"]}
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
    write_atomic(PX_SITES, "".join(f"{x['site']}\t{x['t']}\t{x['by']}\t{x['why']}\n" for x in sites))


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
    log = read_json(VPN_ROTATE, {})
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
        return to_peer("/api/vpn", {"want": want}) if PEER_URL else (404, {"error": "no VPN on this box"})
    write_atomic(VPN_STATE, want + "\n")
    SNAP["local"] = local()
    return 200, {"ok": True, "want": want}


def px_api(action, site, passed_on=False):
    """The Private exit row's Add and Remove: here, or passed on to the box that has it."""
    if PRIVATE_EXIT or passed_on or not PEER_URL:
        return px_change(action, site)
    return to_peer("/api/private-exit", {"action": action, "site": site})


def gmail():
    """How many accounts connected Gmail (host/gmail.py's gmail.json), how many with drafts, how many Google
    refuses now, and how many accounts use the assistant; None on a box where it isn't installed."""
    g = read_json(GMAIL_PUBLIC)
    if g is None:
        return None
    a = read_json(ACCOUNTS_PUBLIC, {})
    return {"client": bool(g.get("client_id") and g.get("redirect_uri")), "accounts": int(g.get("accounts") or 0),
            "drafts": int(g.get("drafts") or 0), "errors": int(g.get("errors") or 0),
            "users": int(a.get("accounts") or 0), "phones": int(a.get("devices") or 0)}


def reminders():
    """The assistant's reminders and follow-ups, soonest first; None on a box without the assistant."""
    r = read_json(REMINDERS_PUBLIC)
    if r is None:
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
    a = read_json(ACCOUNTS_PUBLIC)
    if a is None:
        return None
    g, pub = read_json(GMAIL_USERS, {}), read_json(GMAIL_PUBLIC, {})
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
        if passed_on or not PEER_URL:
            return 404, {"error": "the assistant isn't on this box"}
        return to_peer("/api/assistant", {"want": want, "user": user})
    if want == "check":
        CHECK_NOW.write_text(str(int(time.time())))
        return 200, {"ok": True}
    nonce = secrets.token_hex(8)     # host/gmail.py takes each *.ask once; the hidden .tmp isn't one
    write_atomic(GMAIL_ASKS / f"{nonce}.ask", json.dumps({"action": "disconnect", "user": user, "nonce": nonce}),
                 0o600, GMAIL_ASKS / f".{nonce}.tmp")
    return 200, {"ok": True}


def memory():
    """How many memories the chat page keeps for the assistant's accounts (it counts them); None without it."""
    m = read_json(MEMORY_PUBLIC)
    if m is None:
        return None
    return {"count": int(m.get("count") or 0), "about_you": int(m.get("about_you") or 0),
            "changed": int(m.get("changed") or 0), "updated": int(m.get("updated") or 0)}


def cluster_mode():
    """The cluster switch and what host/cluster.py did with it; None before cluster.py is installed."""
    st = read_json(CLUSTER_STATUS)
    if st is None:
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
        if PEER_URL:
            try:
                code, out = to_peer("/api/cluster", {"want": want})
            except Exception as e:
                code, out = 502, {"error": str(e)}
            if code != 200:
                return 502, {"error": f"{OTHER} didn't take it: {out.get('error') or code}"}
    if cluster_mode() is None:
        return 404, {"error": f"no cluster switch on {BOX}: make cluster-switch"}
    write_atomic(CLUSTER_SWITCH, want + "\n")
    SNAP["local"] = local()
    return 200, {"ok": True, "want": want}


def upgrades():
    """host/upgrades.py's list of what is waiting on this box and its last run; None before the first list."""
    lst = read_json(UPG_LIST)
    if lst is None:
        return None
    run = read_json(UPG_RUN, {})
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
        if not PEER_URL or box != OTHER:
            return 404, {"error": f"no box {box}"}
        return to_peer("/api/upgrade", {"box": box, "id": uid})
    u = upgrades() or {}
    if (u.get("run") or {}).get("state") in ("starting", "running"):
        return 409, {"error": "busy with another"}
    if not any(i["id"] == uid and i.get("action") for i in u.get("items", [])):
        return 400, {"error": "not waiting here"}
    write_atomic(UPG_ASK, json.dumps({"id": uid, "t": int(time.time())}) + "\n")
    SNAP["local"] = local()
    return 200, {"ok": True}


def control(action, model):
    """Load or unload one of CONTROL on whichever box serves it. Loading returns at once and goes on in
    the background (it takes 10-40 s); the page shows "loading" until llama-swap reports it ready."""
    if model not in CONTROL or action not in ("load", "unload"):
        return 400, {"error": "only the image and video models can be loaded or unloaded here"}
    mine = {m["id"] for m in (SNAP["local"] or local()).get("models") or []}
    if model not in mine:
        if not PEER_URL:
            return 404, {"error": f"{model} is not on this box"}
        return to_peer("/api/model", {"action": action, "model": model})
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


# The page's buttons: what each POST does, with its JSON and whether the other box's hub passed it on
# (it then acts here, not passing it back).
BUTTONS = {
    "/api/model": lambda req, passed_on: control(req.get("action"), req.get("model")),
    "/api/vpn": lambda req, passed_on: vpn_switch(req.get("want")),
    "/api/upgrade": lambda req, passed_on: upgrade(req.get("box"), req.get("id")),
    "/api/cluster": lambda req, passed_on: cluster_switch(req.get("want"), passed_on),
    "/api/private-exit": lambda req, passed_on: px_api(req.get("action"), req.get("site"), passed_on),
    "/api/assistant": lambda req, passed_on: assistant_change(req.get("want"), req.get("user"), passed_on),
}


class Handler(http.server.BaseHTTPRequestHandler):
    # Keep connections open between requests: over a busy Wi-Fi each new connection costs a
    # full round trip (300 ms+). Every reply sets Content-Length, which HTTP/1.1 needs.
    protocol_version = "HTTP/1.1"
    timeout = 60          # close idle connections so they don't hold threads forever

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        data = body.encode() if isinstance(body, str) else body
        big = len(data) > 1024        # /api/status is ~10 KB every 5 s; gzipped it is a quarter of that
        gz = big and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            data = gzip.compress(data, 6)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if big:
            self.send_header("Vary", "Accept-Encoding")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(data)

    def send_page(self, view="status"):
        """The page with the latest status already in it, gzipped. The first paint then has the
        final layout: drawn empty and filled by a later fetch, the page grew by ~900 px and jumped.
        view (VIEWS) is marked in it, its tab and its title, so the first paint is that view alone."""
        snap = json.dumps(status()).replace("<", "\\u003c")    # no "</script>" inside the script
        self.send(200, PAGE.replace("/*STATUS*/null", snap, 1).replace('<html lang="en">', f'<html lang="en" data-page="{view}">', 1)
                  .replace(f'data-nav="{view}"', f'data-nav="{view}" aria-current="page"', 1)
                  .replace("<title>Binary Star</title>", f"<title>{VIEWS[view] + ' · ' if view != 'status' else ''}Binary Star</title>", 1),
                  "text/html; charset=utf-8")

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
        if path in BUTTONS:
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
                code, out = BUTTONS[path](req, src == "peer")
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


PAGE_DIR = pathlib.Path(__file__).resolve().parent / "page"


def page_file(name):
    return (PAGE_DIR / name).read_text(encoding="utf-8")


# The page (page/hub.html), with its style (page/hub.css) and script (page/hub.js) inlined: one request
# draws it, with the status already in it (send_page). %BOX% and %PEER% name this box and the other.
PAGE = (page_file("hub.html").replace("/* hub.css */", page_file("hub.css"), 1).replace("// hub.js\n", page_file("hub.js"), 1)
        .replace("%BOX%", BOX).replace("%PEER%", OTHER))


# The page's five views (Pages, in its script): one page and one status feed, so switching is instant
# and the live numbers keep running. Each path serves it with its view marked.
VIEWS = {"status": "Status", "connect": "Connect", "containers": "Containers", "upkeep": "Upkeep",
         "assistant": "Assistant"}
VIEW_PATHS = {"/": "status", "/index.html": "status", "/connect": "connect", "/containers": "containers",
              "/upkeep": "upkeep", "/assistant": "assistant"}

# The sign-in page: the hub's masthead, the form, and what the password covers. %BOX%, %NEXT%, %MSG%
# and %OFF% are filled in per request (login_page).
LOGIN = page_file("login.html")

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
    if PEER_URL:
        threading.Thread(target=collect_peer, daemon=True).start()
    if PROM:
        threading.Thread(target=collect_prom, daemon=True).start()
    print(f"hub for {BOX} on :{PORT}; peer {PEER}; prometheus {PROM or 'none'}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
