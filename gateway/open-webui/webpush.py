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

And one route the other way, for the assistant's watcher (its meeting reminders), with ASSISTANT_KEY:

GET  /api/binarystar/assistant/events?minutes=N   the first admin's calendar events starting in the
                                                  next N minutes (the chat page's Calendar, its
                                                  subscriptions included; repeats expanded; no
                                                  Scheduled Tasks runs)
GET  /api/binarystar/assistant/memories           how many memories the first admin has saved (the
                                                  chat page's Settings > Personalization > Memory), and
                                                  the facts about them ("user" memories of their
                                                  account, newest first), for sorting their mail

Copied into Open WebUI by patch.py.
"""
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.request

from fastapi import APIRouter, Depends, HTTPException, Request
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


def _assistant_only(request):
    key = os.environ.get("BINARYSTAR_ASSISTANT_KEY", "")
    got = request.headers.get("authorization") or ""
    if not key or not hmac.compare_digest(got.encode(), f"Bearer {key}".encode()):
        raise HTTPException(403, "the assistant's key only")


@router.get("/api/binarystar/assistant/memories")
async def assistant_memories(request: Request):
    _assistant_only(request)
    from open_webui.models.memories import Memories
    from open_webui.models.users import Users

    owner = await Users.get_super_admin_user()
    found = (await Memories.get_memories_by_user_id(owner.id) or []) if owner else []
    mine = sorted((m for m in found if m.type == "user" and not m.folder_id and (m.content or "").strip()),
                  key=lambda m: -(m.updated_at or 0))
    return {"count": len(found), "about_you": len(mine), "updated": max((m.updated_at or 0 for m in found), default=0),
            "user": [m.content.strip()[:300] for m in mine[:40]]}


@router.get("/api/binarystar/assistant/events")
async def assistant_events(request: Request, minutes: int = 30):
    _assistant_only(request)
    from open_webui.models.users import Users
    from open_webui.routers.calendar import SCHEDULED_TASKS_CALENDAR_ID, get_events

    owner = await Users.get_super_admin_user()
    if not owner:
        return {"events": []}
    now = datetime.now(timezone.utc)
    end = now + timedelta(minutes=max(1, min(minutes, 24 * 60)))
    found = await get_events(request, now.isoformat(), end.isoformat(), None, owner)
    out = []
    for e in found:
        e = e if isinstance(e, dict) else e.model_dump()
        if e.get("calendar_id") == SCHEDULED_TASKS_CALENDAR_ID or e.get("is_cancelled"):
            continue
        out.append({k: e.get(k) for k in ("id", "title", "start_at", "end_at", "all_day", "location")})
    return {"events": out}
