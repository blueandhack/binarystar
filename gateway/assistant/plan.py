"""Plan my week.

The person asks the Assistant to plan their week (or the weekly review offers it). week_plan shows each
day's events and free time within their working hours, and the blocks planned before; the model gathers
what needs their time from the other tools (action items, dates from mail, cases, bills, mail to answer)
and proposes blocks; plan_add puts the whole set on their primary calendar in one call, so one Allow.
Each block carries a private mark (PLAN_TAG), so week_plan shows them as planned and plan_clear removes
only them, never an event the person made.
"""
import re, urllib.parse
from datetime import datetime, timedelta

from .calendar import PLAN_TAG, busy_times, event_line, event_view, events_between, free_slots, writable_calendar
from .core import account, hhmm, hm, is_day, local_day, local_time
from .dates import date_mark
from .google import CALS, calendars, gcal
from .mail import UNTRUSTED


PLAN_MAX = 20           # blocks in one plan_add


PLAN_AHEAD = 15         # days ahead a block may start


def week_plan(start=None, days=7, day_start="09:00", day_end="18:00", minutes=30):
    t0 = local_day(start)
    days = max(1, min(int(days or 7), 14))
    need = max(15, min(int(minutes or 30), 240))
    day_start, day_end = hhmm(day_start, "09:00"), hhmm(day_end, "18:00")
    if day_end <= day_start:
        raise ValueError("day_end comes before day_start")
    found = events_between(t0, t0 + timedelta(days=days), limit=500)
    busy = busy_times(found)
    cals = len(calendars())
    out, planned = [], 0
    for i in range(days):
        day = t0 + timedelta(days=i)
        todays = [e for e in found if e["start"].date() == day.date() or (e["all_day"] and e["start"] <= day < e["end"])]
        slots = free_slots(day, busy, day_start, day_end, need)
        free = sum((b - a).total_seconds() for a, b in slots) / 3600
        mine = [e for e in todays if e["planned"]]
        planned += len(mine)
        head = f"{day:%a %Y-%m-%d}" + (" (weekend)" if day.weekday() >= 5 else "")
        lines = [f"{head}: {len(todays) - len(mine)} event(s), {free:.1f} h free between {day_start} and {day_end}"]
        for e in todays:
            if e["planned"]:
                lines.append(f"  - planned block: {hm(e['start'])}-{hm(e['end'])} {e['title']}  [id {e['id']}]")
            else:
                lines.append("  - " + event_line(e, cals).split("\n")[0])
        lines.append("  free: " + (", ".join(f"{hm(a)}-{hm(b)}" for a, b in slots) or "nothing"))
        out.append("\n".join(lines))
    return (UNTRUSTED + f"The week from {t0:%a %Y-%m-%d}, {days} day(s); free means {need} min or more between "
            f"{day_start} and {day_end}, around events that take time (all-day, declined and free events don't). "
            f"{planned} block(s) planned before with the Assistant.\n\n" + "\n\n".join(out)
            + "\n\nTo plan: gather what needs the user's time (open action items, dates from mail, cases on them, "
              "bills, mail to answer, what they tell you), propose blocks in the free time, and when they agree, "
              "plan_add with all of them at once. plan_clear removes planned blocks not yet started.")


def plan_add(blocks):
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("give blocks: a list of {title, start, minutes}")
    if len(blocks) > PLAN_MAX:
        raise ValueError(f"at most {PLAN_MAX} blocks at once")
    now = datetime.now().astimezone()
    want = []
    for b in blocks:
        if not isinstance(b, dict) or not str(b.get("title") or "").strip() or not b.get("start"):
            raise ValueError("each block needs a title and a start (YYYY-MM-DD HH:MM)")
        st = local_time(b["start"])
        if is_day(b["start"]):
            raise ValueError(f"{b['title']}: give a start time, not only a day")
        mins = max(15, min(int(b.get("minutes") or 60), 240))
        if st < now - timedelta(minutes=5) or st > now + timedelta(days=PLAN_AHEAD):
            raise ValueError(f"{b['title']}: {st:%a %Y-%m-%d %H:%M} is in the past or more than {PLAN_AHEAD} days ahead")
        want.append({"title": re.sub(r"\s+", " ", str(b["title"])).strip()[:120], "start": st,
                     "end": st + timedelta(minutes=mins), "why": re.sub(r"\s+", " ", str(b.get("why") or "")).strip()[:500],
                     "mail_date": str(b.get("mail_date") or "").strip() or None})
    want.sort(key=lambda x: x["start"])
    busy = busy_times(events_between(min(x["start"] for x in want), max(x["end"] for x in want), limit=500))
    cal = writable_calendar("primary")
    made, skipped, taken = [], [], []
    for x in want:
        clash = next((f"{hm(s)}-{hm(e)}" for s, e in busy + taken if s < x["end"] and x["start"] < e), None)
        if clash:
            skipped.append(f"{x['title']} ({x['start']:%a %b %-d %H:%M}): overlaps {clash}")
            continue
        body = {"summary": x["title"], "start": {"dateTime": x["start"].isoformat()}, "end": {"dateTime": x["end"].isoformat()},
                "description": (x["why"] + "\n\n" if x["why"] else "") + "Planned with the Assistant (plan my week). "
                               "Move or delete it like any event.",
                "transparency": "opaque", "extendedProperties": {"private": {PLAN_TAG: "1"}}}
        got = gcal(f"/calendars/{urllib.parse.quote(cal['id'], safe='')}/events", "POST", body, sendUpdates="none")
        taken.append((x["start"], x["end"]))
        date_mark(x["mail_date"], "calendar")
        made.append(f"{x['start']:%a %b %-d} {hm(x['start'])}-{hm(x['end'])} {x['title']}  [id {got.get('id')}]")
    CALS.pop(account(), None)
    return ((f"Added {len(made)} block(s) to {cal['name']}:\n" + "\n".join("- " + m for m in made) if made else "No blocks added.")
            + ("\nLeft out, because the time is taken:\n" + "\n".join("- " + m for m in skipped) if skipped else ""))


def plan_clear(start=None, days=7, ids=None):
    """Remove planned blocks (only those, and only ones not yet started): all in the days given, or the ids."""
    cal = writable_calendar("primary")
    now = datetime.now().astimezone()
    t0 = max(local_day(start), now)
    days = max(1, min(int(days or 7), PLAN_AHEAD))
    only = {str(i).strip() for i in (ids or []) if str(i).strip()}
    got = gcal(f"/calendars/{urllib.parse.quote(cal['id'], safe='')}/events", timeMin=t0.isoformat(),
               timeMax=(local_day(start) + timedelta(days=days)).isoformat(), singleEvents="true", orderBy="startTime",
               maxResults=250, privateExtendedProperty=f"{PLAN_TAG}=1")
    gone = []
    for e in got.get("items", []):
        v = event_view(e, cal)
        if not v["planned"] or v["all_day"] or v["start"] < now or (only and v["id"] not in only):
            continue
        gcal(f"/calendars/{urllib.parse.quote(cal['id'], safe='')}/events/{urllib.parse.quote(v['id'], safe='')}",
             "DELETE", sendUpdates="none")
        gone.append(f"{v['start']:%a %b %-d} {hm(v['start'])} {v['title']}")
    if not gone:
        return "No planned blocks to remove" + (" with those ids" if only else " in those days") + " (blocks already started stay)."
    return f"Removed {len(gone)} planned block(s):\n" + "\n".join("- " + g for g in gone)


PLAN_READ_TOOLS = [
    {"name": "week_plan",
     "description": "The user's week for planning: each day's events, its free time within their working hours, and "
                    "the blocks planned before with the Assistant (with ids). Use it when they ask to plan their week "
                    "or a day, or where their time goes.",
     "inputSchema": {"type": "object", "properties": {
         "start": {"type": "string", "description": "The first day, YYYY-MM-DD, today or tomorrow (default today)"},
         "days": {"type": "integer", "description": "How many days (default 7, up to 14)"},
         "day_start": {"type": "string", "description": "Working hours start, HH:MM (default 09:00)"},
         "day_end": {"type": "string", "description": "Working hours end, HH:MM (default 18:00)"},
         "minutes": {"type": "integer", "description": "The shortest free time worth listing (default 30)"}}}},
]


PLAN_WRITE_TOOLS = [
    {"name": "plan_add",
     "description": "Put a planned set of time blocks on the user's calendar in one call, after they agreed to the "
                    "plan: focus time for a task, prep for a meeting, time to pay a bill or answer mail. Nobody is "
                    "invited; a block that overlaps an event is left out and said. Waits for the user's Allow: say "
                    "they are added only after it succeeded.",
     "inputSchema": {"type": "object", "required": ["blocks"], "properties": {
         "blocks": {"type": "array", "maxItems": PLAN_MAX, "items": {"type": "object", "required": ["title", "start"], "properties": {
             "title": {"type": "string", "description": "What the time is for, short: Draft the Q1 budget"},
             "start": {"type": "string", "description": "YYYY-MM-DD HH:MM, local time"},
             "minutes": {"type": "integer", "description": "Its length, 15 to 240 (default 60)"},
             "why": {"type": "string", "description": "One line: where it comes from (the meeting, email or deadline)"},
             "mail_date": {"type": "string", "description": "When it is for a date from mail_dates: its id"}}}}}}},
    {"name": "plan_clear",
     "description": "Remove blocks planned with the Assistant that haven't started (never the user's other events): "
                    "all in the days given, or only the ids week_plan showed. For re-planning, when the user asks. "
                    "Waits for the user's Allow.",
     "inputSchema": {"type": "object", "properties": {
         "start": {"type": "string", "description": "The first day, YYYY-MM-DD or today (default today)"},
         "days": {"type": "integer", "description": "How many days (default 7)"},
         "ids": {"type": "array", "items": {"type": "string"}, "description": "Only these blocks"}}}},
]
