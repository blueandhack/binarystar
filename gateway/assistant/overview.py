"""The Overview page.

The chat page's Overview (open-webui/brand/overview.js, through webpush.py's /api/binarystar/overview):
today, packages, what is waiting, money, trips and the watcher, in one answer for the signed-in account.
No model is asked: it reads what the assistant keeps, and Google and the weather (each part cached a
little while, so opening it again is quick and costs Gmail's quota nothing).
"""
import contextvars, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from .bank import bank_on, ov_bank
from .calendar import events_between
from .cases import CASES
from .core import WATCHER, account
from .google import calendar_on, mail_on
from .leave import drive_plan
from .mail import waiting_threads
from .money import MONEY, money_rows, per_month, subscriptions_view
from .packages import PACKAGES, PKG_SAY, packages_view
from .people import unanswered
from .prices import ov_prices
from .purchases import purchases_view
from .push import push_on
from .reminders import REMINDERS
from .weather import PLACES, WMO, drive, find_trips, forecast, place_name, units


# The chat page's notifications switch (open-webui/webpush.py passes these on, each for its own account).
OV_LOCK = threading.Lock()


OV_CACHE = {}


OV_TTL = {"events": 120, "weather": 1800, "waiting": 600, "unanswered": 600, "trips": 900}


def ov_cached(part, fn, fresh=False):
    key = (account(), part)
    with OV_LOCK:
        hit = OV_CACHE.get(key)
    if hit and not fresh and time.time() - hit[0] < OV_TTL[part]:
        return hit[1]
    value = fn()
    with OV_LOCK:
        OV_CACHE[key] = (time.time(), value)
        for k in [k for k, v in OV_CACHE.items() if time.time() - v[0] > 3600]:
            OV_CACHE.pop(k, None)
    return value


def ov_events():
    local = datetime.now().astimezone()
    end = (local + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
    buffer = WATCHER.load().get("leave_buffer", 0)
    out, planned = [], 0
    for e in events_between(local.replace(hour=0, minute=0, second=0, microsecond=0), end, limit=40):
        if e["declined"] or (not e["all_day"] and e["end"] <= local):
            continue
        x = {"title": e["title"][:140], "start": int(e["start"].timestamp()), "end": int(e["end"].timestamp()),
             "all_day": e["all_day"], "where": e["location"][:160], "calendar": e["calendar_name"][:60],
             "guests": len(e["guests"])}
        if not e["all_day"] and e["location"] and not e["location"].startswith(("http://", "https://")) \
                and e["start"] > local and planned < 4 and PLACES.load().get("home"):
            planned += 1
            try:
                plan = drive_plan(e["location"], e["start"], None, buffer)
            except (OSError, ValueError):
                plan = None
            if plan:
                x |= {"leave": int(plan[0].timestamp()), "drive_min": round(plan[1] / 60)}
        out.append(x)
    return out[:14]


def ov_weather():
    h = PLACES.load().get("home")
    if not h:
        return None
    f = forecast(h, 3)
    d, c = f["daily"], f.get("current") or {}
    return {"place": place_name(h), "unit": "°F" if units() == "imperial" else "°C",
            "now": {"temp": round(c["temperature_2m"]), "feels": round(c["apparent_temperature"]),
                    "what": WMO.get(c.get("weather_code"), "")} if c else None,
            "days": [{"date": d["time"][i], "what": WMO.get(d["weather_code"][i], ""), "hi": round(d["temperature_2m_max"][i]),
                      "lo": round(d["temperature_2m_min"][i]), "rain": d["precipitation_probability_max"][i]}
                     for i in range(len(d["time"]))]}


def ov_trips():
    h = PLACES.load().get("home")
    out = []
    for t in find_trips(21)[:5]:
        x = {"title": t["title"][:120], "where": (t.get("where") or "")[:160], "first": t["first"].isoformat(),
             "last": t["last"].isoformat()}
        if h and t.get("place"):
            try:
                road = drive(h, t["place"])
            except (OSError, ValueError):
                road = None
            if road:
                x["drive_min"] = round(road[0] / 60)
        out.append(x)
    return out


def ov_packages():
    with PACKAGES.lock:
        p = PACKAGES.load()
    two = time.time() - 2 * 86400
    view = [k for k in packages_view() if not k["dismissed"]]
    one = lambda k: {"what": k["item"] or "", "shop": k["merchant"], "status": PKG_SAY.get(k["status"], k["status"]),
                     "state": k["status"], "expected": k["expected"], "late": k["late"], "carrier": k["carrier"],
                     "tracking": (k["tracking"] or [None])[0], "link": k["link"], "last": k["last"]}
    try:
        rets = [{"what": r["item"], "shop": r["shop"], "until": r["return_until"], "left": r["return_left"],
                 "usual": r["return_how"] != "stated", "price": r["price"], "currency": r["currency"]}
                for r in purchases_view() if not r["dismissed"] and not r["returned"] and r["return_until"]
                and 0 <= r["return_left"] <= 14][:8]
    except Exception as e:      # the purchases list is younger than the packages one: never let it hide them
        print(f"overview: returns failed: {e!r}", flush=True)
        rets = []
    return {"returns": rets, "coming": [one(k) for k in view if k["status"] != "delivered" and not k["stale"]],
            "delivered": [one(k) for k in view if k["status"] == "delivered" and k["last"] > two],
            "reading": len(p["queue"]) if not p.get("caught_up") else 0}


def ov_money():
    with MONEY.lock:
        m = MONEY.load()
    subs = [s for s in subscriptions_view() if s["active"]]
    totals = {}
    for s in subs:
        if per_month(s) and not s["ends"]:
            totals[s["currency"]] = totals.get(s["currency"], 0) + per_month(s)
    return {"rows": [{"date": d, "kind": k, "text": t} for d, k, t in money_rows(14)],
            "running": len(subs), "month": [{"currency": c, "amount": round(v, 2)} for c, v in totals.items()],
            "reading": bool(m["queue"])}


def ov_watcher():
    with WATCHER.lock:
        w = WATCHER.load()
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return {"on": bool(w["on"]), "paused_until": int(w["paused_until"]) if w["paused_until"] > time.time() else 0,
            "quiet": w["quiet"], "push": push_on(),
            "last_check": int(w.get("last_check") or 0),
            "today": [{"t": int(t), "what": str(what)[:200]} for t, what in w["log"]
                      if t >= midnight and str(what) != "mail: no new mail"][-10:]}


def ov_reminders():
    week = time.time() + 7 * 86400
    return [{"at": int(x["at"]), "text": x["text"][:200], "kind": x["kind"], "repeat": x.get("repeat") or ""}
            for x in sorted(REMINDERS.load()["items"], key=lambda x: x["at"]) if x["at"] <= week][:8]


def ov_cases():
    with CASES.lock:
        c = CASES.load()
    return [{"id": x["id"], "title": x["title"], "status": x["status"], "next": x["next"],
             "last": x["events"][-1] if x["events"] else None, "reading": len(x["queue"]), "ended": bool(x.get("ended"))}
            for x in sorted((x for x in c["cases"] if x["open"]), key=lambda x: (x["next"].get("who") != "you", x["next"].get("due") or "9"))]


def overview_route(r):
    fresh = bool(r.get("fresh"))
    mail, cal = mail_on(), mail_on() and calendar_on()
    parts = {"reminders": ov_reminders, "packages": lambda: ov_packages() if mail else None,
             "money": lambda: ov_money() if mail else None, "watcher": ov_watcher,
             "bank": lambda: ov_bank() if bank_on() else None,
             "cases": lambda: ov_cases() if mail else None, "prices": ov_prices,
             "weather": lambda: ov_cached("weather", ov_weather, fresh),
             "events": lambda: ov_cached("events", ov_events, fresh) if cal else None,
             "trips": lambda: ov_cached("trips", ov_trips, fresh),
             "waiting": lambda: ov_cached("waiting", lambda: [
                 {k: x[k] for k in ("t", "id", "name", "subject", "snippet", "unread", "direct", "count")}
                 for x in waiting_threads(14, 8)], fresh) if mail else None,
             "unanswered": lambda: ov_cached("unanswered", lambda: unanswered(14, 6), fresh) if mail else None}
    out, errors = {}, {}
    names = list(parts)
    contexts = [contextvars.copy_context() for _ in names]     # ACCOUNT in each worker

    def run(name):
        try:
            return name, parts[name](), None
        except Exception as e:      # one part that fails says so; the others still show
            print(f"overview: {name} failed for {account()[:8]}: {e!r}", flush=True)
            return name, None, str(e)[:200] or type(e).__name__
    with ThreadPoolExecutor(6) as pool:
        for name, value, err in pool.map(lambda c, n: c.run(run, n), contexts, names):
            out[name] = value
            if err:
                errors[name] = err
    h = PLACES.load().get("home")
    return {"now": int(time.time()), "home": (h.get("label") or place_name(h)) if h else "", "mail": mail,
            "calendar": cal, **out, "errors": errors}
