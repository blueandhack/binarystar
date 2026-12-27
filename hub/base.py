"""What every part of the hub uses: this box and the other, the ports each box serves, the snapshot the
collectors keep (SNAP), and small helpers: JSON files and URLs, whole-file writes, and passing a
button on to the other box's hub.
"""
import json
import os
import pathlib
import socket
import time
import urllib.error
import urllib.parse
import urllib.request


BOX = os.environ.get("BOX", "box")
PEER = os.environ.get("PEER", "")            # e.g. pollux=http://10.77.0.2:80
OTHER = (PEER.split("=", 1)[0] if "=" in PEER else "") or ("castor" if BOX == "pollux" else "pollux")   # the other box
PEER_URL = PEER.split("=", 1)[1].rstrip("/") if "=" in PEER else ""   # its hub, over the link; "" with no other box
PORT = int(os.environ.get("PORT", "80"))
NAS_HOST = os.environ.get("NAS_HOST", "")    # the NAS's address, from NAS_HOST in .env; empty: no NAS card status
GiB = 2**30
TEXTFILE = pathlib.Path("/textfile")       # ops/textfile: what host/updates.py found (updates, vulnerabilities)
PEER_IP = urllib.parse.urlsplit(PEER_URL).hostname or ""   # its link address

# What each box runs: (port, path for the link). Status is a plain TCP check of the port.
PORTS = {"castor": [8080, 8081, 8090], "pollux": [3000, 3001, 4000, 8080, 8090, 9090]}


def tcp(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def get_json(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def read_json(path, default=None):
    """A JSON file another part of the lab writes (/vpn-state), or default when it is missing or half-written."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_atomic(path, text, mode=0o644, tmp=None):
    """Write a file the host's path units watch, whole or not at all: they never see half of it."""
    tmp = tmp or path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        os.fchmod(f.fileno(), mode)
        f.write(text)
    os.replace(tmp, path)


def to_peer(path, body):
    """A button for what the other box has, passed on to its hub over the link: (code, its answer). Its
    row on this page is read again at once, not at the next poll."""
    req = urllib.request.Request(PEER_URL + path, method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            out = r.status, json.load(r)
    except urllib.error.HTTPError as e:
        with e:                     # its answer is an open response too: closed once read
            try:
                out = e.code, json.load(e)
            except ValueError:
                out = e.code, {"error": f"{OTHER} said {e.code} {e.reason}"}
    try:
        SNAP["peer"], SNAP["peer_t"] = get_json(PEER_URL + "/api/local", 6), time.time()
    except Exception:
        pass
    return out


# Gathered in the background every 3s, so a page request never waits on a slow box, port
# check or fetcher: it gets the latest snapshot at once.
SNAP = {"local": None, "nas": False, "peer": None, "peer_t": 0.0, "peer_err": "no answer yet", "chat_https": None,
        "prom": None, "cost": None}


def refresh():
    """Read this box again now, after a button changed something, so the page's next status shows it."""
    from .box import local          # box reads every part of the hub: imported here, not at the top
    SNAP["local"] = local()
    return SNAP["local"]
