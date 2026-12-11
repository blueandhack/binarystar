"""The chat tools' VPN, for the badge on the chat page (gateway/open-webui/brand/loader.js).

GET /api/binarystar/vpn, for a signed-in user: whether web search, page reading and code go out
through NordVPN (gateway/compose.vpn.yaml) right now.

  none  this box has no VPN (no NORDVPN_PRIVATE_KEY in .env): the badge stays hidden
  on    the switch is on and all three tunnels are up; "exits" has each one's tool, city and country
  off   the hub's switch is off: the tools use the home connection
  down  the switch is on but a tunnel isn't up: its tool is stopped, nothing leaves home; "stopped"
        names those tools, "exits" the ones still up

The answer also says whether this user is an admin, who gets a button on the badge:

POST /api/binarystar/vpn {"want": "on" | "off"}, admins only: turns the VPN on or off. It asks this
box's hub to (POST /api/vpn, the same as the hub's VPN row), so the hub stays the only writer of the
switch. The hub asks a browser for its password; Open WebUI sends instead the key the hub keeps in
gateway/state/hub-key (no tool container mounts that folder). host/vpn.py then applies it: it restarts the tools and Open WebUI's resolver, not Open
WebUI, so the chat page stays up.

The switch is gateway/state/vpn (written by the hub, applied by host/vpn.py), mounted read-only.
Each tunnel's state comes from its Gluetun control server, which allows only these two reads
without a key (gateway/gluetun-auth.toml). Copied into Open WebUI by patch.py.
"""
import json
import os
import pathlib
import urllib.error
import urllib.request

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from open_webui.utils.auth import get_admin_user, get_verified_user

router = APIRouter()
STATE = pathlib.Path("/binarystar-state/vpn")
TUNNELS = [("search", "10.77.10.53"), ("page reading", "10.77.10.54"), ("code", "10.77.10.55")]
HUB = "http://host.docker.internal"     # this box's hub (hub/hub.py, port 80)
KEY = pathlib.Path("/binarystar-state/hub-key")


def _get(addr, path):
    with urllib.request.urlopen(f"http://{addr}:8000{path}", timeout=2) as r:
        return json.load(r)


def _exit(addr):
    try:
        if _get(addr, "/v1/vpn/status").get("status") == "running":
            ip = _get(addr, "/v1/publicip/ip")
            if ip.get("public_ip"):
                return {"city": ip.get("city"), "country": ip.get("country")}
    except Exception:
        pass
    return None


def _status():
    if os.environ.get("BINARYSTAR_VPN") != "yes":
        return {"state": "none"}
    try:
        if STATE.read_text().strip() == "off":
            return {"state": "off"}
    except OSError:
        pass        # no switch file yet: on
    exits = [(tool, _exit(addr)) for tool, addr in TUNNELS]
    up = [{"tool": tool, **e} for tool, e in exits if e]
    stopped = [tool for tool, e in exits if not e]
    return {"state": "down", "exits": up, "stopped": stopped} if stopped else {"state": "on", "exits": up}


def _switch(want):
    try:
        key = KEY.read_text().strip()
    except OSError:
        raise HTTPException(502, "the hub hasn't made its key yet (gateway/state/hub-key): restart it with make hub")
    req = urllib.request.Request(HUB + "/api/vpn", method="POST", data=json.dumps({"want": want}).encode(),
                                 headers={"Content-Type": "application/json", "X-Hub-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise HTTPException(502, f"the hub said {e.code}: {e.read().decode(errors='replace')[:200]}")
    except OSError as e:
        raise HTTPException(502, f"the hub didn't answer: {e}")


class Switch(BaseModel):
    want: str


@router.get("/api/binarystar/vpn")
async def vpn_status(user=Depends(get_verified_user)):
    return {**await run_in_threadpool(_status), "admin": user.role == "admin"}


@router.post("/api/binarystar/vpn")
async def vpn_switch(form: Switch, user=Depends(get_admin_user)):
    if os.environ.get("BINARYSTAR_VPN") != "yes":
        raise HTTPException(404, "this box has no VPN")
    if form.want not in ("on", "off"):
        raise HTTPException(400, "want on or off")
    return await run_in_threadpool(_switch, form.want)
