"""How safe each upgrade looks: the size of the jump, the release notes' warnings beside the lab's own
use, the helper model's reading, and whether a new Python has wheels for every pinned package.
"""
import hashlib
import json
import re
import urllib.parse

from .base import ENGINES, FLOATING, HELPER, HELPER_MODEL, NOT_ON_BOX, ORDER, REPO, SOURCES, TERMS, WORDS, gh, http, jump, ver

def source(item):
    dep = item.get("dep", "")
    if item.get("source"):
        m = re.search(r"github\.com/([\w.-]+/[\w.-]+)", item["source"])
        if m:
            return m.group(1).removesuffix(".git")
    scope, name = ("@", dep[1:]) if dep.startswith("@") else ("", dep)      # npm's @scope/name: the @ is part of it
    base = scope + (name.split("@")[0].rsplit(":", 1)[0] if ":" in name.split("/")[-1] else name.split("@")[0])
    if base in SOURCES:
        return SOURCES[base]
    if base.startswith("ghcr.io/"):
        return "/".join(base.split("/")[1:3])
    if re.fullmatch(r"[\w.-]+/[\w.-]+", base) and not base.startswith(("docker.io", "quay.io")):
        return base
    if base.startswith("docker.io/"):
        return "/".join(base.split("/")[1:3])
    return None


def notes(repo, frm, to, revs, cache):
    """Release notes after frm up to to: (text, url). GitHub releases, else CHANGELOG.md, else the
    commits between two builds' revisions."""
    key = f"notes {repo} {frm} {to} {'..'.join(revs or [])}"
    if key in cache:
        return cache[key]
    text, url = "", ""
    a, b = ver(frm), ver(to)
    try:
        rel = gh(f"repos/{repo}/releases?per_page=60")
    except Exception:
        rel = []
    if rel and b:
        keep = [r for r in rel if (not r.get("prerelease") or ver(r["tag_name"]) == b)
                and (a < ver(r["tag_name"]) <= b if a else ver(r["tag_name"]) == b)]
        keep.sort(key=lambda r: ver(r["tag_name"]))
        text = "\n\n".join(f"## {r['tag_name']}\n{r.get('body') or ''}" for r in keep)
        url = next((r["html_url"] for r in keep if ver(r["tag_name"]) == b), "")
    if not text and b and not rel:
        for name in ("CHANGELOG.md", "CHANGES.md"):
            try:
                cl = http(f"https://raw.githubusercontent.com/{repo}/HEAD/{name}")
            except Exception:
                continue
            parts = re.split(r"(?m)^(?=##? \[?v?\d)", cl)
            keep = [p for p in parts if ver(p.split("\n", 1)[0]) and (a < ver(p.split("\n", 1)[0]) <= b if a else ver(p.split("\n", 1)[0]) == b)]
            text, url = "\n".join(keep), f"https://github.com/{repo}/blob/HEAD/{name}"
            break
    if not text and revs and all(revs) and revs[0] != revs[1]:
        try:
            cmp = gh(f"repos/{repo}/compare/{revs[0]}...{revs[1]}")
            text = "\n".join("- " + c["commit"]["message"].split("\n")[0] for c in cmp.get("commits", []))
            url = cmp.get("html_url", "")
        except Exception:
            pass
    cache[key] = [text[:40000], url]
    return cache[key]


def usage(dep):
    """The lines of this repo that use a dependency, for the helper model: what an upgrade could break."""
    name = dep.split("@")[0].split("/")[-1].split(":")[0]
    terms = [name] + TERMS.get(name, [])
    pat = re.compile("|".join(re.escape(t) for t in terms), re.I)
    out, flags, keys, size = [], set(), set(), 0
    paths = [REPO / "Makefile", REPO / ".env.example"] + [p for d in ("llm", "gateway", "ops", "hub", "models", "host")
                                                         for p in sorted((REPO / d).rglob("*")) if "state" not in p.parts]
    for p in paths:
        rel = p.relative_to(REPO).as_posix()
        if (not p.is_file() or p.name == ".env" or NOT_ON_BOX.match(rel) or "/state/" in rel or rel.startswith(("ops/textfile", "shelf/"))
                or p.suffix not in (".yaml", ".yml", ".py", ".sh", ".toml", ".json", "") or p.stat().st_size > 400_000):
            continue
        if p.suffix == "" and not (p.name.startswith(("Dockerfile", "Makefile")) or p.name == ".env.example"):
            continue
        try:
            lines = p.read_text().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        hits = [i for i, l in enumerate(lines) if pat.search(l)]
        if not hits:
            continue
        if rel.startswith("llm/config/"):      # model configs: which options they use, not every model
            text = "\n".join(lines)
            flags |= set(re.findall(r"(?<![\w-])(--?[a-zA-Z][\w-]*)", text))
            keys |= set(re.findall(r"(?m)^\s*([a-zA-Z_][\w-]*):", text))
            continue
        for i in hits[:6]:
            chunk = "\n".join(lines[max(0, i - 4): i + 5])
            if size + len(chunk) > 7000:
                break
            out.append(f"--- {rel}:{i + 1}\n{chunk}")
            size += len(chunk)
    if flags or keys:
        out.append(f"--- llm/config/*.yaml use these keys: {' '.join(sorted(keys))}\n"
                   f"and these command-line options: {' '.join(sorted(flags))}")
    return "\n".join(out)[:9000]


def used_names(use):
    """The names in those lines specific enough to find in release notes: options (--ctx-size),
    variables (HALOGEN_CTX), camelCase and snake_case keys (apiKeys, scrape_interval)."""
    names = set(re.findall(r"(?<![\w-])--[a-zA-Z][\w.-]{2,}", use))
    names |= set(re.findall(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]{2,}\b", use))
    names |= set(re.findall(r"\b[a-z]+[A-Z]\w*\b", use))
    names |= {n for n in re.findall(r"\b[a-z]+_[a-z_]{3,}\b", use) if len(n) >= 8}
    return names


def touches(line, names):
    """The names a line of release notes mentions."""
    return sorted(n for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", line))


def quotes(text):
    """The lines of release notes worth quoting: those with the words, and under a heading with them
    (Breaking Changes), its first few items."""
    lines, out = text.splitlines(), []
    for i, l in enumerate(lines):
        if not WORDS.search(l):
            continue
        out.append(l.strip())
        if l.lstrip().startswith("#"):
            out += [x.strip() for x in lines[i + 1:i + 8] if x.strip() and not x.lstrip().startswith("#")][:4]
    return list(dict.fromkeys(out))


def ask_helper(dep, frm, to, text, use, cache):
    key = "model " + hashlib.sha256(f"{dep} {frm} {to}\n{text}\n{use}".encode()).hexdigest()[:24]
    if key in cache:
        return cache[key]
    hits = quotes(text)[:30]
    prompt = (f"A home lab runs {dep}. It is about to upgrade from {frm or 'its current build'} to {to or 'the newest build'}.\n\n"
              f"How the lab uses it (lines from its config files):\n{use or '(no lines found)'}\n\n"
              f"Lines of the release notes that mention breaking, removed, renamed or deprecated things:\n"
              + ("\n".join(hits) or "(none)") + f"\n\nThe release notes:\n{text[:14000]}\n\n"
              "Does anything in these notes change or stop something the lab's lines use? Reply with JSON only: "
              '{"verdict": "safe" | "check" | "breaking", "affects_us": "one short sentence"}. '
              "breaking: a change that stops something shown in the lab's lines from working. check: a change "
              "near something the lab uses, worth a look before upgrading. safe: nothing in the notes touches "
              "what the lab uses. affects_us is a full sentence that names the option or feature, for example "
              "'The --foo option the lab passes is renamed to --bar.' or 'Nothing here touches what the lab uses.'")
    body = json.dumps({"model": HELPER_MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
                       "max_tokens": 200, "response_format": {"type": "json_object"}}).encode()
    try:
        r = json.loads(http(HELPER, data=body, headers={"Content-Type": "application/json"}, timeout=180))
        ans = json.loads(r["choices"][0]["message"]["content"])
        res = {"verdict": ans.get("verdict") if ans.get("verdict") in ORDER else "check",
               "affects": str(ans.get("affects_us") or "")[:240]}
    except Exception as e:
        return {"verdict": None, "affects": f"the helper model didn't answer ({str(e)[:80]})"}
    cache[key] = res
    return res


def fits(fn, pkg, v, py):
    """Whether a file in a package index is pkg v for CPython py (3, 15) on x86-64 Linux: a wheel
    {name}-{version}[-{build}]-{python}-{abi}-{platform}.whl, or a source archive (it may build)."""
    norm = lambda s: re.sub(r"[-_.]+", "_", s).lower()  # noqa: E731
    if fn.endswith(".tar.gz"):
        name, _, version = fn[:-7].rpartition("-")
        return norm(name) == norm(pkg) and version == v
    parts = fn[:-4].split("-")
    if len(parts) < 5 or norm(parts[0]) != norm(pkg) or parts[1] != v:
        return False
    pys, abi, plat = parts[-3].split("."), parts[-2], parts[-1]
    cp = f"cp{py[0]}{py[1]}"
    for p in pys:
        m = re.fullmatch(r"cp(\d)(\d+)", p)
        if p == cp or (p in ("py3", f"py{py[0]}") and abi == "none") or \
           (abi == "abi3" and m and (int(m.group(1)), int(m.group(2))) <= tuple(py)):
            return plat == "any" or ("linux" in plat and "x86_64" in plat)
    return False


def python_jump(item, worse, cache):
    """A new Python version under a Dockerfile: each package it pins with == must have a build for it
    in the index it installs from, or the image no longer builds (ComfyUI's PyTorch, say)."""
    py = ver(item.get("to"))[:2]
    if len(py) < 2:
        return worse("check", "a new Python version: every package installed on it must support it")
    tag, missing, checked = f"cp{py[0]}{py[1]}", [], 0
    for f in item.get("files", []):
        try:
            text = (REPO / f).read_text()
        except OSError:
            continue
        args = dict(re.findall(r"(?m)^ARG (\w+)=(\S+)", text))
        text = re.sub(r"\$\{(\w+)\}", lambda m: args.get(m.group(1), m.group(0)), text.replace("\\\n", " "))
        for cmd in re.findall(r"(?m)^RUN (.*)$", text):
            if "pip install" not in cmd:
                continue
            idx = re.search(r"--index-url[ =](\S+)", cmd)
            base = (idx.group(1) if idx else "https://pypi.org/simple").rstrip("/")
            for pkg, v in re.findall(r"(?<![\w.-])([A-Za-z][\w.-]*)==([\w.+!-]+)", cmd):
                checked += 1
                key = f"wheel {base} {pkg} {v} {tag}"
                if key not in cache:
                    try:
                        page = urllib.parse.unquote(http(f"{base}/{re.sub(r'[-_.]+', '-', pkg).lower()}/", timeout=60))
                    except Exception:
                        continue        # unknown: the reason below still says to check
                    cache[key] = any(fits(fn, pkg, v, py) for fn in set(re.findall(r"[\w.+!-]+\.(?:whl|tar\.gz)", page)))
                if not cache[key]:
                    missing.append(f"{pkg} {v}")
    if missing:
        worse("breaking", f"Python {py[0]}.{py[1]} has no build of {', '.join(missing[:4])}: the image would not build")
    else:
        worse("check", f"a new Python version ({item.get('frm')} → {item.get('to')}): "
              + (f"the {checked} pinned package(s) have builds for it, the rest resolve at build time" if checked
                 else "every package installed on it must support it"))


class Verdict:
    """The reasons for an item's verdict and the worst of them: safe, check or breaking."""
    def __init__(self):
        self.verdict, self.why, self.level = "safe", [], {}

    def worse(self, v, reason):
        """A reason that makes it at least v."""
        self.why.append(reason)
        self.level[reason] = ORDER[v]
        if ORDER[v] > ORDER[self.verdict]:
            self.verdict = v

    def note(self, reason):
        """A reason that changes nothing, shown with the rest."""
        self.why.append(reason)

    def reasons(self):
        """The worst reasons first: the hub's row shows the first one, the rest on hover."""
        return sorted(self.why, key=lambda w: -self.level.get(w, 0))


def jump_of(item):
    """How big a step the item is: restart (an image already on the box, not yet in use), rebuild, patch,
    minor, major or update."""
    if item["kind"] == "rebuild":
        return jump(item.get("frm"), item.get("to")) if item.get("pull") else "restart"
    return "rebuild" if item.get("digest") else jump(item.get("frm"), item.get("to"))


def judge(item, cache):
    """Fill in the item's jump, notes link, quoted lines, the helper's reading and the verdict."""
    v = Verdict()
    worse = v.worse
    j = item["jump"] = jump_of(item)
    if j == "major":
        worse("check", "a major version" + (" (before 1.0 a minor one counts)" if ver(item.get("to"))[:1] == (0,) else "") + ": it may change behaviour")
    repo = source(item)
    text, url = ("", "")
    revs = item.get("revs") or []
    if not all(revs):          # builds that name their commit in the version: 2026.12.12-01a122555
        revs = [(re.search(r"[-+.]g?([0-9a-f]{7,40})$", v or "") or [None, ""])[1] for v in (item.get("frm"), item.get("to"))]
    if j == "rebuild" and item["kind"] != "rebuild":
        repo = None            # a new digest of the same tag: no version to look up
    if j not in ("restart",) and repo:
        text, url = notes(repo, item.get("frm", ""), item.get("to", ""), revs, cache)
    item["notes_url"], item["repo"] = url, repo or ""
    quoted = quotes(text)
    hits = [l[:200] for l in quoted]          # shown cut short; the words are read from the whole lines
    item["hits"] = hits[:8]
    if j == "restart":
        pass
    elif not text:
        floating = item.get("tag") in FLOATING
        if j == "rebuild" and not floating:
            v.note(f"a new build of the same {item.get('tag') or 'version'} tag (usually system package fixes)")
        elif not floating:
            worse("check", "no release notes found" + (f" for {repo}" if repo else ""))
    if any(e in item.get("dep", "") for e in ENGINES):
        worse("check", "a model engine: benchmark it, and re-measure each model's memory and capabilities (AGENTS.md)")
    if item.get("dep", "").split("/")[-1] == "python" and j in ("minor", "major"):
        python_jump(item, worse, cache)
    if j != "restart" and (text or hits):
        use = usage(item.get("dep", ""))
        h = ask_helper(item.get("dep", ""), item.get("frm", ""), item.get("to", ""), text, use, cache)
        item["affects"] = h["affects"] if len(h["affects"]) > 12 else ""
        if h["verdict"] == "breaking":
            worse("breaking", "the helper model reads a breaking change for how the lab uses it")
        elif h["verdict"] == "check":
            worse("check", "the helper model suggests a look")
        # A word like "removed" in the notes counts only when it is about something the lab uses: a
        # line naming one of its options or keys, or the helper model's reading. Else it is noted.
        words = ", ".join(sorted({m.group(0).lower() for l in quoted for m in [WORDS.search(l)] if m}))
        near = sorted({n for l in hits for n in touches(l, used_names(use))})
        if not hits:
            pass
        elif h["verdict"] is None:
            if any(re.search(r"breaking", l, re.I) for l in hits):
                worse("breaking", "the notes list breaking changes, and the helper model couldn't read them")
            else:
                worse("check", f"the notes mention: {words}, and the helper model couldn't read them")
        elif near:
            worse("check", f"the notes mention {words} beside what the lab uses: {', '.join(near[:6])}")
        elif any(re.search(r"breaking", l, re.I) for l in hits) and h["verdict"] == "safe":
            worse("check", "the notes list breaking changes; the helper model reads none that touch the lab: a quick look")
        elif h["verdict"] == "safe":
            v.note(f"the notes mention {words}, about nothing the lab uses (the lab's lines and the helper model agree)")
    if item["kind"] == "deploy" and item.get("also"):
        worse("check", f"deploying also brings {len(item['also'])} other committed change(s) to these files")
    if item.get("tag") in FLOATING and j != "restart":
        worse("check", f"a floating {item['tag']} tag: whatever upstream changed since the last build")
    item["verdict"], item["why"] = v.verdict, v.reasons()
