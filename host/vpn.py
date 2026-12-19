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

The moves. Four Gluetun tunnels carry the three tools' traffic (gateway/compose.vpn.yaml): three in use,
one per tool, and a spare. A timer runs `rotate` every 2 minutes. Each tool stays on its tunnel's server
for a random 1-3 hours; then the spare reconnects, and Gluetun picks another random server in
NORDVPN_COUNTRY, until it lands in a city none of the tools is in (up to 5 servers; retries cost
nothing, since no traffic uses the spare). Only then does the tool move to it (vpn-net.sh use): new
connections take the new tunnel at once, and open ones finish on the old one, so a move interrupts
nothing, busy or not. The old tunnel becomes the spare once nothing is left on it (or after 15
minutes), so moves happen one at a time. A tool whose tunnel is down (Gluetun reconnecting by itself)
moves to the spare at the next run, without waiting for it to drain. Two tools that land in one city
(at a start, or when Gluetun reconnects by itself) are split up at the next run. If no free city comes
up (a country with few NordVPN cities), the tool moves to the last server the spare got, and a clash
with another tool is tried again an hour later. Each move is logged (journalctl -u bstar-vpn-rotate)
and kept in gateway/state/rotate/vpn.json, which the hub shows; gateway/state/rotate/routes keeps
which tunnel each tool uses, for when its network restarts. The reconnect needs VPN_CONTROL_KEY from
.env (gateway/gluetun-auth.toml).

  sudo ./host/vpn.py install     # the path unit and the timer (once, on pollux; make vpn-switch)
  sudo ./host/vpn.py apply       # what the path unit runs: apply gateway/state/vpn now
  sudo ./host/vpn.py rotate      # what the timer runs: move the tools that are due
  sudo ./host/vpn.py uninstall   # remove the units (the VPN stays as it is)

The private exit (gateway/compose.private.yaml): a fifth tunnel, to your own WireGuard server, for the
sites on its list. It never moves, so rotate leaves it alone. private-exit reads that server's
WireGuard file (one made for pollux, not another device's) and keeps its keys and endpoint in .env:

  ./host/vpn.py private-exit < pollux.conf     # make private-exit < pollux.conf, which also restarts
  ./host/vpn.py private-exit --remove          # empties them: no private exit
"""
import fcntl
import ipaddress
import json
import os
import pathlib
import random
import re
import socket
import subprocess
import sys
import time
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"
LOG = STATE / "rotate" / "vpn.json"
LOCK = "/run/bstar-vpn.lock"           # apply and rotate never run at once
WAIT_UP = 15 * 60          # how long a failed switch-on waits for the tunnels before giving up
ROUTES = STATE / "rotate" / "routes"   # tool -> tunnel, read by gateway/vpn-net.sh when it starts
TOOLS = {                  # a tool's network (gateway/vpn-net.sh): (address, what goes through it)
    "vpn-search": ("10.77.10.53", "search"),
    "vpn-read": ("10.77.10.54", "page reading"),
    "vpn-code": ("10.77.10.55", "code"),
}
TUNNELS = {                # tunnel: (control server, address on the link network), as in compose.vpn.yaml
    "tunnel-1": ("10.77.10.56", "10.77.11.11"),
    "tunnel-2": ("10.77.10.57", "10.77.11.12"),
    "tunnel-3": ("10.77.10.58", "10.77.11.13"),
    "tunnel-4": ("10.77.10.59", "10.77.11.14"),
}
STAY = (60 * 60, 3 * 60 * 60)   # how long a tool stays on one server, picked at random in this range
DRAIN = 15 * 60            # how long a tunnel a tool left keeps its open connections before it is the spare
HISTORY = 20               # moves kept in vpn.json
SPLIT_TRIES = 5            # servers the spare tries for a city that no tool is in
UNITS = {
    "bstar-vpn.service": """[Unit]
Description=Binary Star: VPN for the chat page's tools on or off (host/vpn.py)
After=docker.service
# apply does nothing when the tunnels already match the switch, so quick flips never stop it
StartLimitIntervalSec=0

[Service]
Type=oneshot
TimeoutStartSec=30min
ExecStart=/usr/bin/python3 {script} apply
""",
    "bstar-vpn.path": """[Unit]
Description=Binary Star: watch the hub's VPN switch (gateway/state/vpn)

[Path]
# the switch file alone: the folder also holds the Upgrades list, whose writes came in bursts
# and tripped the start limit. The hub's rename onto vpn still fires it.
PathChanged={state}/vpn
Unit=bstar-vpn.service

[Install]
WantedBy=paths.target
""",
    "bstar-vpn-rotate.service": """[Unit]
Description=Binary Star: move the chat tools to new VPN servers when due (host/vpn.py)
After=docker.service

[Service]
Type=oneshot
TimeoutStartSec=15min
ExecStart=/usr/bin/python3 {script} rotate
""",
    "bstar-vpn-rotate.timer": """[Unit]
Description=Binary Star: check the chat tools' VPN tunnels every 2 minutes

[Timer]
OnBootSec=5min
OnUnitInactiveSec=2min
RandomizedDelaySec=20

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
        # servers. Wait for the three tools' networks (each healthy once its tunnel is up), then go
        # round: make vpn-apply starts the tools.
        print("vpn: a tunnel isn't up yet; its tool stays stopped until it is", flush=True)
        end = time.time() + WAIT_UP
        while want() == "on" and any(health(n) != "healthy" for n in TOOLS):
            if time.time() > end:
                sys.exit(f"vpn: the tunnels didn't come up in {WAIT_UP // 60} min; their tools stay stopped")
            time.sleep(10)


# ---- rotate ----------------------------------------------------------------------------------------

def env(name):
    for line in (REPO / ".env").read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def api(addr, path, method="GET", body=None, key=""):
    req = urllib.request.Request(f"http://{addr}:8000{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-API-Key": key})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def exit_of(tunnel):
    """(ip, city, country) while the tunnel is up, else None."""
    addr = TUNNELS[tunnel][0]
    try:
        if api(addr, "/v1/vpn/status").get("status") != "running":
            return None
        ip = api(addr, "/v1/publicip/ip")
        return (ip["public_ip"], ip.get("city") or "", ip.get("country") or "") if ip.get("public_ip") else None
    except Exception:
        return None


def net(tool, *args):
    """Run gateway/vpn-net.sh in a tool's network; its output, or None if that failed."""
    r = subprocess.run(["docker", "exec", tool, "vpn-net.sh", *args], capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else None


def tunnel_at(link):
    return next((t for t, (_, l) in TUNNELS.items() if l == link), None)


def place(x):
    """Where an exit is, for keeping the tools apart: its city, or its address if it has none."""
    return x[1] or x[0]


def connect(tunnel, avoid, key):
    """Reconnect the spare: Gluetun picks another random server. Up to SPLIT_TRIES tries for one in a
    city not in avoid; the last server it got if none is, None if it doesn't come back up."""
    addr, old, new = TUNNELS[tunnel][0], exit_of(tunnel), None
    for _ in range(SPLIT_TRIES):
        api(addr, "/v1/vpn/status", "PUT", {"status": "stopped"}, key)
        time.sleep(2)
        api(addr, "/v1/vpn/status", "PUT", {"status": "running"}, key)
        end, new = time.time() + 120, None
        while time.time() < end:
            time.sleep(3)
            x = exit_of(tunnel)
            if x and (not old or x[0] != old[0]):
                new = x
                break
        if new and place(new) not in avoid:
            return new
        old = new or old
    return new


def save_routes(uses):
    tmp = ROUTES.with_suffix(".tmp")
    tmp.write_text("".join(f"{n} {TUNNELS[t][1]}\n" for n, t in uses.items()))
    tmp.chmod(0o644)
    os.replace(tmp, ROUTES)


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
    tools, moves, now = log.get("tunnels", {}), log.get("moves", []), time.time()
    draining = log.get("draining", {})       # tunnel a tool left -> {"tool", "since"}
    uses = {n: tunnel_at(net(n, "current")) for n in TOOLS}
    if not all(uses.values()):
        return print("vpn: a tool's network isn't running (switching, or make gateway); next time", flush=True)
    exits = {t: exit_of(t) for t in TUNNELS}
    LOG.parent.mkdir(exist_ok=True)
    save_routes(uses)

    # A tunnel a tool left is the spare once its open connections have ended (or after DRAIN).
    for t, d in list(draining.items()):
        left = net(d["tool"], "count", TUNNELS[t][1])
        if t in uses.values() or left in (None, "0") or now - d["since"] > DRAIN:
            draining.pop(t)
    spares = [t for t in TUNNELS if t not in uses.values() and t not in draining]

    due = []
    for n, t in uses.items():
        e = exits[t]
        if not e:                         # down: Gluetun reconnects by itself; the spare is quicker
            tools.pop(n, None)
            due.insert(0, (n, "its tunnel is down"))
            continue
        r = tools.get(n)
        if not r or r.get("ip") != e[0] or r.get("via") != t:   # new, or it moved by itself
            r = tools[n] = {"ip": e[0], "city": e[1], "country": e[2], "via": t, "since": now,
                            "due": now + random.uniform(*STAY)}
        same = [m for m, u in uses.items() if exits[u] and place(exits[u]) == place(e)]
        if len(same) > 1 and n != same[0] and r.get("crowded_until", 0) <= now:
            due.append((n, f"it shares {place(e)} with {same[0]}"))    # keep the first, move the other
        elif list(uses.values()).count(t) > 1 and n != next(m for m in uses if uses[m] == t):
            due.append((n, f"it shares {t}"))
        elif now >= r["due"]:
            due.append((n, "due"))

    for n, why in due:
        if not spares and why == "its tunnel is down" and draining:
            spares.append(min(draining, key=lambda t: draining[t]["since"]))   # cut its last connections short
            draining.pop(spares[-1])
        if not spares:
            print(f"vpn: {n} is due ({why}); the spare still carries open connections; next time", flush=True)
            continue
        if not key:
            print("vpn: VPN_CONTROL_KEY is not in .env; can't move the tools", flush=True)
            break
        s, old_t = spares.pop(0), uses[n]
        old = exits[old_t]
        others = {place(exits[u]) for m, u in uses.items() if m != n and exits[u]}
        try:
            new = connect(s, others | ({place(old)} if old else set()), key)   # a new city, not another tool's
        except Exception as e:
            print(f"vpn: {n}: connecting {s} failed: {e}", flush=True)
            continue
        if not new:
            print(f"vpn: {n}: {s} didn't come up on a new server; Gluetun keeps trying; {n} stays", flush=True)
            continue
        if net(n, "use", TUNNELS[s][1]) is None:
            print(f"vpn: {n}: moving to {s} failed", flush=True)
            spares.insert(0, s)
            continue
        uses[n], exits[s] = s, new
        save_routes(uses)
        draining[old_t] = {"tool": n, "since": time.time()}
        stayed = int(time.time() - (tools.get(n) or {}).get("since", time.time()))
        tools[n] = {"ip": new[0], "city": new[1], "country": new[2], "via": s, "since": time.time(),
                    "due": time.time() + random.uniform(*STAY)}
        if place(new) in others:
            tools[n]["crowded_until"] = time.time() + STAY[0]
            print(f"vpn: {n}: no city free of the other tools in {SPLIT_TRIES} tries; again in an hour", flush=True)
        elif old and place(new) == place(old):
            print(f"vpn: {n}: no new city in {SPLIT_TRIES} tries; a new server in the same one", flush=True)
        moves.append({"t": int(time.time()), "tunnel": n, "from": old[1] if old else "down", "to": new[1],
                      "ip": new[0], "stayed": stayed, "via": s})
        print(f"vpn: {n} ({TOOLS[n][1]}): {old[1] + ' ' + old[0] if old else 'down'} -> {new[1]} {new[0]}, "
              f"{old_t} -> {s}, after {stayed // 3600}h{stayed % 3600 // 60:02d}m ({why})", flush=True)

    pool = {t: {"use": next((m for m, u in uses.items() if u == t), "draining" if t in draining else "spare"),
                **({"ip": exits[t][0], "city": exits[t][1], "country": exits[t][2]} if exits[t] else {})}
            for t in TUNNELS}
    tmp = LOG.with_suffix(".tmp")
    tmp.write_text(json.dumps({"tunnels": tools, "pool": pool, "draining": draining,
                               "moves": moves[-HISTORY:], "checked": int(time.time())}))
    tmp.chmod(0o644)
    os.replace(tmp, LOG)


# ---- the private exit ------------------------------------------------------------------------------

PRIVATE_EXIT = ("PRIVATE_EXIT_PRIVATE_KEY", "PRIVATE_EXIT_PRESHARED_KEY", "PRIVATE_EXIT_PUBLIC_KEY",
                "PRIVATE_EXIT_ENDPOINT_IP", "PRIVATE_EXIT_ENDPOINT_PORT", "PRIVATE_EXIT_ADDRESS")
WG_KEY = re.compile(r"^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw480]=$")


def wireguard_file(text):
    """A wg-quick file's values for Gluetun, checked; never prints a key."""
    conf, part = {}, None
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if re.fullmatch(r"\[\w+\]", line):
            part = line[1:-1].lower()
            if part == "peer" and "peer" in conf:
                sys.exit("private-exit: the file has more than one [Peer]; give it one made for pollux")
            conf.setdefault(part, {})
        elif "=" in line and part:
            k, v = line.split("=", 1)
            conf[part][k.strip().lower()] = v.strip()
    i, p = conf.get("interface", {}), conf.get("peer", {})
    for name, v in (("PrivateKey", i.get("privatekey")), ("the [Peer]'s PublicKey", p.get("publickey"))):
        if not WG_KEY.match(v or ""):
            sys.exit(f"private-exit: no valid {name} in the file")
    psk = p.get("presharedkey", "")
    if psk and not WG_KEY.match(psk):
        sys.exit("private-exit: the PresharedKey isn't a WireGuard key")
    # IPv4 only: the tools' networks have IPv6 off
    addrs = [a.strip() for a in i.get("address", "").split(",") if a.strip() and ":" not in a]
    try:
        addrs = [str(ipaddress.ip_interface(a)) for a in addrs]
    except ValueError as e:
        sys.exit(f"private-exit: Address: {e}")
    if not addrs:
        sys.exit("private-exit: the [Interface] has no IPv4 Address")
    host, _, port = p.get("endpoint", "").rpartition(":")
    if not host or not port.isdigit() or host.startswith("["):
        sys.exit("private-exit: the [Peer] needs an Endpoint of the form host:port (IPv4)")
    try:
        ip = str(ipaddress.IPv4Address(host))
    except ValueError:      # a name: Gluetun takes an address, so look it up now
        try:
            ip = socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
        except OSError as e:
            sys.exit(f"private-exit: can't look up {host}: {e}")
        print(f"private-exit: {host} is {ip} now; run this again if that changes")
    allowed = [a.strip() for a in p.get("allowedips", "").split(",")]
    if "0.0.0.0/0" not in allowed:
        sys.exit("private-exit: the [Peer]'s AllowedIPs must include 0.0.0.0/0, so the web can go through it")
    return {"PRIVATE_EXIT_PRIVATE_KEY": i["privatekey"], "PRIVATE_EXIT_PRESHARED_KEY": psk,
            "PRIVATE_EXIT_PUBLIC_KEY": p["publickey"], "PRIVATE_EXIT_ENDPOINT_IP": ip,
            "PRIVATE_EXIT_ENDPOINT_PORT": port, "PRIVATE_EXIT_ADDRESS": ",".join(addrs)}


def private_exit():
    if "--remove" in sys.argv[2:]:
        values = dict.fromkeys(PRIVATE_EXIT, "")
    elif sys.stdin.isatty():
        sys.exit("private-exit: give it your server's WireGuard file for pollux: make private-exit < pollux.conf")
    else:
        values = wireguard_file(sys.stdin.read())
    path = REPO / ".env"
    text = path.read_text() if path.exists() else ""
    for k, v in values.items():
        line = f"{k}={v}"
        if re.search(rf"(?m)^{k}=.*$", text):
            text = re.sub(rf"(?m)^{k}=.*$", lambda m: line, text)
        else:
            text += ("" if text.endswith("\n") or not text else "\n") + line + "\n"
    tmp = path.with_name(".env.tmp")
    tmp.write_text(text)
    if path.exists():
        os.chmod(tmp, path.stat().st_mode & 0o777)
    os.replace(tmp, path)
    (STATE / "private-exit").mkdir(parents=True, exist_ok=True)
    if values["PRIVATE_EXIT_PRIVATE_KEY"]:
        print(f"private-exit: saved in .env: endpoint {values['PRIVATE_EXIT_ENDPOINT_IP']}:"
              f"{values['PRIVATE_EXIT_ENDPOINT_PORT']}, address {values['PRIVATE_EXIT_ADDRESS']}, "
              f"{'a' if values['PRIVATE_EXIT_PRESHARED_KEY'] else 'no'} preshared key (the keys are not shown)")
    else:
        print("private-exit: removed from .env; the listed sites go through NordVPN again")


def install():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    (STATE / "rotate").mkdir(parents=True, exist_ok=True)
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(
            text.format(script=pathlib.Path(__file__).resolve(), state=STATE))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-vpn.path", "bstar-vpn-rotate.timer"], check=True)
    print(f"installed: the hub's VPN switch (now {want()}) and the tools' moves every 1-3 h")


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
          "uninstall": uninstall, "private-exit": private_exit}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not fn:
        sys.exit(__doc__)
    fn()
