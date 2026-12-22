"""What the models are doing this second: llama-swap's open requests, and the tokens each working slot
has written and read, for the page, the Models page and Prometheus (/metrics).
"""
import json
import re
import time
import urllib.parse
import urllib.request

from .base import SNAP, get_json


# Requests llama-swap is passing to a model right now, from its own event stream (/api/events, the
# feed behind its activity view): each request as it starts and as it ends, whatever engine answers
# it, so a Halogen model counts too. The stream's first event is a snapshot of what is open. A
# finished request stays listed for LINGER seconds, so one shorter than the hub's 3-s pass still shows.
INFLIGHT = {}       # request id -> {"model", "path", "t": when it was first seen, "end": when it finished}
LINGER = 4
QUIET_PATHS = re.compile(r"/(metrics|health|props|slots|models|running)$")    # polls, not requests


def collect_inflight():
    def seen(q):
        path = q.get("req_path") or ""
        if q.get("id") is not None and not QUIET_PATHS.search(path):
            INFLIGHT.setdefault(str(q["id"]), {"t": time.time()}).update(model=q.get("model") or "", path=path)
    while True:
        try:
            # a long quiet spell ends the read; reconnecting gets a fresh snapshot
            with urllib.request.urlopen("http://127.0.0.1:8080/api/events", timeout=300) as r:
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    ev = json.loads(line[5:])
                    if ev.get("type") != "inflight":
                        continue
                    d = ev.get("data")
                    d = json.loads(d) if isinstance(d, str) else d or {}
                    if d.get("operation") == "snapshot":
                        INFLIGHT.clear()
                        for q in d.get("requests") or []:
                            seen(q)
                    elif d.get("operation") == "upsert":
                        seen(d.get("request") or {})
                    elif d.get("operation") == "remove" and str(d.get("id")) in INFLIGHT:
                        INFLIGHT[str(d.get("id"))]["end"] = time.time()
                        for k, q in list(INFLIGHT.items()):
                            if time.time() - q.get("end", time.time()) > LINGER:
                                INFLIGHT.pop(k, None)
        except Exception:
            pass
        INFLIGHT.clear()        # llama-swap restarted or reloaded its config: nothing is open
        time.sleep(3)


# The writing speed now, not Prometheus' minute-long average (which also moves only when a reply
# ends: the engines add a reply's tokens to their totals as it finishes). While llama-swap has a
# request open on a loaded model, this reads that model's /slots once a second: llama.cpp and Halogen
# count each slot's tokens as they are written (llama.cpp under next_token, Halogen at the top). A
# slot counted with no token yet is reading its prompt: both count the prompt's tokens read so far as
# they go (n_prompt_tokens_processed, in steps of a batch, 1–2k tokens) and those taken from the prompt
# cache, but neither says how long the prompt is, so the hub shows how far it has read, not a share.
# Image, video and music models have no /slots.
SLOTS_ENGINES = ("llama.cpp", "Halogen", "Gufo")
LIVE_TOK = {}       # model -> {"tps", "written", "reading": slots, "read", "cached", "read_tps"}: see collect_live
LIVE_SEEN = {}      # (model, slot) -> (task, tokens written, prompt tokens read) at the last look
LIVE_RATE = {}      # model -> [(time, tokens written, prompt tokens read: each counted since first seen)], ~3 s
NO_SLOTS = {}       # model -> when its /slots last failed: not asked again for a minute
LIVE_TOTAL = {}     # model -> [tokens written, prompt tokens read] since the hub started, for /metrics


def slots(model):
    """(slot, task, tokens written, reading its prompt, prompt tokens read, from the cache) for each
    slot of model that is working."""
    out = []
    for s in get_json(f"http://127.0.0.1:8080/upstream/{urllib.parse.quote(model, safe='')}/slots", 2) or []:
        if not isinstance(s, dict) or not s.get("is_processing"):
            continue
        nt = s.get("next_token")
        nt = (nt[0] if isinstance(nt, list) and nt else nt) if nt else {}
        n = int(s.get("n_decoded", (nt or {}).get("n_decoded", 0)) or 0)
        out.append((s.get("id"), s.get("id_task"), n, n == 0, int(s.get("n_prompt_tokens_processed") or 0),
                    int(s.get("n_prompt_tokens_cache") or 0)))
    return out


def collect_live():
    while True:
        t0 = time.time()
        try:
            snap = SNAP["local"] or {}
            ready, engines = set(snap.get("loaded") or []), snap.get("engines") or {}
            busy = {q["model"] for q in list(INFLIGHT.values()) if "end" not in q and q.get("model")}
            for m in list(LIVE_TOK):
                if m not in busy:
                    LIVE_TOK.pop(m, None)
                    LIVE_RATE.pop(m, None)
            for k in [k for k in LIVE_SEEN if k[0] not in busy]:
                LIVE_SEEN.pop(k, None)
            for m in busy & ready:
                if engines.get(m) not in SLOTS_ENGINES or t0 - NO_SLOTS.get(m, 0) < 60:
                    continue
                try:
                    working = slots(m)
                except Exception:
                    NO_SLOTS[m] = time.time()
                    LIVE_TOK.pop(m, None)
                    continue
                now, new, new_read = time.time(), 0, 0
                for sid, task, n, _, rd, _ in working:
                    last = LIVE_SEEN.get((m, sid))
                    if last and last[0] == task and n >= last[1] and rd >= last[2]:
                        new, new_read = new + n - last[1], new_read + rd - last[2]
                    elif last:           # a new reply on this slot since the last look: all of it is new
                        new, new_read = new + n, new_read + rd
                    LIVE_SEEN[(m, sid)] = (task, n, rd)
                tot = LIVE_TOTAL.setdefault(m, [0, 0])
                tot[0], tot[1] = tot[0] + new, tot[1] + new_read
                for k in [k for k in LIVE_SEEN if k[0] == m and k[1] not in {w[0] for w in working}]:
                    LIVE_SEEN.pop(k, None)
                rate = LIVE_RATE.setdefault(m, [])
                rate.append((now, (rate[-1][1] if rate else 0) + new, (rate[-1][2] if rate else 0) + new_read))
                while len(rate) > 2 and now - rate[1][0] >= 3:
                    rate.pop(0)
                span = rate[-1][0] - rate[0][0]
                per_s = lambda k: round((rate[-1][k] - rate[0][k]) / span, 1) if span >= 0.8 else None
                reading = [w for w in working if w[3]]
                LIVE_TOK[m] = {"tps": per_s(1), "written": sum(w[2] for w in working), "reading": len(reading),
                               "read": sum(w[4] for w in reading), "cached": sum(w[5] for w in reading),
                               "read_tps": per_s(2) if reading else None, "slots": len(working)}
        except Exception as e:
            print("hub: live tokens:", e, flush=True)
        time.sleep(max(0.2, 1 - (time.time() - t0)))


def open_requests():
    """llama-swap's open requests now (and those finished in the last LINGER seconds)."""
    now = time.time()
    return [{"model": q["model"], "path": q["path"], "age": int(now - q["t"]), "done": "end" in q}
            for q in list(INFLIGHT.values()) if now - q["t"] < 3600 and now - q.get("end", now) <= LINGER]


def live_metrics():
    """The live counts for Prometheus (ops/prometheus.yml, job hub, every 2 s): tokens written and
    prompt tokens read as the engines count them, so Grafana's rate of them is the speed of the last
    seconds, not the minute-late average of the totals llama.cpp adds to only when a reply ends."""
    q = lambda v: str(v).replace("\\", "\\\\").replace('"', '\\"')
    out = ["# HELP bstar_live_tokens_written_total Tokens written, counted by the engine as it writes (hub, /slots).",
           "# TYPE bstar_live_tokens_written_total counter"]
    out += [f'bstar_live_tokens_written_total{{model="{q(m)}"}} {t[0]}' for m, t in sorted(LIVE_TOTAL.items())]
    out += ["# HELP bstar_live_prompt_tokens_read_total Prompt tokens read, counted by the engine as it reads (hub, /slots).",
            "# TYPE bstar_live_prompt_tokens_read_total counter"]
    out += [f'bstar_live_prompt_tokens_read_total{{model="{q(m)}"}} {t[1]}' for m, t in sorted(LIVE_TOTAL.items())]
    open_ = {}
    for r in open_requests():
        if not r["done"]:
            open_[r["model"]] = open_.get(r["model"], 0) + 1
    out += ["# HELP bstar_live_requests_open Requests llama-swap is passing to the model now.",
            "# TYPE bstar_live_requests_open gauge"]
    out += [f'bstar_live_requests_open{{model="{q(m)}"}} {open_.get(m, 0)}' for m in sorted(set(open_) | set(LIVE_TOTAL))]
    return "\n".join(out) + "\n"
