"""The Load and Unload buttons for the image, video and music models.
"""
import threading
import time
import urllib.request

from .base import PEER_URL, SNAP, refresh, to_peer


# The models the page's Load and Unload buttons may switch: pollux's image, video and music models
# (README, "Images" and "Video"; docs, "Music"), which reserve up to 55 GiB each. Nothing else,
# even signed in. A button on the other box's hub is passed on to this box's over the cable.
CONTROL = {"qwen-image-edit", "qwen-rapid-sfw", "qwen-rapid-nsfw", "z-image-turbo", "qwen-image-2.1", "qwen-image-2.1-nsfw", "ideogram-4.6", "chroma-uncanny", "minimax-h3", "minimax-h3-nsfw", "minimax-h3-singularity", "ltx-2.5",
           "wan-2.2", "wan-2.2-v2v", "wan-2.2-animate", "wan-2.2-animate-2",
           "wan-2.2-t2v", "wan-2.2-i2v", "wan-2.2-i2v-remix-3", "ace-music"}
PENDING = {}    # model -> when its Load was pressed: "loading" before llama-swap lists it as starting


def control(action, model):
    """Load or unload one of CONTROL on whichever box serves it. Loading returns at once and goes on in
    the background (it takes 10-40 s); the page shows "loading" until llama-swap reports it ready."""
    if model not in CONTROL or action not in ("load", "unload"):
        return 400, {"error": "only the image and video models can be loaded or unloaded here"}
    mine = {m["id"] for m in (SNAP["local"] or refresh()).get("models") or []}
    if model not in mine:
        if not PEER_URL:
            return 404, {"error": f"{model} is not on this box"}
        return to_peer("/api/model", {"action": action, "model": model})
    if action == "unload":
        PENDING.pop(model, None)
        req = urllib.request.Request(f"http://127.0.0.1:8080/api/models/unload/{model}", method="POST", data=b"")
        urllib.request.urlopen(req, timeout=30).read()
    else:
        PENDING[model] = time.time()

        def load():
            try:     # any request through /upstream/<model>/ makes llama-swap start it
                endpoint = "system_stats" if model in ("wan-2.2-animate", "wan-2.2-animate-2") else "v1/models"
                urllib.request.urlopen(f"http://127.0.0.1:8080/upstream/{model}/{endpoint}", timeout=600).read()
            except Exception as e:
                print(f"load {model}: {e}", flush=True)
            PENDING.pop(model, None)
        threading.Thread(target=load, daemon=True).start()
    refresh()
    return 200, {"ok": True, "action": action, "model": model}
