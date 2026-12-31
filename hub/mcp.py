"""The lab's facts as tools for the chat page: an MCP server at /mcp.
"""

from .base import GiB
from .vpn import PRIVATE_EXIT, PX_TOOLS, PX_WRITES, private_exit_sites, stop_private_exit, use_private_exit
from .box import status


# The same facts as tools for the chat page (Open WebUI connects to /mcp as an MCP server), so a
# model can answer "what's loaded?" or "is castor busy?". MCP's Streamable HTTP transport, the
# plain-JSON half of it: each POST carries one JSON-RPC message and gets one JSON answer.
SERVICES = {3000: "chat page (Open WebUI)", 3001: "Grafana", 4000: "LiteLLM gateway", 8080: "llama-swap", 8090: "model fetcher",
            9090: "Prometheus"}     # 8081, the cluster model, is "cluster mode"
TOOLS = [
    {"name": "lab_status",
     "description": "Live status of the Binary Star home lab (castor and pollux): whether each box is up, the models "
                    "loaded on it, GPU memory in use, free disk, cluster mode, model downloads, and which services are up.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_models",
     "description": "Every model the lab serves: its API id, name, what it is for, context length, which box serves it "
                    "and whether it is loaded now. Loading a model that isn't loaded takes 5-60 seconds.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def on_deepseek(b):
    """Is this box lent to cluster mode with DeepSeek ready, its own models off on purpose?"""
    cm = b.get("cluster_mode") or {}
    return bool(b.get("cluster") and not b.get("engine_test") and cm.get("model") == "deepseek" and cm.get("state") == "on")


def mode_line(boxes):
    """The lab's mode and which model answers in it, for a model asked what it is (gateway/litellm.yaml, fallbacks)."""
    if any(map(on_deepseek, boxes.values())):
        return ("Mode: cluster mode. DeepSeek V4.1 Flash (id cluster) runs across both boxes and is the only chat model on. It answers "
                "for itself, for Everyday (qwen4-35b-a3b) and for the Assistant. The other models are off on purpose, not broken.")
    if any((b.get("cluster_mode") or {}).get("state") == "starting" for b in boxes.values()):
        return "Mode: switching to cluster mode. No chat model answers for about a minute; then DeepSeek V4.1 Flash does."
    if any(b.get("cluster") and not b.get("engine_test") for b in boxes.values()):
        return "Mode: cluster mode, with a model started by hand (id cluster). The other models are off on purpose."
    return "Mode: normal. Each box serves its own models. The Assistant runs on Everyday (qwen4-35b-a3b). DeepSeek (id cluster) is off."


def lab_status():
    st, lines = status(), []
    lines.append(mode_line(st["boxes"]))
    for name, b in st["boxes"].items():
        if b.get("down"):
            lines.append(f"{name}: no answer ({b.get('error', '')})")
            continue
        names = {m["id"]: m["name"] for m in b.get("models", [])}
        lines.append(f"{name}: up")
        lines.append("  loaded: " + (", ".join(f"{i} ({names.get(i, i)})" for i in b.get("loaded", []))
                                     or ("its half of DeepSeek V4.1 Flash" if on_deepseek(b) else "nothing")))
        if b.get("gpu_total"):
            lines.append(f"  GPU memory: {b['gpu_used'] / GiB:.0f} of {b['gpu_total'] / GiB:.0f} GiB in use")
        if b.get("disk_size"):
            lines.append(f"  model disk: {b['disk_free'] / GiB:.0f} GiB free of {b['disk_size'] / GiB:.0f}")
        cm = b.get("cluster_mode") or {}
        if b.get("engine_test"):
            lines.append(f"  an engine test (strix-halo-engine {b['engine_test']}) has the box: its models are offline")
        lines.append("  cluster mode: " + (("on" + (" (DeepSeek V4.1 Flash)" if cm.get("model") == "deepseek" and cm.get("state") == "on" else ""))
                                           if b.get("cluster") and not b.get("engine_test") else "starting DeepSeek V4.1 Flash" if cm.get("state") == "starting" else "off"))
        u = b.get("updates")
        if u:
            lines.append(f"  updates: {u['security']} security and {u['other']} other Ubuntu updates waiting"
                         + (", reboot needed" if u["reboot"] else "") + (f", {u['firmware']} firmware" if u["firmware"] else "")
                         + f"; {u['images']} images with a newer build; fixable vulnerabilities: {u['critical']} critical, {u['high']} high")
        for d in b.get("downloads", []):
            lines.append(f"  downloading {d['model']}: {d['have'] / GiB:.1f} of {d['total'] / GiB:.1f} GiB ({d['status']})")
        ports = b.get("ports", {})
        lines.append("  services: " + ", ".join(f"{SERVICES[int(p)]} "
                                               + ("up" if up else "off for cluster mode" if int(p) == 8080 and on_deepseek(b) else "DOWN")
                                               for p, up in ports.items() if int(p) in SERVICES))
    if st["nas"] is not None:
        lines.append("NAS: " + ("up" if st["nas"] else "no answer"))
    return "\n".join(lines)


def list_models():
    boxes = status()["boxes"]
    lines = [mode_line(boxes)]
    for name, b in boxes.items():
        if b.get("down"):
            lines.append(f"{name}: no answer, its models are unknown right now")
            continue
        for m in b.get("models", []):
            ctx = f", {m['ctx'] // 1024}k context" if m.get("ctx") else ""
            loaded = ", loaded" if m["id"] in b.get("loaded", []) else ""
            lines.append(f"{m['id']} on {name}{ctx}{loaded}: {m['name']}. {m['desc']}")
    return "\n".join(lines)


def mcp(msg, may_write=True):
    """One JSON-RPC message in, its answer out (None for a notification). may_write: the request may
    change the private exit's list (it came from Open WebUI, not from a tool that fetches web pages)."""
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "binarystar", "title": "Binary Star", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS + (PX_TOOLS if PRIVATE_EXIT else [])}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        fns = {"lab_status": lab_status, "list_models": list_models}
        if PRIVATE_EXIT:
            fns.update(use_private_exit=use_private_exit, stop_private_exit=stop_private_exit,
                       private_exit_sites=private_exit_sites)
        fn = fns.get(name)
        if not fn:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"no tool {name}"}}
        if name in PX_WRITES and not may_write:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": "not from here"}}
        try:
            kw = {k: str(args[k]) for k in ("site", "reason") if k in args and name in PX_WRITES}
            result = {"content": [{"type": "text", "text": fn(**kw)}], "isError": False}
        except Exception as e:
            result = {"content": [{"type": "text", "text": f"failed: {e}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}
