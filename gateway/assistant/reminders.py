"""Reminders and follow-ups.

The watcher's thread checks them every 30 seconds, whether the watcher is on or not (the person asked for
each one). A reminder goes off at its time, quiet hours or not; a follow-up looks at the thread every 15
minutes and goes quiet once an answer comes, and at its time says nobody answered, after quiet hours.
Setting or cancelling one waits for the person's Allow (gateway/approvals.py), so a mail can't plant one.
They stay in the account's reminders.json.
"""
import re, secrets, time
from datetime import datetime, timedelta

from .core import Store, WATCHER, chat_link, quiet_now
from .dates import date_mark
from .google import gmail, mail_on
from .mail import headers, my_address, sender, sender_name
from .push import push_on, send_push


REM_MAX = 100


REPEATS = ("daily", "weekdays", "weekly", "monthly")


REMINDERS = Store("reminders.json", {"items": [], "done": []})


def when_text(t):
    d = datetime.fromtimestamp(t).astimezone()
    today = datetime.now().astimezone().date()
    day = "today" if d.date() == today else "tomorrow" if (d.date() - today).days == 1 else d.strftime("%a %b %-d")
    return f"{day} {d.strftime('%H:%M')}"


def parse_time(at=None, in_minutes=None, name="at"):
    """A local time like 2026-12-20 15:00 (or 2026-12-20T15:00), or minutes from now: an epoch."""
    now = time.time()
    if in_minutes not in (None, ""):
        t = now + max(1, int(in_minutes)) * 60
    elif at:
        text = str(at).strip().replace("T", " ")
        text = re.sub(r"(:\d{2})(:\d{2})?(\.\d+)?([+-]\d{2}:?\d{2}|Z)?$", r"\1", text)
        try:
            t = datetime.strptime(text, "%Y-%m-%d %H:%M").astimezone().timestamp()
        except ValueError:
            try:
                t = datetime.strptime(text, "%Y-%m-%d").replace(hour=9).astimezone().timestamp()
            except ValueError:
                raise ValueError(f"{name} is a local date and time like 2026-12-20 15:00") from None
    else:
        raise ValueError(f"give {name} (a local date and time like 2026-12-20 15:00) or in_minutes")
    if t < now - 60:
        raise ValueError(f"{when_text(t)} has passed; it is {when_text(now)} now")
    if t > now + 366 * 86400:
        raise ValueError("at most a year ahead")
    return int(max(t, now))


def next_time(t, repeat, dom=None):
    """The next time after now; monthly keeps the day it was set for (dom), or the month's last. Steps in
    local wall-clock time (a naive datetime), so 09:00 stays 09:00 across daylight saving."""
    d = datetime.fromtimestamp(t)
    now = time.time()
    while d.timestamp() <= now:
        if repeat == "daily":
            d += timedelta(days=1)
        elif repeat == "weekly":
            d += timedelta(days=7)
        elif repeat == "weekdays":
            d += timedelta(days=1)
            while d.weekday() >= 5:
                d += timedelta(days=1)
        else:                            # monthly: the same day, or the month's last
            y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
            last = 29 if m == 2 and y % 4 == 0 and (y % 100 or y % 400 == 0) else 28 if m == 2 else \
                30 if m in (4, 6, 9, 11) else 31
            day = min(dom or d.day, last)
            d = d.replace(year=y, month=m, day=day)
    return int(d.timestamp())


def new_id(r):
    used = {x["id"] for x in r["items"] + r["done"]}
    while True:
        i = secrets.token_hex(2)
        if i not in used:
            return i


def rem_add(item):
    with REMINDERS.lock:
        r = REMINDERS.load()
        if len(r["items"]) >= REM_MAX:
            raise ValueError(f"{REM_MAX} reminders are set already: cancel some first")
        item = {"id": new_id(r), "created": int(time.time()), **item}
        r["items"].append(item)
        REMINDERS.save(r)
    return item


def remind_me(text, at=None, in_minutes=None, repeat=None, mail_date=None):
    text = re.sub(r"\s+", " ", str(text or "")).strip()[:300]
    if not text:
        raise ValueError("give what to remind the user of")
    repeat = str(repeat or "").strip().lower() or None
    if repeat in ("none", "once", "no"):
        repeat = None
    if repeat and repeat not in REPEATS:
        raise ValueError("repeat is one of " + ", ".join(REPEATS))
    t = parse_time(at, in_minutes)
    item = rem_add({"kind": "remind", "text": text, "at": t, "repeat": repeat,
                    **({"dom": datetime.fromtimestamp(t).day} if repeat == "monthly" else {})})
    note = "" if push_on() else " No phone has notifications on yet (the chat page's Settings > Preferences), so it can't arrive."
    date_mark(mail_date, "reminder")
    return f"Reminder {item['id']} set for {when_text(item['at'])}{', ' + repeat if repeat else ''}: {text}.{note}"


def follow_up(by, message_id=None, sender=None, note=None):
    if not mail_on():
        raise ValueError("Gmail isn't connected: Connect in the chat page's Settings (Gmail)")
    at = parse_time(by, None, "by")
    note = re.sub(r"\s+", " ", str(note or "")).strip()[:200]
    item = {"kind": "follow", "at": at, "checked": 0}
    if message_id:
        m = gmail(f"/messages/{message_id}", format="metadata", metadataHeaders=["From", "To", "Subject"])
        h = headers(m.get("payload") or {})
        mine = my_address() and my_address() in h.get("from", "").lower()
        who = sender_name(h.get("to", "") if mine else h.get("from", "")) or "them"
        item.update(thread=m["threadId"], message=m["id"], since=int(m.get("internalDate") or 0) // 1000,
                    subject=(h.get("subject") or "(no subject)")[:200], who=who)
        if replied(item):
            return f"{who} has already answered \"{item['subject']}\" since it was sent: nothing to wait for."
        what = f"{who} hasn't answered \"{item['subject']}\""
    elif sender:
        sender = re.sub(r"[()\"]", "", str(sender)).strip()[:120]
        if not sender:
            raise ValueError("give message_id or sender")
        item.update(query=sender, since=int(time.time()), subject="", who=sender)
        what = f"no mail from {sender} has come"
    else:
        raise ValueError("give message_id (the mail waiting for an answer, from mail_search) or sender")
    item["text"] = (f"waiting: {what}" + (f" ({note})" if note else ""))[:300]
    item = rem_add(item)
    return (f"Follow-up {item['id']}: if {what} by {when_text(at)}, the user's phone gets a notification. "
            "It goes quiet by itself once an answer comes.")


def replied(item):
    """Whether an answer came: a later message in the thread not from the user, or mail from the sender."""
    if item.get("thread"):
        t = gmail(f"/threads/{item['thread']}", format="metadata", metadataHeaders=["From"])
        me = my_address()
        for m in t.get("messages") or []:
            if int(m.get("internalDate") or 0) // 1000 > item["since"] and \
                    not (me and me in headers(m.get("payload") or {}).get("from", "").lower()):
                return True
        return False
    found = gmail("/messages", q=f"from:({item['query']}) after:{item['since']}", maxResults=1)
    return bool(found.get("messages"))


def reminders_once():
    """Every 30 s: reminders that are due, and follow-ups (checked every 15 minutes, and at their time)."""
    now = time.time()
    with REMINDERS.lock:
        r = REMINDERS.load()
        changed = False
        for x in list(r["items"]):
            if x["kind"] == "remind":
                if x["at"] > now:
                    continue
                try:
                    send_push(x["text"], "Reminder", "high",
                              chat_link(f"My reminder just went off: \"{x['text']}\". Help me get it done."))
                    result = "sent"
                except (OSError, ValueError) as e:
                    if now - x["at"] < 600:
                        continue                         # try again for ten minutes
                    result = f"not sent: {e}"
                print(f"reminders: {x['id']} {result}", flush=True)
                if x.get("repeat"):
                    x["at"] = next_time(x["at"], x["repeat"], x.get("dom"))
                else:
                    r["items"].remove(x)
                    r["done"] = (r["done"] + [{**x, "result": result, "ended": int(now)}])[-20:]
                changed = True
                continue
            due = x["at"] <= now
            if not due and now - x.get("checked", 0) < 900 or due and quiet_now(WATCHER.load(), now):
                continue
            try:
                answered = mail_on() and replied(x)
                x["checked"] = int(now)
                changed = True
            except (OSError, ValueError) as e:
                if not due or now - x["at"] < 6 * 3600:
                    continue
                answered, x["error"] = False, str(e)[:200]
            if answered:
                result = "answered"
            elif due:
                sent = when_text(x["since"]) if x.get("subject") else ""
                try:
                    send_push((f"\"{x['subject']}\", sent {sent}" if x.get("subject") else x["text"]) +
                              (" (couldn't check the mail)" if x.get("error") else ""),
                              f"No answer from {x['who']}"[:200], "high",
                              chat_link(f"{x['who']} hasn't answered " +
                                        (f"\"{x['subject']}\" (mail id {x['message']}). Read it with mail_read and draft "
                                         "a short, friendly follow-up I can send (as a Gmail draft, if you can)." if x.get("message") else
                                         f"yet ({x['text']}). Help me decide what to do: search my mail for the "
                                         "last message with them (mail_search) and draft a short note.")))
                    result = "no answer: sent"
                except (OSError, ValueError) as e:
                    if now - x["at"] < 600:
                        continue
                    result = f"no answer: not sent: {e}"
            else:
                continue
            print(f"reminders: follow-up {x['id']} {result}", flush=True)
            r["items"].remove(x)
            r["done"] = (r["done"] + [{**x, "result": result, "ended": int(now)}])[-20:]
            changed = True
        if changed:
            REMINDERS.save(r)


def reminders():
    r = REMINDERS.load()
    if not r["items"]:
        out = ["No reminders or follow-ups are set."]
    else:
        out = [f"{len(r['items'])} set, soonest first:"]
        for x in sorted(r["items"], key=lambda x: x["at"]):
            kind = "follow-up" if x["kind"] == "follow" else "reminder"
            out.append(f"- {x['id']} ({kind}) {when_text(x['at'])}{', ' + x['repeat'] if x.get('repeat') else ''}: {x['text']}")
    if r["done"]:
        out += ["", "Recently done:"] + [f"- {x['id']} {when_text(x['ended'])}: {x['text']} ({x['result']})"
                                         for x in r["done"][-5:]]
    return "\n".join(out)


def reminder_cancel(id):
    with REMINDERS.lock:
        r = REMINDERS.load()
        x = next((x for x in r["items"] if x["id"] == str(id).strip()), None)
        if not x:
            raise ValueError(f"no reminder {id!r} is set (reminders lists them)")
        r["items"].remove(x)
        r["done"] = (r["done"] + [{**x, "result": "cancelled", "ended": int(time.time())}])[-20:]
        REMINDERS.save(r)
    return f"Cancelled {x['id']}: {x['text']}."


REMINDER_TOOLS = [
    {"name": "remind_me",
     "description": "A notification on the user's phone at a time they name, once or repeating. Work out the local "
                    "date and time from what they said (or minutes from now). Only when the user asks.",
     "inputSchema": {"type": "object", "required": ["text"], "properties": {
         "text": {"type": "string", "description": "What to remind them of, in their words"},
         "at": {"type": "string", "description": "Local date and time, like 2026-12-20 15:00"},
         "in_minutes": {"type": "integer", "description": "Instead of at: minutes from now"},
         "repeat": {"type": "string", "enum": list(REPEATS)},
         "mail_date": {"type": "string", "description": "When it is for a date from mail_dates: its id, so it "
                                                        "isn't offered again"}}}},
    {"name": "follow_up",
     "description": "Notify the user's phone if nobody has answered a mail by a time: give message_id (the mail "
                    "waiting for an answer, usually one they sent: find it with mail_search, e.g. in:sent to:sam) or "
                    "sender (whose mail they're waiting for). It goes quiet by itself once an answer comes. Only "
                    "when the user asks.",
     "inputSchema": {"type": "object", "required": ["by"], "properties": {
         "by": {"type": "string", "description": "Local date and time, like 2026-12-20 17:00"},
         "message_id": {"type": "string"}, "sender": {"type": "string", "description": "A name or email address"},
         "note": {"type": "string"}}}},
    {"name": "reminders", "description": "The reminders and follow-ups that are set, with their ids, and the last few done.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "reminder_cancel", "description": "Cancel a reminder or follow-up by its id (from reminders). Only when the user asks.",
     "inputSchema": {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}}},
]
