"""The Journal (brand/journal.js): the Assistant's scheduled reports, one page per day.

The Morning brief, the Evening wrap-up and the Weekly review are automations (gateway/webui-models.py),
and each run is a chat of its own. file_reports() keeps those chats out of the sidebar's list, in a folder
named Assistant, and these routes give the page what the signed-in account's own runs wrote, with no
model asked:

GET  /api/binarystar/journal                  every report: when, which, its state, unread, replies; and
                                              when each automation runs next. Nothing it says
GET  /api/binarystar/journal/reports?ids=a,b  what those say: the push that was sent, and the text
GET  /api/binarystar/journal/search?q=        the reports with those words, newest first, and the line
POST /api/binarystar/journal/read {"ids"}     marks them read, as opening their chats would

Copied into Open WebUI by patch.py.
"""
import json
import logging
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from open_webui.utils.auth import get_verified_user

log = logging.getLogger(__name__)

router = APIRouter()
# an automation's meta.binarystar -> the name it was made with, which is also its chats' title
KINDS = {"morning-brief": "Morning brief", "weekly-review": "Weekly review", "evening-wrapup": "Evening wrap-up"}
FOLDER = {"name": "Assistant", "meta": {"binarystar": "journal"}}


# ---- what a report says ------------------------------------------------------------------------

def text_of(content):
    """A message's text: a string, or parts."""
    if isinstance(content, list):
        content = "\n\n".join(p.get("text") or "" for p in content if isinstance(p, dict))
    text = content if isinstance(content, str) else ""
    return re.sub(r"<details\b.*?</details>", "", text, flags=re.S).strip()


def gist_of(output):
    """The notification the run sent (its last send_push), which is the report in a sentence."""
    for item in reversed(output or []):
        if item.get("type") != "function_call" or not str(item.get("name") or "").endswith("send_push"):
            continue
        args = item.get("arguments")
        try:
            args = json.loads(args) if isinstance(args, str) else args
        except ValueError:
            continue
        if isinstance(args, dict) and args.get("message"):
            return str(args["message"]).strip()
    return ""


def first_reply(messages):
    """The report in a chat's messages: the newest answer to the run's own prompt, not a later reply's."""
    prompt = next((i for i, m in messages.items() if m.get("role") == "user" and not m.get("parentId")), None)
    answers = [m for m in messages.values() if m.get("role") == "assistant" and m.get("parentId") == prompt]
    return max(answers, key=lambda m: m.get("timestamp") or 0, default=None)


def line_with(text, q):
    """The first line of text with q in it, without its Markdown, or None."""
    for line in text.splitlines():
        line = re.sub(r"^[\s#>*+-]+|\*\*|__|`", "", re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)).strip()
        if q.casefold() in line.casefold():
            return line[:400]
    return None


# ---- the account's runs ------------------------------------------------------------------------

async def _automations(db, user_id):
    from open_webui.models.automations import Automation
    from sqlalchemy import select

    rows = (await db.execute(select(Automation).where(Automation.user_id == user_id))).scalars().all()
    return [a for a in rows if (a.meta or {}).get("binarystar") in KINDS]


async def _chats(db, user_id):
    """This account's report chats: {id: (kind, created, updated, last read)}. One whose automation is gone
    is known by the title the run gave it."""
    from open_webui.models.chats import Chat
    from sqlalchemy import select

    kinds = {a.id: a.meta["binarystar"] for a in await _automations(db, user_id)}
    names = {v: k for k, v in KINDS.items()}
    found = await db.execute(select(Chat.id, Chat.title, Chat.meta, Chat.created_at, Chat.updated_at, Chat.last_read_at)
                             .where(Chat.user_id == user_id, Chat.meta["automation_id"].as_string().is_not(None)))
    out = {}
    for c in found.all():
        kind = kinds.get((c.meta or {}).get("automation_id")) or names.get(c.title)
        if kind:
            out[c.id] = (kind, c.created_at or 0, c.updated_at or 0, c.last_read_at or 0)
    return out


@router.get("/api/binarystar/journal")
async def journal(user=Depends(get_verified_user)):
    from open_webui.internal.db import get_async_db_context
    from open_webui.models.automations import AutomationRun
    from open_webui.models.chat_messages import ChatMessage
    from open_webui.models.chats import Chat
    from sqlalchemy import func, select

    async with get_async_db_context() as db:
        autos = await _automations(db, user.id)
        chats = await _chats(db, user.id)
        mine = select(Chat.id).where(Chat.user_id == user.id, Chat.meta["automation_id"].as_string().is_not(None))
        asked = dict((await db.execute(select(ChatMessage.chat_id, func.count()).where(
            ChatMessage.chat_id.in_(mine), ChatMessage.role == "user").group_by(ChatMessage.chat_id))).all())
        writing = set((await db.execute(select(ChatMessage.chat_id).where(
            ChatMessage.chat_id.in_(mine), ChatMessage.role == "assistant", ChatMessage.done.is_(False)))).scalars())
        kinds = {a.id: a.meta["binarystar"] for a in autos}
        failed = (await db.execute(select(AutomationRun.id, AutomationRun.automation_id, AutomationRun.chat_id,
                                          AutomationRun.created_at).where(
            AutomationRun.automation_id.in_(list(kinds)), AutomationRun.status == "error"))).all()
    bad = {r.chat_id for r in failed if r.chat_id}
    reports = []
    for i, (kind, made, updated, read) in chats.items():
        state = "failed" if i in bad else "writing" if i in writing else "done"
        reports.append({"id": i, "kind": kind, "t": made, "state": state, "unread": state != "writing" and updated > read,
                        "replies": max(0, asked.get(i, 0) - 1)})
    # a run that failed before it had a chat (the model was gone, say); its time is in nanoseconds
    reports += [{"id": None, "kind": kinds[r.automation_id], "t": _seconds(r.created_at), "state": "failed",
                 "unread": False, "replies": 0} for r in failed if not r.chat_id]
    return {"reports": sorted(reports, key=lambda r: r["t"]),
            "next": [{"kind": kinds[a.id], "t": _seconds(a.next_run_at)} for a in autos if a.is_active and a.next_run_at]}


def _seconds(t):
    return int(t // 1_000_000_000) if t > 100_000_000_000 else int(t)


@router.get("/api/binarystar/journal/reports")
async def journal_reports(ids: str = "", user=Depends(get_verified_user)):
    from open_webui.internal.db import get_async_db_context
    from open_webui.models.chat_messages import ChatMessages

    wanted = [i for i in ids.split(",") if i][:12]
    async with get_async_db_context() as db:
        mine = await _chats(db, user.id)
        maps = await ChatMessages.get_messages_maps_by_chat_ids([i for i in wanted if i in mine], db=db)
    out = {}
    for i, messages in maps.items():
        m = first_reply(messages) or {}
        out[i] = {"gist": gist_of(m.get("output")), "text": text_of(m.get("content"))}
    return {"reports": out}


@router.get("/api/binarystar/journal/search")
async def journal_search(q: str = "", user=Depends(get_verified_user)):
    from open_webui.internal.db import get_async_db_context
    from open_webui.models.chat_messages import ChatMessage
    from sqlalchemy import select

    q = q.strip()[:100]
    if not q:
        return {"found": []}
    async with get_async_db_context() as db:
        mine = await _chats(db, user.id)
        # only the text: a message's output holds every tool's answer and is many times larger
        rows = (await db.execute(select(ChatMessage.chat_id, ChatMessage.content).where(
            ChatMessage.user_id == user.id, ChatMessage.role == "assistant",
            ChatMessage.chat_id.in_(_ids(user.id))).order_by(ChatMessage.created_at))).all()
    found = {}
    for chat_id, content in rows:
        line = chat_id in mine and chat_id not in found and line_with(text_of(content), q)
        if line:
            found[chat_id] = {"id": chat_id, "kind": mine[chat_id][0], "t": mine[chat_id][1], "line": line}
    return {"found": sorted(found.values(), key=lambda f: -f["t"])[:60]}


def _ids(user_id):
    from open_webui.models.chats import Chat
    from sqlalchemy import select

    return select(Chat.id).where(Chat.user_id == user_id, Chat.meta["automation_id"].as_string().is_not(None))


class Read(BaseModel):
    ids: list[str] = []


@router.post("/api/binarystar/journal/read")
async def journal_read(form: Read, user=Depends(get_verified_user)):
    from open_webui.models.chats import Chats

    if len(form.ids) > 12:
        raise HTTPException(400, "a day at a time")
    for i in form.ids:
        await Chats.update_chat_last_read_at_by_id(i, user.id)     # only this account's own
    return {"ok": True}


# ---- filing ------------------------------------------------------------------------------------

async def file_reports(user_id):
    """Each of this account's report automations, once: its runs go to the Assistant folder from now on, and
    the chats it already made move there (not a pinned one, or one the person filed elsewhere). Once, so one
    taken out of the folder later stays out. Returns how many chats moved, or None with nothing to file."""
    from open_webui.config import Config
    from open_webui.internal.db import get_async_db_context
    from open_webui.models.automations import Automation
    from open_webui.models.chats import Chat
    from open_webui.models.folders import FolderForm, Folders
    from sqlalchemy import or_, update

    filed = list(await Config.get("binarystar.journal_filed") or [])
    async with get_async_db_context() as db:
        new = [a.id for a in await _automations(db, user_id) if a.id not in filed]
    if not new:
        return None
    mine = await Folders.get_folders_by_user_id(user_id) or []
    folder = next((f for f in mine if (f.meta or {}).get("binarystar") == "journal"), None) \
        or await Folders.insert_new_folder(user_id, FolderForm(**FOLDER))
    if not folder:
        raise RuntimeError("the Assistant folder could not be made")
    async with get_async_db_context() as db:
        await db.execute(update(Automation).where(Automation.id.in_(new), Automation.folder_id.is_(None))
                         .values(folder_id=folder.id))
        moved = await db.execute(update(Chat).where(
            Chat.user_id == user_id, Chat.meta["automation_id"].as_string().in_(new), Chat.folder_id.is_(None),
            or_(Chat.pinned.is_(False), Chat.pinned.is_(None))).values(folder_id=folder.id)
            .execution_options(synchronize_session=False))
        await db.commit()
    await Config.upsert({"binarystar.journal_filed": filed + new})
    return moved.rowcount
