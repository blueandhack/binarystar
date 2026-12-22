"""The Upgrades list (host/upgrades.py) and its Upgrade, Deploy and Approve buttons.
"""
import json
import pathlib
import time

from .base import BOX, OTHER, PEER_URL, read_json, refresh, to_peer, write_atomic


# The Upgrades section: host/upgrades.py lists what is waiting with a verdict for each, and does what a
# button asks as root (the hub writes a request and never gets Docker or the repo).
UPG_ASK = pathlib.Path("/vpn-state/upgrade")
UPG_LIST = pathlib.Path("/vpn-state/upgrades.json")
UPG_RUN = pathlib.Path("/vpn-state/upgrade-run.json")
UPG_MAX_S = 3 * 3600          # bstar-upgrades.service's TimeoutStartSec: a run quiet longer than this died


def upgrades():
    """host/upgrades.py's list of what is waiting on this box and its last run; None before the first list."""
    lst = read_json(UPG_LIST)
    if lst is None:
        return None
    run = read_json(UPG_RUN, {})
    try:
        asked, req = UPG_ASK.stat().st_mtime, json.loads(UPG_ASK.read_text())
    except (OSError, ValueError):
        asked, req = 0, {}
    now = time.time()
    if asked > run.get("asked", 0) + 1:         # pressed, and host/upgrades.py hasn't picked it up yet
        run = ({"id": req.get("id"), "state": "starting", "note": "starting", "t": int(asked)} if now - asked < 60 else
               {"id": req.get("id"), "state": "failed", "t": int(asked), "note": "nothing picked up the request: run make upgrades on this box"})
    elif run.get("state") == "running" and now - run.get("t", 0) > UPG_MAX_S:
        run.update(state="failed", note="stopped without finishing: see journalctl -u bstar-upgrades")
    keep = ("id", "kind", "name", "dep", "frm", "to", "jump", "stage", "verdict", "why", "affects", "hits", "notes_url",
            "url", "restarts", "make", "action", "blocked", "left", "also", "files", "env", "title", "wait")
    return {"t": lst.get("t"), "errors": lst.get("errors", []), "run": run,
            "items": [{k: i[k] for k in keep if i.get(k)} for i in lst.get("items", [])]}


def upgrade(box, uid):
    """An Upgrade or Deploy button: ask host/upgrades.py on that box to do one item of its list."""
    if not isinstance(uid, str) or not 0 < len(uid) < 200:
        return 400, {"error": "which upgrade?"}
    if box != BOX:
        if not PEER_URL or box != OTHER:
            return 404, {"error": f"no box {box}"}
        return to_peer("/api/upgrade", {"box": box, "id": uid})
    u = upgrades() or {}
    if (u.get("run") or {}).get("state") in ("starting", "running"):
        return 409, {"error": "busy with another"}
    if not any(i["id"] == uid and i.get("action") for i in u.get("items", [])):
        return 400, {"error": "not waiting here"}
    write_atomic(UPG_ASK, json.dumps({"id": uid, "t": int(time.time())}) + "\n")
    refresh()
    return 200, {"ok": True}
