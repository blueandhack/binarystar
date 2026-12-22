"""pollux's Assistant as the hub sees it (gateway/assistant/public.py, host/gmail.py): counts and states
per account, never what mail, a reminder or a memory says; and the Assistant page's buttons.
"""
import json
import pathlib
import re
import secrets
import time

from .base import PEER_URL, read_json, to_peer, write_atomic


# The assistant's Gmail (host/gmail.py, pollux): each account on the chat page connects its own, in its
# Settings (open-webui/webpush.py); the hub shows only how many have, from gmail.json.
GMAIL_PUBLIC = pathlib.Path("/vpn-state/gmail.json")

# Counts across the assistant's accounts, and one line per account for the Assistant page
# (gateway/assistant/public.py): what each has set up, never what it holds
ACCOUNTS_PUBLIC = pathlib.Path("/vpn-state/assistant/accounts.json")
CHECK_NOW = pathlib.Path("/vpn-state/assistant/check-now")    # Check now: the assistant runs its checks

# Each account's Gmail as host/gmail.py keeps it (connected, the address, drafts, a refusal), and where the
# Assistant page's Disconnect goes: the same folder of asks as the chat page's (host/gmail.py request)
GMAIL_USERS = pathlib.Path("/vpn-state/gmail/users.json")
GMAIL_ASKS = pathlib.Path("/vpn-state/gmail-asks")
ACCOUNT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

# The chat page owner's reminders and follow-ups (gateway/assistant/public.py writes what and when, nothing more)
REMINDERS_PUBLIC = pathlib.Path("/vpn-state/assistant/reminders.json")

# What the chat page remembers for its accounts: how many memories and when one last changed, never what they say
MEMORY_PUBLIC = pathlib.Path("/vpn-state/assistant/memory.json")


def gmail():
    """How many accounts connected Gmail (host/gmail.py's gmail.json), how many with drafts, how many Google
    refuses now, and how many accounts use the assistant; None on a box where it isn't installed."""
    g = read_json(GMAIL_PUBLIC)
    if g is None:
        return None
    a = read_json(ACCOUNTS_PUBLIC, {})
    return {"client": bool(g.get("client_id") and g.get("redirect_uri")), "accounts": int(g.get("accounts") or 0),
            "drafts": int(g.get("drafts") or 0), "errors": int(g.get("errors") or 0),
            "users": int(a.get("accounts") or 0), "phones": int(a.get("devices") or 0)}


def reminders():
    """The assistant's reminders and follow-ups, soonest first; None on a box without the assistant."""
    r = read_json(REMINDERS_PUBLIC)
    if r is None:
        return None
    return [{"kind": x.get("kind"), "text": str(x.get("text") or "")[:200], "at": int(x.get("at") or 0),
             "repeat": x.get("repeat") or ""} for x in (r.get("items") or [])[:20]]


def gmail_pending():
    """Accounts with a Connect or Disconnect that host/gmail.py hasn't carried out yet."""
    busy = set()
    for f in GMAIL_ASKS.glob("*.ask"):
        try:
            busy.add(json.loads(f.read_text()).get("user"))
        except (OSError, ValueError):
            pass
    return busy


def assistant_page():
    """The Assistant page: each chat page account, what its Assistant has (Gmail, phones, reminders, watcher,
    memories, brief: states and counts, never mail or what a reminder or memory says), and the setup. None
    on a box without the assistant."""
    a = read_json(ACCOUNTS_PUBLIC)
    if a is None:
        return None
    g, pub = read_json(GMAIL_USERS, {}), read_json(GMAIL_PUBLIC, {})
    mail, busy = g.get("users") or {}, gmail_pending()
    people = []
    for r in a.get("people") or []:
        if not ACCOUNT_ID.fullmatch(str(r.get("id") or "")):
            continue
        m = mail.get(r["id"]) or {}
        people.append({**{k: r.get(k) for k in ("id", "name", "role", "owner", "active", "brief", "brief_next", "uses",
                                                  "devices", "reminders", "next_reminder", "watcher", "paused_until",
                                                  "quiet", "mail_watch", "meetings", "sent_today", "daily_limit",
                                                  "last_check", "memories", "about_you")},
                       "check": check_view(r.get("check")),
                       "gmail": {"connected": bool(m.get("connected")), "account": str(m.get("account") or "")[:120],
                                 "drafts": bool(m.get("drafts")), "calendar": str(m.get("calendar") or "")[:8], "drive": bool(m.get("drive")),
                                 "error": str(m.get("error") or "")[:200],
                                 "since": int(m.get("t") or 0), "busy": r["id"] in busy}})
    c = g.get("client") or {}
    return {"people": people, "updated": int(a.get("updated") or 0),
            "client": bool(c.get("client_id") or pub.get("client_id")),
            "redirect_uri": str(c.get("redirect_uri") or pub.get("redirect_uri") or "")[:200],
            "gmail_t": int(pub.get("t") or 0)}


def check_view(c):
    """An account's last check, as the assistant published it: when, ok, how many calls, what failed."""
    if not isinstance(c, dict):
        return None
    return {"t": int(c.get("t") or 0), "ok": bool(c.get("ok")), "calls": int(c.get("calls") or 0),
            "failed": [{"name": str(f.get("name") or "")[:40], "note": str(f.get("note") or "")[:160]}
                       for f in (c.get("failed") or [])[:8] if isinstance(f, dict)]}


def assistant_change(want, user, passed_on=False):
    """The Assistant page's buttons. Disconnect: revoke one account's Gmail at Google and delete it from
    pollux (host/gmail.py, as the chat page's own Disconnect does). Check now: the assistant runs each
    account's check within 30 seconds. On castor, pass it on to pollux's hub."""
    if want not in ("disconnect", "check") or (want == "disconnect" and not ACCOUNT_ID.fullmatch(str(user or ""))):
        return 400, {"error": "want disconnect and an account, or check"}
    if assistant_page() is None:
        if passed_on or not PEER_URL:
            return 404, {"error": "the assistant isn't on this box"}
        return to_peer("/api/assistant", {"want": want, "user": user})
    if want == "check":
        CHECK_NOW.write_text(str(int(time.time())))
        return 200, {"ok": True}
    nonce = secrets.token_hex(8)     # host/gmail.py takes each *.ask once; the hidden .tmp isn't one
    write_atomic(GMAIL_ASKS / f"{nonce}.ask", json.dumps({"action": "disconnect", "user": user, "nonce": nonce}),
                 0o600, GMAIL_ASKS / f".{nonce}.tmp")
    return 200, {"ok": True}


def memory():
    """How many memories the chat page keeps for the assistant's accounts (it counts them); None without it."""
    m = read_json(MEMORY_PUBLIC)
    if m is None:
        return None
    return {"count": int(m.get("count") or 0), "about_you": int(m.get("about_you") or 0),
            "changed": int(m.get("changed") or 0), "updated": int(m.get("updated") or 0)}
