"""Time to leave.

For an event with an address, the watcher works out the drive (from home, or from the event just before
it) and says when to leave. OSRM knows no traffic, so a margin goes on top: 20% of the drive and at
least 10 minutes, 40% in weekday rush hours, or the minutes the user set.
"""
import re, time
from datetime import datetime, timedelta

from .calendar import events_between
from .core import WATCHER, chat_link, local_day, watch_log
from .google import calendar_on, mail_on
from .push import push_on, send_push
from .weather import PLACES, drive, geocode, km_between, place_name, units


LEAVE_AHEAD = 5 * 60        # the alert this long before the time to leave


LEAVE_LOOK = 6 * 3600       # events starting within this long are planned


LEAVE_MIN_KM = 2            # nearer than this: no alert


LEAVE_MAX_DRIVE = 5 * 3600  # longer drives: a trip (flight or a day's drive), not an alert


def rush(t):
    return t.weekday() < 5 and (7 <= t.hour < 10 or 16 <= t.hour < 19)


def margin(seconds, arrive, buffer=0):
    if buffer:
        return int(buffer) * 60
    return max(600, int(seconds * (0.4 if rush(arrive) else 0.2)))


def fmt_minutes(s):
    m = int(round(s / 60))
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def drive_plan(to, arrive, origin=None, buffer=0):
    """(leave_at, seconds, metres, margin, origin's name) to reach a place by a time, or None."""
    h = PLACES.load().get("home")
    start = origin or h
    dest = geocode(to)
    if not start or not dest or km_between(start, dest) < LEAVE_MIN_KM:
        return None
    road = drive(start, dest)
    if not road or road[0] > LEAVE_MAX_DRIVE:
        return None
    extra = margin(road[0], arrive, buffer)
    return arrive - timedelta(seconds=road[0] + extra), road[0], road[1], extra, \
        "home" if start is h else place_name(start)


def drive_time(to, arrive="", start=""):
    if not str(to or "").strip():
        raise ValueError("give where to: an address, a place or a town")
    h = PLACES.load().get("home")
    origin = None
    if str(start or "").strip():
        origin = geocode(start)
        if not origin:
            raise ValueError(f"no place called {str(start)[:80]!r} was found")
    elif not h:
        return "Home isn't set: ask the user for their town or ZIP code and save it with weather_home, or give start."
    dest = geocode(to)
    if not dest:
        raise ValueError(f"no place called {str(to)[:80]!r} was found: try the full address, or a town with its state")
    road = drive(origin or h, dest)
    frm = place_name(origin) if origin else "home"
    if not road:
        km = km_between(origin or h, dest)
        return f"No road route from {frm} to {place_name(dest)} ({km:.0f} km in a straight line): too far, or over water."
    dist = f"{road[1] / 1609.34:.0f} mi" if units() == "imperial" else f"{road[1] / 1000:.0f} km"
    out = (f"From {frm} to {str(to).strip()[:80]} ({place_name(dest)}): {dist}, about {fmt_minutes(road[0])} by car "
           "without traffic (OSRM).")
    if str(arrive or "").strip():
        m = re.fullmatch(r"(?:(\d{4}-\d{2}-\d{2}|today|tomorrow)[ T])?(\d{1,2}):(\d{2})", str(arrive).strip().lower())
        if not m:
            raise ValueError("arrive is a time like 15:00, or 2026-12-22 15:00")
        day = local_day(m[1] or "today")
        at = day.replace(hour=int(m[2]), minute=int(m[3]))
        w = WATCHER.load()
        extra = margin(road[0], at, w.get("leave_buffer", 0))
        leave = at - timedelta(seconds=road[0] + extra)
        out += (f" To arrive by {at:%a %H:%M}: leave by {leave:%H:%M} ({fmt_minutes(extra)} of margin for traffic"
                + (", rush hour" if rush(at) and not w.get("leave_buffer") else "") + ").")
    return out


def leave_once():
    """Every 5 minutes: plan the next hours' events with an address, and say when to leave, once each."""
    with WATCHER.lock:
        w = WATCHER.load()
    now = time.time()
    if not (w["on"] and w["paused_until"] < now and w.get("leave", True) and push_on() and mail_on() and calendar_on()) \
            or now - w.get("leave_checked", 0) < 300 or not PLACES.load().get("home"):
        return
    with WATCHER.lock:
        w = WATCHER.load()
        w["leave_checked"] = now
        WATCHER.save(w)
    local = datetime.now().astimezone()
    events = [e for e in events_between(local - timedelta(hours=4), local + timedelta(seconds=LEAVE_LOOK))
              if not e["all_day"] and not e["declined"] and not e["free"]]
    for i, e in enumerate(events):
        key = f"g:{e['calendar']}:{e['id']}:{int(e['start'].timestamp())}"   # check_meetings' key: one replaces the other
        if e["start"] <= local or not e["location"] or e["location"].startswith(("http://", "https://")) \
                or key in w.get("left", {}) or (w.get("flights", True) and re.match(r"(?i)\s*flight\b", e["title"])):
            continue
        before = next((p for p in reversed(events[:i]) if p["location"] and p["end"] <= e["start"]
                       and e["start"] - p["end"] <= timedelta(hours=3) and not p["location"].startswith("http")), None)
        origin = geocode(before["location"]) if before else None
        try:
            plan = drive_plan(e["location"], e["start"], origin, w.get("leave_buffer", 0))
        except (OSError, ValueError) as err:
            print(f"leave: planning {e['title']!r} failed: {err!r}", flush=True)
            continue
        if not plan:
            continue
        leave_at, secs, metres, extra, frm = plan
        if now < leave_at.timestamp() - LEAVE_AHEAD:
            continue
        late = now > leave_at.timestamp() + 60
        dist = f"{metres / 1609.34:.0f} mi" if units() == "imperial" else f"{metres / 1000:.0f} km"
        title = (f"Leave now: {e['title']}" if late else f"Leave by {leave_at:%H:%M}: {e['title']}")[:200]
        body = (f"{e['start']:%H:%M} at {e['location'][:120]}\n{fmt_minutes(secs)} from {frm} ({dist})"
                f" + {fmt_minutes(extra)} for traffic" + (" (rush hour)" if rush(e["start"]) and not w.get("leave_buffer") else "")
                + (f"\nYou're {fmt_minutes(now - leave_at.timestamp())} behind: say you'll be late?" if late else ""))
        try:
            send_push(body, title, "high", chat_link(f"I'm leaving for \"{e['title'][:120]}\" at {e['start']:%H:%M}: "
                                                     "how long is the drive (drive_time), and anything I should bring?"))
        except (OSError, ValueError) as err:
            print(f"leave: the notification failed: {err}", flush=True)
            continue
        with WATCHER.lock:
            w = WATCHER.load()
            w.setdefault("left", {})[key] = int(now)
            w["reminded"][key] = int(now)          # no second "in 15 min" for the same event
            w["left"] = {k: v for k, v in w["left"].items() if v > now - 2 * 86400}
            watch_log(w, f"time to leave: {e['title']}")
            WATCHER.save(w)


LEAVE_TOOLS = [
    {"name": "drive_time",
     "description": "The drive by car to a place (an address, a place or a town), from home or from start: the "
                    "distance and time without traffic, and with arrive, when to leave (a margin for traffic added).",
     "inputSchema": {"type": "object", "required": ["to"], "properties": {
         "to": {"type": "string"},
         "arrive": {"type": "string", "description": "Like 15:00, or 2026-12-22 15:00"},
         "start": {"type": "string", "description": "Where from, when not home"}}}},
]
