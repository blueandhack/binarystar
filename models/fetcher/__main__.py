"""python3 -m fetcher: put unfinished jobs back in the queue, start the worker, serve the page."""
import threading

from .base import BOX, PEERS, PORT
from .jobs import requeue
from .server import Handler, Server
from .worker import worker

requeue()
threading.Thread(target=worker, daemon=True).start()
print(f"model fetcher for {BOX} on :{PORT}; peers {PEERS}", flush=True)
Server(("0.0.0.0", PORT), Handler).serve_forever()
