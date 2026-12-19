# Binary Star

Two MINISFORUM MS-S1 MAX machines serve local models through one OpenAI-compatible endpoint. **Pollux** hosts chat, the gateway, media generation and monitoring. **Castor** serves chat and coding models and leads inference when a model needs both machines.

[![Hub status with two requests running, GPU memory usage for each box and the latest NAS backup](assets/screenshots/status.webp)](assets/screenshots/status.webp)

*The [hub](guides/hub.md) with sample readings. Select a screenshot to enlarge it, then tap the image to zoom in.*

## Start here

| I want to… | Where to start |
| --- | --- |
| Build a lab | [Prepare the hardware](start/hardware.md) → [Run one box](start/one-box.md) → [Connect both](start/two-nodes.md) |
| Start a chat | [Choose a model](guides/choosing.md) · [Use chat and tools](guides/chat.md) · [See what temporary chats keep](guides/temporary-chats.md) |
| Work with code | [Connect an app](guides/clients.md) · [Use the models’ terminal](guides/terminal.md) · [Check tool permissions](guides/chat.md#tool-approvals) |
| Make something | [Generate or edit images](guides/images.md) · [Make a video with sound](guides/video.md) · [Make a song](guides/music.md) · [Export a reply](guides/chat.md#export-buttons) |
| Manage a running lab | [Open the hub](guides/hub.md) · [Get more models](guides/models.md) · [Set up monitoring](operations/monitoring.md) · [Review updates](operations/updates.md) |
| Run a larger model | [Check memory](architecture/memory.md) · [Use cluster mode](start/cluster.md) |
| Fix a problem | [Check status](operations/status.md) · [Troubleshoot](operations/troubleshooting.md) · [Restore a backup](operations/backups.md) |
| Look up a setting | [Commands](reference/commands.md) · [Endpoints](reference/endpoints.md) · [Configuration](reference/settings.md) |

## How requests reach a model

[![Open WebUI and API clients send requests to LiteLLM on pollux. LiteLLM routes to llama-swap locally or over the private 10 GbE link to castor.](assets/routing.svg)](assets/routing.svg)

In [two-node mode](start/two-nodes.md), each chat request runs on one box. Two Qwen4 IDs can use either box. Other IDs select a specific server. [Cluster mode](start/cluster.md) temporarily dedicates both boxes to the same model.

Open WebUI sends image, video and music jobs to services on pollux. See the [architecture overview](architecture/index.md) for routing, access and memory limits.

## Engineering notes

Browse [results by topic](knowledge/index.md), read [why the lab uses this design](knowledge/decisions.md), or [run a benchmark](knowledge/speed.md) with your own prompts. Measurements describe the hardware, models and versions tested on the dates shown. The deployed configuration can change between tests.
