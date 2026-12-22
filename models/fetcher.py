#!/usr/bin/env python3
"""Model fetcher: a web page on :8090 to download any GGUF model from Hugging Face to either box.

The library lists every model on the NAS and on both boxes, each with its model card (the
Hugging Face facts and README, cached for a week), and copies a version from the NAS to a box or
from a box to the NAS. Paste a Hugging Face link (or org/repo) to get a new one. The page checks it first: which GGUF versions it has,
their sizes, whether there is room on the drive, whether it fits one box's GPU memory or needs
cluster mode, and whether this box or the NAS already has it. Then it downloads the chosen
version one file at a time (resumes after drops, checks each file's SHA-256), optionally copies
it to the NAS, and can add it to the box's llama-swap config.

Runs on both boxes ("fetcher" in models/compose.yaml). Either box's page shows both: requests
for the other box go to its fetcher over the private link. People open it through the hub, at
http://<box>/models/, which asks for the hub's password and passes each request on (hub/server.py).
So :8090 itself answers only this box (the hub) and the other box's fetcher over the link; a browser
that opens it directly is sent to /models/ on the hub.

Standard library only.
"""
import fnmatch
import gzip
import hashlib
import http.server
import ipaddress
import json
import os
import pathlib
import re
import shutil
import socketserver
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BOX = os.environ.get("BOX", "box")
PEERS = dict(p.split("=", 1) for p in os.environ.get("PEERS", "").split(",") if "=" in p)
PEER_IPS = {urllib.parse.urlsplit(u).hostname for u in PEERS.values()} - {None}   # the boxes' link addresses
MODELS = pathlib.Path(os.environ.get("MODELS", "/models"))
NAS = pathlib.Path(os.environ.get("NAS", "/nas"))
TOKEN_FILE = pathlib.Path(os.environ.get("HF_TOKEN_FILE", "/hf/token"))
LLM_CONFIG = pathlib.Path(os.environ.get("LLM_CONFIG_FILE", "/llm-config/config.yaml"))
PORT = int(os.environ.get("PORT", "8090"))
GiB = 2**30
ONE_BOX = 104 * GiB      # weights that fit one box's 114 GiB GPU limit with room for context
CLUSTER = 200 * GiB      # both boxes together over llama.cpp RPC; the limit cluster/serve.sh enforces
JOBS = MODELS / ".downloads"
PULL_STALL = 600         # a pull.sh download none of whose files changed for this long has stopped
HF = "https://huggingface.co"

lock = threading.Lock()
wake = threading.Event()
cancelled = set()          # job ids asked to stop
speed = {}                 # job id -> [(time, bytes)] over the last minute, for speed


# --------------------------------------------------------------------------- Hugging Face

class _NoAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """Keep the token for huggingface.co only, never send it on to the file CDN."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).hostname != "huggingface.co":
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


opener = urllib.request.build_opener(_NoAuthOnRedirect)


def hf_request(url, headers=None):
    h = dict(headers or {})
    h.setdefault("User-Agent", "binarystar-fetcher")
    if TOKEN_FILE.exists():
        h["Authorization"] = "Bearer " + TOKEN_FILE.read_text().strip()
    return urllib.request.Request(url, headers=h)


def hf_json(path):
    with opener.open(hf_request(HF + path), timeout=30) as r:
        return json.load(r)


def downloads(repo, info):
    """Hugging Face's monthly download count, or None when it doesn't count this repo's downloads.
    It counts only formats it knows (GGUF, safetensors with a config.json, ...); for the rest, such
    as Halogen's .hgn files, the API still says 0, and only the repo's page says "not tracked"."""
    n = info.get("downloads") or 0
    if n:
        return n
    try:
        with opener.open(hf_request(f"{HF}/{repo}"), timeout=15) as r:
            page = r.read(600_000).decode("utf-8", "replace")
        return None if "Downloads are not tracked" in page else 0
    except (urllib.error.HTTPError, OSError):
        return 0


def parse_link(text):
    """huggingface.co links in every common shape, or plain org/repo. Returns (repo, subpath)."""
    t = text.strip().strip("/")
    t = re.sub(r"^(https?://)?(www\.)?(huggingface\.co|hf\.co)/", "", t)
    t = t.split("?")[0].split("#")[0]
    parts = t.split("/")
    if len(parts) < 2 or not all(re.fullmatch(r"[\w.-]+", p) for p in parts[:2]):
        raise ValueError("Paste a Hugging Face model link, like https://huggingface.co/unsloth/Qwen3-Coder-Next-GGUF")
    repo, rest = "/".join(parts[:2]), parts[2:]
    sub = "/".join(rest[2:]) if len(rest) >= 2 and rest[0] in ("tree", "blob", "resolve") else ""
    return repo, sub


SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
PARTS = re.compile(r"\.gguf\.part(\d+)of(\d+)$", re.I)


def options_for(files):
    """Group a repo's GGUF files into the versions a person picks from (one quantization each)."""
    groups = {}
    for f in files:
        p = f["path"]
        low = p.lower()
        if not (low.endswith(".gguf") or PARTS.search(low)):
            continue
        d, name = os.path.split(p)
        if d and (SPLIT.search(name) or len([x for x in files if os.path.dirname(x["path"]) == d]) > 1):
            key, pattern, label = d, f"{d}/*", d
        elif SPLIT.search(name):
            base = SPLIT.sub("", name)
            key, pattern, label = base, os.path.join(d, base + "-*-of-*.gguf"), base
        elif PARTS.search(name):
            base = PARTS.sub(".gguf", name)
            key, pattern, label = base, os.path.join(d, base + ".part*"), base
        else:
            key, pattern, label = p, p, name
        g = groups.setdefault(key, {"label": label, "pattern": pattern, "files": [], "bytes": 0})
        g["files"].append(p)
        g["bytes"] += f.get("size", 0)
    out = []
    for g in groups.values():
        g["files"].sort()
        g["parts"] = bool(PARTS.search(g["files"][0]))
        g["mmproj"] = "mmproj" in g["label"].lower()
        g["fits"] = ("vision add-on" if g["mmproj"] else
                     "one box" if g["bytes"] <= ONE_BOX else
                     "cluster mode" if g["bytes"] <= CLUSTER else "too big")
        g["tight"] = (96 * GiB < g["bytes"] <= ONE_BOX) or (185 * GiB < g["bytes"] <= CLUSTER)
        out.append(g)
    return sorted(out, key=lambda g: (g["mmproj"], g["bytes"]))


def check(link):
    repo, sub = parse_link(link)
    try:
        info = hf_json(f"/api/models/{repo}")
        files = hf_json(f"/api/models/{repo}/tree/main?recursive=true")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ValueError(f"{repo} is gated or private. Accept its license on huggingface.co with the account "
                             "whose token is on the boxes, then check again.")
        if e.code == 404:
            raise ValueError(f"No model called {repo} on Hugging Face.")
        raise
    files = [f for f in files if f.get("type") == "file"]
    opts = options_for(files)
    for o in opts:
        o["here"] = have_bytes(MODELS, repo, o["pattern"]) >= o["bytes"]
        o["on_nas"] = (off_thread("nas_ok", nas_ok, False) and
                       off_thread(("have", repo, o["pattern"]), lambda pat=o["pattern"]: have_bytes(NAS, repo, pat), 0)
                       >= o["bytes"])
        o["selected"] = bool(sub) and (o["pattern"] == sub or fnmatch.fnmatch(sub, o["pattern"])
                                       or o["pattern"].startswith(sub.rstrip("/") + "/"))
    st = os.statvfs(MODELS)
    return {"repo": repo, "box": BOX, "options": opts, "free": st.f_bavail * st.f_frsize,
            "gated": bool(info.get("gated")), "downloads": downloads(repo, info), "likes": info.get("likes", 0),
            "license": (info.get("cardData") or {}).get("license", ""),
            "safetensors_only": not opts and any(f["path"].endswith(".safetensors") for f in files),
            "search": f"{HF}/models?search={urllib.parse.quote(repo.split('/')[1] + ' gguf')}"}


# --------------------------------------------------------------------------- files

def files_matching(base, repo, pattern):
    root = base / repo
    if not root.is_dir():
        return []
    out = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), root)
            if fnmatch.fnmatch(rel, pattern):
                out.append(rel)
    return out


def have_bytes(base, repo, pattern):
    total = 0
    for rel in files_matching(base, repo, pattern):
        try:
            total += (base / repo / rel).stat().st_size
        except OSError:
            pass
    joined = PARTS.sub(".gguf", pattern.replace(".part*", ".part1of1")) if ".part*" in pattern else None
    if joined and (base / repo / joined).exists():
        total = max(total, (base / repo / joined).stat().st_size)
    return total


def off_thread(key, fn, default, wait=2.0):
    """fn() for a page request, waiting at most `wait` seconds. On NFS even a size check on a file
    that is being written waits until that file's buffered data reaches the NAS (an hour over
    Wi-Fi, if another program buffered gigabytes), and such a wait can't be interrupted. So the
    call runs in a helper thread; a page gets the last answer instead of hanging, and a call
    still stuck is never started twice."""
    slot = NAS_CALLS.setdefault(key, {"t": None, "v": default})
    if slot["t"] is None or not slot["t"].is_alive():
        def go():
            try:
                slot["v"] = fn()
            except Exception:
                pass
        slot["t"] = threading.Thread(target=go, daemon=True)
        slot["t"].start()
    slot["t"].join(wait)
    return slot["v"]


NAS_CALLS = {}


def nas_ok():
    try:
        next(NAS.iterdir(), None)   # touching it mounts the NAS on demand
        return NAS.is_dir()
    except OSError:
        return False


def job_id(repo, pattern):
    return f"{repo}::{pattern}"


def job_file(repo):
    return JOBS / (repo.replace("/", "__") + ".json")


def load_jobs():
    jobs = []
    for f in sorted(JOBS.glob("*.json")):
        try:
            jobs.append(json.loads(f.read_text()))
        except (OSError, ValueError):
            pass
    return jobs


def save_job(j):
    JOBS.mkdir(parents=True, exist_ok=True)
    f = job_file(j["repo"])
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(j))
    os.replace(tmp, f)


def progress(j, base=None):
    """Bytes on disk for a job, partial files included (same rule as ops/bstar-exporter.py)."""
    return job_files(j, base)[0]


def job_files(j, base=None):
    """(bytes on disk for a job, partial files included; when the newest of those files was last
    written, 0 with none)."""
    root = (base or MODELS) / j["repo"]
    have, newest = 0, 0.0
    if root.is_dir():
        pat, pat_dir = j["pattern"], os.path.dirname(j["pattern"])
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                full = os.path.join(dirpath, f)
                rel = os.path.relpath(full, root)
                try:
                    st = os.lstat(full)
                except OSError:
                    continue
                if rel.startswith(".cache/huggingface/download/") and rel.endswith(".incomplete"):
                    inner = os.path.dirname(rel[len(".cache/huggingface/download/"):])
                    counts = fnmatch.fnmatch(inner, pat_dir) or inner == pat_dir
                elif rel.endswith(".part") and fnmatch.fnmatch(rel[:-5], pat):
                    counts = True
                else:
                    counts = not rel.startswith(".") and fnmatch.fnmatch(rel, pat)
                if counts:
                    have += st.st_size
                    newest = max(newest, st.st_mtime)
        if j.get("parts"):
            joined = root / PARTS.sub(".gguf", j["files"][0]) if j.get("files") else None
            if joined and joined.exists():
                st = joined.stat()
                have, newest = max(have, st.st_size), max(newest, st.st_mtime)
    return have, newest


def job_view(j):
    jid = job_id(j["repo"], j["pattern"])
    newest = 0.0
    if str(j.get("status", "")).startswith("copying") and jid in COPIED:
        have = COPIED[jid]               # counted by the copy itself: no file checks on the NAS
    elif j.get("status") == "copying to NAS":
        have = off_thread(("progress", j["repo"], j["pattern"]), lambda: progress(j, NAS), 0)
    else:
        have, newest = job_files(j)
    total = j.get("total") or 0
    status = j.get("status")
    note = j.get("note", "")
    if not status:  # started by pull.sh: infer from the files
        if total and have >= total * 0.999:
            status = "done"
        elif time.time() - max(newest, j.get("started") or 0) > PULL_STALL:
            # pull.sh records how each download ends, but a run killed outright, or a folder deleted
            # by hand, records nothing: with none of its files written for a while, no pull.sh is
            # on it. (The hub and host/autoupdate.py count a download as running until it ends.)
            status, note = "failed", f"pull.sh stopped: none of its files changed for {PULL_STALL // 60} minutes"
        else:
            status = "downloading (pull.sh)"
    if status == "done" and total and have < total * 0.999:
        # Finished, then deleted from this box (the job's note outlives the files): say so rather
        # than show a done job at 0% with a Serve button for files that aren't there.
        status = "deleted"
        on_nas = j.get("push_nas") or j.get("source") in ("nas", "box")
        note = (f"Deleted from {BOX} after it finished. "
                + (f"It was copied to the NAS: Copy to {BOX} in the Library brings it back." if on_nas
                   else "Download it again to bring it back."))
    jid = job_id(j["repo"], j["pattern"])
    now = time.time()
    samples = [x for x in speed.get(jid, []) if now - x[0] <= 60 and x[1] <= have] + [(now, have)]
    speed[jid] = samples
    span = samples[-1][0] - samples[0][0]
    rate = (samples[-1][1] - samples[0][1]) / span if span >= 5 else 0.0
    served = False
    if status == "done":
        served = f"/models/{j['repo']}/" in served_text()
    return {**j, "box": BOX, "have": have, "rate": rate, "status": status, "note": note, "served": served,
            "eta": (total - have) / rate if rate > 0 and total > have else None}


# --------------------------------------------------------------------------- the worker

class Cancelled(Exception):
    pass


def fetch_file(j, f):
    """One file from Hugging Face into <file>.part with Range resumes, then SHA-256, then rename."""
    jid = job_id(j["repo"], j["pattern"])
    dest = MODELS / j["repo"] / f["path"]
    if dest.exists() and dest.stat().st_size == f["size"]:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    url = f"{HF}/{j['repo']}/resolve/main/{urllib.parse.quote(f['path'])}"
    for attempt in range(1, 61):
        have = part.stat().st_size if part.exists() else 0
        if have >= f["size"]:
            break
        try:
            req = hf_request(url, {"Range": f"bytes={have}-"} if have else {})
            with opener.open(req, timeout=60) as r:
                mode = "ab" if have and r.status == 206 else "wb"
                with open(part, mode) as out:
                    while True:
                        if jid in cancelled:
                            raise Cancelled()
                        chunk = r.read(4 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
        except Cancelled:
            raise
        except Exception as e:
            j["note"] = f"connection dropped ({type(e).__name__}); retry {attempt} resumes where it stopped"
            save_job(j)
            for _ in range(min(60, 5 * attempt)):
                if jid in cancelled:
                    raise Cancelled()
                time.sleep(1)
    if part.stat().st_size != f["size"]:
        raise RuntimeError(f"{f['path']}: got {part.stat().st_size} of {f['size']} bytes after 60 tries")
    sha = (f.get("lfs") or {}).get("oid")
    if sha:
        j["status"], j["note"] = "checking", f"checking SHA-256 of {os.path.basename(f['path'])}"
        save_job(j)
        h = hashlib.sha256()
        with open(part, "rb") as fh:
            while chunk := fh.read(16 << 20):
                if jid in cancelled:
                    raise Cancelled()
                h.update(chunk)
        if h.hexdigest() != sha:
            part.unlink()
            raise RuntimeError(f"{f['path']}: checksum mismatch, deleted; start it again")
    os.replace(part, dest)
    j["status"], j["note"] = "downloading", ""
    save_job(j)


COPIED = {}   # job id -> bytes copied so far, counted here so the page never has to ask the NAS


def copy_file(src, dest, jid, base=0):
    """Copy with resume through <dest>.part (NAS to box, or box to NAS). `base`: bytes of the
    job's files already copied, so COPIED holds the whole job's progress."""
    if dest.exists() and dest.stat().st_size == src.stat().st_size:
        COPIED[jid] = base + dest.stat().st_size
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    with open(src, "rb") as s, open(part, "ab" if have else "wb") as d:
        s.seek(have)
        n = 0
        COPIED[jid] = base + have
        while chunk := s.read(16 << 20):
            if jid in cancelled:
                raise Cancelled()
            d.write(chunk)
            COPIED[jid] += len(chunk)
            n += 1
            if n % 32 == 0:      # flush every 512MB: unflushed NFS data makes every reader wait
                d.flush()
                os.fsync(d.fileno())
    os.replace(part, dest)


def join_parts(j):
    """mradermacher-style file.gguf.part1of3 ... into one file.gguf."""
    root = MODELS / j["repo"]
    parts = sorted(j["files"], key=lambda p: int(PARTS.search(p).group(1)))
    target = root / PARTS.sub(".gguf", parts[0])
    j["status"], j["note"] = "joining", f"joining {len(parts)} parts into {target.name}"
    save_job(j)
    tmp = target.with_name(target.name + ".joining")
    with open(tmp, "wb") as out:
        for p in parts:
            with open(root / p, "rb") as fh:
                shutil.copyfileobj(fh, out, 16 << 20)
    os.replace(tmp, target)
    for p in parts:
        (root / p).unlink()


def run(j):
    jid = job_id(j["repo"], j["pattern"])
    try:
        if j["source"] == "box":
            if not nas_ok():
                raise RuntimeError("The NAS is not reachable.")
        elif j["source"] == "nas":
            j["status"] = "copying from NAS"
            save_job(j)
            base = 0
            for rel in sorted(files_matching(NAS, j["repo"], j["pattern"])):
                copy_file(NAS / j["repo"] / rel, MODELS / j["repo"] / rel, jid, base)
                base += (MODELS / j["repo"] / rel).stat().st_size
        else:
            j["status"] = "downloading"
            save_job(j)
            tree = {f["path"]: f for f in hf_json(f"/api/models/{j['repo']}/tree/main?recursive=true")
                    if f.get("type") == "file"}
            for p in j["files"]:
                fetch_file(j, tree[p])
            if j.get("parts"):
                join_parts(j)
        if (j.get("push_nas") or j["source"] == "box") and j["source"] != "nas" and nas_ok():
            j["status"], j["note"] = "copying to NAS", ""
            save_job(j)
            base = 0
            for rel in sorted(files_matching(MODELS, j["repo"], j["pattern"] if not j.get("parts")
                                             else PARTS.sub(".gguf", j["files"][0]))):
                copy_file(MODELS / j["repo"] / rel, NAS / j["repo"] / rel, jid, base)
                base += (MODELS / j["repo"] / rel).stat().st_size
        j["status"], j["note"], j["finished"] = "done", "", int(time.time())
    except Cancelled:
        j["status"], j["note"] = "cancelled", "stopped; Download again resumes it"
    except Exception as e:
        j["status"], j["note"] = "failed", str(e)[:300]
    finally:
        cancelled.discard(jid)
        COPIED.pop(jid, None)
        save_job(j)


def worker():
    """One job at a time per box, oldest first, so two downloads never fight over the Wi-Fi."""
    while True:
        with lock:
            queued = sorted((j for j in load_jobs() if j.get("status") == "queued"), key=lambda j: j.get("started", 0))
        if queued:
            run(queued[0])
        else:
            wake.wait(10)
            wake.clear()


def start_job(body):
    repo, pattern = body["repo"], body["pattern"]
    source = body.get("source", "hf")
    opt = next((o for o in options_for([f for f in hf_json(f"/api/models/{repo}/tree/main?recursive=true")
                                         if f.get("type") == "file"]) if o["pattern"] == pattern), None) \
        if source == "hf" else None
    if source == "hf" and not opt:
        raise ValueError("That version is no longer in the repo; check the link again.")
    if source in ("nas", "box"):        # NAS to this box, or this box to the NAS
        base = NAS if source == "nas" else MODELS
        files = sorted(files_matching(base, repo, pattern))
        if not files:
            raise ValueError(f"No files for {repo} ({pattern}) on {'the NAS' if source == 'nas' else BOX}.")
        total = sum((base / repo / f).stat().st_size for f in files)
        opt = {"files": files, "bytes": total, "parts": False}
    free = os.statvfs(MODELS)
    if source != "box" and opt["bytes"] - have_bytes(MODELS, repo, pattern) > free.f_bavail * free.f_frsize:
        raise ValueError(f"Not enough space on {BOX}: needs {opt['bytes'] / GiB:.0f} GiB.")
    j = {"repo": repo, "pattern": pattern, "total": opt["bytes"], "files": opt["files"], "parts": opt["parts"],
         "source": source, "push_nas": bool(body.get("push_nas")) or source == "box", "status": "queued", "note": "",
         "started": int(time.time()), "by": "fetcher"}
    with lock:
        old = job_file(repo)
        if old.exists():
            prev = json.loads(old.read_text())
            if prev.get("status") in ("queued", "downloading", "checking", "joining", "copying to NAS",
                                      "copying from NAS") and prev.get("pattern") != pattern:
                raise ValueError("Another version of this model is still downloading on this box; wait for it.")
        save_job(j)
    wake.set()
    return j


def cancel_job(body):
    jid = job_id(body["repo"], body["pattern"])
    cancelled.add(jid)
    with lock:
        f = job_file(body["repo"])
        if f.exists():
            j = json.loads(f.read_text())
            if j.get("status") == "queued":
                j["status"], j["note"] = "cancelled", ""
                save_job(j)
                cancelled.discard(jid)
    return {"ok": True}


def forget_job(body):
    f = job_file(body["repo"])
    if f.exists():
        j = json.loads(f.read_text())
        if j.get("status") in ("done", "failed", "cancelled"):
            f.unlink()
    return {"ok": True}


def serve_it(body):
    """Add a downloaded model to this box's llama-swap config (llama-swap reloads it by itself)."""
    if not LLM_CONFIG.exists():
        raise ValueError("This box's llama-swap config is not mounted.")
    repo, pattern = body["repo"], body["pattern"]
    files = sorted(files_matching(MODELS, repo, pattern if ".part*" not in pattern
                                  else PARTS.sub(".gguf", pattern.replace(".part*", ".part1of1"))))
    if not files:
        raise ValueError("Download it first.")
    first = files[0]
    mid = re.sub(r"[^a-z0-9.]+", "-", SPLIT.sub("", os.path.basename(first)).lower().removesuffix(".gguf")).strip("-")
    text = LLM_CONFIG.read_text()
    if re.search(rf"^  {re.escape(mid)}:\s*$", text, re.M):
        return {"id": mid, "already": True}
    size = have_bytes(MODELS, repo, pattern)
    ctx = 32768 if size > 60 * GiB else 65536
    # Under llama-swap's capacity router (castor.yaml) a model without a size would load beside
    # anything. Until someone measures it, a new one claims the whole pool: it runs alone.
    pool = re.search(r"^ +use: capacity\b.*?^ +pools:\s*\n +(\w+): *(\d+)", text, re.M | re.S)
    entry = (f"  {mid}:\n"
             f"    name: \"{repo.split('/')[1]} ({os.path.basename(first)})\"\n"
             f"    # added by the model fetcher; adjust -c (context) to taste\n"
             + (f"    capacities: {{{pool[1]}: {pool[2]}}}   # all of the box until measured (routing below)\n"
                if pool else "") +
             f"    cmd: |\n"
             f"      ${{server}}\n"
             f"      -m /models/{repo}/{first}\n"
             f"      -c {ctx}\n")
    if size > ONE_BOX:
        raise ValueError(f"{size / GiB:.0f} GiB is too big for one box; serve it with cluster mode (cluster/serve.sh).")
    new, n = re.subn(r"^models:\s*\n", "models:\n" + entry + "\n", text, count=1, flags=re.M)
    if not n:
        raise ValueError("Could not find 'models:' in the config.")
    LLM_CONFIG.write_text(new)   # in place: the file is bind-mounted into the llm container
    return {"id": mid, "already": False}


def served_text():
    """This box's llama-swap config without its comments (they mention models that are not served)."""
    if not LLM_CONFIG.exists():
        return ""
    return "\n".join(ln for ln in LLM_CONFIG.read_text().splitlines() if not ln.lstrip().startswith("#"))


def info():
    st = os.statvfs(MODELS)
    return {"box": BOX, "free": st.f_bavail * st.f_frsize, "size": st.f_blocks * st.f_frsize,
            "nas": off_thread("nas_ok", nas_ok, False), "token": TOKEN_FILE.exists()}


# --------------------------------------------------------------------------- library

HIDDEN_FILE = re.compile(r"(^\.|\.part$|\.incomplete$|\.joining$)")
CARDS = MODELS / ".library"        # model cards fetched from Hugging Face, one JSON file per model
CARD_DAYS = 7
# Models built on the boxes (local/, never downloaded) and the Hugging Face repo each was published
# to (models/published.json, which host/updates.py reads too), so the library shows that repo's
# card. A local folder not listed there has no card.
PUBLISHED_FILE = pathlib.Path(__file__).with_name("published.json")


def published():
    try:
        return json.loads(PUBLISHED_FILE.read_text())
    except (OSError, ValueError):
        return {}


def model_folders(base):
    """org/repo for every model folder under base: two levels, like models/nas.sh."""
    out = []
    try:
        for org in sorted(base.iterdir()):
            if org.is_dir() and not org.name.startswith("."):
                out += [f"{org.name}/{d.name}" for d in sorted(org.iterdir())
                        if d.is_dir() and not d.name.startswith(".")]
    except OSError:
        pass
    return out


def folder_files(base, repo):
    """[{path, size}] for a model folder's finished files (hidden and partial files left out)."""
    root, out = base / repo, []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if HIDDEN_FILE.search(f):
                continue
            full = os.path.join(dirpath, f)
            try:
                out.append({"path": os.path.relpath(full, root), "size": os.stat(full).st_size})
            except OSError:
                pass
    return out


def loom_json(base, repo):
    """A Loom package's model.json (AMD's engine; see README, "Engines"), or None for GGUF folders."""
    try:
        return json.loads((base / repo / "model.json").read_text())
    except (OSError, ValueError):
        return None


def versions(base, repo):
    """The versions a folder holds: one per GGUF quantization, or the whole folder for a Loom or
    Halogen package."""
    files = folder_files(base, repo)
    if (base / repo / "model.json").exists():
        return [{"label": "Loom package", "pattern": "*", "bytes": sum(f["size"] for f in files),
                 "files": len(files), "loom": True, "package": True}]
    if any(f["path"].endswith(".hgn") for f in files):     # Halogen's own format (README, "Engines")
        return [{"label": "Halogen package", "pattern": "*", "bytes": sum(f["size"] for f in files),
                 "files": len(files), "package": True}]
    return [{"label": o["label"], "pattern": o["pattern"], "bytes": o["bytes"], "files": len(o["files"]),
             "fits": o["fits"], "mmproj": o["mmproj"]} for o in options_for(files)]


def scan(base):
    return [{"repo": r, "versions": versions(base, r)} for r in model_folders(base)]


NAS_SCAN = {"t": 0, "v": None}


def nas_library():
    """The NAS listing, read at most every 30 s (each read stats every file over NFS)."""
    if NAS_SCAN["v"] is None or time.time() - NAS_SCAN["t"] > 30:
        NAS_SCAN["v"], NAS_SCAN["t"] = scan(NAS), time.time()
    return NAS_SCAN["v"]


def library(with_nas):
    """This box's models (and which of them its llama-swap config serves), plus the NAS's if asked."""
    cfg = served_text()
    local = scan(MODELS)
    for m in local:
        m["served"] = bool(re.search(rf"/models/{re.escape(m['repo'])}(/|\s|$)", cfg))
    out = {"box": BOX, "local": local, "nas_ok": off_thread("nas_ok", nas_ok, False), "nas": None}
    if with_nas and out["nas_ok"]:
        out["nas"] = off_thread("nas_library", nas_library, None, wait=8)   # None: still reading
    return out


def card(repo):
    """What the library shows about a model: Hugging Face's facts and README. Loom packages are
    looked up under the loom-fun repo they came from, plus the settings in their model.json; models
    built here (local/) under the repo they were published to, if any (models/published.json)."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("Not a model folder.")
    f = CARDS / (repo.replace("/", "__") + ".json")
    try:
        c = json.loads(f.read_text())
        if time.time() - c.get("fetched", 0) < CARD_DAYS * 86400 and not (c.get("downloads") == 0 and "dl_checked" not in c):
            return c
    except (OSError, ValueError):
        pass
    lj = loom_json(MODELS, repo) or off_thread(("loom_json", repo), lambda: loom_json(NAS, repo), None, wait=4)
    hf_repo, loom = (published().get(repo) if repo.startswith("local/") else repo), None
    if not lj and repo.startswith("loom/"):
        raise ValueError(f"{BOX} has no copy of this Loom package to read, and neither has the NAS.")
    if lj:
        doc = ((lj.get("origins") or {}).get("document") or {}).get("url", "")
        m = re.search(r"huggingface\.co/([\w.-]+/[\w.-]+)/", doc)
        hf_repo = m.group(1) if m else None
        preset = next(iter((lj.get("presets") or {}).values()), {})
        ex = preset.get("execution") or {}
        loom = {"name": (lj.get("model") or {}).get("name"), "id": (lj.get("model") or {}).get("id"),
                "base": ((lj.get("model") or {}).get("origin") or {}).get("repository")
                or ((lj.get("origins") or {}).get("checkpoint") or {}).get("repository"),
                "presets": list(lj.get("presets") or {}), "context": ex.get("context_capacity"),
                "max_tokens": ex.get("max_tokens"), "draft_depth": ex.get("draft_depth")}
    c = {"repo": repo, "hf_repo": hf_repo, "loom": loom, "local": repo.startswith("local/"), "fetched": int(time.time())}
    if hf_repo:
        try:
            info = hf_json(f"/api/models/{hf_repo}")
        except urllib.error.HTTPError as e:
            raise ValueError(f"Hugging Face has no {hf_repo} ({e.code}).")
        except OSError as e:
            raise ValueError(f"Hugging Face did not answer: {e}")
        cd, gg = info.get("cardData") or {}, info.get("gguf") or {}
        base = cd.get("base_model") or []
        c.update({"pipeline": info.get("pipeline_tag") or cd.get("pipeline_tag"),
                  "license": cd.get("license") or "", "base_model": [base] if isinstance(base, str) else base,
                  "architecture": gg.get("architecture"), "params": gg.get("total"),
                  "context": gg.get("context_length"), "downloads": downloads(hf_repo, info), "dl_checked": True,
                  "likes": info.get("likes", 0), "updated": info.get("lastModified"),
                  "created": info.get("createdAt"), "gated": bool(info.get("gated")),
                  "tags": [x for x in info.get("tags", []) if ":" not in x][:12]})
        try:
            with opener.open(hf_request(f"{HF}/{hf_repo}/raw/main/README.md"), timeout=30) as r:
                text = r.read(400_000).decode("utf-8", "replace")
            c["readme"] = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)[:120_000]
        except (urllib.error.HTTPError, OSError):
            c["readme"] = ""
    CARDS.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(c))
    os.replace(tmp, f)
    return c


# --------------------------------------------------------------------------- web

class Handler(http.server.BaseHTTPRequestHandler):
    # Keep connections open between requests: over a busy Wi-Fi each new connection costs a
    # full round trip (300 ms+). Every reply sets Content-Length, which HTTP/1.1 needs.
    protocol_version = "HTTP/1.1"
    timeout = 60          # close idle connections so they don't hold threads forever

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_page(self):
        """The page, gzipped (18KB -> about 5KB) and cached by the browser until it changes."""
        if self.headers.get("If-None-Match") == PAGE_ETAG:
            self.send_response(304)
            self.send_header("ETag", PAGE_ETAG)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
        data = PAGE_GZ if gz else PAGE_BYTES
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")      # always check, usually a 304
        self.send_header("ETag", PAGE_ETAG)
        self.send_header("Vary", "Accept-Encoding")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(data)


    def peer(self, method, box, path, body=None):
        url = PEERS[box].rstrip("/") + path
        req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
        # Status calls give up after 5s so one stuck box can't stall the page; actions get 60s.
        quick = method == "GET" and path.split("?")[0] in ("/api/info", "/api/jobs", "/api/boxes")
        try:
            with urllib.request.urlopen(req, timeout=5 if quick else 60) as r:
                self.send(r.status, r.read())
        except urllib.error.HTTPError as e:
            self.send(e.code, e.read())
        except Exception as e:
            self.send(502, {"error": f"{box} did not answer: {e}"})

    def trusted(self, method):
        """Turn away requests a web page on another site could send through a browser.

        The page has no login, so the browser is the way in: any site open on the Mac could
        post a form here (CSRF), or point its own name at this box (DNS rebinding) and read it.
        Host must be an address or a bare/.local/.ts.net name, never someone's domain. A POST
        must be JSON (a cross-site page can only send that after a CORS check, which this
        server never passes) and, when the browser names its Origin, come from this host.
        """
        host = (self.headers.get("Host") or "").strip().lower()
        name = urllib.parse.urlsplit("//" + host).hostname or ""
        try:
            ipaddress.ip_address(name)
            ok_host = True
        except ValueError:
            ok_host = bool(name) and ("." not in name or name.endswith((".local", ".ts.net")))
        if not ok_host:
            return False
        if method != "POST":
            return True
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return False
        origin = self.headers.get("Origin")
        return origin is None or urllib.parse.urlsplit(origin).netloc.lower() == host

    def caller_ok(self):
        """This box (the hub, its own checks) or a fetcher over the link: nobody else, since only the
        hub asks for a password."""
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
        except ValueError:
            return False
        return ip.is_loopback or str(ip) in PEER_IPS

    def route(self, method):
        if not self.caller_ok():
            host = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
            if method == "GET" and host and self.trusted(method):
                self.send_response(302)
                self.send_header("Location", f"http://{host}/models" + (self.path if self.path.startswith("/") else "/"))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self.send(403, {"error": f"open the Models page through the hub: http://{host or BOX}/models/"})
        if not self.trusted(method):
            return self.send(403, {"error": "request refused: open this page by the box's name or address"})
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method == "POST" else None
        m = re.match(r"^/api/box/([a-z0-9-]+)(/.*)$", u.path)
        if m and m.group(1) != BOX:
            if m.group(1) not in PEERS:
                return self.send(404, {"error": "unknown box"})
            return self.peer(method, m.group(1), m.group(2) + (f"?{u.query}" if u.query else ""), body)
        path = m.group(2) if m else u.path
        try:
            if path in ("/", "/index.html"):
                return self.send_page()
            if path == "/api/boxes":
                return self.send(200, {"self": BOX, "boxes": sorted({BOX, *PEERS})})
            if path == "/api/info":
                return self.send(200, info())
            if path == "/api/check":
                return self.send(200, check(q.get("url", [""])[0]))
            if path == "/api/library":
                return self.send(200, library(q.get("nas", ["0"])[0] == "1"))
            if path == "/api/card":
                return self.send(200, card(q.get("repo", [""])[0]))
            if path == "/api/jobs":
                return self.send(200, [job_view(j) for j in load_jobs()])
            if method == "POST":
                b = json.loads(body or b"{}")
                fn = {"/api/download": start_job, "/api/cancel": cancel_job,
                      "/api/forget": forget_job, "/api/serve": serve_it}.get(path)
                if fn:
                    return self.send(200, fn(b))
            self.send(404, {"error": "not found"})
        except ValueError as e:
            self.send(400, {"error": str(e)})
        except Exception as e:
            self.send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>Models · Binary Star</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
/* The same printed sheet as the hub: paper, carbon ink, 1px rules, square corners. Red marks a
   fault and nothing else; amber and blue only identify pollux and castor. */
:root{--paper:#F2F1EC;--paper2:#E8E6DF;--ink:#111110;--ink2:#2E2E2B;--mute:#6B6963;--faint:#A19E96;--hair:rgba(17,17,16,.14);--red:#D3241A;
--pollux:#D9821A;--castor:#2E74C2;
--grot:"Helvetica Neue","Neue Haas Grotesk Text","Arial Nova",Helvetica,Arial,sans-serif;
--mono:"JetBrains Mono","IBM Plex Mono","SF Mono",ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}
html{-webkit-font-smoothing:antialiased;scrollbar-gutter:stable;background:var(--paper)}
body{margin:0;background:var(--paper);color:var(--ink2);font:14.5px/1.55 var(--grot);font-variant-numeric:tabular-nums}
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:1;opacity:.55;
 background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/%3E%3CfeColorMatrix values='0 0 0 0 .07 0 0 0 0 .07 0 0 0 0 .06 0 0 0 .06 0'/%3E%3C/filter%3E%3Crect width='160' height='160' filter='url(%23n)'/%3E%3C/svg%3E")}
/* The page's width, the same as the hub's (hub/page/hub.css), so the bar and the columns line up on both:
   1320 px; 1760 px on a large screen, where the sections go in two columns; 2200 px on a very wide one. */
:root{--page:1320px}@media(min-width:1800px){:root{--page:1760px}}@media(min-width:2400px){:root{--page:2200px}}
main{position:relative;max-width:var(--page);margin:0 auto;padding:30px 36px 80px}
/* The sections in order (01-05) in one column; on a large screen two columns: getting models
   (Download, Library) on the left, and the Guide, Downloads and drives on the right. */
.flow{display:flex;flex-direction:column}.flow>.ca,.flow>.cb{display:contents}
#s-dl{order:1}#guide{order:2}#s-lib{order:3}#s-jobs{order:4}#s-boxes{order:5}
@media(min-width:1800px){.flow{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0 56px;align-items:start}
 .flow>.ca,.flow>.cb{display:block;min-width:0}}
/* The bar shared with the hub (hub/page/hub.css), which serves this page at /models/. Full width, its
   links at the same place on both pages (the hub's column is wider). */
.bar{position:relative;z-index:2;border-bottom:1px solid var(--hair)}
.bar>div{display:flex;align-items:stretch;gap:24px;height:40px;max-width:var(--page);margin:0 auto;padding:0 36px}
.bar a{display:flex;align-items:center;color:var(--mute);text-decoration:none;border-bottom:2px solid transparent;margin-bottom:-1px}
.bar a:hover{color:var(--ink)}.bar a[aria-current]{color:var(--ink);border-bottom-color:var(--ink)}
.bar a{flex:none;white-space:nowrap}
/* The two boxes, right of the tabs: this one in ink, the other a link to the same page on it. */
.bar .who{margin-left:auto;display:flex;align-items:stretch;gap:18px}
.bar .who>*{display:flex;align-items:center;gap:7px;border-bottom:2px solid transparent;margin-bottom:-1px}
.bar .who>*::before{content:"";width:7px;height:7px;flex:none}
.bar .who .cur{color:var(--ink);border-bottom-color:var(--ink)}.bar .who .cur::before{background:var(--%BOX%)}
.bar .who a::before{background:var(--%PEER%)}
/* The pages' tabs. On a phone they leave the top bar for a tab bar fixed at the bottom of the screen,
   in thumb's reach: one row of equal tabs, however many pages there are, the current one under a
   heavy rule. A tab whose page has an Attention item carries its mark (the hub sets data-sev). */
.bar .pgs{display:contents}
.bar .pgs a[data-sev]::after{content:"";width:6px;height:6px;margin-left:7px;flex:none;background:var(--red)}
.bar .pgs a[data-sev=warn]::after{background:none;border:1.5px solid var(--ink);width:4px;height:4px}
@media(max-width:860px){.bar>div{padding:0 20px;gap:16px}}
@media(max-width:720px){.bar>div{padding:0 16px;gap:18px}
 .bar .pgs{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);position:fixed;left:0;right:0;bottom:0;z-index:20;background:var(--paper);border-top:1px solid var(--ink);padding-bottom:env(safe-area-inset-bottom)}
 .bar .pgs a{justify-content:center;height:56px;min-width:0;margin:0;border:0;font-size:9.5px;letter-spacing:.04em;color:var(--mute)}
 .bar .pgs a[aria-current]{color:var(--ink);font-weight:700;box-shadow:inset 0 3px 0 var(--ink)}
 .bar .pgs a[data-sev]::after{margin-left:4px}
 body{padding-bottom:calc(57px + env(safe-area-inset-bottom))}}
@media(max-width:360px){.bar .pgs a{font-size:8.5px;letter-spacing:.02em}}
@media(max-width:600px){.bar>div{padding:0 16px}}
a{color:var(--ink)}
:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
code{font:12.5px var(--mono);color:var(--ink);background:var(--paper2);padding:1px 5px}
.cap{font:500 10.5px/1.2 var(--mono);letter-spacing:.09em;text-transform:uppercase}

/* Masthead and numbered sections, as on the hub */
.mast{display:grid;grid-template-columns:auto 1fr auto;align-items:end;gap:28px;padding-bottom:16px;border-bottom:3px solid var(--ink)}
.mast h1{margin:0;display:flex;align-items:center;gap:16px;font:800 46px/.9 var(--grot);letter-spacing:-.045em;text-transform:uppercase;color:var(--ink)}
.mast h1 .mark{flex:none}
.mast .where{align-self:end;color:var(--mute);padding-bottom:3px}
.mast nav{text-align:right;white-space:nowrap}
.mast nav span{display:block;margin-top:8px;color:var(--mute);height:13px}
.lede{color:var(--ink2);margin:18px 0 0;max-width:68ch;text-wrap:pretty}
.sec{margin-top:46px}
.sh{display:grid;grid-template-columns:40px auto minmax(0,1fr);align-items:baseline;gap:0 14px;padding-bottom:9px;border-bottom:2px solid var(--ink);min-height:38px}
.sh .no{font:500 12px var(--mono);color:var(--mute)}
.sh h2{margin:0;font:800 22px/1 var(--grot);letter-spacing:-.03em;text-transform:uppercase;color:var(--ink);white-space:nowrap}
.sh .note{justify-self:end;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.card{padding:18px 0 0}

/* Controls: square, ink, mono labels */
.row{display:flex;gap:0;flex-wrap:wrap;align-items:stretch}
input[type=text]{flex:1;min-width:280px;background:transparent;border:1px solid var(--ink);color:var(--ink);border-radius:0;height:46px;padding:0 14px;font:14px var(--mono);outline:none}
input[type=text]::placeholder{color:var(--faint)}
input[type=text]:focus{box-shadow:inset 0 0 0 1px var(--ink)}
button{font:600 11px/1 var(--mono);letter-spacing:.09em;text-transform:uppercase;border-radius:0;padding:0 18px;height:38px;cursor:pointer;border:1px solid var(--ink);background:var(--ink);color:var(--paper);transition:background .15s,color .15s}
button:hover{background:#2c2c2a}button:active{transform:translateY(1px)}button:disabled{background:transparent;color:var(--faint);border-color:var(--faint);cursor:default;transform:none}
#checkBtn{height:46px;padding:0 28px;margin-left:-1px}
button.quiet{background:transparent;color:var(--ink)}button.quiet:hover{background:var(--ink);color:var(--paper)}
button.quiet:disabled{background:transparent;color:var(--faint)}
button.sm{height:28px;padding:0 11px;font-size:10.5px}
button.link{background:none;border:0;border-bottom:1px solid transparent;color:var(--mute);padding:2px 0;height:auto;font-weight:500;font-size:10.5px}
button.link:hover{color:var(--ink);background:none;border-bottom-color:var(--ink)}
.controls{display:flex;gap:28px;flex-wrap:wrap;align-items:center;margin-top:14px;color:var(--mute);font:500 10.5px var(--mono);letter-spacing:.09em;text-transform:uppercase}
.controls>span,.controls>label{display:flex;align-items:center;height:30px}
.seg{display:inline-flex;margin-left:12px}#boxSeg{width:170px;height:30px}#boxSeg button{flex:1}
.seg button{background:transparent;color:var(--mute);border:1px solid var(--ink);height:30px;padding:0 14px;font-weight:500}
.seg button+button{margin-left:-1px}.seg button:hover{color:var(--ink);background:transparent}
.seg button.on{background:var(--ink);color:var(--paper)}
label.chk{display:flex;gap:9px;align-items:center;cursor:pointer}
input[type=checkbox]{appearance:none;width:14px;height:14px;border:1px solid var(--ink);margin:0;display:grid;place-content:center;cursor:pointer}
input[type=checkbox]:checked::before{content:"";width:8px;height:8px;background:var(--ink)}

/* Check result */
.repo{display:flex;justify-content:space-between;align-items:baseline;gap:16px;flex-wrap:wrap;margin:28px 0 6px}
.repo h3{font:800 26px/1.05 var(--grot);letter-spacing:-.035em;margin:0;color:var(--ink);word-break:break-all}
.repo a,.dhead a{font:500 10.5px var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--mute)}
.repo a:hover,.dhead a:hover{color:var(--ink)}
.meta{color:var(--mute);font:12px var(--mono)}
.opts{margin-top:14px;border-top:1px solid var(--ink)}
.opt{display:grid;grid-template-columns:18px minmax(0,1fr) auto 96px;gap:16px;align-items:center;min-height:56px;padding:8px 0;border-bottom:1px solid var(--hair);cursor:pointer;transition:background .15s}
.opt:hover{background:rgba(17,17,16,.035)}.opt.sel{background:var(--paper2);box-shadow:inset 3px 0 0 var(--ink)}
.opt input{appearance:none;width:12px;height:12px;border:1px solid var(--ink);border-radius:50%;margin:0 0 0 6px;display:grid;place-content:center}
.opt input:checked::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--ink)}
.name{font:12.5px var(--mono);color:var(--ink);overflow-wrap:anywhere}
.sub{color:var(--mute);font-size:12.5px}
.size{font:13px var(--mono);color:var(--ink);text-align:right}
.tags{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.tag{display:inline-block;font:500 10px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;padding:4px 6px;border:1px solid currentColor;white-space:nowrap}
.t-ok{color:var(--ink)}.t-bad{color:var(--red)}.t-warn{color:var(--ink);border-style:dashed}.t-info{color:var(--mute)}.t-off{color:var(--faint)}
.actions{display:flex;gap:12px;align-items:center;flex-wrap:wrap;position:sticky;bottom:0;z-index:2;background:var(--paper);padding:14px 0;border-top:1px solid var(--ink)}
.picked{flex:1;min-width:200px;font-size:13px;color:var(--mute)}.picked b{font:500 12.5px var(--mono);color:var(--ink)}
.msg{padding:11px 14px;margin-top:16px;font-size:13.5px;border-left:3px solid;background:var(--paper2)}
.msg.err{color:var(--red);border-color:var(--red)}.msg.ok{color:var(--ink);border-color:var(--ink)}
.msg.wait{color:var(--mute);border-color:var(--faint)}.msg.wait::after{content:"…"}
.msg a{color:inherit}

/* Boxes */
.boxes{display:grid;grid-template-columns:1fr 1fr;gap:0 40px}
.boxes .card{padding:0 0 16px;border-bottom:1px solid var(--ink)}
.boxcard{display:flex;justify-content:space-between;align-items:center;height:62px}
.boxcard h3{font:800 26px/1 var(--grot);letter-spacing:-.04em;text-transform:uppercase;margin:0;color:var(--ink);display:flex;align-items:center;gap:12px}
.boxcard .meta{color:var(--ink)}
.live{height:18px;margin-top:6px;font:12px/18px var(--mono);color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.live b{color:var(--ink);font-weight:600}
.mk{flex:none}.mk.pollux{color:var(--pollux)}.mk.castor{color:var(--castor)}.mk.idle{opacity:.4}.mk.down,.mk.off{color:var(--faint)}

/* Meters: an ink outline with quarter ticks */
.meter{position:relative;height:9px;margin-top:8px;border:1px solid var(--ink);background:repeating-linear-gradient(90deg,transparent 0 calc(25% - 1px),var(--hair) calc(25% - 1px) 25%)}
.meter i{position:absolute;left:0;top:0;bottom:0;background:var(--ink);transition:width .5s cubic-bezier(.2,.8,.2,1)}
.meter.failed{border-color:var(--red)}.meter.failed i{background:var(--red)}.meter.queued i{background:var(--faint)}

/* Tables */
table{width:100%;border-collapse:collapse}
th{font:500 10.5px var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--mute);text-align:left;padding:0 10px 10px 0;border-bottom:1px solid var(--ink)}
td{padding:13px 10px 13px 0;border-bottom:1px solid var(--hair);vertical-align:top;font-size:14px}
.num{font:12.5px var(--mono);color:var(--ink);text-align:right;white-space:nowrap}
.empty{color:var(--mute);padding:18px 0;font:12px var(--mono)}
#jobs td .name{font-weight:500}
#jobs tr.fold{cursor:pointer}#jobs tr.fold:hover{background:rgba(17,17,16,.035)}#jobs tr.fold td{vertical-align:middle}
.foot{margin-top:48px;padding-top:12px;border-top:3px solid var(--ink);color:var(--mute);font-size:13px;max-width:none;columns:2 360px;column-gap:40px}

/* Library */
.libhead{display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.libhead input{flex:1}
.libhead .meta{flex:none}
.lib{margin-top:16px;border-top:1px solid var(--ink);min-height:57px}
.lrow{display:grid;grid-template-columns:minmax(0,1fr) auto 96px 16px;gap:16px;align-items:center;min-height:48px;padding:6px 0;border-bottom:1px solid var(--hair);cursor:pointer;transition:background .15s}
.lrow:hover{background:rgba(17,17,16,.035)}.lrow.open{background:var(--paper2);box-shadow:inset 3px 0 0 var(--ink);padding-left:14px}
.lname{font:700 15px/1.3 var(--grot);letter-spacing:-.01em;color:var(--ink);word-break:break-word}
.lrow .sub{font:11.5px var(--mono);margin-top:2px}
.chev{font:500 16px/1 var(--mono);color:var(--ink);text-align:center}
.ldetail{padding:0 0 30px 14px;border-bottom:1px solid var(--ink);background:linear-gradient(90deg,var(--ink) 3px,transparent 3px)}
.dhead{display:flex;justify-content:space-between;align-items:baseline;gap:16px;flex-wrap:wrap;padding-top:20px}
.dhead h3{font:800 24px/1.1 var(--grot);letter-spacing:-.03em;margin:0;color:var(--ink);word-break:break-word}
.facts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0 24px;border-bottom:1px solid var(--hair);margin:18px 0 24px}
.facts>div{padding:10px 0;border-top:1px solid var(--hair);min-width:0}
.facts dt{font:500 10px/1 var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--mute);margin-bottom:7px}
.facts dd{margin:0;font-size:13.5px;color:var(--ink);word-break:break-word}
table.vers th{border-bottom-color:var(--ink)}
table.vers td{padding:10px 10px 10px 0;font-size:13.5px;vertical-align:middle}
.acts{display:flex;gap:6px;justify-content:flex-end;flex-wrap:wrap}
.readme{margin-top:26px;border-top:1px solid var(--ink);padding-top:4px;max-height:600px;overflow:auto;font-size:14px;line-height:1.65;color:var(--ink2)}
.readme>*{max-width:86ch}
.readme h3{font:800 19px/1.2 var(--grot);letter-spacing:-.02em;color:var(--ink);margin:26px 0 8px}
.readme h4,.readme h5,.readme h6{font:700 14.5px/1.3 var(--grot);color:var(--ink);margin:22px 0 6px}
.readme p,.readme ul,.readme ol{margin:0 0 12px}.readme ul,.readme ol{padding-left:22px}
.readme pre{background:var(--paper);border:1px solid var(--hair);padding:12px 14px;overflow:auto;font:12.5px/1.5 var(--mono);margin:0 0 14px}
.readme pre code{background:none;padding:0}
.readme .tw{overflow:auto;margin:0 0 14px}
.readme table.mdt th,.readme table.mdt td{padding:6px 10px 6px 0;border-bottom:1px solid var(--hair);font:13px/1.45 var(--grot);text-transform:none;letter-spacing:0;color:var(--ink2);vertical-align:top}
.readme table.mdt th{font-weight:700;color:var(--ink);border-bottom-color:var(--ink)}
.readme blockquote{margin:0 0 12px;padding-left:14px;border-left:2px solid var(--ink);color:var(--mute)}
.readme hr{border:0;border-top:1px solid var(--hair);margin:20px 0}

/* Guide */
.gtabs{display:flex;margin:0;border-bottom:1px solid var(--hair)}
.gtabs button{background:none;color:var(--mute);border:0;border-bottom:2px solid transparent;margin-bottom:-1px;height:40px;padding:0;margin-right:26px;font-weight:500}
.gtabs button:hover{background:none;color:var(--ink)}
.gtabs button.on{background:none;color:var(--ink);border-bottom-color:var(--ink)}
.gpane{margin-top:22px}
.gintro{margin:0 0 16px;max-width:76ch;text-wrap:pretty}.gnote{color:var(--mute);font-size:13.5px;margin:16px 0 0;max-width:76ch}
table.gt td{font-size:14px;padding:11px 12px 11px 0}table.gt td:first-child{color:var(--ink);font-weight:700;width:24%}
table.gt td:nth-child(3){font:500 10.5px var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--mute);white-space:nowrap;padding-top:14px}
table.gt td:nth-child(2) code{white-space:nowrap}
ol.gl{margin:0;padding:0;list-style:none;counter-reset:g;max-width:86ch}
ol.gl li{counter-increment:g;position:relative;padding:12px 0 12px 40px;border-bottom:1px solid var(--hair)}
ol.gl li::before{content:counter(g,decimal-leading-zero);position:absolute;left:0;top:12px;font:500 12px/1.9 var(--mono);color:var(--mute)}
ol.gl b{color:var(--ink)}
.gctl{display:flex;gap:28px;flex-wrap:wrap;align-items:center;margin:22px 0 16px;color:var(--mute);font:500 10.5px var(--mono);letter-spacing:.09em;text-transform:uppercase}
.gctl label{display:flex;gap:12px;align-items:center}
.gctl select,.gctl input{font:13px var(--mono);letter-spacing:0;text-transform:none;color:var(--ink);background:transparent;border:1px solid var(--ink);border-radius:0;height:34px;padding:0 10px;outline:none}
.gctl select:focus,.gctl input:focus{box-shadow:inset 0 0 0 1px var(--ink)}.gctl input{width:230px}
.gseg{display:flex;flex-wrap:wrap;margin:0 0 18px}
.gseg button{background:transparent;color:var(--mute);border:1px solid var(--ink);height:32px;padding:0 13px;font-weight:500;margin:0 -1px -1px 0}
.gseg button:hover{background:transparent;color:var(--ink)}.gseg button.on{background:var(--ink);color:var(--paper)}
.gcode{border:1px solid var(--ink);margin:0 0 14px}
.ghead{display:flex;justify-content:space-between;align-items:center;gap:12px;height:34px;padding:0 14px;border-bottom:1px solid var(--ink);font:500 10.5px var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--ink)}
.gcode pre{margin:0;padding:14px 16px;overflow:auto;font:12.5px/1.6 var(--mono);color:var(--ink);background:var(--paper2)}
button.copy{font:500 10.5px var(--mono);color:var(--mute);background:none;border:0;border-bottom:1px solid transparent;padding:2px 0;height:auto;cursor:pointer;flex:none}
button.copy:hover{color:var(--ink);background:none;border-bottom-color:var(--ink)}
ul.gnotes{margin:4px 0 0;padding-left:18px;color:var(--mute);font-size:13.5px;max-width:86ch}ul.gnotes li{margin:0 0 6px}

/* The header mark plays the start of the intro (assets/logo/animated/intro-on-light.svg): pollux and castor orbit and lock into the Eclipse, once.
   Then the script after it swaps in a still drawing of the last frame, as on the hub (see hub/page/hub.js). */
/* The logo's intro, the same as assets/logo/animated: pollux's disc fades in, castor's ring draws round
   it from 12 o'clock, then slides right into place, its mask cutting the disc as it goes. 1.65 s, inside
   the mark's own box, once per tab (the bar's links don't replay it), and not at all with reduced motion. */
.bsl{overflow:hidden;flex:none}
.bsl-play .disc{animation:bsl-in .4s cubic-bezier(.2,0,0,1) .1s backwards}
.bsl-play .mv{animation:bsl-draw .6s cubic-bezier(.45,0,.15,1) .2s backwards,bsl-slide .8s cubic-bezier(.7,0,.3,1) .85s backwards}
@keyframes bsl-in{from{opacity:0}}@keyframes bsl-draw{from{stroke-dasharray:0 101}to{stroke-dasharray:101 0}}
@keyframes bsl-slide{from{transform:translate(-44px,0)}}
@media(prefers-reduced-motion:reduce){.bsl *{animation:none!important}}

@media(max-width:1000px){.mast{grid-template-columns:auto 1fr}.mast .where{display:none}}
@media(max-width:900px){.lrow{grid-template-columns:minmax(0,1fr) 84px 16px;row-gap:8px}.lrow .tags{grid-column:1/2;grid-row:2;justify-content:flex-start}}
@media(max-width:760px){.boxes{grid-template-columns:1fr}.opt{grid-template-columns:18px minmax(0,1fr) 80px}.opt .tags{grid-column:2/4;justify-content:flex-start}.facts{grid-template-columns:1fr 1fr}}
@media(max-width:600px){main{padding:18px 16px 56px}.mast{grid-template-columns:1fr;gap:12px}.mast nav{text-align:left}.mast h1{font-size:34px}
 .sh .note{display:none}input[type=text]{min-width:0;width:100%}.card>.row{flex-direction:column;align-items:stretch}.card>.row input{flex:none}#checkBtn{margin:-1px 0 0}
 .libhead input{flex:1 1 100%}.controls{gap:14px}.readme{max-height:70vh}.dhead h3{font-size:21px}
 table.vers,table.vers tbody,table.vers tr,table.vers td{display:block}table.vers tr:first-child{display:none}
 table.vers tr{display:grid;grid-template-columns:1fr auto;gap:6px 12px;padding:12px 0;border-bottom:1px solid var(--hair)}
 table.vers td{padding:0;border:0}table.vers td:nth-child(3),table.vers td:nth-child(4){grid-column:1/3}.acts{justify-content:flex-start}
 #jobs table,#jobs tbody,#jobs tr,#jobs td{display:block}#jobs tr:first-child{display:none}
 #jobs tr{padding:14px 0;border-bottom:1px solid var(--hair)}#jobs td{padding:3px 0;border:0;text-align:left!important}
 #jobs td.num:empty{display:none}#jobs td.num{display:inline-block;margin-right:14px}
 table.gt,table.gt tbody,table.gt tr,table.gt td{display:block}table.gt tr:first-child{display:none}
 table.gt tr{padding:12px 0;border-bottom:1px solid var(--hair)}table.gt td{padding:2px 0!important;border:0;width:auto!important}.gctl input{width:100%}.gctl label{flex:1 1 100%}}
</style></head><body>
<nav class="bar cap" aria-label="Binary Star pages"><div><div class="pgs"><a href="/">Status</a><a href="/connect">Connect</a><a href="/containers">Containers</a><a href="/upkeep">Upkeep</a><a href="/assistant">Assistant</a><a href="/models/" aria-current="page">Models</a></div><span class="who"><span class="cur" title="This page is served by %BOX%">%BOX%</span><a data-peer="%PEER%" href="/" title="The same page on %PEER%">%PEER%</a></span><a href="/logout">Sign out</a></div></nav>
<script>document.querySelectorAll('[data-peer]').forEach(a=>{const set=()=>{const m=location.hostname.match(/^(castor|pollux)(.*)$/);
 a.href=location.protocol+'//'+a.dataset.peer+(m?m[2]:'.local')+(location.port?':'+location.port:'')+location.pathname+location.search};
 set();a.addEventListener('pointerdown',set);a.addEventListener('focus',set)})</script>
<main>
<header class="mast">
 <h1><svg class="bsl mark" viewBox="26 4 150 112" width="58" height="43" aria-hidden="true"><mask id="bsl-cut" maskUnits="userSpaceOnUse" x="26" y="4" width="150" height="112"><rect x="26" y="4" width="150" height="112" fill="#fff"/><path class="mv" d="M122 16a44 44 0 1 1 0 88a44 44 0 1 1 0-88Z" fill="none" stroke="#000" stroke-width="14" pathLength="100"/></mask><g mask="url(#bsl-cut)"><circle class="disc" cx="78" cy="60" r="46" fill="#D9821A"/></g><path class="mv" d="M122 16a44 44 0 1 1 0 88a44 44 0 1 1 0-88Z" fill="none" stroke="#2E74C2" stroke-width="6" pathLength="100"/></svg><script>{const s=document.currentScript.previousElementSibling;try{if(!sessionStorage.getItem('bsl')){sessionStorage.setItem('bsl','1');requestAnimationFrame(()=>s.classList.add('bsl-play'))}}catch(e){}}</script>Models</h1>
 <div class="where cap">Hugging Face → box drive → NAS · GGUF only · one download at a time per box</div>
 <nav><span class="cap" id="updated"></span></nav>
</header>
<p class="lede">Every model on the NAS and on both boxes, with its model card. Paste a Hugging Face link to get a new one: the page lists every GGUF version with its size and whether it fits, then downloads the one you pick. The guide says which model to use for what, what makes a model worth downloading, and how to connect a coding agent.</p>

<div class="flow"><div class="ca">
<section class="sec" id="s-dl"><div class="sh"><span class="no">01</span><h2>Download</h2><span class="note cap">paste a repo link, pick a version</span></div>
<div class="card">
 <div class="row"><input type="text" id="url" placeholder="https://huggingface.co/unsloth/Qwen3-Coder-Next-GGUF" autofocus spellcheck="false">
 <button id="checkBtn" onclick="doCheck()">Check</button></div>
 <div class="controls"><span>Download to<span class="seg" id="boxSeg"></span></span>
 <label class="chk"><input type="checkbox" id="pushNas" checked> Copy to the NAS when done</label></div>
 <div id="result"></div>
</div></section>

<section class="sec" id="s-lib"><div class="sh"><span class="no">03</span><h2>Library</h2><span class="note cap">click a model for its card and versions</span></div>
<div class="card"><div class="libhead"><input type="text" id="q" placeholder="Filter by name, maker or architecture" spellcheck="false">
 <span class="meta" id="libsum"></span></div><div id="libnote"></div><div class="lib" id="lib"><div class="empty">Reading the NAS and both boxes</div></div></div></section>
</div><div class="cb">

<section class="sec" id="guide"><div class="sh"><span class="no">02</span><h2>Guide</h2><span class="note cap">what to use · what to get · how to connect</span></div>
<div class="card"><div class="gtabs" id="gTabs"><button class="on" data-t="g-use" onclick="gTab('g-use')">Which model to use</button><button data-t="g-new" onclick="gTab('g-new')">Downloading a new one</button><button data-t="g-agent" onclick="gTab('g-agent')">Connect an agent</button></div>
<div class="gpane" id="g-use">
 <p class="gintro">Every model below is already served. Apps reach them all through the gateway with one key; the model id picks which one answers. Each box keeps as many models loaded as fit in its memory: two Qwen4s, or a Qwen4 beside Qwen3-Coder-Next, stay loaded together on castor, while Flash-Next and MiniMax take it alone. Asking for a model that doesn't fit unloads an idle one, and the request waits while it loads (10–60 s).</p>
 <table class="gt">
  <tr><th>For</th><th>Model id</th><th>Box</th><th>Why</th></tr>
  <tr><td>Agents, coding, everyday chat</td><td><code>qwen4-35b-a3b</code></td><td>castor</td><td>The first choice. ~160 tok/s, answers start at once, 1M context, reads images, reliable tool calls.</td></tr>
  <tr><td>Everyday, with shorter thinking (on trial)</td><td><code>qwen4-35b-thinkingcap</code></td><td>castor</td><td>The same Qwen4 tuned to stop thinking sooner on hard questions: as accurate as <code>qwen4-35b-a3b</code> in our tests, with about half the thinking on the hardest. ~165 tok/s, 1M context, reads images. Built here; published as <a href="https://huggingface.co/blueandhack/halogen-thinkingcap-qwen4-35b-a3b" target="_blank" rel="noopener">halogen-thinkingcap-qwen4-35b-a3b</a>.</td></tr>
  <tr><td>Careful answers on castor alone</td><td><code>nemochonk-nano-95b</code></td><td>castor</td><td>Mistral 5 Nano 95B: as accurate as DeepSeek in our tests, at ~43 tok/s. Always thinks a little and longer than <code>qwen4-35b-a3b</code>; <code>reasoning_effort</code> takes only <code>low</code>, <code>high</code> or <code>max</code>. 256k context, reads images.</td></tr>
  <tr><td>Hard problems</td><td><code>qwen3.8-flash-next</code></td><td>castor</td><td>A bigger, smarter model at ~100 tok/s. Takes all of castor; the first request waits ~45 s.</td></tr>
  <tr><td>A whole codebase or book in one prompt</td><td><code>qwen3.8-flash-next-1m</code></td><td>castor</td><td>Flash-Next stretched to 1M tokens. Slightly worse on short prompts, so use it only for long ones. <code>qwen4-35b-a3b</code> also takes 1M and reads faster.</td></tr>
  <tr><td>Chat while castor is busy</td><td><code>qwen4-35b-a3b-pollux</code></td><td>pollux</td><td>The same Qwen4, always on pollux. <code>qwen4-35b-a3b</code> already moves here by itself while castor's copy is answering; use this id to keep an agent on pollux.</td></tr>
  <tr><td>Step-by-step reasoning</td><td><code>gpt-oss-120b</code></td><td>pollux</td><td>Thinks before answering. ~50 tok/s, 128k context.</td></tr>
  <tr><td>No refusals, fast</td><td><code>qwen4-35b</code></td><td>castor</td><td>Qwen4 with the refusals removed, as fast as the original. 1M context, reads images. Built here; published as <a href="https://huggingface.co/blueandhack/Qwen4-35B-A3B-abliterated-hgn" target="_blank" rel="noopener">Qwen4-35B-A3B-abliterated-hgn</a>.</td></tr>
  <tr><td>No refusals, while castor is busy</td><td><code>qwen4-35b-pollux</code></td><td>pollux</td><td>The same uncensored Qwen4, always on pollux; <code>qwen4-35b</code> moves here by itself while castor's copy is answering. It and <code>qwen4-35b-a3b-pollux</code> don't fit together, so one unloads the other.</td></tr>
  <tr><td>No refusals, harder questions</td><td><code>qwen3.8-flash-next-uncensored</code></td><td>pollux</td><td>Smarter, but slow to read long prompts (~550 tok/s). Keep prompts short.</td></tr>
  <tr><td>Authorized security work</td><td><code>qwen4-35b-cyber</code></td><td>castor</td><td>Qwen4 tuned for red-teaming, exploits and threat intel, with fewer refusals there. ~150 tok/s, 1M context, reads images. Built here; published as <a href="https://huggingface.co/blueandhack/Qwen4-35B-A3B-Cyber-Halogen" target="_blank" rel="noopener">Qwen4-35B-A3B-Cyber-Halogen</a>.</td></tr>
  <tr><td>The Pi coding agent</td><td><code>qwen4-35b-pi</code></td><td>castor</td><td>Qwen4 tuned for Pi's tools: solved as many tasks as <code>qwen4-35b-a3b</code> with ~12% fewer tokens. ~150 tok/s, 1M context, reads images. Built here.</td></tr>
  <tr><td>The Pi coding agent, no refusals</td><td><code>qwen4-35b-pi-uncensored</code></td><td>castor</td><td>The same Pi-tuned Qwen4 with the refusals removed as in <code>qwen4-35b</code>. ~145 tok/s, 1M context, reads images. Built here.</td></tr>
  <tr><td>The Pi coding agent, while castor is busy</td><td><code>qwen4-35b-pi-pollux</code>, <code>qwen4-35b-pi-uncensored-pollux</code></td><td>pollux</td><td>The same two Pi-tuned Qwen4s on pollux. Only one Qwen4 fits on pollux at a time, so one unloads the other.</td></tr>
  <tr><td>Search and RAG</td><td><code>qwen3-embedding-0.6b</code></td><td>pollux</td><td>Embeddings only (<code>/v1/embeddings</code>). Always loaded.</td></tr>
 </table>
 <p class="gnote">Most models think briefly before answering (<code>qwen4-35b</code> does not unless the request sends <code>"enable_thinking": true</code>). Sending <code>"reasoning_effort": "none"</code> turns thinking off on every model here but <code>nemochonk-nano-95b</code> (which still thinks a little), and is fastest for routine edits; <code>"high"</code> asks for more. Speeds are for one request at a time; the hub's Models section shows what is loaded right now.</p>
</div>
<div class="gpane" id="g-new" hidden>
 <p class="gintro">Paste a Hugging Face link above and the page tags each version as fitting one box, needing cluster mode, or too big. What else decides whether a model is worth the download:</p>
 <ol class="gl">
  <li><b>Memory.</b> One box gives the GPU about 114 GiB. Weights up to ~104 GiB fit with room for context; a model marked <i>tight</i> needs a shorter context. Up to ~200 GiB runs across both boxes in cluster mode, at a fraction of the speed.</li>
  <li><b>Speed is memory bandwidth.</b> Each new token reads every active weight once, at ~256 GB/s. Roughly: tok/s ≈ 180 ÷ GB of active weights. Mixture-of-experts models with few active parameters are fast (35B-A3B at Q4: ~1.8 GB active, ~100 tok/s); dense models are slow (a dense 70B at Q4: ~40 GB, ~5 tok/s). Look for <code>A3B</code>, <code>A10B</code> and similar in the name.</li>
  <li><b>Quantization.</b> Start with <code>Q4_K_M</code> or Unsloth's <code>UD-Q4_K_XL</code>: near full quality at a quarter of the size. Use <code>Q8_0</code> only when it still fits and speed matters less; below Q3 quality drops quickly. Unsloth, bartowski and ggml-org publish reliable files.</li>
  <li><b>Agents need tool calls.</b> Pick instruct or coder models whose card shows a chat template with tools; check the model card for "tool calling" or "function calling". Base models and most role-play fine-tunes are not for agents.</li>
  <li><b>Faster versions.</b> A model with a built-in guessing layer (MTP, <code>nextn</code>) or a matching small draft model writes 1.5–2× faster. Models that Halogen, Loom or Gufo can run read prompts 2–3× faster than llama.cpp (README, Engines).</li>
  <li><b>Context.</b> The model's native length is on its card. A longer window costs memory only as it fills, but models get worse past their native length unless the card says otherwise.</li>
 </ol>
 <p class="gnote">After the download, <b>Serve on castor/pollux</b> adds it to that box's llama-swap. To reach it through the gateway, add it to <code>gateway/litellm.yaml</code> and run <code>make gateway</code> on pollux.</p>
</div>
<div class="gpane" id="g-agent" hidden>
 <ol class="gl">
  <li><b>Get a key.</b> One per person or app, so the gateway logs usage separately. Whoever runs the boxes makes it on pollux with <code>make key APP=&lt;name&gt;</code>. Treat it like a password.</li>
  <li><b>Addresses.</b> Apps that speak OpenAI's API use <code id="gwOpenai">http://pollux:4000/v1</code>; Claude Code uses <code id="gwAnth">http://pollux:4000</code> (no <code>/v1</code>). Without Tailscale, from the home network, the host is <code>pollux.local</code>.</li>
  <li><b>Pick a model and your agent</b>, then copy the settings. Paste your key below to put it into the settings; it stays in this page and is never sent anywhere.</li>
 </ol>
 <div class="gctl"><label>Model <select id="gModel" onchange="drawAgent()"></select></label>
  <label>Key <input type="password" id="gKey" placeholder="optional" autocomplete="off" spellcheck="false" oninput="drawAgent()"></label></div>
 <div class="gseg" id="gHar" role="tablist"></div>
 <div id="gSnip"></div>
</div>
</div></section>



<section class="sec" id="s-jobs"><div class="sh"><span class="no">04</span><h2>Downloads</h2><span class="note cap">they keep going if you close this page</span></div>
<div class="card" id="jobs"><div class="empty">Loading</div></div></section>

<section class="sec" id="s-boxes"><div class="sh"><span class="no">05</span><h2>Boxes</h2><span class="note cap">model drives</span></div>
<div class="boxes" id="boxes"></div></section>
</div></div>

<p class="foot">Models run from each box's own drive; the NAS keeps a copy of each so it is downloaded from the internet once.
Model cards come from Hugging Face and are kept for a week. Each box downloads or copies one model at a time over a single connection, so the home network stays usable. Files resume after a dropped
connection and are checked against their SHA-256. Downloads continue if you close this page. Progress also appears in Grafana.</p>
</main><script>
// Node marks (assets/logo/*-small-mono.svg): pollux is the disc split by the ring, castor the ring holding the sliver.
const MARK={"pollux":{"vb":"30 12 96 96","d":"M92.12 16.22A46 46 0 1 0 92.12 103.78A53 53 0 0 1 92.12 16.22ZM110.12 27.08A46 46 0 0 1 110.12 92.92A35 35 0 0 1 110.12 27.08Z"},"castor":{"vb":"70 9 104 104","d":"M71 60a51 51 0 1 0 102 0a51 51 0 1 0 -102 0ZM85 60a37 37 0 1 0 74 0a37 37 0 1 0 -74 0ZM113.12 30.3A46 46 0 0 1 113.12 89.7A31 31 0 0 1 113.12 30.3Z"}};
function mark(n,st,px){const m=MARK[n];return m?`<svg class="mk ${n} ${st}" viewBox="${m.vb}" width="${px}" height="${px}" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="${m.d}"/></svg>`:''}

let BOXES=[],TARGET=null,SELF=null,LAST=null,SEL=null;const $=id=>document.getElementById(id);
const gb=b=>b>=1e12?(b/1e12).toFixed(2)+' TB':b>=1e9?(b/1e9).toFixed(1)+' GB':(b/1e6).toFixed(0)+' MB';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const dur=s=>s==null?'':s>=3600?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':s>=60?Math.round(s/60)+' min':Math.round(s)+' s';
// The hub serves this page at /models/ and asks for its password; when the sign-in runs out, go
// through its sign-in page and come back here.
function signin(r){if(r.status!==401)return false;location.href='/login?next='+encodeURIComponent(location.pathname+location.search);return true}
async function api(box,path,body,ms){const o=body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{};
 if(ms)o.signal=AbortSignal.timeout(ms);let r;try{r=await fetch(`api/box/${box}${path}`,o)}catch(e){throw new Error(e.name==='TimeoutError'?`${box} did not answer in ${ms/1000}s`:e.message)}
 if(signin(r))throw new Error('signed out');const j=await r.json().catch(()=>({error:r.statusText}));if(!r.ok)throw new Error(j.error||r.statusText);return j}
async function init(){const br=await fetch('api/boxes');if(signin(br))return;const b=await br.json();BOXES=b.boxes;TARGET=SELF=b.self;drawSeg();loop();liveLoop();loadLib();
 $('q').addEventListener('input',drawLib);setInterval(()=>{if(!document.hidden&&!OPEN.size)loadLib()},60000);
 $('url').addEventListener('keydown',e=>{if(e.key==='Enter')doCheck()})}
function drawSeg(){$('boxSeg').innerHTML=BOXES.map(b=>`<button class="${b===TARGET?'on':''}" onclick="pick('${b}')">${b}</button>`).join('')}
function pick(b){TARGET=b;drawSeg();if(LAST)doCheck()}
async function doCheck(){const url=$('url').value.trim();if(!url)return;$('checkBtn').disabled=true;
 $('result').innerHTML=`<div class="msg wait">Checking on ${esc(TARGET)}</div>`;
 try{LAST=await api(TARGET,'/api/check?url='+encodeURIComponent(url));
  SEL=(LAST.options.find(o=>o.selected)||LAST.options.find(o=>!o.mmproj&&o.fits==='one box'&&/Q4_K_M|Q4_K_XL/i.test(o.label))||LAST.options.find(o=>!o.mmproj&&o.fits==='one box')||LAST.options[0]||{}).pattern;drawResult()}
 catch(e){LAST=null;$('result').innerHTML=`<div class="msg err">${esc(e.message)}</div>`}finally{$('checkBtn').disabled=false}}
function tags(o,box){const t=[];
 t.push(o.fits==='one box'?'<span class="tag t-ok">fits one box</span>':o.fits==='cluster mode'?'<span class="tag t-warn">cluster mode</span>':
  o.fits==='vision add-on'?'<span class="tag t-info">vision add-on</span>':'<span class="tag t-bad">too big</span>');
 if(o.tight)t.push('<span class="tag t-warn" title="Little memory left for context. Use a smaller -c or an 8-bit context cache.">tight</span>');
 if(o.here)t.push(`<span class="tag t-ok">on ${esc(box)}</span>`);if(o.on_nas)t.push('<span class="tag t-info">on NAS</span>');return t.join('')}
function selOpt(i){SEL=LAST.options[i].pattern;drawResult()}
function drawResult(){const r=LAST;let h=`<div class="repo"><h3>${esc(r.repo)}</h3><a href="https://huggingface.co/${esc(r.repo)}" target="_blank" rel="noopener">Open on Hugging Face</a></div>
 <div class="meta">${r.downloads==null?'downloads not tracked':r.downloads.toLocaleString()+' downloads'} · ${r.likes} likes${r.license?' · '+esc(r.license)+' license':''}${r.gated?' · gated':''} · ${gb(r.free)} free on ${esc(r.box)}</div>`;
 if(!r.options.length){h+=r.safetensors_only?`<div class="msg err">No GGUF files here, and llama.cpp needs GGUF. <a href="${r.search}" target="_blank" rel="noopener">Search for a GGUF version</a>;
  unsloth, bartowski and mradermacher publish most of them.</div>`:'<div class="msg err">No GGUF files in this repo.</div>';$('result').innerHTML=h;return}
 h+='<div class="opts">'+r.options.map((o,i)=>`<div class="opt ${o.pattern===SEL?'sel':''}" onclick="selOpt(${i})">
  <input type="radio" name="opt" ${o.pattern===SEL?'checked':''}><div><div class="name">${esc(o.label)}</div>
  <div class="sub">${o.files.length} file${o.files.length>1?'s':''}${o.parts?', joined after download':''}</div></div>
  <div class="tags">${tags(o,r.box)}</div><div class="size">${gb(o.bytes)}</div></div>`).join('')+'</div>';
 const o=r.options.find(o=>o.pattern===SEL);
 if(o){const room=o.bytes<=r.free,nas=o.on_nas&&!o.here;h+=`<div class="actions">
  <span class="picked">Selected <b>${esc(o.label)}</b></span>
  ${nas?`<button onclick="go('nas')">Copy from NAS to ${esc(r.box)}</button>`:''}
  <button class="${nas?'quiet':''}" ${(!room||o.here)?'disabled':''} onclick="go('hf')">${o.here?'Already on '+esc(r.box):'Download '+gb(o.bytes)+' to '+esc(r.box)}</button>
  ${!room?'<span class="tag t-bad">not enough space</span>':''}
  ${o.fits==='cluster mode'?'<span class="meta">Cluster mode runs from castor, so download it there.</span>':''}</div>`}
 $('result').innerHTML=h}
async function go(source){try{await api(TARGET,'/api/download',{repo:LAST.repo,pattern:SEL,source,push_nas:$('pushNas').checked});
 $('result').insertAdjacentHTML('beforeend',`<div class="msg ok">Queued on ${esc(TARGET)}. Progress is under Downloads.</div>`);refresh()}
 catch(e){$('result').insertAdjacentHTML('beforeend',`<div class="msg err">${esc(e.message)}</div>`)}}
let NOTE='';
async function act(box,what,repo,pattern,source,push_nas){try{const r=await api(box,'/api/'+what,{repo,pattern,source,push_nas});
 if(what==='serve')NOTE=r.already?`Already on ${box}'s model list as ${r.id}.`:`Added to ${box} as ${r.id}. Use it at http://${box}:8080/v1 now. To reach it through the gateway, also add it to gateway/litellm.yaml.`;refresh()}
 catch(e){NOTE='Error: '+e.message;refresh()}}
const ACTIVE=['queued','downloading','checking','joining','copying to NAS','copying from NAS','downloading (pull.sh)'];
function stTag(s){return s==='done'?'t-ok':s==='failed'?'t-bad':['cancelled','queued','deleted'].includes(s)?'t-off':'t-info'}
// next refresh starts 3s after the last one finished (15s while the tab is hidden), so slow answers never pile up
async function loop(){try{await refresh()}catch(e){}setTimeout(loop,document.hidden?15000:3000)}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
// each box is drawn as soon as it answers, so a slow box never holds back the other one
const STATE={};
async function refresh(){await Promise.all(BOXES.map(async b=>{try{const [inf,jobs]=await Promise.all([api(b,'/api/info',null,6000),api(b,'/api/jobs',null,6000)]);STATE[b]={info:inf,jobs}}
 catch(e){STATE[b]={info:{box:b,error:e.message},jobs:(STATE[b]||{}).jobs||[]}}draw()}))}
let JOBALL=false;try{JOBALL=localStorage.getItem('fetcher-jobs-all')==='1'}catch(e){}
function draw(){const infos=Object.values(STATE).map(s=>s.info),all=Object.values(STATE).flatMap(s=>s.jobs);
 $('boxes').innerHTML=infos.sort((a,b)=>a.box.localeCompare(b.box)).map(i=>`<section class="card">${i.error?`<div class="boxcard"><h3>${mark(i.box,'down',24)}${esc(i.box)}</h3><span class="tag t-bad">unreachable</span></div><div class="sub">${esc(i.error)}</div>`:
  `<div class="boxcard"><h3>${mark(i.box,'ready',24)}${esc(i.box)}</h3><span class="meta">${gb(i.free)} free of ${gb(i.size)}</span></div>
  <div class="meter done"><i style="width:${(100*(1-i.free/i.size)).toFixed(1)}%"></i></div>
  <div class="sub" style="margin-top:10px">${i.nas?'NAS connected':'NAS not reachable'} · ${i.token?'Hugging Face token set':'No Hugging Face token'}</div>
  <div class="live" data-live="${esc(i.box)}">${liveLine(i.box)}</div>`}</section>`).join('');
 all.sort((a,b)=>(ACTIVE.includes(b.status)-ACTIVE.includes(a.status))||(b.started||0)-(a.started||0));
 let h=NOTE?`<div class="msg ${NOTE.startsWith('Error')?'err':'ok'}" style="margin:0 0 16px">${esc(NOTE)} <button class="link" onclick="NOTE='';refresh()">Dismiss</button></div>`:'';
 if(!all.length){$('jobs').innerHTML=h+'<div class="empty">Nothing downloaded yet.</div>';return}
 // Downloads that finished (or were deleted; older records only say when they started) more than a day ago fold into one row, opened on a click;
 // the browser keeps the choice. Running, queued, failed and stopped ones always show.
 const old=j=>['done','deleted'].includes(j.status)&&Date.now()/1000-(j.finished||j.started||Date.now()/1000)>86400,folded=all.filter(old);
 const fold=!folded.length?'':`<tr class="fold" onclick="JOBALL=!JOBALL;try{localStorage.setItem('fetcher-jobs-all',JOBALL?'1':'0')}catch(e){}draw()"><td colspan="4">
  <div class="name">${JOBALL?'Fold the '+folded.length+' earlier download'+(folded.length>1?'s':''):folded.length+' earlier download'+(folded.length>1?'s':'')}</div>
  <div class="sub">${JOBALL?'shown above':'finished more than a day ago · '+esc([...new Set(folded.map(j=>j.repo.split('/').pop()))].slice(0,4).join(' · '))+(folded.length>4?' …':'')}</div></td>
  <td style="text-align:right"><button class="quiet sm" type="button">${JOBALL?'Fold':'Show'}</button></td></tr>`;
 h+='<table><tr><th>Model</th><th style="width:32%">Progress</th><th style="text-align:right">Speed</th><th style="text-align:right">Left</th><th></th></tr>'+(JOBALL?all:all.filter(j=>!old(j))).map(j=>{
  const pct=j.total?Math.min(100,100*j.have/j.total):0,cls=j.status==='done'?'done':j.status==='failed'?'failed':j.status==='queued'?'queued':'';
  const mine=j.by==='fetcher',a=(w,label,cls2,extra='')=>`<button class="${cls2} sm" onclick="act('${esc(j.box)}','${w}','${esc(j.repo)}','${esc(j.pattern)}'${extra})">${label}</button>`;
  return `<tr><td><div class="name">${esc(j.repo)}</div><div class="sub">${esc(j.pattern)} · ${esc(j.box)}${j.source==='nas'?' · from NAS':j.source==='box'?' · to NAS':''}${mine?'':' · pull.sh'}</div></td>
  <td><div class="row" style="gap:8px"><span class="tag ${stTag(j.status)}">${esc(j.status.replace(' (pull.sh)',''))}</span><span class="sub">${j.status==='deleted'?gb(j.total):`${gb(j.have)} of ${gb(j.total)} · ${pct.toFixed(1)}%`}</span></div>
  <div class="meter ${cls}"><i style="width:${pct.toFixed(1)}%"></i></div>${j.note?`<div class="sub" style="margin-top:6px">${esc(j.note)}</div>`:''}</td>
  <td class="num">${j.rate>0?gb(j.rate)+'/s':''}</td><td class="num">${dur(j.eta)}</td><td style="text-align:right;white-space:nowrap">
  ${mine&&ACTIVE.includes(j.status)?a('cancel','Stop','quiet'):''}
  ${mine&&['failed','cancelled'].includes(j.status)?a('download','Resume','',`,'${j.source}',${!!j.push_nas}`):''}
  ${j.status==='done'&&j.served?`<span class="tag t-ok" title="In ${esc(j.box)}'s llama-swap model list">served on ${esc(j.box)}</span>`:''}
  ${j.status==='done'&&!j.served&&j.total<=104*2**30?a('serve','Serve on '+esc(j.box),'quiet'):''}
  ${mine&&['done','failed','cancelled','deleted'].includes(j.status)?`<button class="link" title="Remove from this list. The files stay." onclick="act('${esc(j.box)}','forget','${esc(j.repo)}','${esc(j.pattern)}')">Remove</button>`:''}
  </td></tr>`}).join('')+fold+'</table>';$('jobs').innerHTML=h;
 $('updated').textContent='Updated '+new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})}
// ---------------------------------------------------------------- live
// What each box's models are doing this second, from the hub (/api/live: the engines' own token
// counts, read every second while a request is open): asked every second while a box is answering,
// every 3 s otherwise. Nothing shows when the page is opened without the hub (no /api/live).
const LIVE={},fmtN=v=>v>=1e5?Math.round(v/1e3)+'k':Math.round(v).toLocaleString('en-US'),tps=v=>v>=100?Math.round(v)+'':v.toFixed(1);
function liveLine(b){const l=LIVE[b];if(!l)return '';if(l.down)return 'Live: no answer';
 if(l.cluster&&!l.llm)return '<b>Cluster mode</b> · lent to the cluster';
 const ms=Object.entries(l.live||{}),more=a=>a.length>1?` · +${a.length-1}`:'';
 const wr=ms.filter(([,m])=>m.written).sort((a,b)=>(b[1].tps||0)-(a[1].tps||0));
 if(wr.length){const sp=wr.reduce((a,[,m])=>a+(m.tps||0),0),n=wr.reduce((a,[,m])=>a+m.written,0);
  return `<b>Writing</b> · ${esc(wr[0][0])}${more(wr)} · <b>${tps(sp)} tok/s</b> · ${fmtN(n)} tokens`}
 const rd=ms.filter(([,m])=>m.reading);
 if(rd.length){const n=rd.reduce((a,[,m])=>a+(m.read||0),0),sp=rd.some(([,m])=>m.read_tps!=null)?rd.reduce((a,[,m])=>a+(m.read_tps||0),0):null,c=rd.reduce((a,[,m])=>a+(m.cached||0),0);
  return `<b>Reading</b> · ${esc(rd[0][0])}${more(rd)} · ${fmtN(n)} read${sp!=null?` · <b>${tps(sp)}/s</b>`:''}${c?` · ${fmtN(c)} cached`:''}`}
 const open=[...new Set(l.open||[])];
 if(open.length)return `<b>Working</b> · ${esc(open[0])}${more(open)}`;
 const ld=(l.loaded||[]).length;return `Idle · ${ld} model${ld===1?'':'s'} in memory`}
function paintLive(){document.querySelectorAll('[data-live]').forEach(el=>{const h=liveLine(el.dataset.live);if(el.innerHTML!==h)el.innerHTML=h})}
async function liveLoop(){let busy=false;
 try{const r=await fetch('/api/live',{cache:'no-store'});if(r.ok){Object.assign(LIVE,await r.json());paintLive();busy=Object.values(LIVE).some(l=>(l.open||[]).length)}}catch(e){}
 setTimeout(liveLoop,document.hidden?15000:busy?1000:3000)}
// ---------------------------------------------------------------- library
// Each box lists its own models; this box also lists the NAS. A version counts as "on" a place
// when that place holds all of its bytes; a smaller copy is still being downloaded or copied.
const LIBS={},CARD={},OPEN=new Set();let LIBNOTE='',ACTS=[];
async function loadLib(){await Promise.all(BOXES.map(async b=>{try{LIBS[b]=await api(b,'/api/library'+(b===SELF?'?nas=1':''),null,15000)}
 catch(e){LIBS[b]={box:b,error:e.message,local:[]}}}));drawLib();
 const s=LIBS[SELF]||{};if(s.nas_ok&&s.nas==null)setTimeout(loadLib,4000);else prefetch()}
function libModels(){const m={},add=(where,list)=>(list||[]).forEach(x=>{const e=m[x.repo]||(m[x.repo]={repo:x.repo,v:{},served:{}});
  if(x.served)e.served[where]=1;x.versions.forEach(v=>{const k=v.pattern,ev=e.v[k]||(e.v[k]={label:v.label,pattern:k,bytes:0,at:{},package:!!v.package,mmproj:!!v.mmproj});
  ev.bytes=Math.max(ev.bytes,v.bytes);ev.at[where]=v.bytes})});
 add('NAS',(LIBS[SELF]||{}).nas);BOXES.forEach(b=>add(b,(LIBS[b]||{}).local));
 return Object.values(m).filter(e=>Object.keys(e.v).length).sort((a,b)=>a.repo.split('/')[1].localeCompare(b.repo.split('/')[1]))}
const full=(v,w)=>v.at[w]!=null&&v.at[w]>=v.bytes*0.999;
const fmtP=p=>!p?'':p>=1e9?(p/1e9).toFixed(p<1e10?1:0)+'B':Math.round(p/1e6)+'M';
const fmtC=n=>!n?'':n>=1048576?(n/1048576).toFixed(n%1048576?1:0)+'M':Math.round(n/1024)+'k';
const fmtD=s=>s?new Date(s).toLocaleDateString([], {year:'numeric',month:'short',day:'numeric'}):'';
function where(e){const places=['NAS',...BOXES],t=[];places.forEach(p=>{const vs=Object.values(e.v),n=vs.filter(v=>full(v,p)).length,part=vs.some(v=>v.at[p]!=null&&!full(v,p));
  if(n||part)t.push(`<span class="tag ${p==='NAS'?'t-info':part&&!n?'t-warn':'t-ok'}">${esc(p)}${part&&!n?' partial':''}</span>`)});
 BOXES.forEach(b=>{if(e.served[b])t.push(`<span class="tag t-ok" title="In ${esc(b)}'s llama-swap model list">served on ${esc(b)}</span>`)});return t.join('')}
let LIBALL=false;try{LIBALL=localStorage.getItem('fetcher-lib-all')==='1'}catch(e){}
function drawLib(){const q=$('q').value.trim().toLowerCase(),all=libModels(),nas=(LIBS[SELF]||{}).nas;
 const list=all.filter(e=>!q||(e.repo+' '+((CARD[e.repo]||{}).architecture||'')).toLowerCase().includes(q));
 // Models only on the NAS (on neither box) fold into one row, opened on a click and kept in this
 // browser; a search always looks through every model.
 const nasOnly=e=>!BOXES.some(b=>e.served[b]||Object.values(e.v).some(v=>v.at[b]!=null)),folded=q?[]:list.filter(nasOnly);
 const shown=q||LIBALL?list:list.filter(e=>!nasOnly(e));
 const fold=!folded.length?'':`<div class="lrow fold" onclick="LIBALL=!LIBALL;try{localStorage.setItem('fetcher-lib-all',LIBALL?'1':'0')}catch(e){}drawLib()"><div>
  <div class="lname">${LIBALL?'Fold the '+folded.length+' model'+(folded.length>1?'s':'')+' only on the NAS':folded.length+' more model'+(folded.length>1?'s':'')+' only on the NAS'}</div>
  <div class="sub">${LIBALL?'shown above':esc(folded.map(e=>e.repo.split('/')[1]).slice(0,4).join(' · '))+(folded.length>4?' …':'')}</div></div>
  <div class="tags"></div><div class="size">${gb(folded.reduce((s,e)=>s+Math.max(...Object.values(e.v).map(v=>v.bytes)),0))}</div><span class="chev">${LIBALL?'−':'+'}</span></div>`;
 const onNas=all.reduce((s,e)=>s+Object.values(e.v).reduce((t,v)=>t+(v.at.NAS||0),0),0);
 $('libsum').textContent=`${all.length} models${nas?' · '+gb(onNas)+' on the NAS':(LIBS[SELF]||{}).nas_ok===false?' · NAS not reachable':' · reading the NAS'}`;
 $('libnote').innerHTML=LIBNOTE?`<div class="msg ${LIBNOTE.startsWith('Error')?'err':'ok'}">${esc(LIBNOTE)} <button class="link" onclick="LIBNOTE='';drawLib()">Dismiss</button></div>`:'';
 const down=BOXES.filter(b=>(LIBS[b]||{}).error);
 ACTS=[];$('lib').innerHTML=(down.length?`<div class="msg err">${down.map(b=>esc(b)+': '+esc(LIBS[b].error)).join('; ')}</div>`:'')+
  (list.length?shown.map(e=>{const c=CARD[e.repo]||{},[org,name]=e.repo.split('/'),vs=Object.values(e.v),open=OPEN.has(e.repo);
   const sub=[org,vs.length+' version'+(vs.length>1?'s':''),c.architecture,fmtP(c.params)&&fmtP(c.params)+' parameters',c.loom?'Loom':''].filter(Boolean).join(' · ');
   return `<div class="lrow ${open?'open':''}" onclick="toggle(${JSON.stringify(e.repo).replace(/"/g,'&quot;')})"><div><div class="lname">${esc(name)}</div><div class="sub">${esc(sub)}</div></div>
   <div class="tags">${where(e)}</div><div class="size">${gb(Math.max(...vs.map(v=>v.bytes)))}</div><span class="chev">${open?'−':'+'}</span></div>
   ${open?`<div class="ldetail" data-repo="${esc(e.repo)}">${detail(e)}</div>`:''}`}).join('')+fold:`<div class="empty">${q?'No model matches.':'No models yet.'}</div>`)}
// The card is read where the model is: this box if it or the NAS has it, else the box that does.
function cardBox(repo){const e=libModels().find(x=>x.repo===repo);if(!e)return SELF;const vs=Object.values(e.v),has=p=>vs.some(v=>v.at[p]!=null);
 return has(SELF)||has('NAS')?SELF:BOXES.find(has)||SELF}
function toggle(repo){OPEN.has(repo)?OPEN.delete(repo):OPEN.add(repo);drawLib();if(OPEN.has(repo)&&!CARD[repo])getCard(repo)}
async function getCard(repo){try{CARD[repo]=await api(cardBox(repo),'/api/card?repo='+encodeURIComponent(repo),null,60000)}catch(e){CARD[repo]={error:e.message}}
 const el=document.querySelector(`.ldetail[data-repo="${CSS.escape(repo)}"]`),e=libModels().find(x=>x.repo===repo);if(el&&e)el.innerHTML=detail(e)}
async function prefetch(){for(const e of libModels())if(!CARD[e.repo]){try{CARD[e.repo]=await api(cardBox(e.repo),'/api/card?repo='+encodeURIComponent(e.repo),null,60000)}catch(x){}}
 if(!OPEN.size)drawLib()}
function act2(i){const [box,what,repo,pattern,source,msg]=ACTS[i];LIBNOTE='';
 api(box,'/api/'+what,{repo,pattern,source,push_nas:source==='box'}).then(r=>{LIBNOTE=what==='serve'?(r.already?`Already on ${box}'s model list as ${r.id}.`:
  `Added to ${box} as ${r.id}: use it at http://${box}:8080/v1. For the gateway, also add it to gateway/litellm.yaml.`):msg;refresh();loadLib()})
  .catch(x=>{LIBNOTE='Error: '+x.message;drawLib()})}
function btn(label,a){ACTS.push(a);return `<button class="quiet sm" onclick="event.stopPropagation();act2(${ACTS.length-1})">${esc(label)}</button>`}
function detail(e){const c=CARD[e.repo],vs=Object.values(e.v),[org,name]=e.repo.split('/');let h='';
 const hf=c&&c.hf_repo?`<a href="https://huggingface.co/${esc(c.hf_repo)}" target="_blank" rel="noopener">Open on Hugging Face</a>`:'';
 h+=`<div class="dhead"><h3>${esc(c&&c.loom&&c.loom.name||name)}</h3>${hf}</div>`;
 if(!c)h+='<div class="msg wait">Loading the model card</div>';
 else if(c.error)h+=`<div class="msg err">${esc(c.error)}</div>`;
 else{const L=c.loom,f=[['Made by',org==='loom'?'loom-fun (Loom package)':c.local?'Built on these boxes'+(c.hf_repo?', published as '+c.hf_repo:''):org],['Architecture',c.architecture],['Parameters',fmtP(c.params)],
   ['Context',fmtC(L&&L.context||c.context)+(L&&L.context?' (package)':c.context?' (trained)':'')],['License',c.license],['Task',c.pipeline],
   ['Base model',(L&&L.base?[L.base]:c.base_model||[]).map(b=>`<a href="https://huggingface.co/${esc(b)}" target="_blank" rel="noopener">${esc(b)}</a>`).join('<br>'),1],
   ['Updated',fmtD(c.updated)],['Downloads',c.downloads!=null?Number(c.downloads).toLocaleString():c.dl_checked?'not tracked by Hugging Face':''],['Likes',c.likes!=null?String(c.likes):''],
   ...(L?[['Loom model id',L.id],['Presets',(L.presets||[]).join(', ')],['Reply limit',L.max_tokens?Number(L.max_tokens).toLocaleString()+' tokens':'']]:[])];
  h+='<dl class="facts">'+f.filter(x=>x[1]).map(([k,v,raw])=>`<div><dt>${k}</dt><dd>${raw?v:esc(v)}</dd></div>`).join('')+'</dl>'}
 h+='<table class="vers"><tr><th>Version</th><th style="text-align:right">Size</th><th>Where</th><th></th></tr>'+vs.sort((a,b)=>a.bytes-b.bytes).map(v=>{
  const tg=['NAS',...BOXES].filter(p=>v.at[p]!=null).map(p=>full(v,p)?`<span class="tag ${p==='NAS'?'t-info':'t-ok'}">${esc(p)}</span>`:
   `<span class="tag t-warn">${esc(p)} ${Math.floor(100*v.at[p]/v.bytes)}%</span>`).join(' ');
  // Over one box's limit, a version only runs in cluster mode, which serves from castor.
  const big=v.bytes>104*2**30,b=[];BOXES.forEach(x=>{if(v.at[x]==null&&full(v,'NAS')&&(!big||x==='castor'))b.push(btn('Copy to '+x,[x,'download',e.repo,v.pattern,'nas',`Queued on ${x}: copying ${v.label} from the NAS. Progress is under Downloads.`]))});
  if(!full(v,'NAS')&&(LIBS[SELF]||{}).nas_ok){const src=BOXES.find(x=>full(v,x));if(src)b.push(btn('Copy to NAS',[src,'download',e.repo,v.pattern,'box',`Queued on ${src}: copying ${v.label} to the NAS. Progress is under Downloads.`]))}
  BOXES.forEach(x=>{if(full(v,x)&&!v.package&&!v.mmproj&&!e.served[x]&&v.bytes<=104*2**30)b.push(btn('Serve on '+x,[x,'serve',e.repo,v.pattern]))});
  const fit=v.mmproj?'vision add-on':!big?'':v.bytes<=200*2**30?'cluster mode':'too big to run';
  return `<tr><td><div class="name">${esc(v.label)}</div>${fit?`<div class="sub">${fit}</div>`:''}</td><td class="num">${gb(v.bytes)}</td><td>${tg}</td><td><div class="acts">${b.join('')}</div></td></tr>`}).join('')+'</table>';
 if(c&&!c.error)h+=c.readme?`<div class="readme">${md(c.readme)}</div>`:`<div class="sub" style="margin-top:18px">${c.local&&!c.hf_repo?'Built on these boxes and not published, so it has no model card.':'This model has no model card.'}</div>`;
 return h}
// A small Markdown reader for model cards: headings, paragraphs, lists, quotes, code and tables.
// Raw HTML is dropped and images are left out, so a card can't load anything into the page.
function inl(s){return s.replace(/!\[[^\]]*\]\([^)]*\)/g,'').replace(/\[\s*\]\([^)]*\)/g,'').replace(/^\s*\[!(\w+)\]\s*/,(m,k)=>'<b>'+k[0]+k.slice(1).toLowerCase()+':</b> ').replace(/`([^`]+)`/g,'<code>$1</code>')
 .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,'<a href="$2" target="_blank" rel="noopener">$1</a>').replace(/\[([^\]]+)\]\([^)]*\)/g,'$1')
 .replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/(^|[\s(])\*([^*\s][^*]*)\*/g,'$1<i>$2</i>')}
function mdTable(rows){const cells=r=>r.trim().replace(/^\||\|$/g,'').split('|').map(c=>c.trim()),body=rows.filter(r=>!/^\s*\|?\s*:?-{2,}/.test(r));
 if(!body.length)return '';const [h,...rest]=body;
 return '<div class="tw"><table class="mdt"><tr>'+cells(h).map(c=>'<th>'+inl(esc(c))+'</th>').join('')+'</tr>'+rest.map(r=>'<tr>'+cells(r).map(c=>'<td>'+inl(esc(c))+'</td>').join('')+'</tr>').join('')+'</table></div>'}
function md(src){src=src.replace(/\r/g,'').replace(/<!--[\s\S]*?-->/g,'').replace(/<(script|style)\b[\s\S]*?<\/\1>/gi,'').replace(/<(br|hr|p|div)\b[^>]*>/gi,'\n')
 .replace(/<\/?(a|b|i|u|s|em|strong|p|div|span|img|br|hr|h[1-6]|center|table|thead|tbody|tr|td|th|ul|ol|li|sup|sub|small|big|details|summary|picture|source|video|audio|iframe|font|figure|figcaption|section|article|header|footer|nav|kbd|mark|del|ins|svg|path|g)\b[^>]*>/gi,'')
 .replace(/&nbsp;/g,' ').replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>');
 const L=src.split('\n'),o=[],LI=/^\s*([-*+]|\d+\.)\s+/;let i=0;
 while(i<L.length){const l=L[i];let m;
  if(/^\s*```/.test(l)){const c=[];i++;while(i<L.length&&!/^\s*```/.test(L[i]))c.push(L[i++]);i++;o.push('<pre><code>'+esc(c.join('\n'))+'</code></pre>');continue}
  if((m=l.match(/^\s*(#{1,6})\s+(.*)/))){const n=Math.min(6,m[1].length+2);o.push(`<h${n}>${inl(esc(m[2].replace(/\s#+\s*$/,'')))}</h${n}>`);i++;continue}
  if(/^\s*\|/.test(l)){const r=[];while(i<L.length&&/^\s*\|/.test(L[i]))r.push(L[i++]);o.push(mdTable(r));continue}
  if(/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(l)){o.push('<hr>');i++;continue}
  if(LI.test(l)){const it=[],ol=/^\s*\d+\./.test(l);while(i<L.length&&LI.test(L[i]))it.push(L[i++].replace(LI,''));
   o.push(`<${ol?'ol':'ul'}>`+it.map(x=>'<li>'+inl(esc(x))+'</li>').join('')+`</${ol?'ol':'ul'}>`);continue}
  if(/^\s*>/.test(l)){const q=[];while(i<L.length&&/^\s*>/.test(L[i]))q.push(L[i++].replace(/^\s*>\s?/,''));o.push('<blockquote>'+inl(esc(q.join(' ')))+'</blockquote>');continue}
  if(!l.trim()){i++;continue}
  const p=[l];i++;while(i<L.length&&L[i].trim()&&!/^\s*(```|#{1,6}\s|\||>)/.test(L[i])&&!LI.test(L[i]))p.push(L[i++]);
  o.push('<p>'+inl(esc(p.map(x=>x.trim()).join(' ')))+'</p>')}
 return o.join('')}
// Guide: which model to use, what to download, and how to point a coding agent at the gateway.
// The model list mirrors llm/config/*.yaml (context = each entry's -c, or the model's native length on Halogen and Gufo).
const GM=[
 {id:'qwen4-35b-a3b',name:'Qwen4 35B',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen3.8-flash-next',name:'Qwen3.8 Flash-Next',ctx:262144,out:32768,think:1},
 {id:'qwen3.8-flash-next-1m',name:'Qwen3.8 Flash-Next 1M',ctx:1048576,out:32768,think:1},
 {id:'qwen4-35b-a3b-pollux',name:'Qwen4 35B (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'nemochonk-nano-95b',name:'Mistral 5 Nano 95B',ctx:262144,out:32768,img:1},
 {id:'gpt-oss-120b',name:'gpt-oss 120B',ctx:131072,out:32768,think:1},
 {id:'qwen4-35b',name:'Qwen4 35B uncensored',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pollux',name:'Qwen4 35B uncensored (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen3.8-flash-next-uncensored',name:'Qwen3.8 Flash-Next uncensored',ctx:262144,out:32768,think:1},
 {id:'qwen4-35b-cyber',name:'Qwen4 35B Cyber',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-thinkingcap',name:'Qwen4 35B ThinkingCap',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi',name:'Qwen4 35B for pi',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi-uncensored',name:'Qwen4 35B for pi, uncensored',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi-pollux',name:'Qwen4 35B for pi (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi-uncensored-pollux',name:'Qwen4 35B for pi, uncensored (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'minimax-m2.5',name:'MiniMax M2.5 230B',ctx:32768,out:8192,think:1}];
const GW=location.hostname.endsWith('.local')?'pollux.local':'pollux';
const KEYVAR='LITELLM_API_KEY';
let GTAB='g-use',HAR='pi';
// JSON as people write it: lists of plain values, and small objects of plain values, on one line.
const pj=o=>JSON.stringify(o,null,2).replace(/\[\n\s*([^\[\]{}]*?)\n\s*\]/g,(_,x)=>'['+x.split(/,\n\s*/).join(', ')+']')
 .replace(/\{\n\s*([^\[\]{}]*?)\n\s*\}/g,(m,x)=>{const one='{ '+x.split(/,\n\s*/).join(', ')+' }';return one.length<=72?one:m});
const HARS={
 pi:{name:'pi',run:(m,k,b)=>({
  lead:`pi (<a href="https://github.com/earendil-works/pi" target="_blank" rel="noopener">earendil-works/pi</a>; install with <code>npm i -g @earendil-works/pi-coding-agent</code>) reads extra models from one file. Add this provider, or merge it into the file you have:`,
  blocks:[{file:'~/.pi/agent/models.json',code:pj({providers:{binarystar:{baseUrl:b+'/v1',api:'openai-completions',apiKey:'$'+KEYVAR,
    models:[{id:m.id,name:m.name,reasoning:!!m.think,input:m.img?['text','image']:['text'],contextWindow:m.ctx,maxTokens:m.out,
     cost:{input:0,output:0,cacheRead:0,cacheWrite:0},compat:{thinkingFormat:'openai',supportsReasoningEffort:true}}]}}})},
   {file:'Shell (add to ~/.zshrc or ~/.bashrc)',code:`export ${KEYVAR}=${k}\npi --model binarystar/${m.id}`}],
  notes:[`Inside pi, <code>/model</code> switches models (and rereads the file) and <code>/thinking</code> sets how much it thinks. <code>pi --list-models</code> shows what it found.`,
   `Leave out <code>contextWindow</code> and pi assumes 128k.`]})},
 opencode:{name:'OpenCode',run:(m,k,b)=>({
  lead:`<a href="https://opencode.ai" target="_blank" rel="noopener">OpenCode</a> takes providers in its config file, globally or per project (<code>opencode.json</code> in the repo). This is the V2 format; OpenCode still reads the older one.`,
  blocks:[{file:'~/.config/opencode/opencode.json',code:pj({$schema:'https://opencode.ai/config.json',model:'binarystar/'+m.id,
    providers:{binarystar:{name:'Binary Star',package:'@opencode/ai/providers/openai-compatible',settings:{baseURL:b+'/v1',apiKey:'{env:'+KEYVAR+'}'},
     models:{[m.id]:{capabilities:{tools:true,input:m.img?['text','image']:['text'],output:['text'],...(m.think?{reasoning:{supported:true,effort:['low','medium','high']}}:{})},
      limit:{context:m.ctx,output:m.out}}}}}})},
   {file:'Shell',code:`export ${KEYVAR}=${k}\nopencode`}],
  notes:[`<code>/models</code> switches models in a session; <code>binarystar/${esc(m.id)}#high</code> picks a thinking level.`,
   `Set <code>limit</code>: for a model it does not know, OpenCode assumes 200k context.`]})},
 claude:{name:'Claude Code',run:(m,k,b)=>({
  lead:`Claude Code speaks Anthropic's API, which the gateway also answers. Put this in your user settings, not in a project's <code>.claude/settings.json</code>, so the key is never committed. Anthropic does not support Claude Code with other models; it works, but some features (effort levels, tool search) stay off.`,
  blocks:[{file:'~/.claude/settings.json',code:pj({env:Object.assign({ANTHROPIC_BASE_URL:b,ANTHROPIC_AUTH_TOKEN:k,ANTHROPIC_MODEL:m.id,
    ANTHROPIC_DEFAULT_OPUS_MODEL:m.id,ANTHROPIC_DEFAULT_SONNET_MODEL:m.id,ANTHROPIC_DEFAULT_HAIKU_MODEL:m.id,CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC:'1'},
    m.ctx<1000000?{CLAUDE_CODE_MAX_CONTEXT_TOKENS:String(m.ctx)}:{})})}],
  notes:[`The base URL has no <code>/v1</code>: Claude Code adds <code>/v1/messages</code> itself.`,
   `The Haiku setting is the model for background jobs such as naming a session; it must be one the gateway serves, or those calls fail. Use the same model as the main one so the box does not swap models between calls.`,
   `To keep your Anthropic account for other work, put the same lines in a separate file and start with <code>claude --settings ~/.claude/binarystar.json</code>.`]})},
 codex:{name:'Codex CLI',run:(m,k,b)=>({
  lead:`OpenAI's Codex CLI now talks only the Responses API (<code>wire_api = "responses"</code>), which the gateway answers. Providers belong in your user config; Codex ignores them in a project's <code>.codex/config.toml</code>.`,
  blocks:[{file:'~/.codex/config.toml',code:`model = "${m.id}"\nmodel_provider = "binarystar"\nmodel_context_window = ${m.ctx}\n${m.think?'model_reasoning_effort = "medium"\n':''}\n[model_providers.binarystar]\nname = "Binary Star"\nbase_url = "${b}/v1"\nenv_key = "${KEYVAR}"\nwire_api = "responses"`},
   {file:'Shell',code:`export ${KEYVAR}=${k}\ncodex`}],
  notes:[`<code>/model</code> or <code>codex -m &lt;id&gt;</code> switches models. To keep OpenAI as your default, put these lines in <code>~/.codex/binarystar.config.toml</code> and start with <code>codex --profile binarystar</code>.`]})},
 aider:{name:'Aider',run:(m,k,b)=>({
  lead:`<a href="https://aider.chat" target="_blank" rel="noopener">Aider</a> reaches the gateway as an OpenAI-compatible server; the model id gets an <code>openai/</code> prefix.`,
  blocks:[{file:'Shell',code:`export OPENAI_API_BASE=${b}/v1\nexport OPENAI_API_KEY=${k}\naider --model openai/${m.id} --edit-format diff`},
   {file:'~/.aider.model.metadata.json',code:pj({['openai/'+m.id]:{max_input_tokens:m.ctx,max_output_tokens:m.out,input_cost_per_token:0,output_cost_per_token:0,litellm_provider:'openai',mode:'chat'}})}],
  notes:[`<code>--edit-format diff</code> sends only the changed lines, much faster than whole files. The metadata file tells aider the context size; without it aider warns about an unknown model.`]})},
 continue:{name:'Continue',run:(m,k,b)=>({
  lead:`<a href="https://continue.dev" target="_blank" rel="noopener">Continue</a> (VS Code, JetBrains) reads models from its config file. Add this under <code>models:</code>.`,
  blocks:[{file:'~/.continue/config.yaml',code:`name: Binary Star\nversion: 0.0.1\nschema: v1\nmodels:\n  - name: ${m.name}\n    provider: openai\n    model: ${m.id}\n    apiBase: ${b}/v1\n    apiKey: ${k}\n    roles: [chat, edit, apply]\n    capabilities: [tool_use${m.img?', image_input':''}]\n    defaultCompletionOptions:\n      contextLength: ${m.ctx}\n      maxTokens: ${m.out}`}],
  notes:[`<code>tool_use</code> is what Agent mode needs; Continue does not detect it for these model ids. Pick the model in the dropdown under the chat box.`]})},
 cline:{name:'Cline',run:(m,k,b)=>({
  lead:`<a href="https://cline.bot" target="_blank" rel="noopener">Cline</a> (VS Code) is set up in its settings panel (the gear icon):`,
  blocks:[{file:'Settings',code:`API Provider        OpenAI Compatible\nBase URL            ${b}/v1\nAPI Key             ${k}\nModel ID            ${m.id}\nContext Window Size ${m.ctx}\nMax Output Tokens   ${m.out}\nSupports Images     ${m.img?'yes':'no'}`}],
  notes:[`Press Verify after filling them in. Set the context window, or Cline assumes a small one and trims the conversation early.`]})},
 other:{name:'Other apps',run:(m,k,b)=>({
  lead:`Anything that takes an OpenAI-compatible base URL works the same way: base URL, key, model id. To check a key and see every model:`,
  blocks:[{file:'Shell',code:`curl ${b}/v1/models -H "Authorization: Bearer ${k}"`},
   {file:'Python (pip install openai)',code:`from openai import OpenAI\nclient = OpenAI(base_url="${b}/v1", api_key="${k}")\nr = client.chat.completions.create(\n    model="${m.id}",\n    messages=[{"role": "user", "content": "Hello"}],\n    reasoning_effort="none",  # skip thinking; "high" for more\n)\nprint(r.choices[0].message.content)`}],
  notes:[`The gateway also answers OpenAI's Responses API (<code>/v1/responses</code>) and Anthropic's Messages API (<code>/v1/messages</code>), with tool calls and streaming.`]})}};
function gTab(t){GTAB=t;document.querySelectorAll('#gTabs button').forEach(x=>x.classList.toggle('on',x.dataset.t===t));
 document.querySelectorAll('.gpane').forEach(p=>p.hidden=p.id!==t);if(t==='g-agent')drawAgent()}
function gHar(h){HAR=h;drawAgent()}
function drawAgent(){const sel=$('gModel');if(!sel.options.length)sel.innerHTML=GM.map(m=>`<option value="${m.id}">${m.id}</option>`).join('');
 const m=GM.find(x=>x.id===sel.value)||GM[0],k=$('gKey').value.trim()||'<your key>',b=`http://${GW}:4000`;
 $('gwOpenai').textContent=b+'/v1';$('gwAnth').textContent=b;
 $('gHar').innerHTML=Object.entries(HARS).map(([h,v])=>`<button class="${h===HAR?'on':''}" onclick="gHar('${h}')">${v.name}</button>`).join('');
 const r=HARS[HAR].run(m,k,b);GBLOCKS=r.blocks.map(x=>x.code);
 $('gSnip').innerHTML=`<p class="gintro">${r.lead}</p>`+r.blocks.map((x,i)=>`<div class="gcode"><div class="ghead"><span>${esc(x.file)}</span><button class="copy" onclick="gCopy(${i},this)">Copy</button></div><pre>${esc(x.code)}</pre></div>`).join('')
  +`<ul class="gnotes">${r.notes.map(n=>`<li>${n}</li>`).join('')}</ul>`}
let GBLOCKS=[];
function gCopy(i,el){copy(GBLOCKS[i],el)}
// The clipboard API needs HTTPS or localhost; this page is plain HTTP on the home network, so fall back to a hidden text box.
function copy(t,el){const was=el.textContent,done=()=>{el.textContent='Copied';setTimeout(()=>el.textContent=was,1200)};
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(done);
 const ta=document.createElement('textarea');ta.value=t;ta.style.cssText='position:fixed;opacity:0';document.body.appendChild(ta);ta.select();
 try{document.execCommand('copy');done()}finally{ta.remove()}}
init();
</script></body></html>"""


PAGE = PAGE.replace("%BOX%", BOX).replace("%PEER%", "castor" if BOX == "pollux" else "pollux")   # the other box
PAGE_BYTES = PAGE.encode()
PAGE_GZ = gzip.compress(PAGE_BYTES, 9)
PAGE_ETAG = '"' + hashlib.sha256(PAGE_BYTES).hexdigest()[:16] + '"'


if __name__ == "__main__":
    JOBS.mkdir(parents=True, exist_ok=True)
    for j in load_jobs():   # a restart puts unfinished fetcher jobs back in the queue
        if j.get("by") == "fetcher" and j.get("status") not in ("done", "failed", "cancelled", "queued"):
            j["status"] = "queued"
            save_job(j)
    threading.Thread(target=worker, daemon=True).start()
    print(f"model fetcher for {BOX} on :{PORT}; peers {PEERS}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
