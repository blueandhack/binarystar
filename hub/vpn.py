"""The chat tools' VPN (its switch and tunnels) and the private exit (its list of sites, its row and its
tools for the chat page).
"""
import ipaddress
import os
import pathlib
import re
import time

from .base import PEER_URL, get_json, read_json, refresh, to_peer, write_atomic


# NordVPN for the chat page's tools (gateway/compose.vpn.yaml), on the box whose .env has its key. The
# switch is one word in a file that host/vpn.py's path unit applies. Each tool has its own tunnel;
# their state and exit addresses come from their Gluetun control servers, which allow those two reads
# without a key (gateway/gluetun-auth.toml), and when each last moved from host/vpn.py's rotate log.
VPN = os.environ.get("VPN") == "yes"
VPN_TUNNELS = [("vpn-search", "search", "10.77.10.53"), ("vpn-read", "page reading", "10.77.10.54"),
               ("vpn-code", "code", "10.77.10.55")]
VPN_STATE = pathlib.Path("/vpn-state/vpn")

# The private exit (gateway/compose.private.yaml): a fifth tunnel, to the owner's own WireGuard server,
# for the sites on its list. The hub keeps the list (the models' use_private_exit tool and the Private
# exit row write it); each tool's network reads it every 5 s (gateway/vpn-net.sh).
PRIVATE_EXIT = VPN and os.environ.get("PRIVATE_EXIT") == "yes"
PX_SITES = pathlib.Path("/vpn-state/private-exit/sites")
PX_CTL = "10.77.10.60"       # tunnel-private's control server
PX_MAX = 100

# Names the list refuses: the lab's own, and suffixes under which anyone has a name (the whole of
# github.io would take every site there along).
PX_LOCAL = (".local", ".lan", ".home", ".internal", ".arpa", ".ts.net", ".localhost", ".test", ".invalid")
PX_SHARED = {"co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "co.jp", "ne.jp", "com.cn", "com.br",
             "co.nz", "co.in", "com.mx", "co.kr", "com.tw", "com.hk", "com.sg", "github.io", "gitlab.io",
             "herokuapp.com", "vercel.app", "netlify.app", "pages.dev", "workers.dev", "web.app",
             "firebaseapp.com", "appspot.com", "blogspot.com", "cloudfront.net", "amazonaws.com",
             "azurewebsites.net", "fly.dev", "onrender.com", "ngrok.io", "ngrok-free.app"}

# The tools' networks (compose.vpn.yaml): Playwright and SearXNG fetch pages from anywhere, so
# whatever they send to /mcp may not write the list.
TOOL_NETS = {"10.77.10.53", "10.77.10.54", "10.77.10.55"}
VPN_ROTATE = pathlib.Path("/vpn-state/rotate/vpn.json")

# Only on the box with the private exit (PRIVATE_EXIT).
PX_TOOLS = [
    {"name": "use_private_exit",
     "description": "Send one website through the private exit: the user's own server, whose address sites trust, "
                    "instead of the rotating NordVPN addresses that web search, page reading, the terminal and its "
                    "browser use. Use it when a site walls you off: a CAPTCHA or 'verify you are human' page, a "
                    "Cloudflare or bot check, 403 or 429 'access denied', 'unusual activity', or a sign-in that asks "
                    "to confirm a new device. Use it also before signing in, ordering, booking or paying on a site, "
                    "so the account always sees one steady address. Not for searching or for sites that work. The "
                    "site and all its subdomains move within 5 seconds and stay until removed; then reload the page. "
                    "If the page still fails, or parts of it don't load, add the domain they come from too (a "
                    "separate sign-in or checkout domain).",
     "inputSchema": {"type": "object", "properties": {
         "site": {"type": "string", "description": "The site's domain, e.g. example.com (a web address works too)."},
         "reason": {"type": "string", "description": "What walled you off, or what you are about to do there."}},
         "required": ["site"]}},
    {"name": "stop_private_exit",
     "description": "Take a website off the private exit: it goes through the rotating NordVPN addresses again.",
     "inputSchema": {"type": "object", "properties": {
         "site": {"type": "string", "description": "The site's domain, as private_exit_sites lists it."}},
         "required": ["site"]}},
    {"name": "private_exit_sites",
     "description": "The websites that go through the private exit (the user's own server) instead of NordVPN, "
                    "and whether the private exit is up.",
     "inputSchema": {"type": "object", "properties": {}}},
]
PX_WRITES = {"use_private_exit", "stop_private_exit"}


def px_sites():
    """The private exit's list: [{site, t, by, why}], oldest first."""
    out = []
    try:
        for line in PX_SITES.read_text().splitlines():
            f = line.split("\t")
            if f and f[0]:
                out.append({"site": f[0], "t": int(f[1]) if len(f) > 1 and f[1].isdigit() else 0,
                            "by": f[2] if len(f) > 2 else "", "why": f[3] if len(f) > 3 else ""})
    except OSError:
        pass
    return out


def px_save(sites):
    PX_SITES.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(PX_SITES, "".join(f"{x['site']}\t{x['t']}\t{x['by']}\t{x['why']}\n" for x in sites))


def px_name(site):
    """A site as the list keeps it (example.com), or ValueError saying why not."""
    s = (site or "").strip().lower()
    s = re.sub(r"^[a-z][a-z0-9+.-]*://", "", s)
    s = re.split(r"[/?#]", s, maxsplit=1)[0].rsplit("@", 1)[-1]
    s = re.sub(r":\d+$", "", s).strip(".")
    s = re.sub(r"^(\*\.|www\.)", "", s)
    try:
        s = s.encode("idna").decode() if s else s
    except UnicodeError:
        raise ValueError(f"{site!r} isn't a domain")
    if not s:
        raise ValueError("give a domain, e.g. example.com")
    try:
        ipaddress.ip_address(s)
    except ValueError:
        pass
    else:
        raise ValueError("give the site's domain, not an address")
    if (len(s) > 253 or "." not in s
            or not re.fullmatch(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}", s) or s.split(".")[-1].isdigit()):
        raise ValueError(f"{site!r} isn't a domain")
    if s.endswith(PX_LOCAL) or s.split(".")[0] in ("castor", "pollux") and s.count(".") == 1:
        raise ValueError(f"{s} is a name inside the home network, not a website")
    if s in PX_SHARED:
        raise ValueError(f"{s} is shared by many sites; give the site's own name under it")
    return s


def px_change(action, site, by="you", why=""):
    """Add a site to the private exit's list or take one off: (code, answer)."""
    if not PRIVATE_EXIT:
        return 404, {"error": "no private exit on this box"}
    try:
        name = px_name(site)
    except ValueError as e:
        return 400, {"error": str(e)}
    sites = px_sites()
    have = next((x for x in sites if x["site"] == name), None)
    if action == "add":
        if have:
            return 200, {"ok": True, "site": name, "already": True}
        if any(name.endswith("." + x["site"]) for x in sites):
            return 200, {"ok": True, "site": name, "already": True}
        if len(sites) >= PX_MAX:
            return 409, {"error": f"the list holds {PX_MAX} sites; remove some first"}
        why = re.sub(r"\s+", " ", why or "").strip()[:160]
        sites = [x for x in sites if not x["site"].endswith("." + name)]   # example.com covers shop.example.com
        sites.append({"site": name, "t": int(time.time()), "by": by, "why": why})
    elif action == "remove":
        if not have:
            return 404, {"error": f"{name} isn't on the list"}
        sites = [x for x in sites if x is not have]
    else:
        return 400, {"error": "action is add or remove"}
    px_save(sites)
    return 200, {"ok": True, "site": name}


def px_status():
    """The private exit: its tunnel's state and exit, and the list; None on a box without it."""
    if not PRIVATE_EXIT:
        return None
    out = {"status": None, "sites": px_sites()}
    if vpn_want() == "off":      # no tunnels: the hub wouldn't get an answer, only wait for one
        return out
    try:
        out["status"] = get_json(f"http://{PX_CTL}:8000/v1/vpn/status", 1)["status"]
        ip = get_json(f"http://{PX_CTL}:8000/v1/publicip/ip", 1)
        out.update(ip=ip.get("public_ip"), city=ip.get("city"), country=ip.get("country"))
    except Exception:
        pass
    return out


def px_state_text(p):
    if vpn_want() == "off":
        return "The VPN is off right now, so every site, listed or not, uses the home connection; the list applies once it is on."
    if p["status"] == "running" and p.get("ip"):
        return f"The private exit is up ({', '.join(x for x in (p.get('city'), p.get('country')) if x) or 'connected'})."
    return "The private exit is down right now: the listed sites can't be reached until it is back (they never fall back to NordVPN or the home connection)."


def use_private_exit(site="", reason=""):
    code, out = px_change("add", site, "model", reason)
    if code != 200:
        raise ValueError(out["error"])
    name, p = out["site"], px_status()
    head = (f"{name} was already on the private exit." if out.get("already") else
            f"{name} and its subdomains now go through the private exit, for new connections within 5 seconds.")
    return (f"{head} {px_state_text(p)} Reload the page (a page already open keeps its old connections until "
            f"then). If it still walls you off or parts don't load, add the domain they come from with this tool.")


def stop_private_exit(site=""):
    code, out = px_change("remove", site)
    if code != 200:
        raise ValueError(out["error"])
    return f"{out['site']} goes through the rotating NordVPN addresses again, for new connections within 5 seconds."


def private_exit_sites():
    p = px_status()
    lines = [px_state_text(p)]
    lines += [f"{x['site']} (added by {'the model' if x['by'] == 'model' else 'the user'}"
              f"{', ' + time.strftime('%Y-%m-%d', time.localtime(x['t'])) if x['t'] else ''}"
              f"{': ' + x['why'] if x['why'] else ''})" for x in p["sites"]] or ["No sites on the list."]
    return "\n".join(lines)


def vpn_want():
    try:
        return "off" if VPN_STATE.read_text().strip() == "off" else "on"
    except OSError:
        return "on"


def vpn():
    """The VPN switch and what the tunnel does now; None on a box without the VPN."""
    if not VPN:
        return None
    log = read_json(VPN_ROTATE, {})
    tunnels = []
    for name, tool, addr in VPN_TUNNELS:
        t = {"name": name, "tool": tool, "status": None}
        try:
            t["status"] = get_json(f"http://{addr}:8000/v1/vpn/status", 1)["status"]
            ip = get_json(f"http://{addr}:8000/v1/publicip/ip", 1)
            t.update(ip=ip.get("public_ip"), city=ip.get("city"), country=ip.get("country"))
        except Exception:
            pass      # no tunnel: switched off, or still starting
        r = log.get("tunnels", {}).get(name) or {}
        if r.get("ip") and r.get("ip") == t.get("ip"):
            t.update(since=r.get("since"), due=r.get("due"), via=r.get("via"))
        tunnels.append(t)
    # the four Gluetun tunnels behind the three tools (gateway/compose.vpn.yaml): which one is the spare
    spare = [{"name": k, **v} for k, v in (log.get("pool") or {}).items() if v.get("use") in ("spare", "draining")]
    up = sum(1 for t in tunnels if t["status"] == "running" and t.get("ip"))
    return {"want": vpn_want(), "tunnels": tunnels, "up": up, "any": any(t["status"] for t in tunnels),
            "moves": log.get("moves", [])[-5:], "spare": spare, "private": px_status()}


def vpn_switch(want):
    """Turn the VPN on or off on whichever box has it: write the switch, host/vpn.py does the rest."""
    if want not in ("on", "off"):
        return 400, {"error": "want on or off"}
    if not VPN:
        return to_peer("/api/vpn", {"want": want}) if PEER_URL else (404, {"error": "no VPN on this box"})
    write_atomic(VPN_STATE, want + "\n")
    refresh()
    return 200, {"ok": True, "want": want}


def px_api(action, site, passed_on=False):
    """The Private exit row's Add and Remove: here, or passed on to the box that has it."""
    if PRIVATE_EXIT or passed_on or not PEER_URL:
        return px_change(action, site)
    return to_peer("/api/private-exit", {"action": action, "site": site})
