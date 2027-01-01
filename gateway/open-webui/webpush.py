"""The assistant's notifications in the chat page's own app (web push), and each account's Gmail Connect,
for Settings > Preferences (gateway/open-webui/brand/push.js).

Every account has its own assistant (gateway/assistant/): its own Gmail, watcher, reminders and
phones. These routes act for the signed-in account only, and name it to the assistant in
X-Binarystar-User; Open WebUI's connection to the assistant's tools does the same ({{USER_ID}},
gateway/webui-models.py).

A home-screen app on an iPhone gets notifications only from its own site, and only those open it when
tapped (another app's open Safari). The assistant container (gateway/assistant/) sends them and keeps each
account's devices; these routes pass a device's subscription to it with ASSISTANT_KEY.

GET  /api/binarystar/push         the assistant's public key and this account's devices
POST /api/binarystar/push/add     {"subscription": PushSubscription.toJSON(), "device": a label}
POST /api/binarystar/push/remove  {"subscription": {"endpoint": ...}}
POST /api/binarystar/push/test    a test notification to that device only
POST /api/binarystar/push/report  {"device", "note"}: what went wrong on a device, into this log

Gmail, for this account (host/gmail.py does the rest as root on pollux, and keeps each account's
access encrypted with the box's TPM):

GET  /api/binarystar/gmail             connected or not, which address, drafts or read-only, a problem
POST /api/binarystar/gmail/connect     the address of Google's sign-in, for the page to open
POST /api/binarystar/gmail/disconnect  revoke this account's access at Google and delete it
GET  /gmail-callback                   Google's way back (tailscale serve passes the whole site here):
                                       hands the one-time code to gmail.py and says how it went

Connect and Disconnect are files in /binarystar/gmail-asks (gateway/state/gmail-asks), which gmail.py's
path unit carries out; /binarystar-state/gmail/users.json (read-only here) is how each went. This side never
holds the client secret or a token: Google's one-time code is worthless without the secret.

And routes the other way, for the assistant's watcher, with ASSISTANT_KEY only:

GET  /api/binarystar/assistant/owner                  the chat page's first admin (the hub may show their reminders)
GET  /api/binarystar/assistant/events?user=&minutes=N that account's calendar events starting in the next
                                                      N minutes (the chat page's Calendar, its subscriptions
                                                      included; repeats expanded; no Scheduled Tasks runs)
GET  /api/binarystar/assistant/page?url=              what a public shop page says about what it sells (its
                                                      product data, price and stock), read by the browser that
                                                      reads pages (screenshot.read_offer: through the VPN, with
                                                      the same checks), for the assistant's price watch
GET  /api/binarystar/assistant/memories?user=         how many memories that account has saved (Settings >
                                                      Personalization > Memory), and the facts about them
                                                      ("user" memories, newest first), for sorting its mail

Copied into Open WebUI by patch.py.
"""
import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import pathlib
import re
import secrets
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.request

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from open_webui.utils.auth import get_verified_user

log = logging.getLogger(__name__)

router = APIRouter()
ASSISTANT = "http://assistant:8000"


def _call(path, user_id, body=None):
    key = os.environ.get("BINARYSTAR_ASSISTANT_KEY", "")
    if not key:
        raise HTTPException(404, "the assistant has no key: set ASSISTANT_KEY in .env and run make gateway")
    req = urllib.request.Request(ASSISTANT + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "X-Binarystar-User": user_id})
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
    # "admin" stays true for every account: brand/push.js shows the switch on it
    return {"admin": True, **await run_in_threadpool(_call, "/push", user.id)}


@router.post("/api/binarystar/push/{action}")
async def push_change(action: str, form: Device, user=Depends(get_verified_user)):
    if action == "report":
        print(f"binarystar push: {form.device[:40]}: {form.note[:300]!r}", flush=True)
        return {}
    if action not in ("add", "remove", "test"):
        raise HTTPException(404, "no such action")
    return await run_in_threadpool(_call, f"/push/{action}", user.id, form.model_dump(exclude={"note"}))


class Home(BaseModel):
    place: str = ""
    pick: dict | None = None      # a suggestion from /api/binarystar/home/suggest, as it came


@router.get("/api/binarystar/home")
async def home_state(user=Depends(get_verified_user)):
    """Where this account's home is (weather, trips, time to leave): the assistant keeps it."""
    return await run_in_threadpool(_call, "/home", user.id, {})


@router.post("/api/binarystar/home")
async def home_set(form: Home, user=Depends(get_verified_user)):
    if form.pick:
        return await run_in_threadpool(_call, "/home", user.id, {"pick": form.pick})
    place = form.place.strip()[:200] or "none"
    return await run_in_threadpool(_call, "/home", user.id, {"place": place})


@router.get("/api/binarystar/overview")
async def overview(fresh: bool = False, user=Depends(get_verified_user)):
    """The Overview page (brand/overview.js): the signed-in person's day, packages, mail waiting, money,
    trips and watcher, from their own assistant."""
    return await run_in_threadpool(_call, "/overview", user.id, {"fresh": fresh})


@router.get("/api/binarystar/home/suggest")
async def home_suggest(q: str = "", user=Depends(get_verified_user)):
    """Addresses for what is typed so far (the assistant asks OpenStreetMap's Photon, from pollux)."""
    return await run_in_threadpool(_call, "/places", user.id, {"q": q[:120]})


def _assistant_only(request):
    key = os.environ.get("BINARYSTAR_ASSISTANT_KEY", "")
    got = request.headers.get("authorization") or ""
    if not key or not hmac.compare_digest(got.encode(), f"Bearer {key}".encode()):
        raise HTTPException(403, "the assistant's key only")


async def _account(user: str):
    from open_webui.models.users import Users

    found = await Users.get_user_by_id(user) if re.fullmatch(r"[0-9a-f-]{36}", user or "") else None
    if not found:
        raise HTTPException(404, "no such account")
    return found


@router.get("/api/binarystar/assistant/owner")
async def assistant_owner(request: Request):
    _assistant_only(request)
    from open_webui.models.users import Users

    owner = await Users.get_super_admin_user()
    try:
        await _name_owner()      # for host/gmail.py too: the access from before accounts is the owner's
    except OSError:
        pass
    return {"user": owner.id if owner else None}


@router.get("/api/binarystar/assistant/accounts")
async def assistant_accounts(request: Request):
    """The chat page's accounts for the hub's Assistant page (through the assistant): name, role, when last
    active, and whether their Morning brief is on and when it runs next. Nothing they wrote."""
    _assistant_only(request)
    from open_webui.models.automations import Automations
    from open_webui.models.users import Users

    owner = await Users.get_super_admin_user()
    found = await Users.get_users(filter={"archived": False}, limit=200)
    people = []
    for u in (found.get("users") if isinstance(found, dict) else found) or []:
        briefs = [a for a in await Automations.get_active_by_user(u.id) or []
                  if (a.meta or {}).get("binarystar") == "morning-brief"]
        nxt = min((a.next_run_at for a in briefs if a.next_run_at), default=None)
        people.append({"id": u.id, "name": (u.name or "").strip()[:60], "role": u.role,
                       "owner": bool(owner and owner.id == u.id), "active": int(u.last_active_at or 0),
                       "brief": bool(briefs), "brief_next": int(nxt // 1_000_000_000) if nxt else 0})
    return {"people": people}


@router.get("/api/binarystar/assistant/page")
async def assistant_page(request: Request, url: str = ""):
    _assistant_only(request)
    from open_webui.utils import binarystar_screenshot as shots

    try:
        return await shots.read_offer(url[:2000])
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        log.warning("assistant page: %s", type(e).__name__)
        raise HTTPException(502, ("the page took too long" if isinstance(e, asyncio.TimeoutError)
                                  else str(e).splitlines()[0][:200] if str(e) else type(e).__name__))


@router.get("/api/binarystar/assistant/memories")
async def assistant_memories(request: Request, user: str = ""):
    _assistant_only(request)
    from open_webui.models.memories import Memories

    who = await _account(user)
    found = await Memories.get_memories_by_user_id(who.id) or []
    mine = sorted((m for m in found if m.type == "user" and not m.folder_id and (m.content or "").strip()),
                  key=lambda m: -(m.updated_at or 0))
    return {"count": len(found), "about_you": len(mine), "updated": max((m.updated_at or 0 for m in found), default=0),
            "user": [m.content.strip()[:300] for m in mine[:40]]}


@router.get("/api/binarystar/assistant/events")
async def assistant_events(request: Request, user: str = "", minutes: int = 30):
    _assistant_only(request)
    from open_webui.routers.calendar import SCHEDULED_TASKS_CALENDAR_ID, get_events

    who = await _account(user)
    now = datetime.now(timezone.utc)
    end = now + timedelta(minutes=max(1, min(minutes, 24 * 60)))
    found = await get_events(request, now.isoformat(), end.isoformat(), None, who)
    out = []
    for e in found:
        e = e if isinstance(e, dict) else e.model_dump()
        if e.get("calendar_id") == SCHEDULED_TASKS_CALENDAR_ID or e.get("is_cancelled"):
            continue
        out.append({k: e.get(k) for k in ("id", "title", "start_at", "end_at", "all_day", "location")})
    return {"events": out}


# ---- Gmail, per account ------------------------------------------------------------------------

GMAIL_STATE = pathlib.Path("/binarystar-state/gmail/users.json")   # host/gmail.py writes it (read-only here)
GMAIL_ASKS = pathlib.Path("/binarystar/gmail-asks")           # and carries out what lands here
# Reading, drafts the user sends from Gmail, the calendar (reading it and changing the person's own events)
# and reading Drive (host/gmail.py says why each; it refuses any other). Google shows each as a box the
# person may untick.
GMAIL_SCOPE = " ".join("https://www.googleapis.com/auth/" + s for s in (
    "gmail.readonly", "gmail.compose", "calendar.readonly", "calendar.events", "drive.readonly"))
SIGNINS = {}         # state -> (PKCE verifier, account, when): a Connect not yet back from Google
SIGNINS_LOCK = threading.Lock()


def _gmail_state():
    try:
        return json.loads(GMAIL_STATE.read_text())
    except (OSError, ValueError):
        return {}


def _ask(action, user_id, **fields):
    """One Connect or Disconnect for gmail.py's path unit: a new file each, gone once it is read."""
    nonce = secrets.token_hex(8)
    GMAIL_ASKS.mkdir(parents=True, exist_ok=True)
    tmp = GMAIL_ASKS / f".{nonce}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"action": action, "user": user_id, "nonce": nonce, **fields}, f)
    os.replace(tmp, GMAIL_ASKS / f"{nonce}.ask")
    return nonce


def _pending(user_id):
    for f in GMAIL_ASKS.glob("*.ask"):
        try:
            if json.loads(f.read_text()).get("user") == user_id:
                return True
        except (OSError, ValueError):
            pass
    return False


async def _name_owner():
    """gmail.py gives the one access from before accounts to the chat page's owner: say who that is."""
    f = GMAIL_ASKS / "owner.json"
    if f.exists():
        return
    from open_webui.models.users import Users

    owner = await Users.get_super_admin_user()
    if owner:
        GMAIL_ASKS.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"user": owner.id}))


@router.get("/api/binarystar/gmail")
async def gmail_state(user=Depends(get_verified_user)):
    try:
        await _name_owner()
    except OSError:
        pass
    st = _gmail_state()
    me = (st.get("users") or {}).get(user.id) or {}
    return {"client": bool((st.get("client") or {}).get("client_id")), "connected": bool(me.get("connected")),
            "account": me.get("account") or "", "drafts": bool(me.get("drafts")),
            "calendar": me.get("calendar") or "", "drive": bool(me.get("drive")), "error": me.get("error") or "",
            "busy": await run_in_threadpool(_pending, user.id)}


async def _brief_for(user):
    """Each account that connects Gmail gets its own Morning brief, made the way webui-models.py made the
    owner's (binarystar.brief_template), unless it has one: Automations in the sidebar changes or deletes it.
    And once each, a Weekly review and an Evening wrap-up (binarystar.weekly_template, wrapup_template),
    which a delete leaves deleted."""
    await _once_for(user, "weekly", "weekly-review")
    await _once_for(user, "wrapup", "evening-wrapup")
    await _morning_brief(user)
    try:
        from open_webui.utils.binarystar_journal import file_reports

        await file_reports(user.id)      # their chats go to the Assistant folder; the Journal shows them
    except Exception as e:
        print(f"binarystar gmail: the reports were not filed ({e!r})", flush=True)


async def _morning_brief(user):
    try:
        from open_webui.config import Config
        from open_webui.models.automations import AutomationForm, Automations
        from open_webui.utils.automations import schedule_next_run

        tpl = await Config.get("binarystar.brief_template")
        if not tpl:
            return
        mine = await Automations.get_active_by_user(user.id) or []
        if any(((a.meta or {}).get("binarystar") == "morning-brief") for a in mine):
            return
        form = AutomationForm(name=tpl["name"], meta={"binarystar": "morning-brief"}, data={
            "triggers": [{"type": "schedule", "rrule": tpl["rrule"]}],
            "action": {"type": "prompt", "prompt": tpl["prompt"], "model_id": tpl["model_id"],
                       "target": {"type": "chat", "new_chat": True}}})
        await Automations.insert(user.id, form, await schedule_next_run(form.data.model_dump(), tz=user.timezone))
        print(f"binarystar gmail: a Morning brief made for {user.id[:8]}", flush=True)
    except Exception as e:
        print(f"binarystar gmail: no Morning brief made ({e!r})", flush=True)


async def _once_for(user, key, kind):
    """The automation binarystar.<key>_template describes, made once for this account (<key>_made)."""
    try:
        from open_webui.config import Config
        from open_webui.models.automations import AutomationForm, Automations
        from open_webui.utils.automations import schedule_next_run

        tpl = await Config.get(f"binarystar.{key}_template")
        made = list(await Config.get(f"binarystar.{key}_made") or [])
        if not tpl or user.id in made:
            return
        mine = await Automations.get_active_by_user(user.id) or []
        if not any(((a.meta or {}).get("binarystar") == kind) for a in mine):
            form = AutomationForm(name=tpl["name"], meta={"binarystar": kind}, data={
                "triggers": [{"type": "schedule", "rrule": tpl["rrule"]}],
                "action": {"type": "prompt", "prompt": tpl["prompt"], "model_id": tpl["model_id"],
                           "target": {"type": "chat", "new_chat": True}}})
            await Automations.insert(user.id, form, await schedule_next_run(form.data.model_dump(), tz=user.timezone))
            print(f"binarystar gmail: {tpl['name']} made for {user.id[:8]}", flush=True)
        await Config.upsert({f"binarystar.{key}_made": made + [user.id]})
    except Exception as e:
        print(f"binarystar gmail: no {kind} made ({e!r})", flush=True)


@router.post("/api/binarystar/gmail/{action}")
async def gmail_change(action: str, request: Request, user=Depends(get_verified_user)):
    if action == "disconnect":
        await run_in_threadpool(_ask, "disconnect", user.id)
        return {"ok": True}
    if action != "connect":
        raise HTTPException(404, "no such action")
    c = _gmail_state().get("client") or {}
    if not c.get("client_id") or not c.get("redirect_uri"):
        raise HTTPException(409, "no Google OAuth client yet: an admin runs make gmail-client on pollux")
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with SIGNINS_LOCK:
        for k in [k for k, v in SIGNINS.items() if time.time() - v[2] > 900]:
            del SIGNINS[k]
        SIGNINS[state] = (verifier, user.id, time.time())
    await _brief_for(user)
    return {"url": "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": c["redirect_uri"], "response_type": "code",
        "scope": GMAIL_SCOPE, "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})}


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Gmail</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:34rem;margin:12vh auto;padding:0 1.2rem;color:#111}
h1{font-size:1.3rem;margin:0 0 .6rem}p{margin:0 0 1rem;color:#333}a{color:#111}
@media(prefers-color-scheme:dark){body{background:#111;color:#eee}p{color:#bbb}a{color:#eee}}</style>
</head><body><h1>%TITLE%</h1><p>%TEXT%</p><p><a href="/">Back to the chat page</a></p></body></html>"""


def _page(code, title, text):
    return HTMLResponse(PAGE.replace("%TITLE%", html.escape(title)).replace("%TEXT%", html.escape(text)),
                        status_code=code, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


async def _cookie_user(request):
    """The chat page account this browser is signed in to (its session cookie), or None."""
    from open_webui.utils.auth import decode_token, get_token_user

    try:
        data = decode_token(request.cookies.get("token") or "")
        user = await get_token_user(data, via_cookie=True) if data and "id" in data else None
    except Exception:
        return None
    return user.id if user else None


@router.get("/gmail-callback")
async def gmail_callback(request: Request):
    """Google sends the browser back here with a one-time code; the sign-in's state says whose it is."""
    q = request.query_params
    with SIGNINS_LOCK:
        got = SIGNINS.pop(q.get("state") or "", None)
    if not got:
        return _page(400, "This sign-in has run out",
                     "Nothing changed. In the chat page's Settings, Preferences, press Connect under Gmail again.")
    verifier, user_id, _ = got
    # The browser coming back must be signed in to the account that pressed Connect: otherwise someone could
    # send their own Connect link to another person, whose Gmail would then land in the sender's account.
    if await _cookie_user(request) != user_id:
        return _page(403, "Gmail isn't connected",
                     "This sign-in was started by another chat page account than the one signed in here: nothing "
                     "changed. Sign in to the chat page as yourself and press Connect in your own Settings.")
    if q.get("error") or not q.get("code"):
        why = "You cancelled at Google" if q.get("error") == "access_denied" else f"Google said {q.get('error') or 'nothing'}"
        return _page(200, "Gmail isn't connected", why + ": nothing changed.")
    c = _gmail_state().get("client") or {}
    nonce = await run_in_threadpool(_ask, "connect", user_id, code=q["code"], verifier=verifier,
                                    redirect_uri=c.get("redirect_uri"))
    for _ in range(50):          # gmail.py trades the code in a few seconds
        await asyncio.sleep(0.5)
        me = (_gmail_state().get("users") or {}).get(user_id) or {}
        if me.get("done") == nonce:
            if me.get("error"):
                return _page(200, "Gmail isn't connected", me["error"])
            what = ("read your mail and save drafts for you to send" if me.get("drafts") else "read your mail (no drafts)") + (
                ", and see and change your calendar" if me.get("calendar") == "write"
                else ", and see your calendar" if me.get("calendar") else "") + (
                ", and find and read your Drive files" if me.get("drive") else "")
            return _page(200, "Gmail connected", f"The Assistant can now {what}, for {me.get('account') or 'your account'} "
                         "only. Nothing is ever sent for you.")
    return _page(200, "Still connecting", "Google answered, and pollux is still saving it. Look at Settings, "
                 "Preferences, Gmail on the chat page in a minute.")
