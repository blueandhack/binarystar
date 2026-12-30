#!/usr/bin/env python3
"""Binary Star memory: what each model and each container costs on this box.

Runs every 15 s as a systemd timer on both boxes (install: sudo ./host/memory.py install, or
make memory) and writes ops/textfile/bstar_memory.prom. Prometheus scrapes it; the hub shows it
in its diagram (each model's GPU memory, each service's RAM) and on each box's card.

  GPU memory  per process, from the amdgpu driver (the drm-* lines of /proc/<pid>/fdinfo), the
              same memory the hub's GPU total counts. A process is matched to a llama-swap model
              by the port it serves: --port, --listen-port or -p on its command line, or
              HALOGEN_API_PORT in its environment (Halogen serves on an inner port and llama-swap
              talks to it through that one). Cluster mode is "cluster": llama-server (or DeepSeek's
              engine, --http-port) on :8081 on castor, rpc-server on :50052 or DeepSeek's second
              half (tcp-listen:50060) on pollux. Anything else holding GPU memory is listed
              by its process name.
  RAM         per container, from its cgroup: memory in use less the file cache it could drop
              (what docker stats shows). GPU memory is not in it, so the two never count twice.
  Containers  every container on the box, running or stopped, from one docker inspect: its image,
              state and health, compose project, when it started (or stopped, and its exit code),
              how often Docker restarted it, and the CPU time its cgroup has used. The hub's
              Containers section shows them beside host/updates.py's image checks.
  Network     which of the host's veth interfaces is each running container's (its eth0's peer,
              found through the sysfs the container mounted; containers sharing another's network
              share its veth). The hub reads those interfaces' byte counters itself every few
              seconds, to light the lines of its diagram that traffic is crossing now.

It runs here, not in a container, because seeing every process and naming every container needs
the host; no container gets Docker's socket or the host's process table for it.

  sudo ./host/memory.py install     # the timer, and a first reading now
  sudo ./host/memory.py             # what each model and container costs now
  sudo ./host/memory.py uninstall   # remove the timer and its textfile
"""
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO / "ops" / "textfile" / "bstar_memory.prom"
SWAP = "http://127.0.0.1:8080"
CLUSTER_PORTS = {8081: "cluster", 50052: "cluster", 50060: "cluster",  # cluster/serve.sh, rpc-worker.sh, deepseek.sh
                 29620: "cluster"}                                      # strixfold.sh: the halves' port
OTHER_MIN = 256 * 2**20                                 # smaller GPU users than this are left out
UNITS = {
    "bstar-memory.service": """[Unit]
Description=Binary Star: what each model and container costs in memory (host/memory.py)
After=docker.service

[Service]
Type=oneshot
Nice=10
ExecStart=/usr/bin/python3 {script} write
""",
    "bstar-memory.timer": """[Unit]
Description=Binary Star: memory per model and container every 15 s

[Timer]
OnBootSec=1min
OnUnitActiveSec=15s
AccuracySec=1s

[Install]
WantedBy=timers.target
""",
}
PORT_FLAG = re.compile(r"^(--port|--listen-port|--http-port|-p)$")
LISTEN_ARG = re.compile(r"^tcp-listen:(\d+)$")           # DeepSeek's engine: --transport tcp-listen:PORT
UNIT = {"KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "B": 1}


def running_ports():
    """llama-swap's loaded models by the local port it sends their requests to."""
    try:
        with urllib.request.urlopen(f"{SWAP}/running", timeout=3) as r:
            running = json.load(r).get("running", [])
    except Exception:
        return {}
    ports = {}
    for m in running:
        port = re.search(r":(\d+)/?$", m.get("proxy", ""))
        if port:
            ports[int(port.group(1))] = m["model"]
    return ports


def gpu_by_process():
    """{pid: bytes} of GPU memory, each DRM client counted once (a client's fd can be shared)."""
    seen, out = set(), {}
    for proc in pathlib.Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            fds = list((proc / "fdinfo").iterdir())
        except OSError:
            continue
        for fd in fds:
            try:
                text = fd.read_text()
            except OSError:
                continue
            if "drm-client-id" not in text:
                continue
            fields = dict(line.split(":", 1) for line in text.splitlines() if ":" in line)
            client = (fields.get("drm-pdev", "").strip(), fields["drm-client-id"].strip())
            if client in seen:
                continue
            seen.add(client)
            total = sum(size(fields.get(k)) for k in ("drm-total-gtt", "drm-total-vram"))
            if not total:   # older kernels: resident memory only
                total = sum(size(fields.get(k)) for k in ("drm-memory-gtt", "drm-memory-vram"))
            if total:
                out[int(proc.name)] = out.get(int(proc.name), 0) + total
    return out


def size(v):
    if not v:
        return 0
    n, _, unit = v.strip().partition(" ")
    return int(n) * UNIT.get(unit.strip() or "B", 1)


def ports_of(pid):
    """The ports a process says it serves: its command-line flags, and HALOGEN_API_PORT."""
    found = []
    try:
        args = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        args = [a.decode(errors="replace") for a in args]
        found += [int(b) for a, b in zip(args, args[1:]) if PORT_FLAG.match(a) and b.isdigit()]
        found += [int(m.group(1)) for a in args if (m := LISTEN_ARG.match(a))]
        if args[0].endswith("/tf-dsv41-lanes") and args[6:7] and args[6].isdigit():   # StrixFold's rank 1: MODEL CACHE
            found.append(int(args[6]))                                                # RANK WORLD MASTER PORT ...
        env = pathlib.Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        found += [int(e.split(b"=", 1)[1]) for e in env if e.startswith(b"HALOGEN_API_PORT=") and e[17:].isdigit()]
    except OSError:
        pass
    return found


def name_of(pid):
    try:
        return pathlib.Path(f"/proc/{pid}/comm").read_text().strip()
    except OSError:
        return "?"


def models_gpu():
    """({model: bytes}, {process name: bytes}) of GPU memory."""
    ports = {**CLUSTER_PORTS, **running_ports()}
    models, other = {}, {}
    for pid, b in gpu_by_process().items():
        model = next((ports[p] for p in ports_of(pid) if p in ports), None)
        if model:
            models[model] = models.get(model, 0) + b
        else:
            other[name_of(pid)] = other.get(name_of(pid), 0) + b
    return models, {k: v for k, v in other.items() if v >= OTHER_MIN}


def stamp(s):
    """Docker's RFC 3339 time (nanoseconds, Z) as Unix seconds; 0 for its "never" (year 1)."""
    try:
        t = datetime.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return 0
    return int(t.timestamp()) if t.year > 1970 else 0


def cgroup(cid):
    for base in (f"/sys/fs/cgroup/system.slice/docker-{cid}.scope", f"/sys/fs/cgroup/docker/{cid}"):
        if os.path.isdir(base):
            return pathlib.Path(base)
    return None


def netdevs(pid, host_links):
    """The host's names of the veths whose other ends are the network interfaces of process pid's
    network namespace: each interface's iflink is its peer's index on the host. A tunnel (wireguard)
    or loopback links to itself, and is skipped."""
    out = []
    for dev in pathlib.Path(f"/proc/{pid}/root/sys/class/net").glob("*"):
        try:
            link, index = int((dev / "iflink").read_text()), int((dev / "ifindex").read_text())
        except (OSError, ValueError):
            continue
        if link != index and link in host_links:
            out.append(host_links[link])
    return sorted(out)


def containers():
    """{name: facts} for every container, running or stopped. A running one also has "ram" (bytes:
    memory.current less inactive_file, as docker stats counts it), "cpu" (seconds used so far) and,
    unless it uses the host's network, "net" (the host's veths for its network)."""
    try:
        ids = subprocess.run(["docker", "ps", "-aq", "--no-trunc"], capture_output=True, text=True, timeout=20).stdout.split()
        info = json.loads(subprocess.run(["docker", "inspect", *ids], capture_output=True, text=True,
                                         timeout=20).stdout or "[]") if ids else []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {}
    host_links = {}
    for dev in pathlib.Path("/sys/class/net").glob("veth*"):
        try:
            host_links[int((dev / "ifindex").read_text())] = dev.name
        except (OSError, ValueError):
            pass
    out = {}
    for c in info:
        st, labels = c.get("State") or {}, (c.get("Config") or {}).get("Labels") or {}
        f = {"image": (c.get("Config") or {}).get("Image", ""), "state": st.get("Status", ""),
             "health": (st.get("Health") or {}).get("Status", ""),
             "project": labels.get("com.docker.compose.project", ""),
             "policy": ((c.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name", "") or "no",
             "started": stamp(st.get("StartedAt")), "finished": stamp(st.get("FinishedAt")),
             "exit": st.get("ExitCode", 0), "restarts": c.get("RestartCount", 0)}
        base = cgroup(c["Id"]) if st.get("Running") else None
        if base:
            try:
                current = int((base / "memory.current").read_text())
                stat = dict(l.split() for l in (base / "memory.stat").read_text().splitlines())
                f["ram"] = max(0, current - int(stat.get("inactive_file", 0)))
                cpu = dict(l.split() for l in (base / "cpu.stat").read_text().splitlines())
                f["cpu"] = int(cpu.get("usage_usec", 0)) / 1e6
            except (OSError, ValueError):
                pass
            if ((c.get("HostConfig") or {}).get("NetworkMode") or "") not in ("host", "none") and st.get("Pid"):
                f["net"] = netdevs(st["Pid"], host_links)
        out[c.get("Name", "").lstrip("/")] = f
    return out


def esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def write():
    models, other = models_gpu()
    cts = containers()
    ram = {k: f["ram"] for k, f in cts.items() if "ram" in f}
    lines = ["# HELP bstar_model_gpu_memory_bytes GPU memory each loaded model holds (host/memory.py)",
             "# TYPE bstar_model_gpu_memory_bytes gauge"]
    lines += [f'bstar_model_gpu_memory_bytes{{model="{esc(k)}"}} {v}' for k, v in sorted(models.items())]
    lines += ["# HELP bstar_gpu_memory_other_bytes GPU memory held by processes that are not a llama-swap model",
              "# TYPE bstar_gpu_memory_other_bytes gauge"]
    lines += [f'bstar_gpu_memory_other_bytes{{process="{esc(k)}"}} {v}' for k, v in sorted(other.items())]
    lines += ["# HELP bstar_container_memory_bytes RAM each container uses, less file cache it could drop",
              "# TYPE bstar_container_memory_bytes gauge"]
    lines += [f'bstar_container_memory_bytes{{container="{esc(k)}"}} {v}' for k, v in sorted(ram.items())]
    each = lambda name, help_, kind, key, only=lambda f: True: (
        [f"# HELP {name} {help_}", f"# TYPE {name} {kind}"]
        + [f'{name}{{container="{esc(k)}"}} {f[key]}' for k, f in sorted(cts.items()) if key in f and only(f)])
    lines += ["# HELP bstar_container_info Every container, running or stopped: image, state, health, compose project, restart policy",
              "# TYPE bstar_container_info gauge"]
    lines += [f'bstar_container_info{{container="{esc(k)}",image="{esc(f["image"])}",state="{esc(f["state"])}",'
              f'health="{esc(f["health"])}",project="{esc(f["project"])}",policy="{esc(f["policy"])}"}} 1' for k, f in sorted(cts.items())]
    lines += each("bstar_container_started_seconds", "When the container last started", "gauge", "started", lambda f: f["started"])
    lines += each("bstar_container_finished_seconds", "When a stopped container stopped", "gauge", "finished",
                  lambda f: f["state"] != "running" and f["finished"])
    lines += each("bstar_container_exit_code", "A stopped container's exit code", "gauge", "exit", lambda f: f["state"] != "running")
    lines += each("bstar_container_restarts", "How often Docker has restarted the container since it was created", "gauge", "restarts")
    lines += each("bstar_container_cpu_seconds_total", "CPU time the container has used since it started", "counter", "cpu")
    lines += ["# HELP bstar_container_netdev The host's veth for a running container's network (the hub reads its counters)",
              "# TYPE bstar_container_netdev gauge"]
    lines += [f'bstar_container_netdev{{container="{esc(k)}",device="{esc(d)}"}} 1'
              for k, f in sorted(cts.items()) for d in f.get("net", [])]
    lines += ["# HELP bstar_memory_last_run_seconds When host/memory.py last wrote this file",
              "# TYPE bstar_memory_last_run_seconds gauge", f"bstar_memory_last_run_seconds {int(time.time())}"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, OUT)        # whole, so a scrape never sees half
    return models, other, ram, cts


def show():
    models, other, ram, cts = write() if os.geteuid() == 0 else sys.exit("run with sudo: it reads every process")
    gib = lambda b: f"{b / 2**30:6.2f} GiB"
    print("GPU memory")
    for k, v in sorted(models.items(), key=lambda kv: -kv[1]):
        print(f"  {gib(v)}  {k}")
    for k, v in sorted(other.items(), key=lambda kv: -kv[1]):
        print(f"  {gib(v)}  {k} (not a llama-swap model)")
    print("RAM")
    for k, v in sorted(ram.items(), key=lambda kv: -kv[1]):
        print(f"  {gib(v)}  {k}")
    print("Containers")
    for k, f in sorted(cts.items()):
        st = f["state"] + (f" ({f['health']})" if f["health"] else "") + (f", exit {f['exit']}" if f["state"] != "running" else "")
        print(f"  {k:24} {st:24} {f['image']}")


def install():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve()))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-memory.timer"], check=True)
    subprocess.run(["systemctl", "start", "bstar-memory.service"], check=True)
    print("installed: memory per model and container every 15 s")


def uninstall():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    subprocess.run(["systemctl", "disable", "--now", "bstar-memory.timer"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    OUT.unlink(missing_ok=True)
    print("removed")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    fn = {"write": write, "show": show, "install": install, "uninstall": uninstall}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    if cmd == "write" and os.geteuid() != 0:
        sys.exit("run with sudo: it reads every process")
    fn()
