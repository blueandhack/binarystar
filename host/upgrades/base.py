"""Where things are, the lab's constants, and the helpers every part uses: commands, git on the mirror,
GitHub, JSON files.
"""
import json
import os
import pathlib
import pwd
import re
import subprocess
import sys
import urllib.request

HOST = pathlib.Path(__file__).resolve().parents[1]     # host/: this package, and the scripts beside it
sys.path.insert(0, str(HOST))
import autoupdate  # noqa: E402  busy(), probes(), restartable(): the nightly updates' quiet moment and checks
import updates  # noqa: E402     split_ref(), the registry's media types

REPO = HOST.parent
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
           "quay.io/docling-project/docling-serve-cpu": "docling-project/docling-serve",
           "@earendil-works/pi-coding-agent": "earendil-works/pi"}
# Words that find the lines of this repo using a dependency, beside its own name.
TERMS = {"stable-diffusion.cpp": ["sd-server", "sd-cli"], "halogen-flash-server": ["HALOGEN_", "halogen-run"],
         "amd-strix-halo-toolboxes": ["llama-server", "LLM_IMAGE"], "gufo-runtime": ["GUFO_", "gufo"],
         "llama-swap": ["llama-swap", "LLAMA_SWAP"], "litellm": ["litellm"]}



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


def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
