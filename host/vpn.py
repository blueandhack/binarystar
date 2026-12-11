#!/usr/bin/env python3
"""Binary Star VPN: turns NordVPN for the chat page's tools on or off, and moves its tunnels (pollux).

The switch. The hub's VPN row (hub/hub.py) writes on or off to gateway/state/vpn; a systemd path unit
sees the change and runs `apply`, which starts the gateway with or without gateway/compose.vpn.yaml
(make vpn-apply). The hub gets no Docker socket for it: it only writes one word to one file.

  on   search, page reading and code (jupyter and open-terminal) each go out through their own
       NordVPN tunnel; Open WebUI looks names up through the page-reading one
  off  all of them use the home connection

No file, or no NORDVPN_PRIVATE_KEY in .env, is the same as make gateway always did: on when the key
is set. Switching recreates the tools and Open WebUI's resolver (gateway/resolver.py), not
Open WebUI: the chat page stays up, and web search, page reading and code are back in 10-30 s.

The moves. A timer runs `rotate` every 5 minutes. Each tunnel stays on its server for a random 1-3
hours; then, once its tool has been idle for 10 s (under 32 KiB through the tunnel), it reconnects,
and Gluetun picks another random server in NORDVPN_COUNTRY. A tool that is never idle is moved
anyway an hour after it was due (a request in flight then fails). The tunnels keep to different
cities, and every move goes to a new city: a move tries up to 5 servers for a city that is neither
the tunnel's own nor one the other two are in, and two tunnels that land in one city (at a start, or
when Gluetun reconnects on its own) are split up at the next run. If no such city comes up (a country
with few NordVPN cities), it keeps the last server it got, and a clash with another tunnel is tried
again an hour later. Each move is logged (journalctl -u bstar-vpn-rotate) and
kept in gateway/state/rotate/vpn.json, which the hub shows. The reconnect needs VPN_CONTROL_KEY from
.env (gateway/gluetun-auth.toml).

  sudo ./host/vpn.py install     # the path unit and the timer (once, on pollux; make vpn-switch)
  sudo ./host/vpn.py apply       # what the path unit runs: apply gateway/state/vpn now
  sudo ./host/vpn.py rotate      # what the timer runs: move the tunnels that are due
  sudo ./host/vpn.py uninstall   # remove the units (the VPN stays as it is)
"""
import fcntl
import json
import os
import pathlib
import random
import subprocess
import sys
import time
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"
LOG = STATE / "rotate" / "vpn.json"   # a subfolder: the path unit watches gateway/state, not below it
LOCK = "/run/bstar-vpn.lock"           # apply and rotate never run at once
WAIT_UP = 15 * 60          # how long a failed switch-on waits for the tunnels before giving up
TUNNELS = {                # container: (address, what goes through it), as in gateway/compose.vpn.yaml
    "vpn-search": ("10.77.10.53", "search"),
    "vpn-read": ("10.77.10.54", "page reading"),
    "vpn-code": ("10.77.10.55", "code"),
}
STAY = (60 * 60, 3 * 60 * 60)   # how long a tunnel stays on one server, picked at random in this range
# Idle: an agent's tool calls leave 10 s gaps while the model thinks, so moves land between them. An idle
# tunnel carries 0-400 bytes in 10 s, with a ~16 KiB spike when Gluetun checks its own health.
IDLE_FOR, IDLE_BYTES = 10, 32 * 1024
OVERDUE = 60 * 60          # move a tunnel this long after it was due even if its tool is busy
HISTORY = 20               # moves kept in vpn.json
SPLIT_TRIES = 5            # servers a move tries for a new city that no other tunnel is in
UNITS = {
    "bstar-vpn.service": """[Unit]
Description=Binary Star: VPN for the chat page's tools on or off (host/vpn.py)
After=docker.service

[Service]
Type=oneshot
TimeoutStartSec=30min
ExecStart=/usr/bin/python3 {script} apply
""",
    "bstar-vpn.path": """[Unit]
Description=Binary Star: watch the hub's VPN switch (gateway/state/vpn)

[Path]
PathChanged={state}
Unit=bstar-vpn.service

[Install]
WantedBy=paths.target
""",
    "bstar-vpn-rotate.service": """[Unit]
Description=Binary Star: move the chat tools' VPN tunnels to new servers when due (host/vpn.py)
After=docker.service

[Service]
Type=oneshot
TimeoutStartSec=15min
ExecStart=/usr/bin/python3 {script} rotate
""",
    "bstar-vpn-rotate.timer": """[Unit]
Description=Binary Star: check the chat tools' VPN tunnels every 5 minutes

[Timer]
OnBootSec=5min
OnUnitInactiveSec=5min
RandomizedDelaySec=30

[Install]
WantedBy=timers.target
""",
}


def want():
    try:
        return "off" if (STATE / "vpn").read_text().strip() == "off" else "on"
    except OSError:
        return "on"


def lock(wait=True):
    f = open(LOCK, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        f.close()
        return None
    return f


def health(name):
    r = subprocess.run(["docker", "inspect", "-f", "{{.State.Health.Status}}", name], capture_output=True, text=True)
    return r.stdout.strip()


def apply():
    held = lock()   # noqa: F841 (held until exit)
    # A click while this runs doesn't start the unit again: go round until the switch holds still.
    done, tries = None, 0
    while (w := want()) != done:
        tries += 1
        if tries > 5:
            sys.exit("vpn: gave up after 5 tries")
        print(f"vpn: applying {w}", flush=True)
        if subprocess.run(["make", "-C", str(REPO), "vpn-apply"]).returncode == 0:
            done = w
            continue
        if w != "on":
            sys.exit("vpn: switching off failed")
        # Most likely a tunnel wasn't up within its 90 s. Compose then leaves its tool stopped, which
        # is safe (nothing leaves home; the chat page's badge says VPN DOWN), and Gluetun keeps trying
        # servers. Wait for all three, then go round: make vpn-apply starts the tools.
        print("vpn: a tunnel isn't up yet; its tool stays stopped until it is", flush=True)
        end = time.time() + WAIT_UP
        while want() == "on" and any(health(n) != "healthy" for n in TUNNELS):
            if time.time() > end:
                sys.exit(f"vpn: the tunnels didn't come up in {WAIT_UP // 60} min; their tools stay stopped")
            time.sleep(10)


# ---- rotate ----------------------------------------------------------------------------------------

def env(name):
    for line in (REPO / ".env").read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def api(name, path, method="GET", body=None, key=""):
    req = urllib.request.Request(f"http://{TUNNELS[name][0]}:8000{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-API-Key": key})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def exit_of(name):
    """(ip, city, country) while the tunnel is up, else None."""
    try:
        if api(name, "/v1/vpn/status").get("status") != "running":
            return None
        ip = api(name, "/v1/publicip/ip")
        return (ip["public_ip"], ip.get("city") or "", ip.get("country") or "") if ip.get("public_ip") else None
    except Exception:
        return None


def tun_bytes(name):
    r = subprocess.run(["docker", "exec", name, "cat", "/proc/net/dev"], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if line.strip().startswith("tun0:"):
            f = line.split(":", 1)[1].split()
            return int(f[0]) + int(f[8])
    return None


def place(x):
    """Where an exit is, for keeping the tunnels apart: its city, or its address if it has none."""
    return x[1] or x[0]


def move(name, old, avoid, key):
    """Reconnect: Gluetun picks another random server. Up to SPLIT_TRIES tries for a new address in a
    city not in avoid."""
    new = None
    for _ in range(SPLIT_TRIES):
        api(name, "/v1/vpn/status", "PUT", {"status": "stopped"}, key)
        time.sleep(2)
        api(name, "/v1/vpn/status", "PUT", {"status": "running"}, key)
        end = time.time() + 120
        while time.time() < end:
            time.sleep(3)
            new = exit_of(name)
            if new and new[0] != old[0]:
                break
        if new and new[0] != old[0] and place(new) not in avoid:
            return new
    return new


def rotate():
    if want() != "on" or not env("NORDVPN_PRIVATE_KEY"):
        return
    held = lock(wait=False)   # noqa: F841 (held until exit)
    if not held:
        return print("vpn: switching right now; next time", flush=True)
    key = env("VPN_CONTROL_KEY")
    try:
        log = json.loads(LOG.read_text())
    except (OSError, ValueError):
        log = {}
    tunnels, moves, now = log.get("tunnels", {}), log.get("moves", []), time.time()
    exits = {n: exit_of(n) for n in TUNNELS}

    due = []
    for n, e in exits.items():
        if not e:
            tunnels.pop(n, None)      # down or starting: Gluetun reconnects on its own
            continue
        t = tunnels.get(n)
        if not t or t.get("ip") != e[0]:   # new, or it moved by itself (Gluetun's health check)
            t = tunnels[n] = {"ip": e[0], "city": e[1], "country": e[2], "since": now,
                              "due": now + random.uniform(*STAY)}
        same = [m for m, x in exits.items() if x and place(x) == place(e)]
        if len(same) > 1 and n != same[0] and t.get("crowded_until", 0) <= now:
            t["due"] = min(t["due"], now)     # two in one city: keep the first, move the other
        if now >= t["due"]:
            due.append(n)

    # idle: under IDLE_BYTES through the tunnel in IDLE_FOR seconds (all due tunnels measured at once)
    before = {n: tun_bytes(n) for n in due}
    if due:
        time.sleep(IDLE_FOR)
    for n in due:
        b, t = tun_bytes(n), tunnels[n]
        busy = before[n] is None or b is None or b - before[n] >= IDLE_BYTES
        if busy and now - t["due"] < OVERDUE:
            print(f"vpn: {n} is due but {TUNNELS[n][1]} is busy; next time", flush=True)
            continue
        if not key:
            print("vpn: VPN_CONTROL_KEY is not in .env; can't move the tunnels", flush=True)
            break
        old = exits[n]
        others = {place(x) for m, x in exits.items() if m != n and x}
        try:
            new = move(n, old, others | {place(old)}, key)   # a new city, and not another tunnel's
        except Exception as e:
            print(f"vpn: {n}: moving failed: {e}", flush=True)
            continue
        if not new:
            print(f"vpn: {n}: not back up after the move; Gluetun keeps trying", flush=True)
            tunnels.pop(n, None)
            continue
        stayed = int(time.time() - t["since"])
        exits[n] = new
        tunnels[n] = {"ip": new[0], "city": new[1], "country": new[2], "since": time.time(),
                      "due": time.time() + random.uniform(*STAY)}
        if place(new) in others:
            tunnels[n]["crowded_until"] = time.time() + STAY[0]
            print(f"vpn: {n}: no city free of the other tunnels in {SPLIT_TRIES} tries; again in an hour", flush=True)
        elif place(new) == place(old):
            print(f"vpn: {n}: no new city in {SPLIT_TRIES} tries; a new server in the same one", flush=True)
        moves.append({"t": int(time.time()), "tunnel": n, "from": old[1], "to": new[1],
                      "ip": new[0], "stayed": stayed, "busy": busy})
        print(f"vpn: {n} ({TUNNELS[n][1]}): {old[1]} {old[0]} -> {new[1]} {new[0]}, "
              f"after {stayed // 3600}h{stayed % 3600 // 60:02d}m{' (it was busy)' if busy else ''}", flush=True)

    LOG.parent.mkdir(exist_ok=True)
    tmp = LOG.with_suffix(".tmp")
    tmp.write_text(json.dumps({"tunnels": tunnels, "moves": moves[-HISTORY:], "checked": int(time.time())}))
    tmp.chmod(0o644)
    os.replace(tmp, LOG)


def install():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    (STATE / "rotate").mkdir(parents=True, exist_ok=True)
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(
            text.format(script=pathlib.Path(__file__).resolve(), state=STATE))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-vpn.path", "bstar-vpn-rotate.timer"], check=True)
    print(f"installed: the hub's VPN switch (now {want()}) and the tunnel moves every 1-3 h")


def uninstall():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    subprocess.run(["systemctl", "disable", "--now", "bstar-vpn.path", "bstar-vpn-rotate.timer"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    print("removed")


if __name__ == "__main__":
    fn = {"apply": apply, "rotate": rotate, "install": install,
          "uninstall": uninstall}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not fn:
        sys.exit(__doc__)
    fn()
