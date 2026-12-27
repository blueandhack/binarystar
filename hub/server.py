"""The HTTP server: who is asking, sign-in, the pages, the status feeds, the buttons, /mcp, and the
Models page behind /models/.
"""
import gzip
import hmac
import http.client
import http.server
import ipaddress
import json
import math
import os
import pathlib
import socketserver
import sys
import time
import traceback
import urllib.parse

from .base import BOX, PEER_IP
from .signin import (CHECKING, COOKIE, FAILS, PASSWORD_HASH, SESSION_S, bridges, host_ok, password_ok,
    session_cookie, session_ok, wait_before_try)
from .live import live_metrics
from .cost import cost_metrics
from .models import control
from .vpn import TOOL_NETS, px_api, vpn_switch
from .assistant import assistant_change
from .cluster import cluster_switch
from .upgrades import upgrade
from .box import live_status, local_now, status
from .mcp import mcp
from .pages import LOGIN, PAGE, VIEWS, VIEW_PATHS, esc_html


FETCHER = ("127.0.0.1", int(os.environ.get("FETCHER_PORT", "8090")))
HUB_KEY = ""

# The page's buttons: what each POST does, with its JSON and whether the other box's hub passed it on
# (it then acts here, not passing it back).
BUTTONS = {
    "/api/model": lambda req, passed_on: control(req.get("action"), req.get("model")),
    "/api/vpn": lambda req, passed_on: vpn_switch(req.get("want")),
    "/api/upgrade": lambda req, passed_on: upgrade(req.get("box"), req.get("id")),
    "/api/cluster": lambda req, passed_on: cluster_switch(req.get("want"), passed_on),
    "/api/private-exit": lambda req, passed_on: px_api(req.get("action"), req.get("site"), passed_on),
    "/api/assistant": lambda req, passed_on: assistant_change(req.get("want"), req.get("user"), passed_on),
}


class Handler(http.server.BaseHTTPRequestHandler):
    # Keep connections open between requests: over a busy Wi-Fi each new connection costs a
    # full round trip (300 ms+). Every reply sets Content-Length, which HTTP/1.1 needs.
    protocol_version = "HTTP/1.1"
    timeout = 60          # close idle connections so they don't hold threads forever

    def log_message(self, *a):
        pass

    def log_failure(self, code, why):
        """A 5xx on stderr (docker logs), which log_message leaves quiet: what was asked, without its query
        (it may be private), and why; for a 500, the traceback too. repr keeps a request to one line."""
        text = f"{self.command} {self.path.split('?')[0]!r} {code}: {why[:500]!r}\n"
        if code == 500 and sys.exc_info()[0]:
            text += traceback.format_exc()
        sys.stderr.write(text)
        sys.stderr.flush()

    def send(self, code, body, ctype):
        data = body.encode() if isinstance(body, str) else body
        if code >= 500:
            self.log_failure(code, data.decode(errors="replace") if ctype == "application/json" else "")
        big = len(data) > 1024        # /api/status is ~10 KB every 5 s; gzipped it is a quarter of that
        gz = big and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            data = gzip.compress(data, 6)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if big:
            self.send_header("Vary", "Accept-Encoding")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(data)

    def send_page(self, view="status"):
        """The page with the latest status already in it, gzipped. The first paint then has the
        final layout: drawn empty and filled by a later fetch, the page grew by ~900 px and jumped.
        view (VIEWS) is marked in it, its tab and its title, so the first paint is that view alone."""
        snap = json.dumps(status()).replace("<", "\\u003c")    # no "</script>" inside the script
        self.send(200, PAGE.replace("/*STATUS*/null", snap, 1).replace('<html lang="en">', f'<html lang="en" data-page="{view}">', 1)
                  .replace(f'data-nav="{view}"', f'data-nav="{view}" aria-current="page"', 1)
                  .replace("<title>Binary Star</title>", f"<title>{VIEWS[view] + ' · ' if view != 'status' else ''}Binary Star</title>", 1),
                  "text/html; charset=utf-8")

    # ---- Who is asking ------------------------------------------------------------------------
    def source(self):
        """self (this box), peer (the other box's hub, over the link), container (one of this box's
        Docker networks) or person (a browser on the home network or Tailscale)."""
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
        except ValueError:
            return "person"
        if ip.is_loopback:
            # tailscale serve passes requests on from 127.0.0.1 with these headers: that is a person
            if self.headers.get("X-Forwarded-For") or self.headers.get("Tailscale-User-Login"):
                return "person"
            return "self"
        if PEER_IP and str(ip) == PEER_IP:
            return "peer"
        if ip.version == 4 and any(ip in n for n in bridges()):
            return "container"
        return "person"

    def signed_in(self):
        if not host_ok(self.headers.get("Host")):
            return False
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and session_ok(v):
                return True
        return False

    def redirect(self, where, cookie=None, code=303):
        self.send_response(code)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        if cookie is not None:
            self.send_header("Set-Cookie", f"{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Lax; "
                             f"Max-Age={SESSION_S if cookie else 0}")
        self.end_headers()

    def refuse(self, path):
        """Not signed in: pages go to the sign-in page and come back after; calls get a 401."""
        if "/api/" in path or self.command == "POST":
            return self.send(401, json.dumps({"error": "sign in again", "signin": "/login"}), "application/json")
        nxt = self.path if self.path.startswith("/") and not self.path.startswith("//") else "/"
        self.redirect("/login?" + urllib.parse.urlencode({"next": nxt}), code=302)

    def login_page(self, code=200, error="", nxt="/"):
        msg = error or ("" if PASSWORD_HASH else f"No password is set on {BOX} yet. On {BOX}, in ~/binarystar, run make password.")
        html = (LOGIN.replace("%BOX%", BOX).replace("%NEXT%", esc_html(nxt)).replace("%MSG%", esc_html(msg))
                .replace("%OFF%", "" if PASSWORD_HASH else " disabled"))
        self.send(code, html, "text/html; charset=utf-8")

    def login(self):
        form = urllib.parse.parse_qs(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 4096)).decode(errors="replace"))
        nxt = (form.get("next") or ["/"])[0]
        if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
            nxt = "/"
        origin = self.headers.get("Origin")
        if not host_ok(self.headers.get("Host")) or (origin and origin != "null"
                                                    and urllib.parse.urlsplit(origin).netloc.lower() != (self.headers.get("Host") or "").lower()):
            return self.login_page(403, "Open this page by the box's name or address, then sign in.", nxt)
        if not PASSWORD_HASH:
            return self.login_page(503, nxt=nxt)
        ip = self.client_address[0]
        wait = wait_before_try(ip)
        if wait:
            return self.login_page(429, f"Too many wrong passwords. Try again in {math.ceil(wait)} s.", nxt)
        with CHECKING:
            ok = password_ok((form.get("password") or [""])[0])
        if not ok:
            n = FAILS.get(ip, (0, 0))[0] + 1
            FAILS[ip] = (n, time.time())
            print(f"wrong hub password from {ip} ({n} in a row)", flush=True)
            return self.login_page(401, "Wrong password.", nxt)
        FAILS.pop(ip, None)
        self.redirect(nxt, session_cookie())

    def proxy(self, path):
        """The Models page (models/fetcher/) at /models/: the request goes to it on this box
        unchanged but for the path, with the browser's Host and Origin, which its own checks read."""
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if self.command == "POST" else None
        hdr = {k: self.headers[k] for k in ("Host", "Origin", "Content-Type", "Accept-Encoding", "If-None-Match")
               if self.headers.get(k)}
        c = http.client.HTTPConnection(*FETCHER, timeout=120)     # its slowest calls (a model card) take up to 60 s
        try:
            c.request(self.command, path, body=body, headers=hdr)
            r = c.getresponse()
            data = r.read()
        except OSError as e:
            return self.send(502, json.dumps({"error": f"the Models page did not answer: {e}"}), "application/json")
        finally:
            c.close()
        self.send_response(r.status)
        for k in ("Content-Type", "Content-Encoding", "ETag", "Cache-Control", "Vary"):
            if r.getheader(k):
                self.send_header(k, r.getheader(k))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- Routes --------------------------------------------------------------------------------
    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            # The sign-in page and the proxied Models page share the hub's icon.
            if path == "/favicon.svg":
                icon = pathlib.Path(__file__).resolve().parents[1] / "assets/logo/favicon.svg"
                return self.send(200, icon.read_bytes(), "image/svg+xml")
            if path == "/favicon.ico":
                return self.redirect("/favicon.svg", code=302)
            if path == "/login":
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                nxt = (q.get("next") or ["/"])[0]
                if self.signed_in() and nxt.startswith("/") and not nxt.startswith("//"):
                    return self.redirect(nxt, code=302)
                return self.login_page(nxt=nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
            if path == "/logout":
                return self.redirect("/login", cookie="")
            if path == "/metrics" and self.source() in ("self", "peer", "container"):   # Prometheus, not people
                return self.send(200, live_metrics() + cost_metrics(), "text/plain; version=0.0.4")
            if path == "/api/local" and self.source() in ("self", "peer"):
                return self.send(200, json.dumps(local_now()), "application/json")
            if path == "/mcp":     # no server-sent event stream: every answer comes back on its POST
                return self.send(405, "use POST", "text/plain")
            if not self.signed_in():
                return self.refuse(path)
            if path in VIEW_PATHS:
                return self.send_page(VIEW_PATHS[path])
            if path == "/api/local":
                return self.send(200, json.dumps(local_now()), "application/json")
            if path == "/api/status":
                return self.send(200, json.dumps(status()), "application/json")
            if path == "/api/live":
                return self.send(200, json.dumps(live_status()), "application/json")
            if path == "/models":
                return self.redirect("/models/", code=301)
            if path.startswith("/models/"):
                return self.proxy(self.path[len("/models"):])
            self.send(404, "not found", "text/plain")
        except Exception as e:
            self.send(500, json.dumps({"error": str(e)}), "application/json")

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/login":
            return self.login()
        if path == "/mcp":
            if self.source() == "person":
                return self.send(403, json.dumps({"error": "the lab tools answer this box's containers only"}), "application/json")
            return self.mcp_call()
        if path in BUTTONS:
            src = self.source()
            key = self.headers.get("X-Hub-Key") or ""
            if not (self.signed_in() or src == "peer"
                    or (path == "/api/vpn" and src in ("self", "container") and HUB_KEY and hmac.compare_digest(key, HUB_KEY))):
                return self.refuse(path)
            # JSON only: a web page elsewhere cannot send that here without a CORS preflight, which
            # this server does not answer, so only this page's own buttons get through.
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, json.dumps({"error": "send JSON"}), "application/json")
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                code, out = BUTTONS[path](req, src == "peer")
            except Exception as e:
                traceback.print_exc()       # the reply below has only its message
                code, out = 502, {"error": str(e)}
            return self.send(code, json.dumps(out), "application/json")
        if path.startswith("/models/"):
            if not self.signed_in():
                return self.refuse(path)
            return self.proxy(self.path[len("/models"):])
        self.send(404, "not found", "text/plain")

    def mcp_call(self):
        # Writes only in JSON (a page elsewhere can't send that without a CORS preflight, which this
        # server doesn't answer), and never from the tools that fetch web pages.
        may = ((self.headers.get("Content-Type") or "").startswith("application/json")
               and self.client_address[0].removeprefix("::ffff:") not in TOOL_NETS)
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
            out = [r for r in (mcp(m, may) for m in msg) if r] if isinstance(msg, list) else mcp(msg, may)
        except Exception as e:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}
        if not out:
            return self.send(202, "", "text/plain")
        self.send(200, json.dumps(out), "application/json")

    def do_DELETE(self):   # a client ending its session: there is none to end
        self.send(405, "no sessions", "text/plain")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
