"""This box: what it serves and how it is (local, also served to the other box's hub), the collectors that
keep SNAP fresh, and the status the page draws (status).
"""
import os
import pathlib
import re
import socket
import struct
import time

from .base import BOX, NAS_HOST, OTHER, PEER_IP, PEER_URL, PORTS, SNAP, TEXTFILE, get_json, tcp
from .live import CLUSTER_LIVE, live_tokens, open_requests
from .models import PENDING
from .vpn import vpn
from .assistant import assistant_page, gmail, memory, reminders
from .cluster import CLUSTER_HALF_PORTS, cluster_mode
from .upgrades import upgrades


NETDEV = TEXTFILE / "bstar_memory.prom"     # host/memory.py: each container's veth on the host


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



def engine_test():
    """The tag of the strix-halo-engine or StrixFold image a container runs that cluster/ didn't start (it names its halves
    binarystar-cluster and binarystar-rpc), or None. Such a test holds the box, but nothing answers on :8081.
    From host/memory.py's list, every 15 s; an old list says nothing."""
    try:
        if time.time() - NETDEV.stat().st_mtime > 120:
            return None
        text = NETDEV.read_text()
    except OSError:
        return None
    found = {}
    for labels in re.findall(r"^bstar_container_info\{(.*)\} 1$", text, re.M):
        c = dict(re.findall(r'(\w+)="([^"]*)"', labels))
        if c.get("state") == "running" and re.search(r"(^|/)strix(fold)?:", c.get("image", "")):
            found[c.get("container")] = c["image"].rsplit(":", 1)[1]
    return None if not found or found.keys() & {"binarystar-cluster", "binarystar-rpc"} else next(iter(found.values()))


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
    out["cluster_mode"] = cm = cluster_mode()
    # StrixFold's half on pollux listens on nothing: host/cluster.py says when castor's has it connected
    if cm and cm.get("engine_name") == "StrixFold" and cm.get("state") == "on" and cm["switch"] == "deepseek":
        out["cluster"] = True
    out["engine_test"] = engine_test()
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


def live_status():
    """What each box's models are doing this second, for the Models page (its box cards): the live
    token counts, the models with a request open, and those loaded."""
    def pick(b):
        return {"live": b.get("live") or {}, "open": [q["model"] for q in b.get("inflight") or [] if not q.get("done")],
                "loaded": b.get("loaded") or [], "llm": b.get("llm"), "cluster": b.get("cluster"),
                "engine_test": b.get("engine_test")}
    out = {BOX: pick(local_now())}
    if PEER_URL:
        out[OTHER] = pick(SNAP["peer"]) if SNAP["peer"] and time.time() - SNAP["peer_t"] < 20 else {"down": True}
    return out


def local_now():
    """The last snapshot of this box, with what changes by the second read now: open requests, live tokens."""
    return {**(SNAP["local"] or local()), "inflight": open_requests(), "live": live_tokens(),
            "cluster_live": CLUSTER_LIVE["ok"], "cluster_last": CLUSTER_LIVE["last"], "live_t": time.time()}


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
            "peer_age": peer_age, "prom": SNAP["prom"], "cost": SNAP["cost"]}
