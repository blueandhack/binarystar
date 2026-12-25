#!/usr/bin/env python3
"""Binary Star image cleanup: remove the images nothing on this box uses or names any more.

Every pull and rebuild leaves the image it replaced behind (an old digest of litellm, last week's
toolbox build, a tag from a test), and on these boxes each is gigabytes. Once a week
(bstar-cleanup.timer, Sunday morning after the vulnerability scan) this removes an image when:

  - no container uses it, running or stopped, and
  - this box's configuration doesn't name it: not a service's image in any compose file (every
    profile, the VPN file included), not a base image its builds start FROM, not a *_IMAGE pin in
    .env or .env.example (the toolbox, Halogen, Gufo), not the Trivy image updates.py runs, and
  - it was pulled or tagged more than a day ago, so a test image survives the night it was pulled.

So an image needed only now and then stays: Halogen's engine and Gufo (started only while one of
their models is loaded), the cluster's binarystar/llm, the VPN's Gluetun and network images while the VPN is off,
Trivy. If a compose file can't be read, nothing is removed. It also drops build cache unused for
30 days, then the least recently used until the rest fits this box's limit (BUILD_CACHE_MAX):
frequent rebuilds keep every layer looking recent, and pollux's cache once reached 213 GB.
Volumes are never touched: the cluster's tensor cache and the scan's database look unused while
nothing runs them.

  ./host/cleanup.py                  # what it would remove now, and why the rest stays
  sudo ./host/cleanup.py run         # remove it now
  sudo ./host/cleanup.py run --now   # the same, without the day's grace
  sudo ./host/cleanup.py install     # the weekly timer (make cleanup)
  sudo ./host/cleanup.py uninstall
"""
import datetime
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
GRACE = 24 * 3600                  # an image pulled or tagged this recently stays
BUILD_CACHE_UNUSED = "720h"        # build cache not used for 30 days goes
BOX = socket.gethostname().split(".")[0]
BUILD_CACHE_MAX = {"castor": "20gb", "pollux": "60gb"}.get(BOX, "60gb")  # and the oldest beyond this
PRUNE_PASSES = 6                   # one pass can stop well above the limit; the next goes on


def sh(*cmd, timeout=300):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def canon(ref):
    """An image reference as (name, tag, digest), the name with its registry: python:3 ->
    ('docker.io/library/python', '3', '')."""
    ref, _, digest = ref.strip().partition("@")
    name, tag = ref, ""
    if ":" in ref.rsplit("/", 1)[-1]:
        name, tag = ref.rsplit(":", 1)
    first = name.split("/", 1)[0]
    if not ("/" in name and ("." in first or ":" in first or first == "localhost")):
        name = "docker.io/" + (name if "/" in name else "library/" + name)
    return name, tag or ("" if digest else "latest"), digest


def env_values(path):
    vals = {}
    try:
        for line in path.read_text().splitlines():
            m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line.strip())
            if m:
                vals[m.group(1)] = m.group(2).strip()
    except OSError:
        pass
    return vals


def substitute(text, values):
    def one(m):
        name, default = m.group(1) or m.group(3), m.group(2)
        return values.get(name) or default or ""
    return re.sub(r"\$\{(\w+)(?::?-([^}]*))?\}|\$(\w+)", one, text)


def bases(dockerfile, args):
    """The images a Dockerfile's stages start FROM, with its ARGs filled in."""
    values, stages, found = dict(args), set(), set()
    for line in dockerfile.splitlines():
        line = line.strip()
        m = re.match(r"(?i)^ARG\s+(\w+)(?:=(\S*))?", line)
        if m and m.group(1) not in values and m.group(2):
            values[m.group(1)] = m.group(2).strip("\"'")
        m = re.match(r"(?i)^FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", line)
        if m:
            ref = substitute(m.group(1), values)
            if ref and ref.lower() != "scratch" and ref not in stages:
                found.add(ref)
            if m.group(2):
                stages.add(m.group(2))
    return found


def compose_config(main, overrides):
    cmd = ["docker", "compose", "--project-directory", str(main.parent)]
    for f in [main] + overrides:
        cmd += ["-f", str(f)]
    return sh(*cmd, "--env-file", str(REPO / ".env"), "--profile", "*", "config", "--format", "json")


def wanted():
    """Every image reference this box's configuration names. Raises if a compose file can't be read."""
    env = {**env_values(REPO / ".env.example"), **{k: v for k, v in env_values(REPO / ".env").items() if v}}
    refs = {v for k, v in env.items() if k.endswith("_IMAGE") and v}
    m = re.search(r'^TRIVY_IMAGE = "([^"]+)"', (REPO / "host" / "updates.py").read_text(), re.M)
    if m:
        refs.add(m.group(1))
    for main in sorted(REPO.glob("*/compose.yaml")):
        overrides = sorted(main.parent.glob("compose.*.yaml"))
        rc, out, err = compose_config(main, overrides)
        if rc != 0 and overrides:
            # An override this box can't configure isn't in use here: the VPN file on castor, which
            # has no NordVPN key. The main file alone must still read, or nothing is removed.
            rc, out, err = compose_config(main, [])
        if rc != 0:
            err = "\n".join(line for line in err.splitlines() if "level=warning" not in line)
            raise RuntimeError(f"{main.relative_to(REPO)}: {err.strip()[:300]}")
        for svc in json.loads(out).get("services", {}).values():
            if svc.get("image"):
                refs.add(svc["image"])
            for k, v in (svc.get("environment") or {}).items():
                if k.endswith("_IMAGE") and v:
                    refs.add(v)
            build = svc.get("build")
            if build:
                text = build.get("dockerfile_inline")
                if text is None:
                    path = pathlib.Path(build.get("context", "."), build.get("dockerfile") or "Dockerfile")
                    text = path.read_text()
                refs |= bases(text, build.get("args") or {})
    return {canon(r) for r in refs if r and "$" not in r}


def images():
    rc, ids, _ = sh("docker", "image", "ls", "-aq", "--no-trunc")
    ids = sorted(set(ids.split()))
    if rc != 0 or not ids:
        return []
    rc, out, _ = sh("docker", "image", "inspect", *ids)
    return json.loads(out) if rc == 0 else []


def in_use():
    rc, ids, _ = sh("docker", "ps", "-aq", "--no-trunc")
    if rc != 0:
        raise RuntimeError("docker ps failed")
    if not ids.split():
        return set()
    rc, out, _ = sh("docker", "inspect", "-f", "{{.Image}}", *ids.split())
    if rc != 0:
        raise RuntimeError("docker inspect failed")
    return set(out.split())


def tag_time(img):
    """When the image was last pulled or tagged here (0 for never: an untagged leftover)."""
    t = (img.get("Metadata") or {}).get("LastTagTime") or ""
    t = re.sub(r"(\.\d{6})\d+", r"\1", t).replace("Z", "+00:00")     # nanoseconds -> micro
    try:
        return max(0.0, datetime.datetime.fromisoformat(t).timestamp())
    except ValueError:
        return 0.0


def plan(grace=GRACE):
    """(to remove, kept) as lists of (image, names, size, label, reason)."""
    want, used, now = wanted(), in_use(), time.time()
    want_tags = {(n, t) for n, t, d in want if not d}
    want_digests = {(n, d) for n, _, d in want if d}
    remove, keep = [], []
    for img in images():
        names = img.get("RepoTags", []) + img.get("RepoDigests", [])
        tags = {canon(t)[:2] for t in img.get("RepoTags", [])}
        digests = {(canon(d)[0], canon(d)[2]) for d in img.get("RepoDigests", [])}
        digests |= {(n, img["Id"]) for n, _ in tags}
        label = names[0] if names else img["Id"][7:19]
        row = (img["Id"], names, img.get("Size", 0), label)
        if img["Id"] in used:
            keep.append(row + ("a container uses it",))
        elif tags & want_tags or digests & want_digests:
            keep.append(row + ("named by this box's configuration",))
        elif now - tag_time(img) < grace:
            keep.append(row + ("pulled or tagged in the last day",))
        else:
            remove.append(row + ("unused, and nothing names it",))
    return remove, keep


def gb(n):
    return f"{n / 1e9:.1f} GB"


def show():
    remove, keep = plan()
    print(f"would remove {len(remove)} images, {gb(sum(r[2] for r in remove))} (less where they share layers):")
    for _, names, size, label, _ in remove:
        print(f"  {label}  {gb(size)}")
    print(f"keeps {len(keep)}:")
    for _, names, size, label, why in keep:
        print(f"  {label}  {gb(size)}  ({why})")


def prune_cache():
    """Drop old build cache, then the least recently used beyond the limit. Returns what each pass freed."""
    old = ("docker", "buildx", "prune", "-f", "--filter", f"until={BUILD_CACHE_UNUSED}")
    cap = ("docker", "buildx", "prune", "-af", "--max-used-space", BUILD_CACHE_MAX)
    freed = []
    for i, cmd in enumerate([old] + [cap] * PRUNE_PASSES):
        rc, out, err = sh(*cmd, timeout=1800)
        if rc != 0:
            sys.exit(f"build cache: prune failed: {err.strip()[:300]}")
        total = re.search(r"Total:\s*(\S+)", out)
        size = total.group(1) if total else "0B"
        if size != "0B":
            freed.append(size)
        elif i:                    # a pass at the limit found nothing more to drop
            break
    return freed


def run():
    need_root()
    remove, _ = plan(0 if "--now" in sys.argv else GRACE)
    freed = 0
    for img_id, names, size, label, _ in remove:
        ok = True
        for name in names or [img_id]:
            # no --force: Docker still refuses an image a container started using since the plan
            rc, _, err = sh("docker", "image", "rm", name)
            if rc != 0 and "No such image" not in err:
                ok = False
                print(f"kept {name}: {err.strip()[:160]}")
        if ok:
            freed += size
            print(f"removed {label} ({gb(size)})")
    print(f"images: {gb(freed)} freed (less where they shared layers)", flush=True)
    print(f"build cache: {' + '.join(prune_cache()) or '0B'} freed (limit {BUILD_CACHE_MAX})")


UNITS = {
    "bstar-cleanup.service": """[Unit]
Description=Binary Star: remove images nothing uses or names (host/cleanup.py run)
After=docker.service

[Service]
Type=oneshot
Nice=19
IOSchedulingClass=idle
ExecStart=/usr/bin/python3 {script} run
""",
    "bstar-cleanup.timer": """[Unit]
Description=Binary Star: remove unused images every week

[Timer]
OnCalendar=Sun *-*-* 06:30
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
    subprocess.run(["systemctl", "enable", "--now", "bstar-cleanup.timer"], check=True)
    print("installed: weekly, Sunday morning; see: journalctl -u bstar-cleanup")


def uninstall():
    need_root()
    subprocess.run(["systemctl", "disable", "--now", "bstar-cleanup.timer"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    print("removed")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    fn = {"plan": show, "run": run, "install": install, "uninstall": uninstall}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    try:
        fn()
    except RuntimeError as e:
        sys.exit(f"cleanup: nothing removed: {e}")
