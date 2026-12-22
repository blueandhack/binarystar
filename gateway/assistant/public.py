"""What the hub may see (/public, the hub's state folder): counts across accounts, and the chat page
owner's reminders (what and when only), never what mail says.
"""
import json, os, time

from .check import DAILY_CHECK
from .core import ACCOUNT, ACCOUNT_ID, MEMORY, OWNER, PUBLIC, WATCHER, accounts, chat_page_accounts
from .google import drafts_on, mail_on
from .push import devices
from .reminders import REMINDERS


def publish_public():
    """What the hub shows (it reads state/ as /vpn-state): counts across accounts, one line per account for
    its Assistant page (what each has set up, never what it holds: no mail, reminder texts or memories),
    and the owner's reminders (what and when, no mail ids or addresses)."""
    if not PUBLIC.is_dir():
        return
    total = {"accounts": 0, "gmail": 0, "drafts": 0, "devices": 0, "reminders": 0, "memories": 0, "about_you": 0,
             "memory_changed": 0}
    mine, rows = [], {}
    now = time.time()
    for p in chat_page_accounts():
        if ACCOUNT_ID.fullmatch(str(p.get("id") or "")):
            rows[p["id"]] = {"id": p["id"], "name": str(p.get("name") or "")[:60], "role": p.get("role") or "",
                             "owner": bool(p.get("owner")), "active": int(p.get("active") or 0),
                             "brief": bool(p.get("brief")), "brief_next": int(p.get("brief_next") or 0), "uses": False}
    for a in accounts():
        tok = ACCOUNT.set(a)
        try:
            w = WATCHER.load()
            items = REMINDERS.load()["items"]
            m = MEMORY.get(a) or {}
            c = DAILY_CHECK.load()
            rows.setdefault(a, {"id": a, "name": "", "role": "", "owner": False, "active": 0, "brief": False,
                                "brief_next": 0}).update(
                uses=True, devices=len(devices()), reminders=len(items),
                next_reminder=min((x["at"] for x in items), default=0),
                watcher="off" if not w["on"] else "paused" if w["paused_until"] > now else "on",
                paused_until=int(w["paused_until"]), quiet=w["quiet"], mail_watch=bool(w["mail"]),
                meetings=bool(w["meetings"]), sent_today=int(w["sent_today"]) if w["day"] == time.strftime("%Y-%m-%d") else 0,
                daily_limit=int(w["daily_limit"]), last_check=int(w["last_check"]),
                memories=m.get("count", 0), about_you=m.get("about_you", 0),
                check={"t": int(c.get("t") or 0), "ok": bool(c.get("ok")), "calls": len(c.get("results") or []),
                       "failed": [{"name": r["name"], "note": r["note"]} for r in c.get("results") or []
                                  if not r.get("ok")][:8]} if c else None)
        finally:
            ACCOUNT.reset(tok)
    for a in accounts():
        tok = ACCOUNT.set(a)
        try:
            total["accounts"] += 1
            total["gmail"] += mail_on()
            total["drafts"] += drafts_on()
            total["devices"] += len(devices())
            items = REMINDERS.load()["items"]
            total["reminders"] += len(items)
            m = MEMORY.get(a) or {}
            total["memories"] += m.get("count", 0)
            total["about_you"] += m.get("about_you", 0)
            total["memory_changed"] = max(total["memory_changed"], m.get("changed", 0))
            if a == OWNER.get("id"):
                mine = [{"id": x["id"], "kind": x["kind"], "text": x["text"][:200], "at": x["at"],
                         "repeat": x.get("repeat") or ""} for x in sorted(items, key=lambda x: x["at"])]
        finally:
            ACCOUNT.reset(tok)
    now = int(time.time())
    order = sorted(rows.values(), key=lambda r: (not r["owner"], not r["uses"], r["name"].lower(), r["id"]))
    for name, data in (("accounts.json", {**total, "people": order, "updated": now}), ("reminders.json", {"items": mine, "updated": now}),
                       ("memory.json", {"count": total["memories"], "about_you": total["about_you"],
                                        "changed": total["memory_changed"], "updated": now})):
        tmp = PUBLIC / (name + ".tmp")
        tmp.write_text(json.dumps(data))
        os.chmod(tmp, 0o644)
        os.replace(tmp, PUBLIC / name)
