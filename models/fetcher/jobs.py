"""The downloads and copies: one file per model in /models/.downloads (pull.sh writes there too), and how
the page sees each. A job's status is one of QUEUED, ACTIVE or ENDED; one pull.sh started has none."""
import fnmatch
import json
import os
import threading
import time

from .base import BOX, GiB, MODELS, NAS, PARTS, disk, off_thread, write_atomic
from .files import files_matching, have_bytes
from .hf import options_for, repo_files
from .serving import served_text

JOBS = MODELS / ".downloads"
PULL_STALL = 600         # a pull.sh download none of whose files changed for this long has stopped
RUNNING = ("downloading", "checking", "joining", "copying to NAS", "copying from NAS")   # the worker is on it
ENDED = ("done", "failed", "cancelled")

lock = threading.Lock()
wake = threading.Event()   # a job was queued: the worker needn't wait for its next look
cancelled = set()          # running job ids asked to stop
speed = {}                 # job id -> [(time, bytes)] over the last minute, for speed
COPIED = {}                # job id -> bytes copied so far, counted by the copy so the page never has to ask the NAS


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


def read_job(repo):
    """A model's job, or None."""
    try:
        return json.loads(job_file(repo).read_text())
    except FileNotFoundError:
        return None


def save_job(j):
    write_atomic(job_file(j["repo"]), j)


def mark(j, status, note=""):
    """Set a job's status, and the note the page shows beside it, and save it."""
    j["status"], j["note"] = status, note
    save_job(j)


def job_files(j, base=None):
    """(bytes on disk for a job, partial files included, by the same rule as ops/bstar-exporter.py; when
    the newest of those files was last written, 0 with none)."""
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
            whole = root / PARTS.sub(".gguf", j["files"][0]) if j.get("files") else None
            if whole and whole.exists():
                st = whole.stat()
                have, newest = max(have, st.st_size), max(newest, st.st_mtime)
    return have, newest


def job_view(j):
    """A job as the page shows it: bytes here, speed, time left, and what became of it."""
    jid = job_id(j["repo"], j["pattern"])
    newest = 0.0
    if str(j.get("status", "")).startswith("copying") and jid in COPIED:
        have = COPIED[jid]               # counted by the copy itself: no file checks on the NAS
    elif j.get("status") == "copying to NAS":
        have = off_thread(("progress", j["repo"], j["pattern"]), lambda: job_files(j, NAS)[0], 0)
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
    now = time.time()
    samples = [x for x in speed.get(jid, []) if now - x[0] <= 60 and x[1] <= have] + [(now, have)]
    speed[jid] = samples
    span = samples[-1][0] - samples[0][0]
    rate = (samples[-1][1] - samples[0][1]) / span if span >= 5 else 0.0
    served = status == "done" and f"/models/{j['repo']}/" in served_text()
    return {**j, "box": BOX, "have": have, "rate": rate, "status": status, "note": note, "served": served,
            "eta": (total - have) / rate if rate > 0 and total > have else None}


def start_job(body):
    """Queue a version: from Hugging Face (source hf), from the NAS to this box (nas), or from this box to
    the NAS (box)."""
    repo, pattern = body["repo"], body["pattern"]
    source = body.get("source", "hf")
    if source not in ("hf", "nas", "box"):
        raise ValueError(f"No source called {source}.")
    if source == "hf":
        opt = next((o for o in options_for(repo_files(repo)) if o["pattern"] == pattern), None)
        if not opt:
            raise ValueError("That version is no longer in the repo; check the link again.")
    else:
        base = NAS if source == "nas" else MODELS
        files = sorted(files_matching(base, repo, pattern))
        if not files:
            raise ValueError(f"No files for {repo} ({pattern}) on {'the NAS' if source == 'nas' else BOX}.")
        opt = {"files": files, "bytes": sum((base / repo / f).stat().st_size for f in files), "parts": False}
    if source != "box" and opt["bytes"] - have_bytes(MODELS, repo, pattern) > disk()[0]:
        raise ValueError(f"Not enough space on {BOX}: needs {opt['bytes'] / GiB:.0f} GiB.")
    j = {"repo": repo, "pattern": pattern, "total": opt["bytes"], "files": opt["files"], "parts": opt["parts"],
         "source": source, "push_nas": bool(body.get("push_nas")) or source == "box", "status": "queued", "note": "",
         "started": int(time.time()), "by": "fetcher"}
    with lock:
        prev = read_job(repo)
        if prev and prev.get("status") in ("queued", *RUNNING) and prev.get("pattern") != pattern:
            raise ValueError("Another version of this model is still downloading on this box; wait for it.")
        save_job(j)
    wake.set()
    return j


def cancel_job(body):
    """Stop a version: a queued one at once, a running one at its next piece. Asking to stop one that
    isn't running leaves nothing behind that would stop its next download."""
    with lock:
        j = read_job(body["repo"])
        if j and j.get("pattern") == body["pattern"]:
            if j.get("status") == "queued":
                mark(j, "cancelled")
            elif j.get("status") in RUNNING:
                cancelled.add(job_id(body["repo"], body["pattern"]))
    return {"ok": True}


def forget_job(body):
    """Take an ended job off the page (its files stay)."""
    with lock:
        j = read_job(body["repo"])
        if j and j.get("status") in ENDED:
            job_file(body["repo"]).unlink()
    return {"ok": True}


def requeue():
    """After a restart, the fetcher's own unfinished jobs go back in the queue (pull.sh's stay its own)."""
    JOBS.mkdir(parents=True, exist_ok=True)
    for j in load_jobs():
        if j.get("by") == "fetcher" and j.get("status") not in (*ENDED, "queued"):
            j["status"] = "queued"
            save_job(j)
