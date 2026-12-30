"""Run the hub: python3 -m hub (hub/compose.yaml), or python3 -m hub password from ~/binarystar (make password)."""
import sys
import threading

from . import server
from .base import BOX, PEER, PEER_URL, PORT, PORTS
from .signin import PASSWORD_HASH, hub_key, set_password
from .live import collect_cluster, collect_inflight, collect_live
from .prom import PROM, collect_prom
from .cost import collect_cost
from .box import collect_chat_https, collect_local, collect_peer
from .server import Handler, Server

if sys.argv[1:] == ["password"]:
    raise SystemExit(set_password())
server.HUB_KEY = hub_key()
if not PASSWORD_HASH:
    print("no HUB_PASSWORD_HASH in .env: nobody can sign in until make password sets one", flush=True)
threading.Thread(target=collect_local, daemon=True).start()
threading.Thread(target=collect_inflight, daemon=True).start()
threading.Thread(target=collect_live, daemon=True).start()
if 8081 in PORTS.get(BOX, []):
    threading.Thread(target=collect_cluster, daemon=True).start()
if 3000 in PORTS.get(BOX, []):
    threading.Thread(target=collect_chat_https, daemon=True).start()
if PEER_URL:
    threading.Thread(target=collect_peer, daemon=True).start()
if PROM:
    threading.Thread(target=collect_prom, daemon=True).start()
    threading.Thread(target=collect_cost, daemon=True).start()
print(f"hub for {BOX} on :{PORT}; peer {PEER}; prometheus {PROM or 'none'}", flush=True)
Server(("0.0.0.0", PORT), Handler).serve_forever()
