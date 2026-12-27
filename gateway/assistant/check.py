"""The daily check: once a day, each account's tools are tried the way the Assistant uses them, and
a failure is told on the hub (and, when something new broke, on the phone).
"""
import json, os, re, time, urllib.request
from datetime import datetime, timedelta

from .bank import BANK_TOOLS, bank_on
from .core import KEY, PUBLIC, Store, account
from .google import calendar_on, drive_on, mail_on
from .mail import my_address
from .meetings import find_event
from .push import push_on, send_push
from .weather import PLACES


# The daily check: each account's read-only tools, called through /mcp with the account's header as a chat
# calls them, so a broken path (a token, a scope, the account in a worker thread) shows on the hub and the
# phone before the person needs it. Nothing is sent, saved or changed. It runs a minute after each start
# (so after each deploy), each day at CHECK_AT, before the brief, and when the hub's Check now asks.
CHECK_AT = os.environ.get("CHECK_AT", "06:30")


CHECK = {"next": time.time() + 60}


DAILY_CHECK = Store("check.json", {})


def call_self(method, params=None):
    """One JSON-RPC call to this server's /mcp, as Open WebUI makes it for this account."""
    req = urllib.request.Request("http://127.0.0.1:8000/mcp", method="POST",
                                 data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                                  "params": params or {}}).encode(),
                                 headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
                                          "X-Binarystar-User": account()})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def self_check():
    """Run this account's read-only tools and keep how each went: its name, ok, seconds and, when it failed,
    a short reason (an error, never mail). Returns the result."""
    results = []

    def run(name, args):
        started = time.monotonic()
        try:
            out = call_self("tools/call", {"name": name, "arguments": args})
            if "error" in out:
                ok, text = False, str(out["error"].get("message") or "error")
            else:
                ok, text = not out["result"].get("isError"), out["result"]["content"][0]["text"]
        except Exception as e:
            ok, text = False, f"no answer: {e!r}"
        results.append({"name": name, "ok": ok, "s": round(time.monotonic() - started, 2),
                        "note": "" if ok else " ".join(text.split())[:160]})
        return text if ok else ""

    try:
        names = {t["name"] for t in call_self("tools/list")["result"]["tools"]}
        results.append({"name": "tools/list", "ok": True, "s": 0, "note": ""})
    except Exception as e:
        names = set()
        results.append({"name": "tools/list", "ok": False, "s": 0, "note": f"no answer: {e!r}"[:160]})
    want = set()
    if mail_on():
        want |= {"mail_unread", "mail_search", "mail_read", "mail_attachment", "mail_dates", "mail_waiting",
                 "money_ahead", "subscriptions", "person", "waiting_on_others", "packages", "cases", "returns", "warranties", "letters", "price_watches", "meeting_prep", "meeting_recaps", "flights"}
    if mail_on() and calendar_on():
        want |= {"calendar_events", "calendar_free", "calendar_invitations"}
    if mail_on() and drive_on():
        want |= {"drive_search", "drive_read"}
    want |= {"weather"} | ({"trips"} if mail_on() and calendar_on() else set())
    if bank_on():
        want |= {t["name"] for t in BANK_TOOLS}
    missing = sorted(want - names)
    if names and missing:
        results.append({"name": "tools/list", "ok": False, "s": 0, "note": "missing: " + ", ".join(missing)})
    if "mail_unread" in names:
        run("mail_unread", {"hours": 72, "limit": 3})
    if "mail_search" in names:
        found = re.search(r"^- id ([A-Za-z0-9]+)", run("mail_search", {"query": "in:inbox", "limit": 3}), re.M)
        if found and "mail_read" in names:
            run("mail_read", {"id": found.group(1)})
    if "mail_attachment" in names:       # the virus scanner and the file reader, on a PDF from the last year
        found = re.search(r"^- id ([A-Za-z0-9]+)", run("mail_search", {"query": "has:attachment filename:pdf newer_than:1y",
                                                                       "limit": 1}), re.M)
        if found:
            run("mail_attachment", {"id": found.group(1), "number": 1})
    if "drive_search" in names:          # the latest file that isn't a folder, read through the scanner
        found = re.search(r"^- id ([A-Za-z0-9_-]+) · .*\((?!folder\))[^()]*\) · changed (?!.*turned off downloads).*$",
                          run("drive_search", {"limit": 5}), re.M)
        if found and "drive_read" in names:
            run("drive_read", {"id": found.group(1)})
    if "calendar_events" in names:
        run("calendar_events", {"start": "today", "days": 7, "limit": 5})
    if "weather" in names and PLACES.load().get("home"):
        run("weather", {"days": 2})
    if "trips" in names:
        run("trips", {"days": 7})
    if "waiting_on_others" in names:
        run("waiting_on_others", {"days": 7, "limit": 3})
    if "person" in names:                # the user's own address: always in their mail
        run("person", {"who": my_address()})
    if "subscriptions" in names:
        run("subscriptions", {})
    for name in ("bank_balances", "bank_spending", "bank_transactions", "bank_recurring"):
        if name in names:
            run(name, {})
    if "packages" in names:
        run("packages", {"include_delivered": True})
    if "cases" in names:
        run("cases", {"include_closed": True})
    if "returns" in names:
        run("returns", {"days": 120})
    if "warranties" in names:
        run("warranties", {})
    if "letters" in names:
        run("letters", {"days": 365})
    if "price_watches" in names:
        run("price_watches", {})
    if "meeting_prep" in names:
        try:
            find_event("next")
        except ValueError:
            pass        # nothing coming: nothing to prepare
        else:
            run("meeting_prep", {"which": "next"})
    if "meeting_recaps" in names:
        run("meeting_recaps", {"days": 90})
    if "flights" in names:
        run("flights", {"days": 30})
        run("money_ahead", {"days": 14})
    if "calendar_free" in names:
        run("calendar_free", {"start": "tomorrow", "days": 1})
    if "calendar_invitations" in names:
        run("calendar_invitations", {"days": 30})
    if "mail_waiting" in names:
        run("mail_waiting", {"days": 7, "limit": 3})
    for name in ("watcher_status", "reminders", "mail_dates"):
        if name in names:
            run(name, {})
    before = DAILY_CHECK.load()
    result = {"t": int(time.time()), "ok": all(r["ok"] for r in results), "results": results}
    DAILY_CHECK.save(result)
    failed = sorted({r["name"] for r in results if not r["ok"]})
    print(f"check {account()[:8]}: {'ok' if result['ok'] else 'failed: ' + ', '.join(failed)}, "
          f"{len(results)} calls", flush=True)
    if not result["ok"] and before.get("ok", True) and push_on():
        try:       # once when it starts failing, not each day it still does
            send_push(f"Your Assistant's check failed: {', '.join(failed)}. Until it is fixed, it may not "
                      "answer about your mail or calendar.", "Assistant check")
        except Exception as e:
            print(f"check {account()[:8]}: the notification failed: {e!r}", flush=True)
    return result


def next_check(now=None):
    """The next CHECK_AT, in local time."""
    now = datetime.fromtimestamp(now or time.time())
    h, m = (int(x) for x in CHECK_AT.split(":"))
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return (at if at > now else at + timedelta(days=1)).timestamp()


def check_due():
    """Whether the checks should run now; clears the hub's Check now."""
    ask = PUBLIC / "check-now"
    if ask.exists() or time.time() >= CHECK["next"]:
        ask.unlink(missing_ok=True)
        CHECK["next"] = next_check()
        return True
    return False
