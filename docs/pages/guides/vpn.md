---
title: "Route Open WebUI tools through NordVPN"
description: "Set up separate VPN tunnels for search, page reading and code execution. Check tunnel status and switch routing from the hub or chat page."
---

# VPN for the chat page’s tools

If `NORDVPN_PRIVATE_KEY` is set in pollux's `.env`, `make gateway` adds `gateway/compose.vpn.yaml`. It has two parts.

Each tool runs inside a small network container of its own, which keeps the fixed address and name the tool always had on the gateway's network (`10.77.10.0/24`): `vpn-search` (SearXNG, `10.77.10.53`), `vpn-read` (Playwright, `10.77.10.54`) and `vpn-code` (jupyter and open-terminal, `10.77.10.55`). Four Gluetun containers, `tunnel-1` to `tunnel-4`, each hold a NordLynx (WireGuard) tunnel to a NordVPN server. Three are in use, one per tool, and the fourth is the spare. A tool's network (`gateway/vpn-net.sh`) sends everything bound for the internet to its tunnel over an internal Docker network, `vpn-link` (`10.77.11.0/24`), and the tunnel passes it on through NordVPN (`gateway/gluetun-router-rules.txt`).

Searches, the pages Playwright reads, and anything the model's code fetches (pip installs, downloads) then come from NordVPN addresses instead of the home connection, and from a different one each, so no site can tie your searches to the pages read or the code's downloads by their address.

Open WebUI looks up each page's name before Playwright reads it (to refuse addresses at home), so its DNS goes through the page-reading tunnel too: Open WebUI asks the `resolver` container, which asks `vpn-read` at `10.77.10.54`, which asks the resolver of the Gluetun its tool uses. The tools' own lookups go the same way. LiteLLM, the models and the rest of Open WebUI stay on the home connection.

Open WebUI's page reader renders each page in the browser but, as Open WebUI ships it, fetches every one of the page's requests itself, from its own (home) connection, so that a name it checked can't be pointed into the lab before the browser looks it up again. Until 2026-12-20 that meant the pages web search read saw the home address even with the VPN on: a test page that echoes its visitor's address showed home for the reader and a NordVPN address for the browser. Now, while the browser is in `vpn-read` (the VPN on), whose network reaches neither the lab nor home (below), the browser fetches for itself, through the tunnel, and every redirect is checked before it is followed (`gateway/open-webui/web_route.py`, wired in by `patch.py`). The [screenshot tool](chat.md#screenshots-of-web-pages) fetches the same way. With the VPN off, both fetch from Open WebUI as before.

Open WebUI still reaches the three tools at `searxng:8080`, `playwright:3000` and `jupyter:8888`, because each tool's network answers to its tool's name. The networks are a kill switch: a tool's network sends nothing to the internet but through a tunnel, `vpn-link` is internal (Docker routes nothing from it to the home connection), and Gluetun's firewall lets a tunnel send nothing but through NordVPN. While its tunnel is down, a tool reaches nothing (and with `vpn-read`, Open WebUI can't look up names outside the lab), so it fails instead of falling back to the home connection. Docker's own resolver, which would ask the home network's, is blocked too.

The tools can't reach the home network or castor. They can open connections into the gateway's network (`10.77.10.0/24`), which holds pollux itself (`10.77.10.1`) and the gateway's containers; the code runners' network (`CODE=yes` in `vpn-net.sh`), which runs code the models write, drops those too, so `jupyter` and `open-terminal` reach neither the boxes nor the other containers, with one exception: LiteLLM's port on pollux (`10.77.10.1:4000`), which needs a key, for Pi in the models' terminal. The page-reading network (`READ=yes`) drops them all, so the browser reaches no box and no container: a page can't use it to reach the lab, even through a name pointed there after Open WebUI checked it. Open WebUI reaching `playwright:3000`, and the resolver asking `vpn-read` for names, are connections into that network, which it still takes. On `vpn-link` these two reach only the tunnels' DNS and control servers; the search network reaches the gateway's network as before. Only the network container has `NET_ADMIN`, so nothing in a tool can change its routes or rules.

## The tools move

Every 1-3 hours, at a random time, each tool moves to another random NordVPN server in `NORDVPN_COUNTRY`, on its own schedule. A timer on pollux (`host/vpn.py rotate`, every 2 minutes, installed with `make vpn-switch`) first has the spare tunnel reconnect, and Gluetun picks a new server. The spare tries up to five servers for a city that is neither the tool's own nor one the other two are in; it carries no traffic, so the tries cost nothing.

Only once the spare is up does the tool move to it, and the move is a route change in its network, not a reconnect: new connections take the new tunnel at once, and every open one finishes on the old tunnel (each keeps the mark of the tunnel it started on). Nothing in flight is cut off, whether the tool is busy or not. The old tunnel becomes the spare once nothing is left on it, or after 15 minutes. So moves happen one at a time: a tool that comes due while the spare still carries open connections waits for the next check. Which tunnel each tool uses is kept in `gateway/state/rotate/routes`, so a tool's network that restarts comes back on the same one.

If a tool's tunnel goes down (Gluetun reconnecting by itself), the next check moves the tool to the spare, without waiting for the spare's last connections. If two tools end up in one city (at a start, or when Gluetun reconnects on its own), one moves at the next check; in a country with few NordVPN cities, where none is free, it tries again an hour later.

`journalctl -u bstar-vpn-rotate` logs each move, and the hub's VPN row shows the three exits; hover over it for each one's address, its tunnel, how long it has been there, the spare, and the last moves. The moves only change servers: they never turn the VPN off. `host/test_vpn.py` (`make test`) plays these moves out against fake tunnels with their own clock: a tool falling due, a tunnel still draining, a tunnel down, two tools in one city, a city that won't come free. Run it after changing `host/vpn.py`.

All four tunnels use the one NordVPN key, so NordVPN itself still sees all of it. NordVPN accepts at most five connections at once from one key: four are in use, and the fifth is what a reconnecting tunnel needs. NordVPN holds on to a session for a few minutes after it ends, so without that free connection, a reconnect waits that long. Gluetun's control server allows only reading a tunnel's state and exit address without a key (`gateway/gluetun-auth.toml`); reconnecting needs `VPN_CONTROL_KEY` from `.env`, which only the timer has, so code the model runs can't stop a tunnel or read its settings.

## The private exit

Some sites wall off every NordVPN address: a CAPTCHA on each page, a Cloudflare check that never passes, an order refused, or a sign-in that asks to confirm a new device every time the address changes. For those, the tools can go out through a server of your own instead (a VPS running WireGuard), whose single address such sites accept. `gateway/compose.private.yaml` adds it as a fifth tunnel, `tunnel-private` (`10.77.10.60`, `10.77.11.15` on `vpn-link`), when `PRIVATE_EXIT_PRIVATE_KEY` is set and the VPN is on.

It carries only the sites on its list, `gateway/state/private-exit/sites` on pollux, and each one with all its subdomains. Every tool's network reads the list every 5 s (`gateway/vpn-net.sh`): it looks those sites up through the private tunnel, and its dnsmasq puts the addresses it answers into an ipset. Each new connection to one of those addresses takes the private tunnel's mark instead of the NordVPN tunnel's. So search, page reading, and the models' terminal and browser all reach a listed site from the one address, and everything else still leaves through the rotating NordVPN exits. A change to the list restarts dnsmasq and looks each site up at once through both exits, so a browser that still has the old answer cached goes the new way too. Connections already open finish where they started.

The models change the list themselves, with three tools from the hub's lab tools (`hub/vpn.py`):

- `use_private_exit(site, reason)` adds a site. Its description tells the model to call it when a site walls it off (a CAPTCHA, a bot check, 403 or 429, "unusual activity", a new-device check) and before it signs in, orders, books or pays on a site, so the account always sees one steady address. Not for searching.
- `stop_private_exit(site)` takes a site off.
- `private_exit_sites()` lists them, and says whether the private exit is up.

In a chat on Auto, the approval judge lets `use_private_exit` through for a site the user's request needs, and asks first for any other (`gateway/approvals-policy.txt`). Only Open WebUI can change the list: the hub refuses writes that aren't JSON and writes that come from the tools' networks, since Playwright and SearXNG fetch pages from anywhere. It refuses names inside the home network, bare addresses, and shared suffixes such as `github.io` too. The list holds at most 100 sites.

The Private exit row on pollux's card in the hub shows its city and how many sites it carries; **Sites** opens the list, where you can add and remove them. Hover over the row for the list.

The kill switch holds: while the private tunnel is down, the listed sites can't be reached at all (the row turns red). They never fall back to NordVPN or the home connection. While the VPN is off, every site uses the home connection, and the list waits. The private exit never moves and is never the spare: `host/vpn.py rotate` leaves it alone.

Two things it can't do. A site's address may serve other sites too (a CDN), and those then go out through your server as well, for up to an hour after the last lookup. And it is your address, tied to the server you rent: keep anonymous browsing on NordVPN, and the list to sites that already know who you are.

### Set up the private exit

1. On your WireGuard server, make a peer for pollux. Don't reuse another device's file: two devices with one key knock each other off the tunnel. Its `AllowedIPs` must include `0.0.0.0/0`.
2. Copy the peer's file to your Mac (not into the repo), then from the Mac run `ssh pollux 'cd ~/binarystar && make private-exit' < pollux.conf`. It writes the keys, endpoint and address into pollux's `.env` (the `PRIVATE_EXIT_*` lines; IPv4 only; a host name is looked up once), then runs `make gateway hub`. It never prints a key.
3. Check the row on the hub, or `curl -s 10.77.10.60:8000/v1/publicip/ip` on pollux.

To use another server, run step 2 again with its file. To remove it, run `make private-exit ARGS=--remove` on pollux: the listed sites go back to NordVPN, and the list stays for next time.

## Configure NordVPN

To get the key, make an access token in NordVPN's dashboard (NordVPN → Manual setup). Then on pollux run `curl -s -u token:<access token> https://api.nordvpn.com/v1/users/services/credentials | python3 -c 'import json,sys; print(json.load(sys.stdin)["nordlynx_private_key"])'`, put the printed key in `.env` as `NORDVPN_PRIVATE_KEY`, add `VPN_CONTROL_KEY=` with the output of `openssl rand -hex 24`, and run `make gateway`.

The token is needed only for this step. `NORDVPN_COUNTRY` keeps the server in one country (for example `United States`); leave it empty for any country. Each tunnel keeps NordVPN's server list in its own volume (`gluetun`, `gluetun-read`, `gluetun-code`, `gluetun-4`) and fetches it again every day; the list built into its image goes stale, and a start then tries server after server that no longer exists (on 2026-12-10, 35 of 36, for four minutes).

Some search engines refuse VPN addresses: DuckDuckGo answers with a CAPTCHA, and Brave, Google's plain engine, Qwant, Yep and PrivacyWall turn them away. So `gateway/searxng/settings.yml` also turns on Bing, Yahoo and Mwmbl (a small non-profit index, at half weight), which answer through the VPN, and DuckDuckGo's official Instant Answer API (`ddg definitions`, a summary box for well-known things); with Google CSE that is four engines, about 30 to 50 results a query.

DuckDuckGo stays on for when the VPN is off. `docker logs searxng` shows which engines failed.

## Is the VPN on?

The chat page shows a badge in its bottom-right corner (on a phone, in the message box's top line, or wherever you drag it), updated every 15 s: `■ VPN · 3 EXITS · US` while the tools go out through NordVPN, a red `■ VPN OFF` while the switch is off (they use the home connection), and a red `■ VPN DOWN` while the switch is on but a tool's tunnel isn't up (the tool reaches nothing, and nothing leaves home). With the [private exit](#the-private-exit) set up it reads `■ VPN · 3 EXITS + PRIVATE · US`, and turns red with `PRIVATE DOWN` while that tunnel is down (its sites can't be reached). Hover over it, or tap it on a phone, for the private exit's city and how many sites it carries; an admin also sees which sites. It opens with the page, showing the last state that browser saw until the first check answers, and on a phone it is part of the message box's top line, after the model's chevron, so it moves with the box. With the chat page in Chinese (Settings → General → Language: 简体中文 or 繁體中文) it speaks Chinese: `■ VPN · 3 个出口 + 专属出口 · 美国`, `VPN 已关闭`, `VPN 未连接`.

Hover over it for what it means and which city each tool goes out from. It comes from `/api/binarystar/vpn`, a route for signed-in users that `gateway/open-webui/vpn_status.py` adds to Open WebUI, and `gateway/open-webui/brand/loader.js`, which Open WebUI loads on every page.

The hub's attention bar says the same when the VPN is off or down.

## Turning the VPN off and on

The VPN row on pollux's card in the hub shows the three exits' cities, and its **Turn off** / **Turn on** button switches the tools and Open WebUI's DNS between NordVPN and the home connection; it is on until you turn it off. An admin of the chat page has the same button on the badge (**Turn off** asks **Confirm off** first); it asks this box's hub to switch, and the badge says `VPN · SWITCHING OFF…` until the change has taken. Both say Switching for at least 15 seconds after a press, even though switching off is done in a second, so a quick second press can't land on the **Turn on** that replaces **Turn off** and switch straight back. On a phone or tablet, where nothing hovers, the badge is a single tag (`■ VPN`, red `VPN OFF` or `VPN DOWN`): tapping it opens a sheet with the state, the city each tool leaves from, what it means, and for an admin the switch (**Turn the VPN off** asks **Tap again** first), so the button no longer sits beside the message box on every screen.

Either button writes `on` or `off` to `gateway/state/vpn`, and a systemd path unit on pollux (`host/vpn.py`, installed once with `make vpn-switch`) restarts the three tools with or without the VPN. Open WebUI keeps running: its DNS server is the `resolver` container (`gateway/resolver.py`, `10.77.10.50`), which passes lookups through the page-reading tool's tunnel while the VPN is on (with no fallback) and to Docker's own resolver while it is off, so only the resolver restarts with the tools.

Chats carry on; web search, page reading and code pause for a few seconds when turning off and 10-30 s when turning on, while the tunnels connect. If a tool's tunnel isn't up within 90 s of turning it on, the tool stays stopped and the switch waits up to 15 minutes for all three, then starts them; they never start on the home connection while the switch is on (`journalctl -u bstar-vpn` shows what it did).

`make gateway` keeps whatever the switch says. To remove the VPN altogether, empty `NORDVPN_PRIVATE_KEY` and run `make gateway`.
