"""The page (page/) and its API. Requests for the other box go on to its fetcher over the link."""
import gzip
import hashlib
import http.server
import ipaddress
import json
import pathlib
import re
import socketserver
import sys
import traceback
import urllib.error
import urllib.parse
import urllib.request

from .base import BOX, PEER_IPS, PEERS
from .hf import check
from .jobs import cancel_job, forget_job, job_view, load_jobs, start_job
from .library import card, info, library
from .serving import serve_it

PAGE_DIR = pathlib.Path(__file__).resolve().parent / "page"


def page_file(name):
    return (PAGE_DIR / name).read_text(encoding="utf-8")


# The page (page/models.html), with its style (models.css) and script (models.js) inlined so one request
# draws it; gzipped (70 KB to about 17 KB) and cached by the browser until it changes. %BOX% and %PEER%
# name this box and the other.
PAGE = (page_file("models.html").replace("/* models.css */", page_file("models.css"), 1)
        .replace("// models.js\n", page_file("models.js"), 1)
        .replace("%BOX%", BOX).replace("%PEER%", "castor" if BOX == "pollux" else "pollux"))
PAGE_BYTES = PAGE.encode()
PAGE_GZ = gzip.compress(PAGE_BYTES, 9)
PAGE_ETAG = '"' + hashlib.sha256(PAGE_BYTES).hexdigest()[:16] + '"'


def arg(q, name, default=""):
    return q.get(name, [default])[0]


# What the page asks for (by any method), each given the query; then the buttons (POST), each given the body.
READS = {
    "/api/boxes": lambda q: {"self": BOX, "boxes": sorted({BOX, *PEERS})},
    "/api/info": lambda q: info(),
    "/api/check": lambda q: check(arg(q, "url")),
    "/api/library": lambda q: library(arg(q, "nas", "0") == "1"),
    "/api/card": lambda q: card(arg(q, "repo")),
    "/api/jobs": lambda q: [job_view(j) for j in load_jobs()],
}
BUTTONS = {"/api/download": start_job, "/api/cancel": cancel_job, "/api/forget": forget_job, "/api/serve": serve_it}
QUICK = ("/api/info", "/api/jobs", "/api/boxes")     # the other box's answers the page waits for at most 5 s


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

    def send(self, code, body, ctype="application/json", close=False):
        """A reply. close: end the connection after it, when the request's body was left unread (it
        would otherwise be read as the next request)."""
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        if code >= 500:
            self.log_failure(code, data.decode(errors="replace"))
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if close:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def send_page(self):
        if self.headers.get("If-None-Match") == PAGE_ETAG:
            self.send_response(304)
            self.send_header("ETag", PAGE_ETAG)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
        data = PAGE_GZ if gz else PAGE_BYTES
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")      # always check, usually a 304
        self.send_header("ETag", PAGE_ETAG)
        self.send_header("Vary", "Accept-Encoding")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(data)

    def peer(self, method, box, path, body=None):
        """Pass a request on to the other box's fetcher, and its answer back as it gave it."""
        url = PEERS[box].rstrip("/") + path
        req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
        # Status calls give up after 5s so one stuck box can't stall the page; actions get 60s.
        quick = method == "GET" and path.split("?")[0] in QUICK
        try:
            with urllib.request.urlopen(req, timeout=5 if quick else 60) as r:
                self.send(r.status, r.read())
        except urllib.error.HTTPError as e:
            with e:                 # its answer is an open response too: closed once passed on
                self.send(e.code, e.read())
        except Exception as e:
            self.send(502, {"error": f"{box} did not answer: {e}"})

    def trusted(self, method):
        """Turn away requests a web page on another site could send through a browser.

        The page has no login, so the browser is the way in: any site open on the Mac could
        post a form here (CSRF), or point its own name at this box (DNS rebinding) and read it.
        Host must be an address or a bare/.local/.ts.net name, never someone's domain. A POST
        must be JSON (a cross-site page can only send that after a CORS check, which this
        server never passes) and, when the browser names its Origin, come from this host.
        """
        host = (self.headers.get("Host") or "").strip().lower()
        name = urllib.parse.urlsplit("//" + host).hostname or ""
        try:
            ipaddress.ip_address(name)
            ok_host = True
        except ValueError:
            ok_host = bool(name) and ("." not in name or name.endswith((".local", ".ts.net")))
        if not ok_host:
            return False
        if method != "POST":
            return True
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return False
        origin = self.headers.get("Origin")
        return origin is None or urllib.parse.urlsplit(origin).netloc.lower() == host

    def caller_ok(self):
        """This box (the hub, its own checks) or a fetcher over the link: nobody else, since only the
        hub asks for a password."""
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
        except ValueError:
            return False
        return ip.is_loopback or str(ip) in PEER_IPS

    def refuse(self, method):
        """A caller other than this box or the other: a browser is sent to the hub, anything else told so."""
        host = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
        if method == "GET" and host and self.trusted(method):
            self.send_response(302)
            self.send_header("Location", f"http://{host}/models" + (self.path if self.path.startswith("/") else "/"))
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            return
        self.send(403, {"error": f"open the Models page through the hub: http://{host or BOX}/models/"}, close=True)

    def route(self, method):
        if not self.caller_ok():
            return self.refuse(method)
        if not self.trusted(method):
            return self.send(403, {"error": "request refused: open this page by the box's name or address"}, close=True)
        u = urllib.parse.urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method == "POST" else None
        m = re.match(r"^/api/box/([a-z0-9-]+)(/.*)$", u.path)
        if m and m.group(1) != BOX:
            if m.group(1) not in PEERS:
                return self.send(404, {"error": "unknown box"})
            return self.peer(method, m.group(1), m.group(2) + (f"?{u.query}" if u.query else ""), body)
        path = m.group(2) if m else u.path
        try:
            if path in ("/", "/index.html"):
                return self.send_page()
            if path in READS:
                return self.send(200, READS[path](urllib.parse.parse_qs(u.query)))
            if method == "POST" and path in BUTTONS:
                return self.send(200, BUTTONS[path](json.loads(body or b"{}")))
            self.send(404, {"error": "not found"})
        except KeyError as e:
            self.send(400, {"error": f"missing {e.args[0]}"})
        except ValueError as e:
            self.send(400, {"error": str(e)})
        except Exception as e:
            self.send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
