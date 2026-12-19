"""The assistant's notifications in the chat page's own app (web push), for Settings > Preferences
(gateway/open-webui/brand/push.js).

A home-screen app on an iPhone gets notifications only from its own site, and only those open it when
tapped (another app's open Safari). The assistant container (gateway/assistant.py) sends them and keeps the
devices; these routes pass a device's subscription to it with ASSISTANT_KEY, for admins only, since
the notifications carry one person's mail and brief.

GET  /api/binarystar/push         for a signed-in user: whether they are an admin; for an admin also the
                                  assistant's public key and its devices
POST /api/binarystar/push/add     admins: {"subscription": PushSubscription.toJSON(), "device": a label}
POST /api/binarystar/push/remove  admins: {"subscription": {"endpoint": ...}}
POST /api/binarystar/push/test    admins: a test notification to that device only
POST /api/binarystar/push/report  admins: {"device", "note"}: what went wrong on a device, into this log

Copied into Open WebUI by patch.py.
"""
import json
import os
import urllib.error
import urllib.request

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from open_webui.utils.auth import get_admin_user, get_verified_user

router = APIRouter()
ASSISTANT = "http://assistant:8000"


def _call(path, body=None):
    key = os.environ.get("BINARYSTAR_ASSISTANT_KEY", "")
    if not key:
        raise HTTPException(404, "the assistant has no key: set ASSISTANT_KEY in .env and run make gateway")
    req = urllib.request.Request(ASSISTANT + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            why = json.load(e).get("error")
        except ValueError:
            why = None
        # never the assistant's own status: a 401 here would sign the browser out
        raise HTTPException(400 if e.code == 400 else 502, why or f"the assistant said {e.code}")
    except OSError as e:
        raise HTTPException(502, f"the assistant didn't answer: {e}")


class Device(BaseModel):
    subscription: dict
    device: str = ""
    note: str = ""


@router.get("/api/binarystar/push")
async def push_state(user=Depends(get_verified_user)):
    if user.role != "admin":
        return {"admin": False}
    return {"admin": True, **await run_in_threadpool(_call, "/push")}


@router.post("/api/binarystar/push/{action}")
async def push_change(action: str, form: Device, user=Depends(get_admin_user)):
    if action == "report":
        print(f"binarystar push: {form.device[:40]}: {form.note[:300]!r}", flush=True)
        return {}
    if action not in ("add", "remove", "test"):
        raise HTTPException(404, "no such action")
    return await run_in_threadpool(_call, f"/push/{action}", form.model_dump(exclude={"note"}))
