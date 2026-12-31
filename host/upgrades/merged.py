"""What there is, 3: Renovate changes merged on GitHub that this box doesn't have, told apart from local
edits by the read-only mirror of the repo's history.
"""
import re

from .base import BOX, GITHUB, MIRROR, NOT_ON_BOX, RENOVATE, REPO, STATE, git, sh

def mirror():
    if not (MIRROR / "HEAD").exists():
        STATE.mkdir(parents=True, exist_ok=True)
        rc, _, err = sh("git", "clone", "-q", "--bare", f"https://github.com/{GITHUB}.git", str(MIRROR), timeout=300)
        if rc != 0:
            raise RuntimeError("git clone: " + err.strip()[-160:])
    rc, _, err = git("fetch", "-q", "origin", "+refs/heads/main:refs/heads/main", timeout=300)
    if rc != 0:
        raise RuntimeError("git fetch: " + err.strip()[-160:])


def blob(path):
    p = REPO / path
    if not p.is_file():
        return None
    rc, out, _ = sh("git", "hash-object", str(p))
    return out.strip() if rc == 0 else None


def history(path):
    """[(commit, blob or None)] of a file on main, newest first."""
    rc, out, _ = git("log", "--format=%H", "main", "--", path)
    hist = []
    for h in out.split():
        rc, b, _ = git("rev-parse", "-q", "--verify", f"{h}:{path}")
        hist.append((h, b.strip() if rc == 0 else None))
    return hist


def is_update(author, subject):
    """Whether a commit on main is one of Renovate's, merged: what deploys() lists."""
    return author in RENOVATE and subject.startswith("chore(deps)")


def hunks(commit, path):
    """What a commit changed in a file, place by place: [(lines added, lines removed)]. A line it only moved,
    or that the file still has elsewhere, isn't a removed one. None if git can't say."""
    rc, diff, _ = git("show", "--format=", "-U0", commit, "--", path)
    if rc != 0:
        return None
    after = set(git("show", f"{commit}:{path}")[1].splitlines())
    out = []
    for part in re.split(r"^@@ .*$", diff, flags=re.M)[1:]:
        lines = part.splitlines()
        out.append(({l[1:] for l in lines if l.startswith("+")}, {l[1:] for l in lines if l.startswith("-")} - after))
    return out


def has_change(hist, pos, path):
    """Whether a file edited on the box already has the change of commit hist[pos] (history(), newest first):
    every line it added is there, and no line it removed is. A line that a later commit replaced or put back
    doesn't count if the box has that place as the later commit left it (a file with today's pin has every pin
    before it), or if the later commit is an update too: then that one is listed, not each one before it."""
    try:
        mine = set((REPO / path).read_text().splitlines())
    except (OSError, UnicodeDecodeError):
        return False
    changed, updates_, here = {}, {}, {}

    def places(i):
        if i not in changed:
            changed[i] = hunks(hist[i][0], path)
        return changed[i] or []

    def update(i):
        if i not in updates_:
            updates_[i] = is_update(*git("log", "-1", "--format=%an%x1f%s", hist[i][0])[1].strip().split("\x1f"))
        return updates_[i]

    def later(line, i, side):
        """Whether a commit after i that removed (side 1) or added (side 0) this line answers for it."""
        return any(line in place[side] and (update(j) or has(j, k))
                   for j in range(i - 1, -1, -1) for k, place in enumerate(places(j)))

    def has(i, k):
        if (i, k) not in here:
            plus, minus = places(i)[k]
            here[i, k] = all(later(l, i, 1) for l in plus - mine) and all(later(l, i, 0) for l in minus & mine)
        return here[i, k]

    n = len(places(pos))
    return changed[pos] is not None and all(has(pos, k) for k in range(n))


def env_values(text):
    return dict(l.split("=", 1) for l in text.splitlines() if "=" in l and not l.lstrip().startswith("#"))


def pins(commit):
    """The .env.example pins a commit moved: {key: (old, new)}."""
    rc, a, _ = git("show", f"{commit}^:.env.example")
    rc2, b, _ = git("show", f"{commit}:.env.example")
    if rc or rc2:
        return {}
    old, new = env_values(a), env_values(b)
    return {k: (old.get(k, ""), v) for k, v in new.items() if old.get(k) != v}


def pin_history(key):
    rc, out, _ = git("log", "-p", "--format=", "main", "--", ".env.example")
    return set(re.findall(rf"^[-+ ]{re.escape(key)}=(.*)$", out, re.M))


def pin_order(key):
    """When main last set each value of a .env.example pin: {value: n}, higher is later."""
    rc, out, _ = git("log", "-p", "--reverse", "--format=", "main", "--", ".env.example")
    return {v: n for n, v in enumerate(re.findall(rf"^\+{re.escape(key)}=(.*)$", out, re.M))}


def deploys():
    """Renovate changes merged on main in the last 60 days that this box doesn't have."""
    rc, out, _ = git("log", "main", "--since=60.days", "--format=%H%x1f%an%x1f%s%x1f%ct")
    env = env_values((REPO / ".env").read_text()) if (REPO / ".env").exists() else {}
    head = git("rev-parse", "main")[1].strip()
    items = []
    for line in out.splitlines():
        c, author, subject, when = line.split("\x1f")
        if not is_update(author, subject):
            continue
        rc, names, _ = git("diff-tree", "--no-commit-id", "--name-only", "-r", c)
        missing, edited, also = files_without(c, [f for f in names.split() if not NOT_ON_BOX.match(f)])
        env_todo, env_bad = env_without(c, env)
        if missing or edited or env_todo or env_bad:
            items.append(deploy_item(c, head, subject, int(when), missing, edited, also, env_todo, env_bad))
    return items


def files_without(c, files):
    """Of these files, which commit c changed: those this box lacks the change in (written as on main, they
    also bring the commits since: also), and those edited on the box, not a committed version."""
    missing, edited, also = [], [], {}
    for f in files:
        hist, mine = history(f), blob(f)
        pos = next((i for i, (h, _) in enumerate(hist) if h == c), None)
        if pos is None:
            continue
        at = next((i for i, (_, b) in enumerate(hist) if b == mine), None)
        if at is not None and at <= pos:
            continue                                  # this change, or a later one, is here
        if at is None:
            if not has_change(hist, pos, f):
                edited.append(f)                      # not a committed version: edited on the box
        else:
            missing.append(f)
            for h, _ in hist[:at]:
                if h != c:
                    also[h] = git("log", "-1", "--format=%s", h)[1].strip()
    return missing, edited, sorted(set(also.values()))


def env_without(c, env):
    """The pins commit c moved in .env.example that this box's .env doesn't have yet: {key: [its value, main's]},
    and the keys whose value in .env the repo never had (set by hand, so left to the person)."""
    todo, bad = {}, []
    for k, (old, new) in pins(c).items():
        want = env_values(git("show", "main:.env.example")[1]).get(k, new)
        order = pin_order(k)
        if k not in env or env[k] == want or order.get(env[k], -1) >= order.get(new, len(order)):
            continue                                  # this change, or a later one, is in .env
        if env[k] in pin_history(k):
            todo[k] = [env[k], want]
        else:
            bad.append(k)
    return todo, bad


def deploy_item(c, head, subject, when, missing, edited, also, env_todo, env_bad):
    """The Deploy row for commit c."""
    m = re.search(r"update (?:dependency )?(\S+?)(?::\S+)? (?:docker tag |docker digest )?to v?(\S+?)(?:,| \(|$)", subject)
    pr = re.search(r"\(#(\d+)\)$", subject)
    dep = m.group(1) if m else subject
    blocked = [f"{f} was edited on this box: copy it by hand" for f in edited] + \
              [f"{k} in .env is not a value the repo ever had: set it by hand" for k in env_bad]
    it = {"id": "deploy:" + c[:12], "kind": "deploy", "commit": c, "head": head, "box": BOX,
          "dep": dep, "name": dep.split("/")[-1], "frm": version_before(c, subject, dep.split("/")[-1]),
          "to": version_after(c, m.group(2) if m else ""), "title": subject, "when": when,
          "files": missing, "edited": edited, "env_bad": env_bad, "env": env_todo, "also": also, "blocked": blocked,
          "stage": "merged on GitHub, not deployed here",
          "url": f"https://github.com/{GITHUB}/pull/{pr.group(1)}" if pr else f"https://github.com/{GITHUB}/commit/{c}",
          "action": None if blocked else "deploy"}
    if "docker digest" in subject:   # a new build of the same tag
        it["digest"], it["tag"] = True, (re.search(r":(\S+) docker digest", subject) or [None, ""])[1]
    return it


def version_before(c, subject, name):
    """The version commit c moves from: its .env.example pin's old value, the old digest of a new build of
    the same tag, or the version on the line it removed from a compose file or Dockerfile."""
    frm = ""
    for k, (old, new) in pins(c).items():
        old = old.split("@")[0]
        frm = frm or (old.rsplit(":", 1)[-1] if ":" in old else old)
    if "docker digest" in subject:
        old = re.search(r"^-.*@sha256:([0-9a-f]{7})", git("show", "--format=", c)[1], re.M)
        frm = old.group(1) if old else ""
    if not frm:
        for line in git("show", "--format=", c)[1].splitlines():
            if line.startswith("-") and not line.startswith("---") and name in line:
                v = re.search(rf"{re.escape(name)}[:=@ ]v?([\w.-]+)", line)
                if v:
                    return v.group(1)
    return frm or one_change(c)[0]


def version_after(c, to):
    """The version commit c moves to: the subject's, or in full from the line it added when the subject
    gives only part of it (v1282 for ARG SD_CPP_VERSION=master-1282-96eeca1)."""
    new = one_change(c)[1]
    return new if to and new and to in new and to != new else to


def one_change(c):
    """When commit c changes a single line, the value it set there before and after (ARG X=1, RUN v=2):
    for pins whose line doesn't name the dependency. ("", "") otherwise."""
    lines = [l for l in git("show", "--format=", c)[1].splitlines() if l[:1] in "-+" and l[:3] not in ("---", "+++")]
    if len(lines) != 2 or lines[0][0] != "-" or lines[1][0] != "+":
        return "", ""
    vals = [re.search(r"=v?([\w.-]*\d[\w.-]*)", l) for l in lines]
    return (vals[0][1], vals[1][1]) if all(vals) else ("", "")
