"""Sign-in.

The hub and the Models page behind it (/models/, models/fetcher.py on 127.0.0.1:8090) ask for one
password per box. make password stores only its PBKDF2 hash, as HUB_PASSWORD_HASH in .env. A signed-in
browser holds a cookie signed with a key made from that hash, so a new password signs every browser
out. With no hash set, nobody gets in: the sign-in page says how to set one. Machines get in without
the password, each only where it needs to:
  the other box's hub, over the link      /api/local, and the Load, Unload, VPN, Cluster and Upgrades buttons it passes on
  this box's containers                   /mcp, the lab tools for the chat page (read-only)
  Open WebUI's VPN badge                  /api/vpn, with the key the hub keeps in gateway/state/hub-key;
                                          the code and terminal containers can reach the hub, so being
                                          a container is not enough to switch the VPN
"""
import getpass
import hashlib
import hmac
import ipaddress
import os
import pathlib
import re
import secrets
import socket
import struct
import threading
import time
import urllib.parse


PASSWORD_HASH = os.environ.get("HUB_PASSWORD_HASH", "")
COOKIE = "bstar_hub"
SESSION_S = 30 * 86400
SESSION_KEY = hmac.new(PASSWORD_HASH.encode(), b"binarystar hub session", hashlib.sha256).digest()
KEY_FILE = pathlib.Path("/vpn-state/hub-key")
PBKDF2_ROUNDS = 600_000
FAILS = {}                      # client address -> (wrong passwords in a row, when the last came)
CHECKING = threading.Lock()     # one password check at a time: each costs ~0.3 s of CPU


def hash_password(pw):
    salt = secrets.token_bytes(16)
    return f"pbkdf2_sha256:{PBKDF2_ROUNDS}:{salt.hex()}:{hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, PBKDF2_ROUNDS).hex()}"


def password_ok(pw):
    try:
        algo, rounds, salt, want = PASSWORD_HASH.split(":")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(rounds)).hex()
    except ValueError:
        return False
    return algo == "pbkdf2_sha256" and hmac.compare_digest(got, want)


def wait_before_try(ip):
    """Seconds this address must wait before its next try: none for the first five wrong passwords,
    then 15 s, doubling to at most 15 min."""
    n, last = FAILS.get(ip, (0, 0))
    return 0 if n < 5 else max(0, last + min(15 * 2 ** (n - 5), 900) - time.time())


def session_cookie():
    exp = str(int(time.time()) + SESSION_S)
    return exp + "." + hmac.new(SESSION_KEY, exp.encode(), hashlib.sha256).hexdigest()


def session_ok(value):
    exp, _, sig = (value or "").partition(".")
    return (bool(PASSWORD_HASH) and exp.isdigit() and int(exp) > time.time()
            and hmac.compare_digest(sig, hmac.new(SESSION_KEY, exp.encode(), hashlib.sha256).hexdigest()))


def hub_key():
    """The key Open WebUI's VPN badge sends with its switch (gateway/open-webui/vpn_status.py), made
    once and kept in gateway/state, which Open WebUI mounts read-only and no tool container mounts."""
    try:
        return KEY_FILE.read_text().strip()
    except OSError:
        pass
    key = secrets.token_hex(32)
    try:
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
        return key
    except FileExistsError:
        return KEY_FILE.read_text().strip()
    except OSError as e:
        print(f"no key for the VPN badge ({e}): only this page can switch the VPN", flush=True)
        return ""


BRIDGES = {"t": 0, "nets": []}


def bridges():
    """This box's Docker networks (docker0 and the compose networks, br-*), from the host's routes."""
    if time.time() - BRIDGES["t"] > 60:
        nets = []
        try:
            for line in open("/proc/net/route").read().splitlines()[1:]:
                f = line.split()
                if f[0] == "docker0" or f[0].startswith("br-"):
                    dest, mask = (socket.inet_ntoa(struct.pack("<I", int(x, 16))) for x in (f[1], f[7]))
                    nets.append(ipaddress.ip_network(f"{dest}/{mask}", strict=False))
        except (OSError, ValueError, IndexError):
            pass
        BRIDGES.update(t=time.time(), nets=nets)
    return BRIDGES["nets"]


def host_ok(host):
    """Turn away a name that isn't one of the box's own: a site that points its own name at this
    box's address (DNS rebinding) would otherwise read the page as if it were that site."""
    name = urllib.parse.urlsplit("//" + (host or "").strip().lower()).hostname or ""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return bool(name) and ("." not in name or name.endswith((".local", ".ts.net")))


def set_password():
    """make password: ask for the password twice and store its hash in this box's .env."""
    env = pathlib.Path(__file__).resolve().parent.parent / ".env"
    pw = getpass.getpass("New password for the hub and the Models page on this box: ")
    if len(pw) < 10:
        raise SystemExit("Use at least 10 characters.")
    if getpass.getpass("Again: ") != pw:
        raise SystemExit("The two didn't match; nothing changed.")
    line = "HUB_PASSWORD_HASH=" + hash_password(pw)
    text = env.read_text() if env.exists() else ""
    if re.search(r"(?m)^HUB_PASSWORD_HASH=.*$", text):
        text = re.sub(r"(?m)^HUB_PASSWORD_HASH=.*$", lambda m: line, text)
    else:
        text += ("" if text.endswith("\n") or not text else "\n") + line + "\n"
    env.write_text(text)
    print(f"Saved its hash in {env}. Restarting the hub signs every browser out.")
