#!/usr/bin/env python3
"""Binary Star update checks: what on this box is out of date or has a known vulnerability.

Runs as two systemd timers on both boxes (install: sudo ./host/updates.py install, or make updates):

  check   hourly, bstar-updates.timer. Ubuntu updates waiting (security and other), whether a
          reboot is needed, firmware updates, each running container's image against the newest
          build of its tag upstream (looked up every 6 hours, by digest, without pulling), pins in
          .env that differ from .env.example, and the versions of the main pieces.
  scan    weekly, bstar-vulnscan.timer (Sunday night). Trivy reads every running image and counts
          the vulnerabilities that already have a fix, by severity. Full findings per image go to
          /var/lib/bstar-updates/trivy/. It runs at low CPU and disk priority, so models keep their speed.

Both write node_exporter textfiles in ops/textfile (bstar_updates.prom, bstar_vulns.prom).
Prometheus scrapes them, Grafana charts them (the "Updates" row) and emails its alerts, and the
hub shows a one-line summary on each box's card. Nothing here installs or changes anything:
Ubuntu's unattended-upgrades still installs security updates every day.

  sudo ./host/updates.py install     # the timers; a first check now, a first scan in the background
  sudo ./host/updates.py check       # once, now
  sudo ./host/updates.py scan        # once, now (minutes per image)
  sudo ./host/updates.py status      # what the last check and scan found
  sudo ./host/updates.py uninstall   # remove the timers and their textfiles
"""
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
        m = re.match(r"^Inst (\S+) .*\(\S+ (.*)\)$", line)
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


def registry_digest(ref):
    """The digest the registry serves for this tag now: a HEAD request, which Docker Hub doesn't count as a pull."""
    registry, repo, tag, _ = split_ref(ref)
    if not tag:
        return None
    url = f"https://{registry}/v2/{repo}/manifests/{tag}"
    accept = ", ".join(["application/vnd.oci.image.index.v1+json",
                        "application/vnd.docker.distribution.manifest.list.v2+json",
                        "application/vnd.docker.distribution.manifest.v2+json",
                        "application/vnd.oci.image.manifest.v1+json"])
    headers = {"Accept": accept, "User-Agent": "binarystar-updates"}
    for _ in range(2):
        req = urllib.request.Request(url, method="HEAD", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.headers.get("Docker-Content-Digest")
        except urllib.error.HTTPError as e:
            auth = e.headers.get("WWW-Authenticate", "")
            if e.code != 401 or not auth.startswith("Bearer") or "Authorization" in headers:
                raise
            p = dict(re.findall(r'(\w+)="([^"]*)"', auth))
            q = urllib.parse.urlencode({k: v for k, v in (("service", p.get("service")), ("scope", p.get("scope"))) if v})
            with urllib.request.urlopen(f"{p['realm']}?{q}", timeout=20) as r:
                tok = json.load(r)
            headers["Authorization"] = "Bearer " + (tok.get("token") or tok.get("access_token"))
    return None


def running():
    rc, ids, _ = sh("docker", "ps", "-q")
    if rc != 0 or not ids.split():
        return []
    rc, text, _ = sh("docker", "inspect", *ids.split())
    return json.loads(text) if rc == 0 else []


def image_info(ref):
    rc, text, _ = sh("docker", "image", "inspect", ref)
    return json.loads(text)[0] if rc == 0 else None


def containers(out):
    cache_file = STATE / "upstream.json"
    try:
        cache = json.loads(cache_file.read_text())
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    for c in running():
        name, ref, cid_image = c["Name"].lstrip("/"), c["Config"]["Image"], c["Image"]
        img = image_info(ref)
        labels = (img or {}).get("Config", {}).get("Labels") or {}
        version = "" if LOCAL_ONLY.match(ref) else labels.get("org.opencontainers.image.version", "")
        out.add("bstar_container_image_info", 1, {"container": name, "image": ref, "version": version},
                "Each running container, its image and the version the image says it is")
        if img:
            out.add("bstar_container_restart_needed", int(img["Id"] != cid_image), {"container": name, "image": ref},
                    "1 when a newer image for this tag is already on the box but the container still runs the old one")
        if LOCAL_ONLY.match(ref) or not img:
            continue
        if not split_ref(ref)[2]:
            continue        # pinned by digest alone (Gufo): no tag to compare; Renovate proposes new builds
        mine = {d.split("@", 1)[1] for d in img.get("RepoDigests", []) if "@" in d}
        hit = cache.get(ref)
        if not hit or now - hit[0] > UPSTREAM_EVERY:
            try:
                hit = [now, registry_digest(ref)]
            except Exception as e:
                hit = [now, None, str(e)[:120]]
            cache[ref] = hit
        if hit[1] is None:
            out.add("bstar_image_check_failed", 1, {"image": ref}, "1 when the registry could not be asked about this image")
            continue
        out.add("bstar_image_outdated", int(hit[1] not in mine), {"container": name, "image": ref},
                "1 when the registry has a newer build of this image's tag than the box runs")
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
    env = {**env_file(REPO / ".env.example"), **{k: x for k, x in env_file(REPO / ".env").items() if x}}
    for k, name in (("HALOGEN_IMAGE", "halogen"), ("GUFO_IMAGE", "gufo"), ("LLM_IMAGE", "llama.cpp toolbox")):
        if env.get(k):
            ref, _, digest = env[k].partition("@")
            tag = ref.rsplit(":", 1)[1] if ":" in ref.rsplit("/", 1)[-1] else ""
            v[name] = (tag + (" " if tag and digest else "") + (digest[7:19] if digest else "")) or ref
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
            TRIVY_IMAGE, "image", "--quiet", "--scanners", "vuln", "--ignore-unfixed", "--format", "json",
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


def status():
    for name in ("bstar_updates.prom", "bstar_vulns.prom"):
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
}


def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")


def install():
    need_root()
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve()))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-updates.timer", "bstar-vulnscan.timer"], check=True)
    subprocess.run(["systemctl", "start", "bstar-updates.service"], check=True)
    subprocess.run(["systemctl", "start", "--no-block", "bstar-vulnscan.service"], check=True)
    print("installed: hourly check (done once now) and weekly scan (first one running in the background);"
          " see: journalctl -u bstar-vulnscan -f")


def uninstall():
    need_root()
    subprocess.run(["systemctl", "disable", "--now", "bstar-updates.timer", "bstar-vulnscan.timer"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    for name in ("bstar_updates.prom", "bstar_vulns.prom"):
        (TEXTFILE / name).unlink(missing_ok=True)
    print("removed")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    fn = {"check": check, "scan": scan, "status": status, "install": install, "uninstall": uninstall}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    if cmd in ("check", "scan"):
        need_root()
    fn()
