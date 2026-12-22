"""DeepSeek cluster mode's switch (host/cluster.py).
"""
import pathlib

from .base import BOX, OTHER, PEER_URL, SNAP, read_json, refresh, to_peer, write_atomic
from .live import open_requests


# DeepSeek cluster mode's switch (host/cluster.py, on both boxes): the hub writes deepseek or off, passes
# it on to the other box's hub, and reads what cluster.py did from cluster.json.
CLUSTER_SWITCH = pathlib.Path("/vpn-state/cluster")
CLUSTER_STATUS = pathlib.Path("/vpn-state/cluster.json")
CLUSTER_HALF_PORTS = {50052, 50060}   # pollux's half: llama.cpp's rpc-server, DeepSeek's rank 1 (cluster/)


def cluster_mode():
    """The cluster switch and what host/cluster.py did with it; None before cluster.py is installed."""
    st = read_json(CLUSTER_STATUS)
    if st is None:
        return None
    try:
        st["switch"] = "deepseek" if CLUSTER_SWITCH.read_text().strip() == "deepseek" else "off"
    except OSError:
        st["switch"] = "off"
    return st


def cluster_switch(want, passed_on=False):
    """DeepSeek mode on or off on both boxes: pass it on to the other box's hub, then write this box's
    switch; host/cluster.py does the rest. Turning it on takes every model on both boxes offline, so
    it is refused while a model is answering (the page asks twice before it sends this)."""
    if want not in ("deepseek", "off"):
        return 400, {"error": "want deepseek or off"}
    if not passed_on:
        if want == "deepseek":
            busy = [q["model"] for q in open_requests() if not q["done"]]
            busy += [q["model"] for q in (SNAP.get("peer") or {}).get("inflight") or [] if not q.get("done")]
            if busy:
                return 409, {"error": f"{len(busy)} running", "busy": busy}
        if PEER_URL:
            try:
                code, out = to_peer("/api/cluster", {"want": want})
            except Exception as e:
                code, out = 502, {"error": str(e)}
            if code != 200:
                return 502, {"error": f"{OTHER} didn't take it: {out.get('error') or code}"}
    if cluster_mode() is None:
        return 404, {"error": f"no cluster switch on {BOX}: make cluster-switch"}
    write_atomic(CLUSTER_SWITCH, want + "\n")
    refresh()
    return 200, {"ok": True, "want": want}
