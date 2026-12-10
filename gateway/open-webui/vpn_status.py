"""The chat tools' VPN, for the badge on the chat page (gateway/open-webui/brand/loader.js).

GET /api/binarystar/vpn, for a signed-in user: whether web search, page reading and code go out
through NordVPN (gateway/compose.vpn.yaml) right now.

  none  this box has no VPN (no NORDVPN_PRIVATE_KEY in .env): the badge stays hidden
  on    the switch is on and the tunnel is up; with the exit city and country
  off   the hub's switch is off: the tools use the home connection
  down  the switch is on but the tunnel isn't up: the tools are stopped, nothing leaves home

The answer also says whether this user is an admin, who gets a button on the badge:

POST /api/binarystar/vpn {"want": "on" | "off"}, admins only: turns the VPN on or off. It asks this
box's hub to (POST /api/vpn, the same as the hub's VPN row), so the hub stays the only writer of the
switch. host/vpn.py then applies it, which recreates Open WebUI too (its DNS goes through the VPN):
the chat page is away for half a minute.

The switch is gateway/state/vpn (written by the hub, applied by host/vpn.py), mounted read-only.
The tunnel's state comes from Gluetun's control server, which allows only these two reads
(gateway/gluetun-auth.toml). Copied into Open WebUI by patch.py.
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
GLUETUN = "http://10.77.10.53:8000"
HUB = "http://host.docker.internal"     # this box's hub (hub/hub.py, port 80)


def _get(path):
    with urllib.request.urlopen(GLUETUN + path, timeout=2) as r:
        return json.load(r)


def _status():
    if os.environ.get("BINARYSTAR_VPN") != "yes":
        return {"state": "none"}
    try:
        if STATE.read_text().strip() == "off":
            return {"state": "off"}
    except OSError:
        pass        # no switch file yet: on
    try:
        if _get("/v1/vpn/status").get("status") == "running":
            ip = _get("/v1/publicip/ip")
            if ip.get("public_ip"):
                return {"state": "on", "city": ip.get("city"), "country": ip.get("country")}
    except Exception:
        pass
    return {"state": "down"}


def _switch(want):
    req = urllib.request.Request(HUB + "/api/vpn", method="POST", data=json.dumps({"want": want}).encode(),
                                 headers={"Content-Type": "application/json"})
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
