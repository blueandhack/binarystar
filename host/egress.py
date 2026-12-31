#!/usr/bin/env python3
"""Binary Star outside traffic: which app sends how much outside the home, and none for the apps that need none.

Runs as the bstar-egress service on both boxes (install: sudo ./host/egress.py install, or make egress).
It loads one nftables table of its own, inet bstar_egress, and touches no other rule.

  Blocked     the apps in LOCAL (model engines, speech, document reader, databases, exporters) reach the
              home network, the link and the tailnet, but nothing outside. A try is refused and counted.
  Counted     what every other app sends outside, by app and by the company that owns the address. Only
              what is sent, less each packet's headers, so the receipts of a big download hardly count.
  Not kept    where the apps in QUIET send (search, page reading, code, the chat page, the VPN): only their
              totals. Their destinations would be a list of the sites somebody visited, so they are never
              recorded, not even in memory. Nothing here looks inside a packet.

It writes ops/textfile/bstar_egress.prom every 15 s for Prometheus; Grafana's Network page shows it and
emails about it (ops/grafana/provisioning/alerting/outside.yaml). An address becomes a company through
iptoasn.com's table, fetched whole once a month, so no address is ever looked up outside.

If the service stops, the rules stay as they were: a blocked app stays blocked at its address. Limits: a
name lookup that Docker makes for a container is not the container's traffic, and what leaves through the
VPN shows as the VPN's.

  sudo ./host/egress.py install     # the service, now and at every boot
  sudo ./host/egress.py uninstall   # remove it and its rules: nothing blocked or counted
  ./host/egress.py                  # what each app has sent outside, and what was refused
"""
import array
import bisect
import collections
import fnmatch
import gzip
import ipaddress
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO / "ops" / "textfile" / "bstar_egress.prom"
STATE = pathlib.Path("/var/lib/bstar-egress")
ASN_URL = "https://iptoasn.com/data/ip2asn-combined.tsv.gz"
EVERY, REFRESH, ASN_DAYS = 15, 300, 30
HEADERS = 52            # IPv4 + TCP with timestamps: what a packet carries besides its data

# Never outside. Names as docker ps shows them.
LOCAL = ["llm", "halogen-ctl", "litellm", "litellm-db", "docling", "kokoro", "stt", "videos", "approvals",
         "filereader", "prometheus", "binarystar-cluster", "binarystar-rpc", "bstar-exporter",
         "bstar-nas-exporter", "node-exporter"]
# Outside, but only their totals are kept.
QUIET = ["searxng", "playwright", "jupyter", "open-terminal", "open-webui", "resolver", "vpn-*", "tunnel-*"]
# Outside as part of their job. Any other container that sends something outside is reported as unlisted.
KNOWN = ["assistant", "grafana", "clamav", "hub", "fetcher"]
# Programs of the box itself, by cgroup; the last two take what the ones before didn't.
SERVICES = [("tailscale", "system.slice/tailscaled.service"), ("docker downloads", "system.slice/docker.service"),
            ("logged-in user", "user.slice"), ("system", "system.slice")]
NOT_KEPT = "not recorded"

PRIVATE4 = ["0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
            "192.168.0.0/16", "224.0.0.0/3"]
PRIVATE6 = ["::/127", "fc00::/7", "fe80::/10", "ff00::/8"]

UNIT = """[Unit]
Description=Binary Star: count what each app sends outside, and block those that need nothing (host/egress.py)
After=docker.service network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 -u {script} run
Restart=always
RestartSec=5
StateDirectory=bstar-egress

[Install]
WantedBy=multi-user.target
"""


def listed(name, patterns):
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def run(*cmd, stdin=None):
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True, check=True, timeout=30).stdout


def slug(name):
    return re.sub(r"[^a-z0-9]", "_", name.lower())


# ------------------------------------------------------------ who is who
def containers(inspected, cgroup_of):
    """([(name, [addresses])] on Docker's networks, [(name, cgroup)] on the box's own network)."""
    bridged, host = [], []
    for c in inspected:
        name, mode = c["Name"].lstrip("/"), c["HostConfig"]["NetworkMode"]
        if mode == "host":
            cg = cgroup_of(c["State"]["Pid"])
            if cg:
                host.append((name, cg))
        elif not mode.startswith("container:"):      # one that shares another's network counts as that one
            ips = [n["IPAddress"] for n in c["NetworkSettings"]["Networks"].values() if n.get("IPAddress")]
            if ips:
                bridged.append((name, ips))
    return bridged, host


def cgroup_of(pid):
    try:
        return pathlib.Path(f"/proc/{pid}/cgroup").read_text().strip().split("::", 1)[1].lstrip("/")
    except (OSError, IndexError):
        return None


def running():
    ids = run("docker", "ps", "-q").split()
    if not ids:
        return [], []
    # One that stopped in between makes inspect fail, but it still prints the others
    r = subprocess.run(["docker", "inspect", *ids], capture_output=True, text=True, timeout=30)
    return containers(json.loads(r.stdout or "[]"), cgroup_of)


def home6():
    """This home's own IPv6 networks: public addresses, but on this side of the router."""
    nets = []
    for r in json.loads(run("ip", "-6", "-j", "route", "show")):
        dst = r.get("dst", "")
        if "/" in dst and "dev" in r and ipaddress.ip_network(dst).is_global:
            nets.append(dst)
    return sorted(set(nets))


# ------------------------------------------------------------ the rules
def merged(nets):
    return [str(n) for n in ipaddress.collapse_addresses(ipaddress.ip_network(n) for n in nets)]


def rules(bridged, host, own6=()):
    """The nftables script. Loaded in one step; the sets that count keep their numbers."""
    T = "inet bstar_egress"
    count = "flags dynamic,timeout; timeout 1h; size 65535; counter;"
    local = [ip for n, ips in bridged if listed(n, LOCAL) for ip in ips]
    quiet = [ip for n, ips in bridged if listed(n, QUIET) for ip in ips]
    apps = [(n, cg) for n, cg in host] + SERVICES
    out = [f"table {T} {{",
           "  set home4 { type ipv4_addr; flags interval; }", "  set home6 { type ipv6_addr; flags interval; }",
           "  set local4 { type ipv4_addr; }", "  set quiet4 { type ipv4_addr; }",
           "  set refused { type ipv4_addr; flags dynamic; size 4096; counter; }",
           f"  set total {{ type ipv4_addr; {count} }}",
           f"  set pairs {{ type ipv4_addr . ipv4_addr; {count} }}"]
    for n, _ in apps:
        if listed(n, LOCAL):
            out.append(f"  counter r_{slug(n)} {{ }}")
        else:
            out += [f"  set h4_{slug(n)} {{ type ipv4_addr; {count} }}", f"  set h6_{slug(n)} {{ type ipv6_addr; {count} }}"]
    out += ["  chain apps { }",
            "  chain passing { type filter hook forward priority -10; policy accept; }",
            "  chain leaving { type filter hook output priority -10; policy accept; }", "}"]
    out += [f"flush chain {T} {c}" for c in ("apps", "passing", "leaving")]
    for name, items in (("home4", merged(PRIVATE4)), ("home6", merged([*PRIVATE6, *own6])),
                        ("local4", sorted(set(local))), ("quiet4", sorted(set(quiet)))):
        out.append(f"flush set {T} {name}")
        if items:
            out.append(f"add element {T} {name} {{ {', '.join(items)} }}")
    rule = lambda chain, r: out.append(f"add rule {T} {chain} {r}")
    rule("passing", 'iifname "docker0" jump apps')
    rule("passing", 'iifname "br-*" jump apps')
    rule("apps", "ip daddr @home4 return")
    rule("apps", "ip saddr @local4 update @refused { ip saddr } reject with icmpx admin-prohibited")
    rule("apps", "ip saddr @quiet4 update @total { ip saddr } return")
    rule("apps", "update @pairs { ip saddr . ip daddr }")
    rule("leaving", 'oifname "lo" return')
    rule("leaving", "ip daddr @home4 return")
    rule("leaving", "ip6 daddr @home6 return")
    for n, cg in apps:
        who = f'socket cgroupv2 level {cg.count("/") + 1} "{cg}"'
        if listed(n, LOCAL):
            rule("leaving", f"{who} counter name r_{slug(n)} reject with icmpx admin-prohibited")
        else:
            rule("leaving", f"{who} update @h4_{slug(n)} {{ ip daddr }} return")
            rule("leaving", f"{who} update @h6_{slug(n)} {{ ip6 daddr }} return")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------ whose address
class Companies:
    """An address's company, from iptoasn.com's whole table kept on this box."""

    def __init__(self, path):
        self.path = path
        self.names, self.v = [], {4: (array.array("Q"), array.array("Q"), array.array("I")),
                                  6: (array.array("Q"), array.array("Q"), array.array("I"))}

    def load(self, lines):
        ids, names = {}, []
        v = {k: (array.array("Q"), array.array("Q"), array.array("I")) for k in (4, 6)}
        for line in lines:
            f = line.rstrip("\n").split("\t")
            if len(f) < 5 or f[2] == "0":
                continue
            a, b = ipaddress.ip_address(f[0]), ipaddress.ip_address(f[1])
            shift = 64 if a.version == 6 else 0      # the network half is enough for IPv6
            if f[4] not in ids:
                ids[f[4]] = len(names)
                names.append(f[4])
            s, e, n = v[a.version]
            s.append(int(a) >> shift), e.append(int(b) >> shift), n.append(ids[f[4]])
        self.names, self.v = names, v

    def refresh(self):
        try:
            fresh = time.time() - self.path.stat().st_mtime < ASN_DAYS * 86400
        except OSError:
            fresh = False
        if not fresh:
            try:
                with urllib.request.urlopen(urllib.request.Request(ASN_URL, headers={"User-Agent": "curl/8"}), timeout=60) as r:
                    data = r.read(64 * 2**20)
                gzip.decompress(data)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(self.path)
                self.names = []
            except Exception as e:
                print("company table not fetched:", type(e).__name__, flush=True)
        if not self.names and self.path.exists():
            with gzip.open(self.path, "rt", encoding="utf-8", errors="replace") as f:
                self.load(f)

    def of(self, addr):
        a = ipaddress.ip_address(addr)
        x = int(a) >> (64 if a.version == 6 else 0)
        starts, ends, names = self.v[a.version]
        i = bisect.bisect_right(starts, x) - 1
        return self.names[names[i]][:60] if i >= 0 and ends[i] >= x else "unknown"


# ------------------------------------------------------------ counting
def elements(listing):
    """{set: {key: (packets, bytes)}}, {counter: packets} from nft -j list table."""
    sets, counters = collections.defaultdict(dict), {}
    for o in listing.get("nftables", []):
        if "counter" in o:
            counters[o["counter"]["name"]] = o["counter"]["packets"]
        for e in o.get("set", {}).get("elem", []):
            e = e.get("elem") if isinstance(e, dict) else None
            if e and "counter" in e:
                val = e["val"]
                key = tuple(val["concat"]) if isinstance(val, dict) else val
                sets[o["set"]["name"]][key] = (e["counter"]["packets"], e["counter"]["bytes"])
    return sets, counters


class Ledger:
    """Running totals, from counters that start again when an entry expires or an address changes hands."""

    def __init__(self, saved=None):
        saved = saved or {}
        self.sent = collections.Counter({tuple(k): v for k, v in saved.get("sent", [])})
        self.refused = collections.Counter(dict(saved.get("refused", [])))
        self.last = None                 # the first reading is only a starting point

    def saved(self):
        return {"sent": [[list(k), v] for k, v in self.sent.items()], "refused": list(self.refused.items())}

    def take(self, sets, counters, names, slugs, company):
        now = {(s, k): v for s, ks in sets.items() for k, v in ks.items()}
        now.update({("counter", k): (v, 0) for k, v in counters.items()})
        last, self.last = self.last, now
        if last is None:
            return
        for (s, k), (p, b) in now.items():
            p0, b0 = last.get((s, k), (0, 0))
            if p < p0 or b < b0:
                p0 = b0 = 0
            p, b = p - p0, b - b0
            if not p:
                continue
            data = max(0, b - HEADERS * p)
            if s == "counter":
                self.refused[slugs.get(k[2:], k[2:])] += p
            elif s == "refused":
                self.refused[names.get(k, "stopped container")] += p
            elif s == "total":
                self.sent[names.get(k, "stopped container"), NOT_KEPT] += data
            elif s == "pairs":                      # an address with no container: Docker building an image
                self.sent[names.get(k[0], "image build"), company(k[1])] += data
            elif s[:3] in ("h4_", "h6_"):
                self.sent[slugs.get(s[3:], s[3:]), company(k)] += data


def esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def textfile(ledger, names, now):
    out = ["# HELP bstar_outside_sent_bytes_total Data an app sent outside the home, by the company that got it",
           "# TYPE bstar_outside_sent_bytes_total counter"]
    out += [f'bstar_outside_sent_bytes_total{{app="{esc(a)}",to="{esc(t)}"}} {v}' for (a, t), v in sorted(ledger.sent.items())]
    out += ["# HELP bstar_outside_refused_total Packets refused to an app that must stay at home",
            "# TYPE bstar_outside_refused_total counter"]
    out += [f'bstar_outside_refused_total{{app="{esc(n)}"}} {ledger.refused[n]}'
            for n in sorted({n for n in names if listed(n, LOCAL)} | set(ledger.refused))]
    out += ["# HELP bstar_outside_unlisted 1 for a running container that host/egress.py has no rule for",
            "# TYPE bstar_outside_unlisted gauge"]
    out += [f'bstar_outside_unlisted{{app="{esc(n)}"}} 1' for n in sorted(names) if not listed(n, LOCAL + QUIET + KNOWN)]
    out += ["# HELP bstar_outside_last_run_seconds When this was measured", "# TYPE bstar_outside_last_run_seconds gauge",
            f"bstar_outside_last_run_seconds {int(now)}"]
    return "\n".join(out) + "\n"


def write(path, text, mode=0o644):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.chmod(mode)
    tmp.replace(path)


# ------------------------------------------------------------ the service
def watch_docker(changed):
    while True:                                   # a container's address changes when it starts
        try:
            p = subprocess.Popen(["docker", "events", "--format", "{{.Action}}", "--filter", "event=start",
                                  "--filter", "event=connect"], stdout=subprocess.PIPE, text=True)
            changed.set()
            for _ in p.stdout:
                changed.set()
            p.wait()
        except OSError:
            pass
        time.sleep(2)


def service():
    companies = Companies(STATE / "ip2asn.tsv.gz")
    book = STATE / "totals.json"
    try:
        ledger = Ledger(json.loads(book.read_text()))
    except (OSError, ValueError):
        ledger = Ledger()
    changed, names, slugs, applied = threading.Event(), {}, {}, None
    save = lambda: write(book, json.dumps(ledger.saved()), 0o600)
    signal.signal(signal.SIGTERM, lambda *_: (save(), os._exit(0)))
    threading.Thread(target=watch_docker, args=(changed,), daemon=True).start()
    threading.Thread(target=companies.refresh, daemon=True).start()   # the block doesn't wait for it
    checked = tried = time.monotonic()
    first = True
    while True:
        due = changed.wait(0 if first else EVERY)
        changed.clear()
        try:
            if not first:                         # count under the old names before they change
                sets, counters = elements(json.loads(run("nft", "-j", "list", "table", "inet", "bstar_egress")))
                ledger.take(sets, counters, names, slugs, companies.of)
            if first or due or time.monotonic() - checked > REFRESH:
                bridged, host = running()
                script = rules(bridged, host, home6())
                if script != applied or time.monotonic() - checked > REFRESH:
                    run("nft", "-f", "-", stdin=script)
                    applied, checked = script, time.monotonic()
                names = {ip: n for n, ips in bridged for ip in ips}
                slugs = {slug(n): n for n, _ in [*host, *SERVICES]}
                first = False
            write(OUT, textfile(ledger, set(names.values()) | {n for n, _ in host}, time.time()))
            save()
            if time.monotonic() - tried > (86400 if companies.names else 3600):
                tried = time.monotonic()
                threading.Thread(target=companies.refresh, daemon=True).start()
        except (subprocess.SubprocessError, OSError, ValueError, KeyError) as e:
            applied = None
            print("egress:", type(e).__name__, (getattr(e, "stderr", "") or str(e))[:300], flush=True)
            changed.set()                         # and load the rules again
            time.sleep(5)


def show():
    try:
        lines = OUT.read_text().splitlines()
    except OSError:
        sys.exit("nothing measured yet: sudo ./host/egress.py install")
    sent, refused = [], []
    for line in lines:
        m = re.match(r'bstar_outside_(sent_bytes|refused)_total\{app="(.*?)"(?:,to="(.*)")?\} (\d+)', line)
        if m:
            (sent if m[1] == "sent_bytes" else refused).append((int(m[4]), m[2], m[3]))
    print("sent outside since it was installed")
    for v, app, to in sorted(sent, reverse=True)[:40]:
        print(f"  {v / 1024:11,.1f} KiB  {app:18} {to}")
    print("blocked from outside (packets refused)")
    for v, app, _ in sorted(refused, key=lambda r: (-r[0], r[1])):
        print(f"  {v:9}      {app}")


def install():
    pathlib.Path("/etc/systemd/system/bstar-egress.service").write_text(UNIT.format(script=pathlib.Path(__file__).resolve()))
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "bstar-egress.service")
    run("systemctl", "restart", "bstar-egress.service")
    print("installed: counting what goes outside, and blocking the apps that need nothing there")


def uninstall():
    subprocess.run(["systemctl", "disable", "--now", "bstar-egress.service"])
    subprocess.run(["nft", "delete", "table", "inet", "bstar_egress"])
    pathlib.Path("/etc/systemd/system/bstar-egress.service").unlink(missing_ok=True)
    run("systemctl", "daemon-reload")
    OUT.unlink(missing_ok=True)
    print("removed: nothing is blocked or counted")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    fn = {"run": service, "show": show, "install": install, "uninstall": uninstall}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    if cmd != "show" and os.geteuid() != 0:
        sys.exit("run with sudo")
    fn()
