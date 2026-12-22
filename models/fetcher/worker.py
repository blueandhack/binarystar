"""The one download or copy running on this box: files from Hugging Face, copies to and from the NAS,
joining parts. One job at a time, oldest first, so two downloads never fight over the Wi-Fi."""
import hashlib
import os
import shutil
import time
import urllib.parse

from .base import HF, MODELS, NAS, PARTS, nas_ok
from .files import files_matching
from .hf import hf_request, opener, repo_files
from .jobs import COPIED, cancelled, job_id, load_jobs, lock, mark, save_job, wake


class Cancelled(Exception):
    pass


def stop_if_asked(jid):
    if jid in cancelled:
        raise Cancelled()


def fetch_file(j, f):
    """One file from Hugging Face into <file>.part with Range resumes, then SHA-256, then rename."""
    jid = job_id(j["repo"], j["pattern"])
    dest = MODELS / j["repo"] / f["path"]
    if dest.exists() and dest.stat().st_size == f["size"]:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    url = f"{HF}/{j['repo']}/resolve/main/{urllib.parse.quote(f['path'])}"
    size = lambda: part.stat().st_size if part.exists() else 0
    for attempt in range(1, 61):
        have = size()
        if have >= f["size"]:
            break
        try:
            req = hf_request(url, {"Range": f"bytes={have}-"} if have else {})
            with opener.open(req, timeout=60) as r:
                with open(part, "ab" if have and r.status == 206 else "wb") as out:
                    while True:
                        stop_if_asked(jid)
                        chunk = r.read(4 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
        except Cancelled:
            raise
        except Exception as e:
            mark(j, j["status"], f"connection dropped ({type(e).__name__}); retry {attempt} resumes where it stopped")
            for _ in range(min(60, 5 * attempt)):
                stop_if_asked(jid)
                time.sleep(1)
    if size() != f["size"]:
        raise RuntimeError(f"{f['path']}: got {size()} of {f['size']} bytes after 60 tries")
    sha = (f.get("lfs") or {}).get("oid")
    if sha:
        mark(j, "checking", f"checking SHA-256 of {os.path.basename(f['path'])}")
        h = hashlib.sha256()
        with open(part, "rb") as fh:
            while chunk := fh.read(16 << 20):
                stop_if_asked(jid)
                h.update(chunk)
        if h.hexdigest() != sha:
            part.unlink()
            raise RuntimeError(f"{f['path']}: checksum mismatch, deleted; start it again")
    os.replace(part, dest)
    mark(j, "downloading")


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
            stop_if_asked(jid)
            d.write(chunk)
            COPIED[jid] += len(chunk)
            n += 1
            if n % 32 == 0:      # flush every 512MB: unflushed NFS data makes every reader wait
                d.flush()
                os.fsync(d.fileno())
    os.replace(part, dest)


def copy_all(j, src, dest, pattern):
    """Copy a version's files from one drive (MODELS or NAS) to the other."""
    jid, done = job_id(j["repo"], j["pattern"]), 0
    for rel in sorted(files_matching(src, j["repo"], pattern)):
        copy_file(src / j["repo"] / rel, dest / j["repo"] / rel, jid, done)
        done += (MODELS / j["repo"] / rel).stat().st_size       # this box's copy: no size checks on the NAS


def join_parts(j):
    """mradermacher-style file.gguf.part1of3 ... into one file.gguf."""
    root = MODELS / j["repo"]
    parts = sorted(j["files"], key=lambda p: int(PARTS.search(p).group(1)))
    target = root / PARTS.sub(".gguf", parts[0])
    mark(j, "joining", f"joining {len(parts)} parts into {target.name}")
    tmp = target.with_name(target.name + ".joining")
    with open(tmp, "wb") as out:
        for p in parts:
            with open(root / p, "rb") as fh:
                shutil.copyfileobj(fh, out, 16 << 20)
    os.replace(tmp, target)
    for p in parts:
        (root / p).unlink()


def run(j):
    """One job, start to end: its status says how it ended."""
    jid = job_id(j["repo"], j["pattern"])
    try:
        if j["source"] == "box":
            if not nas_ok():
                raise RuntimeError("The NAS is not reachable.")
        elif j["source"] == "nas":
            mark(j, "copying from NAS")
            copy_all(j, NAS, MODELS, j["pattern"])
        else:
            mark(j, "downloading")
            tree = {f["path"]: f for f in repo_files(j["repo"])}
            for p in j["files"]:
                fetch_file(j, tree[p])
            if j.get("parts"):
                join_parts(j)
        if (j.get("push_nas") or j["source"] == "box") and j["source"] != "nas" and nas_ok():
            mark(j, "copying to NAS")
            copy_all(j, MODELS, NAS, PARTS.sub(".gguf", j["files"][0]) if j.get("parts") else j["pattern"])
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
    while True:
        with lock:
            queued = sorted((j for j in load_jobs() if j.get("status") == "queued"), key=lambda j: j.get("started", 0))
        if queued:
            run(queued[0])
        else:
            wake.wait(10)
            wake.clear()
