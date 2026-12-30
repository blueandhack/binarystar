#!/usr/bin/env python3
"""Binary Star exporter: every 15s writes a textfile for node_exporter's textfile collector.

Two containers run it (ops/compose.yaml). "exporter" (MODE=main, bstar.prom) has everything but
the NAS and never touches it. "nas-exporter" (MODE=nas, bstar_nas.prom) sizes the models on the
NAS and compares them with this box's copies. They are apart because the NAS is an NFS mount: when
it stops answering, a process reading it waits in the kernel and can't even be killed until it
answers again, so a NAS stall can stop only the NAS numbers, never the rest.

Models   which models this box offers and which are loaded (llama-swap), live tokens and
         requests for each loaded model, and cluster mode (castor :8081).
Storage  size of every model on this box (main) and on the NAS, and the NAS's capacity (nas).
GPU      use and memory straight from the amdgpu driver (llama-swap reports them only while
         a model is loaded).
Network  what each network port is: the router cable, the link to the other box, Wi-Fi, a cable
         with no router, or unplugged; and which one this box's internet traffic leaves by. Its
         speed and traffic come from node_exporter, joined on the device label.
Downloads progress of each model pull.sh or the fetcher fetches: each records the expected size in
         MODELS_DIR/.downloads/<org>__<repo>.json; partial files count as progress. A note that says
         how its download ended (done, failed, cancelled) is believed over the files, which may
         since have been deleted.

Standard library only; runs in the "exporter" service of ops/compose.yaml.
"""
import fnmatch
import json
import os
import pathlib
import re
import threading
import time
import urllib.request

MODELS = pathlib.Path(os.environ.get("MODELS", "/models"))
NAS = pathlib.Path(os.environ.get("NAS", "/nas"))
MODE = os.environ.get("MODE", "main")       # main or nas, as above
OUT = pathlib.Path(os.environ.get("OUT", "/textfile/bstar_nas.prom" if MODE == "nas" else "/textfile/bstar.prom"))
SWAP = os.environ.get("LLAMA_SWAP", "http://127.0.0.1:8080")
CLUSTER = os.environ.get("CLUSTER", "http://127.0.0.1:8081")
EVERY = 15
NAS_EVERY = 4          # walk the NAS every 4th pass (once a minute)
STALLED_AFTER = 300    # partial files untouched this long: the download is stalled
PARTIAL = (".part", ".incomplete")


def fetch(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode()


def esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


class Out:
    def __init__(self):
        self.lines, self.seen = [], set()

    def add(self, metric, value, help_="", **labels):
        if metric not in self.seen:
            self.seen.add(metric)
            self.lines.append(f"# HELP {metric} {help_ or metric}")
            self.lines.append(f"# TYPE {metric} gauge")
        lab = ",".join(f'{k}="{esc(v)}"' for k, v in labels.items())
        self.lines.append(f"{metric}{{{lab}}} {value}" if lab else f"{metric} {value}")


def files_under(p):
    for root, _dirs, files in os.walk(p):
        for f in files:
            full = os.path.join(root, f)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            yield os.path.relpath(full, p), st.st_size, st.st_mtime


def model_dirs(base):
    try:
        orgs = [o for o in base.iterdir() if o.is_dir() and not o.name.startswith(".")]
    except OSError:
        return []
    return sorted(f"{o.name}/{r.name}" for o in orgs for r in o.iterdir()
                  if r.is_dir() and not r.name.startswith("."))


def gpu(out):
    for dev in sorted(pathlib.Path("/sys/class/drm").glob("card[0-9]/device")):
        def rd(f):
            try:
                return int((dev / f).read_text().split()[0])
            except (OSError, ValueError, IndexError):
                return None
        busy, used, total, vram = rd("gpu_busy_percent"), rd("mem_info_gtt_used"), rd("mem_info_gtt_total"), rd("mem_info_vram_used")
        if busy is None:
            continue
        out.add("bstar_gpu_busy_percent", busy, "GPU use")
        if used is not None:
            out.add("bstar_gpu_memory_used_bytes", used + (vram or 0), "GPU memory in use (GTT plus VRAM)")
        if total is not None:
            out.add("bstar_gpu_memory_limit_bytes", total, "GTT limit set by host/setup.sh")
        return


LINKNET = os.environ.get("LINKNET", "10.77.0.0")   # the link between the boxes (host/uplink.sh)


def network(out):
    """bstar_net_port{device,role,internet}: the same rule as host/uplink.sh, read from the
    routing table (the container shares the host's network, so /proc/net/route is the host's)."""
    def ip(h):   # /proc/net/route writes addresses as little-endian hex
        return ".".join(str(int(h[i:i + 2], 16)) for i in (6, 4, 2, 0))
    routes = [ln.split() for ln in pathlib.Path("/proc/net/route").read_text().splitlines()[1:]]
    best = min((int(r[6]), r[0]) for r in routes if r[1] == "00000000") if any(r[1] == "00000000" for r in routes) else (0, "")
    for dev in sorted(pathlib.Path("/sys/class/net").iterdir()):
        if not (dev / "device").exists() or (dev / "type").read_text().strip() != "1":
            continue   # physical ports only: no bridges, Docker, Tailscale or loopback
        mine = [r for r in routes if r[0] == dev.name]
        try:
            carrier = (dev / "carrier").read_text().strip() == "1"
        except OSError:   # reading carrier fails while the port is down
            carrier = False
        if (dev / "wireless").exists():
            role = "wifi"
        elif any(ip(r[1]) == LINKNET for r in mine):
            role = "link"
        elif any(r[1] == "00000000" and not ip(r[2]).startswith(LINKNET.rsplit(".", 2)[0]) for r in mine):
            role = "router"
        else:
            role = "cable" if carrier else "unplugged"
        out.add("bstar_net_port", 1, "what each network port is; internet=1 on the one the default route leaves by",
                device=dev.name, role=role, internet=int(dev.name == best[1]))


def models(out):
    try:
        offered = json.loads(fetch(f"{SWAP}/v1/models"))["data"]
        running = {m["model"]: m.get("state", "") for m in json.loads(fetch(f"{SWAP}/running"))["running"]}
        out.add("bstar_llamaswap_up", 1, "llama-swap answers on :8080")
    except Exception:
        out.add("bstar_llamaswap_up", 0, "llama-swap answers on :8080")
        offered, running = [], {}
    for m in offered:
        mid = m["id"]
        state = running.get(mid, "unloaded")
        out.add("bstar_model_loaded", 1 if state == "ready" else 0,
                "1 while the model is loaded and ready", model=mid, name=m.get("name", mid), state=state)
        if state == "ready":
            llama_metrics(out, f"{SWAP}/upstream/{mid}/metrics", mid)
    try:
        fetch(f"{CLUSTER}/health")
        out.add("bstar_cluster_serving", 1, "1 while cluster mode serves on castor :8081")
        llama_metrics(out, f"{CLUSTER}/metrics", "cluster")
    except Exception:
        out.add("bstar_cluster_serving", 0, "1 while cluster mode serves on castor :8081")


def llama_metrics(out, url, model):
    """Re-export llama-server's own counters (tokens, requests) with a model label.
    Loom's and StrixFold's token counters are re-exported under the llama.cpp names, so the token-rate
    panels show their models too. Neither gives a generation time, so the writing-speed panel does not."""
    try:
        text = fetch(url)
    except Exception:
        return
    for ln in text.splitlines():
        # llamacpp:tokens_predicted_total 123
        # llamacpp:spec_decode_num_accepted_tokens_per_pos_total{position="0"} 6   (with drafting on)
        m = LLAMA_LINE.match(ln)
        if m:
            name, labels, val = m.groups()
            extra = dict(LABEL.findall(labels or ""))
            extra.pop("model", None)
            out.add("bstar_llm_" + name, val, "llama-server llamacpp:" + name, model=model, **extra)
            continue
        m = LOOM_LINE.match(ln)
        if m:
            name = LOOM_NAMES[m.group(1)]
            out.add("bstar_llm_" + name, m.group(2), "llama-server llamacpp:" + name, model=model)


LLAMA_LINE = re.compile(r"^llamacpp:([a-zA-Z_][a-zA-Z0-9_]*)(?:\{(.*)\})?\s+(\S+)$")
# loom_serve_model_output_tokens_total{model="...",kind="text",incarnation="1"} 135
# Loom, and StrixFold (tensorfold: DeepSeek in cluster mode)
LOOM_LINE = re.compile(r"^(?:loom_serve_model_|tensorfold:)(input_tokens_total|output_tokens_total|prompt_tokens_total"
                       r"|generation_tokens_total|requests_running|requests_waiting)(?:\{[^}]*\})?\s+(\S+)$")
LOOM_NAMES = {"input_tokens_total": "prompt_tokens_total", "output_tokens_total": "tokens_predicted_total",
              "prompt_tokens_total": "prompt_tokens_total", "generation_tokens_total": "tokens_predicted_total",
              "requests_running": "requests_processing", "requests_waiting": "requests_deferred"}
LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')


NAS_CACHE = {"size": None, "avail": None, "models": {}, "files": {}, "at": None}   # last NAS walk, reused between walks


def backed_up(rel):
    """Files nas.sh copies: not Hugging Face's .cache, rsync's temporary files, *.lock or *.incomplete."""
    return not any(part.startswith(".") for part in rel.split(os.sep)) and not rel.endswith((".lock", ".incomplete"))


def nas_walk():
    """Size every model on the NAS. Runs in its own thread: on NFS, even a size check on a file
    that is still being written waits until all of that file's buffered data reaches the NAS,
    which over Wi-Fi can take an hour. rsync's hidden temporary files (".name.XXXXXX") are
    skipped for the same reason; a model shows up once its copy is finished."""
    try:
        st = os.statvfs(NAS)
        files = {m: {rel: size for rel, size, _m in files_under(NAS / m) if backed_up(rel)}
                 for m in model_dirs(NAS)}
        NAS_CACHE.update(size=st.f_blocks * st.f_frsize, avail=st.f_bavail * st.f_frsize, files=files,
                         models={m: sum(f.values()) for m, f in files.items()}, at=time.time())
    except OSError:
        NAS_CACHE.update(size=None, avail=None, models={}, files={})


NAS_THREAD = None


def storage_local(out):
    for m in model_dirs(MODELS):
        out.add("bstar_model_bytes", sum(size for _rel, size, _m in files_under(MODELS / m)), "model size",
                model=m, where="local")


def storage_nas(out, nas_too):
    """The NAS side, from the last walk (nas_walk runs in its own thread, so this file is still
    written while a walk waits on the NAS; bstar_nas_walk_seconds says how old the walk is)."""
    global NAS_THREAD
    if NAS_CACHE.get("at"):   # compared file by file: a NAS copy of another quant is not this one
        for m in model_dirs(MODELS):
            on_nas = NAS_CACHE["files"].get(m, {})
            out.add("bstar_model_unsynced_bytes",
                    sum(size for rel, size, _m in files_under(MODELS / m) if backed_up(rel) and on_nas.get(rel) != size),
                    "bytes of this box's copy that the NAS lacks", model=m)
    if nas_too and (NAS_THREAD is None or not NAS_THREAD.is_alive()):   # never two walks at once
        NAS_THREAD = threading.Thread(target=nas_walk, daemon=True)
        NAS_THREAD.start()
    for m, b in NAS_CACHE["models"].items():
        out.add("bstar_model_bytes", b, "model size", model=m, where="nas")
    if NAS_CACHE["size"]:
        out.add("bstar_nas_size_bytes", NAS_CACHE["size"], "NAS volume size")
        out.add("bstar_nas_avail_bytes", NAS_CACHE["avail"], "NAS free space")
    if NAS_CACHE.get("at"):
        out.add("bstar_nas_walk_seconds", int(NAS_CACHE["at"]), "when the NAS was last sized")


def downloads(out):
    now = time.time()
    for mf in sorted((MODELS / ".downloads").glob("*.json")):
        try:
            d = json.loads(mf.read_text())
        except (OSError, ValueError):
            continue
        repo, pat, total = d["repo"], d["pattern"], int(d.get("total") or 0)
        done = partial = 0
        newest = 0.0
        pat_dir = os.path.dirname(pat)
        for rel, size, mtime in files_under(MODELS / repo):
            if rel.startswith(".cache/huggingface/download/") and rel.endswith(".incomplete"):
                inner = os.path.dirname(rel[len(".cache/huggingface/download/"):])
                if fnmatch.fnmatch(inner, pat_dir) or inner == pat_dir:
                    partial += size
                    newest = max(newest, mtime)
            elif rel.endswith(".part") and fnmatch.fnmatch(rel[:-5], pat):
                partial += size
                newest = max(newest, mtime)
            elif not rel.startswith(".") and fnmatch.fnmatch(rel, pat):
                done += size
        have = done + partial
        ended = d.get("status")
        if partial and now - newest < STALLED_AFTER:
            state = "downloading"
        elif ended == "done" or (total and done >= total * 0.999):
            state = "done"
        elif ended in ("failed", "cancelled"):
            state = "failed"
        elif partial:
            state = "stalled"
        else:
            state = "waiting"
        lab = {"model": repo, "pattern": pat}
        out.add("bstar_download_bytes", have, "bytes on disk so far, partial files included", **lab)
        out.add("bstar_download_total_bytes", total, "expected size", **lab)
        for s in ("downloading", "stalled", "waiting", "done", "failed"):
            out.add("bstar_download_state", 1 if s == state else 0, "download state", state=s, **lab)


def main():
    n = 0
    while True:
        out = Out()
        parts = ((lambda o: storage_nas(o, n % NAS_EVERY == 0)),) if MODE == "nas" else (gpu, models, downloads, storage_local, network)
        for part in parts:
            try:
                part(out)
            except Exception as e:  # one failing source must not blank the rest
                print("exporter:", type(e).__name__, e, flush=True)
        if MODE == "nas":
            out.add("bstar_nas_exporter_last_run_seconds", int(time.time()), "when bstar_nas.prom was written")
        else:
            out.add("bstar_exporter_last_run_seconds", int(time.time()), "when this file was written")
        tmp = OUT.with_suffix(".tmp")
        tmp.write_text("\n".join(out.lines) + "\n")
        os.replace(tmp, OUT)
        n += 1
        time.sleep(EVERY)


if __name__ == "__main__":
    main()
