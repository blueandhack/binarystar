"""Offline tests for host/cluster.py: the hub's cluster switch, starting and stopping this box's half of
DeepSeek cluster mode, and the check at boot.

    cd host && python3 -m unittest test_cluster        (make test)

Nothing here touches a box: docker and the cluster scripts (serve.sh, rpc-worker.sh, down.sh) are a fake
world with its own clock, systemctl is a fake, no URL is reached, and the state folder and the lock are
scratch files.
"""
import contextlib
import io
import json
import os
import pathlib
import shutil
import socket
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cluster as u  # noqa: E402


def _refused(*a, **kw):
    raise AssertionError(f"not from a test: {a}")


u.subprocess = types.SimpleNamespace(run=_refused)            # cluster.py's commands only: other tests run git
u.urllib = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=_refused))


class Reply(io.BytesIO):
    status = 200


class World:
    """This box's containers, the cluster scripts that start and stop them, and a clock."""

    def __init__(self):
        self.now = 1_800_000_000.0
        self.up = {"llm"}
        self.ready_after = 600          # seconds from start until the half answers
        self.stops_after = None         # seconds from start until the half's engine dies
        self.rc = {}                    # script -> (returncode, output)
        self.ran = []
        self.flip = None                # (seconds after start, word the hub writes then)
        self.started = None

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        if self.started and self.stops_after is not None and self.now - self.started >= self.stops_after:
            self.up -= {u.HALF}
        if self.flip and self.started and self.now - self.started >= self.flip[0]:
            u.SWITCH.write_text(self.flip[1] + "\n")
            self.flip = None

    def run(self, cmd, *a, **kw):
        out = lambda rc=0, stdout="", stderr="": types.SimpleNamespace(returncode=rc, stdout=stdout, stderr=stderr)
        if cmd[0] == "docker" and cmd[1] == "inspect":
            return out(stdout="true\n" if cmd[-1] in self.up else "false\n")
        if cmd[0] == "docker" and cmd[1] == "logs":
            return out(stdout="loading\n", stderr="hip error: out of memory\n")
        name = pathlib.Path(cmd[0]).name
        self.ran.append(name)
        rc, said = self.rc.get(name, (0, ""))
        if rc:
            return out(rc, stderr=said)
        if name in ("serve.sh", "rpc-worker.sh"):
            self.up = (self.up - {"llm"}) | {u.HALF}
            self.started = self.now
        elif name == "down.sh":
            self.up = (self.up - {"binarystar-cluster", "binarystar-rpc"}) | {"llm"}
            self.started = None
        else:
            raise AssertionError(cmd)
        return out()

    def health(self, url, timeout=None):
        assert url == "http://127.0.0.1:8081/health", url
        if u.HALF in self.up and self.now - self.started >= self.ready_after:
            return Reply(b'{"status": "ok"}')
        raise OSError("connection refused")


class ClusterTest(unittest.TestCase):
    node = "castor"

    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        state = self.repo / "gateway" / "state"
        state.mkdir(parents=True)
        (self.repo / ".env").write_text(f"NODE={self.node}\nSTRIX_IMAGE=strix:abc123\nCASTOR_LINK_IP=10.77.0.1\n")
        self.w = World()
        self.linked = False
        self.set(REPO=self.repo, STATE=state, SWITCH=state / "cluster", STATUS=state / "cluster.json",
                 LOCK=str(self.repo / "lock"), NODE=self.node,
                 HALF="binarystar-cluster" if self.node == "castor" else "binarystar-rpc",
                 time=types.SimpleNamespace(time=self.w.time, sleep=self.w.sleep),
                 subprocess=types.SimpleNamespace(run=self.w.run),
                 urllib=types.SimpleNamespace(request=types.SimpleNamespace(urlopen=self.w.health)))
        if self.node != "castor":
            self.set(connected=lambda: self.linked and u.HALF in self.w.up)

    def set(self, **values):
        for k, v in values.items():
            p = mock.patch.object(u, k, v)
            p.start()
            self.addCleanup(p.stop)

    def switch(self, word):
        u.SWITCH.write_text(word + "\n")

    def apply(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            u.apply()
        self.out = out.getvalue()
        return json.loads(u.STATUS.read_text())


class Castor(ClusterTest):
    def test_want(self):
        self.assertEqual(u.want(), "off")
        self.switch("deepseek")
        self.assertEqual(u.want(), "deepseek")
        self.switch("reap")
        self.assertEqual(u.want(), "off")

    def test_on(self):
        self.switch("deepseek")
        st = self.apply()
        self.assertEqual(self.w.ran, ["serve.sh"])
        self.assertEqual((st["want"], st["state"], st["model"], st["engine"], st["box"], st["error"]),
                         ("deepseek", "on", "deepseek", "abc123", "castor", None))
        self.assertGreaterEqual(self.w.now, 1_800_000_600)
        self.assertIn("ready after 6", self.out)
        self.assertEqual(oct(u.STATUS.stat().st_mode & 0o777), "0o644")
        self.w.ran.clear()
        self.assertEqual(self.apply()["state"], "on")            # already on: nothing started again
        self.assertEqual(self.w.ran, [])

    def test_off(self):
        self.switch("deepseek")
        self.apply()
        self.switch("off")
        st = self.apply()
        self.assertEqual((self.w.ran[-1], st["want"], st["state"]), ("down.sh", "off", "off"))
        self.assertEqual(self.w.up, {"llm"})
        self.w.ran.clear()
        self.apply()                                            # already off: down.sh isn't run again
        self.assertEqual(self.w.ran, [])

    def test_the_script_fails(self):
        self.switch("deepseek")
        self.w.rc["serve.sh"] = (1, "checking files\nserve.sh: no engine image strix:abc123\n")
        st = self.apply()
        self.assertEqual((st["state"], st["error"]), ("off", "serve.sh: no engine image strix:abc123"))
        self.assertEqual(u.want(), "off")                       # the switch goes back
        self.assertEqual(self.w.ran, ["serve.sh"])              # llm still runs: nothing to stop
        self.w.rc["serve.sh"] = (1, "")
        self.switch("deepseek")
        self.assertEqual(self.apply()["error"], "serve.sh failed")

    def test_down_failing_is_said(self):
        self.switch("deepseek")
        self.apply()
        self.w.rc["down.sh"] = (1, "Error: llm: no such image\n")
        self.switch("off")
        st = self.apply()
        self.assertEqual((st["state"], st["error"]), ("off", "down.sh failed: Error: llm: no such image"))

    def test_the_engine_stops(self):
        self.switch("deepseek")
        self.w.stops_after = 120
        st = self.apply()
        self.assertEqual((st["state"], st["error"]), ("off", "the engine stopped: hip error: out of memory"))
        self.assertEqual((self.w.ran, self.w.up, u.want()), (["serve.sh", "down.sh"], {"llm"}, "off"))

    def test_never_ready(self):
        self.switch("deepseek")
        self.w.ready_after = 10 ** 9
        st = self.apply()
        self.assertEqual(st["error"], "not ready after 25 min")
        self.assertEqual(self.w.up, {"llm"})

    def test_switched_off_while_starting(self):
        self.switch("deepseek")
        self.w.flip = (60, "off")
        st = self.apply()
        self.assertEqual((self.w.ran, st["state"], st.get("error")), (["serve.sh", "down.sh"], "off", None))

    def test_a_switch_that_wont_hold_still(self):
        self.switch("deepseek")
        flips = iter(["off", "deepseek"] * 5)
        real = self.w.run
        def run(cmd, *a, **kw):
            r = real(cmd, *a, **kw)
            if pathlib.Path(cmd[0]).name in ("serve.sh", "down.sh"):
                self.switch(next(flips))
            return r
        self.set(subprocess=types.SimpleNamespace(run=run))
        with self.assertRaisesRegex(SystemExit, "gave up after 5 tries"):
            self.apply()

    def test_boot(self):
        self.switch("deepseek")
        self.w.up = set()                                       # after a reboot: the halves stopped llm
        with contextlib.redirect_stdout(io.StringIO()):
            u.boot()
        st = json.loads(u.STATUS.read_text())
        self.assertEqual((u.want(), self.w.ran, self.w.up, st["error"]), ("off", ["down.sh"], {"llm"},
                                                                         "a reboot ended cluster mode"))
        self.w.ran.clear()
        u.STATUS.unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            u.boot()                                            # an ordinary boot: nothing to do
        self.assertEqual(self.w.ran, [])
        self.assertNotIn("error", json.loads(u.STATUS.read_text()))


class Pollux(ClusterTest):
    node = "pollux"

    def test_on_once_castor_connects(self):
        self.switch("deepseek")
        self.linked = True
        st = self.apply()
        self.assertEqual((self.w.ran, st["state"], st["box"]), (["rpc-worker.sh"], "on", "pollux"))

    def test_castor_never_comes(self):
        self.switch("deepseek")
        st = self.apply()
        self.assertEqual((self.w.ran, st["error"]), (["rpc-worker.sh", "down.sh"], "not ready after 25 min"))


class Units(ClusterTest):
    def test_install_and_uninstall(self):
        units, calls = self.repo / "units", []
        units.mkdir()
        self.set(UNIT_DIR=units, subprocess=types.SimpleNamespace(run=lambda cmd, *a, **kw: calls.append(cmd)))
        with mock.patch.object(os, "geteuid", lambda: 0), contextlib.redirect_stdout(io.StringIO()):
            u.install()
            self.assertEqual(sorted(f.name for f in units.iterdir()), sorted(u.UNITS))
            self.assertIn(f"PathChanged={u.STATE}/cluster", (units / "bstar-cluster.path").read_text())
            self.assertEqual((u.want(), json.loads(u.STATUS.read_text())["state"]), ("off", "off"))
            u.uninstall()
        self.assertEqual(list(units.iterdir()), [])
        self.assertIn(["systemctl", "enable", "--now", "bstar-cluster.path"], calls)
        with mock.patch.object(os, "geteuid", lambda: 1000), self.assertRaisesRegex(SystemExit, "sudo"):
            u.install()
        self.set(NODE="box")
        with mock.patch.object(os, "geteuid", lambda: 0), self.assertRaisesRegex(SystemExit, "castor or pollux"):
            u.install()


class Link(unittest.TestCase):
    def test_connected_reads_the_kernel(self):
        def line(state, local_port, remote):
            hexip = "%08X" % int.from_bytes(socket.inet_aton(remote), "little")
            return f"   0: 0200770A:{local_port:04X} {hexip}:9A3E {state} 00000000:00000000 00:00000000 00000000 0 0 1\n"
        head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        tcp = pathlib.Path(tempfile.mkdtemp()) / "tcp"
        self.addCleanup(shutil.rmtree, tcp.parent)
        env = pathlib.Path(tcp.parent / ".env")
        env.write_text("CASTOR_LINK_IP=10.77.0.1\n")
        with mock.patch.object(u, "PROC_TCP", tcp), mock.patch.object(u, "REPO", tcp.parent):
            for lines, want in [([line("0A", 50060, "0.0.0.0")], False),             # only listening
                                ([line("01", 50060, "10.77.0.9")], False),           # someone else
                                ([line("01", 50061, "10.77.0.1")], False),           # another port
                                ([line("0A", 50060, "0.0.0.0"), line("01", 50060, "10.77.0.1")], True)]:
                tcp.write_text(head + "".join(lines))
                self.assertEqual(u.connected(), want, lines)


if __name__ == "__main__":
    unittest.main()
