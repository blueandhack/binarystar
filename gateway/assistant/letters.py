"""Paper letters.

A letter, bill, notice or form photographed in the chat (the chat page's Snap a letter, brand/letter.js):
the Assistant's model reads the picture, and letter_file (with the person's Allow, approvals.py) files
what it found: each date into the dates list (dates.json, the same list as mail's, so reminders, money,
the brief and the Overview see it), the letter into letters.json, and, named, a step in a case. Long
digit runs (account, card, ID numbers) are cut to their last four before anything is kept.
"""
import re, secrets, time
from datetime import datetime

from .cases import CASES, case_find
from .core import Store, scrub
from .dates import DATES, DATES_MAX
from .mail import UNTRUSTED, sender
from .money import money_amount


LETTER_KINDS = ("deadline", "payment", "appointment", "event")


LETTERS = Store("letters.json", {"letters": []})


def letter_file(sender, title, summary, items=None, case=None):
    sender, title, summary = scrub(sender, 80), scrub(title, 120), scrub(summary, 600)
    if not (sender and title):
        raise ValueError("give who the letter is from and what it is (title)")
    clean = []
    for it in (items or [])[:8]:
        if not isinstance(it, dict):
            continue
        kind, day = it.get("kind"), str(it.get("date") or "")
        if kind not in LETTER_KINDS or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError(f"each item needs kind ({', '.join(LETTER_KINDS)}) and date YYYY-MM-DD")
        tm = str(it.get("time") or "")
        what = scrub(it.get("what") or title, 160)
        if isinstance(it.get("amount"), (int, float)) and it["amount"] > 0:
            what += f" ({money_amount(it['amount'], str(it.get('currency') or 'USD').upper()[:3])})"
        clean.append({"kind": kind, "date": day, "time": tm if re.fullmatch(r"\d{2}:\d{2}", tm) else None, "what": what})
    target = None
    if case:
        with CASES.lock:
            target = case_find(CASES.load(), case, open_only=True)
    lid = "L" + secrets.token_hex(3)
    now = int(time.time())
    with LETTERS.lock:
        ls = LETTERS.load()
        ls["letters"] = (ls["letters"] + [{"id": lid, "t": now, "from": sender, "title": title, "summary": summary,
                                           "items": clean, "case": target["id"] if target else None}])[-300:]
        LETTERS.save(ls)
    ids = []
    with DATES.lock:
        d = DATES.load()
        used = {y["id"] for y in d["items"]}
        for it in clean:
            nid = secrets.token_hex(2)
            while nid in used:
                nid = secrets.token_hex(2)
            used.add(nid)
            d["items"].append({"id": nid, "mail": "letter:" + lid, "from": sender, "subject": f"Paper letter: {title}"[:200],
                               **it, "found": now, "status": "new"})
            ids.append(nid)
        d["items"] = sorted(d["items"], key=lambda x: (x["date"], x["time"] or "99"))[:DATES_MAX]
        DATES.save(d)
    if target:
        with CASES.lock:
            c = CASES.load()
            y = next(y for y in c["cases"] if y["id"] == target["id"])
            y["events"].append({"t": now, "date": datetime.now().astimezone().date().isoformat(),
                                "what": f"Paper letter from {sender}: {summary or title}"[:240], "mail": "letter:" + lid, "found": now})
            due = [it for it in clean if it["kind"] in ("deadline", "payment", "appointment")]
            if due:
                first = min(due, key=lambda it: it["date"])
                y["next"] = {"who": "you", "what": first["what"][:200], "due": first["date"], "t": now}
            CASES.save(c)
    return (f"Filed {lid}: {title}, from {sender}." + (f" {len(ids)} date(s) in the dates list ({', '.join(ids)}): "
            "remind_me or calendar_add with mail_date set to one, when the user asks." if ids else " No dates in it.")
            + (f" Added to case {target['id']} {target['title']}." if target else ""))


def letters(days=90):
    days = max(1, min(int(days or 90), 1000))
    since = time.time() - days * 86400
    with LETTERS.lock:
        got = [x for x in LETTERS.load()["letters"] if x["t"] >= since]
    if not got:
        return f"No paper letters filed in the last {days} days. The user can photograph one in a chat (Snap a letter)."
    out = []
    for x in reversed(got):
        out.append(f"- {x['id']} {datetime.fromtimestamp(x['t']).astimezone():%Y-%m-%d}: {x['title']}, from {x['from']}"
                   + (f" (case {x['case']})" if x["case"] else "") + (f"\n  {x['summary']}" if x["summary"] else "")
                   + "".join(f"\n  {it['kind']} {it['date']}{' ' + it['time'] if it['time'] else ''}: {it['what']}" for it in x["items"]))
    return (UNTRUSTED + f"Paper letters the user filed in the last {days} days, newest first (what the Assistant read "
            "from their photos):\n" + "\n".join(out))


LETTER_TOOLS = [
    {"name": "letter_file",
     "description": "File a paper letter, bill, notice or form the user photographed, after reading it to them: its "
                    "dates go into the dates list (reminders, money, the brief see them), and, named, it becomes a step "
                    "in a case. Never put a full account, card or ID number in it (the last four at most). With the "
                    "user's Allow.",
     "inputSchema": {"type": "object", "required": ["sender", "title"], "properties": {
         "sender": {"type": "string", "description": "Who it is from (a company, an agency, a person)"},
         "title": {"type": "string", "description": "What it is, short: 'Water bill', 'Jury summons', 'Lease renewal'"},
         "summary": {"type": "string", "description": "What it says and asks, in one or two sentences"},
         "items": {"type": "array", "description": "What must be done or attended, each with a date", "items": {
             "type": "object", "required": ["kind", "date", "what"], "properties": {
                 "kind": {"type": "string", "enum": list(LETTER_KINDS)},
                 "date": {"type": "string", "description": "YYYY-MM-DD: the due date, the payment's due date, the appointment"},
                 "time": {"type": "string", "description": "HH:MM, when it states one"},
                 "what": {"type": "string", "description": "What to do: 'Pay the water bill', 'Report for jury duty'"},
                 "amount": {"type": "number", "description": "The amount due, for a payment"},
                 "currency": {"type": "string"}}}},
         "case": {"type": "string", "description": "A followed case it belongs to (its id or title words), if any"}}}},
    {"name": "letters",
     "description": "The paper letters the user filed from photos: who from, what, and their dates.",
     "inputSchema": {"type": "object", "properties": {"days": {"type": "integer", "description": "How far back (default 90)"}}}},
]
