"""The systemd units that run the package, and the GitHub token for Approve.
"""
import getpass
import pathlib
import re
import subprocess
import sys
import urllib.error

from . import base
from .base import ASK, CRED, CRED_FILE, GITHUB, gh, log, need_root, sh

PACKAGE = pathlib.Path(__file__).resolve().parent     # what the units run: python3 host/upgrades <command>
UNIT_DIR = pathlib.Path("/etc/systemd/system")
UNITS = {
    "bstar-upgrades.service": """[Unit]
Description=Binary Star: an upgrade from the hub's button (host/upgrades run)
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
Description=Binary Star: list the upgrades waiting, with verdicts (host/upgrades scan)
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
Description=Binary Star: list the upgrades again when a Renovate change is merged (host/upgrades poll)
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


def install():
    need_root()
    ASK.parent.mkdir(parents=True, exist_ok=True)
    for name, text in UNITS.items():
        (UNIT_DIR / name).write_text(text.format(script=PACKAGE, ask=ASK))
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
    base._TOKEN = tok              # gh() uses it to check the token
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
        (UNIT_DIR / name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    log("removed")
