"""Offline tests for host/vpn.py: the switch (apply), the tunnels' moves (rotate) and the private exit's file.

    cd host && python3 -m unittest test_vpn        (make test)

Nothing here touches a box: Gluetun's control servers and the tools' networks (vpn-net.sh) are a fake world
with its own clock, docker, make and systemctl are fakes, no URL is reached, and the repo, its .env, the
state folder and the lock are scratch files.
"""
import contextlib
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import vpn as u  # noqa: E402


def _no_url(*a, **kw):
    raise urllib.error.URLError("not from a test")


def _no_command(cmd, *a, **kw):
    raise AssertionError(f"not from a test: {cmd}")


urllib.request.urlopen = _no_url
u.subprocess = types.SimpleNamespace(run=_no_command)     # vpn.py's commands only: other tests run git

LINK = {t: link for t, (_, link) in u.TUNNELS.items()}
CONTROL = {ctl: t for t, (ctl, _) in u.TUNNELS.items()}
K1, K2, K3 = "a" * 42 + "E=", "b" * 42 + "I=", "c" * 42 + "Q="     # shaped like WireGuard keys, nobody's


class World:
    """Four Gluetun tunnels, the three tools' networks, and a clock that sleeping moves on."""

    def __init__(self):
        self.now = 1_800_000_000.0
        self.exits = {"tunnel-1": ("1.0.0.1", "Dallas", "US"), "tunnel-2": ("1.0.0.2", "New York", "US"),
                      "tunnel-3": ("1.0.0.3", "Buffalo", "US"), "tunnel-4": ("1.0.0.4", "Miami", "US")}
        self.on = {"vpn-search": "tunnel-1", "vpn-read": "tunnel-3", "vpn-code": "tunnel-2"}
        self.open = {}              # tunnel -> connections still open through it
        self.servers = []           # (ip, city) the next reconnects land on; none left: it stays down
        self.keys, self.used, self.failing = [], [], set()

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s

    def api(self, addr, path, method="GET", body=None, key=""):
        t = CONTROL[addr]
        if method == "PUT":
            self.keys.append(key)
            self.exits[t] = None if body["status"] == "stopped" or not self.servers else (*self.servers.pop(0), "US")
            return {}
        e = self.exits[t]
        if path == "/v1/vpn/status":
            return {"status": "running" if e else "stopped"}
        return {"public_ip": e[0], "city": e[1], "country": e[2]} if e else {"public_ip": ""}

    def net(self, tool, *args):
        if tool in self.failing:
            return None
        if args[0] == "current":
            return LINK[self.on[tool]]
        if args[0] == "count":
            return str(self.open.get(next(t for t, l in LINK.items() if l == args[1]), 0))
        if args[0] == "use":
            self.on[tool] = next(t for t, l in LINK.items() if l == args[1])
            self.used.append((tool, self.on[tool]))
            return ""
        raise AssertionError(args)


class VPNTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        (self.repo / "gateway" / "state" / "rotate").mkdir(parents=True)
        (self.repo / ".env").write_text("NORDVPN_PRIVATE_KEY=x\nVPN_CONTROL_KEY=ctl\n")
        self.w = World()
        state = self.repo / "gateway" / "state"
        self.set(REPO=self.repo, STATE=state, LOG=state / "rotate" / "vpn.json", ROUTES=state / "rotate" / "routes",
                 LOCK=str(self.repo / "lock"), api=self.w.api, net=self.w.net,
                 time=types.SimpleNamespace(time=self.w.time, sleep=self.w.sleep))

    def set(self, **values):
        for k, v in values.items():
            p = mock.patch.object(u, k, v)
            p.start()
            self.addCleanup(p.stop)

    def switch(self, word):
        (self.repo / "gateway" / "state" / "vpn").write_text(word + "\n")

    def rotate(self, log=None):
        if log is not None:
            u.LOG.write_text(json.dumps(log))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            u.rotate()
        self.out = out.getvalue()
        return json.loads(u.LOG.read_text()) if u.LOG.exists() else None

    def settled(self, **due):
        """The log after a quiet run, with each named tool's move due that many seconds from now."""
        log = self.rotate()
        for n, s in due.items():
            log["tunnels"][n]["due"] = self.w.now + s
        u.LOG.write_text(json.dumps(log))
        return log


class Switch(VPNTest):
    def test_want(self):
        self.assertEqual(u.want(), "on")              # no switch yet: on, as make gateway always did
        self.switch("off")
        self.assertEqual(u.want(), "off")
        self.switch("anything")
        self.assertEqual(u.want(), "on")

    def run_apply(self, makes, healthy_after=None):
        """apply with make answering `makes` in turn (a callable may flip the switch); health turns
        healthy `healthy_after` seconds in."""
        calls, start = [], self.w.now

        def run(cmd, *a, **kw):
            calls.append(cmd)
            if cmd[0] == "make":
                rc = makes.pop(0)
                return types.SimpleNamespace(returncode=rc() if callable(rc) else rc)
            if cmd[:2] == ["docker", "inspect"]:
                ok = healthy_after is not None and self.w.now - start >= healthy_after
                return types.SimpleNamespace(stdout="healthy\n" if ok else "starting\n", returncode=0)
            raise AssertionError(cmd)
        with mock.patch.object(u.subprocess, "run", run), contextlib.redirect_stdout(io.StringIO()):
            u.apply()
        return [c for c in calls if c[0] == "make"]

    def test_on(self):
        self.assertEqual(self.run_apply([0]), [["make", "-C", str(self.repo), "vpn-apply"]])

    def test_a_click_while_it_runs(self):
        self.assertEqual(len(self.run_apply([lambda: self.switch("off") or 0, 0])), 2)

    def test_off_failing(self):
        self.switch("off")
        with self.assertRaisesRegex(SystemExit, "switching off failed"):
            self.run_apply([1])

    def test_on_waits_for_the_tunnels(self):
        self.assertEqual(len(self.run_apply([2, 0], healthy_after=95)), 2)
        self.assertGreaterEqual(self.w.now, 1_800_000_095)

    def test_on_gives_up(self):
        with self.assertRaisesRegex(SystemExit, "didn't come up in 15 min"):
            self.run_apply([2])

    def test_gives_up_on_a_switch_that_wont_hold_still(self):
        flip = lambda: self.switch("off" if u.want() == "on" else "on") or 0
        with self.assertRaisesRegex(SystemExit, "gave up after 5 tries"):
            self.run_apply([flip] * 6)


class Rotate(VPNTest):
    def test_first_run(self):
        log = self.rotate()
        self.assertEqual(set(log["tunnels"]), set(u.TOOLS))
        for n, r in log["tunnels"].items():
            self.assertEqual(r["via"], self.w.on[n])
            self.assertTrue(self.w.now + 3600 <= r["due"] <= self.w.now + 3 * 3600)
        self.assertEqual({t: p["use"] for t, p in log["pool"].items()},
                         {"tunnel-1": "vpn-search", "tunnel-2": "vpn-code", "tunnel-3": "vpn-read", "tunnel-4": "spare"})
        self.assertEqual(log["pool"]["tunnel-4"]["city"], "Miami")
        self.assertEqual((log["moves"], log["draining"], self.w.keys), ([], {}, []))
        self.assertEqual(u.ROUTES.read_text(), "vpn-search 10.77.11.11\nvpn-read 10.77.11.13\nvpn-code 10.77.11.12\n")
        self.assertEqual(oct(u.LOG.stat().st_mode & 0o777), "0o644")

    def test_a_due_tool_moves_to_a_new_city(self):
        self.settled(**{"vpn-read": -1})
        self.w.servers = [("9.0.0.1", "Dallas"), ("9.0.0.2", "Denver")]       # Dallas is vpn-search's
        log = self.rotate()
        self.assertEqual(self.w.used, [("vpn-read", "tunnel-4")])
        self.assertEqual(self.w.keys, ["ctl"] * 4)
        m = log["moves"][-1]
        self.assertEqual((m["tunnel"], m["from"], m["to"], m["ip"], m["via"]), ("vpn-read", "Buffalo", "Denver", "9.0.0.2", "tunnel-4"))
        self.assertEqual(log["draining"], {"tunnel-3": {"tool": "vpn-read", "since": self.w.now}})
        self.assertEqual(log["pool"]["tunnel-3"]["use"], "draining")
        self.assertIn("vpn-read 10.77.11.14", u.ROUTES.read_text())
        self.assertIn("Buffalo 1.0.0.3 -> Denver 9.0.0.2, tunnel-3 -> tunnel-4", self.out)

    def test_a_tunnel_still_draining_is_no_spare(self):
        self.settled(**{"vpn-read": -1})
        self.w.servers = [("9.0.0.1", "Denver")]
        self.rotate()                                   # vpn-read leaves tunnel-3 for tunnel-4
        self.w.open["tunnel-3"] = 2
        log = self.settled(**{"vpn-code": -1})
        self.w.servers = [("9.0.0.2", "Reno")]
        log = self.rotate()
        self.assertIn("vpn-code is due (due); the spare still carries open connections", self.out)
        self.assertEqual(self.w.on["vpn-code"], "tunnel-2")
        self.w.now += u.DRAIN + 1                        # after DRAIN it is the spare, open connections or not
        log = self.rotate()
        self.assertEqual(self.w.on["vpn-code"], "tunnel-3")
        self.assertEqual(log["moves"][-1]["to"], "Reno")

    def test_drained_early(self):
        self.settled(**{"vpn-read": -1})
        self.w.servers = [("9.0.0.1", "Denver")]
        self.rotate()
        self.settled(**{"vpn-code": -1})
        self.w.servers = [("9.0.0.2", "Reno")]
        self.rotate()                                   # tunnel-3 has nothing open: the spare already
        self.assertEqual(self.w.on["vpn-code"], "tunnel-3")

    def test_a_tool_whose_tunnel_is_down_goes_first(self):
        self.settled(**{"vpn-read": -1})
        self.w.servers = [("9.0.0.1", "Denver")]
        self.rotate()                                   # tunnel-3 drains, with connections still open
        self.w.open["tunnel-3"] = 5
        self.w.exits["tunnel-1"] = None                 # vpn-search's tunnel drops
        self.w.servers = [("9.0.0.2", "Reno")]
        log = self.rotate()
        self.assertEqual(self.w.on["vpn-search"], "tunnel-3")     # the drain is cut short for it
        m = log["moves"][-1]
        self.assertEqual((m["tunnel"], m["from"], m["to"]), ("vpn-search", "down", "Reno"))
        self.assertIn("(its tunnel is down)", self.out)

    def test_two_tools_in_one_city_are_split(self):
        self.w.exits["tunnel-3"] = ("1.0.0.9", "Dallas", "US")       # vpn-read beside vpn-search
        self.settled()
        self.w.servers = [("9.0.0.1", "Dallas"), ("9.0.0.2", "New York"), ("9.0.0.3", "Denver")]
        log = self.rotate()
        self.assertEqual(self.w.used, [("vpn-read", "tunnel-4")])  # the first keeps its place, the other moves
        self.assertEqual(log["moves"][-1]["to"], "Denver")
        self.assertIn("(it shares Dallas with vpn-search)", self.out)

    def test_no_free_city(self):
        self.w.exits["tunnel-3"] = ("1.0.0.9", "Dallas", "US")
        self.settled()
        self.w.servers = [("9.0.0.%d" % i, "Dallas") for i in range(u.SPLIT_TRIES)]
        log = self.rotate()
        self.assertEqual(self.w.on["vpn-read"], "tunnel-4")       # a new server, though in the same city
        self.assertIn("no city free of the other tools in 5 tries; again in an hour", self.out)
        self.assertEqual(log["tunnels"]["vpn-read"]["crowded_until"], self.w.now + u.STAY[0])
        self.w.servers = [("9.1.0.1", "Denver")]
        self.rotate()
        self.assertEqual(self.w.used, [("vpn-read", "tunnel-4")])  # not again within the hour

    def test_the_spare_doesnt_come_up(self):
        self.settled(**{"vpn-read": -1})
        log = self.rotate()                             # no server answers: it stays down
        self.assertEqual((self.w.used, log["moves"]), ([], []))
        self.assertIn("tunnel-4 didn't come up on a new server", self.out)

    def test_the_move_fails(self):
        self.settled(**{"vpn-read": -1})
        self.w.servers = [("9.0.0.1", "Denver")]
        real = self.w.net
        self.set(net=lambda tool, *a: None if a[0] == "use" else real(tool, *a))
        log = self.rotate()
        self.assertEqual((self.w.on["vpn-read"], log["moves"], log["pool"]["tunnel-4"]["use"]), ("tunnel-3", [], "spare"))
        self.assertIn("vpn-read: moving to tunnel-4 failed", self.out)

    def test_nothing_to_do(self):
        self.switch("off")
        self.assertIsNone(self.rotate())
        self.switch("on")
        (self.repo / ".env").write_text("VPN_CONTROL_KEY=ctl\n")    # no NordVPN key: no VPN
        self.assertIsNone(self.rotate())
        (self.repo / ".env").write_text("NORDVPN_PRIVATE_KEY=x\nVPN_CONTROL_KEY=ctl\n")
        self.w.failing.add("vpn-code")                               # its network is restarting
        self.assertIsNone(self.rotate())
        self.assertIn("a tool's network isn't running", self.out)
        self.w.failing.clear()
        held = u.lock()
        self.addCleanup(held.close)
        self.assertIsNone(self.rotate())
        self.assertIn("switching right now", self.out)

    def test_without_the_control_key(self):
        self.settled(**{"vpn-read": -1})
        (self.repo / ".env").write_text("NORDVPN_PRIVATE_KEY=x\n")
        self.w.servers = [("9.0.0.1", "Denver")]
        log = self.rotate()
        self.assertEqual((self.w.used, self.w.keys, log["moves"]), ([], [], []))
        self.assertIn("VPN_CONTROL_KEY is not in .env", self.out)


WG = f"""[Interface]
PrivateKey = {K1}
Address = 10.8.0.2/32, fd00::2/128   # IPv6 is left out
DNS = 1.1.1.1

[Peer]
PublicKey = {K2}
PresharedKey = {K3}
Endpoint = vps.example.com:51820
AllowedIPs = 0.0.0.0/0, ::/0
"""


def refusal(fn):
    """What a refused WireGuard file is told."""
    try:
        fn()
    except SystemExit as e:
        return str(e.code)
    except ValueError as e:
        return str(e)
    raise AssertionError("not refused")


class PrivateExit(VPNTest):
    def setUp(self):
        super().setUp()
        def lookup(host, *a):
            if host != "vps.example.com":
                raise OSError("Name or service not known")
            return [(2, 1, 6, "", ("203.0.113.7", 0))]
        self.set(socket=types.SimpleNamespace(getaddrinfo=lookup, AF_INET=2))

    def read(self, text):
        with contextlib.redirect_stdout(io.StringIO()):
            return u.wireguard_file(text)

    def test_a_good_file(self):
        self.assertEqual(self.read(WG), {
            "PRIVATE_EXIT_PRIVATE_KEY": K1, "PRIVATE_EXIT_PRESHARED_KEY": K3, "PRIVATE_EXIT_PUBLIC_KEY": K2,
            "PRIVATE_EXIT_ENDPOINT_IP": "203.0.113.7", "PRIVATE_EXIT_ENDPOINT_PORT": "51820",
            "PRIVATE_EXIT_ADDRESS": "10.8.0.2/32"})
        v = self.read(WG.replace("vps.example.com", "198.51.100.4").replace(f"PresharedKey = {K3}\n", ""))
        self.assertEqual((v["PRIVATE_EXIT_ENDPOINT_IP"], v["PRIVATE_EXIT_PRESHARED_KEY"]), ("198.51.100.4", ""))

    def test_bad_files(self):
        for change, said in [
            ((K1, "notakey"), "no valid PrivateKey"),
            ((K2, K1[:-2] + "B="), "no valid the [Peer]'s PublicKey"),
            ((K3, "short="), "PresharedKey isn't a WireGuard key"),
            (("10.8.0.2/32, ", ""), "no IPv4 Address"),
            (("10.8.0.2/32", "10.8.0.300/32"), "Address"),
            (("vps.example.com:51820", "[2001:db8::1]:51820"), "Endpoint of the form host:port"),
            (("vps.example.com:51820", "vps.example.com"), "Endpoint of the form host:port"),
            (("0.0.0.0/0, ", ""), "AllowedIPs must include 0.0.0.0/0"),
            (("[Peer]", "[Peer]\nPublicKey = x\n[Peer]"), "more than one [Peer]"),
        ]:
            with self.subTest(said=said):
                self.assertIn(said, refusal(lambda: self.read(WG.replace(*change))))
        self.assertIn("can't look up", refusal(lambda: self.read(WG.replace("vps.example.com", "nowhere.example"))))

    def private_exit(self, *args, stdin="", tty=False):
        f = io.StringIO(stdin)
        f.isatty = lambda: tty
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["vpn.py", "private-exit", *args]), mock.patch.object(sys, "stdin", f), \
                contextlib.redirect_stdout(out):
            u.private_exit()
        return out.getvalue()

    def test_kept_in_env(self):
        env = self.repo / ".env"
        env.write_text("A=1\nPRIVATE_EXIT_ENDPOINT_IP=old\nB=2")
        env.chmod(0o600)
        said = self.private_exit(stdin=WG)
        text = env.read_text()
        self.assertTrue(text.startswith("A=1\nPRIVATE_EXIT_ENDPOINT_IP=203.0.113.7\nB=2\n"))
        self.assertIn(f"PRIVATE_EXIT_PRIVATE_KEY={K1}\n", text)
        self.assertEqual(oct(env.stat().st_mode & 0o777), "0o600")
        for k in (K1, K2, K3):
            self.assertNotIn(k, said)                   # the keys are never shown
        self.assertIn("203.0.113.7:51820", said)
        self.assertIn("removed from .env", self.private_exit("--remove"))
        self.assertIn("PRIVATE_EXIT_PRIVATE_KEY=\n", env.read_text())
        self.assertNotIn(K1, env.read_text())
        self.assertIn("A=1\n", env.read_text())
        with self.assertRaisesRegex(SystemExit, "make private-exit < pollux.conf"):
            self.private_exit(tty=True)

    def test_a_new_env_is_private(self):
        (self.repo / ".env").unlink()
        self.private_exit(stdin=WG)
        self.assertEqual(oct((self.repo / ".env").stat().st_mode & 0o777), "0o600")


class Units(VPNTest):
    def test_install_and_uninstall(self):
        units, calls = self.repo / "units", []
        units.mkdir()
        self.set(UNIT_DIR=units)
        run = lambda cmd, *a, **kw: calls.append(cmd) or types.SimpleNamespace(returncode=0)
        with mock.patch.object(u.subprocess, "run", run), mock.patch.object(os, "geteuid", lambda: 0), \
                contextlib.redirect_stdout(io.StringIO()):
            u.install()
            self.assertEqual(sorted(f.name for f in units.iterdir()), sorted(u.UNITS))
            self.assertIn(f"ExecStart=/usr/bin/python3 {pathlib.Path(u.__file__).resolve()} rotate",
                          (units / "bstar-vpn-rotate.service").read_text())
            self.assertIn(f"PathChanged={self.repo}/gateway/state/vpn", (units / "bstar-vpn.path").read_text())
            u.uninstall()
        self.assertEqual(list(units.iterdir()), [])
        self.assertIn(["systemctl", "enable", "--now", "bstar-vpn.path", "bstar-vpn-rotate.timer"], calls)
        with mock.patch.object(os, "geteuid", lambda: 1000), self.assertRaisesRegex(SystemExit, "sudo"):
            u.install()


if __name__ == "__main__":
    unittest.main()
