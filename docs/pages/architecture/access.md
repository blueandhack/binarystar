---
title: "Firewall and sign-in for a local AI server"
description: "Check which lab services are reachable from the LAN, Tailscale and the direct link. Set the hub password and review access to chat and model APIs."
---

# Firewall and sign-in

## Firewall

`host/firewall.sh` (the `bstar-firewall` service, `make firewall` once on each box) loads its own nftables table at boot. llama-swap, Prometheus and node-exporter have no login, so they answer only over Tailscale (`http://castor:8080`) and the link; the fetcher (`:8090`) answers only the hub and the other box.

From the home network, ssh and the pages with their own login (the hub with the Models page, `http://castor.local/`; Open WebUI, Grafana, LiteLLM) get in, plus ping, DHCP, mDNS and Tailscale's direct connections; a `.local` hub links the others by their Tailscale name.

It filters before Docker's port forwarding, so published container ports are covered too (ufw can't do that), and it leaves the traffic pollux routes for castor alone.

```bash
sudo ./host/firewall.sh status          # on or off, and how much it dropped
journalctl -k -g bstar-fw               # what it dropped (at most 6 a minute)
sudo ./host/firewall.sh uninstall       # everything open again
```

To open a port to the home network, add it to `LAN_TCP` in the script and run `make firewall` again.

It guards what comes in. `host/egress.py` guards what goes out: [What goes outside](../operations/monitoring.md#what-goes-outside).

## Signing in

The hub and its Models page ask for a password, one per box. Set it on each box (it asks twice, then restarts the hub):

```bash
make password
```

Only its PBKDF2 hash is kept, as `HUB_PASSWORD_HASH` in `.env`. Until one is set, the hub shows only the sign-in page and nobody gets in. A browser stays signed in to that box for 30 days; running `make password` again signs every browser out. After five wrong passwords from one address, each next try waits longer, up to 15 minutes. Over Tailscale the password travels encrypted; on the home network it goes as plain HTTP, as Open WebUI's sign-in does.

Machines get in without it, each only where it needs to: the other box's hub over the link (its status, and the Load, Unload, VPN and Upgrades buttons it passes on), this box's containers to `/mcp` (the chat page's lab tools, read-only), and Open WebUI's VPN badge, which sends the key the hub keeps in `gateway/state/hub-key`. The fetcher on `:8090` answers only the hub and the other box's fetcher, and sends a browser that opens it directly to `/models/` on the hub.

## Other sites and the chat page

A page on another site, open in the same browser, must not read what the chat page shows a signed-in person. Open WebUI's default lets any site do it (`CORS_ALLOW_ORIGIN` `*`, and its live connection took any origin). So:

- `CORS_ALLOW_ORIGIN` in `gateway/compose.yaml` names one harmless address, `http://pollux:3000`. No other site calls the chat page's API, and the page's own requests are same-origin, so they don't use the list. A foreign page gets no CORS answer.
- The live connection (Socket.IO, which streams replies) takes any address whose host is the one the page was loaded from (the HTTPS Tailscale name, `pollux:3000`, `pollux.local:3000`) and refuses other sites (`gateway/open-webui/patch.py`). A new address to open the chat page at needs nothing.

[The Assistant's check](../guides/assistant.md#upgrades-of-open-webui-and-open-terminal) tries both from a made-up site, so an upgrade that opens them again is rolled back.

