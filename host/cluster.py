#!/usr/bin/env python3
"""Binary Star cluster switch: DeepSeek mode on or off from the hub (both boxes).

The hub's Cluster row (hub/cluster.py) writes deepseek or off to gateway/state/cluster on both boxes: the
box where it is clicked passes it on to the other box's hub over the link. A systemd path unit sees
the change and runs `apply` as root, which runs this box's half of cluster mode:

  deepseek  castor: ./cluster/serve.sh deepseek, rank 0, the gateway's cluster model on :8081
            pollux: ./cluster/rpc-worker.sh deepseek, rank 1
            Each half stops this box's models and waits for the other on the link, so the boxes may
            start in either order. Ready in about 10 minutes (docs, "Cluster mode").
  off       ./cluster/down.sh: this box's models again. It also ends cluster mode started by hand
            (REAP or Qwen3.5 397B).

If a half stops before it is ready (the other's timeout, a missing file, no engine image), apply runs
down.sh, sets the switch back to off and keeps the reason, which the hub shows. The hub gets no
Docker: it writes one word, and reads gateway/state/cluster.json, which only this script writes.

Cluster mode does not survive a reboot: its containers have no restart policy, and llm, which the
halves stopped, would stay stopped. So at boot `boot` sets the switch to off and starts llm.

  sudo ./host/cluster.py install     # the path unit and the boot check (once per box; make cluster-switch)
  sudo ./host/cluster.py apply       # what the path unit runs: apply gateway/state/cluster now
  sudo ./host/cluster.py boot        # what runs at boot
  sudo ./host/cluster.py uninstall   # remove the units (cluster mode stays as it is)
"""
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
HALF_PORT = 50060          # cluster/deepseek.sh: the halves' link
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
HALF = "binarystar-cluster" if NODE == "castor" else "binarystar-rpc"


def want():
    try:
        return "deepseek" if SWITCH.read_text().strip() == "deepseek" else "off"
    except OSError:
        return "off"


def write(path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.chmod(0o644)
    os.replace(tmp, path)


def status(**kv):
    try:
        st = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        st = {}
    st.update(kv, box=NODE, t=int(time.time()))
    write(STATUS, json.dumps(st) + "\n")


def running(name):
    r = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name], capture_output=True, text=True)
    return r.stdout.strip() == "true"


def connected():
    """Pollux's half has castor's: a connection on its link port from castor's link address, read from
    the kernel (connecting to the port would be taken as the peer)."""
    castor = env("CASTOR_LINK_IP") or "10.77.0.1"
    try:
        for line in pathlib.Path("/proc/net/tcp").read_text().splitlines()[1:]:
            p = line.split()
            if (int(p[1].rsplit(":", 1)[1], 16) == HALF_PORT and p[3] == "01"
                    and socket.inet_ntoa(struct.pack("<I", int(p[2].split(":")[0], 16))) == castor):
                return True
    except (OSError, ValueError, IndexError, struct.error):
        pass
    return False


def ready():
    if NODE != "castor":
        return connected()
    try:
        with urllib.request.urlopen("http://127.0.0.1:8081/health", timeout=3) as r:
            return r.status == 200 and json.load(r).get("status") == "ok"
    except Exception:
        return False


def down(reason=None):
    """This box's models again, unless they already are."""
    if running("binarystar-cluster") or running("binarystar-rpc") or not running("llm"):
        status(state="stopping")
        r = subprocess.run([str(REPO / "cluster" / "down.sh")], capture_output=True, text=True)
        if r.returncode:
            print(f"cluster: down.sh failed: {(r.stderr or r.stdout).strip()[-300:]}", flush=True)
    status(want="off", state="off", since=int(time.time()), **({"error": reason} if reason else {}))


def fail(why):
    print(f"cluster: {why}; back to this box's models", flush=True)
    down(why)
    write(SWITCH, "off\n")


def start():
    """Start this box's half and wait until it is ready, the switch changes, or it fails."""
    if running(HALF) and ready():
        return status(want="deepseek", state="on", model="deepseek")
    begun = int(time.time())
    status(want="deepseek", state="starting", since=begun, model="deepseek", error=None,
           engine=env("STRIX_IMAGE").rpartition(":")[2])
    script = "serve.sh" if NODE == "castor" else "rpc-worker.sh"
    r = subprocess.run([str(REPO / "cluster" / script), "deepseek"], capture_output=True, text=True)
    if r.returncode:
        return fail((r.stderr or r.stdout).strip().splitlines()[-1][:200] if (r.stderr or r.stdout).strip() else f"{script} failed")
    print(f"cluster: started {HALF}; waiting until it is ready", flush=True)
    while want() == "deepseek":
        if not running(HALF):
            logs = subprocess.run(["docker", "logs", "--tail", "3", HALF], capture_output=True, text=True)
            last = (logs.stdout + logs.stderr).strip().splitlines()
            return fail("the engine stopped: " + (last[-1][:200] if last else "no log"))
        if ready():
            print(f"cluster: ready after {int(time.time()) - begun} s", flush=True)
            return status(state="on", since=int(time.time()))
        if time.time() - begun > READY_S:
            return fail(f"not ready after {READY_S // 60} min")
        time.sleep(5)


def apply():
    held = open(LOCK, "w")
    fcntl.flock(held, fcntl.LOCK_EX)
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


def boot():
    if running("binarystar-cluster") or running("binarystar-rpc"):
        return
    was = want()
    if was == "deepseek":
        write(SWITCH, "off\n")
    down("a reboot ended cluster mode" if was == "deepseek" else None)


def install():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    if NODE not in ("castor", "pollux"):
        sys.exit("NODE in .env must be castor or pollux")
    STATE.mkdir(parents=True, exist_ok=True)
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(
            text.format(script=pathlib.Path(__file__).resolve(), state=STATE))
    if not SWITCH.exists():
        write(SWITCH, "off\n")
    if not STATUS.exists():
        status(want="off", state="off", since=int(time.time()))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "bstar-cluster-boot.service"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-cluster.path"], check=True)
    print(f"installed: the hub's cluster switch on {NODE} (now {want()})")


def uninstall():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    subprocess.run(["systemctl", "disable", "--now", "bstar-cluster.path", "bstar-cluster-boot.service"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    print("removed")


if __name__ == "__main__":
    fn = {"apply": apply, "boot": boot, "install": install,
          "uninstall": uninstall}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not fn:
        sys.exit(__doc__)
    fn()
