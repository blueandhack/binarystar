"""The chat tools' VPN, for the badge on the chat page (gateway/open-webui/brand/loader.js).

GET /api/binarystar/vpn, for a signed-in user: whether web search, page reading and code go out
through NordVPN (gateway/compose.vpn.yaml) right now.

  none  this box has no VPN (no NORDVPN_PRIVATE_KEY in .env): the badge stays hidden
  on    the switch is on and the tunnel is up; with the exit city and country
  off   the hub's switch is off: the tools use the home connection
  down  the switch is on but the tunnel isn't up: the tools are stopped, nothing leaves home

The switch is gateway/state/vpn (written by the hub, applied by host/vpn.py), mounted read-only.
The tunnel's state comes from Gluetun's control server, which allows only these two reads
(gateway/gluetun-auth.toml). Copied into Open WebUI by patch.py.
"""
import json
import os
import pathlib
import urllib.request

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from open_webui.utils.auth import get_verified_user

router = APIRouter()
STATE = pathlib.Path("/binarystar-state/vpn")
GLUETUN = "http://10.77.10.53:8000"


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


@router.get("/api/binarystar/vpn")
async def vpn_status(user=Depends(get_verified_user)):
    return await run_in_threadpool(_status)
