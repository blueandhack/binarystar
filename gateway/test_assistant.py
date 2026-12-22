#!/usr/bin/env python3
"""Tests for the assistant (gateway/assistant): the mail readers, the stores, and its tools against the
files that must name them (approvals.py, webui-models.py, the chat page's tool names).

Offline: nothing reaches Google or a model. A fake stands in for the network itself (urllib's urlopen),
so the tests check what each feature keeps in the account's folder, not how the code is laid out.
Run from gateway/:  python3 -m unittest test_assistant
"""
import base64
import importlib
import json
import os
import pathlib
import re
import sys
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.parse
from datetime import datetime, timedelta
from unittest.mock import patch

HERE = pathlib.Path(__file__).resolve().parent
DATA, GMAIL_DIR = tempfile.mkdtemp(), tempfile.mkdtemp()
os.environ.update(ASSISTANT_DATA=DATA, GMAIL_DIR=GMAIL_DIR, ASSISTANT_KEY="test")
sys.path.insert(0, str(HERE))
assistant = importlib.import_module("assistant.server")     # which imports every module of the package

USER = "00000000-0000-4000-8000-000000000001"
SCOPES = {
    "mail": "https://www.googleapis.com/auth/gmail.readonly",
    "drafts": "https://www.googleapis.com/auth/gmail.compose",
    "cal_read": "https://www.googleapis.com/auth/calendar.readonly",
    "cal_write": "https://www.googleapis.com/auth/calendar.events",
    "drive": "https://www.googleapis.com/auth/drive.readonly",
}


def modules():
    """The assistant's modules: the one file, or each module of the package."""
    return [m for n, m in sys.modules.items() if m and (n == "assistant" or n.startswith("assistant."))]


def find(name):
    """A function or value of the assistant's, wherever it lives."""
    for m in modules():
        v = vars(m).get(name)
        if v is not None and not isinstance(v, types.ModuleType):     # the package also names its modules
            return v
    raise AttributeError(name)


class Reply:
    def __init__(self, body):
        self.body = json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.status = 200

    def read(self, *_):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeNet:
    """Gmail with some messages, and a model that answers each prompt by a rule the test sets."""

    def __init__(self):
        self.mail = {}            # id -> (from, subject, text, when)
        self.queries = []         # q= of each message search
        self.model = None         # fn(system, user) -> dict, or raises
        self.model_calls = 0

    def add(self, n, prefix="m", subject="Your order", text="Order 123 has shipped.", days_ago=1):
        for k in range(n):
            mid = f"{prefix}{k:03d}ab"
            self.mail[mid] = ("Shop <shop@example.com>", f"{subject} {k}", text, time.time() - days_ago * 86400 - k)
        return sorted(self.mail)

    def __call__(self, req, *args, **kwargs):
        url = req if isinstance(req, str) else req.full_url
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        if parts.netloc == "gmail.googleapis.com":
            path = parts.path.split("/users/me", 1)[1]
            if path == "/messages":
                self.queries.append(q.get("q", ""))
                ids = sorted(self.mail, key=lambda i: -self.mail[i][3])[:int(q.get("maxResults", 100))]
                return Reply({"messages": [{"id": i, "threadId": i} for i in ids]})
            mid = path.rsplit("/", 1)[1]
            if mid not in self.mail:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            frm, subject, text, when = self.mail[mid]
            return Reply({"id": mid, "threadId": mid, "labelIds": ["INBOX"], "internalDate": str(int(when * 1000)),
                          "snippet": text[:80], "payload": {
                              "mimeType": "text/plain", "headers": [{"name": "From", "value": frm},
                                                                    {"name": "Subject", "value": subject}],
                              "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}})
        if parts.path.startswith("/api/binarystar/assistant/"):      # the chat page (open-webui/webpush.py)
            return Reply({"memories": {"user": [], "count": 0}, "events": {"events": []}}.get(parts.path.rsplit("/", 1)[1], {}))
        if parts.path.endswith("/chat/completions"):
            body = json.loads(req.data)
            system, user = body["messages"][0]["content"], body["messages"][1]["content"]
            self.model_calls += 1
            answer = self.model(system, user)
            return Reply({"choices": [{"message": {"content": json.dumps(answer) if isinstance(answer, dict) else answer}}]})
        raise AssertionError(f"unexpected request: {parts.netloc}{parts.path}")


class AssistantTest(unittest.TestCase):
    scopes = ("mail",)

    def setUp(self):
        self.home = pathlib.Path(DATA) / "users" / USER
        for d in (self.home, pathlib.Path(GMAIL_DIR) / USER):
            if d.exists():
                for f in d.iterdir():
                    f.unlink()
        token = pathlib.Path(GMAIL_DIR) / USER / "token.json"
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text(json.dumps({"access_token": "fake", "expires_at": time.time() + 3600,
                                     "scope": " ".join(SCOPES[s] for s in self.scopes)}))
        self.net = FakeNet()
        p = patch("urllib.request.urlopen", self.net)
        p.start()
        self.addCleanup(p.stop)
        for m in modules():                       # a module that took urlopen by name
            if "urlopen" in vars(m):
                q = patch.object(m, "urlopen", self.net)
                q.start()
                self.addCleanup(q.stop)
        tok = find("ACCOUNT").set(USER)
        self.addCleanup(find("ACCOUNT").reset, tok)

    def stored(self, name):
        f = self.home / name
        return json.loads(f.read_text()) if f.exists() else {}


def per_message(key, item):
    """A model that finds one item in each message it is given."""
    def answer(system, user):
        return {key: [dict(item(m), id=m["id"]) for m in json.loads(user)]}
    return answer


def failing(system, user):
    return "I can't read these."


TODAY = datetime.now().astimezone().date()
READERS = {      # one feature that reads a kind of mail with the model, and what it keeps
    "packages": dict(run="PACKAGE_MAIL", file="packages.json", items="events", per_pass="PKG_PER_PASS", backfill="PKG_BACKFILL",
                     rescan="PKG_SCAN", answer=per_message("items", lambda m: {"status": "shipped", "merchant": "Shop",
                                                                               "item": "Kettle", "tracking": "1Z999AA10123456784"})),
    "purchases": dict(run="PURCHASE_MAIL", file="purchases.json", items="items", per_pass="BUY_PER_PASS", backfill="BUY_BACKFILL",
                      rescan="BUY_SCAN", answer=per_message("items", lambda m: {"kind": "purchase", "item": "Kettle",
                                                                                "shop": "Shop", "price": 30})),
    "flights": dict(run="FLIGHT_MAIL", file="flights.json", items="flights", per_pass="FLIGHT_PER_PASS",
                    backfill="FLIGHT_BACKFILL", rescan="FLIGHT_SCAN",
                    answer=per_message("flights", lambda m: {"code": "UA", "number": "100", "from": "SFO", "to": "LAX",
                                                             "depart": f"{TODAY + timedelta(days=9)} 10:00"})),
    "money": dict(run="MONEY_MAIL", file="money.json", items="items", per_pass="MONEY_PER_PASS", backfill="MONEY_BACKFILL",
                  rescan=None, answer=per_message("items", lambda m: {"kind": "charge", "service": "Streaming",
                                                                      "amount": 15.49, "date": TODAY.isoformat()})),
}


class MailReaders(AssistantTest):
    """Each reader: queue the mail once, read a few each pass, retry what the model couldn't read, then look
    only at the last two days' mail."""

    def each(self):
        for name, r in READERS.items():
            with self.subTest(reader=name):
                self.setUp()
                yield name, r, find(r["run"]).run, find(r["per_pass"])

    def test_first_pass_queues_the_backfill_and_reads_a_few(self):
        for name, r, run, per in self.each():
            ids = self.net.add(per + 3)
            self.net.model = r["answer"]
            run()
            s = self.stored(r["file"])
            self.assertIn(f"newer_than:{find(r['backfill'])}", self.net.queries[0])
            self.assertEqual(len(s["read"]), per)
            self.assertEqual(len(s["queue"]), 3)
            self.assertEqual(sorted(x["mail"] for x in s[r["items"]]), sorted(s["read"]))
            self.assertTrue(set(s["read"]) | set(s["queue"]) == set(ids))
            self.assertTrue(s["backfilled"])

    def test_passes_drain_the_queue_and_the_next_look_is_two_days(self):
        for name, r, run, per in self.each():
            ids = self.net.add(per + 3)
            self.net.model = r["answer"]
            run()
            run()
            s = self.stored(r["file"])
            self.assertEqual(s["queue"], [])
            self.assertEqual(len(s[r["items"]]), len(ids))
            if r["rescan"]:
                s["last_scan"] = time.time() - find(r["rescan"]) - 1
                (self.home / r["file"]).write_text(json.dumps(s))
            else:
                s["last_scan"] = 0
                (self.home / r["file"]).write_text(json.dumps(s))
            run()
            self.assertIn("newer_than:2d", self.net.queries[-1])
            self.assertEqual(self.stored(r["file"])["queue"], [], "mail already read is not queued again")

    def test_mail_the_model_cant_read_is_tried_three_times(self):
        for name, r, run, per in self.each():
            self.net.add(per)
            self.net.model = failing
            for k in range(1, 4):
                run()
                s = self.stored(r["file"])
                if k < 3:
                    self.assertEqual(len(s["queue"]), per, f"pass {k}: still queued")
                    self.assertTrue(all(v == k for v in s["tries"].values()))
            self.assertEqual(s["queue"], [])
            self.assertEqual(len(s["read"]), per, "after three tries it counts as read")
            self.assertEqual(s[r["items"]], [])

    def test_reading_a_mail_again_replaces_what_it_gave(self):
        for name, r, run, per in self.each():
            ids = self.net.add(1)
            self.net.model = r["answer"]
            run()
            s = self.stored(r["file"])
            s["queue"] = ids
            (self.home / r["file"]).write_text(json.dumps(s))
            run()
            self.assertEqual(len(self.stored(r["file"])[r["items"]]), 1)

    def test_nothing_without_gmail(self):
        for name, r, run, per in self.each():
            (pathlib.Path(GMAIL_DIR) / USER / "token.json").unlink()
            run()
            self.assertEqual(self.net.queries, [])
            self.assertEqual(self.stored(r["file"]), {})


class DatesFromMail(AssistantTest):
    def answer(self, system, user):
        ids = re.findall(r"--- email id (\w+)", user)
        return {"dates": [{"id": i, "what": f"Form due {i}", "kind": "deadline",
                           "date": (TODAY + timedelta(days=5)).isoformat(), "time": ""} for i in ids]}

    def test_reads_the_inbox_once_and_keeps_dates(self):
        ids = self.net.add(find("DATES_PER_PASS") + 2, text="The form is due next week.")
        self.net.model = self.answer
        find("dates_once")()
        s = self.stored("dates.json")
        self.assertIn(f"newer_than:{find('DATES_BACKFILL')}d", self.net.queries[0])
        self.assertEqual(len(s["items"]), find("DATES_PER_PASS"))
        self.assertEqual(len(s["queue"]), 2)
        self.assertTrue(all(x["status"] == "new" and x["mail"] in ids for x in s["items"]))
        find("dates_once")()
        self.assertEqual(len(self.stored("dates.json")["items"]), len(ids))

    def test_a_failed_read_is_tried_again(self):
        self.net.add(2, text="The form is due next week.")
        self.net.model = failing
        find("dates_once")()
        s = self.stored("dates.json")
        self.assertEqual(len(s["queue"]), 2)
        self.assertEqual(set(s["tries"].values()), {1})


class Stores(AssistantTest):
    files = {"WATCHER": "watcher.json", "DATES": "dates.json", "FLIGHTS": "flights.json", "PACKAGES": "packages.json",
             "PURCHASES": "purchases.json", "MONEY": "money.json", "CASES": "cases.json", "MEETINGS": "meetings.json",
             "PRICES": "prices.json", "REMINDERS": "reminders.json", "PLACES": "places.json", "LETTERS": "letters.json",
             "DAILY_CHECK": "check.json"}

    def test_missing_or_broken_files_load_as_empty(self):
        for fn, name in self.files.items():
            with self.subTest(store=name):
                (self.home / name).unlink(missing_ok=True)
                self.assertEqual(find(fn).name, name)
                empty = find(fn).load()
                self.assertIsInstance(empty, dict)
                (self.home / name).write_text("{not json")
                self.assertEqual(find(fn).load(), empty)
                (self.home / name).unlink()

    def test_each_load_is_its_own_copy(self):
        for fn in self.files:
            with self.subTest(store=fn):
                first = find(fn).load()
                before = json.dumps(find(fn).load(), sort_keys=True)
                for v in first.values():
                    if isinstance(v, list):
                        v.append("changed")
                    elif isinstance(v, dict):
                        v["changed"] = 1
                self.assertEqual(json.dumps(find(fn).load(), sort_keys=True), before)

    def test_saved_files_are_private(self):
        find("write_private")(self.home / "x.json", b"{}")
        self.assertEqual((self.home / "x.json").stat().st_mode & 0o777, 0o600)


class Tools(AssistantTest):
    """The tools the model is offered, by what the account has connected."""

    def names(self, *scopes, push=False, listing=False):
        token = pathlib.Path(GMAIL_DIR) / USER / "token.json"
        if scopes:
            t = json.loads(token.read_text()) if token.exists() else {"access_token": "fake", "expires_at": time.time() + 3600}
            t["scope"] = " ".join(SCOPES[s] for s in scopes)
            token.write_text(json.dumps(t))
        else:
            token.unlink(missing_ok=True)
        with patch.object(sys.modules[find("devices").__module__], "devices", lambda: [{}] if push else []):
            if listing:          # as the model gets them: through MCP's tools/list
                return [t for t in find("mcp")({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]
            return [t["name"] for t in find("tools")()]

    def test_without_gmail_only_what_needs_none(self):
        names = self.names()
        self.assertNotIn("mail_search", names)
        self.assertNotIn("calendar_events", names)
        self.assertIn("weather", names)
        self.assertIn("remind_me", names)

    def test_each_permission_adds_its_tools(self):
        base = set(self.names("mail"))
        self.assertIn("mail_search", base)
        self.assertNotIn("draft_reply", base)
        self.assertIn("draft_reply", self.names("mail", "drafts"))
        self.assertIn("calendar_events", self.names("mail", "cal_read"))
        self.assertNotIn("calendar_add", self.names("mail", "cal_read"))
        self.assertIn("calendar_add", self.names("mail", "cal_read", "cal_write"))
        self.assertIn("plan_add", self.names("mail", "cal_read", "cal_write"))
        self.assertIn("drive_search", self.names("mail", "drive"))
        self.assertIn("send_push", self.names("mail", push=True))
        self.assertNotIn("send_push", base)

    def test_every_tool_is_listed_once_and_runs(self):
        names = self.names(*SCOPES, push=True)
        self.assertEqual(len(names), len(set(names)))
        listed = self.names(*SCOPES, push=True, listing=True)
        self.assertEqual([t["name"] for t in listed], names)
        for t in listed:
            self.assertEqual(t["inputSchema"]["type"], "object", t["name"])
            self.assertTrue(t["description"].strip(), t["name"])
        bad = find("mcp")({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": "mail_read", "arguments": {"nonsense": 1}}})
        self.assertTrue(bad["result"]["isError"])


class OtherFiles(unittest.TestCase):
    """Each tool is named, the same way, in every file that must know it."""

    @classmethod
    def setUpClass(cls):
        t = AssistantTest("run")
        t.setUp()
        cls.tools = Tools.names(t, *SCOPES, push=True)
        t.doCleanups()

    def test_approvals_puts_each_tool_in_one_tier(self):
        spec = importlib.util.spec_from_file_location("approvals", HERE / "approvals.py")
        ap = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ap)
        tiers = {"READS": ap.READS, "TO_USER": ap.TO_USER, "ALWAYS_ASK": ap.ALWAYS_ASK, "JUDGED": ap.JUDGED}
        for name in self.tools:
            with self.subTest(tool=name):
                self.assertEqual(len([t for t, s in tiers.items() if name in s]), 1,
                                 f"{name}: in {[t for t, s in tiers.items() if name in s]} of approvals.py's tiers")

    def test_the_assistant_prompt_knows_each_tool(self):
        src = (HERE / "webui-models.py").read_text()
        names = set(re.findall(r'"(\w+)"', re.search(r"ASSISTANT_TOOL_NAMES = \((.*?)\)\n", src, re.S).group(1)))
        self.assertEqual(names, set(self.tools))

    def test_the_chat_page_has_a_readable_name_for_each_tool(self):
        js = (HERE / "open-webui" / "brand" / "tool-names.js").read_text()
        for name in self.tools:
            with self.subTest(tool=name):
                self.assertRegex(js, rf"\b{name}\s*:\s*\['[^']+', '[^']+', '[^']+'\]")


if __name__ == "__main__":
    unittest.main()
