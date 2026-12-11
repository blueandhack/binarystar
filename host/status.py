#!/usr/bin/env python3
"""One look at the whole lab: run from the Mac or from either box.

    ./host/status.py            # everything
    ./host/status.py --watch    # refresh every 30s (Ctrl-C to stop)

Shows, for castor and pollux: whether each box and its services are up, which models are
loaded (or cluster mode), GPU memory and free disk; every download with speed and time left;
which models are missing from the NAS; and background jobs (pull.sh, copies, NAS pushes)
with their last log line. Reads Prometheus on pollux and runs a few read-only commands over ssh.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse

BOXES = ("castor", "pollux")
ME = socket.gethostname().split(".")[0]
COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def c(code, s):
    return f"\033[{code}m{s}\033[0m" if COLOR else str(s)


def bold(s): return c("1", s)
def dim(s): return c("2", s)
def green(s): return c("32", s)
def yellow(s): return c("33", s)
def red(s): return c("31", s)
def cyan(s): return c("36", s)
def logo(): return c("38;5;215", "●") + c("38;5;117", "◯")   # the Binary Star mark: Pollux, Castor
def boxname(b): return c({"castor": "1;38;5;117", "pollux": "1;38;5;215"}.get(b, "1"), b)   # each box in its logo colour


def ssh_target(box):
    if box == ME:
        return None
    return f"{box}-link" if ME in BOXES else box     # box to box over the cable; Mac uses ~/.ssh/config


def on(box, cmd, timeout=25):
    t = ssh_target(box)
    argv = ["bash", "-c", cmd] if t is None else ["ssh", "-n", "-o", "ConnectTimeout=6", "-o", "BatchMode=yes", t, cmd]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else None
    except (subprocess.TimeoutExpired, OSError):
        return None


def prom(query):
    out = on("pollux", "curl -s -m 10 localhost:9090/api/v1/query --data-urlencode " +
             "'query=" + query.replace("'", "'\\''") + "'")
    try:
        return json.loads(out)["data"]["result"]
    except (TypeError, ValueError, KeyError):
        return None


def gb(b):
    b = float(b)
    return f"{b / 1e12:.2f} TB" if b >= 1e12 else f"{b / 1e9:.1f} GB" if b >= 1e9 else f"{b / 1e6:.0f} MB"


def dur(s):
    if s is None:
        return ""
    s = int(s)
    return f"{s // 3600}h {s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60} min" if s >= 60 else f"{s} s"


def bar(frac, width=24):
    frac = max(0.0, min(1.0, frac))
    full = int(frac * width)
    return c("35", "█" * full) + dim("░" * (width - full))


def box_of(metric):
    return metric.get("instance", "").split(":")[0]


# --------------------------------------------------------------------------- sections

BOX_CMD = r"""
echo "containers=$(docker ps --format '{{.Names}}' | sort | tr '\n' ' ')"
echo "running=$(curl -s -m 3 localhost:8080/running 2>/dev/null)"
echo "cluster=$(curl -s -m 3 -o /dev/null -w '%{http_code}' localhost:8081/health 2>/dev/null)"
d=$(ls -d /sys/class/drm/card[0-9]/device | head -1)
echo "gtt=$(cat $d/mem_info_gtt_used 2>/dev/null) $(cat $d/mem_info_gtt_total 2>/dev/null)"
echo "disk=$(df -B1 --output=avail,size /srv/models 2>/dev/null | tail -1)"
echo "uptime=$(cut -d. -f1 /proc/uptime)"
echo "uplink=$(cat /run/bstar-uplink 2>/dev/null)"
"""
WANT = {"castor": ["llm", "fetcher", "bstar-exporter", "bstar-nas-exporter", "node-exporter"],
        "pollux": ["llm", "fetcher", "bstar-exporter", "bstar-nas-exporter", "node-exporter", "litellm", "litellm-db", "open-webui",
                   "prometheus", "grafana"]}


def boxes():
    print(bold("Boxes"))
    for b in BOXES:
        out = on(b, BOX_CMD)
        if out is None:
            print(f"  {boxname(b):<8} {red('UNREACHABLE')}  (ssh {ssh_target(b) or b} failed)")
            continue
        kv = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        names = kv.get("containers", "").split()
        missing = [n for n in WANT[b] if n not in names]
        extra = [n for n in names if n.startswith("binarystar-")]
        try:
            running = [m["model"] + ("" if m.get("state") == "ready" else f" ({m.get('state')})")
                       for m in json.loads(kv.get("running") or "{}").get("running", [])]
        except ValueError:
            running = None
        loaded = ("cluster mode on :8081" if kv.get("cluster") == "200" else
                  red("model server not answering") if running is None else
                  ", ".join(running) if running else dim("idle (nothing loaded)"))
        used, total = (kv.get("gtt", "").split() + ["0", "0"])[:2]
        avail, size = (kv.get("disk", "").split() + ["0", "0"])[:2]
        up = int(kv.get("uptime") or 0)
        svc = green("all services up") if not missing else red("down: " + ", ".join(missing))
        if extra:
            svc += "  " + yellow("cluster: " + ", ".join(extra))
        net = {"gateway": green("own cable, shared"), "gateway-wifi": yellow("own Wi-Fi, shared (router cable slow)"),
               "client": cyan("cable via the other box"),
               "wifi": yellow("Wi-Fi")}.get(kv.get("uplink", ""), dim("Wi-Fi (uplink service off)"))
        print(f"  {boxname(b):<8} {svc}   {dim('up ' + dur(up))}   network: {net}")
        print(f"           loaded  {loaded}")
        if total and int(total):
            print(f"           GPU mem {bar(int(used) / int(total), 16)} {gb(used)} of {gb(total)}"
                  f"    disk free {gb(avail)} of {gb(size)}")
    print()


def downloads():
    print(bold("Downloads"))
    have = prom("bstar_download_bytes")
    if have is None:
        print("  " + red("Prometheus on pollux not answering") + "\n")
        return
    total = {(box_of(r["metric"]), r["metric"]["model"]): float(r["value"][1]) for r in prom("bstar_download_total_bytes") or []}
    rate = {(box_of(r["metric"]), r["metric"]["model"]): float(r["value"][1]) for r in prom("rate(bstar_download_bytes[5m])") or []}
    state = {(box_of(r["metric"]), r["metric"]["model"]): r["metric"]["state"]
             for r in prom("bstar_download_state == 1") or []}
    rows = []
    for r in have:
        k = (box_of(r["metric"]), r["metric"]["model"])
        rows.append((k, float(r["value"][1]), total.get(k, 0), rate.get(k, 0), state.get(k, "?")))
    active = [x for x in rows if x[4] != "done"]
    done = [x for x in rows if x[4] == "done"]
    if not active:
        print("  " + dim("nothing downloading"))
    for (b, m), h, t, r, st in sorted(active):
        frac = h / t if t else 0
        eta = (t - h) / r if r > 0 else None
        st_c = {"downloading": cyan, "stalled": red, "waiting": yellow, "failed": red}.get(st, str)(st)
        print(f"  {b:<7} {m}")
        print(f"          {bar(frac)} {frac * 100:5.1f}%  {gb(h)} of {gb(t)}  "
              f"{(gb(r) + '/s') if r > 0 else '':>10}  {('~' + dur(eta) + ' left') if eta else ''}  {st_c}")
    if done:
        print("  " + dim("finished: " + ", ".join(sorted(f"{m.split('/')[1]} ({b})" for (b, m), *_ in done))))
    print()


def nas():
    print(bold("NAS copies"))
    rows = prom("bstar_model_bytes")
    if rows is None:
        print("  " + red("Prometheus on pollux not answering") + "\n")
        return
    nas_size = {r["metric"]["model"]: float(r["value"][1]) for r in rows if r["metric"].get("where") == "nas"}
    local = {}
    for r in rows:
        if r["metric"].get("where") == "local":
            local.setdefault(r["metric"]["model"], {})[box_of(r["metric"])] = float(r["value"][1])
    unsynced = {}   # model -> {box: bytes of that box's files the NAS lacks}, compared file by file
    for r in prom("bstar_model_unsynced_bytes") or []:
        unsynced.setdefault(r["metric"]["model"], {})[box_of(r["metric"])] = float(r["value"][1])
    downloading = {r["metric"]["model"] for r in prom('bstar_download_state{state=~"downloading|stalled"} == 1') or []}
    missing = []
    for m, per_box in sorted(local.items()):
        biggest = max(per_box.values())
        if m in downloading:
            continue
        lacking = {b: n for b, n in unsynced.get(m, {}).items() if n > 0}
        if lacking:   # the NAS may hold more of a model (another quant) and still lack this box's files
            where = ", ".join(sorted(lacking))
            missing.append(f"  {yellow('missing' if m not in nas_size else 'partial')}  {m}  "
                           f"{dim(f'({gb(max(lacking.values()))} not on NAS; on {where})')}")
        elif m not in unsynced and nas_size.get(m, 0) < biggest * 0.999:   # exporter without the file check
            where = ", ".join(sorted(per_box))
            missing.append(f"  {yellow('missing' if m not in nas_size else 'partial')}  {m}  "
                           f"{dim(f'({gb(nas_size.get(m, 0))} of {gb(biggest)} on NAS; on {where})')}")
    free = prom("max(bstar_nas_avail_bytes)")
    size = prom("max(bstar_nas_size_bytes)")
    if free and size:
        f, s = float(free[0]["value"][1]), float(size[0]["value"][1])
        print(f"  {bar(1 - f / s, 16)} {gb(s - f)} used, {gb(f)} free   {len(nas_size)} models on the NAS")
    print("\n".join(missing) if missing else "  " + green("every finished model is on the NAS"))
    if downloading:
        print("  " + dim("still downloading, copied when done: " + ", ".join(sorted(m.split('/')[1] for m in downloading))))
    print()


JOBS_CMD = r"""
pgrep -af '[p]ull\.sh|[a]fter-|[n]as\.sh|[r]sync |[h]f download|[c]url -fL' | grep -v pgrep | cut -c1-200
for f in ~/pull-*.log ~/after-*.log ~/nas-push.log; do
  [ -f "$f" ] || continue
  age=$(( $(date +%s) - $(stat -c %Y "$f") ))
  [ $age -lt 21600 ] || continue
  last=$(tail -c 2000 "$f" | tr '\r' '\n' | grep -v '^\s*$' | tail -1 | cut -c1-110)
  echo "LOG $age $(basename $f) $last"
done
"""


def jobs():
    print(bold("Background jobs"))
    for b in BOXES:
        out = on(b, JOBS_CMD)
        if out is None:
            print(f"  {b:<7} {red('unreachable')}")
            continue
        procs, logs = [], []
        for line in out.splitlines():
            if line.startswith("LOG "):
                _, age, name, *rest = line.split(" ", 3) + [""]
                logs.append((int(age), name, rest[0] if rest else ""))
            elif line.strip():
                cmd = line.split(None, 1)[1] if " " in line else line
                if cmd.startswith(("sh -c", "bash -c")):   # the shell wrapper of a job listed anyway
                    continue
                for key, label in (("pull.sh", "pull.sh " + cmd.split("pull.sh", 1)[-1].strip()),
                                   ("after-", "then copies (" + cmd.split("/")[-1].split()[0].removesuffix(".sh") + ")"),
                                   ("nas.sh", "NAS copy " + cmd.split("nas.sh", 1)[-1].strip()),
                                   ("rsync", "rsync copy"), ("hf download", None), ("curl -fL", None)):
                    if key in cmd:
                        if label:
                            procs.append(label)
                        break
        uniq = list(dict.fromkeys(procs))
        print(f"  {b:<7} " + (", ".join(uniq) if uniq else dim("nothing running")))
        for age, name, last in sorted(logs):
            print(f"          {dim(name + ' (' + dur(age) + ' ago):')} {last or dim('(waiting, nothing written yet)')}")
    print()


def main():
    watch = "--watch" in sys.argv
    while True:
        if watch and COLOR:
            print("\033[2J\033[H", end="")
        print(logo() + " " + bold("Binary Star") + dim(f"  {time.strftime('%Y-%m-%d %H:%M:%S')}  from {ME}") + "\n")
        for section in (boxes, downloads, nas, jobs):
            section()
        print(dim("Grafana http://pollux:3001 · models http://pollux/models/ · chat http://pollux:3000"))
        if not watch:
            return
        time.sleep(30)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
