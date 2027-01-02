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
import runpy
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
DATA, GMAIL_DIR, BANK_DIR = tempfile.mkdtemp(), tempfile.mkdtemp(), tempfile.mkdtemp()
os.environ.update(ASSISTANT_DATA=DATA, GMAIL_DIR=GMAIL_DIR, BANK_DIR=BANK_DIR, ASSISTANT_KEY="test")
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
            *system, user = (m["content"] for m in body["messages"])      # one message: is it on at all?
            system = "".join(system)
            self.model_calls += 1
            answer = self.model(system, user)
            return Reply({"choices": [{"message": {"content": json.dumps(answer) if isinstance(answer, dict) else answer}}]})
        raise AssertionError(f"unexpected request: {parts.netloc}{parts.path}")


class AssistantTest(unittest.TestCase):
    scopes = ("mail",)

    def setUp(self):
        self.home = pathlib.Path(DATA) / "users" / USER
        for d in (self.home, pathlib.Path(GMAIL_DIR) / USER, pathlib.Path(BANK_DIR) / USER):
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


class FilesRead(AssistantTest):
    def test_a_name_in_any_script_fits_the_header(self):
        """The file reader gets an ASCII name with its extension; the answer keeps the real one."""
        sent = []

        def reader(req, timeout=None):
            sent.append(req)
            for k, v in req.header_items():
                v.encode("ascii")                 # http.client refuses anything past Latin-1
            return Reply({"ok": True, "kind": "PDF", "text": "hello"})

        read_file = find("read_file")
        with patch.dict(read_file.__globals__, virus_scan=lambda data: None), \
                patch("urllib.request.urlopen", reader):
            out = read_file(b"%PDF", "the Drive file 示例 é.pdf", "示例 é.pdf", "application/pdf示", "drive_read")
        self.assertEqual(sent[0].get_header("X-filename"), "__ _.pdf")
        self.assertEqual(sent[0].get_header("X-type"), "application/pdf")
        self.assertIn("示例 é.pdf", out)
        self.assertIn("hello", out)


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

    def test_a_stopped_model_costs_no_try(self):
        def off(system, user):
            raise urllib.error.HTTPError("http://litellm", 500, "off", {}, None)

        def this_mail_only(system, user):      # the model is on: it is this mail it can't take
            return off(system, user) if system else "Hi"
        self.net.add(2, text="The form is due next week.")
        runs = {"dates.json": find("dates_once"), **{r["file"]: find(r["run"]).run for r in READERS.values()}}
        self.net.model = off
        for _ in range(4):
            for run in runs.values():
                run()
        for file in runs:
            s = self.stored(file)
            self.assertEqual((len(s["queue"]), s["tries"], s["read"]), (2, {}, {}), file)
        self.net.model = this_mail_only
        for run in runs.values():
            run()
        for file in runs:
            self.assertEqual(set(self.stored(file)["tries"].values()), {1}, file)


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


class PictureModels(unittest.IsolatedAsyncioTestCase):
    """Run both chat paths' shared picture code with fake Open WebUI forms and engines."""

    rapid = "binarystar-qwen-rapid-nsfw:qwen-rapid-nsfw"
    pose = "data:image/png;base64,cG9zZQ=="

    def setUp(self):
        from types import SimpleNamespace as Obj
        from unittest.mock import AsyncMock, MagicMock

        self.calls = []

        async def render(*, request, user, metadata, form_data, strict):
            self.assertTrue(strict)
            self.assertEqual(user, "caller")
            self.calls.append(form_data)
            return [{"url": f"result-{len(self.calls)}"}]

        self.resolve = AsyncMock()
        modules = patch.dict(sys.modules, {
            "fastapi": MagicMock(), "fastapi.responses": MagicMock(), "fastapi.concurrency": MagicMock(),
            "open_webui.utils.auth": MagicMock(),
            "open_webui.routers.images": Obj(CreateImageForm=Obj, EditImageForm=Obj,
                                            image_edits=render, image_generations=render),
            "open_webui.utils.images.connections": Obj(resolve_image_model=self.resolve,
                                                       get_image_model_ref=lambda c, m: f"{c}:{m}"),
        })
        modules.start()
        self.addCleanup(modules.stop)
        for name in ("poses", "references"):
            key = "open_webui.utils.binarystar_" + name
            spec = importlib.util.spec_from_file_location(key, HERE / "open-webui" / (name + ".py"))
            module = sys.modules[key] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            setattr(self, name, module)

    async def picture(self, model, images=(), refs=(), pose=None, separate=False):
        return await self.references.make_picture("request", "caller", {}, model=model, prompt="fox",
                                                  images=list(images), refs=refs, pose=pose, size="1344x768",
                                                  separate=separate)

    def test_image_mode_requests_the_tool_only_on_the_first_call(self):
        spec = {"type": "function", "function": {"name": "generate_image", "parameters": {}}}
        form = {"tools": [spec], "tool_choice": "auto"}
        metadata = {"features": {}, "tools": {"generate_image": {"type": "builtin"}}}
        for feature in (True, {"model": self.rapid, "size": "1344x768"}):
            metadata["features"]["image_generation"] = feature
            first = self.references.picture_request(form, metadata)
            self.assertEqual(first["tool_choice"], {"type": "function", "function": {"name": "generate_image"}})
            self.assertEqual(form["tool_choice"], "auto")
            self.assertEqual(metadata["features"]["image_generation"], feature)
            self.assertIs(first["tools"], form["tools"])

    def test_image_mode_asks_in_words_where_the_engine_cannot_force_a_tool(self):
        from copy import deepcopy
        image, other = ({"type": "function", "function": {"name": n}} for n in ("generate_image", "search_web"))
        metadata = {"features": {"image_generation": True}, "tools": {"generate_image": {"type": "builtin"}}}
        for content in ("a fox", [{"type": "text", "text": "a fox"}]):
            form = {"model": "nemochonk-nano-95b", "tools": [other, image],
                    "messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"},
                                 {"role": "user", "content": content}]}
            kept = deepcopy(form)
            first = self.references.picture_request(form, metadata)
            self.assertNotIn("tool_choice", first)
            self.assertEqual(first["tools"], [image])
            self.assertEqual(first["messages"][:2], form["messages"][:2])
            last = first["messages"][2]["content"]
            self.assertIn("call generate_image now", last if isinstance(last, str) else last[-1]["text"])
            self.assertEqual(form, kept)

    def test_image_mode_respects_other_requests_and_tool_permissions(self):
        form = {"tools": [{"type": "function", "function": {"name": "generate_image"}}]}
        metadata = {"features": {"image_generation": True}, "tools": {"generate_image": {"type": "builtin"}}}
        for changes in ({"features": {}}, {"features": {"image_generation": True, "video_generation": True}},
                        {"assistant_message_id": "resume"}, {"task": "title_generation"}, {"tools": {}},
                        {"tools": {"generate_image": {"type": "external"}}}):
            self.assertIs(self.references.picture_request(form, {**metadata, **changes}), form)
        for changes in ({"tool_choice": "none"}, {"tool_choice": {"function": {"name": "search_web"}}},
                        {"response_format": {"type": "json_object"}}, {"tools": []}):
            request = {**form, **changes}
            self.assertIs(self.references.picture_request(request, metadata), request)

    def test_editor_upgrade_preserves_access_and_customizations(self):
        from copy import deepcopy
        page = runpy.run_path(str(HERE / "webui-models.py"))
        defaults = page["IMAGE_CONNECTIONS"]
        visible = [c for c in defaults if c["config"]["capabilities"]["image_generation"]]
        self.assertEqual(len(visible), 8)
        self.assertTrue(all(c["config"]["capabilities"]["image_edit"] for c in visible))
        images = deepcopy([c for c in visible if c["id"] in ("binarystar-z-image", "binarystar-chroma",
                                                              "binarystar-qwen-image-21-nsfw")])
        for c in images:
            cfg = c["config"]
            cfg["capabilities"]["image_edit"] = False
            cfg.pop("edit_workflow", None)
            cfg.pop("edit_nodes", None)
            cfg.update(enable=False, model_names={"custom": "my label"})
        previous = deepcopy(images)
        scope = {}
        inside = page["INSIDE"]
        exec(inside[inside.index("def enable_picture_edits"):inside.index("async def main")], scope)
        upgrade = scope["enable_picture_edits"]
        upgrade(images, defaults)
        for old, new in zip(previous, images):
            self.assertTrue(new["config"]["capabilities"]["image_edit"])
            for field in ("enable", "model_names", "access_grants"):
                self.assertEqual(old["config"][field], new["config"][field])
        cfg = images[-1]["config"]
        self.assertFalse(cfg["access_grants"])
        graph = json.loads(cfg["edit_workflow"])
        self.assertEqual(graph["8"]["inputs"]["latent_image"], ["5", 2])
        self.assertEqual(graph["4"]["class_type"], "LoraLoaderModelOnly")
        self.assertEqual(graph["5"]["inputs"]["images.image_4"], ["23", 0])
        self.assertEqual(cfg["edit_nodes"][1]["key"], "seed")
        previous[-1]["config"]["access_grants"] = [{"permission": "read"}]
        upgrade(previous, defaults)
        self.assertFalse(previous[-1]["config"]["capabilities"]["image_edit"])

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "mask conversion needs WebUI's Pillow")
    def test_redraw_size_and_mask_polarity(self):
        import io
        from PIL import Image

        source = io.BytesIO()
        Image.new("RGB", (1600, 900)).save(source, format="PNG")
        files = [("image[]", ("picture.png", source, "image/png"))]
        data = {"prompt": "toy boat"}
        sizes = {"1024x1024", "1344x768", "768x1344"}
        with patch.object(sys.modules["open_webui.utils.images.connections"], "BINARYSTAR_IMAGE_SIZES", sizes,
                          create=True):
            self.references.sd_edit_mask(data, files, None, True)
            self.assertEqual(data["size"], "1344x768")
            self.assertIn('"strength":0.65', data["prompt"])
            self.assertEqual(Image.open(files.pop()[1][1]).getextrema(), (255, 255))
            marked = Image.new("RGBA", (2, 1), (100, 20, 5, 0))
            marked.putpixel((1, 0), (100, 20, 5, 255))
            mask = io.BytesIO()
            marked.save(mask, format="PNG")
            url = "data:image/png;base64," + base64.b64encode(mask.getvalue()).decode()
            self.references.sd_edit_mask({}, files, url, False)
            self.assertEqual(Image.open(files[-1][1][1]).tobytes(), bytes([255, 0]))

    async def test_single_source_redraw_and_limits(self):
        for model in ("binarystar-z-image:z-image-turbo", "chroma-uncanny"):
            await self.picture(model, refs=["scarf"])
            self.assertEqual(self.calls[-1].image, ["scarf"])
            with self.assertRaisesRegex(ValueError, "multiple pictures"):
                await self.picture(model, ["fox"], ["scarf"])
            await self.picture(model, ["one", "two"])
            self.assertEqual([f.image for f in self.calls[-2:]], [["one"], ["two"]])

    async def test_batch_keeps_every_upload_in_order(self):
        sources = [f"picture-{i}" for i in range(6)]
        results = await self.picture(self.rapid, sources)
        self.assertEqual([f.image for f in self.calls], [[s] for s in sources])
        self.assertEqual(results, [{"url": f"result-{i}"} for i in range(1, 7)])
        self.assertTrue(all(f.model == self.rapid for f in self.calls))

    async def test_reference_slots_are_per_render(self):
        refs = ["red", "blue", "green"]
        await self.picture(self.rapid, ["one", "two"], refs)
        self.assertEqual([f.image for f in self.calls], [["one", *refs], ["two", *refs]])
        await self.picture(self.rapid, ["one", "two"], refs[:2])
        self.assertEqual(self.calls[-1].image, ["one", "two", "red", "blue"])
        self.assertEqual(len(self.calls), 3)

    async def test_separate_edits_keep_each_pose_with_its_picture(self):
        message = {"user_message": {"content": [{"type": "text", "text": "Edit these one by one"}]}}
        results = await self.picture(self.rapid, ["a", "b"], ["scarf"], self.pose,
                                     separate=self.references.separate_edits(message))
        self.assertEqual([f.image for f in self.calls],
                         [["a", "scarf"], ["result-1", self.pose], ["b", "scarf"], ["result-3", self.pose]])
        self.assertEqual(results, [{"url": "result-2"}, {"url": "result-4"}])
        self.assertTrue(self.references.separate_edits("逐张处理"))
        self.assertFalse(self.references.separate_edits("Combine both pictures into a landscape"))

    async def test_upload_fallback_does_not_collect_old_turns(self):
        files = [{"type": "image", "url": f"photo-{i}"} for i in range(6)]
        metadata = {"files": files, "user_message": {"files": [files[-1]]}}
        self.assertEqual(await self.references.given_images(None, metadata), ["photo-5"])
        metadata["user_message"] = {"content": "draw a boat"}
        self.assertIsNone(await self.references.given_images(None, metadata))
        self.assertEqual(await self.references.given_images(None, {"files": files}), [f["url"] for f in files])

    async def test_video_uses_this_turn_and_checks_catalog_access(self):
        from unittest.mock import AsyncMock
        video = {"references": [{"c": "props", "id": "ball", "v": 0}]}
        form = {"tools": [{"function": {"name": "generate_video"}}]}
        metadata = {"features": {"video_generation": video}, "tools": {"generate_video": {"type": "builtin"}},
                    "files": [{"type": "image", "url": "old"}],
                    "user_message": {"files": [{"type": "image", "url": "first", "id": "first"},
                                               {"type": "file", "file": {"id": "clip", "meta": {"content_type": "video/mp4"}}},
                                               {"type": "audio", "url": "data:audio/wav;base64,YQ=="}]}}
        self.assertEqual(self.references.picture_request(form, metadata)["tool_choice"]["function"]["name"],
                         "generate_video")
        with patch.object(self.references, "reference_images", AsyncMock(return_value=["ball"])) as refs:
            with patch.object(self.references, "_entry", return_value={"x": True}):
                with self.assertRaisesRegex(ValueError, "admins"):
                    await self.references.video_inputs(metadata, None, [], [], [])
                refs.assert_not_awaited()
            with patch.object(self.references, "_entry", return_value={}):
                inputs = await self.references.video_inputs(metadata, None, ["invented"], [], [])
                self.assertEqual(inputs, (["/api/v1/files/first/content", "ball"], ["/api/v1/files/clip/content"], ["data:audio/wav;base64,YQ=="]))

    async def test_reference_and_both_pose_passes_keep_the_pick(self):
        atlas = "data:image/jpeg;base64,YXRsYXM="
        refs = self.references.Refs(["scarf", atlas])
        refs.kinds = ["outfit", "pose"]
        refs.size = "1344x768"
        await self.picture(self.rapid, refs=refs, pose=self.pose)
        self.assertEqual([f.model for f in self.calls], [self.rapid] * 3)
        self.assertEqual([f.image for f in self.calls], [["scarf"], ["result-1", atlas], ["result-2", self.pose]])
        self.assertEqual(self.calls[0].size, refs.size)
        self.assertIn("picture 2", self.calls[1].prompt)

    async def test_pose_with_and_without_an_upload(self):
        await self.picture(self.rapid, pose=self.pose)
        self.resolve.assert_awaited_once_with("request", "caller", "image_edit", self.rapid, strict=True)
        await self.picture(self.rapid, ["upload"], pose=self.pose)
        self.assertEqual([f.model for f in self.calls], [self.rapid] * 3)
        self.assertEqual(self.calls[1].image, ["result-1", self.pose])
        self.assertEqual(self.calls[2].image, ["upload", self.pose])

    async def test_no_wasted_generation_if_edit_unavailable(self):
        self.resolve.side_effect = ValueError("cannot edit")
        with self.assertRaisesRegex(ValueError, "cannot edit"):
            await self.picture("z-image-turbo", pose=self.pose)
        self.assertFalse(self.calls)

    async def test_default_workflows_and_other_editors(self):
        refs = self.references.Refs(["scarf"])
        refs.size = "1344x768"
        for model in (None, self.references.EVERYDAY, "qwen-image-2.1"):
            await self.picture(model, refs=refs, pose=self.pose)
            sized, transfer = self.calls[-2:]
            self.assertEqual(sized.model, self.references.SIZED)
            self.assertEqual(transfer.model, "binarystar-qwen-image-21-pose:qwen-image-2.1")
            self.assertEqual(transfer.image[0], self.pose)
        for model in ("ideogram-4.6", "qwen-rapid-sfw", self.rapid):
            await self.picture(model, ["upload"], refs)
            form = self.calls[-1]
            self.assertEqual((form.model, form.image, form.size), (model, ["upload", "scarf"], None))
            await self.picture(model, ["upload"])
            self.assertEqual(self.calls[-1].model, model)


class Journal(unittest.TestCase):
    """What the Journal (open-webui/journal.py) takes from a report's chat. Its database side needs Open WebUI."""

    def setUp(self):
        from unittest.mock import MagicMock

        modules = patch.dict(sys.modules, {"fastapi": MagicMock(), "pydantic": types.SimpleNamespace(BaseModel=object),
                                           "open_webui": MagicMock(), "open_webui.utils": MagicMock(),
                                           "open_webui.utils.auth": MagicMock()})
        modules.start()
        self.addCleanup(modules.stop)
        spec = importlib.util.spec_from_file_location("bstar_journal", HERE / "open-webui" / "journal.py")
        self.j = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.j)

    def test_the_headline_is_the_last_push(self):
        call = lambda name, args: {"type": "function_call", "name": name, "arguments": args}
        got = self.j.gist_of([call("binarystar-assistant_send_push", json.dumps({"title": "t", "message": "first"})),
                              call("binarystar-assistant_send_push", json.dumps({"title": "t", "message": " last "})),
                              call("binarystar-assistant_weather", "{}"), {"type": "message"}])
        self.assertEqual(got, "last")
        for output in (None, [], [call("binarystar-assistant_send_push", "{broken")], [call("x_send_push", "[]")]):
            self.assertEqual(self.j.gist_of(output), "")

    def test_the_report_is_the_answer_to_the_prompt_not_a_later_one(self):
        chat = {"p": {"role": "user", "parentId": None}, "r": {"role": "assistant", "parentId": "p", "timestamp": 1, "content": "brief"},
                "q": {"role": "user", "parentId": "r"}, "s": {"role": "assistant", "parentId": "q", "timestamp": 9, "content": "later"}}
        self.assertEqual(self.j.first_reply(chat)["content"], "brief")
        self.assertIsNone(self.j.first_reply({}))

    def test_search_gives_the_line_without_its_markdown(self):
        text = "## Mail\n- **Needs you:** the [Dentist](https://example.com/dentist) waits"
        self.assertEqual(self.j.line_with(text, "dentist"), "Needs you: the Dentist waits")
        self.assertIsNone(self.j.line_with(text, "example.com"))

    def test_each_report_automation_is_in_the_journal(self):
        src = (HERE / "webui-models.py").read_text()
        for kind, name in self.j.KINDS.items():
            with self.subTest(kind=kind):
                self.assertIn(f'"{kind}"', src)
                self.assertIn(f'"name": "{name}"', src)
        self.assertEqual(src.count("Format, for the Journal page:"), len(self.j.KINDS))


class OtherFiles(unittest.TestCase):
    """Each tool is named, the same way, in every file that must know it."""

    @classmethod
    def setUpClass(cls):
        t = AssistantTest("run")
        t.setUp()
        bank_file([])
        cls.tools = Tools.names(t, *SCOPES, push=True)
        (pathlib.Path(BANK_DIR) / USER / "bank.json").unlink()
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


OTHER_USER = "00000000-0000-4000-8000-000000000002"


def bank_file(transactions, env="production", **item):
    """What host/plaid.py leaves for this account: one bank with a checking account and a card."""
    acct = lambda i, name, mask, kind, now: {"id": i, "name": name, "mask": mask, "type": kind, "subtype": "", "current": now,
                                             "available": None, "limit": None, "currency": "USD"}
    f = pathlib.Path(BANK_DIR) / USER / "bank.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"env": env, "t": int(time.time()), "items": [{
        "id": "b1", "name": "First Example", "error": None, "repair": False, "complete": True, "t": int(time.time()),
        "accounts": [acct("chk", "Checking", "0001", "depository", 1200.5), acct("card", "Card", "0002", "credit", 300),
                     acct("home", "Mortgage", "0003", "loan", 90000)],
        "transactions": transactions, **item}]}))


def paid(name, amount, days_ago=0, category="GENERAL_MERCHANDISE", detail="", account="card", pending=False):
    return {"account": account, "date": (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d"), "amount": amount,
            "currency": "USD", "name": name, "pending": pending, "category": category, "detail": detail}


class Banks(AssistantTest):
    """The connected banks: what counts as spending, what repeats, and whose they are."""

    def test_no_bank_no_tools(self):
        self.assertNotIn("bank_balances", [t["name"] for t in find("tools")()])
        with self.assertRaisesRegex(ValueError, "no bank is connected"):
            find("bank_balances")()
        bank_file([])
        self.assertIn("bank_balances", [t["name"] for t in find("tools")()])

    def test_another_account_sees_nothing(self):
        bank_file([paid("Shop", 5)])
        tok = find("ACCOUNT").set(OTHER_USER)
        try:
            self.assertFalse(find("bank_on")())
            with self.assertRaises(ValueError):
                find("bank_transactions")()
        finally:
            find("ACCOUNT").reset(tok)

    def test_spending_counts_each_purchase_once(self):
        bank_file([paid("Shop", 100), paid("Shop refund", -30), paid("Mortgage", 2000, category="LOAN_PAYMENTS",
                                                                    detail="LOAN_PAYMENTS_MORTGAGE_PAYMENT", account="chk"),
                   paid("Card payment", 500, category="LOAN_PAYMENTS", detail="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", account="chk"),
                   paid("Payment thank you", -500, category="LOAN_PAYMENTS", detail="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"),
                   paid("Autopay", -300, category="LOAN_PAYMENTS", detail="LOAN_PAYMENTS_OTHER_PAYMENT"),     # on the card itself
                   paid("Payment received", -2000, category="LOAN_PAYMENTS", account="home"),       # the mortgage's own copy
                   paid("Payroll", -4000, category="INCOME", account="chk"), paid("To savings", 700, category="TRANSFER_OUT", account="chk"),
                   paid("Long ago", 9, days_ago=40)])
        out = find("bank_spending")(days=7)
        self.assertIn(": $2,070 (refunds taken off)", out)
        self.assertIn("general merchandise: $70", out)
        self.assertIn("$700 in transfers", out)
        self.assertNotIn("Long ago", out)

    def test_repeating_charges(self):
        every = lambda name, amount, gap, n, **kw: [paid(name, amount, days_ago=2 + gap * k, **kw) for k in range(n)]
        bank_file(every("Insurance", 194.89, 30, 4) + every("Stream", 120, 365, 2) + every("Stopped", 15, 30, 4)[2:]
                  + [paid("Market", a, days_ago=2 + 7 * k) for k, a in enumerate((80, 120, 95, 60))]
                  + every("Car", 109.15, 30, 3) + [paid("Car", 12, days_ago=d) for d in (5, 9, 20)]
                  + [paid("Power", a, days_ago=3 + 30 * k) for k, a in enumerate((150, 120, 160))])
        got = {r["name"]: r for r in find("recurring_view")(find("bank_data")())}
        self.assertEqual(set(got), {"Insurance", "Stream", "Car", "Power"})     # not groceries, nor one that stopped
        self.assertEqual((got["Car"]["amount"], got["Car"]["every"]), (109.15, "month"))
        self.assertEqual((got["Stream"]["every"], got["Stream"]["month"]), ("year", 10))
        self.assertIn("$194.89 every month", find("bank_recurring")())

    def test_answers_say_what_is_wrong_with_them(self):
        bank_file([], env="sandbox")
        for tool in ("bank_balances", "bank_spending", "bank_transactions", "bank_recurring"):
            self.assertTrue(find(tool)().startswith("TEST DATA"), tool)
        bank_file([], error="Plaid refused it", repair=True)
        self.assertIn("must sign in to it again", find("bank_balances")())
        self.assertNotIn("TEST DATA", find("bank_balances")())
        bank_file([], complete=False)
        self.assertIn("totals may be too low", find("bank_spending")())

    def test_search_and_dates(self):
        bank_file([paid("Corner Cafe 4111 1111 1111 1234", 5, days_ago=1), paid("Books", 25), paid("Payroll", -10, account="chk")])
        self.assertIn("1 transaction(s)", find("bank_transactions")(query="cafe"))
        self.assertNotIn("4111 1111", find("bank_transactions")())
        self.assertIn("$10 in", find("bank_transactions")(query="checking"))
        self.assertIn("1 transaction(s)", find("bank_transactions")(min_amount=20))
        for bad in (dict(start="yesterday"), dict(start="2026-02-01", end="2026-01-01")):
            with self.assertRaises(ValueError):
                find("bank_spending")(**bad)

    def test_overview(self):
        bank_file([paid("Shop", 12.5)], env="sandbox")
        got = find("ov_bank")()
        self.assertEqual((got["test"], got["month"], got["problems"]), (True, [{"currency": "USD", "amount": 12.5}], []))


class ModelMenu(unittest.TestCase):
    """The chat page's model menu while a box is off (webui-models.py, open-webui/models_status.py)."""

    def setUp(self):
        self.page = runpy.run_path(str(HERE / "webui-models.py"))
        self.boxes = self.page["gateway_boxes"]()

    def test_every_model_of_the_gateway_has_its_boxes(self):
        text = (HERE / "litellm.yaml").read_text()
        self.assertEqual(sum(map(len, self.boxes.values())), text.count("- model_name:"))
        self.assertEqual(self.boxes["qwen4-35b-a3b"], ["castor", "pollux"])
        self.assertEqual(self.boxes["cluster"], ["cluster"])

    def test_deepseek_stands_in_for_the_assistants_model(self):
        line = re.search(r'fallbacks: \[\{ "([^"]+)": \["([^"]+)"\] \}\]', (HERE / "litellm.yaml").read_text())
        self.assertEqual(line.groups(), (self.page["ASSISTANT"]["base"], "cluster"))
        script = (HERE / "open-webui" / "brand" / "model-status.js").read_text()
        self.assertIn(f"EVERYDAY = '{self.page['ASSISTANT']['base']}'", script)

    def test_the_order_and_the_comparison_name_only_models_the_gateway_has(self):
        self.assertEqual(set(self.page["ORDER"]) - set(self.boxes), {"assistant", "arena"})
        self.assertEqual(set(self.page["ARENA"]["routes"]) - set(self.boxes), set())

    def test_admin_only_models_reach_no_one_else(self):
        only = self.page["ADMIN_ONLY"]
        self.assertEqual(set(only) - set(self.boxes), set())
        self.assertFalse(set(only) & {*self.page["ARENA"]["routes"], self.page["DEFAULT"], self.page["ASSISTANT"]["base"]})
        self.assertIn('access_grants=[] if m["admin_only"] else', self.page["INSIDE"])

    def test_a_model_is_off_only_when_every_box_it_runs_on_is(self):
        api = types.SimpleNamespace(get=lambda path: lambda f: f)
        fakes = {"fastapi": types.SimpleNamespace(APIRouter=lambda: api, Depends=lambda f: None),
                 "open_webui": types.ModuleType("open_webui"), "open_webui.models": types.ModuleType("m"),
                 "open_webui.models.config": types.SimpleNamespace(Config=None),
                 "open_webui.utils": types.ModuleType("u"),
                 "open_webui.utils.auth": types.SimpleNamespace(get_verified_user=None)}
        with patch.dict(sys.modules, fakes):
            off_models = runpy.run_path(str(HERE / "open-webui" / "models_status.py"))["off_models"]
        off = off_models(self.boxes, {"castor": False, "pollux": True, "cluster": False})
        self.assertEqual(off["qwen3.8-flash-next"], "castor")
        self.assertEqual(off["cluster"], "cluster")
        self.assertFalse({"qwen4-35b-a3b", "qwen4-35b", "gpt-oss-120b"} & set(off))
        self.assertEqual(off_models(self.boxes, {"castor": False, "pollux": False})["qwen4-35b-a3b"], "both")
        self.assertEqual(off_models(self.boxes, {"castor": True, "pollux": True, "cluster": True}), {})


class Accounts(AssistantTest):
    """Each account keeps to its own folder; a call that names none gets nothing."""

    def test_each_account_its_own_reminders(self):
        find("remind_me")("water the plants", in_minutes=30)
        tok = find("ACCOUNT").set(OTHER_USER)
        try:
            self.assertEqual(find("reminders")(), "No reminders or follow-ups are set.")
            find("remind_me")("call the bank", in_minutes=60)
            self.assertIn("call the bank", find("reminders")())
            self.assertNotIn("water the plants", find("reminders")())
        finally:
            find("ACCOUNT").reset(tok)
        mine = find("reminders")()
        self.assertIn("water the plants", mine)
        self.assertNotIn("call the bank", mine)
        theirs = pathlib.Path(DATA) / "users" / OTHER_USER / "reminders.json"
        self.assertEqual(oct(theirs.stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct(theirs.parent.stat().st_mode & 0o777), "0o700")

    def test_no_account_no_folder(self):
        for name in ("", "../etc", "00000000-0000-4000-8000-00000000000Z"):
            tok = find("ACCOUNT").set(name)
            try:
                with self.assertRaises(ValueError, msg=name):
                    find("home")()
            finally:
                find("ACCOUNT").reset(tok)


class Reminders(AssistantTest):
    """Reminders go off once at their time (and again at the next, when they repeat); follow-ups go quiet when
    an answer comes, and say so when none has by their time."""

    def setUp(self):
        super().setUp()
        self.sent = []
        mod = sys.modules[find("reminders_once").__module__]
        def send_push(text, title="", priority="", link=None, **kw):
            if self.push_fails:
                raise OSError("no phone answered")
            self.sent.append((title, text))
        self.push_fails = False
        p = patch.object(mod, "send_push", send_push)
        p.start()
        self.addCleanup(p.stop)
        w = find("WATCHER").load()
        w["quiet"] = ""                             # these tests mustn't depend on the hour they run at
        find("WATCHER").save(w)

    def add(self, **item):
        store = find("REMINDERS")
        r = store.load()
        r["items"].append({"id": f"{len(r['items']):04x}", "created": int(time.time()), **item})
        store.save(r)

    def test_times(self):
        parse = find("parse_time")
        now = time.time()
        self.assertAlmostEqual(parse(in_minutes=10), now + 600, delta=2)
        later = datetime.now().astimezone() + timedelta(days=3)
        t = parse(later.strftime("%Y-%m-%dT%H:%M:00Z"))     # what a model may send: seconds and a zone, read as local
        self.assertEqual(datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M"), later.strftime("%Y-%m-%d %H:%M"))
        self.assertEqual(datetime.fromtimestamp(parse(later.strftime("%Y-%m-%d"))).hour, 9)   # a day alone: 09:00
        for bad in (dict(at="2020-01-01 10:00"), dict(at=(later + timedelta(days=400)).strftime("%Y-%m-%d %H:%M")),
                    dict(at="next tuesday"), dict()):
            with self.assertRaises(ValueError, msg=bad):
                parse(**bad)

    def test_repeats(self):
        nxt = find("next_time")
        t = datetime(2025, 1, 31, 9, 0).timestamp()          # a Friday, the 31st, long past
        for repeat in ("daily", "weekdays", "weekly", "monthly"):
            d = datetime.fromtimestamp(nxt(t, repeat, 31))
            with self.subTest(repeat=repeat):
                self.assertGreater(d.timestamp(), time.time())
                self.assertLessEqual(d.timestamp(), time.time() + 32 * 86400)
                self.assertEqual((d.hour, d.minute), (9, 0))      # the same wall-clock time, across daylight saving
                if repeat == "weekdays":
                    self.assertLess(d.weekday(), 5)
                if repeat == "weekly":
                    self.assertEqual(d.weekday(), 4)
                if repeat == "monthly":
                    import calendar
                    self.assertEqual(d.day, min(31, calendar.monthrange(d.year, d.month)[1]))

    def test_a_reminder_goes_off_once(self):
        self.add(kind="remind", text="take the medicine", at=int(time.time()) - 5, repeat=None)
        find("reminders_once")()
        find("reminders_once")()
        self.assertEqual(self.sent, [("Reminder", "take the medicine")])
        r = find("REMINDERS").load()
        self.assertEqual((r["items"], r["done"][0]["result"]), ([], "sent"))

    def test_a_repeating_one_moves_on(self):
        self.add(kind="remind", text="stand up", at=int(time.time()) - 5, repeat="daily")
        find("reminders_once")()
        r = find("REMINDERS").load()
        self.assertEqual(len(self.sent), 1)
        self.assertGreater(r["items"][0]["at"], time.time())
        self.assertEqual(r["done"], [])

    def test_a_failed_push_is_tried_for_ten_minutes(self):
        self.push_fails = True
        self.add(kind="remind", text="recent", at=int(time.time()) - 5, repeat=None)
        self.add(kind="remind", text="old", at=int(time.time()) - 700, repeat=None)
        find("reminders_once")()
        r = find("REMINDERS").load()
        self.assertEqual([x["text"] for x in r["items"]], ["recent"])          # tried again on the next pass
        self.assertEqual(r["done"][0]["result"], "not sent: no phone answered")

    def test_a_follow_up_goes_quiet_when_answered(self):
        self.add(kind="follow", text="waiting: no mail from the landlord has come", at=int(time.time()) + 86400,
                 checked=0, query="landlord@example.com", since=int(time.time()) - 60, subject="", who="the landlord")
        self.net.mail["m1"] = ("The Landlord <landlord@example.com>", "Re: the heater", "Fixed tomorrow.", time.time())
        find("reminders_once")()
        r = find("REMINDERS").load()
        self.assertEqual((r["items"], r["done"][0]["result"], self.sent), ([], "answered", []))
        self.assertTrue(any("from:(landlord@example.com)" in q for q in self.net.queries))

    def test_a_follow_up_says_when_none_came(self):
        self.add(kind="follow", text="waiting: no mail from the landlord has come", at=int(time.time()) - 5,
                 checked=0, query="landlord@example.com", since=int(time.time()) - 86400, subject="", who="the landlord")
        find("reminders_once")()
        self.assertEqual(self.sent, [("No answer from the landlord", "waiting: no mail from the landlord has come")])
        self.assertEqual(find("REMINDERS").load()["done"][0]["result"], "no answer: sent")


class Words(unittest.TestCase):
    def test_scrub_keeps_last_four(self):
        scrub = find("scrub")
        self.assertEqual(scrub("Card 4111 1111 1111 1234 was charged"), "Card …1234 was charged")
        self.assertEqual(scrub("SSN 123-45-6789."), "SSN …6789.")
        self.assertEqual(scrub("Account 000123456789 closes"), "Account …6789 closes")
        # at the end of a sentence too
        self.assertEqual(scrub("Card 4111 1111 1111 1234."), "Card …1234.")
        self.assertEqual(scrub("Account 000123456789, due soon"), "Account …6789, due soon")
        self.assertEqual(scrub("ID 987654321."), "ID …4321.")
        self.assertEqual(scrub("total 12345678.90"), "total 12345678.90")        # an amount, not an account
        kept = "Due 2026-12-20, call 555-123-4567, total 1,234.56, ref 1234567"
        self.assertEqual(scrub(kept), kept)
        self.assertEqual(scrub("a\n\n  b", 300), "a b")
        self.assertEqual(len(scrub("x" * 500)), 300)

    def test_quiet_hours(self):
        quiet = find("quiet_now")
        at = lambda h, m=0: datetime.now().astimezone().replace(hour=h, minute=m, second=0).timestamp()
        night = {"quiet": "22:00-07:00"}
        self.assertTrue(quiet(night, at(23)))
        self.assertTrue(quiet(night, at(6, 59)))
        self.assertFalse(quiet(night, at(7)))
        self.assertFalse(quiet(night, at(12)))
        self.assertTrue(quiet({"quiet": "09:00-17:00"}, at(12)))
        self.assertFalse(quiet({"quiet": ""}, at(23)))
        self.assertFalse(quiet({"quiet": "late"}, at(23)))


class Repeats(AssistantTest):
    """The same search again and again is refused, so a stuck job ends."""

    def setUp(self):
        super().setUp()
        from assistant import server
        self.server, self.ran = server, []
        self.now = 1000.0
        for p in (patch.object(server, "SEARCHES", {}),
                  patch.object(server, "tools", lambda: [{"name": "mail_search"}, {"name": "mail_read"}]),
                  patch.object(server.time, "monotonic", lambda: self.now),
                  patch.dict(server.FUNCTIONS, {
                      "mail_search": lambda query, limit=10: self.ran.append(query) or "found",
                      "mail_read": lambda id: self.ran.append(id) or "found"})):
            p.start()
            self.addCleanup(p.stop)

    def call(self, name="mail_search", **arguments):
        out = self.server.mcp({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        self.assertFalse(out["result"]["isError"])
        return out["result"]["content"][0]["text"]

    def test_same_search_is_refused(self):
        for _ in range(self.server.REPEAT_MAX):
            self.assertEqual(self.call(query="a", limit=5), "found")
        self.assertEqual(self.call(limit=5, query="a"), self.server.REPEATED)
        self.assertEqual(len(self.ran), self.server.REPEAT_MAX)
        self.assertEqual(self.call(query="b", limit=5), "found")        # another search still runs

    def test_searches_in_rotation_are_refused(self):
        for _ in range(20):
            for q in "abcd":
                self.call(query=q)
        self.assertEqual(len(self.ran), 4 * self.server.REPEAT_MAX)

    def test_only_the_window_changes(self):
        # the loop of 2027-01-01: four searches in turn, each round with another newer_than:
        for days in range(1, 21):
            for q in "abcd":
                self.call(query=f"from:example.com subject:{q} newer_than:{days}d", limit=20)
        self.assertEqual(len(self.ran), 4 * self.server.REPEAT_MAX)

    def test_going_back_month_by_month_still_runs(self):
        for m in range(1, 12):
            self.assertEqual(self.call(query=f"receipt after:2026/{m}/1 before:2026/{m + 1}/1"), "found")

    def test_runs_again_after_a_pause(self):
        for _ in range(self.server.REPEAT_MAX + 1):
            self.call(query="a")
        self.now += self.server.REPEAT_WINDOW + 1
        self.assertEqual(self.call(query="a"), "found")
        self.assertEqual(len(self.server.SEARCHES), 1)

    def test_accounts_and_other_tools_are_apart(self):
        for _ in range(self.server.REPEAT_MAX + 1):
            self.call(query="a")
        token = self.server.ACCOUNT.set("other@example.com")
        try:
            self.assertEqual(self.call(query="a"), "found")
        finally:
            self.server.ACCOUNT.reset(token)
        for _ in range(self.server.REPEAT_MAX + 2):
            self.assertEqual(self.call("mail_read", id="x"), "found")


class StuckTools(unittest.TestCase):
    """A reply stuck on a refused tool goes on without it (open-webui/stuck_tools.py)."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("bstar_stuck_tools", HERE / "open-webui" / "stuck_tools.py")
        self.stuck = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.stuck)

    def reply(self, *results):
        """A reply that searched once per result: its output items, its next request, its tools."""
        output, messages = [], [{"role": "user", "content": "wrap up"}]
        for n, text in enumerate(results):
            output += [{"type": "function_call", "call_id": f"c{n}", "name": "a_mail_search"},
                       {"type": "function_call_output", "call_id": f"c{n}", "output": [{"type": "input_text", "text": text}]}]
            messages += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}"}]},
                         {"role": "tool", "tool_call_id": f"c{n}", "content": text}]
        tools = {"a_mail_search": {}, "a_send_push": {}}
        return {"messages": messages, "tools": [{"type": "function", "function": {"name": t}} for t in tools]}, output, tools

    def test_the_refusal_is_the_assistants(self):
        from assistant import server
        self.assertTrue(server.REPEATED.startswith(self.stuck.REFUSED))

    def test_below_the_limit_nothing_changes(self):
        payload, output, tools = self.reply("found", *[self.stuck.REFUSED] * (self.stuck.REFUSALS_MAX - 1))
        self.assertIs(self.stuck.without_stuck_tools(payload, output, tools), payload)
        self.assertEqual(len(tools), 2)

    def test_only_the_stuck_tool_goes(self):
        payload, output, tools = self.reply("found", *[self.stuck.REFUSED + " x"] * 5)
        before = json.dumps(payload)
        new = self.stuck.without_stuck_tools(payload, output, tools)
        self.assertEqual(list(tools), ["a_send_push"])
        self.assertEqual([t["function"]["name"] for t in new["tools"]], ["a_send_push"])
        # the real result and one refusal are left, each call still beside its result
        calls = [c["id"] for m in new["messages"] for c in m.get("tool_calls") or []]
        results = [m["tool_call_id"] for m in new["messages"] if m["role"] == "tool"]
        self.assertEqual((calls, results), (["c0", "c1"], ["c0", "c1"]))
        self.assertIn("switched off", new["messages"][-1]["content"])
        self.assertEqual(json.dumps(payload), before)       # the chat's own messages are untouched

    def test_what_was_said_beside_a_refused_call_stays(self):
        payload, output, tools = self.reply(*[self.stuck.REFUSED] * 3)
        payload["messages"][3]["content"] = "Looking once more."
        payload["messages"][3]["tool_calls"].append({"id": "other"})
        payload["messages"][5]["content"] = "And again."
        new = self.stuck.without_stuck_tools(payload, output, tools)["messages"]
        self.assertEqual([m["content"] for m in new if m["role"] == "assistant"], ["", "Looking once more.", "And again."])
        self.assertEqual(new[3]["tool_calls"], [{"id": "other"}])
        self.assertNotIn("tool_calls", new[4])

    def test_no_tools_left(self):
        payload, output, tools = self.reply(*[self.stuck.REFUSED] * 3)
        payload["tools"], payload["tool_choice"] = payload["tools"][:1], "auto"
        new = self.stuck.without_stuck_tools(payload, output, tools)
        self.assertNotIn("tools", new)
        self.assertNotIn("tool_choice", new)


class Server(AssistantTest):
    """The HTTP server: Open WebUI's key, the account it names, and nothing without both."""

    def setUp(self):
        super().setUp()
        from http.server import ThreadingHTTPServer
        import threading
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), find("Handler"))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, body=None, key="test", user=USER):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        h = {"Content-Type": "application/json"}
        if key is not None:
            h["Authorization"] = f"Bearer {key}"
        if user is not None:
            h["X-Binarystar-User"] = user
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data) if data else None

    def test_health_names_no_account(self):
        code, out = self.call("GET", "/health", key=None, user=None)
        self.assertEqual((code, set(out)), (200, {"ok", "accounts"}))

    def test_key_and_account(self):
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        self.assertEqual(self.call("POST", "/mcp", ping, key=None)[0], 401)
        self.assertEqual(self.call("POST", "/mcp", ping, key="wrong")[0], 401)
        self.assertEqual(self.call("POST", "/mcp", ping, user=None)[0], 400)
        self.assertEqual(self.call("POST", "/mcp", ping, user="someone")[0], 400)
        self.assertEqual(self.call("POST", "/mcp", ping), (200, {"jsonrpc": "2.0", "id": 1, "result": {}}))
        self.assertEqual(self.call("POST", "/push/test", {}, key=None)[0], 401)
        self.assertEqual(self.call("POST", "/elsewhere", {})[0], 404)

    def test_tools_by_http(self):
        code, out = self.call("POST", "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertIn("mail_search", [t["name"] for t in out["result"]["tools"]])
        code, out = self.call("POST", "/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                               "params": {"name": "send_mail", "arguments": {}}})
        self.assertEqual(out["error"]["message"], "no tool send_mail")      # there is no sending, by any name
        code, out = self.call("POST", "/mcp", [{"jsonrpc": "2.0", "id": 4, "method": "ping"},
                                               {"jsonrpc": "2.0", "method": "notifications/initialized"}])
        self.assertEqual(out, [{"jsonrpc": "2.0", "id": 4, "result": {}}])


if __name__ == "__main__":
    unittest.main()
