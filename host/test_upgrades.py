"""Offline tests for host/upgrades/ (the package): versions and verdicts, Renovate's dashboard, the merged changes a box
lacks (against a real git repository made here), and the Upgrade and Deploy runs with their rollback.

    cd host && python3 -m unittest test_upgrades        (make test)

Nothing here touches a box: no URL is reached, docker, systemctl and make are fakes, and the repo, the box's
copy and the state folder are scratch folders. Only git and grep run for real, on those.
"""
import importlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MODULES = [importlib.import_module(f"upgrades.{f.stem}") for f in sorted((HERE / "upgrades").glob("*.py"))
           if f.stem not in ("__init__", "__main__")]


class _Package:
    """upgrades' names, wherever they live: reading finds one, setting sets it in every module that has
    it (each module keeps its own copy of the names it imports)."""
    def __getattr__(self, name):
        for m in MODULES:
            if name in vars(m):
                return vars(m)[name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        hit = [m for m in MODULES if name in vars(m)]
        if not hit:
            raise AttributeError(name)
        for m in hit:
            setattr(m, name, value)


u = _Package()


def _no_url(*a, **kw):
    raise urllib.error.URLError("not from a test")


urllib.request.urlopen = _no_url
_sh = u.sh


def _only_git(*cmd, **kw):
    """git and grep run (on scratch folders); anything else is a test's business to fake."""
    if cmd[0] not in ("git", "grep"):
        raise AssertionError(f"not from a test: {' '.join(cmd)}")
    return _sh(*cmd, **kw)


u.sh = _only_git


class patch:
    """Set names on upgrades for a test, and put them back."""
    def __init__(self, mod=u, **values):
        self.mod, self.values, self.old = mod, values, {}

    def __enter__(self):
        for k, v in self.values.items():
            self.old[k] = getattr(self.mod, k)
            setattr(self.mod, k, v)
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(self.mod, k, v)


class Versions(unittest.TestCase):
    def test_ver(self):
        self.assertEqual(u.ver("v0.23.3"), (0, 23, 3))
        self.assertEqual(u.ver("master-1236-d813f43"), (1236,))
        self.assertEqual(u.ver(""), ())
        self.assertEqual(u.ver(None), ())

    def test_jump(self):
        for a, b, want in (("1.2.3", "1.2.4", "patch"), ("1.2.3", "1.3.0", "minor"), ("1.9", "2.0", "major"),
                           ("0.23.1", "0.24.0", "major"), ("0.23.1", "0.23.2", "patch"), ("1.2", "1.2", "rebuild"),
                           ("", "1.2", "rebuild"), ("2026.12.1", "2026.12.5", "update"), ("b1236", "b1240", "update")):
            self.assertEqual(u.jump(a, b), want, (a, b))


class Wheels(unittest.TestCase):
    def test_fits(self):
        py = (3, 15)
        self.assertTrue(u.fits("numpy-2.4.0-cp315-cp315-manylinux_2_28_x86_64.whl", "numpy", "2.4.0", py))
        self.assertFalse(u.fits("numpy-2.4.0-cp314-cp314-manylinux_2_28_x86_64.whl", "numpy", "2.4.0", py))
        self.assertTrue(u.fits("cryptography-46.0.0-cp311-abi3-manylinux_2_34_x86_64.whl", "cryptography", "46.0.0", py))
        self.assertFalse(u.fits("cryptography-46.0.0-cp311-abi3-macosx_10_9_universal2.whl", "cryptography", "46.0.0", py))
        self.assertTrue(u.fits("Pillow_SIMD-9.0.0-py3-none-any.whl", "pillow-simd", "9.0.0", py))
        self.assertTrue(u.fits("torch-2.9.0.tar.gz", "torch", "2.9.0", py))
        self.assertFalse(u.fits("torch-2.8.0.tar.gz", "torch", "2.9.0", py))


class NotesReading(unittest.TestCase):
    NOTES = ("## v2.0.0\n### Breaking Changes\n- The --ctx-size option is renamed to --context\n- Faster loading\n"
             "## v1.9.0\n- Deprecated the legacy_mode key\n- Fix a crash\n")

    def test_quotes(self):
        q = u.quotes(self.NOTES)
        self.assertEqual(q[:3], ["### Breaking Changes", "- The --ctx-size option is renamed to --context", "- Faster loading"])
        self.assertIn("- Deprecated the legacy_mode key", q)
        self.assertEqual(len(q), len(set(q)))

    def test_names(self):
        use = "cmd: llama-server --ctx-size 8192 -ngl 99\nHALOGEN_CTX=1000\nscrape_interval: 15s\napiKeys: []\nfoo_bar: 1"
        names = u.used_names(use)
        self.assertTrue({"--ctx-size", "HALOGEN_CTX", "scrape_interval", "apiKeys"} <= names)
        self.assertNotIn("foo_bar", names)        # too short to find in release notes
        self.assertEqual(u.touches("- The --ctx-size option is renamed", names), ["--ctx-size"])
        self.assertEqual(u.touches("- The --ctx-size-max option", {"--ctx-size"}), [])

    def test_source(self):
        self.assertEqual(u.source({"dep": "grafana/grafana"}), "grafana/grafana")
        self.assertEqual(u.source({"dep": "ghcr.io/berriai/litellm:main-stable"}), "berriai/litellm")
        self.assertEqual(u.source({"dep": "prom/prometheus"}), "prometheus/prometheus")
        self.assertEqual(u.source({"dep": "x", "source": "https://github.com/owner/repo.git"}), "owner/repo")
        self.assertEqual(u.source({"dep": "@earendil-works/pi-coding-agent"}), "earendil-works/pi")     # npm's scoped names
        self.assertEqual(u.source({"dep": "@earendil-works/pi-coding-agent@1.10.0"}), "earendil-works/pi")
        self.assertIsNone(u.source({"dep": "@someone/unknown"}))
        self.assertEqual(u.source({"dep": "docker.io/library/python"}), "library/python")
        self.assertIsNone(u.source({"dep": "python"}))

    def test_why(self):
        out = "building\nError: no space left on device\nmake: *** [Makefile:12: up] Error 1\n"
        with patch(log=lambda m: None):
            self.assertEqual(u.why("make up", out, ""), "make up: Error: no space left on device")
            self.assertEqual(u.why("make up", "", ""), "make up: failed")


DASHBOARD = """This issue lists Renovate updates and detected dependencies.

## Pending Approval

 - [ ] <!-- approve-branch=renovate/litellm-1.x -->chore(deps): update dependency litellm to v1.80.0

## Awaiting Schedule

 - [x] <!-- unschedule-branch=renovate/grafana-grafana-12.x -->chore(deps): update grafana/grafana docker tag to v12.4.0
 - [ ] <!-- unschedule-branch=renovate/node-exporter -->chore(deps): update quay.io/prometheus/node-exporter docker tag to v1.11.0

## Open

 - [ ] <!-- rebase-branch=renovate/python-3.x -->[chore(deps): update python docker tag to v3.16](../pull/42)

## Detected Dependencies

<details><summary>gateway/compose.yaml (2)</summary>

 - `ghcr.io/berriai/litellm v1.79.0`
 - `grafana/grafana 12.3.0` → [Updates: `12.4.0`]

</details>
<details><summary>hub/compose.yaml (1)</summary>

 - `python 3.15-alpine@sha256:1234567890abcdef` → [Updates: `3.16-alpine`]

</details>
"""


class Dashboard(unittest.TestCase):
    def gh(self, path, body=None, method=None):
        self.calls.append((path, body, method))
        if path.startswith("repos/blueandhack/binarystar/issues?"):
            return [{"body": "something else", "number": 1, "html_url": "x"},
                    {"body": DASHBOARD, "number": 5, "html_url": "https://github.com/blueandhack/binarystar/issues/5"}]
        return {}

    def setUp(self):
        self.calls = []

    def items(self, token=""):
        with patch(gh=self.gh, token=lambda: token):
            return {i["dep"]: i for i in u.pending(u.dashboard())}

    def test_parse(self):
        with patch(gh=self.gh):
            items, deps, url, number = u.dashboard()
        self.assertEqual(number, 5)
        self.assertEqual(sorted(items), ["Awaiting Schedule", "Open", "Pending Approval"])
        self.assertEqual(items["Open"][0], ("renovate/python-3.x", "chore(deps): update python docker tag to v3.16", 42, False))
        self.assertEqual(deps["grafana/grafana"], [("gateway/compose.yaml", "12.3.0", ["12.4.0"])])
        self.assertEqual(deps["python"], [("hub/compose.yaml", "3.15-alpine@sha256:1234567890abcdef", ["3.16-alpine"])])

    def test_pending(self):
        got = self.items()
        lit, graf, py = got["litellm"], got["grafana/grafana"], got["python"]
        self.assertEqual((lit["frm"], lit["to"], lit["wait"], lit["files"]), ("v1.79.0", "1.80.0", "approval", ["gateway/compose.yaml"]))
        self.assertNotIn("action", lit)                  # no token: Approve can't tick it
        self.assertEqual(graf["wait"], "approved")       # ticked on the dashboard already
        self.assertEqual((py["stage"], py["url"], py["frm"], py["to"]),
                         ("pull request open: review and merge it", "https://github.com/blueandhack/binarystar/pull/42",
                          "3.15-alpine", "3.16-alpine"))
        self.assertEqual(got["quay.io/prometheus/node-exporter"]["files"], [])
        self.assertEqual(self.items("a token")["litellm"]["action"], "approve")

    def test_approve(self):
        item = self.items("a token")["litellm"]
        writes = []
        def gh(path, body=None, method=None):
            if method:
                writes.append((path, body, method))
                return {}
            return {"body": DASHBOARD}
        with patch(gh=gh, token=lambda: "a token", status=lambda **kw: None):
            failed, did = u.run_approve(item)
        self.assertEqual(failed, [])
        ticked = writes[0][1]["body"]
        self.assertIn(" - [x] <!-- approve-branch=renovate/litellm-1.x -->", ticked)
        self.assertEqual(ticked.replace("[x] <!-- approve", "[ ] <!-- approve"), DASHBOARD)    # that box alone
        self.assertEqual(writes[1][0], "repos/blueandhack/binarystar/actions/workflows/renovate.yml/dispatches")
        with patch(token=lambda: ""):
            self.assertIn("no GitHub token", u.run_approve(item)[0][0])


class Verdicts(unittest.TestCase):
    def judge(self, item, notes="", helper=None, use=""):
        helper = helper or {"verdict": "safe", "affects": "Nothing here touches what the lab uses."}
        with patch(notes=lambda *a: [notes, "https://example.com/notes" if notes else ""],
                   ask_helper=lambda *a: helper, usage=lambda dep: use):
            u.judge(item, {})
        return item

    def test_patch_is_safe(self):
        it = self.judge({"kind": "pending", "dep": "grafana/grafana", "frm": "12.3.0", "to": "12.3.1"}, "## 12.3.1\n- Fixes")
        self.assertEqual((it["jump"], it["verdict"], it["notes_url"]), ("patch", "safe", "https://example.com/notes"))

    def test_major(self):
        it = self.judge({"kind": "pending", "dep": "grafana/grafana", "frm": "12.3.0", "to": "13.0.0"}, "## 13.0.0\n- New")
        self.assertEqual((it["jump"], it["verdict"]), ("major", "check"))
        self.assertIn("a major version", it["why"][0])

    def test_words_beside_what_the_lab_uses(self):
        it = self.judge({"kind": "pending", "dep": "mostlygeek/llama-swap", "frm": "1.2.0", "to": "1.3.0"},
                        NotesReading.NOTES, use="--ctx-size 8192")
        self.assertEqual(it["verdict"], "check")
        self.assertTrue(any("beside what the lab uses: --ctx-size" in w for w in it["why"]))

    def test_words_about_nothing_the_lab_uses(self):
        it = self.judge({"kind": "pending", "dep": "mostlygeek/llama-swap", "frm": "1.2.0", "to": "1.3.0"},
                        "## 1.3.0\n- Removed the unused_feature_flag option\n", use="--threads 4")
        self.assertEqual(it["verdict"], "safe")
        self.assertTrue(any("about nothing the lab uses" in w for w in it["why"]))

    def test_words_past_the_cut(self):
        """A long line's word can sit past the 200 characters shown: still named."""
        it = self.judge({"kind": "pending", "dep": "mostlygeek/llama-swap", "frm": "1.2.0", "to": "1.3.0"},
                        "## 1.3.0\n- " + "x" * 240 + " no longer reads the old cache\n", use="--threads 4")
        self.assertTrue(any("the notes mention no longer, about nothing" in w for w in it["why"]), it["why"])

    def test_helper(self):
        it = self.judge({"kind": "pending", "dep": "ghcr.io/berriai/litellm", "frm": "1.79.0", "to": "1.80.0"}, "## 1.80.0\n- Changes",
                        {"verdict": "breaking", "affects": "The apiKeys key the lab sets is removed."})
        self.assertEqual((it["verdict"], it["affects"]), ("breaking", "The apiKeys key the lab sets is removed."))
        it = self.judge({"kind": "pending", "dep": "ghcr.io/berriai/litellm", "frm": "1.79.0", "to": "1.80.0"},
                        "## 1.80.0\n### Breaking Changes\n- something\n", {"verdict": None, "affects": "didn't answer"})
        self.assertEqual(it["verdict"], "breaking")      # couldn't be read: the listed breaking changes stand

    def test_engines_floating_and_rebuilds(self):
        it = self.judge({"kind": "pending", "dep": "ghcr.io/x/halogen-flash-server", "frm": "0.23.2", "to": "0.23.3"}, "## 0.23.3\n- x")
        self.assertEqual(it["verdict"], "check")
        self.assertTrue(any("model engine" in w for w in it["why"]))
        it = self.judge({"kind": "rebuild", "dep": "ghcr.io/x/litellm", "tag": "main-stable", "pull": True, "frm": "", "to": ""})
        self.assertEqual((it["jump"], it["verdict"]), ("rebuild", "check"))
        self.assertTrue(any("floating main-stable" in w for w in it["why"]))
        it = self.judge({"kind": "rebuild", "dep": "grafana/grafana", "tag": "12.3.0", "pull": False, "frm": "12.3.0", "to": "12.3.0"})
        self.assertEqual((it["jump"], it["verdict"], it["why"]), ("restart", "safe", []))
        it = self.judge({"kind": "pending", "dep": "grafana/grafana", "tag": "12.3.0", "digest": True, "frm": "abc1234", "to": ""})
        self.assertEqual((it["jump"], it["verdict"]), ("rebuild", "safe"))
        self.assertIn("a new build of the same 12.3.0 tag", it["why"][0])

    def test_no_notes(self):
        it = self.judge({"kind": "pending", "dep": "llama-swap", "frm": "1.2.0", "to": "1.2.1"}, "## anything")
        self.assertEqual((it["verdict"], it["why"], it["repo"]), ("check", ["no release notes found"], ""))

    def test_worst_reason_first(self):
        it = self.judge({"kind": "deploy", "dep": "grafana/grafana", "frm": "12.3.0", "to": "13.0.0", "also": ["x"]},
                        "## 13.0.0\n- New", {"verdict": "breaking", "affects": "Something the lab uses changes."})
        self.assertEqual(it["verdict"], "breaking")
        self.assertIn("breaking change", it["why"][0])


class Scratch(unittest.TestCase):
    """A repository on 'GitHub' (its own git folder, read as the mirror) and the box's plain copy of it."""
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.gh_repo, self.box, self.state = self.tmp / "github", self.tmp / "box", self.tmp / "state"
        for d in (self.gh_repo, self.box, self.state):
            d.mkdir()
        self.git("init", "-q", "-b", "main")
        self.p = patch(REPO=self.box, MIRROR=self.gh_repo / ".git", BACKUP=self.state / "backup", RUN=self.state / "run.json",
                       STATE=self.state, LIST=self.state / "list.json", CACHE=self.state / "notes.json")
        self.p.__enter__()

    def tearDown(self):
        self.p.__exit__()
        shutil.rmtree(self.tmp)

    def git(self, *args, author="someone"):
        env = {**os.environ, "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "a@example.com",
               "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": "a@example.com"}
        return subprocess.run(["git", *args], cwd=self.gh_repo, env=env, check=True, capture_output=True, text=True).stdout

    def commit(self, files, subject, author="someone"):
        for f, text in files.items():
            (self.gh_repo / f).parent.mkdir(parents=True, exist_ok=True)
            (self.gh_repo / f).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject, author=author)
        return self.git("rev-parse", "HEAD").strip()

    def copy_to_box(self, *files):
        for f in files:
            (self.box / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.gh_repo / f, self.box / f)


COMPOSE = "services:\n  grafana:\n    image: grafana/grafana:{}\n"


class Merged(Scratch):
    """deploys(): the Renovate changes merged on main that this box doesn't have yet."""
    def setUp(self):
        super().setUp()
        self.commit({"ops/compose.yaml": COMPOSE.format("12.3.0"), ".env.example": "LITELLM_VERSION=v1.79.0\nOTHER=1\n",
                     "README.md": "lab\n"}, "feat: the lab")
        self.copy_to_box("ops/compose.yaml", ".env.example")
        (self.box / ".env").write_text("LITELLM_VERSION=v1.79.0\nOTHER=1\nSECRET=x\n")
        self.graf = self.commit({"ops/compose.yaml": COMPOSE.format("12.4.0")},
                                "chore(deps): update grafana/grafana docker tag to v12.4.0 (#7)", "renovate[bot]")
        self.lit = self.commit({".env.example": "LITELLM_VERSION=v1.80.0\nOTHER=1\n", "README.md": "lab, newer\n"},
                               "chore(deps): update dependency litellm to v1.80.0 (#8)", "github-actions[bot]")
        self.commit({"README.md": "lab, newest\n"}, "docs: a word", "someone")

    def items(self):
        return {i["dep"]: i for i in u.deploys()}

    def test_found(self):
        got = self.items()
        self.assertEqual(sorted(got), ["grafana/grafana", "litellm"])
        g, lit = got["grafana/grafana"], got["litellm"]
        self.assertEqual((g["files"], g["frm"], g["to"], g["action"], g["url"]),
                         (["ops/compose.yaml"], "12.3.0", "12.4.0", "deploy", "https://github.com/blueandhack/binarystar/pull/7"))
        self.assertEqual((lit["files"], lit["env"], lit["frm"], lit["to"]),     # README.md isn't on a box
                         ([".env.example"], {"LITELLM_VERSION": ["v1.79.0", "v1.80.0"]}, "v1.79.0", "1.80.0"))

    def test_versions_from_a_line_without_the_name(self):
        """ARG SD_CPP_VERSION=... names no dependency, and the subject gives only part of the new version."""
        self.commit({"llm/Dockerfile": "FROM x\nARG SD_CPP_VERSION=master-1278-f5917dd\n"}, "feat: sd")
        self.copy_to_box("llm/Dockerfile")
        self.commit({"llm/Dockerfile": "FROM x\nARG SD_CPP_VERSION=master-1282-96eeca1\n"},
                    "chore(deps): update dependency leejet/stable-diffusion.cpp to v1282 (#9)", "github-actions[bot]")
        sd = self.items()["leejet/stable-diffusion.cpp"]
        self.assertEqual((sd["frm"], sd["to"]), ("master-1278-f5917dd", "master-1282-96eeca1"))
        self.assertEqual(u.jump(sd["frm"], sd["to"]), "update")       # was "rebuild", with no version before

    def test_already_here(self):
        self.copy_to_box("ops/compose.yaml", ".env.example")
        (self.box / ".env").write_text("LITELLM_VERSION=v1.80.0\nOTHER=1\n")
        self.assertEqual(self.items(), {})

    def test_edited_on_the_box(self):
        (self.box / "ops/compose.yaml").write_text(COMPOSE.format("12.3.0") + "    restart: always\n")
        (self.box / ".env").write_text("LITELLM_VERSION=v9-mine\nOTHER=1\n")
        got = self.items()
        self.assertEqual(got["grafana/grafana"]["action"], None)
        self.assertEqual(got["grafana/grafana"]["blocked"], ["ops/compose.yaml was edited on this box: copy it by hand"])
        self.assertEqual(got["litellm"]["blocked"], ["LITELLM_VERSION in .env is not a value the repo ever had: set it by hand"])

    def test_edited_but_has_the_change(self):
        (self.box / "ops/compose.yaml").write_text(COMPOSE.format("12.4.0") + "    restart: always\n")
        self.assertNotIn("grafana/grafana", self.items())

    def test_edited_with_a_later_change(self):
        """A file copied before it was committed: the updates its pins have moved on from aren't missing."""
        self.commit({"ops/compose.yaml": COMPOSE.format("12.5.0")},
                    "chore(deps): update grafana/grafana docker tag to v12.5.0 (#9)", "renovate[bot]")
        self.commit({"ops/compose.yaml": COMPOSE.format("12.6.0")}, "chore(deps): update grafana by hand")
        (self.box / "ops/compose.yaml").write_text(COMPOSE.format("12.6.0") + "    restart: always\n")
        self.assertNotIn("grafana/grafana", self.items())

    def test_edited_and_behind(self):
        """Edited on an older version: the updates since are still listed, and only those."""
        self.commit({"ops/compose.yaml": COMPOSE.format("12.5.0")},
                    "chore(deps): update grafana/grafana docker tag to v12.5.0 (#9)", "renovate[bot]")
        (self.box / "ops/compose.yaml").write_text(COMPOSE.format("12.4.0") + "    restart: always\n")
        self.assertEqual([(i["to"], i["action"]) for i in u.deploys() if i["dep"] == "grafana/grafana"], [("12.5.0", None)])

    def test_edited_to_an_unknown_pin(self):
        """A pin main never had: the latest update is listed (by hand), not every one before it, and not those
        of another image in the same file."""
        both = "a:\n  image: grafana/grafana:{}\n  restart: always\nb:\n  image: loki:{}\n"
        for g, l, name in (("1", "1", None), ("2", "1", "grafana to v2"), ("3", "1", "grafana to v3"), ("3", "2", "loki to v2")):
            self.commit({"gateway/compose.yaml": both.format(g, l)}, f"chore(deps): update {name} (#9)" if name else "feat: b",
                        "renovate[bot]" if name else "someone")
        self.commit({"gateway/compose.yaml": both.format("4", "3")}, "chore(deps): update grafana and loki, by hand")
        self.copy_to_box("ops/compose.yaml")
        (self.box / "gateway").mkdir()
        (self.box / "gateway/compose.yaml").write_text(both.format("9-mine", "3"))
        self.assertEqual([(i["dep"], i["to"], i["action"]) for i in u.deploys() if i["dep"] != "litellm"], [("grafana", "3", None)])

    def test_edited_after_an_update_was_undone(self):
        self.commit({"ops/compose.yaml": COMPOSE.format("12.3.0")}, "revert: grafana 12.4.0")
        (self.box / "ops/compose.yaml").write_text(COMPOSE.format("12.3.0") + "    restart: always\n")
        self.assertNotIn("grafana/grafana", self.items())

    def test_edited_and_the_line_is_elsewhere_too(self):
        """A removed line the file has twice (restart: always) isn't the change missing."""
        two = "a:\n    restart: always\n    image: x:1\nb:\n    restart: always\n"
        self.commit({"hub/compose.yaml": two}, "feat: hub")
        self.commit({"hub/compose.yaml": two.replace("    restart: always\n    image: x:1", "    image: x:2")},
                    "chore(deps): update x docker tag to v2 (#10)", "renovate[bot]")
        (self.box / "hub").mkdir()
        (self.box / "hub/compose.yaml").write_text((self.gh_repo / "hub/compose.yaml").read_text() + "# mine\n")
        self.assertNotIn("x", self.items())

    def deploy(self, item, make=lambda *a, **kw: (0, "", ""), settle=lambda *a: []):
        self.made = []
        def fake_make(*args, **kw):
            self.made.append(args)
            return make(*args, **kw)
        with patch(make=fake_make, log=lambda m: None, quiet=lambda: [], settle=settle), \
             patch(autoupdate=type("A", (), {"restartable": staticmethod(lambda: []),
                                             "probes": staticmethod(lambda c, t: {"hub": True})})):
            return u.run_deploy(item)

    def test_deploy(self):
        item = {**self.items()["litellm"], "make": ["gateway"]}
        failed, did = self.deploy(item)
        self.assertEqual((failed, did), ([], ["deployed; ran make gateway"]))
        self.assertEqual((self.box / ".env.example").read_text(), "LITELLM_VERSION=v1.80.0\nOTHER=1\n")
        self.assertEqual((self.box / ".env").read_text(), "LITELLM_VERSION=v1.80.0\nOTHER=1\nSECRET=x\n")
        self.assertEqual(self.made, [("gateway",)])
        self.assertEqual(json.loads((self.state / "run.json").read_text())["note"], "running make gateway")

    def test_deploy_rolls_back(self):
        item = {**self.items()["grafana/grafana"], "make": ["monitor"]}
        failed, did = self.deploy(item, make=lambda *a, **kw: (2, "", "grafana: bad config"))
        self.assertEqual(failed, ["make monitor: grafana: bad config"])
        self.assertEqual(did, ["rolled back to the old files"])
        self.assertEqual((self.box / "ops/compose.yaml").read_text(), COMPOSE.format("12.3.0"))
        self.assertEqual(self.made, [("monitor",), ("monitor",)])     # again, on the old files

    def test_deploy_rolls_back_what_broke(self):
        item = {**self.items()["grafana/grafana"], "make": ["monitor"]}
        after = [["grafana not back"], []]
        failed, did = self.deploy(item, settle=lambda *a: after.pop(0))
        self.assertEqual((failed, did), (["grafana not back"], ["rolled back to the old files"]))
        self.assertEqual((self.box / "ops/compose.yaml").read_text(), COMPOSE.format("12.3.0"))

    def test_blocked(self):
        self.assertEqual(self.deploy({"blocked": ["x was edited"]}), (["x was edited"], []))


class Rebuild(unittest.TestCase):
    """run_rebuild(): pull, restart what uses the image, and put the old image back if that broke something."""
    ITEM = {"ref": "grafana/grafana:12.3.0", "pull": True,
            "containers": [["grafana", "ops", "grafana"], ["hub", "hub", "hub"]]}

    def run_it(self, settle):
        self.cmds, ids = [], ["sha256:old", "sha256:new"]
        def sh(*cmd, **kw):
            self.cmds.append(cmd)
            return 0, "", ""
        def make(*args, **kw):
            self.cmds.append(("make",) + args)
            return 0, "", ""
        with patch(sh=sh, make=make, log=lambda m: None, quiet=lambda: [], settle=settle, status=lambda **kw: None,
                   image_id=lambda ref: ids.pop(0) if len(ids) > 1 else ids[0],
                   inspect=lambda names: {n: {"Image": "sha256:old"} for n in names}), \
             patch(autoupdate=type("A", (), {"restartable": staticmethod(lambda: []),
                                             "probes": staticmethod(lambda c, t: {"hub": True})})):
            return u.run_rebuild(dict(self.ITEM))

    def test_upgrade(self):
        self.assertEqual(self.run_it(lambda *a: []), ([], ["restarted grafana, hub"]))
        makes = [c for c in self.cmds if c[0] == "make"]
        self.assertEqual(makes, [("make", "recreate", "PROJECT=ops", "SERVICES=grafana"),
                                 ("make", "recreate", "PROJECT=hub", "SERVICES=hub")])     # the hub last

    def test_rolls_back(self):
        after = [["grafana not back"], []]
        failed, did = self.run_it(lambda *a: after.pop(0))
        self.assertEqual((failed, did), (["grafana not back"], ["rolled back to the old image"]))
        self.assertIn(("docker", "tag", "sha256:old", "grafana/grafana:12.3.0"), self.cmds)


class Targets(unittest.TestCase):
    def test_targets(self):
        with patch(here=lambda project: project != "ops"):
            t = dict(u.targets(["llm/config/castor.yaml", "gateway/compose.yaml", "hub/server.py", "models/fetcher/jobs.py",
                                "ops/compose.yaml", ".env.example"]))
        self.assertEqual(list(t), ["up", "gateway", "hub", "fetcher"])      # ops isn't run on this box
        with patch(here=lambda project: False):
            self.assertEqual(u.targets(["gateway/compose.yaml"]), [])


class Units(unittest.TestCase):
    def test_install_runs_the_package(self):
        units = importlib.import_module("upgrades.units")
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        calls = []
        fake = type("S", (), {"run": staticmethod(lambda cmd, **kw: calls.append(cmd))})
        real_euid = os.geteuid
        os.geteuid = lambda: 0
        try:
            with patch(UNIT_DIR=d, ASK=d / "state" / "upgrade", log=lambda m: None), patch(units, subprocess=fake):
                units.install()
        finally:
            os.geteuid = real_euid
        self.assertEqual(sorted(f.name for f in d.iterdir() if f.is_file()), sorted(units.UNITS))
        for cmd in ("run", "scan", "poll"):
            self.assertIn(f"ExecStart=/usr/bin/python3 {HERE / 'upgrades'} {cmd}\n", (d / units_file(cmd)).read_text())
        self.assertIn(f"PathChanged={d / 'state' / 'upgrade'}", (d / "bstar-upgrades.path").read_text())
        self.assertIn(["systemctl", "daemon-reload"], calls)

    def test_the_folder_runs_from_anywhere(self):
        """What the units run: python3 host/upgrades <command>, whatever the working directory."""
        r = subprocess.run([sys.executable, str(HERE / "upgrades"), "nonsense"], capture_output=True, text=True, cwd="/")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Binary Star upgrades: every upgrade waiting", r.stderr)
        self.assertIn("python3 host/upgrades install", r.stderr)


def units_file(cmd):
    return {"run": "bstar-upgrades.service", "scan": "bstar-upgrades-scan.service", "poll": "bstar-upgrades-poll.service"}[cmd]


if __name__ == "__main__":
    unittest.main()
