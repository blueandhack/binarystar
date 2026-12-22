"""The models on this box and the NAS, by version, and the model card the page shows for each."""
import json
import pathlib
import re
import time
import urllib.error

from .base import BOX, HF, MODELS, NAS, TOKEN_FILE, disk, nas_ok, off_thread, write_atomic
from .files import folder_files, model_folders
from .hf import downloads, hf_json, hf_request, opener, options_for
from .serving import served_text

CARDS = MODELS / ".library"        # model cards fetched from Hugging Face, one JSON file per model
CARD_DAYS = 7
# Models built on the boxes (local/, never downloaded) and the Hugging Face repo each was published
# to (models/published.json, which host/updates.py reads too), so the library shows that repo's
# card. A local folder not listed there has no card.
PUBLISHED_FILE = pathlib.Path(__file__).resolve().parents[1] / "published.json"
NAS_SCAN = {"t": 0, "v": None}


def info():
    """This box at a glance: its drive, whether the NAS answers, whether it has a Hugging Face token."""
    free, size = disk()
    return {"box": BOX, "free": free, "size": size, "nas": off_thread("nas_ok", nas_ok, False),
            "token": TOKEN_FILE.exists()}


def published():
    try:
        return json.loads(PUBLISHED_FILE.read_text())
    except (OSError, ValueError):
        return {}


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


def loom_card(lj):
    """(the Hugging Face repo a Loom package came from, the settings in its model.json)."""
    doc = ((lj.get("origins") or {}).get("document") or {}).get("url", "")
    m = re.search(r"huggingface\.co/([\w.-]+/[\w.-]+)/", doc)
    model = lj.get("model") or {}
    ex = next(iter((lj.get("presets") or {}).values()), {}).get("execution") or {}
    return m.group(1) if m else None, {
        "name": model.get("name"), "id": model.get("id"),
        "base": (model.get("origin") or {}).get("repository")
        or ((lj.get("origins") or {}).get("checkpoint") or {}).get("repository"),
        "presets": list(lj.get("presets") or {}), "context": ex.get("context_capacity"),
        "max_tokens": ex.get("max_tokens"), "draft_depth": ex.get("draft_depth")}


def hf_card(hf_repo):
    """Hugging Face's facts about a repo, and its README without the front matter."""
    try:
        info = hf_json(f"/api/models/{hf_repo}")
    except urllib.error.HTTPError as e:
        e.close()                   # the error raised below would keep it open
        raise ValueError(f"Hugging Face has no {hf_repo} ({e.code}).")
    except OSError as e:
        raise ValueError(f"Hugging Face did not answer: {e}")
    cd, gg = info.get("cardData") or {}, info.get("gguf") or {}
    base = cd.get("base_model") or []
    c = {"pipeline": info.get("pipeline_tag") or cd.get("pipeline_tag"),
         "license": cd.get("license") or "", "base_model": [base] if isinstance(base, str) else base,
         "architecture": gg.get("architecture"), "params": gg.get("total"),
         "context": gg.get("context_length"), "downloads": downloads(hf_repo, info), "dl_checked": True,
         "likes": info.get("likes", 0), "updated": info.get("lastModified"),
         "created": info.get("createdAt"), "gated": bool(info.get("gated")),
         "tags": [x for x in info.get("tags", []) if ":" not in x][:12]}
    try:
        with opener.open(hf_request(f"{HF}/{hf_repo}/raw/main/README.md"), timeout=30) as r:
            text = r.read(400_000).decode("utf-8", "replace")
        c["readme"] = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)[:120_000]
    except (urllib.error.HTTPError, OSError):
        c["readme"] = ""
    return c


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
        hf_repo, loom = loom_card(lj)
    c = {"repo": repo, "hf_repo": hf_repo, "loom": loom, "local": repo.startswith("local/"), "fetched": int(time.time())}
    if hf_repo:
        c.update(hf_card(hf_repo))
    write_atomic(f, c)
    return c
