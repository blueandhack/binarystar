#!/usr/bin/env python3
"""The welcome you see when you log in to a box: its mark, its job, what it is serving and
where its pages are.

setup.sh installs it as /etc/update-motd.d/05-binarystar, so Ubuntu runs it at every ssh login.
Run it by hand any time: ./host/motd.py  (or ./host/motd.py pollux to see another box's).
Each call to the box's own services waits at most a second, so a busy box never holds up a login.
"""
import json
import os
import re
import socket
import sys
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ART = os.path.join(REPO, "assets", "logo", "terminal")
ROLES = {"pollux": (215, "chat · embeddings · gateway"), "castor": (117, "coding and agent models")}


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=1) as r:
            return r.read()
    except OSError:
        return None


def models():
    if get("http://localhost:8081/health") is not None:
        return "\033[1mcluster mode\033[0m \033[2mone model across both boxes, on :8081\033[0m"
    raw = get("http://localhost:8080/running")
    if raw is None:
        return "\033[2mnot answering\033[0m"
    try:
        run = json.loads(raw).get("running", [])
    except ValueError:
        return "\033[2mnot answering\033[0m"
    if not run:
        return "\033[2mnone loaded; the first request loads one\033[0m"
    return ", ".join(m["model"] + ("" if m.get("state") == "ready" else f" ({m.get('state')})") for m in run)


def main():
    box = sys.argv[1] if len(sys.argv) > 1 else socket.gethostname().split(".")[0]
    colour, role = ROLES.get(box, (255, "Binary Star"))
    path = os.path.join(ART, f"{box}.ans")
    with open(path if os.path.exists(path) else os.path.join(ART, "eclipse.ans"), encoding="utf-8") as f:
        art = f.read().splitlines()
    width = len(re.sub(r"\033\[[0-9;]*m", "", art[0]))

    c, d, b, o = f"\033[38;5;{colour}m", "\033[2m", "\033[1m", "\033[0m"
    text = ["", f"{b}{c}{box}{o}", f"{d}{role}{o}", "",
            f"{d}models{o}   {models()}",
            f"{d}hub{o}      http://{box}/",
            f"{d}library{o}  http://{box}/models/"]
    if box == "pollux":
        text.append(f"{d}grafana{o}  http://{box}:3001/")
    text += ["", f"{d}Binary Star · make help · ./host/status.py{o}"]

    top = max(0, (len(text) - len(art)) // 2)          # centre the shorter column on the taller one
    art = [" " * width] * top + art
    out = [""]
    for i in range(max(len(art), len(text))):
        a = art[i] if i < len(art) else " " * width
        t = text[i] if i < len(text) else ""
        out.append(f"  {a}   {t}".rstrip())
    sys.stdout.buffer.write(("\n".join(out) + "\n\n").encode("utf-8"))


if __name__ == "__main__":
    main()
