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

REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"
UNITS = {
    "bstar-vpn.service": """[Unit]
Description=Binary Star: VPN for the chat page's tools on or off (host/vpn.py)
After=docker.service

[Service]
Type=oneshot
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


def apply():
    # A click while this runs doesn't start the unit again: go round until the switch holds still.
    done = None
    while (w := want()) != done:
        print(f"vpn: applying {w}", flush=True)
        subprocess.run(["make", "-C", str(REPO), "vpn-apply"], check=True)
        done = w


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
