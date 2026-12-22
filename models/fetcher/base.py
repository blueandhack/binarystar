"""This box and the other, where models live, and the helpers every part uses."""
import json
import os
import pathlib
import re
import threading
import urllib.parse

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
HF = "https://huggingface.co"

SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)     # llama.cpp's split files: one model in several
PARTS = re.compile(r"\.gguf\.part(\d+)of(\d+)$", re.I)       # mradermacher's parts: one file cut up, joined after


def joined(pattern):
    """The files a version leaves once it is done: x.gguf.part* is joined into x.gguf."""
    return PARTS.sub(".gguf", pattern.replace(".part*", ".part1of1")) if ".part*" in pattern else pattern


def disk():
    """(free, size) of this box's models drive, in bytes."""
    st = os.statvfs(MODELS)
    return st.f_bavail * st.f_frsize, st.f_blocks * st.f_frsize


def write_atomic(path, data):
    """Write JSON so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


NAS_CALLS = {}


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


def nas_ok():
    try:
        next(NAS.iterdir(), None)   # touching it mounts the NAS on demand
        return NAS.is_dir()
    except OSError:
        return False
