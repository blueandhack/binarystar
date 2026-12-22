"""What there is, 2: Renovate's version updates, read from its Dependency Dashboard issue: waiting for
approval, for their schedule, or open as a pull request.
"""
import re

from .base import GITHUB, gh, token, ver

def dashboard():
    """The Dependency Dashboard issue: {section: [(branch, title, pr, ticked)]}, {dep: [(file, current,
    [the versions Renovate offers for it])]}, its link and its number."""
    # Known by its sections: the header is this repo's own text, and once every update has a pull
    # request no approve- or unschedule-branch box is left.
    issue = next((i for i in gh(f"repos/{GITHUB}/issues?state=open&creator=github-actions%5Bbot%5D&per_page=20")
                  if any(k in (i.get("body") or "") for k in ("Dependency Dashboard", "## Detected Dependencies",
                                                               "approve-branch", "unschedule-branch"))), None)
    if not issue:
        return {}, {}, "", 0
    body, section, items, deps, file = issue["body"], "", {}, {}, ""
    for line in body.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        m = re.match(r"^ - \[([ x])\] <!-- [a-z-]+-branch=(\S+) -->(.*)$", line)
        if m:
            title, pr = m.group(3), None
            p = re.match(r"^\[(.*?)\]\(\.\./pull/(\d+)\)(.*)$", title)   # a group lists its images after the link
            if p:
                title, pr = p.group(1) + p.group(3), int(p.group(2))
            items.setdefault(section, []).append((m.group(2), title, pr, m.group(1) == "x"))
            continue
        f = re.match(r"^<details><summary>(\S+) \(\d+\)</summary>", line)
        if f:
            file = f.group(1)
            continue
        d = re.match(r"^ - `(\S+) ([^`]+)`(?: → \[Updates: (.*)\])?", line)
        if d and section == "Detected Dependencies":
            deps.setdefault(d.group(1), []).append((file, d.group(2), re.findall(r"`([^`]+)`", d.group(3) or "")))
    return items, deps, issue["html_url"], issue["number"]


STAGES = {"Pending Approval": ("approval", "waits for your approval on the dashboard"),
          "Awaiting Schedule": ("schedule", "due Monday; tick it on the dashboard to get it now"),
          "Pending Status Checks": ("checks", "Renovate is still checking it"),
          "Open": ("pr", "pull request open: review and merge it")}


def pending(dash):
    items, deps, url, number = dash
    out = []
    for section, rows in items.items():
        if section not in STAGES:
            continue
        wait, stage = STAGES[section]
        for branch, title, pr, ticked in rows:
            m = re.search(r"update (?:dependency )?(\S+?)(?::\S+)? (?:docker tag |docker digest )?to v?(\S+)", title)
            names = re.findall(r"`([^`]+)`", title)
            dep, to = (m.group(1), m.group(2)) if m else ((names or [""])[0], "")
            have = deps.get(dep) or next((v for k, v in deps.items() if k.endswith("/" + dep) or dep.endswith("/" + k)), [])
            # One name can be pinned at several versions (python 3.15-alpine in compose files, 3.12-slim
            # for ComfyUI): keep the places this update moves, those Renovate offers the new version.
            # A new build of the same tag (Updates: `3.15-alpine` for 3.15-alpine@sha256:...) moves nothing.
            moves = [h for h in have if to and any(u != h[1].split("@")[0] and ver(u) == ver(to) for u in h[2])]
            if moves and "digest" not in title:
                have = moves
                to = next(u for u in moves[0][2] if u != moves[0][1].split("@")[0] and ver(u) == ver(to))
            files = sorted({f for f, *_ in have} | {f for n in names for f, *_ in deps.get(n, [])})
            frm = next((cur for _, cur, _ in have), "")
            frm = frm.split("@")[0] if "digest" not in title else (re.search(r"sha256:([0-9a-f]{7})", frm) or [None, ""])[1]
            tag = re.search(r"\S+:(\S+) docker digest", title)
            out.append({"id": "pending:" + branch, "kind": "pending", "dep": dep, "name": dep.split("/")[-1],
                        "tag": tag.group(1) if tag else "",
                        "frm": frm, "to": to, "stage": stage, "wait": wait, "files": files, "title": title,
                        "url": f"https://github.com/{GITHUB}/pull/{pr}" if pr else url, "pr": pr,
                        "group": names if len(names) > 1 else [], "digest": "digest" in title or "pin dependencies" in title,
                        "issue": number})
            if wait in ("approval", "schedule"):
                if ticked:      # approved: Renovate opens the pull request at its next run
                    out[-1].update(wait="approved", stage="approved: Renovate is opening its pull request")
                elif token():
                    out[-1]["action"] = "approve"   # the hub's button ticks it and runs Renovate now
            if len(names) > 1 and not m:
                out[-1].update(name="new builds of " + ", ".join(n.split("/")[-1] for n in names), frm="", to="")
    return out
