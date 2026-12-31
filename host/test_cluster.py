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
import subprocess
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


class Watch(ClusterTest):
    """Cluster mode after it is on: StrixFold's halves start again by themselves, or stop for good."""

    def setUp(self):
        super().setUp()
        with (self.repo / ".env").open("a") as f:
            f.write("CLUSTER_ENGINE=strixfold\nSTRIXFOLD_IMAGE=binarystar/strixfold:f00\n")
        self.w.ready_after = 40
        self.linked = True
        self.set(connected=lambda: self.linked)
        self.switch("deepseek")
        st = self.apply()
        self.assertEqual((st["state"], st["engine"], st["engine_name"], st["ready_min"]), ("on", "f00", "StrixFold", 1))

    def watch(self):
        with contextlib.redirect_stdout(io.StringIO()):
            u.watch()
        return json.loads(u.STATUS.read_text())

    def test_nothing_to_say(self):
        before = u.STATUS.read_text()
        self.watch()
        self.assertEqual(u.STATUS.read_text(), before)

    def test_it_restarts_and_comes_back(self):
        self.w.started = self.w.now                       # the engine loads again
        st = self.watch()
        self.assertEqual((st["state"], st["again"]), ("starting", int(self.w.now)))
        self.assertEqual(self.watch()["state"], "starting")
        self.w.now += 60
        self.assertEqual(self.watch()["state"], "on")
        self.assertEqual((self.w.ran, u.want()), (["serve.sh"], "deepseek"))

    def test_the_other_half_is_gone_while_idle(self):
        self.linked = False                               # castor's still answers /health
        self.assertEqual(self.watch()["state"], "starting")

    def test_one_slow_answer_is_no_restart(self):
        self.w.started = self.w.now - 36                  # answers again within the 5 s it waits
        self.assertEqual(self.watch()["state"], "on")

    def test_it_stops_for_good(self):
        self.w.up.clear()
        st = self.watch()
        self.assertEqual((self.w.ran, u.want(), st["state"]), (["serve.sh", "down.sh"], "off", "off"))
        self.assertIn("the engine stopped", st["error"])

    def test_it_never_comes_back(self):
        self.w.started, self.w.ready_after = self.w.now, 10**9
        self.watch()
        self.w.now += u.READY_S + 60
        self.assertEqual((self.watch()["state"], u.want(), self.w.up), ("off", "off", {"llm"}))

    def test_off_or_started_by_hand_is_left_alone(self):
        self.switch("off")
        self.w.up.clear()
        self.watch()
        self.assertEqual(self.w.ran, ["serve.sh"])

    def test_not_while_apply_works(self):
        self.w.up.clear()
        with u.locked():
            self.watch()
        self.assertEqual(self.w.ran, ["serve.sh"])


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
        self.assertIn(["systemctl", "enable", "--now", "bstar-cluster.path", "bstar-cluster-watch.timer"], calls)
        with mock.patch.object(os, "geteuid", lambda: 1000), self.assertRaisesRegex(SystemExit, "sudo"):
            u.install()
        self.set(NODE="box")
        with mock.patch.object(os, "geteuid", lambda: 0), self.assertRaisesRegex(SystemExit, "castor or pollux"):
            u.install()


class Link(unittest.TestCase):
    def test_connected_reads_the_kernel(self):
        def line(state, local_port, remote, their_port=0x9A3E):
            hexip = "%08X" % int.from_bytes(socket.inet_aton(remote), "little")
            return f"   0: 0200770A:{local_port:04X} {hexip}:{their_port:04X} {state} 00000000:00000000 00:00000000 00000000 0 0 1\n"
        head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        tcp = pathlib.Path(tempfile.mkdtemp()) / "tcp"
        self.addCleanup(shutil.rmtree, tcp.parent)
        env = pathlib.Path(tcp.parent / ".env")
        env.write_text("CASTOR_LINK_IP=10.77.0.1\n")
        with mock.patch.object(u, "PROC_TCP", tcp), mock.patch.object(u, "REPO", tcp.parent), \
                mock.patch.object(u, "NODE", "pollux"):                                    # whichever box runs this
            for lines, want in [([line("0A", 50060, "0.0.0.0")], False),             # only listening
                                ([line("01", 50060, "10.77.0.9")], False),           # someone else
                                ([line("01", 50061, "10.77.0.1")], False),           # another port
                                ([line("0A", 50060, "0.0.0.0"), line("01", 50060, "10.77.0.1")], True)]:
                tcp.write_text(head + "".join(lines))
                self.assertEqual(u.connected(), want, lines)
            env.write_text("CASTOR_LINK_IP=10.77.0.1\nCLUSTER_ENGINE=strixfold\n")       # castor's half listens
            for lines, want in [([line("01", 50060, "10.77.0.1")], False),
                                ([line("01", 29620, "10.77.20.1")], False),
                                ([line("01", 41234, "10.77.20.1", 29620)], True),
                                ([line("02", 41234, "10.77.20.1", 29620)], False)]:  # still trying
                tcp.write_text(head + "".join(lines))
                self.assertEqual(u.connected(), want, lines)
            with mock.patch.object(u, "NODE", "castor"):
                for lines, want in [([line("01", 29620, "10.77.20.2")], True),
                                    ([line("08", 29620, "10.77.20.2")], False)]:         # pollux's half closed it
                    tcp.write_text(head + "".join(lines))
                    self.assertEqual(u.connected(), want, lines)


class Scripts(unittest.TestCase):
    """The shell scripts, against fakes on PATH in a scratch folder."""
    ROOT = pathlib.Path(__file__).resolve().parent.parent

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "bin").mkdir()

    def fake(self, name, body):
        f = self.dir / "bin" / name
        f.write_text("#!/bin/bash\n" + body)
        f.chmod(0o755)

    def script(self, *cmd, **env):
        return subprocess.run(["bash", *map(str, cmd)], capture_output=True, text=True, timeout=60,
                              env={"PATH": f"{self.dir}/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": str(self.dir), **env})

    def test_the_engine_setting_picks_the_script(self):
        repo = self.dir / "repo"
        shutil.copytree(self.ROOT / "cluster", repo / "cluster")
        (repo / "host").mkdir()
        shutil.copy(self.ROOT / "host" / "dotenv.sh", repo / "host")
        (repo / "cluster" / "strixfold.sh").write_text('echo "fold $1"\n')
        for script, rank in (("serve.sh", 0), ("rpc-worker.sh", 1)):
            (repo / ".env").write_text("NODE=castor\nCLUSTER_ENGINE=strixfold\n")
            self.assertEqual(self.script(repo / "cluster" / script, "deepseek").stdout, f"fold {rank}\n")
            (repo / ".env").write_text("NODE=castor\nMODELS_DIR=/none\nSTRIX_IMAGE=strix:x\n")   # not set: as before
            self.assertIn("missing /none/hyukudan", self.script(repo / "cluster" / script, "deepseek").stderr)

    def test_cables(self):
        if os.geteuid() != 0:
            self.fake("id", "echo 0\n")
        self.fake("networkctl", f'echo "$*" >> {self.dir}/ran\n')
        self.fake("modprobe", f'echo "modprobe $*" >> {self.dir}/ran\n')
        self.fake("ping", f'[ -e {self.dir}/up-"${{@: -1}}" ]\n')
        repo = self.dir / "repo"
        for d in ("cluster", "host"):
            (repo / d).mkdir(parents=True)
        shutil.copy(self.ROOT / "cluster" / "cables.sh", repo / "cluster")
        shutil.copy(self.ROOT / "host" / "dotenv.sh", repo / "host")
        cables = repo / "cluster" / "cables.sh"
        (repo / ".env").write_text("NODE=pollux\n")
        env = {"UNIT_DIR": str(self.dir), "CABLE_WAIT_S": "1"}
        self.assertIn("make cables", self.script(cables, "up", **env).stderr)
        self.assertEqual(self.script(cables, "install", **env).returncode, 0)
        one = (self.dir / "05-bstar-cable1.network").read_text()
        for want in ("Path=pci-0000:bf:00.6", "Address=10.77.21.2/30", "MTUBytes=65520"):
            self.assertIn(want, one)
        (self.dir / "up-10.77.20.1").touch()
        r = self.script(cables, "up", **env)
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "USB4 cable 1 doesn't answer: check the front ports"))
        (self.dir / "up-10.77.21.1").touch()
        self.assertEqual(self.script(cables, "up", **env).returncode, 0)
        self.assertEqual((self.dir / "ran").read_text().splitlines()[0], "reload")

    @unittest.skipUnless(sys.platform == "linux", "needs GNU tail --pid")
    def test_a_half_starts_again_and_gives_up(self):
        run = self.dir / "run"
        text = (self.ROOT / "cluster" / "strixfold" / "run.sh").read_text()
        self.assertIn("run=/w/run/cluster", text)
        (self.dir / "run.sh").write_text(text.replace("run=/w/run/cluster", f"run={run}"))
        (self.dir / "serve-rank1.sh").write_text(
            f'mkdir -p {run}; echo x >> {self.dir}/starts\n( echo \'{{"loaded_s": 1}}\'; sleep ${{LIVES:-0.2}} ) > {run}/rank1.log 2>&1 &\n'
            f'echo $! > {run}/rank1.pid\n')
        tcp = self.dir / "tcp"
        tcp.write_text("0: 02144D0A:A0B4 01144D0A:73B4 01 0\n")
        env = {"TOOLS": str(self.dir), "PAUSE_S": "0.1", "PROC_TCP": str(tcp)}
        r = self.script(self.dir / "run.sh", 1, MAX_STARTS="3", **env)
        self.assertEqual((r.returncode, len((self.dir / "starts").read_text().split())), (1, 3), r.stdout)
        self.assertIn("stopped 3 times within an hour", r.stdout)
        self.assertNotIn("the other half is gone", r.stdout)
        tcp.write_text("0: 02144D0A:A0B4 01144D0A:73B4 08 0\n")                # linked, then the other half goes
        r = self.script(self.dir / "run.sh", 1, MAX_STARTS="1", LIVES="50", **env)
        self.assertIn("the other half is gone", r.stdout)
        (self.dir / "serve-rank1.sh").write_text("exit 1\n")                 # it can't even start
        r = self.script(self.dir / "run.sh", 1, GIVE_UP_S="1", MAX_STARTS="99", **env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("the other half didn't come", r.stdout)


if __name__ == "__main__":
    unittest.main()
