#!/usr/bin/env python3
"""Binary Star cluster switch: DeepSeek mode on or off from the hub (both boxes).

The hub's Cluster row (hub/cluster.py) writes deepseek or off to gateway/state/cluster on both boxes: the
box where it is clicked passes it on to the other box's hub over the link. A systemd path unit sees
the change and runs `apply` as root, which runs this box's half of cluster mode:

  deepseek  castor: ./cluster/serve.sh deepseek, rank 0, the gateway's cluster model on :8081
            pollux: ./cluster/rpc-worker.sh deepseek, rank 1
            Each half stops this box's models and waits for the other on the link, so the boxes may
            start in either order. Ready in about a minute on StrixFold, 10 on strix-halo-engine
            (CLUSTER_ENGINE in .env; docs, "Cluster mode").
  off       ./cluster/down.sh: this box's models again. It also ends cluster mode started by hand
            (REAP or Qwen3.5 397B).

If a half stops before it is ready (the other's timeout, a missing file, no engine image), apply runs
down.sh, sets the switch back to off and keeps the reason, which the hub shows. The hub gets no
Docker: it writes one word, and reads gateway/state/cluster.json, which only this script writes.

StrixFold's halves both stop when a USB4 cable drops, and start again by themselves
(cluster/strixfold/run.sh). `watch`, every 30 s, says so on the hub meanwhile. When a half stops for
good, on either engine, it puts the box back on its own models.

Cluster mode does not survive a reboot: its containers have no restart policy, and llm, which the
halves stopped, would stay stopped. So at boot `boot` sets the switch to off and starts llm.

  sudo ./host/cluster.py install     # the path unit and the boot check (once per box; make cluster-switch)
  sudo ./host/cluster.py apply       # what the path unit runs: apply gateway/state/cluster now
  sudo ./host/cluster.py watch       # what the timer runs: is this box's half still up?
  sudo ./host/cluster.py boot        # what runs at boot
  sudo ./host/cluster.py uninstall   # remove the units (cluster mode stays as it is)
"""
import contextlib
import fcntl
import json
import os
import pathlib
import socket
import struct
import subprocess
import sys
import time
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"
SWITCH = STATE / "cluster"
STATUS = STATE / "cluster.json"
LOCK = "/run/bstar-cluster.lock"
READY_S = 25 * 60          # a half not ready by then has failed (it is ready in ~10 min)
HALF_PORT = 50060          # cluster/deepseek.sh: the halves' link, pollux's half listens
FOLD_PORT = 29620          # cluster/strixfold.sh: the same, but castor's half listens
FOLD_MASTER, FOLD_PEER = "10.77.20.1", "10.77.20.2"  # castor and pollux on the first USB4 cable (cluster/cables.sh)
PROC_TCP = pathlib.Path("/proc/net/tcp")
UNIT_DIR = pathlib.Path("/etc/systemd/system")
UNITS = {
    "bstar-cluster.service": """[Unit]
Description=Binary Star: DeepSeek cluster mode on or off (host/cluster.py)
After=docker.service
StartLimitIntervalSec=0

[Service]
Type=oneshot
TimeoutStartSec=40min
ExecStart=/usr/bin/python3 {script} apply
""",
    "bstar-cluster.path": """[Unit]
Description=Binary Star: watch the hub's cluster switch (gateway/state/cluster)

[Path]
PathChanged={state}/cluster
Unit=bstar-cluster.service

[Install]
WantedBy=paths.target
""",
    "bstar-cluster-watch.service": """[Unit]
Description=Binary Star: is this box's half of cluster mode still up? (host/cluster.py)
After=docker.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {script} watch
""",
    "bstar-cluster-watch.timer": """[Unit]
Description=Binary Star: check this box's half of cluster mode every 30 s

[Timer]
OnBootSec=2min
OnUnitActiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
""",
    "bstar-cluster-boot.service": """[Unit]
Description=Binary Star: after a reboot, this box's models instead of cluster mode (host/cluster.py)
After=docker.service
Wants=docker.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {script} boot

[Install]
WantedBy=multi-user.target
""",
}


def env(name):
    try:
        for line in (REPO / ".env").read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return ""


NODE = env("NODE")
HALF = "binarystar-cluster" if NODE == "castor" else "binarystar-rpc"     # this box's half's container


def strixfold():
    """Which engine DeepSeek mode runs on: StrixFold, or else hyukudan's strix-halo-engine."""
    return env("CLUSTER_ENGINE") == "strixfold"


def want():
    try:
        return "deepseek" if SWITCH.read_text().strip() == "deepseek" else "off"
    except OSError:
        return "off"


def write_atomic(path, text, mode=0o644):
    """Write a file so a reader (the hub, the path unit) never sees half of it."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        os.fchmod(f.fileno(), mode)
        f.write(text)
    os.replace(tmp, path)


def set_switch(word):
    write_atomic(SWITCH, word + "\n")


def status(**kv):
    """Note how cluster mode is going for the hub: gateway/state/cluster.json, which only this script writes."""
    try:
        st = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        st = {}
    st.update(kv, box=NODE, t=int(time.time()))
    write_atomic(STATUS, json.dumps(st) + "\n")


@contextlib.contextmanager
def locked():
    """apply runs one at a time."""
    with open(LOCK, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def run(*cmd):
    return subprocess.run(list(cmd), capture_output=True, text=True)


def last_line(r, default):
    """A command's last line of output, to say why it failed."""
    lines = (r.stderr or r.stdout or "").strip().splitlines()
    return lines[-1][:200] if lines else default


def running(name):
    return run("docker", "inspect", "-f", "{{.State.Running}}", name).stdout.strip() == "true"


def link_peers(port, theirs=False):
    """The addresses with a connection open to this box's port (theirs: to that port of theirs), read from
    the kernel (connecting to the port to ask would be taken as the peer)."""
    peers = set()
    try:
        for line in PROC_TCP.read_text().splitlines()[1:]:
            p = line.split()
            if int(p[2 if theirs else 1].rsplit(":", 1)[1], 16) == port and p[3] == "01":       # 01: established
                peers.add(socket.inet_ntoa(struct.pack("<I", int(p[2].split(":")[0], 16))))
    except (OSError, ValueError, IndexError, struct.error):
        pass
    return peers


def connected():
    """This half has the other's (on castor asked only of StrixFold, which answers without pollux's while idle)."""
    if strixfold() and NODE == "castor":
        return FOLD_PEER in link_peers(FOLD_PORT)
    if strixfold():
        return FOLD_MASTER in link_peers(FOLD_PORT, theirs=True)
    return (env("CASTOR_LINK_IP") or "10.77.0.1") in link_peers(HALF_PORT)


def ready():
    """This box's half is ready: castor's answers on :8081, pollux's has castor's connected."""
    if NODE != "castor":
        return connected()
    try:
        with urllib.request.urlopen("http://127.0.0.1:8081/health", timeout=3) as r:
            if r.status != 200 or json.load(r).get("status") != "ok":
                return False
        return not strixfold() or connected()
    except Exception:
        return False


def down(reason=None):
    """This box's models again, unless they already are."""
    if running("binarystar-cluster") or running("binarystar-rpc") or not running("llm"):
        status(state="stopping")
        r = run(str(REPO / "cluster" / "down.sh"))
        if r.returncode:
            print(f"cluster: down.sh failed: {(r.stderr or r.stdout).strip()[-300:]}", flush=True)
            reason = reason or f"down.sh failed: {last_line(r, 'no output')}"
    status(want="off", state="off", since=int(time.time()), **({"error": reason} if reason else {}))


def fail(why):
    print(f"cluster: {why}; back to this box's models", flush=True)
    down(why)
    set_switch("off")


def wait_ready(begun):
    """Wait until this box's half is ready, the switch changes, or it fails."""
    while want() == "deepseek":
        if not running(HALF):
            return fail("the engine stopped: " + last_line(run("docker", "logs", "--tail", "3", HALF), "no log"))
        if ready():
            print(f"cluster: ready after {int(time.time()) - begun} s", flush=True)
            return status(state="on", since=int(time.time()))
        if time.time() - begun > READY_S:
            return fail(f"not ready after {READY_S // 60} min")
        time.sleep(5)


def start():
    """Start this box's half, unless it is already up."""
    if running(HALF) and ready():
        return status(want="deepseek", state="on", model="deepseek")
    begun = int(time.time())
    fold = strixfold()
    status(want="deepseek", state="starting", since=begun, model="deepseek", error=None, again=None,
           engine=env("STRIXFOLD_IMAGE" if fold else "STRIX_IMAGE").rpartition(":")[2],
           engine_name="StrixFold" if fold else "strix-halo-engine", ready_min=1 if fold else 10,
           tps=73 if fold else 53)
    script = "serve.sh" if NODE == "castor" else "rpc-worker.sh"
    r = run(str(REPO / "cluster" / script), "deepseek")
    if r.returncode:
        return fail(last_line(r, f"{script} failed"))
    print(f"cluster: started {HALF}; waiting until it is ready", flush=True)
    wait_ready(begun)


def apply():
    with locked():
        # A click while this runs doesn't start the unit again: go round until the switch holds still.
        done, tries = None, 0
        while (w := want()) != done:
            tries += 1
            if tries > 5:
                sys.exit("cluster: gave up after 5 tries")
            print(f"cluster: applying {w}", flush=True)
            if w == "deepseek":
                start()
            else:
                down()
            done = w


def watch():
    """While cluster mode is on: say when this box's half is starting again (StrixFold after a cable drop),
    and when it has stopped for good go back to this box's models. Nothing else would notice."""
    with open(LOCK, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return                                         # apply is at work, and watches it itself
        try:
            st = json.loads(STATUS.read_text())
        except (OSError, ValueError):
            return
        if want() != "deepseek" or st.get("state") not in ("on", "starting"):
            return
        if not running(HALF):
            return fail("the engine stopped: " + last_line(run("docker", "logs", "--tail", "3", HALF), "no log"))
        up = ready()
        if not up and st["state"] == "on":                 # one slow answer isn't a stop
            time.sleep(5)
            up = ready()
        now = int(time.time())
        if up and st["state"] == "starting":
            print("cluster: ready again", flush=True)
            status(state="on", since=now)
        elif not up and st["state"] == "on":
            print("cluster: this half stopped answering; it starts again by itself", flush=True)
            status(state="starting", since=now, again=now)
        elif not up and now - st.get("since", now) > READY_S:
            fail(f"not ready again after {READY_S // 60} min")


def boot():
    if running("binarystar-cluster") or running("binarystar-rpc"):
        return
    was = want()
    if was == "deepseek":
        set_switch("off")
    down("a reboot ended cluster mode" if was == "deepseek" else None)


def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")


def install():
    need_root()
    if NODE not in ("castor", "pollux"):
        sys.exit("NODE in .env must be castor or pollux")
    STATE.mkdir(parents=True, exist_ok=True)
    for name, text in UNITS.items():
        (UNIT_DIR / name).write_text(text.format(script=pathlib.Path(__file__).resolve(), state=STATE))
    if not SWITCH.exists():
        set_switch("off")
    if not STATUS.exists():
        status(want="off", state="off", since=int(time.time()))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "bstar-cluster-boot.service"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-cluster.path", "bstar-cluster-watch.timer"], check=True)
    print(f"installed: the hub's cluster switch on {NODE} (now {want()})")


def uninstall():
    need_root()
    subprocess.run(["systemctl", "disable", "--now", "bstar-cluster.path", "bstar-cluster-watch.timer", "bstar-cluster-boot.service"])
    for name in UNITS:
        (UNIT_DIR / name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    print("removed")


COMMANDS = {"apply": apply, "watch": watch, "boot": boot, "install": install, "uninstall": uninstall}

if __name__ == "__main__":
    fn = COMMANDS.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not fn:
        sys.exit(__doc__)
    fn()
