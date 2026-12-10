#!/usr/bin/env python3
"""Binary Star VPN switch: turns NordVPN for the chat page's tools on or off (pollux).

The hub's VPN row (hub/hub.py) writes on or off to gateway/state/vpn; a systemd path unit sees the
change and runs this script, which starts the gateway with or without gateway/compose.vpn.yaml
(make vpn-apply). The hub gets no Docker socket for it: it only writes one word to one file.

  on   SearXNG, Playwright and jupyter go out through NordVPN; Open WebUI looks names up through it
  off  all four use the home connection

No file, or no NORDVPN_PRIVATE_KEY in .env, is the same as make gateway always did: on when the key
is set. Switching recreates the three tools and Open WebUI (its DNS changes), so the chat page is
gone for about half a minute.

  sudo ./host/vpn.py install     # the path unit (once, on pollux; make vpn-switch)
  sudo ./host/vpn.py apply       # what the unit runs: apply gateway/state/vpn now
  sudo ./host/vpn.py uninstall   # remove the unit (the VPN stays as it is)
"""
import os
import pathlib
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"
WAIT_UP = 15 * 60          # how long a failed switch-on waits for the tunnel before giving up
UNITS = {
    "bstar-vpn.service": """[Unit]
Description=Binary Star: VPN for the chat page's tools on or off (host/vpn.py)
After=docker.service

[Service]
Type=oneshot
TimeoutStartSec=30min
ExecStart=/usr/bin/python3 {script} apply
""",
    "bstar-vpn.path": """[Unit]
Description=Binary Star: watch the hub's VPN switch (gateway/state/vpn)

[Path]
PathChanged={state}
Unit=bstar-vpn.service

[Install]
WantedBy=paths.target
""",
}


def want():
    try:
        return "off" if (STATE / "vpn").read_text().strip() == "off" else "on"
    except OSError:
        return "on"


def vpn_health():
    r = subprocess.run(["docker", "inspect", "-f", "{{.State.Health.Status}}", "vpn"], capture_output=True, text=True)
    return r.stdout.strip()


def apply():
    # A click while this runs doesn't start the unit again: go round until the switch holds still.
    done, tries = None, 0
    while (w := want()) != done:
        tries += 1
        if tries > 5:
            sys.exit("vpn: gave up after 5 tries")
        print(f"vpn: applying {w}", flush=True)
        if subprocess.run(["make", "-C", str(REPO), "vpn-apply"]).returncode == 0:
            done = w
            continue
        if w != "on":
            sys.exit("vpn: switching off failed")
        # Most likely the tunnel wasn't up within its 90 s. Compose then leaves the three tools
        # stopped, which is safe (nothing leaves home; the chat page's badge says VPN DOWN), and
        # Gluetun keeps trying servers. Wait for it, then go round: make vpn-apply starts them.
        print("vpn: the tunnel isn't up yet; the tools stay stopped until it is", flush=True)
        end = time.time() + WAIT_UP
        while want() == "on" and vpn_health() != "healthy":
            if time.time() > end:
                sys.exit(f"vpn: the tunnel didn't come up in {WAIT_UP // 60} min; the tools stay stopped")
            time.sleep(10)


def install():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    STATE.mkdir(exist_ok=True)
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(
            text.format(script=pathlib.Path(__file__).resolve(), state=STATE))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-vpn.path"], check=True)
    print(f"installed: the hub's VPN switch (now {want()})")


def uninstall():
    if os.geteuid() != 0:
        sys.exit("run with sudo")
    subprocess.run(["systemctl", "disable", "--now", "bstar-vpn.path"])
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    print("removed")


if __name__ == "__main__":
    fn = {"apply": apply, "install": install, "uninstall": uninstall}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not fn:
        sys.exit(__doc__)
    fn()
