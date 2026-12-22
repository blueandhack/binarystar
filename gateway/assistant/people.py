"""People.

What the user's own mail and calendar say about someone: how they write to each other and how often,
the last exchanges, what is waiting on whom, and the meetings they share. Worked out when asked, from
message headers and snippets; kept 6 hours (people.json) so a meeting reminder can say it quickly.
"""
import contextvars, json, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import getaddresses

from .calendar import events_between
from .core import hm, home, write_private
from .google import calendar_on, gmail
from .mail import AUTOMATED, LIST_MAX, UNTRUSTED, clean_snippet, headers, my_address


PEOPLE_LOCK = threading.RLock()


PEOPLE_TTL = 6 * 3600


def threads_meta(ids, names=("From", "To", "Cc", "Subject")):
    """Each thread's headers, four at a time; a thread Gmail won't give now (its per-minute quota) is left out."""
    def one(i):
        for wait in (2, 6, 0):
            try:
                return gmail(f"/threads/{i}", format="metadata", metadataHeaders=list(names))
            except ValueError as e:
                if "Quota" not in str(e) or not wait:
                    return {}
                time.sleep(wait)
    contexts = [contextvars.copy_context() for _ in ids]     # ACCOUNT in each worker
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(lambda c, i: c.run(one, i), contexts, ids))


def parties(header):
    return [(n.strip(), a.strip().lower()) for n, a in getaddresses([header or ""]) if "@" in a]


def ago(ms):
    d = max(0, int((time.time() - ms / 1000) // 86400))
    return "today" if d == 0 else "yesterday" if d == 1 else f"{d} days ago"


def person_facts(who):
    who = re.sub(r'["\\\\()]', " ", str(who or "")).strip()[:100]
    if len(who) < 2:
        raise ValueError("give a name or an email address")
    key = who.lower()
    with PEOPLE_LOCK:
        try:
            cache = json.loads((home() / "people.json").read_text())
        except (OSError, ValueError):
            cache = {}
    hit = cache.get(key)
    if hit and time.time() - hit["t"] < PEOPLE_TTL:
        return hit["facts"]
    term = who if "@" in who else f'"{who}"'
    found = gmail("/threads", q=f"(from:{term} OR to:{term} OR cc:{term}) -in:spam -in:trash -category:promotions",
                  maxResults=25)
    ids = [t["id"] for t in found.get("threads") or []]
    me = my_address()
    threads = threads_meta(ids) if ids else []
    words = [w for w in re.split(r"\s+", key) if w]
    names, counts = {}, {}
    for t in threads:
        for m in t.get("messages") or []:
            h = headers(m.get("payload") or {})
            for n, a in parties(h.get("from", "")) + parties(h.get("to", "")) + parties(h.get("cc", "")):
                if a == me:
                    continue
                if (a == key) or all(w in (n.lower() + " " + a) for w in words):
                    counts[a] = counts.get(a, 0) + 1
                    if n:
                        names.setdefault(a, {}).setdefault(n, 0)
                        names[a][n] += 1
    if not counts:
        facts = {"found": False}
    else:
        name_of = {a: max(names.get(a, {"": 1}).items(), key=lambda x: x[1])[0] for a in counts}
        people = {}                 # one person may write from several addresses under one name
        for a, n in counts.items():         # "Ann Lee (Google Docs)", "Ann Lee via Zoom": still Ann Lee
            k = re.sub(r"\s*(\([^)]*\)|\bvia\b.*)$", "", name_of[a], flags=re.I).strip().lower() or a
            people.setdefault(k, {"name": re.sub(r"\s*(\([^)]*\)|\bvia\b.*)$", "", name_of[a], flags=re.I).strip() or a,
                                  "addrs": [], "n": 0})
            people[k]["addrs"].append(a)
        for p in people.values():           # their own address first, notification senders after
            p["addrs"].sort(key=lambda a: (bool(AUTOMATED.search(a)), -counts[a]))
            people[k]["n"] += n
        ranked = sorted(people.values(), key=lambda p: -p["n"])
        if len(ranked) > 1 and ranked[1]["n"] * 2 > ranked[0]["n"] and "@" not in who:
            facts = {"found": False, "several": [{"name": p["name"], "addrs": p["addrs"][:3], "n": p["n"]} for p in ranked[:6]]}
        else:
            facts = person_summary(ranked[0], threads, me)
    with PEOPLE_LOCK:
        try:
            cache = json.loads((home() / "people.json").read_text())
        except (OSError, ValueError):
            cache = {}
        cache = {k: v for k, v in cache.items() if time.time() - v["t"] < PEOPLE_TTL}
        cache[key] = {"t": int(time.time()), "facts": facts}
        write_private(home() / "people.json", json.dumps(cache).encode())
    return facts


def person_summary(p, threads, me):
    addrs = set(p["addrs"])
    got, sent, recent, waiting_you, waiting_them, subjects = 0, 0, [], [], [], []
    first = last = 0
    month = (time.time() - 30 * 86400) * 1000
    in_month = 0
    for t in threads:
        msgs = sorted(t.get("messages") or [], key=lambda m: int(m.get("internalDate") or 0))
        mine = []
        for m in msgs:
            h = headers(m.get("payload") or {})
            frm = {a for _, a in parties(h.get("from", ""))}
            to = {a for _, a in parties(h.get("to", "")) + parties(h.get("cc", ""))}
            ms = int(m.get("internalDate") or 0)
            if frm & addrs:
                way = "them → you" if me in to else "them → others, you copied" if to else "them"
                got += 1
            elif me in frm and to & addrs:
                way = "you → them"
                sent += 1
            else:
                continue
            mine.append(m)
            first, last = min(first or ms, ms), max(last, ms)
            in_month += ms > month
            recent.append((ms, way, h.get("subject") or "(no subject)", clean_snippet(m.get("snippet")), m["id"]))
        if not mine:
            continue
        subjects.append(headers(msgs[0].get("payload") or {}).get("subject") or "(no subject)")
        lm = msgs[-1]
        lh = headers(lm.get("payload") or {})
        lfrm = {a for _, a in parties(lh.get("from", ""))}
        lto = {a for _, a in parties(lh.get("to", "")) + parties(lh.get("cc", ""))}
        subj = headers(msgs[0].get("payload") or {}).get("subject") or "(no subject)"
        ms = int(lm.get("internalDate") or 0)
        if lfrm & addrs and me in lto and not all(AUTOMATED.search(a) for a in lfrm):
            waiting_you.append((ms, subj, lm["id"]))         # from them, not a notification in their name
        elif me in lfrm and lto & addrs and time.time() - ms / 1000 > 2 * 86400:
            waiting_them.append((ms, subj, lm["id"]))
    recent.sort(reverse=True)
    meetings = {"past": [], "next": []}
    if calendar_on():
        now = datetime.now().astimezone()
        try:
            evs = events_between(now - timedelta(days=365), now + timedelta(days=60), query=p["addrs"][0], limit=30)
        except (OSError, ValueError):
            evs = []
        for e in evs:
            if not any(g.get("email", "").lower() in addrs for g in e["guests"]) and e["organizer"] not in (p["name"],):
                continue
            (meetings["next"] if e["start"] > now else meetings["past"]).append(
                f"{e['start']:%a %b %-d %Y}{'' if e['all_day'] else ' ' + hm(e['start'])} {e['title']}")
    return {"found": True, "name": p["name"], "addrs": p["addrs"][:4], "automated": all(AUTOMATED.search(a) for a in addrs),
            "got": got, "sent": sent, "month": in_month, "first": first, "last": last, "threads": len(subjects),
            "recent": recent[:8], "waiting_you": sorted(waiting_you, reverse=True)[:5],
            "waiting_them": sorted(waiting_them, reverse=True)[:5], "meetings": {k: v[-5:] for k, v in meetings.items()}}


def person(who):
    f = person_facts(who)
    if f.get("several"):
        return ("Several people in the user's mail match " + repr(str(who)[:80]) + ": ask which one, or call person "
                "again with their email address.\n" + "\n".join(
                    f"- {p['name']} <{', '.join(p['addrs'])}>: {p['n']} mention(s)" for p in f["several"]))
    if not f.get("found"):
        return (f"Nobody called {str(who)[:80]!r} is in the user's mail (From, To or Cc). Try another spelling, part "
                "of the name, or their email address; search_memories may know them too.")
    when_ = lambda ms: datetime.fromtimestamp(ms / 1000).astimezone().strftime("%b %-d %Y")
    lines = [f"{f['name']} <{', '.join(f['addrs'])}>" + (" (looks like an automated sender)" if f["automated"] else ""),
             f"Mail: {f['got']} from them, {f['sent']} from you to them, in {f['threads']} conversation(s); first "
             f"{when_(f['first'])}, last {when_(f['last'])} ({ago(f['last'])}); {f['month']} in the last 30 days."
             + (" (Counted from the latest 25 conversations.)" if f["threads"] >= 25 else "")]
    if f["waiting_you"]:
        lines.append("Waiting on the user (their message is the last): " + "; ".join(
            f"\"{s[:80]}\" ({ago(ms)}, mail id {i})" for ms, s, i in f["waiting_you"]))
    if f["waiting_them"]:
        lines.append("Waiting on them (the user wrote last, no answer for 2+ days): " + "; ".join(
            f"\"{s[:80]}\" ({ago(ms)}, mail id {i})" for ms, s, i in f["waiting_them"]))
    if f["meetings"]["next"] or f["meetings"]["past"]:
        lines.append("Meetings together: " + "; ".join(
            (["next: " + ", ".join(f["meetings"]["next"])] if f["meetings"]["next"] else [])
            + (["before: " + ", ".join(f["meetings"]["past"])] if f["meetings"]["past"] else [])))
    lines.append("Latest exchanges:")
    lines += [f"- {when_(ms)}, {way}: \"{subj[:90]}\": {snip}  [mail id {i}]" for ms, way, subj, snip, i in f["recent"]]
    return (UNTRUSTED + "What the user's mail and calendar say about this person:\n" + "\n".join(lines)
            + "\n\nFrom this, say who they are to the user (work, school, family, a service), how you know, and what is "
              "open between them; say what you infer. search_memories may hold what the user told about them; "
              "mail_read with a mail id gives a whole message.")


def person_line(addr):
    """One line for a meeting reminder: what is open with this guest, or the last exchange."""
    try:
        f = person_facts(addr)
    except (OSError, ValueError):
        return ""
    if not f.get("found") or f.get("automated"):
        return ""
    first = f["name"].split()[0] if f["name"] and "@" not in f["name"] else f["name"]
    if f["waiting_you"]:
        ms, s, _ = f["waiting_you"][0]
        return f"{first} is waiting on your reply: \"{s[:60]}\" ({ago(ms)})"
    if f["waiting_them"]:
        ms, s, _ = f["waiting_them"][0]
        return f"You're waiting on {first}: \"{s[:60]}\" ({ago(ms)})"
    if f["recent"]:
        ms, way, s, _, _ = f["recent"][0]
        return f"Last with {first}: \"{s[:60]}\" ({ago(ms)})"
    return ""


def unanswered(days=14, limit=10):
    """Mail the user sent to a person in the last days that has had no answer for 2+ days, newest first."""
    found = gmail("/threads", q=f"in:sent newer_than:{days}d", maxResults=25)
    ids = [t["id"] for t in found.get("threads") or []]
    me = my_address()
    out = []
    for t in threads_meta(ids) if ids else []:
        msgs = sorted(t.get("messages") or [], key=lambda m: int(m.get("internalDate") or 0))
        if not msgs:
            continue
        last = msgs[-1]
        h = headers(last.get("payload") or {})
        if me not in {a for _, a in parties(h.get("from", ""))}:
            continue
        to = [(n, a) for n, a in parties(h.get("to", "")) if a != me and not AUTOMATED.search(a)]
        ms = int(last.get("internalDate") or 0)
        if not to or time.time() - ms / 1000 < 2 * 86400:
            continue
        subj = headers(msgs[0].get("payload") or {}).get("subject") or "(no subject)"
        out.append({"t": ms, "id": last["id"], "to": [n or a for n, a in to[:3]], "subject": subj, "count": len(msgs)})
    return sorted(out, key=lambda x: -x["t"])[:limit]


def waiting_on_others(days=14, limit=10):
    days = max(2, min(int(days or 14), 60))
    limit = max(1, min(int(limit or 10), LIST_MAX))
    found = unanswered(days, limit)
    if not found:
        return f"Nothing the user sent in the last {days} days is still waiting on an answer."
    out = [f"- {', '.join(x['to'])}: \"{x['subject'][:100]}\", sent {ago(x['t'])}"
           + (f" ({x['count']} messages)" if x["count"] > 1 else "") + f"  [mail id {x['id']}]" for x in found]
    return (UNTRUSTED + f"Mail the user sent in the last {days} days with no answer yet (2+ days), newest first. "
            "Some need none (a thank-you, a reply that closed it): judge from the subject.\n" + "\n".join(out)
            + "\n\nOffer a follow-up reminder (follow_up) or a draft only when the user asks.")


PEOPLE_TOOLS = [
    {"name": "person",
     "description": "What the user's mail and calendar say about someone, by name or email: their address, how "
                    "often they write each way, the last exchanges, what is waiting on whom, and meetings together. "
                    "For \"who is …\", \"when did I last hear from …\", \"what do I owe …\".",
     "inputSchema": {"type": "object", "required": ["who"], "properties": {"who": {"type": "string"}}}},
    {"name": "waiting_on_others",
     "description": "Mail the user sent that has had no answer for two days or more: who, the subject, how long.",
     "inputSchema": {"type": "object", "properties": {
         "days": {"type": "integer", "description": "How far back (default 14)"},
         "limit": {"type": "integer"}}}},
]
