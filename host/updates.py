#!/usr/bin/env python3
"""Binary Star update checks: what on this box is out of date or has a known vulnerability.

Runs as three systemd timers on both boxes (install: sudo ./host/updates.py install, or make updates):

  check   hourly, bstar-updates.timer. Ubuntu updates waiting (security and other), whether a
          reboot is needed, firmware updates, each running container's image against the newest
          build of its tag upstream (looked up every 6 hours, by digest, without pulling), pins in
          .env that differ from .env.example, the versions of the main pieces, and the version of
          the service in each container (PROBES: asked of the service, not read from its image).
          Images compare by this box's platform's manifest (linux/amd64), as Compose does: a
          rebuild that changed only another platform or an attestation is not an update, and needs
          no restart.
  scan    weekly, bstar-vulnscan.timer (Sunday night). Trivy reads every running image and counts
          the vulnerabilities that already have a fix, by severity. Full findings per image go to
          /var/lib/bstar-updates/trivy/. It runs at low CPU and disk priority, so models keep their speed.
  models  daily, bstar-modelcheck.timer. Every model folder on this box against its Hugging Face
          repo, file by file: same size and the same SHA-256 (git's sha1 for small files) as
          upstream, or not. A file that differs is "updated" when upstream changed it after this
          copy was written, "differs" when upstream did not (the copy is not what was downloaded).
          A file upstream doesn't have is "removed" if the repo changed after the copy was
          written, and "foreign" if it didn't (it never was there: it came from another repo).
          A model built on the boxes (local/) is checked against the repo it was published to
          (models/published.json), and shows as "local" if it wasn't published.
          Only weights, configs and tokenizers decide a model's status; a README, licence or
          picture that changed is listed as "docs" and nothing more. It also follows base_model links to the
          original model and records when that last changed. Hashes are cached by size and
          modification time (/var/lib/bstar-updates/model-hashes.json), so only new files are read:
          the first run reads every model once, at idle disk priority. Details per file go to
          /var/lib/bstar-updates/models.json. Nothing is downloaded; the fetcher page replaces a model.

All three write node_exporter textfiles in ops/textfile (bstar_updates.prom, bstar_vulns.prom, bstar_models.prom).
Prometheus scrapes them, Grafana charts them (the "Updates" row) and emails its alerts, and the
hub shows a one-line summary on each box's card. Nothing here installs or changes anything:
Ubuntu's unattended-upgrades installs Ubuntu's updates every day, and host/autoupdate.py installs
Docker's and Tailscale's at night.

  sudo ./host/updates.py install     # the timers; a first check now, a first scan in the background
  sudo ./host/updates.py check       # once, now
  sudo ./host/updates.py scan        # once, now (minutes per image)
  sudo ./host/updates.py models      # once, now (the first run hashes every model: minutes per 100 GB)
  sudo ./host/updates.py status      # what the last check and scan found
  sudo ./host/updates.py uninstall   # remove the timers and their textfiles
"""
import calendar
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
TEXTFILE = REPO / "ops" / "textfile"
STATE = pathlib.Path("/var/lib/bstar-updates")
TRIVY_IMAGE = "aquasec/trivy:0.77.0"
UPSTREAM_EVERY = 6 * 3600          # registry lookups per image: Docker Hub limits anonymous use
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
LOCAL_ONLY = re.compile(r"^binarystar/")   # built on the box (make up / monitor / gateway)
# How to learn the version of the service in a container. An image's version label often names
# what it was built from instead (ubuntu 26.04, fedora 44) or a branch ("main"), and the images
# built here carry their base's labels, so each service is asked itself: a command run in its
# container, its answer read with a pattern. "label" trusts the image's own label (Gluetun's comes
# from the tag it is built from). A container not listed here gives its label only if its image
# comes from a registry; the hub, the exporters and the other parts written here have no version.
PY_VERSION = "import importlib.metadata as m, sys; print(m.version(sys.argv[1]))"
PROBES = {
    "open-webui": (["python3", "-c", "import json; print(json.load(open('/app/package.json'))['version'])"], r"(\S+)"),
    "litellm": (["python3", "-c", PY_VERSION, "litellm"], r"(\S+)"),
    "litellm-db": (["postgres", "--version"], r"PostgreSQL\) (\S+)"),
    "prometheus": (["prometheus", "--version"], r"version (\S+)"),
    "grafana": (["grafana", "--version"], r"version (\S+)"),
    "node-exporter": (["node_exporter", "--version"], r"version (\S+)"),
    "jupyter": (["jupyter", "lab", "--version"], r"(\S+)"),
    "open-terminal": (["python3", "-c", PY_VERSION, "open-terminal"], r"(\S+)"),
    "docling": (["python3", "-c", PY_VERSION, "docling-serve"], r"(\S+)"),
    "kokoro": (["cat", "/app/VERSION"], r"(\S+)"),
    "stt": (["python3", "-c", PY_VERSION, "transcribe-cpp"], r"(\S+)"),
    "playwright": (["node", "-p", "require('/opt/playwright/node_modules/playwright/package.json').version"], r"(\S+)"),
    "tunnel-1": "label", "tunnel-2": "label", "tunnel-3": "label", "tunnel-4": "label", "tunnel-private": "label",
    "vpn-search": (["sh", "-c", ". /etc/os-release; echo $VERSION_ID"], r"(\S+)"),   # the tools' networks: their Alpine
    "vpn-read": (["sh", "-c", ". /etc/os-release; echo $VERSION_ID"], r"(\S+)"),
    "vpn-code": (["sh", "-c", ". /etc/os-release; echo $VERSION_ID"], r"(\S+)"),
}


def sh(*cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", str(e)


class Prom:
    """Metrics in node_exporter's textfile format, written all at once so a scrape never sees half."""

    def __init__(self):
        self.lines, self.seen = [], set()

    def add(self, name, value, labels=None, help_=""):
        if name not in self.seen:
            self.seen.add(name)
            self.lines += [f"# HELP {name} {help_ or name}", f"# TYPE {name} gauge"]
        lab = ""
        if labels:
            esc = lambda v: str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
            lab = "{" + ",".join(f'{k}="{esc(v)}"' for k, v in labels.items()) + "}"
        self.lines.append(f"{name}{lab} {value}")

    def write(self, path):
        TEXTFILE.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("\n".join(self.lines) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)


# ------------------------------------------------------------------ the operating system

def apt(out):
    """Packages apt would upgrade, from its last daily list refresh (no network here)."""
    rc, text, _ = sh("apt-get", "-s", "-o", "Debug::NoLocking=1", "dist-upgrade")
    if rc != 0:
        return
    sec, other = [], []
    for line in text.splitlines():
        # "Inst pkg [old] (new Ubuntu:26.04/resolute-security [amd64])", and for a package others
        # depend on, a trailing " [dependents ...]" (or " []") that must not hide it
        m = re.match(r"^Inst (\S+) .*\(\S+ ([^()]*)\)(?: \[[^\]]*\])?$", line)
        if m:
            (sec if "-security" in m.group(2) else other).append(m.group(1))
    out.add("bstar_apt_upgradable", len(sec), {"kind": "security"}, "Ubuntu packages with an update waiting")
    out.add("bstar_apt_upgradable", len(other), {"kind": "other"})
    for p in sorted(sec)[:40]:
        out.add("bstar_apt_security_package", 1, {"package": p}, "A package whose waiting update is a security fix")


def reboot(out):
    f = pathlib.Path("/var/run/reboot-required")
    out.add("bstar_reboot_required", int(f.exists()), help_="1 while an installed update needs a reboot")
    if f.exists():
        out.add("bstar_reboot_required_since_seconds", int(f.stat().st_mtime))


def firmware(out):
    rc, text, _ = sh("fwupdmgr", "get-upgrades", "--json", "--no-unreported-check", timeout=90)
    try:
        devices = json.loads(text).get("Devices", [])
    except ValueError:
        return                        # fwupd not installed or not answering: no metric, no false zero
    ups = [d for d in devices if d.get("Releases")]
    out.add("bstar_firmware_updates", len(ups), help_="Devices with a firmware update available (fwupd)")
    for d in ups:
        out.add("bstar_firmware_update", 1, {"device": d.get("Name", "?"), "version": d["Releases"][0].get("Version", "?")})


# ------------------------------------------------------------------ containers

def split_ref(ref):
    """docker.io/library/python:3.13-alpine -> (registry, repository, tag, digest)."""
    ref, _, digest = ref.partition("@")
    name, tag = ref, None
    if ":" in ref.rsplit("/", 1)[-1]:
        name, tag = ref.rsplit(":", 1)
    first = name.split("/", 1)[0]
    if "/" in name and ("." in first or ":" in first or first == "localhost"):
        registry, repo = name.split("/", 1)
    else:
        registry, repo = "docker.io", name
    if registry == "docker.io":
        registry = "registry-1.docker.io"
        if "/" not in repo:
            repo = "library/" + repo
    return registry, repo, tag or ("" if digest else "latest"), digest


INDEX_TYPES = ("application/vnd.oci.image.index.v1+json",
               "application/vnd.docker.distribution.manifest.list.v2+json")
MANIFEST_TYPES = ("application/vnd.docker.distribution.manifest.v2+json",
                  "application/vnd.oci.image.manifest.v1+json")


def registry_manifest(ref, reference, method):
    """One request for a manifest of ref's repository: (Docker-Content-Digest, Content-Type, body)."""
    registry, repo, _, _ = split_ref(ref)
    url = f"https://{registry}/v2/{repo}/manifests/{reference}"
    headers = {"Accept": ", ".join(INDEX_TYPES + MANIFEST_TYPES), "User-Agent": "binarystar-updates"}
    for _ in range(2):
        req = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return (r.headers.get("Docker-Content-Digest"), r.headers.get("Content-Type", "").split(";")[0],
                        r.read() if method == "GET" else b"")
        except urllib.error.HTTPError as e:
            auth = e.headers.get("WWW-Authenticate", "")
            if e.code != 401 or not auth.startswith("Bearer") or "Authorization" in headers:
                raise
            p = dict(re.findall(r'(\w+)="([^"]*)"', auth))
            q = urllib.parse.urlencode({k: v for k, v in (("service", p.get("service")), ("scope", p.get("scope"))) if v})
            with urllib.request.urlopen(f"{p['realm']}?{q}", timeout=20) as r:
                tok = json.load(r)
            headers["Authorization"] = "Bearer " + (tok.get("token") or tok.get("access_token"))
    return None, "", b""


def registry_digest(ref):
    """The digest the registry serves for this tag now: a HEAD request, which Docker Hub doesn't count as a pull."""
    tag = split_ref(ref)[2]
    return registry_manifest(ref, tag, "HEAD")[0] if tag else None


def registry_platform_digest(ref, digest, platform):
    """This box's platform's manifest in the image the registry serves as digest: the bits a pull would bring.
    One GET (Docker Hub counts it as a pull), made only when the tag's digest has changed."""
    _, kind, body = registry_manifest(ref, digest, "GET")
    if kind not in INDEX_TYPES:
        return digest                 # a single-platform image is its own manifest
    os_, arch = platform.split("/", 1)
    for m in json.loads(body).get("manifests", []):
        p = m.get("platform") or {}
        if p.get("os") == os_ and p.get("architecture") == arch:
            return m["digest"]
    return None


def platform():
    rc, text, _ = sh("docker", "version", "-f", "{{.Server.Os}}/{{.Server.Arch}}")
    return text.strip() if rc == 0 and "/" in text else "linux/amd64"


def platform_id(image, plat):
    """The digest of this platform's manifest in a local image, which is what a container runs and what
    Compose compares to decide on a restart. The image ID is the digest of the whole index: it changes
    when only another platform or a build attestation does, and the container's bits don't."""
    rc, text, _ = sh("docker", "image", "inspect", "--platform", plat, "-f", "{{.Id}}", image)
    if rc == 0 and text.strip():
        return text.strip()
    rc, text, _ = sh("docker", "image", "inspect", "-f", "{{.Id}}", image)
    return text.strip() if rc == 0 else None


def running():
    rc, ids, _ = sh("docker", "ps", "-q")
    if rc != 0 or not ids.split():
        return []
    rc, text, _ = sh("docker", "inspect", *ids.split())
    return json.loads(text) if rc == 0 else []


def image_info(ref):
    rc, text, _ = sh("docker", "image", "inspect", ref)
    return json.loads(text)[0] if rc == 0 else None


def service_version(name, ref, labels):
    probe = PROBES.get(name)
    if probe == "label" or (probe is None and not LOCAL_ONLY.match(ref)):
        return labels.get("org.opencontainers.image.version", "")
    if probe is None:
        return ""
    rc, text, _ = sh("docker", "exec", name, *probe[0], timeout=30)
    m = re.search(probe[1], text) if rc == 0 else None
    return m.group(1) if m else ""


def containers(out):
    cache_file = STATE / "upstream.json"
    try:
        cache = json.loads(cache_file.read_text())
    except (OSError, ValueError):
        cache = {}
    now, plat = time.time(), platform()
    for c in running():
        name, ref, cid_image = c["Name"].lstrip("/"), c["Config"]["Image"], c["Image"]
        img = image_info(ref)
        labels = (img or {}).get("Config", {}).get("Labels") or {}
        out.add("bstar_container_image_info", 1, {"container": name, "image": ref, "version": service_version(name, ref, labels)},
                "Each running container, its image and the version of the service in it (PROBES)")
        local = platform_id(ref, plat) if img else None
        if img:
            # A container records this platform's manifest, and a rebuild of the same layers moves the
            # tag to a new index around that same manifest; Docker then can't look the old ID up.
            runs = local if cid_image in (img["Id"], local) else platform_id(cid_image, plat)
            out.add("bstar_container_restart_needed", int(local != runs), {"container": name, "image": ref},
                    "1 when a newer image for this tag is already on the box but the container still runs the old one")
        if LOCAL_ONLY.match(ref) or not img:
            continue
        if not split_ref(ref)[2]:
            continue        # pinned by digest alone (Gufo): no tag to compare; Renovate proposes new builds
        mine = {d.split("@", 1)[1] for d in img.get("RepoDigests", []) if "@" in d}
        hit = cache.get(ref)
        if not isinstance(hit, dict) or now - hit["t"] > UPSTREAM_EVERY:
            try:
                hit = {"t": now, "digest": registry_digest(ref)}
            except Exception as e:
                hit = {"t": now, "digest": None, "error": str(e)[:120]}
            cache[ref] = hit
        if hit["digest"] and hit["digest"] not in mine and "platform" not in hit:
            # A new index upstream. Often only another platform or an attestation in it changed, and
            # this box would pull the bits it already runs: compare this platform's manifest.
            try:
                hit["platform"] = registry_platform_digest(ref, hit["digest"], plat)
            except Exception as e:
                hit.update(digest=None, error=str(e)[:120])
        if hit["digest"] is None:
            out.add("bstar_image_check_failed", 1, {"image": ref}, "1 when the registry could not be asked about this image")
            continue
        newer = hit["digest"] not in mine and hit.get("platform") != local
        out.add("bstar_image_outdated", int(newer), {"container": name, "image": ref},
                "1 when the registry has a newer build of this image's tag for this box's platform than the box runs")
    STATE.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache))


# ------------------------------------------------------------------ pins and versions

def env_file(path):
    vals = {}
    try:
        for line in path.read_text().splitlines():
            m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line.strip())
            if m:
                vals[m.group(1)] = m.group(2).strip()
    except OSError:
        pass
    return vals


def pins(out):
    """Versions this box's .env sets differently from the repo's .env.example (which Renovate keeps current)."""
    box, repo = env_file(REPO / ".env"), env_file(REPO / ".env.example")
    for k in sorted(set(box) & set(repo)):
        if re.search(r"_(VERSION|IMAGE)$", k) and box[k]:
            out.add("bstar_pin_drift", int(box[k] != repo[k]), {"key": k, "env": box[k], "repo": repo[k]},
                    "1 when .env on this box pins another version than .env.example in the repo")


def versions(out):
    v = {}
    v["kernel"] = os.uname().release
    v["ubuntu"] = env_file(pathlib.Path("/etc/os-release")).get("VERSION_ID", "").strip('"')
    rc, t, _ = sh("docker", "version", "-f", "{{.Server.Version}}")
    v["docker"] = t.strip() if rc == 0 else ""
    rc, t, _ = sh("tailscale", "version")
    v["tailscale"] = t.split("\n", 1)[0].strip() if rc == 0 else ""
    rc, t, e = sh("docker", "exec", "llm", "llama-swap", "--version")
    m = re.search(r"version: (\S+)", t + e)
    v["llama-swap"] = m.group(1) if m else ""
    rc, t, e = sh("docker", "exec", "llm", "llama-server", "--version")
    m = re.search(r"version: (\S+) \(build (\d+)", t + e)
    v["llama.cpp"] = f"{m.group(1)} b{m.group(2)}" if m else ""
    rc, t, _ = sh("docker", "exec", "llm", "/opt/loom/bin/python", "-c",
                  "import importlib.metadata as m; print(m.version('hrx-loom'))")
    v["loom"] = t.strip() if rc == 0 else ""
    # Halogen and Gufo: the version label of the image halogen-ctl really starts, so the row moves when
    # an engine is rebuilt or pulled, not when a pin is copied. The pin is the fallback (and the only
    # source for the toolbox, whose label is Fedora's).
    rc, t, _ = sh("docker", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", "halogen-ctl")
    ctl = dict(line.split("=", 1) for line in t.splitlines() if "=" in line) if rc == 0 else {}
    for name, ref in (("halogen", ctl.get("HALOGEN_IMAGE", "")), ("gufo", ctl.get("GUFO_IMAGE", ""))):
        if ref:
            rc, t, _ = sh("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.version"}}', ref)
            if rc == 0 and t.strip() not in ("", "<no value>"):
                v[name] = t.strip()
    env = {**env_file(REPO / ".env.example"), **{k: x for k, x in env_file(REPO / ".env").items() if x}}
    for k, name in (("HALOGEN_IMAGE", "halogen"), ("GUFO_IMAGE", "gufo"), ("LLM_IMAGE", "llama.cpp toolbox")):
        if env.get(k) and not v.get(name):
            ref, _, digest = env[k].partition("@")
            tag = ref.rsplit(":", 1)[1] if ":" in ref.rsplit("/", 1)[-1] else ""
            v[name] = tag or (digest[7:19] if digest else "") or ref     # as a label would read: no digest beside a tag
    # DeepSeek's two-box engines have no version numbers: the commit the image was built from (make strix
    # and make strixfold label it), and no row on a box that hasn't built it.
    for key, name in (("STRIX_IMAGE", "strix-halo-engine"), ("STRIXFOLD_IMAGE", "StrixFold")):
        if not env.get(key):
            continue
        rc, t, _ = sh("docker", "image", "inspect", "-f",
                      '{{index .Config.Labels "org.opencontainers.image.revision"}}', env[key])
        if rc == 0 and t.strip() not in ("", "<no value>"):
            v[name] = t.strip()[:10]
    for comp, ver in v.items():
        if ver:
            out.add("bstar_version_info", 1, {"component": comp, "version": ver}, "Versions of the main pieces on this box")


# ------------------------------------------------------------------ commands

def check():
    t0 = time.time()
    out = Prom()
    for step in (apt, reboot, firmware, containers, pins, versions):
        try:
            step(out)
        except Exception as e:                       # one broken check must not hide the others
            print(f"updates: {step.__name__} failed: {e}", file=sys.stderr)
            out.add("bstar_updates_step_failed", 1, {"step": step.__name__}, "1 when one part of the hourly check failed")
    out.add("bstar_updates_check_seconds", round(time.time() - t0, 1), help_="How long the hourly check took")
    out.add("bstar_updates_last_run_seconds", int(time.time()), help_="When the hourly check last finished (unix time)")
    out.write(TEXTFILE / "bstar_updates.prom")


def trivy(ref):
    """Vulnerabilities with a fix in one image, deduplicated, or raise."""
    base = ["docker", "run", "--rm", "--cpus", "4", "--cpu-shares", "128",
            "-v", "/var/run/docker.sock:/var/run/docker.sock:ro", "-v", "bstar-trivy-cache:/root/.cache/trivy",
            "-v", f"{REPO / 'host' / 'trivy-ignore.yaml'}:/trivy-ignore.yaml:ro",
            TRIVY_IMAGE, "image", "--quiet", "--scanners", "vuln", "--ignore-unfixed", "--format", "json",
            "--ignorefile", "/trivy-ignore.yaml",
            "--timeout", "45m", "--skip-version-check", "--disable-telemetry"]
    rc, text, err = sh(*base, ref, timeout=3600)
    if rc != 0:
        raise RuntimeError((err or text).strip().splitlines()[-1][:200] if (err or text).strip() else f"exit {rc}")
    found = {}
    for res in json.loads(text).get("Results") or []:
        for v in res.get("Vulnerabilities") or []:
            found[(v["VulnerabilityID"], v.get("PkgName"))] = {
                "id": v["VulnerabilityID"], "severity": v.get("Severity", "UNKNOWN"), "package": v.get("PkgName"),
                "installed": v.get("InstalledVersion"), "fixed": v.get("FixedVersion"),
                "title": (v.get("Title") or "")[:160], "target": res.get("Target")}
    return sorted(found.values(), key=lambda f: (SEVERITIES.index(f["severity"]) if f["severity"] in SEVERITIES else 9, f["id"]))


def scan():
    t0 = time.time()
    out, reports = Prom(), STATE / "trivy"
    reports.mkdir(parents=True, exist_ok=True)
    refs = sorted({c["Config"]["Image"] for c in running()})
    for ref in refs:
        try:
            found = trivy(ref)
        except Exception as e:
            print(f"vulnscan: {ref}: {e}", file=sys.stderr)
            out.add("bstar_vulnscan_failed", 1, {"image": ref}, "1 when the weekly scan could not read this image")
            continue
        for sev in SEVERITIES:
            out.add("bstar_image_vulnerabilities", sum(f["severity"] == sev for f in found), {"image": ref, "severity": sev},
                    "Known vulnerabilities in the image that a newer package version fixes")
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", ref)
        (reports / f"{safe}.json").write_text(json.dumps({"image": ref, "scanned": int(time.time()), "fixable": found}, indent=1))
        print(f"vulnscan: {ref}: " + ", ".join(f"{sum(f['severity'] == s for f in found)} {s.lower()}" for s in SEVERITIES))
    keep = {re.sub(r"[^A-Za-z0-9._-]+", "_", r) + ".json" for r in refs}
    for old in reports.glob("*.json"):              # reports of images no longer running
        if old.name not in keep:
            old.unlink()
    out.add("bstar_vulnscan_seconds", round(time.time() - t0), help_="How long the weekly scan took")
    out.add("bstar_vulnscan_last_run_seconds", int(time.time()), help_="When the weekly scan last finished (unix time)")
    out.write(TEXTFILE / "bstar_vulns.prom")


# ------------------------------------------------------------------ models against Hugging Face

HF = "https://huggingface.co"
PARTIAL = (".part", ".incomplete", ".lock", ".tmp")          # downloads and copies still being written
PART = re.compile(r"^(.*)\.part\d+of\d+$")                   # mradermacher-style split files, joined on download
STATUSES = ("updated", "removed", "differs", "current", "other_source", "local", "not_on_hf", "no_access", "error")
# Files that say nothing about the model itself: a change to one is listed, but is not an update.
DOCS = re.compile(r"(^|/)(README|LICEN[CS]E|NOTICE|USE_POLICY|CHANGELOG)[^/]*$|(^|/)\.gitattributes$"
                  r"|\.(md|png|jpe?g|gif|webp|svg|mp4|pdf)$", re.I)


def hf_token():
    """The Hugging Face token pull.sh uses (gated repos need it), from the home that holds the repo."""
    for p in (os.environ.get("HF_TOKEN_FILE"), REPO.parent / ".cache" / "huggingface" / "token"):
        try:
            if p:
                return pathlib.Path(p).read_text().strip()
        except OSError:
            pass
    return None


def hf(path, data=None, token=None):
    """GET (or POST with data) a Hugging Face API path: (parsed JSON, the next page's URL or None)."""
    head = {"User-Agent": "binarystar-updates"}
    if token:
        head["Authorization"] = f"Bearer {token}"
    url = path if path.startswith("http") else HF + path
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data, doseq=True).encode() if data else None, headers=head)
    with urllib.request.urlopen(req, timeout=30) as r:
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get("Link", ""))
        return json.load(r), nxt.group(1) if nxt else None


def file_hash(path, kind, cache, hashed):
    """sha256 of a file (what Hugging Face lists for large files), or git's blob sha1 (small files).
    Cached by size and modification time, so each file is read once, not every day. The pages read
    are dropped from the page cache as it goes, so a check doesn't push out what the box is using."""
    st = path.stat()
    c = cache.get(str(path))
    if c and c[0] == st.st_size and c[1] == st.st_mtime_ns and kind in c[2]:
        return c[2][kind]
    h = hashlib.sha256() if kind == "sha256" else hashlib.sha1(b"blob %d\0" % st.st_size)
    with open(path, "rb") as f:
        off = 0
        while chunk := f.read(16 << 20):
            h.update(chunk)
            os.posix_fadvise(f.fileno(), off, len(chunk), os.POSIX_FADV_DONTNEED)
            off += len(chunk)
    hashed[0] += st.st_size
    kinds = c[2] if c and c[0] == st.st_size and c[1] == st.st_mtime_ns else {}
    cache[str(path)] = [st.st_size, st.st_mtime_ns, {**kinds, kind: h.hexdigest()}]
    return h.hexdigest()


def iso(t):   # Hugging Face's "2026-05-20T08:48:17.000Z" as unix time
    return calendar.timegm(time.strptime(t[:19], "%Y-%m-%dT%H:%M:%S")) if t else None


def base_of(repo, token, infos):
    """Follow base_model links to the original model: (its id, when it last changed), or (None, None)."""
    seen, cur = {repo}, repo
    for _ in range(6):
        if cur not in infos:
            try:
                infos[cur] = hf(f"/api/models/{cur}", token=token)[0]
            except Exception:
                infos[cur] = {}
        b = (infos[cur].get("cardData") or {}).get("base_model")
        b = b[0] if isinstance(b, list) and b else b
        if not isinstance(b, str) or b in seen:
            break
        seen.add(b)
        cur = b
    return (cur, iso(infos[cur].get("lastModified"))) if cur != repo and cur in infos else \
        ((cur, None) if cur != repo else (None, None))


def published():
    """Models built on the boxes (local/) and the Hugging Face repo each was published to."""
    try:
        return json.loads((REPO / "models" / "published.json").read_text())
    except (OSError, ValueError):
        return {}


def check_model(repo, folder, token, cache, hashed, infos, pub=None):
    """One model folder against its Hugging Face repo, file by file. A folder under local/ (built
    on the boxes) is checked against the repo it was published to, or not at all if it wasn't."""
    files = [p for p in folder.rglob("*") if p.is_file() and not any(part.startswith(".") for part in p.relative_to(folder).parts)
             and not p.name.endswith(PARTIAL)]
    r = {"model": repo, "status": "current", "changed": [], "files": len(files),
         "downloaded": int(max((p.stat().st_mtime for p in files), default=0)) or None}
    if repo.startswith("local/"):
        if not (pub or {}).get(repo):
            r["status"] = "local"
            return r
        repo = r["published"] = pub[repo]
    try:
        info = infos[repo] = hf(f"/api/models/{repo}", token=token)[0]
        tree, nxt = hf(f"/api/models/{repo}/tree/main?recursive=true", token=token)
        while nxt:
            more, nxt = hf(nxt, token=token)
            tree += more
    except urllib.error.HTTPError as e:
        r["status"] = {404: "not_on_hf", 401: "no_access", 403: "no_access"}.get(e.code, "error")
        r["error"] = f"HTTP {e.code}"
        return r
    except Exception as e:
        r["status"], r["error"] = "error", str(e)[:200]
        return r
    r["revision"], r["updated"] = info.get("sha", "")[:12], iso(info.get("lastModified"))
    r["base"], r["base_updated"] = base_of(repo, token, infos)
    up = {f["path"]: f for f in tree if f.get("type") == "file"}
    for p in files:
        rel = p.relative_to(folder).as_posix()
        u, size = up.get(rel), p.stat().st_size
        if u is None:
            parts = [f for k, f in up.items() if (m := PART.match(k)) and m.group(1) == rel]
            if parts:   # joined from parts: their sizes add up to the file; their hashes say nothing about it
                if sum(f["size"] for f in parts) != size:
                    r["changed"].append({"path": rel, "why": "size", "local": size, "upstream": sum(f["size"] for f in parts)})
            else:
                r["changed"].append({"path": rel, "why": "removed", "local": size})
            continue
        if u["size"] != size:
            r["changed"].append({"path": rel, "why": "size", "local": size, "upstream": u["size"]})
        elif (u.get("lfs") or {}).get("oid", u.get("oid")) != file_hash(p, "sha256" if u.get("lfs") else "gitsha1", cache, hashed):
            r["changed"].append({"path": rel, "why": "content", "local": size, "upstream": u["size"]})
    ask = [c["path"] for c in r["changed"] if c["why"] != "removed"]
    if ask:   # newer upstream than this copy, or this copy is not what was downloaded?
        try:
            for f in hf(f"/api/models/{repo}/paths-info/main", data={"paths": ask, "expand": "true"}, token=token)[0]:
                for c in r["changed"]:
                    if c["path"] == f["path"]:
                        c["upstream_date"] = iso((f.get("lastCommit") or {}).get("date"))
        except Exception:
            pass
    for c in r["changed"]:
        mtime = (folder / c["path"]).stat().st_mtime
        if DOCS.search(c["path"]):
            c["kind"] = "docs"
        elif c["why"] == "removed":   # gone since this copy was written, or never there?
            c["kind"] = "removed" if r["updated"] and r["updated"] > mtime else "foreign"
        else:
            c["kind"] = "updated" if c.get("upstream_date") is None or c["upstream_date"] > mtime else "differs"
    kinds = {c["kind"] for c in r["changed"]}
    model_files = [p for p in files if not DOCS.search(p.relative_to(folder).as_posix())]
    foreign = {c["path"] for c in r["changed"] if c["kind"] == "foreign"}
    r["status"] = next((k for k in ("updated", "removed", "differs") if k in kinds),
                       "other_source" if model_files and len(foreign) == len(model_files) else "current")
    return r


def models():
    """Every model on this box against Hugging Face: is each file still the one upstream offers?"""
    t0, out, hashed = time.time(), Prom(), [0]
    base = pathlib.Path(env_file(REPO / ".env").get("MODELS_DIR", "/srv/models"))
    STATE.mkdir(parents=True, exist_ok=True)
    cache_file = STATE / "model-hashes.json"
    try:
        cache = json.loads(cache_file.read_text())
    except (OSError, ValueError):
        cache = {}
    token, infos, report, pub = hf_token(), {}, [], published()
    for org in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")):
        for folder in sorted(p for p in org.iterdir() if p.is_dir() and not p.name.startswith(".")):
            repo = f"{org.name}/{folder.name}"
            try:
                r = check_model(repo, folder, token, cache, hashed, infos, pub)
            except Exception as e:
                r = {"model": repo, "status": "error", "error": str(e)[:200], "changed": []}
            report.append(r)
            print(f"models: {repo}" + (f" (published as {r['published']})" if r.get("published") else "")
                  + f": {r['status']}" + (f" ({len(r['changed'])} files)" if r["changed"] else ""))
            lab = {"model": repo}
            out.add("bstar_model_upstream_status", 1, {**lab, "status": r["status"]},
                    "This box's copy against Hugging Face: updated (newer files upstream), removed (a file is gone "
                    "upstream), differs (not what upstream has, and upstream is not newer), current, other_source (its "
                    "files came from another repo), local, not_on_hf, no_access, error. README and picture changes don't count")
            out.add("bstar_model_upstream_changed_files", sum(c["kind"] not in ("docs", "foreign") for c in r["changed"]), lab,
            "Weight, config and tokenizer files of this copy that differ from upstream")
            if r.get("downloaded"):
                out.add("bstar_model_downloaded_seconds", r["downloaded"], lab, "When the newest file of this copy was written (unix time)")
            if r.get("updated"):
                out.add("bstar_model_upstream_updated_seconds", r["updated"], {**lab, "revision": r.get("revision", "")},
                        "When the Hugging Face repo last changed (unix time)")
            if r.get("base"):
                out.add("bstar_model_base_updated_seconds", r.get("base_updated") or 0, {**lab, "base": r["base"]},
                        "The original model this one is made from (base_model links followed), and when it last changed")
    present = {str(p) for p in base.rglob("*") if p.is_file()}
    cache_file.write_text(json.dumps({k: v for k, v in cache.items() if k in present}))
    (STATE / "models.json").write_text(json.dumps({"checked": int(time.time()), "models": report}, indent=1))
    out.add("bstar_modelcheck_hashed_bytes", hashed[0], help_="Bytes read to hash new or changed model files in the last check")
    out.add("bstar_modelcheck_seconds", round(time.time() - t0), help_="How long the daily model check took")
    out.add("bstar_modelcheck_last_run_seconds", int(time.time()), help_="When the daily model check last finished (unix time)")
    out.write(TEXTFILE / "bstar_models.prom")


def status():
    for name in ("bstar_updates.prom", "bstar_vulns.prom"):   # (bstar_models.prom: see below)
        f = TEXTFILE / name
        if not f.exists():
            print(f"{name}: not written yet")
            continue
        age = (time.time() - f.stat().st_mtime) / 3600
        print(f"{name}, {age:.1f} h old:")
        for line in f.read_text().splitlines():
            if line.startswith(("#", "bstar_container_image_info", "bstar_updates_check_seconds", "bstar_vulnscan_seconds")) \
                    or line.endswith(" 0") and "kind=" not in line and "severity=" not in line:
                continue
            print("  " + line)
    try:
        m = json.loads((STATE / "models.json").read_text())
    except (OSError, ValueError):
        print("models: not checked yet (sudo ./host/updates.py models)")
        return
    print(f"models, {(time.time() - m['checked']) / 3600:.1f} h old:")
    for r in m["models"]:
        print(f"  {r['model']}" + (f" (published as {r['published']})" if r.get("published") else "")
              + f": {r['status']}" + (f" ({r['error']})" if r.get("error") else "")
              + (f", from {r['base']}" if r.get("base") else ""))
        for c in r.get("changed", []):
            print(f"    {c['kind']}: {c['path']}" + (f" ({c['local']} -> {c['upstream']} bytes)" if c.get("upstream") and c["why"] == "size" else ""))


UNITS = {
    "bstar-updates.service": """[Unit]
Description=Binary Star: check for updates (host/updates.py check)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
Nice=10
ExecStart=/usr/bin/python3 {script} check
""",
    "bstar-updates.timer": """[Unit]
Description=Binary Star: check for updates every hour

[Timer]
OnBootSec=5min
OnCalendar=hourly
RandomizedDelaySec=5min
Persistent=true

[Install]
WantedBy=timers.target
""",
    "bstar-vulnscan.service": """[Unit]
Description=Binary Star: scan running images for fixable vulnerabilities (host/updates.py scan)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
Nice=19
IOSchedulingClass=idle
TimeoutStartSec=8h
ExecStart=/usr/bin/python3 {script} scan
""",
    "bstar-vulnscan.timer": """[Unit]
Description=Binary Star: scan running images for vulnerabilities every week

[Timer]
OnCalendar=Sun *-*-* 03:30
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
""",
    "bstar-modelcheck.service": """[Unit]
Description=Binary Star: check every model on this box against Hugging Face (host/updates.py models)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
Nice=19
IOSchedulingClass=idle
TimeoutStartSec=8h
ExecStart=/usr/bin/python3 {script} models
""",
    "bstar-modelcheck.timer": """[Unit]
Description=Binary Star: check models against Hugging Face every day

[Timer]
OnCalendar=*-*-* 04:30
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
""",
}


def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")


def install():
    need_root()
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve()))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-updates.timer", "bstar-vulnscan.timer", "bstar-modelcheck.timer"], check=True)
    subprocess.run(["systemctl", "start", "bstar-updates.service"], check=True)
    subprocess.run(["systemctl", "start", "--no-block", "bstar-vulnscan.service", "bstar-modelcheck.service"], check=True)
    print("installed: hourly check (done once now), weekly scan and daily model check (first ones running in the"
          " background); see: journalctl -u bstar-vulnscan -u bstar-modelcheck -f")


def uninstall():
    need_root()
    subprocess.run(["systemctl", "disable", "--now", "bstar-updates.timer", "bstar-vulnscan.timer", "bstar-modelcheck.timer"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    for name in ("bstar_updates.prom", "bstar_vulns.prom", "bstar_models.prom"):
        (TEXTFILE / name).unlink(missing_ok=True)
    print("removed")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    fn = {"check": check, "scan": scan, "models": models, "status": status, "install": install, "uninstall": uninstall}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    if cmd in ("check", "scan", "models"):
        need_root()
    fn()
