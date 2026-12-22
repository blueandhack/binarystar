"""The list: scan makes it (gateway/state/upgrades.json, which the hub shows), show prints it.
"""
import re
import time

from .base import BOX, CACHE, LIST, PROJECTS, REPO, RUN, git, log, need_root, read_json, write_json
from .rebuilds import rebuilds
from .renovate import dashboard, pending
from .merged import deploys, env_values, mirror
from .restarts import here, targets
from .verdict import judge

def scan():
    need_root()
    cache = read_json(CACHE, {})
    items, errors = [], []
    try:
        items += rebuilds(cache)
    except Exception as e:
        errors.append(f"images: {e}")
    try:
        items += pending(dashboard())
    except Exception as e:
        errors.append(f"Renovate's dashboard: {e}")
    try:
        mirror()
        items += deploys()
        # The dashboard lags: it lists a pull request as open until Renovate's next daily run, even
        # once it is merged. A merged one is on main, and so a Deploy row (or here already).
        merged = set(re.findall(r"\(#(\d+)\)$", git("log", "main", "--since=90.days", "--format=%s")[1], re.M))
        items = [it for it in items if not (it["kind"] == "pending" and it.get("pr") and str(it["pr"]) in merged)]
    except Exception as e:
        errors.append(f"the repo on GitHub: {e}")
    for it in items:
        env_keys = list((it.get("env") or {}).keys())
        if it["kind"] == "pending" and ".env.example" in it["files"]:
            env_keys = [k for k, v in env_values((REPO / ".env.example").read_text()).items()
                        if it.get("frm") and it["frm"] in v] if (REPO / ".env.example").exists() else []
        if it["kind"] != "rebuild":
            t = targets(it["files"], env_keys)
            it["make"] = [x for x, _ in t]
            it["restarts"] = ", ".join(w for _, w in t) or "nothing on this box"
            mine = it.get("files", []) + it.get("edited", [])
            if it["kind"] == "deploy" and mine and not t and not it.get("env") and not it.get("env_bad") and \
                    all(f.split("/")[0] in PROJECTS + ("llm",) and not here(f.split("/")[0]) for f in mine):
                it["drop"] = True     # files of a part this box doesn't run (the chat page on castor)
    items = [it for it in items if not it.pop("drop", False)]
    for it in items:
        try:
            judge(it, cache)
        except Exception as e:
            it.update(verdict="check", why=[f"couldn't judge it: {str(e)[:120]}"], jump=it.get("jump", "update"))
        if it.get("action") == "approve" and it["verdict"] == "breaking":
            it["action"] = None     # not one click away: tick it on the dashboard yourself, if at all
    write_json(CACHE, cache)
    write_json(LIST, {"t": int(time.time()), "box": BOX, "items": items, "errors": errors})
    return items, errors


def show():
    lst = read_json(LIST, {}) or {}
    if not lst:
        return log("no list yet: sudo python3 host/upgrades scan")
    log(f"made {int((time.time() - lst['t']) / 60)} min ago on {lst['box']}")
    for it in lst["items"]:
        log(f"\n{it['id']}  [{it['verdict']}]  {it.get('name')} {it.get('frm') or '?'} -> {it.get('to') or '?'} ({it.get('jump')})")
        log(f"  {it.get('stage')}; restarts: {it.get('restarts')}")
        for w in it.get("why", []):
            log(f"  - {w}")
        if it.get("affects"):
            log(f"  helper: {it['affects']}")
        for h in it.get("hits", [])[:4]:
            log(f"  > {h}")
        for x in it.get("left", []) + it.get("blocked", []):
            log(f"  ! {x}")
    for e in lst.get("errors", []):
        log(f"error: {e}")
    run = read_json(RUN)
    if run:
        log(f"\nlast run: {run.get('id')}: {run.get('state')}, {run.get('note')}")
