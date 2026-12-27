"""Each account's banks on the chat page (Settings > Preferences, brand/push.js): connect, repair, change, remove.

host/plaid.py does the work as root on pollux and keeps every Plaid key and token; this side holds none. An
ask is a file in /binarystar/plaid-asks (gateway/state/plaid-asks) that its path unit carries out;
/binarystar-state/plaid/users.json (read-only here) says how it went. All for the signed-in account only.

GET  /api/binarystar/banks              set up or not, this account's banks and any problem, connections used
POST /api/binarystar/banks/connect      the address of Plaid's page, for the browser to open
POST /api/binarystar/banks/repair       {"bank": id}: the same, to sign in to that bank again
POST /api/binarystar/banks/accounts     {"bank": id}: the same, to change which of its accounts are shared
POST /api/binarystar/banks/disconnect   {"bank": id}: remove it at Plaid and here
GET  /bank-callback                     Plaid's way back

Copied into Open WebUI by patch.py.
"""
import asyncio
import json
import os
import pathlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from open_webui.utils.auth import get_verified_user
from open_webui.utils.binarystar_push import _cookie_user, _page

router = APIRouter()
STATE = pathlib.Path("/binarystar-state/plaid/users.json")
ASKS = pathlib.Path("/binarystar/plaid-asks")


class Bank(BaseModel):
    bank: str = ""


def _state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def _write(ask):
    ASKS.mkdir(parents=True, exist_ok=True)
    tmp = ASKS / f".{ask['nonce']}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(ask, f)
    os.replace(tmp, ASKS / f"{ask['nonce']}.ask")


async def _ask(action, user_id, seconds, **fields):
    """One ask, and what plaid.py answered to it, or None when it takes longer than that."""
    nonce = secrets.token_hex(8)
    await run_in_threadpool(_write, {"action": action, "user": user_id, "nonce": nonce, **fields})
    for _ in range(seconds * 2):
        await asyncio.sleep(0.5)
        me = ((await run_in_threadpool(_state)).get("users") or {}).get(user_id) or {}
        if me.get("done") == nonce:
            return me
    return None


@router.get("/api/binarystar/banks")
async def banks(user=Depends(get_verified_user)):
    st = await run_in_threadpool(_state)
    c, me = st.get("client") or {}, (st.get("users") or {}).get(user.id) or {}
    return {"client": bool(c.get("env")), "test": c.get("env") == "sandbox", "made": c.get("made", 0), "limit": c.get("limit", 0),
            "read": me.get("read", 0), "banks": me.get("banks") or []}


@router.post("/api/binarystar/banks/{action}")
async def change(action: str, form: Bank, user=Depends(get_verified_user)):
    if action not in ("connect", "repair", "accounts", "disconnect"):
        raise HTTPException(404, "no such action")
    if not (await run_in_threadpool(_state)).get("client"):
        raise HTTPException(409, "no Plaid keys yet: an admin runs make plaid-client on pollux")
    got = await _ask(action, user.id, 45, bank=form.bank[:32])
    if got is None:
        raise HTTPException(504, "pollux didn't answer in time: look again in a minute")
    if got.get("error"):
        raise HTTPException(400, got["error"])
    return {"url": got.get("url") or ""}


@router.get("/bank-callback")
async def callback(request: Request):
    """Plaid sends the browser back here. It must be signed in to the account that asked, or someone could send
    their own link to another person, whose bank would then land in the sender's account (plaid.py checks that
    the state is this account's)."""
    user_id = await _cookie_user(request)
    if not user_id:
        return _page(403, "Sign in first", "Nothing was connected. Sign in to the chat page in this browser, then connect the bank again in Settings, Preferences.")
    got = await _ask("finish", user_id, 60, state=(request.query_params.get("state") or "")[:64])
    if got is None:
        return _page(200, "Still connecting", "pollux is still reading the bank. Look at Settings, Preferences, Banks on the chat page in a minute.")
    if got.get("error"):
        return _page(200, "The bank isn't connected", got["error"])
    return _page(200, "Bank connected", "Your Assistant, and nobody else's, can now see its balances and transactions. It can't move money. "
                 "Older transactions may take a few hours to arrive.")
