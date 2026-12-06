#!/usr/bin/env python3
"""Model fetcher: a web page on :8090 to download any GGUF model from Hugging Face to either box.

Paste a Hugging Face link (or org/repo). The page checks it first: which GGUF versions it has,
their sizes, whether there is room on the drive, whether it fits one box's GPU memory or needs
cluster mode, and whether this box or the NAS already has it. Then it downloads the chosen
version one file at a time (resumes after drops, checks each file's SHA-256), optionally copies
it to the NAS, and can add it to the box's llama-swap config.

Runs on both boxes ("fetcher" in models/compose.yaml). Either box's page shows both: requests
for the other box go to its fetcher over the private link. No login: keep :8090 on the home
network and Tailscale, like every other port here.

Standard library only.
"""
import fnmatch
import gzip
import hashlib
import http.server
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
MODELS = pathlib.Path(os.environ.get("MODELS", "/models"))
NAS = pathlib.Path(os.environ.get("NAS", "/nas"))
TOKEN_FILE = pathlib.Path(os.environ.get("HF_TOKEN_FILE", "/hf/token"))
LLM_CONFIG = pathlib.Path(os.environ.get("LLM_CONFIG_FILE", "/llm-config/config.yaml"))
PORT = int(os.environ.get("PORT", "8090"))
GiB = 2**30
ONE_BOX = 110 * GiB      # weights that fit one box's 120 GiB GPU limit with room for context
CLUSTER = 232 * GiB      # both boxes together (2 x 120 GiB) over llama.cpp RPC, minus a little context
JOBS = MODELS / ".downloads"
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
        g["tight"] = (100 * GiB < g["bytes"] <= ONE_BOX) or (215 * GiB < g["bytes"] <= CLUSTER)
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
            "gated": bool(info.get("gated")), "downloads": info.get("downloads", 0), "likes": info.get("likes", 0),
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
    root = (base or MODELS) / j["repo"]
    have = 0
    if root.is_dir():
        pat, pat_dir = j["pattern"], os.path.dirname(j["pattern"])
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                full = os.path.join(dirpath, f)
                rel = os.path.relpath(full, root)
                try:
                    size = os.lstat(full).st_size
                except OSError:
                    continue
                if rel.startswith(".cache/huggingface/download/") and rel.endswith(".incomplete"):
                    inner = os.path.dirname(rel[len(".cache/huggingface/download/"):])
                    if fnmatch.fnmatch(inner, pat_dir) or inner == pat_dir:
                        have += size
                elif rel.endswith(".part") and fnmatch.fnmatch(rel[:-5], pat):
                    have += size
                elif not rel.startswith(".") and fnmatch.fnmatch(rel, pat):
                    have += size
        if j.get("parts"):
            joined = root / PARTS.sub(".gguf", j["files"][0]) if j.get("files") else None
            if joined and joined.exists():
                have = max(have, joined.stat().st_size)
    return have


def job_view(j):
    jid = job_id(j["repo"], j["pattern"])
    if str(j.get("status", "")).startswith("copying") and jid in COPIED:
        have = COPIED[jid]               # counted by the copy itself: no file checks on the NAS
    elif j.get("status") == "copying to NAS":
        have = off_thread(("progress", j["repo"], j["pattern"]), lambda: progress(j, NAS), 0)
    else:
        have = progress(j)
    total = j.get("total") or 0
    status = j.get("status")
    if not status:  # started by pull.sh: infer from the files
        status = "done" if total and have >= total * 0.999 else "downloading (pull.sh)"
    jid = job_id(j["repo"], j["pattern"])
    now = time.time()
    samples = [x for x in speed.get(jid, []) if now - x[0] <= 60 and x[1] <= have] + [(now, have)]
    speed[jid] = samples
    span = samples[-1][0] - samples[0][0]
    rate = (samples[-1][1] - samples[0][1]) / span if span >= 5 else 0.0
    served = False
    if status == "done" and LLM_CONFIG.exists():
        served = f"/models/{j['repo']}/" in LLM_CONFIG.read_text()
    return {**j, "box": BOX, "have": have, "rate": rate, "status": status, "served": served,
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
        if j["source"] == "nas":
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
        if j.get("push_nas") and j["source"] != "nas" and nas_ok():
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
    if source == "nas":
        files = sorted(files_matching(NAS, repo, pattern))
        total = sum((NAS / repo / f).stat().st_size for f in files)
        opt = {"files": files, "bytes": total, "parts": False}
    free = os.statvfs(MODELS)
    if opt["bytes"] - have_bytes(MODELS, repo, pattern) > free.f_bavail * free.f_frsize:
        raise ValueError(f"Not enough space on {BOX}: needs {opt['bytes'] / GiB:.0f} GiB.")
    j = {"repo": repo, "pattern": pattern, "total": opt["bytes"], "files": opt["files"], "parts": opt["parts"],
         "source": source, "push_nas": bool(body.get("push_nas")), "status": "queued", "note": "",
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
    entry = (f"  {mid}:\n"
             f"    name: \"{repo.split('/')[1]} ({os.path.basename(first)})\"\n"
             f"    # added by the model fetcher; adjust -c (context) to taste\n"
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


def info():
    st = os.statvfs(MODELS)
    return {"box": BOX, "free": st.f_bavail * st.f_frsize, "size": st.f_blocks * st.f_frsize,
            "nas": off_thread("nas_ok", nas_ok, False), "token": TOKEN_FILE.exists()}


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

    def route(self, method):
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
<title>Get models · Binary Star</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='64' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%230B0D12'/%3E%3Cg transform='translate(6.00 12.59) scale(0.34667) translate(-26 -4)'%3E%3Cmask id='m' maskUnits='userSpaceOnUse' x='26' y='4' width='150' height='112'%3E%3Crect x='26' y='4' width='150' height='112' fill='%23fff'/%3E%3Ccircle cx='122' cy='60' r='44' fill='none' stroke='%23000' stroke-width='22'/%3E%3C/mask%3E%3Ccircle cx='78' cy='60' r='46' fill='%23F5A742' mask='url(%23m)'/%3E%3Ccircle cx='122' cy='60' r='44' fill='none' stroke='%238CCBFF' stroke-width='12'/%3E%3C/g%3E%3C/svg%3E">
<style>
:root{--bg:#F7F6F3;--surface:#FFFFFF;--line:#EAEAEA;--text:#2F3437;--muted:#787774;--ink:#111111;
--sans:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",Helvetica,Arial,sans-serif;
--serif:"New York","Iowan Old Style",Charter,Georgia,serif;--mono:"SF Mono",ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}html{-webkit-font-smoothing:antialiased}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 var(--sans)}
main{max-width:1040px;margin:0 auto;padding:40px 24px 96px}
nav{display:flex;justify-content:space-between;align-items:center;font-size:13.5px;color:var(--muted);margin-bottom:36px}
nav a{color:var(--muted);text-decoration:none}nav a:hover{color:var(--ink)}
h1{font:400 38px/1.1 var(--serif);letter-spacing:-.03em;margin:0;color:var(--ink);display:flex;align-items:center;gap:14px}
h1 .mark{flex:none}
.lede{color:var(--muted);margin:8px 0 28px;max-width:640px}
h2{font:600 11px/1 var(--sans);letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:40px 0 14px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:24px 26px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
input[type=text]{flex:1;min-width:280px;background:var(--surface);border:1px solid #DCDBD7;color:var(--ink);border-radius:6px;
padding:11px 13px;font:14px var(--mono);outline:none}input[type=text]:focus{border-color:var(--ink)}
button{font:600 14px/1 var(--sans);border-radius:6px;padding:12px 18px;cursor:pointer;border:1px solid var(--ink);background:var(--ink);color:#fff;transition:background .15s,transform .1s}
button:hover{background:#333}button:active{transform:scale(.98)}button:disabled{opacity:.35;cursor:default;transform:none}
button.quiet{background:var(--surface);color:var(--ink);border-color:#DCDBD7}button.quiet:hover{border-color:var(--ink);background:var(--surface)}
button.link{background:none;border:0;color:var(--muted);padding:4px 0;font-weight:500;font-size:13px}button.link:hover{color:var(--ink);background:none}
.controls{display:flex;gap:28px;flex-wrap:wrap;align-items:center;margin-top:16px;font-size:14px;color:var(--muted)}
.seg{display:inline-flex;border:1px solid #DCDBD7;border-radius:6px;overflow:hidden;margin-left:10px}
.seg button{border:0;border-radius:0;background:var(--surface);color:var(--muted);padding:8px 16px;font-weight:500}
.seg button+button{border-left:1px solid #DCDBD7}.seg button.on{background:var(--ink);color:#fff}
label.chk{display:flex;gap:8px;align-items:center;cursor:pointer}input[type=checkbox]{accent-color:#111;width:15px;height:15px}
.repo{display:flex;justify-content:space-between;align-items:baseline;gap:16px;flex-wrap:wrap;margin:26px 0 4px}
.repo h3{font:400 24px/1.2 var(--serif);letter-spacing:-.02em;margin:0;color:var(--ink);word-break:break-all}
.repo a{color:var(--muted);font-size:13px}.meta{color:var(--muted);font-size:13.5px}
.opts{margin-top:14px;border-top:1px solid var(--line)}
.opt{display:grid;grid-template-columns:18px 1fr auto 90px;gap:14px;align-items:center;padding:12px 4px;border-bottom:1px solid var(--line);cursor:pointer}
.opt:hover{background:#FBFBFA}.opt.sel{background:#F7F6F3}
.opt input{accent-color:#111;margin:0}.name{font:13px var(--mono);color:var(--ink);word-break:break-all}
.sub{color:var(--muted);font-size:12.5px}.size{font:13px var(--mono);color:var(--text);text-align:right}
.tags{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.tag{display:inline-block;font:600 10.5px/1 var(--sans);letter-spacing:.06em;text-transform:uppercase;padding:5px 8px;border-radius:999px;white-space:nowrap}
.t-ok{background:#EDF3EC;color:#346538}.t-bad{background:#FDEBEC;color:#9F2F2D}.t-warn{background:#FBF3DB;color:#956400}
.t-info{background:#E1F3FE;color:#1F6C9F}.t-off{background:#F1F1EF;color:var(--muted)}
.actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap;position:sticky;bottom:0;background:var(--surface);padding:14px 0 2px;margin-top:4px;border-top:1px solid var(--line)}
.picked{flex:1;min-width:200px;font-size:13.5px;color:var(--muted)}.picked b{font:500 13px var(--mono);color:var(--ink)}
.msg{padding:12px 14px;border-radius:6px;margin-top:16px;font-size:14px;border:1px solid}
.msg.err{background:#FDEBEC;color:#9F2F2D;border-color:#F4D3D4}.msg.ok{background:#EDF3EC;color:#346538;border-color:#D5E3D3}
.msg.wait{background:#F7F6F3;color:var(--muted);border-color:var(--line)}
.boxes{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:760px){.boxes{grid-template-columns:1fr}.opt{grid-template-columns:18px 1fr 80px}.opt .tags{grid-column:2/4;justify-content:flex-start}}
.boxcard{display:flex;justify-content:space-between;align-items:center}
.boxcard h3{font:400 22px/1.1 var(--serif);margin:0;color:var(--ink);display:flex;align-items:center;gap:10px}
.mk{flex:none}.mk.pollux{color:#E08A1E}.mk.castor{color:#2B7BD0}.mk.idle{opacity:.45}.mk.down,.mk.off{color:#C9CED8}
.meter{height:4px;background:var(--line);border-radius:2px;overflow:hidden;margin-top:8px}
.meter i{display:block;height:100%;background:var(--ink);transition:width .6s cubic-bezier(.16,1,.3,1)}
.meter.done i{background:#346538}.meter.failed i{background:#9F2F2D}.meter.queued i{background:#C9C8C3}
table{width:100%;border-collapse:collapse}td{padding:14px 8px;border-bottom:1px solid var(--line);vertical-align:top;font-size:14px}
tr:last-child td{border-bottom:0}th{font:600 11px var(--sans);letter-spacing:.06em;text-transform:uppercase;color:var(--muted);text-align:left;padding:0 8px 10px;border-bottom:1px solid var(--line)}
.num{font:13px var(--mono);text-align:right;white-space:nowrap}.empty{color:var(--muted);padding:18px 0}
.foot{color:var(--muted);font-size:13px;margin-top:20px;max-width:720px}
a{color:var(--ink)}
.fade{opacity:0;transform:translateY(12px);animation:in .6s cubic-bezier(.16,1,.3,1) forwards;animation-delay:calc(var(--i,0)*70ms)}
@keyframes in{to{opacity:1;transform:none}}@media(prefers-reduced-motion:reduce){.fade{animation:none;opacity:1;transform:none}}
</style></head><body><main>
<nav class="fade"><a id="hub" href="/">Binary Star</a><span id="updated"></span></nav>
<h1 class="fade" style="--i:1"><svg class="mark" viewBox="26 4 150 112" width="46" height="34" aria-hidden="true"><mask id="bs-gap" maskUnits="userSpaceOnUse" x="26" y="4" width="150" height="112"><rect x="26" y="4" width="150" height="112" fill="#fff"/><circle cx="122" cy="60" r="44" fill="none" stroke="#000" stroke-width="15"/></mask><circle cx="78" cy="60" r="46" fill="#E08A1E" mask="url(#bs-gap)"/><circle cx="122" cy="60" r="44" fill="none" stroke="#2B7BD0" stroke-width="7"/></svg>Get models</h1>
<p class="lede fade" style="--i:2">Paste a Hugging Face link. The page lists every GGUF version with its size and whether it fits, then downloads the one you pick.</p>
<section class="card fade" style="--i:3">
 <div class="row"><input type="text" id="url" placeholder="https://huggingface.co/unsloth/Qwen3-Coder-Next-GGUF" autofocus spellcheck="false">
 <button id="checkBtn" onclick="doCheck()">Check</button></div>
 <div class="controls"><span>Download to<span class="seg" id="boxSeg"></span></span>
 <label class="chk"><input type="checkbox" id="pushNas" checked> Copy to the NAS when done</label></div>
 <div id="result"></div>
</section>
<h2 class="fade" style="--i:4">Boxes</h2>
<div class="boxes fade" style="--i:5" id="boxes"></div>
<h2 class="fade" style="--i:6">Downloads</h2>
<section class="card fade" style="--i:7" id="jobs"><div class="empty">Loading</div></section>
<p class="foot">Each box downloads one model at a time over a single connection, so the home network stays usable. Files resume after a dropped
connection and are checked against their SHA-256. Downloads continue if you close this page. Progress also appears in Grafana.</p>
</main><script>
// Node marks (assets/logo/*-small-mono.svg): pollux is the disc split by the ring, castor the ring holding the sliver.
const MARK={"pollux":{"vb":"30 12 96 96","d":"M92.12 16.22A46 46 0 1 0 92.12 103.78A53 53 0 0 1 92.12 16.22ZM110.12 27.08A46 46 0 0 1 110.12 92.92A35 35 0 0 1 110.12 27.08Z"},"castor":{"vb":"70 9 104 104","d":"M71 60a51 51 0 1 0 102 0a51 51 0 1 0 -102 0ZM85 60a37 37 0 1 0 74 0a37 37 0 1 0 -74 0ZM113.12 30.3A46 46 0 0 1 113.12 89.7A31 31 0 0 1 113.12 30.3Z"}};
function mark(n,st,px){const m=MARK[n];return m?`<svg class="mk ${n} ${st}" viewBox="${m.vb}" width="${px}" height="${px}" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="${m.d}"/></svg>`:''}

let BOXES=[],TARGET=null,LAST=null,SEL=null;const $=id=>document.getElementById(id);
const gb=b=>b>=1e12?(b/1e12).toFixed(2)+' TB':b>=1e9?(b/1e9).toFixed(1)+' GB':(b/1e6).toFixed(0)+' MB';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const dur=s=>s==null?'':s>=3600?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':s>=60?Math.round(s/60)+' min':Math.round(s)+' s';
$('hub').href=`${location.protocol}//${location.hostname}/`;
async function api(box,path,body,ms){const o=body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{};
 if(ms)o.signal=AbortSignal.timeout(ms);let r;try{r=await fetch(`/api/box/${box}${path}`,o)}catch(e){throw new Error(e.name==='TimeoutError'?`${box} did not answer in ${ms/1000}s`:e.message)}
 const j=await r.json().catch(()=>({error:r.statusText}));if(!r.ok)throw new Error(j.error||r.statusText);return j}
async function init(){const b=await (await fetch('/api/boxes')).json();BOXES=b.boxes;TARGET=b.self;drawSeg();loop();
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
 <div class="meta">${r.downloads.toLocaleString()} downloads · ${r.likes} likes${r.license?' · '+esc(r.license)+' license':''}${r.gated?' · gated':''} · ${gb(r.free)} free on ${esc(r.box)}</div>`;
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
function stTag(s){return s==='done'?'t-ok':s==='failed'?'t-bad':['cancelled','queued'].includes(s)?'t-off':'t-info'}
// next refresh starts 3s after the last one finished (15s while the tab is hidden), so slow answers never pile up
async function loop(){try{await refresh()}catch(e){}setTimeout(loop,document.hidden?15000:3000)}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
// each box is drawn as soon as it answers, so a slow box never holds back the other one
const STATE={};
async function refresh(){await Promise.all(BOXES.map(async b=>{try{const [inf,jobs]=await Promise.all([api(b,'/api/info',null,6000),api(b,'/api/jobs',null,6000)]);STATE[b]={info:inf,jobs}}
 catch(e){STATE[b]={info:{box:b,error:e.message},jobs:(STATE[b]||{}).jobs||[]}}draw()}))}
function draw(){const infos=Object.values(STATE).map(s=>s.info),all=Object.values(STATE).flatMap(s=>s.jobs);
 $('boxes').innerHTML=infos.sort((a,b)=>a.box.localeCompare(b.box)).map(i=>`<section class="card">${i.error?`<div class="boxcard"><h3>${mark(i.box,'down',24)}${esc(i.box)}</h3><span class="tag t-bad">unreachable</span></div><div class="sub">${esc(i.error)}</div>`:
  `<div class="boxcard"><h3>${mark(i.box,'ready',24)}${esc(i.box)}</h3><span class="meta">${gb(i.free)} free of ${gb(i.size)}</span></div>
  <div class="meter done"><i style="width:${(100*(1-i.free/i.size)).toFixed(1)}%"></i></div>
  <div class="sub" style="margin-top:10px">${i.nas?'NAS connected':'NAS not reachable'} · ${i.token?'Hugging Face token set':'No Hugging Face token'}</div>`}</section>`).join('');
 all.sort((a,b)=>(ACTIVE.includes(b.status)-ACTIVE.includes(a.status))||(b.started||0)-(a.started||0));
 let h=NOTE?`<div class="msg ${NOTE.startsWith('Error')?'err':'ok'}" style="margin:0 0 16px">${esc(NOTE)} <button class="link" onclick="NOTE='';refresh()">Dismiss</button></div>`:'';
 if(!all.length){$('jobs').innerHTML=h+'<div class="empty">Nothing downloaded yet.</div>';return}
 h+='<table><tr><th>Model</th><th style="width:32%">Progress</th><th style="text-align:right">Speed</th><th style="text-align:right">Left</th><th></th></tr>'+all.map(j=>{
  const pct=j.total?Math.min(100,100*j.have/j.total):0,cls=j.status==='done'?'done':j.status==='failed'?'failed':j.status==='queued'?'queued':'';
  const mine=j.by==='fetcher',a=(w,label,cls2,extra='')=>`<button class="${cls2}" style="padding:7px 11px;font-size:12.5px" onclick="act('${esc(j.box)}','${w}','${esc(j.repo)}','${esc(j.pattern)}'${extra})">${label}</button>`;
  return `<tr><td><div class="name">${esc(j.repo)}</div><div class="sub">${esc(j.pattern)} · ${esc(j.box)}${j.source==='nas'?' · from NAS':''}${mine?'':' · pull.sh'}</div></td>
  <td><div class="row" style="gap:8px"><span class="tag ${stTag(j.status)}">${esc(j.status.replace(' (pull.sh)',''))}</span><span class="sub">${gb(j.have)} of ${gb(j.total)} · ${pct.toFixed(1)}%</span></div>
  <div class="meter ${cls}"><i style="width:${pct.toFixed(1)}%"></i></div>${j.note?`<div class="sub" style="margin-top:6px">${esc(j.note)}</div>`:''}</td>
  <td class="num">${j.rate>0?gb(j.rate)+'/s':''}</td><td class="num">${dur(j.eta)}</td><td style="text-align:right;white-space:nowrap">
  ${mine&&ACTIVE.includes(j.status)?a('cancel','Stop','quiet'):''}
  ${mine&&['failed','cancelled'].includes(j.status)?a('download','Resume','',`,'${j.source}',${!!j.push_nas}`):''}
  ${j.status==='done'&&j.served?`<span class="tag t-ok" title="In ${esc(j.box)}'s llama-swap model list">served on ${esc(j.box)}</span>`:''}
  ${j.status==='done'&&!j.served?a('serve','Serve on '+esc(j.box),'quiet'):''}
  ${mine&&['done','failed','cancelled'].includes(j.status)?`<button class="link" title="Remove from this list. The files stay." onclick="act('${esc(j.box)}','forget','${esc(j.repo)}','${esc(j.pattern)}')">Remove</button>`:''}
  </td></tr>`}).join('')+'</table>';$('jobs').innerHTML=h;
 $('updated').textContent='Updated '+new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})}
init();
</script></body></html>"""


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
