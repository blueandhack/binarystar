"""Offline tests for the hub: sign-in, the private exit's names, the lab tools (MCP), the buttons that pass
on to the other box's hub, and the server itself on a free port (pages, sign-in, who may call what).

    python3 -m unittest hub.test_hub        # from ~/binarystar (make test)

Nothing here needs a box, and nothing here touches one: the other box's hub is a fake one on another free
port, every other URL is refused (so llama-swap, Prometheus and the real hubs are out of reach, even on a
box), and /vpn-state is replaced by scratch folders where a test needs it.
"""
import hashlib
import contextlib
import http.client
import http.server
import importlib
import io
import json
import time
import os
import pathlib
import shutil
import struct
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request


def _serve(handler):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class FakePeer(http.server.BaseHTTPRequestHandler):
    """The other box's hub: keeps what it was sent, says no to an upgrade it doesn't have."""
    seen = []

    def log_message(self, *a):
        pass

    def answer(self, code, out):
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.answer(200, {"box": "pollux", "loaded": [], "models": [], "inflight": []})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        FakePeer.seen.append((self.path, body))
        if self.path == "/api/upgrade":
            return self.answer(400, {"error": "not waiting here"})
        self.answer(200, {"ok": True, "on": "pollux"})


PEER = _serve(FakePeer)

# The tests run on the boxes too (make test), beside a real llama-swap, Prometheus and hubs: whatever the hub
# asks by URL goes to the fake other hub or nowhere, so no test can load a model or press a real button.
_urlopen = urllib.request.urlopen


def _only_the_fake(url, *a, **kw):
    full = url.full_url if isinstance(url, urllib.request.Request) else url
    if urllib.parse.urlsplit(full).netloc != f"127.0.0.1:{PEER.server_port}":
        raise urllib.error.URLError(f"not from a test: {full}")
    return _urlopen(url, *a, **kw)


urllib.request.urlopen = _only_the_fake
SALT = bytes(16)
PASSWORD = "correct horse battery"
os.environ.update(BOX="castor", PEER=f"pollux=http://127.0.0.1:{PEER.server_port}", PROM="", NAS_HOST="",
                  HUB_PASSWORD_HASH=f"pbkdf2_sha256:1000:{SALT.hex()}:"
                                    + hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), SALT, 1000).hex())
for k in ("VPN", "PRIVATE_EXIT"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    hub = importlib.import_module("hub.server")     # the package: it imports every module
except ImportError:
    hub = importlib.import_module("hub.hub")        # the single file it was before


def modules():
    return [m for n, m in sorted(sys.modules.items()) if (n == "hub" or n.startswith("hub.")) and m]


def find(name):
    """A name of the hub, in whichever of its modules defines it."""
    for m in modules():
        v = m.__dict__.get(name)
        if v is None or isinstance(v, types.ModuleType):
            continue
        if not callable(v) or getattr(v, "__module__", m.__name__) == m.__name__:   # where it's defined
            return v
    raise LookupError(name)


class patch:
    """Set a name in every hub module that has it (each module has its own copy of what it imports), and put
    it back after: patch(PRIVATE_EXIT=True, PX_SITES=path)."""
    def __init__(self, **values):
        self.values, self.old = values, []

    def __enter__(self):
        for m in modules():
            for k, v in self.values.items():
                if k in m.__dict__:
                    self.old.append((m, k, m.__dict__[k]))
                    setattr(m, k, v)
        assert {k for _, k, _ in self.old} == set(self.values), "not a name of the hub"

    def __exit__(self, *a):
        for m, k, v in reversed(self.old):
            setattr(m, k, v)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir)


class SignIn(unittest.TestCase):
    def test_password(self):
        self.assertTrue(find("password_ok")(PASSWORD))
        self.assertFalse(find("password_ok")("wrong"))
        h = find("hash_password")("another password")
        self.assertTrue(h.startswith("pbkdf2_sha256:600000:"))

    def test_session(self):
        ok = find("session_ok")
        c = find("session_cookie")()
        self.assertTrue(ok(c))
        exp, _, sig = c.partition(".")
        self.assertFalse(ok(f"{int(exp) + 1}.{sig}"))
        self.assertFalse(ok(""))

    def test_wait_before_try(self):
        fails, wait = find("FAILS"), find("wait_before_try")
        fails["192.0.2.9"] = (4, 0)
        self.assertEqual(wait("192.0.2.9"), 0)
        import time
        fails["192.0.2.9"] = (5, time.time())
        self.assertAlmostEqual(wait("192.0.2.9"), 15, delta=1)
        fails["192.0.2.9"] = (12, time.time())
        self.assertAlmostEqual(wait("192.0.2.9"), 900, delta=1)
        fails.pop("192.0.2.9")

    def test_host_ok(self):
        ok = find("host_ok")
        for h in ("pollux", "castor.local", "pollux:80", "192.168.1.50", "[::1]:80", "pollux.example.ts.net"):
            self.assertTrue(ok(h), h)
        for h in ("evil.example.com", "", None, "pollux.example.com"):
            self.assertFalse(ok(h), h)


class PrivateExitNames(unittest.TestCase):
    def test_names(self):
        name = find("px_name")
        self.assertEqual(name("https://www.Example.com/path?q=1"), "example.com")
        self.assertEqual(name("*.shop.example.com:443"), "shop.example.com")
        self.assertEqual(name("user@example.org"), "example.org")
        for bad in ("", "192.168.1.50", "localhost", "nas.local", "github.io", "pollux.lan", "a_b.example"):
            with self.assertRaises(ValueError, msg=bad):
                name(bad)

    def test_off_this_box(self):
        self.assertEqual(find("px_change")("add", "example.com")[0], 404)


class PrivateExitList(Scratch):
    def test_add_and_remove(self):
        sites, change = self.dir / "sites", find("px_change")
        with patch(PRIVATE_EXIT=True, PX_SITES=sites, VPN_STATE=self.dir / "vpn"):
            (self.dir / "vpn").write_text("off\n")       # no tunnel to ask about here
            self.assertEqual(change("add", "shop.example.com", "model", "  a   CAPTCHA  ")[0], 200)
            self.assertEqual(change("add", "https://www.example.com/x")[1], {"ok": True, "site": "example.com"})
            listed = find("px_sites")()
            self.assertEqual([x["site"] for x in listed], ["example.com"])    # the domain covers its subdomain
            self.assertEqual(change("add", "a.example.com")[1].get("already"), True)
            self.assertEqual(change("remove", "example.org")[0], 404)
            self.assertEqual(change("toggle", "example.org")[0], 400)
            self.assertIn("example.com (added by the user", find("private_exit_sites")())
            self.assertIn("The VPN is off", find("use_private_exit")("example.net", "a sign-in"))
            line = [l for l in sites.read_text().splitlines() if l.startswith("example.net")][0]
            self.assertEqual(line.split("\t")[2:], ["model", "a sign-in"])
            self.assertEqual(oct(sites.stat().st_mode & 0o777), "0o644")
            self.assertEqual(change("remove", "example.com")[0], 200)
            self.assertEqual([x["site"] for x in find("px_sites")()], ["example.net"])

    def test_full(self):
        with patch(PRIVATE_EXIT=True, PX_SITES=self.dir / "sites", PX_MAX=2):
            change = find("px_change")
            change("add", "example.com"), change("add", "example.org")
            self.assertEqual(change("add", "example.net")[0], 409)


class Readings(Scratch):
    """What the hub reads from files the rest of the lab writes."""
    def test_files(self):
        read, write = find("read_json"), find("write_atomic")
        f = self.dir / "a.json"
        self.assertEqual(read(f, {}), {})
        write(f, '{"x": 1}', 0o600)
        self.assertEqual((read(f), oct(f.stat().st_mode & 0o777)), ({"x": 1}, "0o600"))
        f.write_text('{"x": ')                     # half-written
        self.assertIsNone(read(f))
        self.assertEqual(list(self.dir.iterdir()), [f])    # no .tmp left behind

    def test_updates(self):
        (self.dir / "bstar_updates.prom").write_text(
            '# HELP x\nbstar_apt_upgradable{kind="security"} 3\nbstar_apt_upgradable{kind="other"} 7\n'
            'bstar_reboot_required 1\nbstar_image_outdated{container="a",image="b"} 1\n'
            'bstar_image_outdated{container="c",image="d"} 1\nbstar_updates_last_run_seconds 1700000000\n')
        (self.dir / "bstar_vulns.prom").write_text(
            'bstar_image_vulnerabilities{image="b",severity="CRITICAL"} 2\nbstar_image_vulnerabilities{image="b",severity="HIGH"} 5\n')
        with patch(TEXTFILE=self.dir):
            u = find("updates")()
        self.assertEqual({k: u[k] for k in ("security", "other", "reboot", "images", "critical", "high", "checked")},
                         {"security": 3, "other": 7, "reboot": True, "images": 2, "critical": 2, "high": 5,
                          "checked": 1700000000.0})
        with patch(TEXTFILE=self.dir / "none"):
            self.assertIsNone(find("updates")())

    def test_engine_test(self):
        f = self.dir / "bstar_memory.prom"
        row = 'bstar_container_info{{container="{}",image="{}",state="{}",health="",project="",policy="no"}} 1\n'.format
        got = find("engine_test")
        with patch(NETDEV=f):
            self.assertIsNone(got())                                      # no list yet
            for want, rows in (("abc", [row("ds-strix", "binarystar/strix:abc", "running"), row("hub", "python:3", "running")]),
                               (None, [row("binarystar-rpc", "binarystar/strix:abc", "running")]),    # cluster mode
                               ("9b6", [row("stfold", "binarystar/strixfold:9b6", "running")]),
                               (None, [row("binarystar-rpc", "binarystar/strixfold:9b6", "running")]),
                               (None, [row("ds-strix", "binarystar/strix:abc", "exited")]),
                               (None, [row("llm", "binarystar/llm:castor", "running")])):
                f.write_text("".join(rows))
                self.assertEqual(got(), want, rows)
            f.write_text(row("ds-strix", "binarystar/strix:abc", "running"))
            os.utime(f, (1, 1))                                           # host/memory.py stopped
            self.assertIsNone(got())

    def test_engine(self):
        engine = find("engine")
        self.assertEqual(engine("/app/llama-server -m x.gguf"), "llama.cpp")
        self.assertEqual(engine("halogen-run --model y"), "Halogen")
        self.assertEqual(engine("sd-server --listen"), "sd.cpp")
        self.assertEqual(engine("something-else"), "something-else")
        self.assertEqual(engine(""), "")

    def test_dns_name(self):
        # "pollux.example.ts.net" written out, then a pointer back to it (compression)
        name = b"".join(bytes([len(p)]) + p.encode() for p in "pollux.example.ts.net".split(".")) + b"\0"
        msg = b"\0" * 12 + name + b"\xc0\x0c"
        self.assertEqual(find("dns_name")(msg, 12), ("pollux.example.ts.net", 12 + len(name)))
        self.assertEqual(find("dns_name")(msg, 12 + len(name)), ("pollux.example.ts.net", 14 + len(name)))

    def test_live_metrics(self):
        with patch(LIVE_TOTAL={'say "hi"': [10, 20]}):
            text = find("live_metrics")()
        self.assertIn('bstar_live_tokens_written_total{model="say \\"hi\\""} 10', text)
        self.assertIn('bstar_live_requests_open{model="say \\"hi\\""} 0', text)
        self.assertTrue(text.endswith("\n"))

    def test_cluster_live(self):
        text = ("# HELP x\ntensorfold:requests_running {}\ntensorfold:requests_waiting {}\ntensorfold:generation_tokens_running {}\n"
                "tensorfold:prompt_tokens_total {}\ntensorfold:generation_tokens_total {}\n"
                'tensorfold:request_decode_seconds_bucket{{le="1"}} 9\ntensorfold:request_decode_seconds_sum {}\n').format
        said, live, total = {"m": ""}, {"decode_tokens_per_second": 77.5, "prefill_tokens_per_second": 1800.0}, {}
        opener = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=lambda url, timeout: io.BytesIO(said["m"].encode())),
                                       parse=urllib.parse)
        state = {"ok": False, "open": 0, "since": 0.0, "last": None, "tok": None}

        def look(*counts):
            said["m"] = text(*counts)
            find("read_cluster")()
            return state["tok"]
        with patch(CLUSTER_LIVE=state, CLUSTER_SEEN={}, LIVE_TOTAL=total, LIVE_TOK={}, INFLIGHT={}, urllib=opener,
                   get_json=lambda url, timeout: {"live": live}):
            self.assertIsNone(look(0, 0, 0, 100, 1000, 20))
            self.assertEqual((state["ok"], find("open_requests")(), find("live_tokens")()), (True, [], {}))
            tok = look(1, 2, 0, 100, 1000, 20)                      # one reading its prompt, two waiting
            self.assertEqual((tok["reading"], tok["read_tps"], tok["written"]), (1, 1800.0, 0))
            self.assertEqual([q["model"] for q in find("open_requests")()], ["cluster"] * 3)
            tok = look(1, 0, 50, 100, 1000, 20)
            self.assertEqual((tok["tps"], tok["written"], tok["reading"]), (77.5, 50, 0))
            self.assertEqual(find("live_tokens")()["cluster"], tok)
            self.assertIsNone(look(0, 0, 0, 400, 1150, 22))         # 150 tokens in 2 s
            self.assertEqual((state["last"], total["cluster"]), (75.0, [150, 300]))
            look(0, 0, 0, 0, 0, 0)                                  # the engine restarted
            self.assertEqual((state["last"], total["cluster"]), (75.0, [150, 300]))
            said["m"] = "llamacpp:requests_processing 1\n"
            self.assertRaises(ValueError, find("read_cluster"))

    def test_check_view(self):
        view = find("check_view")
        self.assertIsNone(view("nope"))
        v = view({"t": "5", "ok": 1, "calls": 3, "failed": [{"name": "x" * 99, "note": "n"}, "junk"] + [{}] * 20})
        self.assertEqual((v["t"], v["ok"], len(v["failed"]), len(v["failed"][0]["name"])), (5, True, 7, 40))


class UpgradesRow(Scratch):
    """The Upgrades row: host/upgrades' list and its run, and a button pressed that nothing picked up."""
    def files(self):
        return dict(UPG_LIST=self.dir / "upgrades.json", UPG_RUN=self.dir / "upgrade-run.json", UPG_ASK=self.dir / "upgrade")

    def test_row(self):
        f = self.files()
        with patch(**f):
            self.assertIsNone(find("upgrades")())
            f["UPG_LIST"].write_text(json.dumps({"t": 1, "items": [{"id": "rebuild:a", "action": "upgrade", "ref": "a@x",
                                                                     "verdict": "safe", "why": []}]}))
            row = find("upgrades")()
            self.assertEqual(row["items"], [{"id": "rebuild:a", "action": "upgrade", "verdict": "safe"}])  # no ref, no empty why
            self.assertEqual(find("upgrade")("castor", "rebuild:b"), (400, {"error": "not waiting here"}))
            with patch(local=lambda: {}):
                self.assertEqual(find("upgrade")("castor", "rebuild:a")[0], 200)
            self.assertEqual(json.loads(f["UPG_ASK"].read_text())["id"], "rebuild:a")
            self.assertEqual(find("upgrades")()["run"]["state"], "starting")
            self.assertEqual(find("upgrade")("castor", "rebuild:a"), (409, {"error": "busy with another"}))
            old = time.time() - 120
            os.utime(f["UPG_ASK"], (old, old))
            self.assertIn("nothing picked up", find("upgrades")()["run"]["note"])
            f["UPG_RUN"].write_text(json.dumps({"state": "running", "asked": int(old), "t": int(time.time()) - 4 * 3600}))
            self.assertIn("stopped without finishing", find("upgrades")()["run"]["note"])


class PowerCost(unittest.TestCase):
    P = {"summer_peak": 0.5, "summer_off": 0.4, "winter_peak": 0.3, "winter_off": 0.2}

    def at(self, *when):
        return int(time.mktime((*when, 0, 0, 0, 0, -1)))

    def test_prices(self):
        self.assertEqual(find("prices")("0.5,0.4, 0.3,0.2"), self.P)
        for text in ("", "0.4", "a,b,c,d"):
            self.assertIsNone(find("prices")(text))
        self.assertEqual([find("span")(t, (1, 2)) for t in ("16-21", "", "4pm")], [(16, 21), (1, 2), (1, 2)])
        with patch(PRICES=self.P, PEAK=(16, 21), SUMMER=(6, 9)):
            got = [find("price")(self.at(2026, m, 10, h)) for m, h in ((7, 16), (7, 21), (1, 20), (1, 15), (9, 0), (10, 0))]
        self.assertEqual(got, [0.5, 0.4, 0.3, 0.2, 0.4, 0.2])

    def test_a_month(self):
        start = self.at(2026, 1, 10, 0)
        day = [start + i * 300 for i in range(288)]
        with patch(PRICES=self.P, PEAK=(16, 21), SUMMER=(6, 9), WALL_IDLE=0, WALL_PER_WATT=1):
            out, hours = find("month")({"pollux": {t: 100.0 for t in day}, "castor": {t: 100.0 for t in day[:144]}})
            self.assertEqual(hours, 24)
            # 2.4 kWh a day: 0.5 at the peak price, 1.9 at the other
            self.assertEqual(out["pollux"], {"usd": 15.9, "kwh": 72.0, "watts": 100.0})
            self.assertEqual(out["castor"], {"usd": 7.2, "kwh": 36.0, "watts": 50.0})      # off from noon
            self.assertEqual(find("month")({"pollux": {t: 100.0 for t in day[:12]}})[0], {})     # an hour says nothing
            self.assertEqual(find("month")({}), ({}, 0))
        with patch(SNAP={**find("SNAP"), "cost": None}):
            self.assertEqual(find("cost_metrics")(), "")
        with patch(SNAP={**find("SNAP"), "cost": {"box": {"castor": out["castor"], "pollux": out["pollux"]}}}):
            self.assertIn("\nbstar_power_month_dollars 7.2\n", find("cost_metrics")())     # this box's only


class Tools(unittest.TestCase):
    def call(self, msg, may=True):
        return find("mcp")(msg, may)

    def test_list_and_call(self):
        init = self.call({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "binarystar")
        names = [t["name"] for t in self.call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]]
        self.assertEqual(names, ["lab_status", "list_models"])     # no private exit on this box
        out = self.call({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "lab_status"}})
        self.assertFalse(out["result"]["isError"])
        self.assertIn("castor", out["result"]["content"][0]["text"])
        self.assertIsNone(self.call({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(self.call({"jsonrpc": "2.0", "id": 4, "method": "nope"})["error"]["code"], -32601)
        self.assertEqual(self.call({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                    "params": {"name": "use_private_exit"}})["error"]["code"], -32602)


    def test_the_mode_and_who_answers(self):
        def said(**box):
            b = {"models": [], "ports": {"8080": False, "4000": True}, **box}
            with patch(status=lambda: {"boxes": {"castor": b, "pollux": b}, "nas": None}):
                return find("lab_status")(), find("list_models")()
        on = {"cluster": True, "cluster_mode": {"model": "deepseek", "state": "on"}}
        for text in said(**on):
            self.assertTrue(text.startswith("Mode: cluster mode. DeepSeek V4.1 Flash"), text)
        self.assertIn("llama-swap off for cluster mode", said(**on)[0])
        for box, start in (({"ports": {"8080": True}}, "Mode: normal"), ({"cluster_mode": {"model": "deepseek", "state": "off"}}, "Mode: normal"),
                           ({"cluster_mode": {"model": "deepseek", "state": "starting"}}, "Mode: switching"),
                           ({**on, "engine_test": "abc"}, "Mode: normal")):
            text = said(**box)[0]
            self.assertTrue(text.startswith(start), text)
            self.assertNotIn("off for cluster mode", text)


class PassedOn(unittest.TestCase):
    """The buttons for what the other box has: each goes to its hub with the same JSON, and the answer
    (its code too) comes back."""
    def setUp(self):
        FakePeer.seen.clear()
        find("SNAP")["peer"] = None

    def check(self, code_out, path, body, code=200):
        self.assertEqual(code_out[0], code, code_out)
        self.assertEqual(FakePeer.seen, [(path, body)])

    def test_buttons(self):
        self.check(find("vpn_switch")("on"), "/api/vpn", {"want": "on"})
        self.assertEqual(find("SNAP")["peer"]["box"], "pollux")       # the other box's row, read again at once
        self.setUp()
        self.check(find("px_api")("add", "example.com"), "/api/private-exit", {"action": "add", "site": "example.com"})
        for model in ("minimax-h3-singularity", "ltx-2.5", "wan-2.2", "wan-2.2-v2v", "wan-2.2-animate", "wan-2.2-animate-2",
              "wan-2.2-t2v", "wan-2.2-i2v", "wan-2.2-i2v-remix-3"):
            self.setUp()
            self.check(find("control")("load", model), "/api/model", {"action": "load", "model": model})
        self.setUp()
        self.check(find("upgrade")("pollux", "rebuild:x"), "/api/upgrade", {"box": "pollux", "id": "rebuild:x"}, 400)
        self.setUp()
        self.check(find("assistant_change")("check", None), "/api/assistant", {"want": "check", "user": None})
        self.setUp()
        # passed on first, then this box's own switch, which castor here hasn't got
        self.check(find("cluster_switch")("off"), "/api/cluster", {"want": "off"}, 404)

    def test_refused_there(self):
        # the other box says no: its code and words come back (400 here), or for the cluster, a 502
        self.check(find("upgrade")("pollux", "x"), "/api/upgrade", {"box": "pollux", "id": "x"}, 400)
        self.assertEqual(find("upgrade")("pollux", "x")[1], {"error": "not waiting here"})
        with patch(PEER_URL="http://127.0.0.1:9"):          # nothing listens there
            self.assertEqual(find("cluster_switch")("off")[0], 502)
            with self.assertRaises(OSError):
                find("vpn_switch")("on")

    def test_nothing_real(self):
        # what this box serves (llama-swap here) is out of the tests' reach
        with self.assertRaises(urllib.error.URLError):
            find("get_json")("http://127.0.0.1:8080/running")

    def test_refused_here(self):
        self.assertEqual(find("vpn_switch")("maybe")[0], 400)
        self.assertEqual(find("control")("load", "qwen4-35b")[0], 400)
        self.assertEqual(find("upgrade")("andromeda", "x")[0], 404)
        self.assertEqual(find("assistant_change")("disconnect", "not-an-id")[0], 400)
        self.assertEqual(FakePeer.seen, [])


class Server(unittest.TestCase):
    """The hub's own server on a free port."""
    @classmethod
    def setUpClass(cls):
        cls.srv = find("Server")(("127.0.0.1", 0), find("Handler"))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.cookie = find("COOKIE") + "=" + find("session_cookie")()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, method, path, body=None, headers=None, signed=False, person=True):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        h = {"Host": "castor", **(headers or {})}
        if person:
            h["X-Forwarded-For"] = "192.168.1.50"       # as tailscale serve passes a browser on
        if signed:
            h["Cookie"] = self.cookie
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict(r.getheaders()), data

    def test_signed_out(self):
        code, h, _ = self.req("GET", "/connect")
        self.assertEqual((code, h["Location"]), (302, "/login?next=%2Fconnect"))
        code, _, data = self.req("GET", "/login?next=/upkeep")
        self.assertEqual(code, 200)
        self.assertIn(b'name="next" value="/upkeep"', data)
        self.assertIn(b"Password for castor", data)
        code, _, data = self.req("POST", "/api/vpn", b"{}", {"Content-Type": "application/json"})
        self.assertEqual(code, 401)
        self.assertEqual(self.req("GET", "/api/status")[0], 401)

    def test_sign_in(self):
        form = "password=wrong&next=/upkeep"
        code, _, data = self.req("POST", "/login", form, {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(code, 401)
        find("FAILS").clear()
        form = "password=" + PASSWORD.replace(" ", "+") + "&next=/upkeep"
        code, h, _ = self.req("POST", "/login", form, {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual((code, h["Location"]), (303, "/upkeep"))
        self.assertIn("HttpOnly", h["Set-Cookie"])
        code, _, _ = self.req("POST", "/login", form, {"Content-Type": "application/x-www-form-urlencoded",
                                                      "Origin": "http://evil.example.com"})
        self.assertEqual(code, 403)

    def test_pages(self):
        for path, view, title in (("/", "status", "<title>Binary Star</title>"),
                                  ("/upkeep", "upkeep", "<title>Upkeep · Binary Star</title>"),
                                  ("/assistant", "assistant", "<title>Assistant · Binary Star</title>")):
            code, h, data = self.req("GET", path, signed=True)
            page = data.decode()
            self.assertEqual(code, 200, path)
            self.assertIn(f'data-page="{view}"', page)
            self.assertIn(f'data-nav="{view}" aria-current="page"', page)
            self.assertIn(title, page)
            self.assertIn('let ST={"self": "castor"', page)       # the status, drawn at the first paint
            self.assertNotIn("%BOX%", page)
        code, h, data = self.req("GET", "/", signed=True, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(h.get("Content-Encoding"), "gzip")
        st = json.loads(self.req("GET", "/api/status", signed=True)[2])
        self.assertEqual(sorted(st["boxes"]), ["castor", "pollux"])
        self.assertEqual(self.req("GET", "/nothing", signed=True)[0], 404)
        self.assertEqual(self.req("GET", "/", signed=True, headers={"Host": "evil.example.com"})[0], 302)

    def test_machines(self):
        self.assertEqual(self.req("GET", "/api/local", person=False)[0], 200)
        self.assertEqual(self.req("GET", "/api/local")[0], 401)
        self.assertEqual(self.req("GET", "/metrics", person=False)[0], 200)
        msg = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        code, _, data = self.req("POST", "/mcp", msg, {"Content-Type": "application/json"}, person=False)
        self.assertEqual((code, json.loads(data)["result"]), (200, {}))
        self.assertEqual(self.req("POST", "/mcp", msg, {"Content-Type": "application/json"})[0], 403)
        code, _, _ = self.req("POST", "/api/vpn", "want=on", {"Content-Type": "text/plain"}, signed=True)
        self.assertEqual(code, 415)

    def test_a_failure_is_logged(self):
        def broken(*a):
            raise RuntimeError("no such reading")
        with contextlib.redirect_stderr(io.StringIO()) as log:
            with patch(status=broken):
                code, _, data = self.req("GET", "/api/status?q=quiet-words", signed=True)
            self.assertEqual((code, json.loads(data)), (500, {"error": "no such reading"}))
            with patch(BUTTONS={"/api/vpn": broken}):
                code, _, _ = self.req("POST", "/api/vpn", b"{}", {"Content-Type": "application/json"}, signed=True)
            self.assertEqual(code, 502)
        self.assertIn("GET '/api/status' 500: ", log.getvalue())
        self.assertIn("POST '/api/vpn' 502: ", log.getvalue())
        self.assertEqual(log.getvalue().count("RuntimeError: no such reading"), 2)      # each with its traceback
        self.assertNotIn("quiet-words", log.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.req("GET", "/nothing", signed=True)[0], 404)
        self.assertEqual(log.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
