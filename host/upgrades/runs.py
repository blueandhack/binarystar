"""Doing it: the hub's Upgrade, Deploy and Approve buttons, each checked afterwards and rolled back if
something that worked no longer does; and poll, which lists again when a Renovate change is merged.
"""
import os
import re
import shutil
import sys
import time
import urllib.error

from .base import ASK, BACKUP, GITHUB, LIST, MIRROR, RENOVATE, REPO, RUN, STATE, WAIT_EVERY, WAIT_FOR, autoupdate, gh, git, log, make, need_root, owner, read_json, sh, token, why, write_json
from .rebuilds import image_id, inspect
from .merged import mirror
from .listing import scan

def status(**kw):
    st = read_json(RUN, {}) or {}
    st.update(kw, t=int(time.time()))
    write_json(RUN, st)
    if kw.get("note"):
        log(kw["note"])


def quiet():
    """Wait for a quiet moment: [] when one came, else why not."""
    deadline = time.time() + WAIT_FOR
    while True:
        why = autoupdate.busy()
        if not why:
            time.sleep(autoupdate.QUIET_GAP)
            why = autoupdate.busy()
            if not why:
                return []
        if time.time() > deadline:
            return why
        status(note="waiting for a quiet moment: " + "; ".join(why))
        time.sleep(WAIT_EVERY)


def settle(before, containers):
    """What worked before and isn't back within autoupdate's 10 minutes; [] when nothing was checked."""
    return autoupdate.settle(before, containers, False) if before else []


def checked(act, undo, undone):
    """Do act() (it returns what failed), then everything that worked before must work again: Docker, the
    hub, llama-swap, the firewall, each container. If not, undo() and wait for it all to come back.
    ([], None) when it went well; else what failed or broke, and what the rollback left."""
    containers = autoupdate.restartable()
    before = autoupdate.probes(containers, False)
    failed = act()
    broken = settle(before, containers)
    if not failed and not broken:
        return [], None
    status(note="rolling back: " + "; ".join(failed + broken))
    undo()
    again = settle(before, containers)
    return failed + broken, [undone + (f", but still broken: {'; '.join(again)}" if again else "")]


def run_rebuild(it):
    names = [n for n, _, _ in it["containers"]]
    old = image_id(it["ref"])
    if it["pull"]:
        status(note=f"pulling {it['ref']}")
        rc, _, err = sh("docker", "pull", "-q", it["ref"], timeout=1800)
        if rc != 0:
            return [f"pull: {(err.strip().splitlines() or ['failed'])[-1][:160]}"], []
    new = image_id(it["ref"])
    cs = inspect(names)
    todo = [(n, p, s) for n, p, s in it["containers"] if n in cs and cs[n]["Image"] != new]
    if not todo:
        return [], ["already up to date: the registry had nothing newer"]
    why = quiet()
    if why:
        return ["never quiet for 30 minutes: " + "; ".join(why)], ["pulled, not restarted"]

    def undo():
        if old and old != new:
            sh("docker", "tag", old, it["ref"].split("@")[0])     # the old image under its tag again
        restart(todo)
    failed, left = checked(lambda: restart(todo), undo, "rolled back to the old image")
    return (failed, left) if failed else ([], [f"restarted {', '.join(n for n, _, _ in todo)}"])


def restart(todo):
    failed, groups = [], {}
    for n, project, service in todo:
        groups.setdefault(project, []).append((n, service))
    for project in sorted(groups, key=lambda p: p == "hub"):
        names = [n for n, _ in groups[project]]
        status(note=f"restarting {', '.join(names)}")
        rc, out, err = make("recreate", f"PROJECT={project}", "SERVICES=" + " ".join(s for _, s in groups[project]), timeout=900)
        if rc != 0:
            failed.append(why(f"restart {', '.join(names)}", out, err))
    return failed


def run_deploy(it):
    if it.get("blocked"):
        return it["blocked"], []
    why = quiet()
    if why:
        return ["never quiet for 30 minutes: " + "; ".join(why)], ["nothing changed"]
    stamp = backup(it)
    def act():
        write_files(it)
        return run_targets(it.get("make", []))
    def undo():
        restore(it, stamp)
        run_targets(it.get("make", []))
    failed, left = checked(act, undo, "rolled back to the old files")
    return (failed, left) if failed else ([], [f"deployed; ran make {' '.join(it.get('make') or ['(nothing needed)'])}"])


def backup(it):
    """Keep the files a deploy writes, and .env when it sets a pin there, in a folder of their own."""
    stamp = BACKUP / time.strftime("%Y%m%d-%H%M%S")
    stamp.mkdir(parents=True, exist_ok=True)
    for f in it["files"]:
        if (REPO / f).exists():
            (stamp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / f, stamp / f)
    if it.get("env"):
        shutil.copy2(REPO / ".env", stamp / ".env")
    return stamp


def write_files(it):
    """The files as they are on main now (as the box's owner, with git's mode), and the pins in .env."""
    u = owner()
    status(note=f"writing {', '.join(it['files'] + (['.env'] if it.get('env') else []))}")
    for f in it["files"]:
        rc, data, _ = sh("git", "--git-dir", str(MIRROR), "show", f"{it['head']}:{f}")
        rc2, mode, _ = git("ls-tree", it["head"], "--", f)
        dst = REPO / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rc != 0:
            dst.unlink(missing_ok=True)
            continue
        dst.write_text(data)
        os.chown(dst, u.pw_uid, u.pw_gid)
        dst.chmod(0o755 if mode.split()[:1] == ["100755"] else 0o644)
    if it.get("env"):
        text = (REPO / ".env").read_text()
        for k, (old, new) in it["env"].items():
            text = re.sub(rf"(?m)^{re.escape(k)}={re.escape(old)}$", f"{k}={new}", text)
        (REPO / ".env").write_text(text)


def restore(it, stamp):
    """The files backup() kept, back in place; a file that wasn't there before goes again."""
    for f in it["files"]:
        if (stamp / f).exists():
            shutil.copy2(stamp / f, REPO / f)
        else:
            (REPO / f).unlink(missing_ok=True)
    if it.get("env"):
        shutil.copy2(stamp / ".env", REPO / ".env")


def run_approve(it):
    """Tick the update on Renovate's dashboard, then run Renovate's workflow so it opens the pull
    request in minutes, not at its next daily run. Nothing on the boxes changes."""
    if not token():
        return ["no GitHub token on this box: make github-token"], []
    branch, path = it["id"].split(":", 1)[1], f"repos/{GITHUB}/issues/{it['issue']}"
    status(note="approving it on Renovate's dashboard")
    body = gh(path).get("body") or ""
    # Only the approval and schedule boxes: an open pull request's box asks Renovate to rebase it.
    line = re.compile(rf"^( - )\[([ x])\]( <!-- (?:approve|unschedule)-branch={re.escape(branch)} -->)", re.M)
    m = line.search(body)
    if not m:
        return ["it is no longer on Renovate's dashboard"], []
    if m.group(2) == " ":
        gh(path, {"body": line.sub(r"\1[x]\3", body, count=1)}, "PATCH")
    status(note="approving done; starting Renovate's workflow")
    gh(f"repos/{GITHUB}/actions/workflows/renovate.yml/dispatches", {"ref": "main"}, "POST")
    return [], ["approved; Renovate is running and opens the pull request in a few minutes"]


def run_targets(ts):
    failed = []
    for t in ts:
        status(note=f"running make {t}")
        rc, out, err = make(t, timeout=3600)
        if rc != 0:
            failed.append(why(f"make {t}", out, err))
    return failed


def run(wanted=None):
    need_root()
    req = read_json(ASK, {}) or {}
    asked = ASK.stat().st_mtime if ASK.exists() else time.time()
    wanted = wanted or req.get("id")
    st = read_json(RUN, {}) or {}
    if not wanted or (st.get("state") in ("done", "failed") and st.get("t", 0) >= asked and not sys.argv[2:]):
        return      # the path unit saw the request again: answered already
    write_json(RUN, {"id": wanted, "state": "running", "asked": int(asked), "started": int(time.time()), "t": int(time.time()),
                     "note": "looking at it"})
    items, _ = scan()
    it = next((i for i in items if i["id"] == wanted), None)
    if not it or not it.get("action"):
        status(state="failed", note="nothing to do: it is no longer waiting, or it isn't something the button does"
               if not it else f"not a button: {it.get('stage')}")
        return
    try:
        failed, did = {"rebuild": run_rebuild, "deploy": run_deploy, "pending": run_approve}[it["kind"]](it)
    except urllib.error.HTTPError as e:
        failed, did = [f"GitHub said {e.code} {e.reason}" + (": the token lacks Issues or Actions write"
                                                            if e.code in (403, 404) else "")], []
    except Exception as e:
        failed, did = [f"stopped: {str(e)[:200]}"], []
    if it["kind"] != "pending":
        status(note="checking again (host/updates.py)")
        sh("systemctl", "start", "bstar-updates.service", timeout=1200)
    scan()
    status(state="failed" if failed else "done", failed=failed, did=did,
           note="; ".join(did + (["failed: " + "; ".join(failed)] if failed else [])))


def poll():
    """Every 5 minutes: when main on GitHub has moved and the new commits include a Renovate change
    (a merged pull request), make the list now, so its Deploy button shows within minutes, not hours.
    One git request; the GitHub API (60 an hour, shared by both boxes) is used only by the scan."""
    need_root()
    if sh("systemctl", "is-active", "--quiet", "bstar-upgrades.service")[0] == 0:
        return      # a button's run: it makes the list again when it ends
    lst = read_json(LIST, {}) or {}
    if any(i.get("wait") == "approved" for i in lst.get("items", [])) and time.time() - lst.get("t", 0) > 240:
        log("an approved update waits for its pull request: making the list")
        sh("systemctl", "start", "bstar-upgrades-scan.service", timeout=3600)
        return
    issue = next((i["issue"] for i in lst.get("items", []) if i.get("issue")), None)
    if token() and issue:       # with a token, one call: has Renovate's dashboard changed since the list?
        try:
            changed = gh(f"repos/{GITHUB}/issues/{issue}").get("updated_at", "")
        except Exception:
            changed = ""
        seen = read_json(STATE / "dashboard.json", {}) or {}
        if changed and changed != seen.get("updated_at"):
            write_json(STATE / "dashboard.json", {"updated_at": changed})
            if seen:
                log("Renovate's dashboard changed: making the list")
                sh("systemctl", "start", "bstar-upgrades-scan.service", timeout=3600)
                return
    rc, out, _ = sh("git", "ls-remote", f"https://github.com/{GITHUB}.git", "refs/heads/main", timeout=60)
    new = out.split()[0] if rc == 0 and out.strip() else ""
    old = git("rev-parse", "-q", "--verify", "main")[1].strip() if (MIRROR / "HEAD").exists() else ""
    if not new or new == old:
        return
    mirror()
    rc, authors, _ = git("log", "--format=%an", f"{old}..main") if old else (0, RENOVATE[0], "")
    if rc != 0 or any(a in RENOVATE for a in authors.splitlines()):
        log(f"main moved to {new[:12]} with a Renovate change: making the list")
        sh("systemctl", "start", "bstar-upgrades-scan.service", timeout=3600)
