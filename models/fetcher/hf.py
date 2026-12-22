"""Hugging Face: reading a link, the versions a repo offers, and the check before a download."""
import fnmatch
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .base import BOX, CLUSTER, GiB, HF, MODELS, NAS, ONE_BOX, PARTS, SPLIT, TOKEN_FILE, disk, nas_ok, off_thread
from .files import have_bytes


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


def repo_files(repo):
    """Every file in a repo: [{path, size, lfs: {oid}}]."""
    return [f for f in hf_json(f"/api/models/{repo}/tree/main?recursive=true") if f.get("type") == "file"]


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
    """What the page shows for a pasted link: each version, whether it fits, and where it already is."""
    repo, sub = parse_link(link)
    try:
        info = hf_json(f"/api/models/{repo}")
        files = repo_files(repo)
    except urllib.error.HTTPError as e:
        e.close()                   # the error raised below would keep it open
        if e.code in (401, 403):
            raise ValueError(f"{repo} is gated or private. Accept its license on huggingface.co with the account "
                             "whose token is on the boxes, then check again.")
        if e.code == 404:
            raise ValueError(f"No model called {repo} on Hugging Face.")
        raise
    opts = options_for(files)
    for o in opts:
        o["here"] = have_bytes(MODELS, repo, o["pattern"]) >= o["bytes"]
        o["on_nas"] = (off_thread("nas_ok", nas_ok, False) and
                       off_thread(("have", repo, o["pattern"]), lambda pat=o["pattern"]: have_bytes(NAS, repo, pat), 0)
                       >= o["bytes"])
        o["selected"] = bool(sub) and (o["pattern"] == sub or fnmatch.fnmatch(sub, o["pattern"])
                                       or o["pattern"].startswith(sub.rstrip("/") + "/"))
    return {"repo": repo, "box": BOX, "options": opts, "free": disk()[0],
            "gated": bool(info.get("gated")), "downloads": downloads(repo, info), "likes": info.get("likes", 0),
            "license": (info.get("cardData") or {}).get("license", ""),
            "safetensors_only": not opts and any(f["path"].endswith(".safetensors") for f in files),
            "search": f"{HF}/models?search={urllib.parse.quote(repo.split('/')[1] + ' gguf')}"}
