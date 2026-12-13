#!/usr/bin/env python3
"""Binary Star image upgrades: what the hub's Upgrade button does (Upkeep, "Newer images").

host/updates.py finds, every hour, the containers whose image has a newer build of its tag upstream
("newer image") and those that run an older image than the box already has ("restart to update").
The button writes a request to gateway/state/images; a systemd path unit runs this as root, so the
hub itself never gets Docker. It acts only on what it finds itself, never on what the request says:

  pull     each newer image, once (python:3.15-alpine serves several containers)
  wait     for a quiet moment, as host/autoupdate.py does: no request running on either box, no
           download, no cluster run, no backup, scan or cleanup. It tries every 30 s for 30 minutes.
  restart  each container whose image changed, with make recreate: compose recreates only it, with
           the same files and settings make used (make hub, fetcher, monitor, gateway). The hub goes last.
  check    every restarted container running again (and healthy, where it has a health check),
           then host/updates.py's check again, so the hub and Grafana show the new state.

Left alone: images pinned by digest (Renovate proposes those, as a pull request), the model server
and Halogen's engines (the llm project: make up, while the box is idle), and containers not started
by compose. What it does goes to gateway/state/images.json, which the hub shows.

  ./host/images.py                  # what the button would do now
  sudo ./host/images.py run         # press the button from here: pull, wait, restart, check
  sudo ./host/images.py install     # the path unit behind the button (make images)
  sudo ./host/images.py uninstall
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import autoupdate  # noqa: E402  (busy(): the same quiet moment as the nightly updates)

REPO = pathlib.Path(__file__).resolve().parent.parent
FOUND = REPO / "ops" / "textfile" / "bstar_updates.prom"      # host/updates.py's last check
REQUEST = REPO / "gateway" / "state" / "images"               # the hub's button writes it
STATUS = REPO / "gateway" / "state" / "images.json"           # what the hub shows
PROJECTS = ("hub", "models", "ops", "gateway")                # what make recreate knows
WAIT_FOR, WAIT_EVERY = 30 * 60, 30
COME_BACK = 3 * 60                                            # for a restarted container to run (and be healthy)
LINE = re.compile(r'^(bstar_image_outdated|bstar_container_restart_needed)\{container="([^"]*)",image="([^"]*)"\} 1$')


def sh(*cmd, timeout=600):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=REPO)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", str(e)


def log(msg):
    print(msg, flush=True)


def found():
    """host/updates.py's last check: {container: "newer" or "stale"}."""
    out = {}
    try:
        text = FOUND.read_text()
    except OSError:
        return out
    for line in text.splitlines():
        m = LINE.match(line)
        if m:
            out.setdefault(m.group(2), "newer" if m.group(1) == "bstar_image_outdated" else "stale")
    return out


def inspect(names):
    if not names:
        return {}
    rc, text, _ = sh("docker", "inspect", *names)
    if rc != 0:      # one of them went away: ask one by one
        return {k: v for n in names for k, v in inspect_one(n).items()}
    return {c["Name"].lstrip("/"): c for c in json.loads(text)}


def inspect_one(name):
    rc, text, _ = sh("docker", "inspect", name)
    return {name: json.loads(text)[0]} if rc == 0 else {}


def image_id(ref):
    rc, text, _ = sh("docker", "image", "inspect", "-f", "{{.Id}}", ref)
    return text.strip() if rc == 0 else None


def plan():
    """What the button would do: [(container, image, project, service)] to act on, and [(container, why)] left alone."""
    todo, skip = [], []
    flags = found()
    cs = inspect(list(flags))
    for name, kind in sorted(flags.items()):
        c = cs.get(name)
        if not c:
            skip.append((name, "not running any more"))
            continue
        ref, labels = c["Config"]["Image"], c["Config"].get("Labels") or {}
        project, service = labels.get("com.docker.compose.project", ""), labels.get("com.docker.compose.service", "")
        if "@sha256:" in ref:
            skip.append((name, "pinned by digest: Renovate proposes its update as a pull request"))
        elif project == "llm":
            skip.append((name, "the model server: make up, while the box is idle"))
        elif project not in PROJECTS or not service or not labels.get("com.docker.compose.project.config_files"):
            skip.append((name, "not started by compose here"))
        else:
            todo.append((name, ref, project, service, kind))
    return todo, skip


def show():
    todo, skip = plan()
    for name, ref, project, service, kind in todo:
        log(f"{name}: {'pull ' + ref + ', then restart' if kind == 'newer' else 'restart on the newer ' + ref + ' already here'}")
    for name, why in skip:
        log(f"{name}: left alone, {why}")
    if not todo and not skip:
        log("nothing to upgrade")
    st = read_status()
    if st:
        log(f"last run: {st.get('state')}, {st.get('note', '')}")


def read_status():
    try:
        return json.loads(STATUS.read_text())
    except (OSError, ValueError):
        return None


def status(**kw):
    st = read_status() or {}
    st.update(kw, t=int(time.time()))
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATUS.with_name("images.json.tmp")
    tmp.write_text(json.dumps(st))
    os.replace(tmp, STATUS)
    log(kw.get("note", ""))


def came_back(names):
    """Wait for each restarted container to run, and be healthy where it has a check: [] or what didn't."""
    deadline = time.time() + COME_BACK
    while True:
        bad = []
        cs = inspect(names)
        for n in names:
            s = (cs.get(n) or {}).get("State") or {}
            h = (s.get("Health") or {}).get("Status")
            if not s.get("Running") or h in ("starting", "unhealthy"):
                bad.append(f"{n} {h or s.get('Status') or 'missing'}")
        if not bad or time.time() > deadline:
            return bad
        time.sleep(5)


def run():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    asked = REQUEST.stat().st_mtime if REQUEST.exists() else time.time()
    st = read_status() or {}
    if st.get("state") in ("done", "failed") and st.get("t", 0) >= asked:
        return      # the path unit saw the request again: it was answered already
    todo, skip = plan()
    left = [f"{n} ({why})" for n, why in skip]
    status(state="running", asked=int(asked), started=int(time.time()), done=[], failed=[], left=left,
           note=f"{len(todo)} to upgrade" if todo else "nothing to upgrade")
    if not todo:
        return status(state="done", note="nothing to upgrade" + (f"; left alone: {', '.join(left)}" if left else ""))
    failed = []
    for ref in sorted({ref for _, ref, _, _, kind in todo if kind == "newer"}):
        status(note=f"pulling {ref}")
        rc, _, err = sh("docker", "pull", "-q", ref, timeout=1800)
        if rc != 0:
            failed.append(f"pull {ref}: {(err.strip().splitlines() or ['failed'])[-1][:160]}")
    cs = inspect([n for n, *_ in todo])
    restart = [(n, ref, p, s) for n, ref, p, s, _ in todo if n in cs and cs[n]["Image"] != image_id(ref)]
    if not restart:
        return status(state="failed" if failed else "done", failed=failed,
                      note="; ".join(failed) if failed else "already up to date: the registry had nothing newer")
    deadline = time.time() + WAIT_FOR
    while True:
        why = autoupdate.busy()
        if not why:
            time.sleep(autoupdate.QUIET_GAP)
            why = autoupdate.busy()
        if not why:
            break
        if time.time() > deadline:
            return status(state="failed", failed=failed + ["never quiet for 30 minutes: " + "; ".join(why)],
                          note="pulled, but not restarted: " + "; ".join(why))
        status(note="waiting for a quiet moment: " + "; ".join(why))
        time.sleep(WAIT_EVERY)
    groups = {}
    for n, ref, project, service in restart:      # the hub last: its page goes blank while it restarts
        groups.setdefault(project, []).append((n, service))
    done = []
    for project in sorted(groups, key=lambda p: p == "hub"):
        names, services = [n for n, _ in groups[project]], [s for _, s in groups[project]]
        status(note=f"restarting {', '.join(names)}", done=done)
        rc, out, err = sh("make", "-s", "recreate", f"PROJECT={project}", "SERVICES=" + " ".join(services), timeout=900)
        if rc != 0:
            failed.append(f"restart {', '.join(names)}: {((err or out).strip().splitlines() or ['failed'])[-1][:160]}")
            continue
        bad = came_back(names)
        failed += [f"{b} after the restart" for b in bad]
        done += [n for n in names if not any(b.startswith(n + " ") for b in bad)]
    status(note="checking again (host/updates.py)", done=done, failed=failed)
    sh("systemctl", "start", "bstar-updates.service", timeout=1200)
    status(state="failed" if failed else "done", done=done, failed=failed,
           note=(f"restarted {', '.join(done)}" if done else "restarted nothing") + (f"; failed: {'; '.join(failed)}" if failed else ""))


UNITS = {
    "bstar-images.service": """[Unit]
Description=Binary Star: upgrade images, from the hub's button (host/images.py run)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=2h
ExecStart=/usr/bin/python3 {script} run
""",
    "bstar-images.path": """[Unit]
Description=Binary Star: watch the hub's Upgrade button (gateway/state/images)

[Path]
PathChanged={request}
Unit=bstar-images.service

[Install]
WantedBy=paths.target
""",
}


def install():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    REQUEST.parent.mkdir(parents=True, exist_ok=True)
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(
            text.format(script=pathlib.Path(__file__).resolve(), request=REQUEST))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-images.path"], check=True)
    log("installed: the hub's Upgrade button works on this box; see: journalctl -u bstar-images")


def uninstall():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    subprocess.run(["systemctl", "disable", "--now", "bstar-images.path"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    log("removed")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    fn = {"plan": show, "run": run, "install": install, "uninstall": uninstall}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    fn()
