---
title: "Binary Star services and repository layout"
description: "Find the code and configuration for llama-swap, LiteLLM, Open WebUI, the hub and monitoring. See which services run on each node."
---

# Repository layout

| Path | What it is | Runs on |
| --- | --- | --- |
| `host/` | [Phase 0](../start/hardware.md) setup: kernel GPU-memory limits, device access, Docker, Tailscale, private link, and the login welcome (`motd.py`) | both |
| `llm/` | Model server: kyuz0's Strix Halo llama.cpp image plus llama-swap and Loom, on `:8080` | both |
| `llm/halogen/` | `halogen-ctl`, which starts Halogen, Gufo and ComfyUI containers for llama-swap (see [Engines](../knowledge/engines.md)) | both |
| `llm/config/` | Which models each box serves: `phase1.yaml`, `castor.yaml`, `pollux.yaml` | both |
| `models/pull.sh` | [Download presets](../start/two-nodes.md#model-downloads) for starter models, engines and media | both |
| `hub/` | The hub on port 80 (a package, `python3 -m hub`: its `__init__.py` lists the modules; the page in `hub/page/`): every service, its address and status; serves the Models page at `/models/`, behind one password per box (`make password`) | both |
| `hub/test_hub.py` | The hub's offline tests (`make test`) | both |
| `models/fetcher/` | The Models page (`python3 -m fetcher`; the page itself in `page/`), which the hub serves at `/models/`: the model library (NAS and both boxes, with model cards), downloads from any Hugging Face link, and on each box's card what its models are doing this second (writing, with the speed and tokens so far, or reading a prompt), from the hub's `/api/live`. It runs on `:8090`, which answers only the hub and the other box | both |
| `models/test_fetcher.py` | The Models page's offline tests (`make test`) | both |
| `models/nas.sh` | Copies models to and from the Synology NAS | both |
| `host/uplink.sh` | Finds which port has the link and which the router, on any port, and shares a router cable between the boxes (`make uplink`) | both |
| `host/firewall.sh` | [Access rules](access.md) for the home network, private link, containers and Tailscale (`make firewall`) | both |
| `host/egress.py` | Counts what each app [sends outside](../operations/monitoring.md#what-goes-outside) and blocks the ones that need nothing there (`make egress`) | both |
| `host/test_egress.py` | `host/egress.py`'s offline tests (`make test`) | both |
| `host/zram.sh` | Swap in compressed RAM (zram) instead of a swap file on disk | both |
| `host/updates.py` | Hourly check for Ubuntu, firmware and image updates and version drift, weekly Trivy vulnerability scan; Grafana and the hub show the results (`make updates`) | both |
| `host/upgrades/` | The hub's Upgrades list (a package, run as `python3 host/upgrades`; its `__init__.py` lists the modules): every upgrade waiting (newer image builds, Renovate's version updates, merged changes not deployed), a verdict from the release notes and the local helper model, and the Upgrade and Deploy buttons, which roll back by themselves (`make upgrades`) | both |
| `host/test_upgrades.py` | `host/upgrades/`'s offline tests (`make test`) | both |
| `host/autoupdate.py` | [Nightly Docker and Tailscale updates](../operations/updates.md#docker-and-tailscale) when both hosts are idle | both |
| `host/vpn.py` | [VPN switching and tunnel rotation](../guides/vpn.md) for chat tools | pollux |
| `host/test_vpn.py` | `host/vpn.py`'s offline tests (`make test`): the switch, the tunnels' moves, the private exit's file | both |
| `host/cluster.py` | The hub's Cluster row: [DeepSeek cluster mode](../start/cluster.md#deepseek-v41-flash) on or off, and the boxes' own models after a reboot | both |
| `host/test_cluster.py` | `host/cluster.py`'s offline tests (`make test`): starting and stopping each box's half, failures, the boot check | both |
| `host/test_plaid.py` | `host/plaid.py`'s offline tests (`make test`) | both |
| `host/cleanup.py` | Weekly: removes the images no container uses and no compose file, Dockerfile or `.env` pin names any more, the ones each pull and rebuild leaves behind (`make cleanup`), and the build cache beyond the box's limit | both |
| `host/test_cleanup.py` | `host/cleanup.py`'s offline tests (`make test`): the build cache limit | both |
| `host/memory.py` | Every 15 s: GPU memory each loaded model holds, and every container's state, health, uptime, restarts, CPU and RAM, for the hub (`make memory`) | both |
| `host/status.py` | One command that shows everything: boxes, loaded models, downloads, NAS copies, jobs | Mac or either box |
| `gateway/` | LiteLLM gateway (`:4000`, per-app keys, usage logs) and Open WebUI (`:3000`) | pollux |
| `gateway/webui-models.py` | Applies the [chat menu](../guides/choosing.md), tools and media connections | pollux |
| `gateway/open-webui/` | [Temporary chats](../guides/temporary-chats.md), file handling, progress, exports and browser controls | pollux |
| `gateway/approvals.py` | [Tool approval decisions](../guides/chat.md#tool-approvals) in Auto mode | pollux |
| `gateway/assistant-check.py` | [Does the Assistant still work](../guides/assistant.md#upgrades-of-open-webui-and-open-terminal) with this Open WebUI and Open Terminal; upgrades run it before and after (`make assistant-check`) | pollux |
| `gateway/comfyui/` and `llm/comfyui/` | [Image workflows](../guides/images.md) and the engine that runs them | pollux |
| `gateway/videos.py` | [Video jobs](../guides/video.md) and MP4 conversion | pollux |
| `gateway/test_videos.py` | The video bridge's offline tests (`make test`) | pollux |
| `gateway/stt/` | [Speech to text](../guides/chat.md#voice-and-https) for the chat page, on the CPU | pollux |
| `gateway/compose.vpn.yaml` and `gateway/compose.private.yaml` | The [VPN tunnels](../guides/vpn.md) and the private exit, added to the gateway when they are set up | pollux |
| `gateway/assistant/` | The [Assistant's](../guides/assistant.md) tools (a package: a module per feature; its `__init__.py` lists them by layer), its watcher, and the push to the chat page's app | pollux |
| `gateway/test_assistant.py` | The Assistant's offline tests (`make test`) | pollux |
| `gateway/filereader.py` | Reads an email attachment as text or fresh pictures for the assistant, in a container with no network, after ClamAV has scanned it ([Attachments](../guides/assistant.md#attachments)) | pollux |
| `host/gmail.py` | Each account's [Gmail access](../guides/assistant.md#connect-gmail) for its Assistant, to read and to save drafts (Connect, Disconnect in the chat page's Settings), kept encrypted with the TPM, and the token timer | pollux |
| `host/plaid.py` | Each account's [banks](../guides/assistant.md#banks) for its Assistant, read-only through Plaid (Connect, Remove in the chat page's Settings), the keys and tokens kept encrypted with the TPM, and the reading timer | pollux |
| `cluster/` | [Phase 3](../start/cluster.md): one huge model split across both boxes, on castor `:8081`: DeepSeek on StrixFold (`cluster/strixfold/`) or the Strix Halo engine (`cluster/strix/`), the others over llama.cpp RPC | both |
| `cluster/cables.sh` | Addresses for the two [USB4 cables](../start/cluster.md#strixfold) between the boxes (`make cables`) | both |
| `ops/` | node_exporter on both, Prometheus (`:9090`) and Grafana (`:3001`) on pollux. `ops/grafana/dashboard.py` writes the [dashboard pages](../operations/monitoring.md#dashboard-and-image) | both / pollux |
| `ops/backup.sh` | [Nightly backups](../operations/backups.md) of Open WebUI and LiteLLM, encrypted before they reach the NAS | pollux |
| `board/` | The SD card image for a [Banana Pi BPI-R3 on trial](../operations/banana-pi.md): its settings in `files/`, built by `make-image.sh` | Mac or Linux, for the board |
| `docs/` | Public homepage in `home/`, handbook in `pages/`, navigation in `zensical.toml` and strict build in `build.py` | local or GitHub Actions |
| `bench/` | Speed test of a model against your own prompts | anywhere |
| `shelf/` | OpenSCAD source, printable parts and assembly guide for the [two-tier shelf](../start/hardware.md#optional-desktop-shelf) | |
| `assets/logo/` | The logo as SVG: mark, lockups for light and dark backgrounds, favicon, and each box's own mark (`pollux-*.svg`: the disc split by the ring; `castor-*.svg`: the ring holding the sliver). `*-small-*` is drawn heavier for 32 px and below; `terminal/` holds the marks as terminal art; `animated/` the intro animation (pollux and castor orbit and lock into the Eclipse), once or looping, whose opening also plays in the hub's and Models page's headers; `model-icons/` each box's mark on a dark tile, 256 px (the chat page's own, with no background, are in `gateway/open-webui/brand/model-icons/`); `variants/` the eclipse, castor and pollux as SVG and PNG with no background (in colour for light or dark backgrounds, black, white) and on a rounded tile in the six home-screen colourings, written by `make_variants.py` | |
