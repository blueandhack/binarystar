#!/usr/bin/env python3
"""Tests for the model fetcher (the Models page): reading Hugging Face links, downloading a version and
copying it to and from the NAS, the jobs the page shows, adding a model to llama-swap's config, the
library and its model cards, and the web server's checks.

Offline and harmless on a box: a fake Hugging Face and a fake fetcher for the other box stand in for
the network (every other URL is refused), and the models folder, the NAS and the llama-swap config
are scratch folders.
Run from models/:  python3 -m unittest test_fetcher
"""
import contextlib
import gzip
import hashlib
import http.client
import http.server
import importlib
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import patch

HERE = pathlib.Path(__file__).resolve().parent
SCRATCH = pathlib.Path(tempfile.mkdtemp())
MODELS, NAS, CONFIG = SCRATCH / "models", SCRATCH / "nas", SCRATCH / "config.yaml"


class FakePeer(http.server.ThreadingHTTPServer):
    """The other box's fetcher: answers every request with what it was asked."""

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.dumps({"method": self.command, "path": self.path,
                               "body": self.rfile.read(n).decode() if n else ""}).encode()
            self.send_response(418 if "teapot" in self.path else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = answer


PEER = FakePeer(("127.0.0.1", 0), FakePeer.H)
threading.Thread(target=PEER.serve_forever, daemon=True).start()

os.environ.update(BOX="pollux", PEERS=f"castor=http://127.0.0.1:{PEER.server_port}", MODELS=str(MODELS), NAS=str(NAS),
                  HF_TOKEN_FILE=str(SCRATCH / "token"), LLM_CONFIG_FILE=str(CONFIG), PORT="0")
sys.path.insert(0, str(HERE))
_urlopen = urllib.request.urlopen


def _only_the_fakes(url, *a, **kw):
    full = url.full_url if isinstance(url, urllib.request.Request) else url
    if urllib.parse.urlsplit(full).netloc != f"127.0.0.1:{PEER.server_port}":
        raise urllib.error.URLError(f"not from a test: {full}")
    return _urlopen(url, *a, **kw)


urllib.request.urlopen = _only_the_fakes
fetcher = importlib.import_module("fetcher")
for _m in sorted(HERE.glob("fetcher/*.py")):                  # each module of the package, but not its __main__
    if _m.stem not in ("__init__", "__main__"):
        importlib.import_module(f"fetcher.{_m.stem}")


def modules():
    return [m for n, m in sys.modules.items() if m and (n == "fetcher" or n.startswith("fetcher."))]


def find(name):
    """A function or value of the fetcher's, wherever it lives."""
    for m in modules():
        v = vars(m).get(name)
        if v is not None and not isinstance(v, types.ModuleType):
            return v
    raise AttributeError(name)


def patched(test, **values):
    """Set each name in every fetcher module that has it, for one test."""
    for m in modules():
        for k, v in values.items():
            if k in vars(m):
                p = patch.object(m, k, v)
                p.start()
                test.addCleanup(p.stop)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Answer:
    """One reply from the fake Hugging Face: its bytes, read in pieces; `drop` bytes in, the connection drops."""

    def __init__(self, data, status=200, drop=None):
        self.data, self.status, self.drop, self.pos = data, status, drop, 0

    def read(self, n=-1):
        if self.drop is not None and self.pos >= self.drop:
            raise ConnectionResetError("dropped")
        end = len(self.data) if n is None or n < 0 else self.pos + n
        if self.drop is not None:
            end = min(end, self.drop)
        out, self.pos = self.data[self.pos:end], end
        return out

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeHF:
    """Hugging Face with a few repos: each has its facts (info), its files and a README."""

    def __init__(self):
        self.repos = {}        # repo -> {"info": {}, "files": {path: bytes}, "readme": str, "page": str}
        self.asked = []        # (url, Range header, Authorization header)
        self.drops = {}        # path -> bytes after which the next download of it drops, once
        self.errors = {}       # repo -> HTTP code for its API calls

    def add(self, repo, files, info=None, readme="", page=""):
        self.repos[repo] = {"info": info or {"downloads": 5, "likes": 2}, "files": files, "readme": readme, "page": page}

    def __call__(self, req, timeout=None):
        url = req.full_url if isinstance(req, urllib.request.Request) else req
        rng = req.get_header("Range") if isinstance(req, urllib.request.Request) else None
        self.asked.append((url, rng, req.get_header("Authorization") if isinstance(req, urllib.request.Request) else None))
        u = urllib.parse.urlsplit(url)
        if u.netloc != "huggingface.co":
            raise urllib.error.URLError(f"not from a test: {url}")
        path = urllib.parse.unquote(u.path)
        parts = path.strip("/").split("/")
        if parts[:2] == ["api", "models"]:
            repo = "/".join(parts[2:4])
            if repo in self.errors:
                raise urllib.error.HTTPError(url, self.errors[repo], "no", {}, io.BytesIO(b"{}"))
            if repo not in self.repos:
                raise urllib.error.HTTPError(url, 404, "not found", {}, io.BytesIO(b"{}"))
            r = self.repos[repo]
            if parts[4:6] == ["tree", "main"]:
                tree = [{"type": "file", "path": p, "size": len(b), "lfs": {"oid": sha(b)}} for p, b in r["files"].items()]
                tree.append({"type": "directory", "path": "sub"})
                return Answer(json.dumps(tree).encode())
            return Answer(json.dumps(r["info"]).encode())
        repo = "/".join(parts[:2])
        if repo not in self.repos:
            raise urllib.error.HTTPError(url, 404, "not found", {}, io.BytesIO(b"{}"))
        r = self.repos[repo]
        if parts[2:4] == ["resolve", "main"]:
            data = r["files"]["/".join(parts[4:])]
            start = int(rng.split("=")[1].rstrip("-")) if rng else 0
            drop = self.drops.pop("/".join(parts[4:]), None)
            return Answer(data[start:], 206 if rng else 200, None if drop is None else max(0, drop - start))
        if parts[2:5] == ["raw", "main", "README.md"]:
            return Answer(r["readme"].encode())
        return Answer(r["page"].encode())


class FetcherTest(unittest.TestCase):
    def setUp(self):
        for d in (MODELS, NAS):
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True)
        CONFIG.unlink(missing_ok=True)
        (SCRATCH / "token").write_text("hf_test\n")
        for name in ("cancelled", "COPIED", "speed", "NAS_CALLS"):
            find(name).clear()
        find("NAS_SCAN").update(t=0, v=None)
        self.hf = FakeHF()
        p = patch.object(find("opener"), "open", self.hf)
        p.start()
        self.addCleanup(p.stop)

    def job(self, repo, pattern, **body):
        j = find("start_job")({"repo": repo, "pattern": pattern, **body})
        find("run")(j)
        return json.loads(find("job_file")(repo).read_text())


GGUF = b"GGUF" + bytes(range(256)) * 3


class Links(unittest.TestCase):
    def test_every_shape(self):
        parse = find("parse_link")
        for text, want in [
            ("https://huggingface.co/unsloth/Qwen3-GGUF", ("unsloth/Qwen3-GGUF", "")),
            ("hf.co/unsloth/Qwen3-GGUF/", ("unsloth/Qwen3-GGUF", "")),
            ("www.huggingface.co/unsloth/Qwen3-GGUF?x=1#y", ("unsloth/Qwen3-GGUF", "")),
            ("https://huggingface.co/unsloth/Qwen3-GGUF/tree/main/Q4_K_M", ("unsloth/Qwen3-GGUF", "Q4_K_M")),
            ("https://huggingface.co/unsloth/Qwen3-GGUF/blob/main/a/b.gguf", ("unsloth/Qwen3-GGUF", "a/b.gguf")),
            ("  unsloth/Qwen3-GGUF  ", ("unsloth/Qwen3-GGUF", "")),
        ]:
            self.assertEqual(parse(text), want, text)
        for bad in ("", "unsloth", "https://example.com/", "a b/c", "../x/y" + "/.."):
            with self.assertRaises(ValueError, msg=bad):
                parse(bad if bad != "../x/y/.." else "a/b c")


class Versions(unittest.TestCase):
    def test_grouping(self):
        G = find("GiB")
        files = [{"path": "m-Q4_K_M.gguf", "size": 10 * G},
                 {"path": "m-Q8_0-00001-of-00002.gguf", "size": 60 * G}, {"path": "m-Q8_0-00002-of-00002.gguf", "size": 40 * G},
                 {"path": "BF16/m-BF16-00001-of-00003.gguf", "size": 70 * G},
                 {"path": "BF16/m-BF16-00002-of-00003.gguf", "size": 70 * G},
                 {"path": "BF16/m-BF16-00003-of-00003.gguf", "size": 61 * G},
                 {"path": "m-Q6_K.gguf.part1of2", "size": 50 * G}, {"path": "m-Q6_K.gguf.part2of2", "size": 60 * G},
                 {"path": "mmproj-F16.gguf", "size": 1 * G}, {"path": "README.md", "size": 1}]
        opts = {o["label"]: o for o in find("options_for")(files)}
        self.assertEqual(set(opts), {"m-Q4_K_M.gguf", "m-Q8_0", "BF16", "m-Q6_K.gguf", "mmproj-F16.gguf"})
        self.assertEqual(opts["m-Q8_0"]["pattern"], "m-Q8_0-*-of-*.gguf")
        self.assertEqual(opts["BF16"]["pattern"], "BF16/*")
        self.assertEqual(opts["m-Q6_K.gguf"]["pattern"], "m-Q6_K.gguf.part*")
        self.assertTrue(opts["m-Q6_K.gguf"]["parts"])
        fits = {k: (o["fits"], o["tight"]) for k, o in opts.items()}
        self.assertEqual(fits, {"m-Q4_K_M.gguf": ("one box", False), "m-Q8_0": ("one box", True),
                                "m-Q6_K.gguf": ("cluster mode", False), "BF16": ("too big", False),
                                "mmproj-F16.gguf": ("vision add-on", False)})
        order = [o["label"] for o in find("options_for")(files)]
        self.assertEqual(order[-1], "mmproj-F16.gguf")                  # the vision add-on last, the rest by size
        self.assertEqual(order[0], "m-Q4_K_M.gguf")


class Check(FetcherTest):
    def test_a_repo(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF, "m-Q8.gguf": GGUF * 2, "README.md": b"hi"},
                    info={"downloads": 0, "likes": 3, "gated": "auto", "cardData": {"license": "apache-2.0"}},
                    page="<p>Downloads are not tracked for this model.</p>")
        (MODELS / "org/M-GGUF").mkdir(parents=True)
        (MODELS / "org/M-GGUF/m-Q4.gguf").write_bytes(GGUF)
        (NAS / "org/M-GGUF").mkdir(parents=True)
        (NAS / "org/M-GGUF/m-Q8.gguf").write_bytes(GGUF * 2)
        c = find("check")("https://huggingface.co/org/M-GGUF/blob/main/m-Q8.gguf")
        o = {x["label"]: x for x in c["options"]}
        self.assertEqual((o["m-Q4.gguf"]["here"], o["m-Q4.gguf"]["on_nas"]), (True, False))
        self.assertEqual((o["m-Q8.gguf"]["here"], o["m-Q8.gguf"]["on_nas"]), (False, True))
        self.assertEqual((o["m-Q4.gguf"]["selected"], o["m-Q8.gguf"]["selected"]), (False, True))
        self.assertEqual((c["repo"], c["box"], c["gated"], c["license"], c["downloads"], c["likes"]),
                         ("org/M-GGUF", "pollux", True, "apache-2.0", None, 3))
        self.assertFalse(c["safetensors_only"])
        self.assertGreater(c["free"], 0)

    def test_safetensors_only(self):
        self.hf.add("org/M", {"model.safetensors": b"x"})
        c = find("check")("org/M")
        self.assertEqual((c["options"], c["safetensors_only"]), ([], True))
        self.assertIn("search=M%20gguf", c["search"])

    def test_gated_and_missing(self):
        self.hf.add("org/Gated", {})
        self.hf.errors["org/Gated"] = 403
        with self.assertRaisesRegex(ValueError, "gated or private"):
            find("check")("org/Gated")
        with self.assertRaisesRegex(ValueError, "No model called org/Nope"):
            find("check")("org/Nope")

    def test_the_token_stays_with_hugging_face(self):
        h = find("_NoAuthOnRedirect")()
        for to, kept in (("https://cdn-lfs.hf.co/x", False), ("https://huggingface.co/x", True)):
            req = urllib.request.Request("https://huggingface.co/a/b/resolve/main/f", headers={"Authorization": "Bearer t"})
            new = h.redirect_request(req, None, 302, "Found", {}, to)
            self.assertEqual(new.has_header("Authorization") or "Authorization" in new.unredirected_hdrs, kept, to)


class Download(FetcherTest):
    def test_one_file(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        j = self.job("org/M-GGUF", "m-Q4.gguf")
        self.assertEqual((j["status"], j["note"], j["total"]), ("done", "", len(GGUF)))
        self.assertEqual((MODELS / "org/M-GGUF/m-Q4.gguf").read_bytes(), GGUF)
        self.assertEqual(sorted(p.name for p in (MODELS / "org/M-GGUF").iterdir()), ["m-Q4.gguf"])
        self.assertTrue(all(a == "Bearer hf_test" for u, r, a in self.hf.asked))

    def test_a_drop_resumes_where_it_stopped(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        self.hf.drops["m-Q4.gguf"] = 100
        with patch.object(time, "sleep", lambda s: None):
            j = self.job("org/M-GGUF", "m-Q4.gguf")
        self.assertEqual(j["status"], "done")
        self.assertEqual((MODELS / "org/M-GGUF/m-Q4.gguf").read_bytes(), GGUF)
        self.assertIn("bytes=100-", [r for u, r, a in self.hf.asked])

    def test_a_partial_file_is_resumed(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        (MODELS / "org/M-GGUF").mkdir(parents=True)
        (MODELS / "org/M-GGUF/m-Q4.gguf.part").write_bytes(GGUF[:300])
        self.assertEqual(self.job("org/M-GGUF", "m-Q4.gguf")["status"], "done")
        self.assertEqual((MODELS / "org/M-GGUF/m-Q4.gguf").read_bytes(), GGUF)
        self.assertIn("bytes=300-", [r for u, r, a in self.hf.asked])

    def test_a_bad_checksum_is_deleted(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        (MODELS / "org/M-GGUF").mkdir(parents=True)
        (MODELS / "org/M-GGUF/m-Q4.gguf.part").write_bytes(b"X" * 300)       # a wrong start, resumed
        j = self.job("org/M-GGUF", "m-Q4.gguf")
        self.assertEqual(j["status"], "failed")
        self.assertIn("checksum mismatch", j["note"])
        self.assertEqual(list((MODELS / "org/M-GGUF").iterdir()), [])

    def test_split_files(self):
        self.hf.add("org/M-GGUF", {"Q8/m-00001-of-00002.gguf": GGUF, "Q8/m-00002-of-00002.gguf": GGUF[::-1], "x.gguf": b"x"})
        j = self.job("org/M-GGUF", "Q8/*")
        self.assertEqual((j["status"], j["files"]), ("done", ["Q8/m-00001-of-00002.gguf", "Q8/m-00002-of-00002.gguf"]))
        self.assertFalse((MODELS / "org/M-GGUF/x.gguf").exists())

    def test_parts_are_joined(self):
        self.hf.add("org/M-GGUF", {"m.Q6_K.gguf.part1of2": GGUF[:500], "m.Q6_K.gguf.part2of2": GGUF[500:]})
        j = self.job("org/M-GGUF", "m.Q6_K.gguf.part*", push_nas=True)
        self.assertEqual(j["status"], "done")
        self.assertEqual(sorted(p.name for p in (MODELS / "org/M-GGUF").iterdir()), ["m.Q6_K.gguf"])
        self.assertEqual((MODELS / "org/M-GGUF/m.Q6_K.gguf").read_bytes(), GGUF)
        self.assertEqual((NAS / "org/M-GGUF/m.Q6_K.gguf").read_bytes(), GGUF)     # the joined file goes to the NAS

    def test_copied_to_the_nas(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        self.assertEqual(self.job("org/M-GGUF", "m-Q4.gguf", push_nas=True)["status"], "done")
        self.assertEqual((NAS / "org/M-GGUF/m-Q4.gguf").read_bytes(), GGUF)
        self.assertEqual(find("COPIED"), {})


class Copies(FetcherTest):
    def test_from_the_nas(self):
        (NAS / "org/M/Q8").mkdir(parents=True)
        (NAS / "org/M/Q8/a.gguf").write_bytes(GGUF)
        (NAS / "org/M/Q8/b.gguf").write_bytes(GGUF[:10])
        (MODELS / "org/M/Q8").mkdir(parents=True)
        (MODELS / "org/M/Q8/a.gguf.part").write_bytes(GGUF[:50])                    # resumed
        j = self.job("org/M", "Q8/*", source="nas")
        self.assertEqual((j["status"], j["total"], j["push_nas"]), ("done", len(GGUF) + 10, False))
        self.assertEqual((MODELS / "org/M/Q8/a.gguf").read_bytes(), GGUF)
        self.assertEqual((MODELS / "org/M/Q8/b.gguf").read_bytes(), GGUF[:10])
        self.assertEqual(self.hf.asked, [])

    def test_to_the_nas(self):
        (MODELS / "local/M").mkdir(parents=True)
        (MODELS / "local/M/m.gguf").write_bytes(GGUF)
        j = self.job("local/M", "*", source="box")
        self.assertEqual((j["status"], j["push_nas"]), ("done", True))
        self.assertEqual((NAS / "local/M/m.gguf").read_bytes(), GGUF)

    def test_without_the_nas(self):
        (MODELS / "local/M").mkdir(parents=True)
        (MODELS / "local/M/m.gguf").write_bytes(GGUF)
        j = find("start_job")({"repo": "local/M", "pattern": "*", "source": "box"})
        shutil.rmtree(NAS)
        find("run")(j)
        self.assertEqual(json.loads(find("job_file")("local/M").read_text())["note"], "The NAS is not reachable.")

    def test_nothing_to_copy(self):
        with self.assertRaisesRegex(ValueError, "No files for org/M"):
            find("start_job")({"repo": "org/M", "pattern": "*", "source": "nas"})


class Jobs(FetcherTest):
    def test_refusals(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF, "m-Q8.gguf": GGUF})
        start = find("start_job")
        with self.assertRaisesRegex(ValueError, "no longer in the repo"):
            start({"repo": "org/M-GGUF", "pattern": "m-Q2.gguf"})
        start({"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})
        with self.assertRaisesRegex(ValueError, "Another version"):
            start({"repo": "org/M-GGUF", "pattern": "m-Q8.gguf"})
        start({"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})          # the same one again is fine
        full = os.statvfs_result((4096, 4096, 100, 0, 0, 0, 0, 0, 0, 255))
        with patch.object(os, "statvfs", lambda p: full):
            with self.assertRaisesRegex(ValueError, "Not enough space on pollux"):
                start({"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})

    def test_cancel_and_forget(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        j = find("start_job")({"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})
        find("cancel_job")(j)
        load = lambda: json.loads(find("job_file")("org/M-GGUF").read_text())
        self.assertEqual(load()["status"], "cancelled")
        self.assertEqual(find("cancelled"), set())
        j = find("start_job")({"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})
        j["status"] = "downloading"
        find("save_job")(j)
        find("cancel_job")(j)                       # while it runs: the run stops at its next piece
        find("run")(j)
        self.assertEqual((load()["status"], load()["note"]), ("cancelled", "stopped; Download again resumes it"))
        self.assertEqual(find("cancelled"), set())
        find("forget_job")(j)
        self.assertFalse(find("job_file")("org/M-GGUF").exists())

    def test_a_late_cancel_stops_nothing(self):
        """Cancel pressed as a download ended (or on one that wasn't running) mustn't stop the next one."""
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        self.assertEqual(self.job("org/M-GGUF", "m-Q4.gguf")["status"], "done")
        find("cancel_job")({"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})
        (MODELS / "org/M-GGUF/m-Q4.gguf").unlink()
        self.assertEqual(self.job("org/M-GGUF", "m-Q4.gguf")["status"], "done")

    def test_a_restart_queues_what_was_running(self):
        save = find("save_job")
        for repo, job in {"o/a": {"status": "downloading", "by": "fetcher"}, "o/b": {"status": "copying to NAS", "by": "fetcher"},
                          "o/c": {"status": "done", "by": "fetcher"}, "o/d": {"status": "failed", "by": "fetcher"},
                          "o/e": {"total": 5}}.items():                    # o/e: pull.sh's, without a status
            save({"repo": repo, "pattern": "*", **job})
        find("requeue")()
        self.assertEqual({j["repo"]: j.get("status") for j in find("load_jobs")()},
                         {"o/a": "queued", "o/b": "queued", "o/c": "done", "o/d": "failed", "o/e": None})

    def test_forget_keeps_a_running_job(self):
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        j = find("start_job")({"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})
        find("forget_job")(j)
        self.assertTrue(find("job_file")("org/M-GGUF").exists())


class JobView(FetcherTest):
    def pull(self, size, age, total=len(GGUF), **job):
        """A download pull.sh started: no status of its own; `size` bytes written `age` seconds ago."""
        j = {"repo": "org/P", "pattern": "p.gguf", "total": total, "started": int(time.time()) - 3600, "files": ["p.gguf"], **job}
        f = MODELS / "org/P/p.gguf"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(GGUF[:size])
        os.utime(f, (time.time() - age, time.time() - age))
        return find("job_view")(j)

    def test_pull_sh(self):
        self.assertEqual(self.pull(len(GGUF), 9999)["status"], "done")
        self.assertEqual(self.pull(100, 5)["status"], "downloading (pull.sh)")
        v = self.pull(100, 9999)
        self.assertEqual(v["status"], "failed")
        self.assertIn("pull.sh stopped", v["note"])

    def test_deleted_after_it_finished(self):
        v = self.pull(0, 5, status="done", push_nas=True)
        self.assertEqual(v["status"], "deleted")
        self.assertIn("Copy to pollux in the Library", v["note"])
        self.assertIn("Download it again", self.pull(0, 5, status="done")["note"])

    def test_counts_partial_files(self):
        f = MODELS / "org/P/.cache/huggingface/download/sub/x.gguf.incomplete"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"z" * 40)
        (MODELS / "org/P/sub").mkdir()
        (MODELS / "org/P/sub/y.gguf.part").write_bytes(b"z" * 2)
        (MODELS / "org/P/other.gguf").write_bytes(b"z" * 1000)
        v = find("job_view")({"repo": "org/P", "pattern": "sub/*", "total": 100, "status": "downloading"})
        self.assertEqual(v["have"], 42)

    def test_served(self):
        CONFIG.write_text("models:\n  p:\n    cmd: |\n      -m /models/org/P/p.gguf\n  # /models/org/Q/q.gguf\n")
        self.assertTrue(self.pull(len(GGUF), 5, status="done")["served"])
        v = find("job_view")({"repo": "org/Q", "pattern": "q.gguf", "total": 0, "status": "done"})
        self.assertFalse(v["served"])

    def test_speed(self):
        j = {"repo": "org/P", "pattern": "p.gguf", "total": 10_000, "status": "downloading"}
        jid = find("job_id")("org/P", "p.gguf")
        (MODELS / "org/P").mkdir(parents=True)
        (MODELS / "org/P/p.gguf.part").write_bytes(b"z" * 4000)
        find("speed")[jid] = [(time.time() - 10, 2000)]
        v = find("job_view")(j)
        self.assertAlmostEqual(v["rate"], 200, delta=5)
        self.assertAlmostEqual(v["eta"], 30, delta=1)


class Serve(FetcherTest):
    def setUp(self):
        super().setUp()
        (MODELS / "org/M-GGUF").mkdir(parents=True)
        (MODELS / "org/M-GGUF/M-Q4_K_M-00001-of-00002.gguf").write_bytes(GGUF)
        (MODELS / "org/M-GGUF/M-Q4_K_M-00002-of-00002.gguf").write_bytes(GGUF)

    def test_added_once(self):
        CONFIG.write_text("routing:\n  use: capacity\n  pools:\n    gpu: 100\nmodels:\n  other:\n    cmd: x\n")
        r = find("serve_it")({"repo": "org/M-GGUF", "pattern": "M-Q4_K_M-*-of-*.gguf"})
        self.assertEqual(r, {"id": "m-q4-k-m", "already": False})
        text = CONFIG.read_text()
        self.assertIn("models:\n  m-q4-k-m:\n    name: \"M-GGUF (M-Q4_K_M-00001-of-00002.gguf)\"", text)
        self.assertIn("capacities: {gpu: 100}", text)
        self.assertIn("-m /models/org/M-GGUF/M-Q4_K_M-00001-of-00002.gguf\n      -c 65536\n", text)
        self.assertIn("  other:\n", text)
        self.assertEqual(find("serve_it")({"repo": "org/M-GGUF", "pattern": "M-Q4_K_M-*-of-*.gguf"})["already"], True)
        self.assertEqual(CONFIG.read_text(), text)

    def test_refusals(self):
        serve = find("serve_it")
        with self.assertRaisesRegex(ValueError, "not mounted"):
            serve({"repo": "org/M-GGUF", "pattern": "*"})
        CONFIG.write_text("nothing here\n")
        with self.assertRaisesRegex(ValueError, "Download it first"):
            serve({"repo": "org/M-GGUF", "pattern": "Q8/*"})
        with self.assertRaisesRegex(ValueError, "'models:'"):
            serve({"repo": "org/M-GGUF", "pattern": "M-Q4_K_M-*-of-*.gguf"})
        CONFIG.write_text("models:\n")
        with patch.object(sys.modules[find("serve_it").__module__], "have_bytes", lambda *a: 150 * find("GiB")):
            with self.assertRaisesRegex(ValueError, "too big for one box"):
                serve({"repo": "org/M-GGUF", "pattern": "M-Q4_K_M-*-of-*.gguf"})
        self.assertEqual(CONFIG.read_text(), "models:\n")

    def test_joined_parts(self):
        (MODELS / "org/M-GGUF/m.Q6_K.gguf").write_bytes(GGUF)
        CONFIG.write_text("models:\n")
        self.assertEqual(find("serve_it")({"repo": "org/M-GGUF", "pattern": "m.Q6_K.gguf.part*"})["id"], "m.q6-k")


class Library(FetcherTest):
    def test_folders(self):
        (MODELS / "org/G").mkdir(parents=True)
        (MODELS / "org/G/g-Q4.gguf").write_bytes(GGUF)
        (MODELS / "org/G/g-Q8.gguf.part").write_bytes(GGUF)                 # unfinished: not a version
        (MODELS / "loom/L").mkdir(parents=True)
        (MODELS / "loom/L/model.json").write_text("{}")
        (MODELS / "loom/L/w.bin").write_bytes(b"x" * 10)
        (MODELS / "org/H").mkdir(parents=True)
        (MODELS / "org/H/w.hgn").write_bytes(b"x" * 7)
        (MODELS / ".downloads").mkdir()
        (NAS / "org/N").mkdir(parents=True)
        (NAS / "org/N/n.gguf").write_bytes(GGUF)
        CONFIG.write_text("models:\n  g:\n    cmd: -m /models/org/G/g-Q4.gguf\n")
        lib = find("library")(True)
        local = {m["repo"]: m for m in lib["local"]}
        self.assertEqual(sorted(local), ["loom/L", "org/G", "org/H"])
        self.assertEqual([v["label"] for v in local["org/G"]["versions"]], ["g-Q4.gguf"])
        self.assertEqual(local["loom/L"]["versions"][0], {"label": "Loom package", "pattern": "*", "bytes": 12, "files": 2,
                                                         "loom": True, "package": True})
        self.assertEqual(local["org/H"]["versions"][0]["label"], "Halogen package")
        self.assertEqual([m["served"] for m in lib["local"]], [False, True, False])
        self.assertEqual((lib["box"], lib["nas_ok"], [m["repo"] for m in lib["nas"]]), ("pollux", True, ["org/N"]))
        self.assertIsNone(find("library")(False)["nas"])


class Cards(FetcherTest):
    def test_from_hugging_face_then_kept(self):
        self.hf.add("org/M", {}, info={"downloads": 9, "likes": 1, "pipeline_tag": "text-generation",
                                       "cardData": {"license": "mit", "base_model": "org/Base"},
                                       "gguf": {"architecture": "qwen", "total": 30e9, "context_length": 262144},
                                       "tags": ["gguf", "license:mit"]},
                    readme="---\nlicense: mit\n---\n# M\nA model.")
        c = find("card")("org/M")
        self.assertEqual((c["readme"], c["base_model"], c["context"], c["tags"], c["license"]),
                         ("# M\nA model.", ["org/Base"], 262144, ["gguf"], "mit"))
        n = len(self.hf.asked)
        self.assertEqual(find("card")("org/M")["readme"], "# M\nA model.")
        self.assertEqual(len(self.hf.asked), n)                  # kept for a week
        f = find("CARDS") / "org__M.json"
        old = json.loads(f.read_text())
        old["fetched"] -= 8 * 86400
        f.write_text(json.dumps(old))
        find("card")("org/M")
        self.assertGreater(len(self.hf.asked), n)

    def test_built_here_and_loom(self):
        pub = SCRATCH / "published.json"
        pub.write_text(json.dumps({"local/Mine": "org/M"}))
        patched(self, PUBLISHED_FILE=pub)
        self.hf.add("org/M", {}, readme="hello")
        c = find("card")("local/Mine")
        self.assertEqual((c["hf_repo"], c["local"], c["readme"]), ("org/M", True, "hello"))
        self.assertEqual(find("card")("local/Other")["hf_repo"], None)
        (NAS / "loom/L").mkdir(parents=True)
        (NAS / "loom/L/model.json").write_text(json.dumps({
            "model": {"name": "L", "id": "l1"}, "origins": {"document": {"url": "https://huggingface.co/org/M/blob/main/x"},
                                                          "checkpoint": {"repository": "org/Base"}},
            "presets": {"fast": {"execution": {"context_capacity": 8192, "max_tokens": 512, "draft_depth": 3}}}}))
        c = find("card")("loom/L")
        self.assertEqual((c["hf_repo"], c["loom"]["base"], c["loom"]["context"], c["loom"]["presets"]),
                         ("org/M", "org/Base", 8192, ["fast"]))
        with self.assertRaisesRegex(ValueError, "no copy of this Loom package"):
            find("card")("loom/Gone")

    def test_refusals(self):
        with self.assertRaisesRegex(ValueError, "Not a model folder"):
            find("card")("../etc/passwd")
        with self.assertRaisesRegex(ValueError, "Hugging Face has no org/Nope"):
            find("card")("org/Nope")


class Server(FetcherTest):
    def setUp(self):
        super().setUp()
        self.srv = find("Server")(("127.0.0.1", 0), find("Handler"))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        h = {"Content-Type": "application/json"} if method == "POST" else {}
        h.update({k.replace("_", "-"): v for k, v in headers.items()})
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        if r.getheader("Content-Encoding") == "gzip":
            data = gzip.decompress(data)
        try:
            data = json.loads(data)
        except ValueError:
            data = data.decode()
        return r.status, data, r

    def test_the_page(self):
        code, page, r = self.call("GET", "/", Accept_Encoding="gzip")
        self.assertEqual((code, r.getheader("Content-Encoding")), (200, "gzip"))
        self.assertIn('title="This page is served by pollux"', page)
        self.assertIn('data-peer="castor"', page)
        self.assertNotIn("%BOX%", page)
        self.assertEqual(self.call("GET", "/", If_None_Match=r.getheader("ETag"))[0], 304)
        self.assertEqual(self.call("GET", "/api/box/pollux/")[0], 200)

    def test_the_api(self):
        self.assertEqual(self.call("GET", "/api/boxes")[1], {"self": "pollux", "boxes": ["castor", "pollux"]})
        code, info, _ = self.call("GET", "/api/info")
        self.assertEqual((code, info["box"], info["nas"], info["token"]), (200, "pollux", True, True))
        self.assertEqual(self.call("GET", "/api/jobs")[1], [])
        code, out, _ = self.call("GET", "/api/check?url=nonsense")
        self.assertEqual((code, out["error"][:5]), (400, "Paste"))
        self.hf.add("org/M-GGUF", {"m-Q4.gguf": GGUF})
        code, out, _ = self.call("POST", "/api/download", {"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})
        self.assertEqual((code, out["status"]), (200, "queued"))
        self.assertEqual([j["status"] for j in self.call("GET", "/api/jobs")[1]], ["queued"])
        self.assertEqual(self.call("POST", "/api/cancel", {"repo": "org/M-GGUF", "pattern": "m-Q4.gguf"})[1], {"ok": True})
        self.assertEqual(self.call("POST", "/api/download", {"pattern": "x"})[:2], (400, {"error": "missing repo"}))
        self.assertEqual(self.call("POST", "/api/download", {"repo": "a/b", "pattern": "x", "source": "usb"})[0], 400)
        self.assertEqual(self.call("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.call("POST", "/api/nothing", {})[0], 404)

    def test_a_failure_is_logged(self):
        def broken(q):
            raise RuntimeError("no such reading")
        with contextlib.redirect_stderr(io.StringIO()) as log, patch.dict(find("READS"), {"/api/info": broken}):
            code, out, _ = self.call("GET", "/api/info?q=quiet-words")
        self.assertEqual((code, out), (500, {"error": "RuntimeError: no such reading"}))
        self.assertIn("GET '/api/info' 500: ", log.getvalue())
        self.assertIn("Traceback", log.getvalue())
        self.assertNotIn("quiet-words", log.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.call("GET", "/api/nothing")[0], 404)
        self.assertEqual(log.getvalue(), "")

    def test_the_other_box(self):
        code, out, _ = self.call("GET", "/api/box/castor/api/info?x=1")
        self.assertEqual((code, out["method"], out["path"]), (200, "GET", "/api/info?x=1"))
        code, out, _ = self.call("POST", "/api/box/castor/api/cancel", {"repo": "a/b"})
        self.assertEqual((code, out["path"], json.loads(out["body"])), (200, "/api/cancel", {"repo": "a/b"}))
        self.assertEqual(self.call("GET", "/api/box/castor/teapot")[0], 418)        # its answer, as it gave it
        self.assertEqual(self.call("GET", "/api/box/elsewhere/api/info")[0], 404)

    def test_what_a_browser_on_another_site_could_send(self):
        self.assertEqual(self.call("GET", "/api/info", Host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/api/info", Host="pollux.local")[0], 200)
        self.assertEqual(self.call("GET", "/api/info", Host="pollux")[0], 200)
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        c.request("POST", "/api/forget", body="repo=a/b", headers={"Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        self.assertEqual((r.status, r.getheader("Connection")), (403, "close"))    # its body unread: not a next request
        c.close()
        self.assertEqual(self.call("POST", "/api/forget", {"repo": "a/b"}, Origin="http://evil.example")[0], 403)

    def test_only_this_box_and_the_other(self):
        ok = find("Handler").caller_ok
        for addr, want in (("127.0.0.1", True), ("::ffff:127.0.0.1", True), ("::1", True),
                           ("192.168.1.50", False), ("not an address", False)):
            self.assertEqual(ok(types.SimpleNamespace(client_address=(addr, 1))), want, addr)


class OutfitReferences(unittest.TestCase):
    def test_uniforms_reuse_eligible_anime_entries(self):
        from references.build import add_uniforms

        outfits = [{"id": "summer"}]
        anime = [{"id": "sailor", "c": "school uniforms", "s": "sailor collar"},
                 {"id": "chef", "c": "occupations", "s": "chef uniform", "x": 1,
                  "a": [{"t": "anime/x/chef_0.webp"}]},
                 {"id": "coat", "c": "winter", "s": "coat"}]
        add_uniforms(outfits, anime)
        add_uniforms(outfits, anime)
        self.assertEqual([e["id"] for e in outfits], ["summer", "sailor", "chef"])
        self.assertEqual(outfits[1]["c"], "uniforms")
        self.assertIn("uniform", outfits[1]["s"])
        self.assertEqual(anime[0]["c"], "school uniforms")
        self.assertEqual(outfits[2]["x"], 1)
        self.assertEqual(outfits[2]["a"], anime[1]["a"])


if __name__ == "__main__":
    unittest.main()
