---
title: "Monitor local LLM requests in the Binary Star hub"
description: "Follow requests through Open WebUI, LiteLLM and llama-swap. Read tokens per second, compare GPU memory and check container health on both nodes."
---

# Using the hub

Open **http://pollux.local** or **http://castor.local** on the home network. Over Tailscale, use **http://pollux** or **http://castor**. [Set the password](../architecture/access.md#signing-in) on each box before signing in.

Start with **Attention** for problems. In **Readouts**, compare **Requests** with **Writing now** to see how many requests are running and how fast the boxes are generating tokens. **Last backup** shows when the last successful [NAS backup](../operations/backups.md) finished.

**GPU power** shows what the chips draw now and about what both boxes cost a month in electricity; each box's **Power cost** row has its share. The hub takes the last 30 days of the chip's power sensor from Prometheus (or what there is of them, scaled to 30 days), adds an estimate for the rest of the box, and prices each five minutes at the peak or off-peak price of `POWER_PRICES` in `.env`. Leave that empty for no cost. The rest of the box is about 20 W at idle and 40 W at full load; if you have a plug-in meter, correct `WALL_IDLE` and `WALL_PER_WATT` in `hub/cost.py`. Taxes and fixed charges are not counted.

[![Status showing one request per box, the combined writing speed and the last backup](../assets/screenshots/status.webp)](../assets/screenshots/status.webp)

*The screenshots use sample data. Here both boxes are writing and no requests are queued.*

## Follow a request

In **How it connects**, follow the moving lines from the browser through Open WebUI to LiteLLM. Apps and coding agents go straight to LiteLLM. From there, a request either stays on pollux or crosses the private link to castor. Pictures, music and video skip LiteLLM: Open WebUI (and, for video, the videos container) asks pollux's llama-swap directly, on its own line. Check **In memory** on the right to see which model is writing.

The chat page's helpers sit under Open WebUI. **Approvals** decides tool calls on Auto. The **Assistant** sorts mail through LiteLLM and reaches Gmail and web push over the home line, on the left.

[![Request paths from the browser and apps through LiteLLM to llama-swap and loaded models on pollux and castor, with the chat tools' tunnels, the private exit, the Assistant and Approvals](../assets/screenshots/network.webp)](../assets/screenshots/network.webp)

Use **Full screen** in the hub to expand the diagram. Search, page reading and code each run in a network of their own. When the [VPN](vpn.md) is on, each sends out through one of the four Gluetun tunnels in the **Tunnels** box (it lists which tool each tunnel carries, and which is the spare), and each tunnel has its own line up to NordVPN. The [private exit](vpn.md#the-private-exit), a fifth tunnel to your own server for the sites on its list, is the Tunnels box's last row (`private`: how many sites it carries and where it leaves, or `not set up`), with its own line up to the **Private exit** box beside NordVPN.

## Live measurements

Each service's version sits on its box's top edge, like a revision mark (a tunnel's tools on their own): what `host/updates.py` learned from the service in the last hour, llama-swap's and Halogen's from the box's versions, cluster mode's from llama.cpp, or the commit of StrixFold or strix-halo-engine while cluster mode runs DeepSeek on it. The hub reads two things live, every few seconds: the bytes through each container's network (its veth on the host, which `host/memory.py` names), and the requests llama-swap is passing to a model, from its event stream, whatever the engine.

While a model writes, the hub also reads its engine's own count of the tokens written so far, every second (llama.cpp's and Halogen's `/slots`), so the speed shown for each model, each box and in Writing now is the speed this second, not Prometheus' minute-long average; with it come the tokens written so far, and while a prompt is read, how many of its tokens have been read, how fast and how many came from the prompt cache (the engines don't say how long a prompt is, so no share of it); the page then refreshes every second (every 3 s otherwise).

In cluster mode castor's hub reads the same from StrixFold on :8081, every second (since 2026-12-30): the speed over the last 2 seconds, all its chats together, the tokens written so far, and how fast it reads a prompt. Between replies the model's row shows the speed of the last one. The other cluster engines have no such count, nor do image and video models, so theirs still come from Prometheus. The hub also serves these counts at `/metrics` (only to the boxes and their containers), which Prometheus collects every 2 s (job `hub`), so Grafana's Writing now and Tokens per second show the last seconds too; the dashboard refreshes every 5 s.

So the chat page's line moves while a browser uses it, a tunnel's while its tool fetches and a box's while it answers, faster the more bytes it carries, and each stops within seconds. Open WebUI and apps both reach LiteLLM; while both are busy at once, the apps line moves only when LiteLLM carries clearly more than Open WebUI does.

## Status, Connect, Containers, Upkeep and Assistant

All five views use the same live data. The top bar switches between **Status** (what needs attention, the readouts, the diagram and each box's GPU memory, power, drive, downloads and updates), **Connect**, **Containers**, **Upkeep** and **Assistant**.

Containers lists every container on both boxes, running or stopped, with its image and version, state and health, uptime, restarts, CPU and RAM, and whether a newer image or a vulnerability fix waits (a crashed, restarting or unhealthy container is also listed under Attention); Connect has every model with its id, context, speed and a copyable curl, Python or agent setting, and every endpoint with who can reach it and its login; Upkeep has updates, vulnerabilities and versions side by side, the upgrades waiting, and the commands worth remembering; Assistant has one line per chat page account (its Gmail, phones, reminders, watcher, memories, Morning brief and [daily check](assistant.md#the-daily-check), as states and counts), the Google setup with a **Check now**, and a **Disconnect** that revokes an account's Gmail (see [the assistant](assistant.md#accounts)).

Attention shows on every page, and an item whose detail is on another page links to it. In cluster mode both boxes' llama-swap is stopped on purpose, so it reads *off* under Connect and isn't counted as a problem; at any other time a stopped one is.

## Window sizes

On a phone or tablet (under 980 px) nothing is left out: the diagram is redrawn in one column, each model and endpoint row stacks its fields, each container takes three short lines, and the Services line shows every container when you tap it (on any screen). On a computer the diagram is sized to the window's height, so the whole of it fits on one screen; it shrinks for a short window, but never below 0.72 of its size (792 px tall), where its smallest labels are still readable.

On a large screen (1800 px and wider) the page widens to 1760 px (2200 px from 2400 px): the diagram and the two boxes sit side by side (the boxes take whatever width the diagram doesn't need), and the containers split into two halves; the Models page goes into two columns, Download and Library on the left, the Guide, Downloads and drives on the right.

## Services

The hub combines live readings with [Prometheus on pollux](../operations/monitoring.md). Run [`make memory`](../operations/status.md#what-each-model-and-service-costs-in-memory) on each box for container details and network activity. The hub on pollux also exposes [read-only chat tools](chat.md#lab-tools) at `/mcp`. A bar at the top switches between this status page and the Models page (`/models/`, see [Getting more models](models.md)), which the hub serves too, and both ask for the box's password (see [Signing in](../architecture/access.md#signing-in)). The hub (`hub/`, a package; its page in `hub/page/`) runs on port 80 on both boxes and starts with `make up`; `make hub` restarts it.

## Changing it

The hub is the package `hub/`, run as `python3 -m hub`. Its `__init__.py` lists the modules in layers: `base` (this box and the other, the snapshot, `to_peer()`), `signin`, `live`, then one module per feature with its button (`models`, `vpn`, `assistant`, `cluster`, `upgrades`), then `prom`, `cost` (the Power cost row), `box` (this box's facts and the status the page draws), `mcp`, `pages` and `server`. A module imports only from the layers above it.

The page itself is `hub/page/`: `hub.html` with its style (`hub.css`) and script (`hub.js`), which the hub inlines when it starts, so the page still comes in one request with the status already in it. `login.html` is the sign-in page.

The hub and the Models page log only what goes wrong: each 5xx they answer is a line in `docker logs hub` or `docker logs fetcher` (what was asked, without its query, and why), with a traceback for an unexpected error.

To add a button:

1. Write its function in its feature's module. When the other box has the thing it changes, pass the click on with `to_peer()`. After a change on this box, call `refresh()` so the page's next status shows it.
2. Add a line to `BUTTONS` in `server.py`.
3. Add a test in `hub/test_hub.py`.

`make test` runs the hub's tests (on a Mac: `python3 -m unittest hub.test_hub` from `~/binarystar`). They start the hub's server on a free port, with a fake hub for the other box, and refuse every other URL, so they never touch a box's real services even when run on one.

To deploy, copy the folder (`git archive HEAD hub | ssh castor 'cd ~/binarystar && tar -xf -'`, then the same for pollux), then run `make hub` on each box.

