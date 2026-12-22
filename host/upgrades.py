#!/usr/bin/env python3
"""Binary Star upgrades: every upgrade waiting for this box, how safe it looks, and the hub's buttons.

The hub's Upgrades section lists three kinds, each with the version it goes from and to, a verdict
(safe, check or breaking) with its reasons, and what it restarts:

  rebuild   a newer build of an image's tag upstream, or a container still on an older image than
            the box has (host/updates.py's hourly check). Button: Upgrade.
  pending   a version update Renovate found (the Dependency Dashboard issue on GitHub): waiting for
            approval, for its Monday schedule, or open as a pull request. Button, on a box with a
            GitHub token (make github-token): Approve (Get now), which ticks it on the dashboard and
            runs Renovate, so the pull request opens in minutes. Merge it on GitHub; the hub links
            there. Nothing on the box changes.
  deploy    a Renovate change merged on GitHub that this box doesn't have yet. Button: Deploy.

The verdict comes from three readings. The size of the jump: a major version, or a minor one before
1.0, may change behaviour. The release notes from (exclusive) to (inclusive), from the project's
GitHub releases or its CHANGELOG.md, or the commits between two builds: lines saying breaking,
removed, renamed, deprecated, migrate, no longer or incompatible are quoted. And the local helper
model (qwen3.5-4b, always loaded on pollux) reads the notes beside the lines of this repo that use
the dependency, and says in one sentence what, if anything, affects the lab. The worst of them
wins, but a quoted word counts only when its line names an option, variable or key the lab uses,
the helper agrees, or the helper couldn't read the notes (listed breaking changes stay "check"). A
new Python version looks up each package its Dockerfile pins with == in the index it installs from,
and is "breaking" when one has no build for it. A model engine (Halogen, Gufo, the llama.cpp toolbox, stable-diffusion.cpp) is always
"check": benchmark it, and re-measure each model's memory and capabilities (AGENTS.md).

A button writes a request to gateway/state/upgrade; a systemd path unit runs this as root, so the hub
never gets Docker or the repo. It acts on what it finds itself, never on what the request says:

  rebuild   pull each newer image, wait for a quiet moment (as host/autoupdate.py: no request on
            either box, no download, no backup, scan or cleanup; every 30 s for up to 30 minutes),
            restart what uses it with make recreate (the hub last).
  deploy    check that each file the change touches is on the box as some committed version (not
            edited here), then wait for a quiet moment, write the files as they are on GitHub's main
            now, set the same pin in .env when the change moved one in .env.example (only if .env
            had a committed value), and run the make targets the files need (make up for llm/, make
            gateway for gateway/, ...).
  then      everything that worked before must work again within 10 minutes: Docker, the hub,
            llama-swap, the firewall, every container with a restart policy (healthy, where it has a
            check). If not, it rolls back: the old image under its tag again, or the old files and
            .env lines, and the same make targets.

Each box keeps a read-only copy of the repo's history (/var/lib/bstar-upgrades/repo.git, from the
public GitHub repo; ~/binarystar stays a plain copy) to tell committed versions from local edits.
The list is made every 6 hours, after each run, and within 5 minutes of a Renovate change merged on
GitHub (a git request every 5 minutes sees main move), to gateway/state/upgrades.json; the run's
progress goes to gateway/state/upgrade-run.json. Both are what the hub shows.

  ./host/upgrades.py                    # the list as last made, with verdicts and reasons
  sudo ./host/upgrades.py scan          # make the list now
  sudo ./host/upgrades.py run <id>      # what the button does, from here
  sudo ./host/upgrades.py poll          # what the 5-minute timer does: the list again if a Renovate change was merged
  sudo ./host/upgrades.py token         # keep a GitHub token for Approve, read from stdin (make github-token)
  sudo ./host/upgrades.py install       # the path unit and the timers (make upgrades)
  sudo ./host/upgrades.py uninstall
"""
import getpass
import hashlib
import json
import os
import pathlib
import pwd
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import autoupdate  # noqa: E402  busy(), probes(), restartable(): the nightly updates' quiet moment and checks
import updates  # noqa: E402     split_ref(), the registry's media types

REPO = pathlib.Path(__file__).resolve().parent.parent
GITHUB = "blueandhack/binarystar"                       # the public repo these boxes are copies of
STATE = pathlib.Path("/var/lib/bstar-upgrades")
MIRROR = STATE / "repo.git"
CACHE = STATE / "notes.json"                            # release notes and verdicts, per version pair
BACKUP = STATE / "backup"
ASK = REPO / "gateway" / "state" / "upgrade"            # the hub's buttons write it
LIST = REPO / "gateway" / "state" / "upgrades.json"     # what the hub shows
RUN = REPO / "gateway" / "state" / "upgrade-run.json"
FOUND = REPO / "ops" / "textfile" / "bstar_updates.prom"
UPSTREAM = pathlib.Path("/var/lib/bstar-updates/upstream.json")   # host/updates.py's registry lookups
# The GitHub token for Approve (make github-token): a fine-grained token for this repo only, Issues and
# Actions. Kept encrypted, sealed to this box's TPM; systemd decrypts it for these services alone.
CRED = "bstar-github-token"
CRED_FILE = pathlib.Path("/etc/credstore.encrypted") / CRED
BOX, PEER = autoupdate.BOX, autoupdate.PEER
HELPER = f"http://{'127.0.0.1' if BOX == 'pollux' else 'pollux-link'}:8080/v1/chat/completions"
HELPER_MODEL = "qwen3.5-4b"
WAIT_FOR, WAIT_EVERY = 30 * 60, 30
COME_BACK = 10 * 60
PROJECTS = ("hub", "models", "ops", "gateway")         # what make recreate knows
RENOVATE = ("github-actions[bot]", "renovate[bot]")     # who merges Renovate's pull requests here
NOT_ON_BOX = re.compile(r"^(README\.md|AGENTS\.md|CLAUDE\.md|renovate\.json|\.github/|docs/|assets/|bench/results/)")
WORDS = re.compile(r"breaking|removed?\b|renamed?|deprecat|migrat|no longer|incompatib|drop(ped|s)? support", re.I)
ORDER = {"safe": 0, "check": 1, "breaking": 2}
FLOATING = ("latest", "main", "main-stable", "stable", "nightly", "edge")
# Model engines: a new build changes how every model on it runs (AGENTS.md, "Model capabilities").
ENGINES = ("halogen-flash-server", "gufo-runtime", "amd-strix-halo-toolboxes", "stable-diffusion.cpp", "hrx-loom")
# Where a dependency's release notes are, when its name doesn't say (the image's source label, the
# ghcr.io owner/repo, or a GitHub dependency's own name usually do).
SOURCES = {"prom/prometheus": "prometheus/prometheus", "ghcr.io/gufo-org/toolboxes/gufo-runtime": "gufo-org/gufo",
           "mcr.microsoft.com/playwright": "microsoft/playwright", "playwright": "microsoft/playwright",
           "grafana/grafana": "grafana/grafana", "qmcgaw/gluetun": "qdm12/gluetun",
           "quay.io/prometheus/node-exporter": "prometheus/node_exporter",
           "quay.io/docling-project/docling-serve-cpu": "docling-project/docling-serve"}
# Words that find the lines of this repo using a dependency, beside its own name.
TERMS = {"stable-diffusion.cpp": ["sd-server", "sd-cli"], "halogen-flash-server": ["HALOGEN_", "halogen-run"],
         "amd-strix-halo-toolboxes": ["llama-server", "LLM_IMAGE"], "gufo-runtime": ["GUFO_", "gufo"],
         "llama-swap": ["llama-swap", "LLAMA_SWAP"], "litellm": ["litellm"]}


# ------------------------------------------------------------------ small things

def sh(*cmd, timeout=600, cwd=None, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd or REPO, env=env)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", str(e)


def git(*args, timeout=120):
    return sh("git", "--git-dir", str(MIRROR), *args, timeout=timeout)


def log(msg):
    print(msg, flush=True)


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


def http(url, data=None, headers=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "binarystar-upgrades", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


_TOKEN = None


def token():
    """The GitHub token, if this box has one: from systemd (ImportCredential in the units), else, as
    root, decrypted from the credential store. Never written anywhere else, never printed."""
    global _TOKEN
    if _TOKEN is None:
        _TOKEN = ""
        d = os.environ.get("CREDENTIALS_DIRECTORY")
        if d and (pathlib.Path(d) / CRED).is_file():
            _TOKEN = (pathlib.Path(d) / CRED).read_text().strip()
        elif os.geteuid() == 0 and CRED_FILE.is_file():
            rc, out, _ = sh("systemd-creds", "decrypt", f"--name={CRED}", str(CRED_FILE), "-")
            _TOKEN = out.strip() if rc == 0 else ""
    return _TOKEN


def gh(path, body=None, method=None):
    """GitHub's API. With this box's token: 5,000 calls an hour, and the writes Approve makes. Without
    one: 60 an hour for the home's address, so a scan makes few, and reads only."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token():
        headers["Authorization"] = "Bearer " + token()
    data = json.dumps(body).encode() if body is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request("https://api.github.com/" + path, data=data, method=method,
                                 headers={"User-Agent": "binarystar-upgrades", **headers})
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read().decode("utf-8", "replace")
    return json.loads(text) if text.strip() else {}


def owner():
    """Who ~/binarystar belongs to: make runs as them, as it does when they type it."""
    st = REPO.stat()
    return pwd.getpwuid(st.st_uid)


def make(*args, timeout=3600):
    u = owner()
    return sh("runuser", "-u", u.pw_name, "--", "env", f"HOME={u.pw_dir}", "make", "-s", *args, timeout=timeout)


def why(what, out, err):
    """A failed make's reason for the hub: the last line that isn't make's own "Error 1". Its
    output's last lines go to the journal (journalctl -u bstar-upgrades), which is all there is."""
    lines = [l for l in ((out or "") + "\n" + (err or "")).splitlines() if l.strip()]
    for l in lines[-40:]:
        log(f"  {what}| {l[:300]}")
    real = [l for l in lines if not l.lstrip().startswith(("make: ***", "make[")) or "***" not in l]
    return f"{what}: {((real or lines or ['failed'])[-1]).strip()[:160]}"


def ver(v):
    """The version's numbers: v0.23.3 -> (0, 23, 3), master-1236-d813f43 -> (1236,); () if none."""
    m = re.search(r"(\d+(?:\.\d+)*)", v or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def jump(a, b):
    """How big the step from version a to b is: rebuild, patch, minor, major or update."""
    if not a or not b or a == b:
        return "rebuild"
    x, y = ver(a), ver(b)
    if len(x) < 2 or len(y) < 2 or x[0] >= 1900 or y[0] >= 1900:
        return "update"          # a build number or a date: no promise either way
    if x[0] != y[0] or (x[0] == 0 and x[1] != y[1]):
        return "major"
    return "minor" if x[1] != y[1] else "patch"


# ------------------------------------------------------------------ what there is: rebuilds

def found():
    """host/updates.py's last check: {container: "newer" or "stale"}."""
    out = {}
    try:
        text = FOUND.read_text()
    except OSError:
        return out
    for line in text.splitlines():
        m = re.match(r'^(bstar_image_outdated|bstar_container_restart_needed)\{container="([^"]*)",image="([^"]*)"\} 1$', line)
        if m:
            out.setdefault(m.group(2), "newer" if m.group(1) == "bstar_image_outdated" else "stale")
    return out


def inspect(names):
    out = {}
    for n in names:
        rc, text, _ = sh("docker", "inspect", n)
        if rc == 0:
            out[n] = json.loads(text)[0]
    return out


def image_id(ref):
    rc, text, _ = sh("docker", "image", "inspect", "-f", "{{.Id}}", ref)
    return text.strip() if rc == 0 else None


def image_labels(ref):
    rc, text, _ = sh("docker", "image", "inspect", "-f", "{{json .Config.Labels}}", ref)
    try:
        return json.loads(text) or {} if rc == 0 else {}
    except ValueError:
        return {}


def registry(ref, path, accept):
    """GET /v2/<repo>/<path> from ref's registry, with an anonymous token when it asks for one."""
    reg, repo, _, _ = updates.split_ref(ref)
    url, headers = f"https://{reg}/v2/{repo}/{path}", {"Accept": accept, "User-Agent": "binarystar-upgrades"}
    for _ in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
                return r.headers.get("Content-Type", "").split(";")[0], r.read()
        except urllib.error.HTTPError as e:
            auth = e.headers.get("WWW-Authenticate", "")
            if e.code != 401 or not auth.startswith("Bearer") or "Authorization" in headers:
                raise
            p = dict(re.findall(r'(\w+)="([^"]*)"', auth))
            q = urllib.parse.urlencode({k: v for k, v in (("service", p.get("service")), ("scope", p.get("scope"))) if v})
            tok = json.loads(http(f"{p['realm']}?{q}"))
            headers["Authorization"] = "Bearer " + (tok.get("token") or tok.get("access_token"))
    raise RuntimeError("registry refused")


def remote_labels(ref, cache):
    """The labels of the build a pull would bring (its version, source and revision), read from the
    registry without pulling: this platform's manifest, then its config. Cached by digest."""
    hit = (read_json(UPSTREAM, {}) or {}).get(ref) or {}
    digest = hit.get("platform") or hit.get("digest")
    if not digest:
        return {}
    key = f"labels {ref} {digest}"
    if key not in cache:
        accept = ", ".join(updates.INDEX_TYPES + updates.MANIFEST_TYPES)
        kind, body = registry(ref, f"manifests/{digest}", accept)
        if kind in updates.INDEX_TYPES:
            plat = updates.platform().split("/", 1)
            m = next((m for m in json.loads(body).get("manifests", []) if (m.get("platform") or {}).get("os") == plat[0]
                      and (m.get("platform") or {}).get("architecture") == plat[1]), None)
            if not m:
                return {}
            kind, body = registry(ref, f"manifests/{m['digest']}", accept)
        cfg = json.loads(body)["config"]["digest"]
        cache[key] = (json.loads(registry(ref, f"blobs/{cfg}", "*/*")[1]).get("config") or {}).get("Labels") or {}
    return cache[key]


def rebuilds(cache):
    """Rebuild items: one per image, with the containers it would restart and what it leaves alone."""
    flags = found()
    cs = inspect(list(flags))
    by_ref = {}
    for name, kind in sorted(flags.items()):
        c = cs.get(name)
        if not c:
            continue
        ref, labels = c["Config"]["Image"], c["Config"].get("Labels") or {}
        project, service = labels.get("com.docker.compose.project", ""), labels.get("com.docker.compose.service", "")
        it = by_ref.setdefault(ref, {"id": "rebuild:" + ref, "kind": "rebuild", "dep": ref.split("@")[0], "ref": ref,
                                     "containers": [], "left": [], "pull": False, "box": BOX})
        if "@sha256:" in ref:
            it["left"].append(f"{name}: pinned by digest, so Renovate proposes it (see its pending row)")
        elif project == "llm":
            it["left"].append(f"{name}: the model server, which make up restarts while the box is idle")
        elif project not in PROJECTS or not service or not labels.get("com.docker.compose.project.config_files"):
            it["left"].append(f"{name}: not started by compose here")
        else:
            it["containers"].append([name, project, service])
            it["pull"] |= kind == "newer"
    out = []
    for ref, it in by_ref.items():
        if not it["containers"]:
            continue              # nothing the button may do: the row would only confuse
        now = image_labels(ref)
        new = {}
        if it["pull"]:
            try:
                new = remote_labels(ref, cache)
            except Exception as e:
                it["error"] = f"registry: {str(e)[:100]}"
        tag = updates.split_ref(ref)[2]
        it.update(name=ref.split("/")[-1].split(":")[0], tag=tag,
                  frm=now.get("org.opencontainers.image.version") or "", to=new.get("org.opencontainers.image.version") or "",
                  source=now.get("org.opencontainers.image.source") or new.get("org.opencontainers.image.source") or "",
                  revs=[now.get("org.opencontainers.image.revision") or "", new.get("org.opencontainers.image.revision") or ""],
                  stage="newer build of its tag" if it["pull"] else "already on the box, not yet in use",
                  restarts=", ".join(n for n, _, _ in it["containers"]) + (" (the hub last)" if any(p == "hub" for _, p, _ in it["containers"]) else ""),
                  action="upgrade")
        if not it["pull"]:
            it["to"] = it["frm"]
        out.append(it)
    return out


# ------------------------------------------------------------------ what there is: Renovate

def dashboard():
    """The Dependency Dashboard issue: {section: [(branch, title, pr, ticked)]}, {dep: [(file, current,
    [the versions Renovate offers for it])]}, its link and its number."""
    # Known by its sections: the header is this repo's own text, and once every update has a pull
    # request no approve- or unschedule-branch box is left.
    issue = next((i for i in gh(f"repos/{GITHUB}/issues?state=open&creator=github-actions%5Bbot%5D&per_page=20")
                  if any(k in (i.get("body") or "") for k in ("Dependency Dashboard", "## Detected Dependencies",
                                                               "approve-branch", "unschedule-branch"))), None)
    if not issue:
        return {}, {}, "", 0
    body, section, items, deps, file = issue["body"], "", {}, {}, ""
    for line in body.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        m = re.match(r"^ - \[([ x])\] <!-- [a-z-]+-branch=(\S+) -->(.*)$", line)
        if m:
            title, pr = m.group(3), None
            p = re.match(r"^\[(.*?)\]\(\.\./pull/(\d+)\)(.*)$", title)   # a group lists its images after the link
            if p:
                title, pr = p.group(1) + p.group(3), int(p.group(2))
            items.setdefault(section, []).append((m.group(2), title, pr, m.group(1) == "x"))
            continue
        f = re.match(r"^<details><summary>(\S+) \(\d+\)</summary>", line)
        if f:
            file = f.group(1)
            continue
        d = re.match(r"^ - `(\S+) ([^`]+)`(?: → \[Updates: (.*)\])?", line)
        if d and section == "Detected Dependencies":
            deps.setdefault(d.group(1), []).append((file, d.group(2), re.findall(r"`([^`]+)`", d.group(3) or "")))
    return items, deps, issue["html_url"], issue["number"]


STAGES = {"Pending Approval": ("approval", "waits for your approval on the dashboard"),
          "Awaiting Schedule": ("schedule", "due Monday; tick it on the dashboard to get it now"),
          "Pending Status Checks": ("checks", "Renovate is still checking it"),
          "Open": ("pr", "pull request open: review and merge it")}


def pending(dash):
    items, deps, url, number = dash
    out = []
    for section, rows in items.items():
        if section not in STAGES:
            continue
        wait, stage = STAGES[section]
        for branch, title, pr, ticked in rows:
            m = re.search(r"update (?:dependency )?(\S+?)(?::\S+)? (?:docker tag |docker digest )?to v?(\S+)", title)
            names = re.findall(r"`([^`]+)`", title)
            dep, to = (m.group(1), m.group(2)) if m else ((names or [""])[0], "")
            have = deps.get(dep) or next((v for k, v in deps.items() if k.endswith("/" + dep) or dep.endswith("/" + k)), [])
            # One name can be pinned at several versions (python 3.15-alpine in compose files, 3.12-slim
            # for ComfyUI): keep the places this update moves, those Renovate offers the new version.
            # A new build of the same tag (Updates: `3.15-alpine` for 3.15-alpine@sha256:...) moves nothing.
            moves = [h for h in have if to and any(u != h[1].split("@")[0] and ver(u) == ver(to) for u in h[2])]
            if moves and "digest" not in title:
                have = moves
                to = next(u for u in moves[0][2] if u != moves[0][1].split("@")[0] and ver(u) == ver(to))
            files = sorted({f for f, *_ in have} | {f for n in names for f, *_ in deps.get(n, [])})
            frm = next((cur for _, cur, _ in have), "")
            frm = frm.split("@")[0] if "digest" not in title else (re.search(r"sha256:([0-9a-f]{7})", frm) or [None, ""])[1]
            tag = re.search(r"\S+:(\S+) docker digest", title)
            out.append({"id": "pending:" + branch, "kind": "pending", "dep": dep, "name": dep.split("/")[-1],
                        "tag": tag.group(1) if tag else "",
                        "frm": frm, "to": to, "stage": stage, "wait": wait, "files": files, "title": title,
                        "url": f"https://github.com/{GITHUB}/pull/{pr}" if pr else url, "pr": pr,
                        "group": names if len(names) > 1 else [], "digest": "digest" in title or "pin dependencies" in title,
                        "issue": number})
            if wait in ("approval", "schedule"):
                if ticked:      # approved: Renovate opens the pull request at its next run
                    out[-1].update(wait="approved", stage="approved: Renovate is opening its pull request")
                elif token():
                    out[-1]["action"] = "approve"   # the hub's button ticks it and runs Renovate now
            if len(names) > 1 and not m:
                out[-1].update(name="new builds of " + ", ".join(n.split("/")[-1] for n in names), frm="", to="")
    return out


# ------------------------------------------------------------------ what there is: merged, not deployed

def mirror():
    if not (MIRROR / "HEAD").exists():
        STATE.mkdir(parents=True, exist_ok=True)
        rc, _, err = sh("git", "clone", "-q", "--bare", f"https://github.com/{GITHUB}.git", str(MIRROR), timeout=300)
        if rc != 0:
            raise RuntimeError("git clone: " + err.strip()[-160:])
    rc, _, err = git("fetch", "-q", "origin", "+refs/heads/main:refs/heads/main", timeout=300)
    if rc != 0:
        raise RuntimeError("git fetch: " + err.strip()[-160:])


def blob(path):
    p = REPO / path
    if not p.is_file():
        return None
    rc, out, _ = sh("git", "hash-object", str(p))
    return out.strip() if rc == 0 else None


def history(path):
    """[(commit, blob or None)] of a file on main, newest first."""
    rc, out, _ = git("log", "--format=%H", "main", "--", path)
    hist = []
    for h in out.split():
        rc, b, _ = git("rev-parse", "-q", "--verify", f"{h}:{path}")
        hist.append((h, b.strip() if rc == 0 else None))
    return hist


def has_change(commit, path):
    """Whether a file edited on the box already has a commit's change: every line the commit added is
    there, and no line it removed (and didn't add back) is."""
    rc, diff, _ = git("show", "--format=", "-U0", commit, "--", path)
    try:
        mine = set((REPO / path).read_text().splitlines())
    except (OSError, UnicodeDecodeError):
        return False
    plus = {l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")}
    minus = {l[1:] for l in diff.splitlines() if l.startswith("-") and not l.startswith("---")} - plus
    return rc == 0 and plus <= mine and not (minus & mine)


def env_values(text):
    return dict(l.split("=", 1) for l in text.splitlines() if "=" in l and not l.lstrip().startswith("#"))


def pins(commit):
    """The .env.example pins a commit moved: {key: (old, new)}."""
    rc, a, _ = git("show", f"{commit}^:.env.example")
    rc2, b, _ = git("show", f"{commit}:.env.example")
    if rc or rc2:
        return {}
    old, new = env_values(a), env_values(b)
    return {k: (old.get(k, ""), v) for k, v in new.items() if old.get(k) != v}


def pin_history(key):
    rc, out, _ = git("log", "-p", "--format=", "main", "--", ".env.example")
    return set(re.findall(rf"^[-+ ]{re.escape(key)}=(.*)$", out, re.M))


def pin_order(key):
    """When main last set each value of a .env.example pin: {value: n}, higher is later."""
    rc, out, _ = git("log", "-p", "--reverse", "--format=", "main", "--", ".env.example")
    return {v: n for n, v in enumerate(re.findall(rf"^\+{re.escape(key)}=(.*)$", out, re.M))}


def deploys():
    """Renovate changes merged on main in the last 60 days that this box doesn't have."""
    rc, out, _ = git("log", "main", "--since=60.days", "--format=%H%x1f%an%x1f%s%x1f%ct")
    env = env_values((REPO / ".env").read_text()) if (REPO / ".env").exists() else {}
    head = git("rev-parse", "main")[1].strip()
    items = []
    for line in out.splitlines():
        c, author, subject, when = line.split("\x1f")
        if author not in RENOVATE or not subject.startswith("chore(deps)"):
            continue
        rc, names, _ = git("diff-tree", "--no-commit-id", "--name-only", "-r", c)
        missing, edited, also = files_without(c, [f for f in names.split() if not NOT_ON_BOX.match(f)])
        env_todo, env_bad = env_without(c, env)
        if missing or edited or env_todo or env_bad:
            items.append(deploy_item(c, head, subject, int(when), missing, edited, also, env_todo, env_bad))
    return items


def files_without(c, files):
    """Of these files, which commit c changed: those this box lacks the change in (written as on main, they
    also bring the commits since: also), and those edited on the box, not a committed version."""
    missing, edited, also = [], [], {}
    for f in files:
        hist, mine = history(f), blob(f)
        pos = next((i for i, (h, _) in enumerate(hist) if h == c), None)
        if pos is None:
            continue
        at = next((i for i, (_, b) in enumerate(hist) if b == mine), None)
        if at is not None and at <= pos:
            continue                                  # this change, or a later one, is here
        if at is None:
            if not has_change(c, f):
                edited.append(f)                      # not a committed version: edited on the box
        else:
            missing.append(f)
            for h, _ in hist[:at]:
                if h != c:
                    also[h] = git("log", "-1", "--format=%s", h)[1].strip()
    return missing, edited, sorted(set(also.values()))


def env_without(c, env):
    """The pins commit c moved in .env.example that this box's .env doesn't have yet: {key: [its value, main's]},
    and the keys whose value in .env the repo never had (set by hand, so left to the person)."""
    todo, bad = {}, []
    for k, (old, new) in pins(c).items():
        want = env_values(git("show", "main:.env.example")[1]).get(k, new)
        order = pin_order(k)
        if k not in env or env[k] == want or order.get(env[k], -1) >= order.get(new, len(order)):
            continue                                  # this change, or a later one, is in .env
        if env[k] in pin_history(k):
            todo[k] = [env[k], want]
        else:
            bad.append(k)
    return todo, bad


def deploy_item(c, head, subject, when, missing, edited, also, env_todo, env_bad):
    """The Deploy row for commit c."""
    m = re.search(r"update (?:dependency )?(\S+?)(?::\S+)? (?:docker tag |docker digest )?to v?(\S+?)(?:,| \(|$)", subject)
    pr = re.search(r"\(#(\d+)\)$", subject)
    dep = m.group(1) if m else subject
    blocked = [f"{f} was edited on this box: copy it by hand" for f in edited] + \
              [f"{k} in .env is not a value the repo ever had: set it by hand" for k in env_bad]
    it = {"id": "deploy:" + c[:12], "kind": "deploy", "commit": c, "head": head, "box": BOX,
          "dep": dep, "name": dep.split("/")[-1], "frm": version_before(c, subject, dep.split("/")[-1]),
          "to": m.group(2) if m else "", "title": subject, "when": when,
          "files": missing, "edited": edited, "env_bad": env_bad, "env": env_todo, "also": also, "blocked": blocked,
          "stage": "merged on GitHub, not deployed here",
          "url": f"https://github.com/{GITHUB}/pull/{pr.group(1)}" if pr else f"https://github.com/{GITHUB}/commit/{c}",
          "action": None if blocked else "deploy"}
    if "docker digest" in subject:   # a new build of the same tag
        it["digest"], it["tag"] = True, (re.search(r":(\S+) docker digest", subject) or [None, ""])[1]
    return it


def version_before(c, subject, name):
    """The version commit c moves from: its .env.example pin's old value, the old digest of a new build of
    the same tag, or the version on the line it removed from a compose file or Dockerfile."""
    frm = ""
    for k, (old, new) in pins(c).items():
        old = old.split("@")[0]
        frm = frm or (old.rsplit(":", 1)[-1] if ":" in old else old)
    if "docker digest" in subject:
        old = re.search(r"^-.*@sha256:([0-9a-f]{7})", git("show", "--format=", c)[1], re.M)
        frm = old.group(1) if old else ""
    if not frm:
        for line in git("show", "--format=", c)[1].splitlines():
            if line.startswith("-") and not line.startswith("---") and name in line:
                v = re.search(rf"{re.escape(name)}[:=@ ]v?([\w.-]+)", line)
                if v:
                    return v.group(1)
    return frm


# ------------------------------------------------------------------ what each would restart

def here(project):
    rc, out, _ = sh("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}")
    return rc == 0 and bool(out.strip())


def targets(files, env_keys=()):
    """The make targets a change to these files needs on this box: [(target, what it restarts)]."""
    out = []
    def add(t, what):
        if t not in [x for x, _ in out]:
            out.append((t, what))
    keys = set(env_keys)
    for f in files:
        if f == ".env.example" and not keys:
            continue
        if f.startswith("llm/"):
            add("up", "model server: every model unloads (make up)")
        elif f.startswith("gateway/") and here("gateway"):
            add("gateway", "chat page services that changed (make gateway)")
        elif f.startswith("ops/"):
            if here("ops") and (REPO / "ops").exists():
                if f.startswith("ops/grafana") or f == "ops/prometheus.yml" or f == "ops/compose.yaml":
                    if inspect(["prometheus"]):
                        add("monitor", "Prometheus, Grafana (make monitor)")
                add("node", "metrics exporters (make node)")
        elif f.startswith("hub/"):
            add("hub", "hub: a few seconds (make hub)")
        elif f.startswith("models/"):
            add("fetcher", "Models page (make fetcher)")
    for k in keys:              # a pin in .env: whatever reads it
        rc, out_, _ = sh("grep", "-rlE", rf"\$\{{{k}\b|\$\({k}\)", "llm", "gateway", "ops", "hub", "models", "Makefile")
        for f in out_.split():
            for t in targets([f]):
                add(*t)
    return out


# ------------------------------------------------------------------ how safe

def source(item):
    dep = item.get("dep", "")
    if item.get("source"):
        m = re.search(r"github\.com/([\w.-]+/[\w.-]+)", item["source"])
        if m:
            return m.group(1).removesuffix(".git")
    base = dep.split("@")[0].rsplit(":", 1)[0] if ":" in dep.split("/")[-1] else dep.split("@")[0]
    if base in SOURCES:
        return SOURCES[base]
    if base.startswith("ghcr.io/"):
        return "/".join(base.split("/")[1:3])
    if re.fullmatch(r"[\w.-]+/[\w.-]+", base) and not base.startswith(("docker.io", "quay.io")):
        return base
    if base.startswith("docker.io/"):
        return "/".join(base.split("/")[1:3])
    return None


def notes(repo, frm, to, revs, cache):
    """Release notes after frm up to to: (text, url). GitHub releases, else CHANGELOG.md, else the
    commits between two builds' revisions."""
    key = f"notes {repo} {frm} {to} {'..'.join(revs or [])}"
    if key in cache:
        return cache[key]
    text, url = "", ""
    a, b = ver(frm), ver(to)
    try:
        rel = gh(f"repos/{repo}/releases?per_page=60")
    except Exception:
        rel = []
    if rel and b:
        keep = [r for r in rel if (not r.get("prerelease") or ver(r["tag_name"]) == b)
                and (a < ver(r["tag_name"]) <= b if a else ver(r["tag_name"]) == b)]
        keep.sort(key=lambda r: ver(r["tag_name"]))
        text = "\n\n".join(f"## {r['tag_name']}\n{r.get('body') or ''}" for r in keep)
        url = next((r["html_url"] for r in keep if ver(r["tag_name"]) == b), "")
    if not text and b and not rel:
        for name in ("CHANGELOG.md", "CHANGES.md"):
            try:
                cl = http(f"https://raw.githubusercontent.com/{repo}/HEAD/{name}")
            except Exception:
                continue
            parts = re.split(r"(?m)^(?=##? \[?v?\d)", cl)
            keep = [p for p in parts if ver(p.split("\n", 1)[0]) and (a < ver(p.split("\n", 1)[0]) <= b if a else ver(p.split("\n", 1)[0]) == b)]
            text, url = "\n".join(keep), f"https://github.com/{repo}/blob/HEAD/{name}"
            break
    if not text and revs and all(revs) and revs[0] != revs[1]:
        try:
            cmp = gh(f"repos/{repo}/compare/{revs[0]}...{revs[1]}")
            text = "\n".join("- " + c["commit"]["message"].split("\n")[0] for c in cmp.get("commits", []))
            url = cmp.get("html_url", "")
        except Exception:
            pass
    cache[key] = [text[:40000], url]
    return cache[key]


def usage(dep):
    """The lines of this repo that use a dependency, for the helper model: what an upgrade could break."""
    name = dep.split("@")[0].split("/")[-1].split(":")[0]
    terms = [name] + TERMS.get(name, [])
    pat = re.compile("|".join(re.escape(t) for t in terms), re.I)
    out, flags, keys, size = [], set(), set(), 0
    paths = [REPO / "Makefile", REPO / ".env.example"] + [p for d in ("llm", "gateway", "ops", "hub", "models", "host")
                                                         for p in sorted((REPO / d).rglob("*")) if "state" not in p.parts]
    for p in paths:
        rel = p.relative_to(REPO).as_posix()
        if (not p.is_file() or p.name == ".env" or NOT_ON_BOX.match(rel) or "/state/" in rel or rel.startswith(("ops/textfile", "shelf/"))
                or p.suffix not in (".yaml", ".yml", ".py", ".sh", ".toml", ".json", "") or p.stat().st_size > 400_000):
            continue
        if p.suffix == "" and not (p.name.startswith(("Dockerfile", "Makefile")) or p.name == ".env.example"):
            continue
        try:
            lines = p.read_text().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        hits = [i for i, l in enumerate(lines) if pat.search(l)]
        if not hits:
            continue
        if rel.startswith("llm/config/"):      # model configs: which options they use, not every model
            text = "\n".join(lines)
            flags |= set(re.findall(r"(?<![\w-])(--?[a-zA-Z][\w-]*)", text))
            keys |= set(re.findall(r"(?m)^\s*([a-zA-Z_][\w-]*):", text))
            continue
        for i in hits[:6]:
            chunk = "\n".join(lines[max(0, i - 4): i + 5])
            if size + len(chunk) > 7000:
                break
            out.append(f"--- {rel}:{i + 1}\n{chunk}")
            size += len(chunk)
    if flags or keys:
        out.append(f"--- llm/config/*.yaml use these keys: {' '.join(sorted(keys))}\n"
                   f"and these command-line options: {' '.join(sorted(flags))}")
    return "\n".join(out)[:9000]


def used_names(use):
    """The names in those lines specific enough to find in release notes: options (--ctx-size),
    variables (HALOGEN_CTX), camelCase and snake_case keys (apiKeys, scrape_interval)."""
    names = set(re.findall(r"(?<![\w-])--[a-zA-Z][\w.-]{2,}", use))
    names |= set(re.findall(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]{2,}\b", use))
    names |= set(re.findall(r"\b[a-z]+[A-Z]\w*\b", use))
    names |= {n for n in re.findall(r"\b[a-z]+_[a-z_]{3,}\b", use) if len(n) >= 8}
    return names


def touches(line, names):
    """The names a line of release notes mentions."""
    return sorted(n for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", line))


def quotes(text):
    """The lines of release notes worth quoting: those with the words, and under a heading with them
    (Breaking Changes), its first few items."""
    lines, out = text.splitlines(), []
    for i, l in enumerate(lines):
        if not WORDS.search(l):
            continue
        out.append(l.strip())
        if l.lstrip().startswith("#"):
            out += [x.strip() for x in lines[i + 1:i + 8] if x.strip() and not x.lstrip().startswith("#")][:4]
    return list(dict.fromkeys(out))


def ask_helper(dep, frm, to, text, use, cache):
    key = "model " + hashlib.sha256(f"{dep} {frm} {to}\n{text}\n{use}".encode()).hexdigest()[:24]
    if key in cache:
        return cache[key]
    hits = quotes(text)[:30]
    prompt = (f"A home lab runs {dep}. It is about to upgrade from {frm or 'its current build'} to {to or 'the newest build'}.\n\n"
              f"How the lab uses it (lines from its config files):\n{use or '(no lines found)'}\n\n"
              f"Lines of the release notes that mention breaking, removed, renamed or deprecated things:\n"
              + ("\n".join(hits) or "(none)") + f"\n\nThe release notes:\n{text[:14000]}\n\n"
              "Does anything in these notes change or stop something the lab's lines use? Reply with JSON only: "
              '{"verdict": "safe" | "check" | "breaking", "affects_us": "one short sentence"}. '
              "breaking: a change that stops something shown in the lab's lines from working. check: a change "
              "near something the lab uses, worth a look before upgrading. safe: nothing in the notes touches "
              "what the lab uses. affects_us is a full sentence that names the option or feature, for example "
              "'The --foo option the lab passes is renamed to --bar.' or 'Nothing here touches what the lab uses.'")
    body = json.dumps({"model": HELPER_MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
                       "max_tokens": 200, "response_format": {"type": "json_object"}}).encode()
    try:
        r = json.loads(http(HELPER, data=body, headers={"Content-Type": "application/json"}, timeout=180))
        ans = json.loads(r["choices"][0]["message"]["content"])
        res = {"verdict": ans.get("verdict") if ans.get("verdict") in ORDER else "check",
               "affects": str(ans.get("affects_us") or "")[:240]}
    except Exception as e:
        return {"verdict": None, "affects": f"the helper model didn't answer ({str(e)[:80]})"}
    cache[key] = res
    return res


def fits(fn, pkg, v, py):
    """Whether a file in a package index is pkg v for CPython py (3, 15) on x86-64 Linux: a wheel
    {name}-{version}[-{build}]-{python}-{abi}-{platform}.whl, or a source archive (it may build)."""
    norm = lambda s: re.sub(r"[-_.]+", "_", s).lower()  # noqa: E731
    if fn.endswith(".tar.gz"):
        name, _, version = fn[:-7].rpartition("-")
        return norm(name) == norm(pkg) and version == v
    parts = fn[:-4].split("-")
    if len(parts) < 5 or norm(parts[0]) != norm(pkg) or parts[1] != v:
        return False
    pys, abi, plat = parts[-3].split("."), parts[-2], parts[-1]
    cp = f"cp{py[0]}{py[1]}"
    for p in pys:
        m = re.fullmatch(r"cp(\d)(\d+)", p)
        if p == cp or (p in ("py3", f"py{py[0]}") and abi == "none") or \
           (abi == "abi3" and m and (int(m.group(1)), int(m.group(2))) <= tuple(py)):
            return plat == "any" or ("linux" in plat and "x86_64" in plat)
    return False


def python_jump(item, worse, cache):
    """A new Python version under a Dockerfile: each package it pins with == must have a build for it
    in the index it installs from, or the image no longer builds (ComfyUI's PyTorch, say)."""
    py = ver(item.get("to"))[:2]
    if len(py) < 2:
        return worse("check", "a new Python version: every package installed on it must support it")
    tag, missing, checked = f"cp{py[0]}{py[1]}", [], 0
    for f in item.get("files", []):
        try:
            text = (REPO / f).read_text()
        except OSError:
            continue
        args = dict(re.findall(r"(?m)^ARG (\w+)=(\S+)", text))
        text = re.sub(r"\$\{(\w+)\}", lambda m: args.get(m.group(1), m.group(0)), text.replace("\\\n", " "))
        for cmd in re.findall(r"(?m)^RUN (.*)$", text):
            if "pip install" not in cmd:
                continue
            idx = re.search(r"--index-url[ =](\S+)", cmd)
            base = (idx.group(1) if idx else "https://pypi.org/simple").rstrip("/")
            for pkg, v in re.findall(r"(?<![\w.-])([A-Za-z][\w.-]*)==([\w.+!-]+)", cmd):
                checked += 1
                key = f"wheel {base} {pkg} {v} {tag}"
                if key not in cache:
                    try:
                        page = urllib.parse.unquote(http(f"{base}/{re.sub(r'[-_.]+', '-', pkg).lower()}/", timeout=60))
                    except Exception:
                        continue        # unknown: the reason below still says to check
                    cache[key] = any(fits(fn, pkg, v, py) for fn in set(re.findall(r"[\w.+!-]+\.(?:whl|tar\.gz)", page)))
                if not cache[key]:
                    missing.append(f"{pkg} {v}")
    if missing:
        worse("breaking", f"Python {py[0]}.{py[1]} has no build of {', '.join(missing[:4])}: the image would not build")
    else:
        worse("check", f"a new Python version ({item.get('frm')} → {item.get('to')}): "
              + (f"the {checked} pinned package(s) have builds for it, the rest resolve at build time" if checked
                 else "every package installed on it must support it"))


class Verdict:
    """The reasons for an item's verdict and the worst of them: safe, check or breaking."""
    def __init__(self):
        self.verdict, self.why, self.level = "safe", [], {}

    def worse(self, v, reason):
        """A reason that makes it at least v."""
        self.why.append(reason)
        self.level[reason] = ORDER[v]
        if ORDER[v] > ORDER[self.verdict]:
            self.verdict = v

    def note(self, reason):
        """A reason that changes nothing, shown with the rest."""
        self.why.append(reason)

    def reasons(self):
        """The worst reasons first: the hub's row shows the first one, the rest on hover."""
        return sorted(self.why, key=lambda w: -self.level.get(w, 0))


def jump_of(item):
    """How big a step the item is: restart (an image already on the box, not yet in use), rebuild, patch,
    minor, major or update."""
    if item["kind"] == "rebuild":
        return jump(item.get("frm"), item.get("to")) if item.get("pull") else "restart"
    return "rebuild" if item.get("digest") else jump(item.get("frm"), item.get("to"))


def judge(item, cache):
    """Fill in the item's jump, notes link, quoted lines, the helper's reading and the verdict."""
    v = Verdict()
    worse = v.worse
    j = item["jump"] = jump_of(item)
    if j == "major":
        worse("check", "a major version" + (" (before 1.0 a minor one counts)" if ver(item.get("to"))[:1] == (0,) else "") + ": it may change behaviour")
    repo = source(item)
    text, url = ("", "")
    revs = item.get("revs") or []
    if not all(revs):          # builds that name their commit in the version: 2026.12.12-01a122555
        revs = [(re.search(r"[-+.]g?([0-9a-f]{7,40})$", v or "") or [None, ""])[1] for v in (item.get("frm"), item.get("to"))]
    if j == "rebuild" and item["kind"] != "rebuild":
        repo = None            # a new digest of the same tag: no version to look up
    if j not in ("restart",) and repo:
        text, url = notes(repo, item.get("frm", ""), item.get("to", ""), revs, cache)
    item["notes_url"], item["repo"] = url, repo or ""
    hits = [l[:200] for l in quotes(text)]
    item["hits"] = hits[:8]
    if j == "restart":
        pass
    elif not text:
        floating = item.get("tag") in FLOATING
        if j == "rebuild" and not floating:
            v.note(f"a new build of the same {item.get('tag') or 'version'} tag (usually system package fixes)")
        elif not floating:
            worse("check", "no release notes found" + (f" for {repo}" if repo else ""))
    if any(e in item.get("dep", "") for e in ENGINES):
        worse("check", "a model engine: benchmark it, and re-measure each model's memory and capabilities (AGENTS.md)")
    if item.get("dep", "").split("/")[-1] == "python" and j in ("minor", "major"):
        python_jump(item, worse, cache)
    if j != "restart" and (text or hits):
        use = usage(item.get("dep", ""))
        h = ask_helper(item.get("dep", ""), item.get("frm", ""), item.get("to", ""), text, use, cache)
        item["affects"] = h["affects"] if len(h["affects"]) > 12 else ""
        if h["verdict"] == "breaking":
            worse("breaking", "the helper model reads a breaking change for how the lab uses it")
        elif h["verdict"] == "check":
            worse("check", "the helper model suggests a look")
        # A word like "removed" in the notes counts only when it is about something the lab uses: a
        # line naming one of its options or keys, or the helper model's reading. Else it is noted.
        words = ", ".join(sorted({m.group(0).lower() for l in hits for m in [WORDS.search(l)] if m}))
        near = sorted({n for l in hits for n in touches(l, used_names(use))})
        if not hits:
            pass
        elif h["verdict"] is None:
            if any(re.search(r"breaking", l, re.I) for l in hits):
                worse("breaking", "the notes list breaking changes, and the helper model couldn't read them")
            else:
                worse("check", f"the notes mention: {words}, and the helper model couldn't read them")
        elif near:
            worse("check", f"the notes mention {words} beside what the lab uses: {', '.join(near[:6])}")
        elif any(re.search(r"breaking", l, re.I) for l in hits) and h["verdict"] == "safe":
            worse("check", "the notes list breaking changes; the helper model reads none that touch the lab: a quick look")
        elif h["verdict"] == "safe":
            v.note(f"the notes mention {words}, about nothing the lab uses (the lab's lines and the helper model agree)")
    if item["kind"] == "deploy" and item.get("also"):
        worse("check", f"deploying also brings {len(item['also'])} other committed change(s) to these files")
    if item.get("tag") in FLOATING and j != "restart":
        worse("check", f"a floating {item['tag']} tag: whatever upstream changed since the last build")
    item["verdict"], item["why"] = v.verdict, v.reasons()


# ------------------------------------------------------------------ the list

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
        return log("no list yet: sudo ./host/upgrades.py scan")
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


# ------------------------------------------------------------------ doing it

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


# ------------------------------------------------------------------ units

UNITS = {
    "bstar-upgrades.service": """[Unit]
Description=Binary Star: an upgrade from the hub's button (host/upgrades.py run)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=3h
ImportCredential=bstar-github-token
ExecStart=/usr/bin/python3 {script} run
""",
    "bstar-upgrades.path": """[Unit]
Description=Binary Star: watch the hub's upgrade buttons (gateway/state/upgrade)

[Path]
PathChanged={ask}
Unit=bstar-upgrades.service

[Install]
WantedBy=paths.target
""",
    "bstar-upgrades-scan.service": """[Unit]
Description=Binary Star: list the upgrades waiting, with verdicts (host/upgrades.py scan)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
Nice=10
TimeoutStartSec=1h
ImportCredential=bstar-github-token
ExecStart=/usr/bin/python3 {script} scan
""",
    "bstar-upgrades-scan.timer": """[Unit]
Description=Binary Star: list the upgrades waiting every 6 hours

[Timer]
OnBootSec=10min
OnCalendar=*-*-* 00/6:20
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
""",
    "bstar-upgrades-poll.service": """[Unit]
Description=Binary Star: list the upgrades again when a Renovate change is merged (host/upgrades.py poll)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
Nice=10
TimeoutStartSec=1h
ImportCredential=bstar-github-token
ExecStart=/usr/bin/python3 {script} poll
""",
    "bstar-upgrades-poll.timer": """[Unit]
Description=Binary Star: look for merged Renovate changes every 5 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
""",
}


def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")


def install():
    need_root()
    ASK.parent.mkdir(parents=True, exist_ok=True)
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve(), ask=ASK))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-upgrades.path", "bstar-upgrades-scan.timer", "bstar-upgrades-poll.timer"],
                   check=True)
    subprocess.run(["systemctl", "start", "--no-block", "bstar-upgrades-scan.service"], check=True)
    log("installed: the hub's upgrade buttons work on this box, and the list is made every 6 hours (the first now)"
        " and within 5 minutes of a merged Renovate change; see: journalctl -u bstar-upgrades -u bstar-upgrades-scan"
        " -u bstar-upgrades-poll")


def save_token():
    """make github-token: read the token from the terminal or stdin (never an argument, so it stays out
    of the shell's history and the process list), check it with GitHub, and keep it encrypted with this
    box's TPM and host key in /etc/credstore.encrypted (root only). --remove deletes it."""
    need_root()
    if "--remove" in sys.argv:
        CRED_FILE.unlink(missing_ok=True)
        return log("removed: Approve opens Renovate's dashboard again")
    tok = (getpass.getpass("GitHub token (it isn't shown): ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
    if not re.fullmatch(r"github_pat_\w{40,}", tok):
        sys.exit("that isn't a fine-grained GitHub token (github_pat_...): nothing saved")
    global _TOKEN
    _TOKEN = tok
    try:
        repo = gh(f"repos/{GITHUB}")
        gh(f"repos/{GITHUB}/actions/workflows/renovate.yml")
    except urllib.error.HTTPError as e:
        sys.exit(f"GitHub refused it ({e.code} {e.reason}): it needs this repo, Issues and Actions: nothing saved")
    if repo.get("full_name") != GITHUB:
        sys.exit("the token doesn't reach this repo: nothing saved")
    CRED_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    r = subprocess.run(["systemd-creds", "encrypt", f"--name={CRED}", "--with-key=auto", "-", str(CRED_FILE)],
                       input=tok.encode(), capture_output=True)
    if r.returncode != 0:
        sys.exit("systemd-creds encrypt failed: " + r.stderr.decode()[-200:])
    CRED_FILE.chmod(0o600)
    sealed = "this box's TPM and host key" if sh("systemd-analyze", "has-tpm2")[0] == 0 else "this box's host key"
    log(f"saved, encrypted with {sealed}: {CRED_FILE} (root only). The Approve button works at the next list.")
    sh("systemctl", "start", "--no-block", "bstar-upgrades-scan.service")


def uninstall():
    need_root()
    subprocess.run(["systemctl", "disable", "--now", "bstar-upgrades.path", "bstar-upgrades-scan.timer", "bstar-upgrades-poll.timer"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    log("removed")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "run":
        run(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd in ("list", "scan", "poll", "token", "install", "uninstall"):
        {"list": show, "scan": lambda: scan() and None, "poll": poll, "token": save_token, "install": install,
         "uninstall": uninstall}[cmd]()
    else:
        sys.exit(__doc__)
