"""The HTTP server: MCP for Open WebUI (each call names its account in X-Binarystar-User), and the
key-only routes the chat page passes on (notifications, the Overview, Home's suggestions).
"""
import hashlib, hmac, json, re, threading, time
from http.server import BaseHTTPRequestHandler

from .core import ACCOUNT, ACCOUNT_ID, KEY, accounts
from .maps import home_route, suggest_places
from .overview import overview_route
from .push import device_add, device_id, device_remove, push_state, send_push
from .tools import FUNCTIONS, tools


# The same search over and over. A stuck evening wrap-up went round the same four searches for over an
# hour, 755 of them, changing only how far back each looked (newer_than:) and finding the same mail. So
# an account's search, whatever its newer_than:, runs REPEAT_MAX times, then is refused until it has not
# been asked for REPEAT_WINDOW seconds. after: and before: count as different searches: going through the
# mail month by month is real work. Only a hash of each search is kept, in memory.
REPEAT_TOOLS = {"mail_search"}
REPEAT_MAX = 3
REPEAT_WINDOW = 15 * 60
REPEATED = ("Not searched again: this same search has already run several times in the last few minutes, and "
            "another newer_than: does not make it a new one. Don't repeat it. Work with what you already have, "
            "including any summary of this conversation, and write your answer now. Say what you could not check.")
NEWER_THAN = re.compile(r"\bnewer_than:\S*", re.I)
SEARCHES, SEARCHES_LOCK = {}, threading.Lock()      # hash: (times asked, when last)


def repeated(name, arguments):
    """Whether this account has just asked for this same search too many times."""
    if name not in REPEAT_TOOLS:
        return False
    query = " ".join(NEWER_THAN.sub(" ", str(arguments.get("query") or "")).lower().split())
    key = hashlib.sha256(json.dumps([ACCOUNT.get(), name, {**arguments, "query": query}], sort_keys=True).encode()).digest()
    now = time.monotonic()
    with SEARCHES_LOCK:
        for old in [k for k, (_, last) in SEARCHES.items() if now - last > REPEAT_WINDOW]:
            del SEARCHES[old]
        times = SEARCHES.get(key, (0, 0))[0] + 1
        SEARCHES[key] = times, now
    return times > REPEAT_MAX


def mcp(msg):
    """One JSON-RPC message in, its answer out (None for a notification)."""
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "binarystar-assistant", "title": "Binary Star assistant", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tools()}
    elif method == "tools/call":
        name = params.get("name")
        if name not in {t["name"] for t in tools()}:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"no tool {name}"}}
        if repeated(name, params.get("arguments") or {}):
            print(f"{name} repeated, not run", flush=True)
            return {"jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": REPEATED}], "isError": False}}
        started = time.monotonic()
        try:
            text, error = FUNCTIONS[name](**(params.get("arguments") or {})), False
        except TypeError as e:
            text, error = f"wrong arguments: {e}", True
        except (OSError, ValueError) as e:
            text, error = f"failed: {e}", True
        print(f"{name} {'error' if error else 'ok'} {time.monotonic() - started:.2f}s", flush=True)
        content = text if isinstance(text, list) else [{"type": "text", "text": text}]    # pictures come as a list
        result = {"content": content, "isError": error}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


PUSH_ROUTES = {
    "/overview": overview_route,
    "/home": home_route,
    "/places": lambda r: {"places": suggest_places(r.get("q"))},
    "/push/add": lambda r: {"id": device_add(r.get("subscription"), r.get("device")), **push_state()},
    "/push/remove": lambda r: {"removed": device_remove((r.get("subscription") or {}).get("endpoint")), **push_state()},
    # its words show in Chinese on a page in Chinese (open-webui/brand/sw.js, SAID): change both together
    "/push/test": lambda r: {"result": send_push(
        "Notifications from the assistant arrive here. Tap one to open the chat.", "Binary Star",
        only=device_id(str((r.get("subscription") or {}).get("endpoint") or "")))},
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, payload):
        data = json.dumps(payload).encode() if payload is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        """The key, and the account Open WebUI names (it alone has the key, so the name is its word)."""
        got = self.headers.get("Authorization") or ""
        if not (KEY and hmac.compare_digest(got.encode(), f"Bearer {KEY}".encode())):
            return False
        ACCOUNT.set((self.headers.get("X-Binarystar-User") or "").strip().lower())
        return True

    def do_GET(self):
        if self.path == "/health":
            # no account here: how many there are, not one account's mail or phones
            return self.send(200, {"ok": True, "accounts": len(accounts())})
        if self.path == "/push":
            if not self.authorized():
                return self.send(401, {"error": "wrong or missing key"})
            try:
                return self.send(200, push_state())
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        self.send(405, {"error": "use POST /mcp"})

    def do_DELETE(self):    # a client ending its session: there is none to end
        self.send(405, {"error": "no sessions"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path in PUSH_ROUTES or path == "/mcp":
            if not self.authorized():
                return self.send(401, {"error": "wrong or missing key"})
            if not ACCOUNT_ID.fullmatch(ACCOUNT.get()):
                return self.send(400, {"error": "no account named: Open WebUI sends X-Binarystar-User"})
        if path in PUSH_ROUTES:
            try:
                req = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 8192)) or b"{}")
                return self.send(200, PUSH_ROUTES[path](req if isinstance(req, dict) else {}))
            except (OSError, ValueError) as e:
                print(f"{path} error", flush=True)
                return self.send(400, {"error": str(e)})
        if path != "/mcp":
            return self.send(404, {"error": "not found"})
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
            out = [r for r in map(mcp, msg) if r] if isinstance(msg, list) else mcp(msg)
        except Exception as e:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}
        if not out:
            return self.send(202, None)
        self.send(200, out)
