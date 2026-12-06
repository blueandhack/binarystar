#!/usr/bin/env python3
"""Watch castor and pollux install themselves, live, from this Mac.

    ./host/watch-install.py                 # watches castor and pollux
    ./host/watch-install.py vega altair     # other names

Two sources, shown side by side:
  - progress the installer sends to this Mac (sticks built by usb-wizard.sh with
    live progress on): every install step, and the log if it fails
  - a scan of the home network every 30 s: the installer shows up as
    "ubuntu-server", the finished box as its own name

Ctrl-C to stop. Nothing on the boxes is changed.
"""
import http.server
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

PORT = 48765
BOXES = sys.argv[1:] or ["castor", "pollux"]
lock = threading.Lock()
state = {b: {"events": 0, "activity": "", "started": None, "last": None, "ip": None,
             "done": None, "error": None, "fail": ""} for b in BOXES}
net = {"installers": {}, "boxes": {}, "scanned": None, "ip": ""}   # installers: ip -> mac


# ---------- progress the installers send ----------
LOGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build", "install-logs")


def save(box, kind, text):
    """Keep what each box sends in build/install-logs/<box>-<kind>.log, to read or share later."""
    os.makedirs(LOGS, exist_ok=True)
    with open(os.path.join(LOGS, f"{re.sub(r'[^a-z0-9-]', '', box)}-{kind}.log"), "a") as f:
        f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}\n")
class Hook(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode(errors="replace")
        parts = self.path.strip("/").split("/")
        box, kind = parts[0], (parts[1] if len(parts) > 1 else "event")
        self.send_response(200); self.end_headers()
        with lock:
            s = state.setdefault(box, {"events": 0, "activity": "", "started": None, "last": None,
                                       "ip": None, "done": None, "error": None, "fail": ""})
            now = time.time()
            s["last"], s["ip"] = now, self.client_address[0]
            s["started"] = s["started"] or now
            if kind == "started":
                s["activity"] = "installer started, network is up"
            elif kind == "done":
                s["done"] = now
            elif kind == "error":
                s["error"] = body[-4000:]
                save(box, "error", body)
            else:
                try:
                    ev = json.loads(body)
                except ValueError:
                    return
                s["events"] += 1
                save(box, "events", f"{ev.get('event_type', '')} {ev.get('result', '')} {ev.get('name', '')}: {ev.get('description', '')}")
                if ev.get("result") == "FAIL":
                    s["fail"] = ev.get("description") or ev.get("name", "")
                if ev.get("event_type") == "start" and ev.get("description"):
                    s["activity"] = ev["description"]

    def log_message(self, *a):
        pass


# ---------- home network scan ----------
def run(cmd, timeout=5):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (subprocess.TimeoutExpired, OSError):
        return ""


def my_ip():
    iface = re.search(r"interface: (\S+)", run(["route", "-n", "get", "default"]))
    return run(["ipconfig", "getifaddr", iface.group(1)]).strip() if iface else ""


def name_of(ip):
    m = re.search(r"name: (\S+)", run(["dscacheutil", "-q", "host", "-a", "ip_address", ip], 3))
    return m.group(1).split(".")[0].lower() if m else ""


def ssh_open(ip):
    try:
        socket.create_connection((ip, 22), 1).close()
        return True
    except OSError:
        return False


def scan_forever():
    while True:
        ip = my_ip()
        if ip:
            subnet = ipaddress.ip_network(ip + "/24", strict=False)
            procs = [subprocess.Popen(["ping", "-c1", "-t1", str(h)], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL) for h in subnet.hosts()]
            for p in procs:
                p.wait()
        installers, boxes = {}, {}
        for line in run(["arp", "-an"]).splitlines():
            m = re.search(r"\((\d+\.\d+\.\d+\.\d+)\) at ([0-9a-f:]+)", line)
            if not m:
                continue
            addr, mac = m.groups()
            n = name_of(addr)
            if n == "ubuntu-server":
                installers[addr] = mac
            elif n in BOXES:
                boxes[n] = (addr, ssh_open(addr))
        for b in BOXES:   # also try <box>.local (works once avahi is installed)
            if b not in boxes:
                m = re.search(r"ip_address: (\S+)", run(["dscacheutil", "-q", "host", "-a", "name", b + ".local"], 4))
                if m:
                    boxes[b] = (m.group(1), ssh_open(m.group(1)))
        with lock:
            net.update(installers=installers, boxes=boxes, scanned=time.time(), ip=ip)
        time.sleep(30)


# ---------- screen ----------
C = {"amber": "\033[38;5;215m", "blue": "\033[38;5;117m", "green": "\033[32m", "yellow": "\033[33m", "red": "\033[31m",
     "dim": "\033[2m", "bold": "\033[1m", "off": "\033[0m"}


def ago(t):
    s = int(time.time() - t)
    return f"{s}s ago" if s < 120 else f"{s // 60} min ago"


def box_lines(b):
    s, found = state[b], net["boxes"].get(b)
    head = f"{C['bold']}{ {'castor': C['blue'], 'pollux': C['amber']}.get(b, '')}{b}{C['off']}"
    if found and found[1]:
        return [f"{head}  {C['green']}✓ READY{C['off']}  at {found[0]}: log in with  ssh {b}"]
    if found:
        return [f"{head}  {C['yellow']}● starting up{C['off']} at {found[0]} (SSH not answering yet, give it a minute)"]
    if s["error"] or s["fail"]:
        out = [f"{head}  {C['red']}✗ INSTALL FAILED{C['off']}  {s['fail']}",
               f"  {C['dim']}last lines of the installer log:{C['off']}"]
        out += ["    " + l for l in (s["error"] or "(no log received)").strip().splitlines()[-15:]]
        return out
    if s["done"]:
        return [f"{head}  {C['green']}✓ INSTALLED{C['off']} {ago(s['done'])}. It switches itself off:",
                "  remove the USB stick, then press the power button."]
    if s["last"]:
        mins = int((time.time() - s["started"]) / 60)
        quiet = time.time() - s["last"]
        line = f"{head}  {C['yellow']}● installing{C['off']} ({mins} min, {s['events']} steps): {s['activity'][:70]}"
        if quiet > 600:
            line += f"\n  {C['yellow']}quiet for {int(quiet // 60)} min: it may be stuck, or it switched off without reporting{C['off']}"
        return [line]
    return [f"{head}  {C['dim']}○ not heard from yet{C['off']}"]


def draw(ip):
    with lock:
        lines = [f"  {C['amber']}●{C['blue']}◯{C['off']}  {C['bold']}Binary Star · install watch{C['off']}   "
                 f"{C['dim']}{time.strftime('%H:%M:%S')}   this Mac: {ip or 'no network'}, listening on :{PORT}{C['off']}", ""]
        for b in state:
            if b in BOXES or state[b]["last"]:
                lines += box_lines(b) + [""]
        inst = net["installers"]
        if inst:
            lines.append(f"Installers on the network now: " +
                         ", ".join(f"{a} ({m})" for a, m in sorted(inst.items())))
        elif net["scanned"]:
            lines.append(f"{C['dim']}No installer on the network right now (scanned {ago(net['scanned'])}).{C['off']}")
        else:
            lines.append(f"{C['dim']}Scanning the home network…{C['off']}")
        lines += ["", f"{C['dim']}A box on Wi-Fi only may not appear until the install has its network."
                  f" Ctrl-C to stop.{C['off']}"]
    sys.stdout.write("\033[H\033[2J" + "\n".join(lines) + "\n")
    sys.stdout.flush()


def main():
    try:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Hook)
    except OSError:
        sys.exit(f"Port {PORT} is busy: is another watch window open?")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=scan_forever, daemon=True).start()
    fw = run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"])
    if "enabled" in fw:
        print("The macOS firewall is on. If it asks whether python3 may accept incoming "
              "connections, click Allow, or progress from the boxes can't reach this Mac.")
        time.sleep(4)
    try:
        while True:
            draw(net["ip"] or "…")
            time.sleep(2)
    except KeyboardInterrupt:
        print("\nStopped watching. The installs carry on by themselves.")


if __name__ == "__main__":
    main()
