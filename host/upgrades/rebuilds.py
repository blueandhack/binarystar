"""What there is, 1: rebuilds. A newer build of an image's tag upstream, or a container still on an older
image than the box has (host/updates.py's hourly check).
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .base import BOX, FOUND, PROJECTS, UPSTREAM, http, read_json, sh, updates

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
