"""Which chat models can't answer right now, for the model menu (gateway/open-webui/brand/model-status.js).

GET /api/binarystar/models, for a signed-in user: {"off": {model id: why}}. "why" is the box whose model
server is stopped ("castor", "pollux"), "both", or "cluster" while cluster mode is off. A model on both
boxes is off only when both are: the gateway sends its requests to the other one (gateway/litellm.yaml).

Which model is on which box comes from gateway/litellm.yaml, saved by gateway/webui-models.py as
binarystar.model_boxes. A box counts as up when its model server's port takes a connection, which loads
no model. Copied into Open WebUI by patch.py.
"""
import asyncio
import os
import time

from fastapi import APIRouter, Depends

from open_webui.models.config import Config
from open_webui.utils.auth import get_verified_user

router = APIRouter()
CASTOR = os.environ.get("BINARYSTAR_CASTOR") or "castor"
SERVERS = {"castor": (CASTOR, 8080), "pollux": ("host.docker.internal", 8080), "cluster": (CASTOR, 8081)}
KEEP = 5            # seconds an answer is reused, however many pages ask
_last = {"at": 0.0, "up": {}}


async def _open(address):
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(*address), 2)
        writer.close()
        return True
    except (OSError, asyncio.TimeoutError):
        return False


async def _up():
    if time.monotonic() - _last["at"] > KEEP or not _last["up"]:
        names = list(SERVERS)
        _last["up"] = dict(zip(names, await asyncio.gather(*(_open(SERVERS[n]) for n in names))))
        _last["at"] = time.monotonic()
    return _last["up"]


def off_models(boxes, up):
    """{model id: why} for the models none of whose servers is up. A server not known counts as up."""
    return {model: on[0] if len(on) == 1 else "both"
            for model, on in boxes.items() if on and not any(up.get(b, True) for b in on)}


@router.get("/api/binarystar/models")
async def models_status(user=Depends(get_verified_user)):
    return {"off": off_models(await Config.get("binarystar.model_boxes") or {}, await _up())}
