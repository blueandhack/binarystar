#!/usr/bin/env python3
"""Binary Star automatic updates: Docker and Tailscale, installed at night while nobody uses the boxes.

Ubuntu's unattended-upgrades installs Ubuntu's own updates every morning, but nothing from other
repositories. This installs what the boxes take from outside Ubuntu: Docker (download.docker.com:
docker-ce, containerd.io, the CLI and its plugins) and Tailscale (pkgs.tailscale.com). Upgrading
Docker restarts every container and upgrading Tailscale drops the tailnet for a few seconds, so:

  when    every night from 05:00 (bstar-autoupdate.timer): after the backup, before
          unattended-upgrades and the Sunday image cleanup (06:30). While the boxes are busy it
          tries again every 5 minutes, for 75 minutes, then waits for the next night. A night
          missed while the box was off is not made up.
  quiet   no request running on either box's llama-swap (pollux's gateway carries castor's chats
          too), no download or NAS copy on this box's Models page or the other box's, no cluster
          run, none of the backup, the vulnerability scan or the image cleanup running, and no
          container on this box that the lab didn't start (a test someone runs with docker run).
          Quiet twice, 30 s apart.
  order   castor goes first. pollux takes a version only once castor has run that same version
          for a day (read from castor's node_exporter over the link), and not while castor's
          automatic updates are stopped. A bad release reaches one box, not both.
  check   afterwards, everything that worked before must work again within 10 minutes: Docker,
          Tailscale, the hub, llama-swap, the firewall table, and every container that was running
          with a restart policy (healthy, where it has a health check). Containers started on
          demand (Halogen's engine, Gufo) are not expected back. If anything fails, automatic
          updates stop on this box (and, for castor, on pollux too) until you look: Grafana emails,
          and `sudo ./host/autoupdate.py release` starts them again.

apt keeps changed config files (--force-confold), a plan that would remove a package is refused,
and needrestart restarts nothing. It writes ops/textfile/bstar_autoupdate.prom.

  ./host/autoupdate.py                   # what it would install now, and what holds the rest back
  sudo ./host/autoupdate.py run          # the night's run, now: waits for a quiet moment as above
  sudo ./host/autoupdate.py release      # start automatic updates again after a failed check
  sudo ./host/autoupdate.py install      # the nightly timer (make autoupdate)
  sudo ./host/autoupdate.py uninstall
"""
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
PROM = REPO / "ops" / "textfile" / "bstar_autoupdate.prom"
STATE = pathlib.Path("/var/lib/bstar-autoupdate")
HOLD = STATE / "hold.json"             # present while automatic updates are stopped
LAST = STATE / "last.json"             # the last install: when, what
SITES = {"download.docker.com", "pkgs.tailscale.com"}
LEAD = "castor"                        # updates first; the other box follows a day later
BOX = socket.gethostname().split(".")[0]
PEER = "pollux" if BOX == "castor" else "castor"
FOLLOW_AFTER = 24 * 3600
TRY_FOR, TRY_EVERY, QUIET_GAP = 75 * 60, 5 * 60, 30
SETTLE = 10 * 60                       # how long things may take to come back after the install
JOBS = ("bstar-backup.service", "bstar-vulnscan.service", "bstar-cleanup.service")
FINISHED = ("done", "failed", "cancelled", "deleted")       # fetcher jobs that no longer work
# Containers the lab starts itself: the compose files' (they carry the project label), halogen-ctl's
# model engines (its label), the cluster run (busy() asks about it) and the vulnerability scan's Trivy.
LAB_LABELS = ("com.docker.compose.project", "binarystar.halogen")
LAB_NAMES = ("binarystar-rpc", "binarystar-cluster")
LAB_IMAGES = ("aquasec/trivy:",)
APT_ENV = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "NEEDRESTART_SUSPEND": "1"}
APT_OPTS = ["-y", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
            "-o", "DPkg::Lock::Timeout=600"]


def sh(*cmd, timeout=120, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", str(e)


def get(url, timeout=6):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def log(msg):
    print(msg, flush=True)


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ what there is

def installed_since(name):
    """When this version of the package was installed: dpkg rewrites its file list on each upgrade."""
    for f in (f"{name}.list", f"{name}:amd64.list"):
        try:
            return int(pathlib.Path("/var/lib/dpkg/info", f).stat().st_mtime)
        except OSError:
            pass
    return 0


def packages():
    """Every installed package from Docker's or Tailscale's repository, from apt's last list refresh."""
    import apt
    out = []
    for p in apt.Cache():
        if not p.is_installed or not p.candidate:
            continue
        if not {o.site for v in (p.candidate, p.installed) for o in v.origins} & SITES:
            continue
        out.append({"name": p.name, "installed": p.installed.version, "candidate": p.candidate.version,
                    "upgradable": p.is_upgradable, "since": installed_since(p.name)})
    return sorted(out, key=lambda r: r["name"])


def lead_state():
    """castor's packages {(name, version): installed since} and whether its automatic updates are
    stopped, from its node_exporter; None when that can't be read."""
    try:
        text = get(f"http://{LEAD}-link:9100/metrics")
    except Exception:
        return None
    pkgs, held, seen = {}, False, False
    for line in text.splitlines():
        m = re.match(r'^bstar_autoupdate_package\{package="([^"]+)",version="([^"]+)"\} (\S+)$', line)
        if m:
            pkgs[(m.group(1), m.group(2))] = float(m.group(3))
            continue
        m = re.match(r"^bstar_autoupdate_held(?:\{[^}]*\})? (\S+)$", line)
        if m:
            seen, held = True, held or float(m.group(1)) > 0
    return {"packages": pkgs, "held": held} if seen else None


def decide(pkgs, held, lead):
    """{name: why it waits} for each upgradable package this box may not take yet."""
    wait, now = {}, time.time()
    for p in pkgs:
        if not p["upgradable"]:
            continue
        if held:
            wait[p["name"]] = "automatic updates are stopped on this box"
        elif BOX == LEAD:
            continue
        elif lead is None:
            wait[p["name"]] = f"{LEAD}'s state can't be read"
        elif lead["held"]:
            wait[p["name"]] = f"automatic updates are stopped on {LEAD}"
        else:
            since = lead["packages"].get((p["name"], p["candidate"]))
            if not since:
                wait[p["name"]] = f"{LEAD} doesn't run it yet"
            elif now - since < FOLLOW_AFTER:
                wait[p["name"]] = f"{LEAD} has run it for {(now - since) / 3600:.0f} h of 24"
    return wait


# ------------------------------------------------------------------ is anyone using the boxes

def strangers():
    """Running containers on this box that the lab didn't start: someone's test, run by hand. It may
    hold most of the memory, or pair with one on the other box over the link, so restarting llm or
    Docker under it can wedge the GPU. A two-box test runs on both boxes, so each box sees its half."""
    fmt = "\t".join(["{{.Names}}", "{{.Image}}"] + ['{{.Label "%s"}}' % l for l in LAB_LABELS])
    rc, out, _ = sh("docker", "ps", "--format", fmt)
    if rc != 0:
        return []                          # Docker doesn't answer: nothing running to break
    found = []
    for line in out.splitlines():
        name, image, *labels = line.split("\t")
        if not any(labels) and name not in LAB_NAMES and not image.startswith(LAB_IMAGES):
            found.append(name)
    return found


def busy():
    """Why now is not a quiet moment; [] when it is."""
    why = []
    for job in JOBS:
        if sh("systemctl", "is-active", "--quiet", job)[0] == 0:
            why.append(job.split(".")[0] + " is running")
    others = strangers()
    if others:
        why.append(f"a container the lab didn't start is running on {BOX}: {', '.join(others)}")
    for name, url, mine in ((BOX, "http://127.0.0.1/api/local", True), (PEER, f"http://{PEER}-link/api/local", False)):
        try:
            b = json.loads(get(url))
        except Exception:
            if mine:                       # can't see this box's requests: assume it is busy
                why.append(f"{name}'s hub doesn't answer")
            continue                       # the other box is off or unreachable: nothing of it to break
        n = sum(1 for q in b.get("inflight") or [] if not q.get("done"))
        if n:
            why.append(f"{n} request{'s' * (n > 1)} running on {name}")
        if b.get("cluster"):
            why.append(f"{name} is in cluster mode")
        if not mine and any(j.get("status") not in FINISHED for j in b.get("downloads") or []):
            why.append(f"a download is running on {name}")
    try:
        jobs = json.loads(get("http://127.0.0.1:8090/api/jobs"))
        if any(j.get("status") not in FINISHED for j in jobs):
            why.append(f"a download is running on {BOX}")
    except Exception:
        why.append(f"{BOX}'s Models page doesn't answer")
    return why


def wait_for_quiet():
    """Wait up to TRY_FOR for a quiet moment: [] when one came, else why it didn't."""
    deadline = time.time() + TRY_FOR
    while True:
        why = busy()
        if not why:
            time.sleep(QUIET_GAP)
            why = busy()
            if not why:
                return []
        if time.time() + TRY_EVERY > deadline:
            return why
        log("waiting: " + "; ".join(why))
        time.sleep(TRY_EVERY)


# ------------------------------------------------------------------ install, then check

def restartable():
    """Running containers that Docker starts again by itself after it restarts."""
    rc, ids, _ = sh("docker", "ps", "-q")
    if rc != 0 or not ids.split():
        return set()
    rc, out, _ = sh("docker", "inspect", "-f", "{{.Name}} {{.HostConfig.RestartPolicy.Name}}", *ids.split())
    return {n.lstrip("/") for n, _, pol in (l.partition(" ") for l in out.splitlines())
            if pol.strip() in ("always", "unless-stopped")}


def answers(url):
    try:
        get(url, 5)
        return True
    except Exception:
        return False


def assistant_check():
    """The Assistant's checks (gateway/assistant-check.py), each one a probe of its own: Binary Star's code
    against Open WebUI's, the tool servers, the approvals' judge, Open Terminal's routes, the chat page's
    brand scripts. So an upgrade of Open WebUI or Open Terminal that breaks one that passed before is
    rolled back like any other. About a minute: it starts a throwaway browser."""
    rc, out, err = sh(sys.executable, str(REPO / "gateway" / "assistant-check.py"), "--json", timeout=420)
    try:
        return {f"assistant: {r['check']}": bool(r["ok"]) for r in json.loads(out.strip().splitlines()[-1])}
    except (ValueError, IndexError, KeyError, TypeError):
        log(f"the assistant's check gave no answer (exit {rc}): {(err or out).strip()[-300:]}")
        return {"assistant: the check": False}


def probes(containers, tailscale):
    """{what: works} for everything an update must leave working."""
    ok = {"docker": sh("systemctl", "is-active", "--quiet", "docker")[0] == 0,
          "hub": answers("http://127.0.0.1/api/local"),
          "llama-swap": answers("http://127.0.0.1:8080/running"),
          "firewall": sh("nft", "list", "table", "inet", "bstar_fw")[0] == 0}
    if tailscale:
        rc, out, _ = sh("tailscale", "status", "--json")
        try:
            ok["tailscale"] = rc == 0 and json.loads(out).get("BackendState") == "Running"
        except ValueError:
            ok["tailscale"] = False
    rc, out, _ = sh("docker", "ps", "--format", "{{.Names}}\t{{.Status}}")
    status = dict(l.split("\t", 1) for l in out.splitlines() if "\t" in l)
    for n in containers:
        st = status.get(n, "")
        ok[f"container {n}"] = st.startswith("Up") and "health: starting" not in st and "unhealthy" not in st
    if "open-webui" in containers and (REPO / "gateway" / "assistant-check.py").is_file():
        ok.update(assistant_check())
    return ok


def settle(before, containers, tailscale):
    """What worked before the install and still doesn't, after up to SETTLE; [] when all came back."""
    deadline = time.time() + SETTLE
    while True:
        after = probes(containers, tailscale)
        broken = [k for k, v in before.items() if v and not after.get(k)]
        if not broken or time.time() > deadline:
            return [f"{k} not back" for k in broken]
        time.sleep(15)


def apt_install(names):
    """Upgrade these packages; None, or why it failed."""
    rc, out, err = sh("apt-get", "-s", "install", "--only-upgrade", *APT_OPTS, *names, env=APT_ENV)
    if rc != 0:
        return "apt's plan failed: " + (err or out).strip()[-300:]
    removes = re.findall(r"^Remv (\S+)", out, re.M)
    if removes:
        return "apt's plan would remove " + ", ".join(removes)
    rc, out, err = sh("apt-get", "install", "--only-upgrade", *APT_OPTS, *names, env=APT_ENV, timeout=1800)
    log(out.strip()[-3000:])
    if rc != 0:
        return f"apt-get failed ({rc}): " + (err or out).strip()[-300:]
    return None


# ------------------------------------------------------------------ metrics

def label(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def write_metrics(pkgs, wait, held, ran=False):
    lines = ["# HELP bstar_autoupdate_held 1 while automatic updates are stopped after a failed check",
             "# TYPE bstar_autoupdate_held gauge",
             f'bstar_autoupdate_held{{reason="{label("; ".join(held["why"]) if held else "")}"}} {int(bool(held))}',
             "# HELP bstar_autoupdate_package When the installed version of a Docker or Tailscale package was installed",
             "# TYPE bstar_autoupdate_package gauge"]
    lines += [f'bstar_autoupdate_package{{package="{label(p["name"])}",version="{label(p["installed"])}"}} {p["since"]}'
              for p in pkgs]
    lines += ["# HELP bstar_autoupdate_waiting A Docker or Tailscale update not installed yet, and why",
              "# TYPE bstar_autoupdate_waiting gauge"]
    lines += [f'bstar_autoupdate_waiting{{package="{label(p["name"])}",version="{label(p["candidate"])}",reason="{label(wait[p["name"]])}"}} 1'
              for p in pkgs if p["name"] in wait]
    last = read_json(LAST)
    if last:
        lines += ["# HELP bstar_autoupdate_last_install_seconds When automatic updates last installed something",
                  "# TYPE bstar_autoupdate_last_install_seconds gauge", f"bstar_autoupdate_last_install_seconds {last['time']}"]
    old = {}
    try:
        for line in PROM.read_text().splitlines():
            if line.startswith("bstar_autoupdate_last_run_seconds "):
                old["run"] = line.split()[1]
    except OSError:
        pass
    run = int(time.time()) if ran else old.get("run")
    if run:
        lines += ["# HELP bstar_autoupdate_last_run_seconds When the nightly automatic update last ran",
                  "# TYPE bstar_autoupdate_last_run_seconds gauge", f"bstar_autoupdate_last_run_seconds {run}"]
    PROM.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROM.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, PROM)


# ------------------------------------------------------------------ commands

def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")


def show():
    pkgs, held = packages(), read_json(HOLD)
    lead = lead_state() if BOX != LEAD else None
    wait = decide(pkgs, held, lead)
    if held:
        log(f"automatic updates are STOPPED since {time.ctime(held['since'])}: {'; '.join(held['why'])}")
        log("  look, then: sudo ./host/autoupdate.py release")
    for p in pkgs:
        if not p["upgradable"]:
            log(f"  {p['name']} {p['installed']}: up to date")
        else:
            log(f"  {p['name']} {p['installed']} -> {p['candidate']}: "
                + (f"waits ({wait[p['name']]})" if p["name"] in wait else "goes in at the next quiet night"))
    why = busy()
    log("quiet now: " + ("yes" if not why else "no (" + "; ".join(why) + ")"))
    last = read_json(LAST)
    if last:
        log(f"last install: {time.ctime(last['time'])}: {', '.join(last['packages'])}")
    log("lists from apt's last refresh; the night's run refreshes them first")


def run():
    need_root()
    STATE.mkdir(parents=True, exist_ok=True)
    rc, _, err = sh("apt-get", "update", "-qq", timeout=600)
    if rc != 0:
        log("apt-get update failed, using the lists it has: " + err.strip()[-200:])
    pkgs, held = packages(), read_json(HOLD)
    wait = decide(pkgs, held, lead_state() if BOX != LEAD else None)
    go = [p for p in pkgs if p["upgradable"] and p["name"] not in wait]
    write_metrics(pkgs, wait, held, ran=True)
    for p in pkgs:
        if p["name"] in wait:
            log(f"{p['name']} {p['candidate']} waits: {wait[p['name']]}")
    if not go:
        log("nothing to install")
        return
    why = wait_for_quiet()
    if why:
        for p in go:
            wait[p["name"]] = "busy all night: " + why[0]
        write_metrics(pkgs, wait, held, ran=True)
        log("not quiet in time, trying again tomorrow night: " + "; ".join(why))
        return
    names = [p["name"] for p in go]
    tailscale = any(p["name"] == "tailscale" for p in pkgs)
    containers = restartable()
    before = probes(containers, tailscale)
    log("installing: " + ", ".join(f"{p['name']} {p['installed']} -> {p['candidate']}" for p in go))
    err = apt_install(names)
    broken = [err] if err else settle(before, containers, tailscale)
    if broken:
        held = {"since": int(time.time()), "why": broken, "packages": names}
        HOLD.write_text(json.dumps(held))
        log("STOPPED automatic updates: " + "; ".join(broken))
    else:
        LAST.write_text(json.dumps({"time": int(time.time()), "packages": [f"{p['name']} {p['candidate']}" for p in go]}))
        log("installed, and everything came back")
    pkgs = packages()
    write_metrics(pkgs, decide(pkgs, held, None if BOX == LEAD else lead_state()), held, ran=True)
    if broken:
        sys.exit(1)


def release():
    need_root()
    held = read_json(HOLD)
    HOLD.unlink(missing_ok=True)
    pkgs = packages()
    write_metrics(pkgs, decide(pkgs, None, lead_state() if BOX != LEAD else None), None)
    log("automatic updates start again tonight" + (f" (were stopped: {'; '.join(held['why'])})" if held else ""))


UNITS = {
    "bstar-autoupdate.service": """[Unit]
Description=Binary Star: install Docker and Tailscale updates while the boxes are quiet (host/autoupdate.py run)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=3h
ExecStart=/usr/bin/python3 {script} run
""",
    "bstar-autoupdate.timer": """[Unit]
Description=Binary Star: Docker and Tailscale updates every night

[Timer]
OnCalendar=*-*-* 05:00
Persistent=false

[Install]
WantedBy=timers.target
""",
}


def install():
    need_root()
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve()))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-autoupdate.timer"], check=True)
    STATE.mkdir(parents=True, exist_ok=True)
    pkgs, held = packages(), read_json(HOLD)
    write_metrics(pkgs, decide(pkgs, held, lead_state() if BOX != LEAD else None), held)
    log("installed: every night from 05:00; see: journalctl -u bstar-autoupdate")


def uninstall():
    need_root()
    subprocess.run(["systemctl", "disable", "--now", "bstar-autoupdate.timer"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    PROM.unlink(missing_ok=True)
    log("removed")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    fn = {"plan": show, "run": run, "release": release, "install": install, "uninstall": uninstall}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    fn()
