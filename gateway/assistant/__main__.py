"""Run the assistant: python3 -m assistant (gateway/compose.yaml). The watcher's thread, and the server."""
import sys
import threading
from http.server import ThreadingHTTPServer

from .core import KEY, accounts
from .server import Handler
from .watcher import watch_loop

if not KEY:
    print("ASSISTANT_KEY is not set: every call is refused", file=sys.stderr, flush=True)
print(f"assistant tools on :8000, one folder per account; {len(accounts())} account(s) so far", flush=True)
threading.Thread(target=watch_loop, name="watcher", daemon=True).start()
ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
