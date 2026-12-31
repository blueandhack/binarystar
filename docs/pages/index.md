---
title: "Local LLM lab handbook for the MINISFORUM MS-S1 MAX"
description: "Build a local AI server with AMD Ryzen AI Max+ 395 mini PCs. Set up Open WebUI and LiteLLM, choose models and compare single-node and cluster benchmarks."
keywords: ["MINISFORUM MS-S1 MAX", "AMD Ryzen AI Max+ 395", "Open WebUI", "LiteLLM", "local LLM server"]
---

# Binary Star local LLM handbook {#binary-star}

Binary Star runs local LLMs on two [MINISFORUM MS-S1 MAX mini PCs](start/hardware.md). Each has an AMD Ryzen AI Max+ 395 processor, Radeon 8060S graphics and 128 GB of unified memory.

**Pollux** hosts Open WebUI, the LiteLLM gateway, media generation and monitoring. Both machines serve [Qwen4 35B](guides/choosing.md) through one OpenAI-compatible endpoint. **Castor** leads [cluster inference](start/cluster.md) for larger models such as DeepSeek V4.1 Flash.

[![Hub status with two requests running, GPU memory usage for each box and the latest NAS backup](assets/screenshots/status.webp)](assets/screenshots/status.webp)

*The [hub](guides/hub.md) with sample readings. Select a screenshot to enlarge it, then tap the image to zoom in.*

## Start here

| I want to… | Where to start |
| --- | --- |
| Build a lab | [Prepare the hardware](start/hardware.md) → [Run one box](start/one-box.md) → [Connect both](start/two-nodes.md) |
| Start a chat | [Choose a model](guides/choosing.md) · [Use chat and tools](guides/chat.md) · [See what temporary chats keep](guides/temporary-chats.md) |
| Find a model’s source | [Model credits, checkpoints and adapters](reference/model-credits.md) |
| Organize your day | [Connect Gmail and Calendar to the Assistant](guides/assistant.md#set-it-up) · [Get a morning brief](guides/assistant.md#the-morning-brief) · [Connect a bank](guides/assistant.md#banks) |
| Work with code | [Connect an app](guides/clients.md) · [Use the models’ terminal](guides/terminal.md) · [Check tool permissions](guides/chat.md#tool-approvals) |
| Make something | [Generate or edit images](guides/images.md) · [Make a video](guides/video.md) · [Make a song](guides/music.md) · [Export a reply](guides/chat.md#export-buttons) |
| Manage a running lab | [Open the hub](guides/hub.md) · [Get more models](guides/models.md) · [Set up monitoring](operations/monitoring.md) · [See what leaves the lab](operations/monitoring.md#what-goes-outside) · [Review updates](operations/updates.md) |
| Run a larger model | [Check memory](architecture/memory.md) · [Use cluster mode](start/cluster.md) |
| Fix a problem | [Check status](operations/status.md) · [Troubleshoot](operations/troubleshooting.md) · [Restore a backup](operations/backups.md) |
| Look up a setting | [Commands](reference/commands.md) · [Endpoints](reference/endpoints.md) · [Configuration](reference/settings.md) |

## How requests reach a model

[![Open WebUI and API clients send requests to LiteLLM on pollux. LiteLLM routes to llama-swap locally or over the private 10 GbE link to castor.](assets/routing.svg)](assets/routing.svg)

In [two-node mode](start/two-nodes.md), each chat request runs on one box. Three [shared Qwen4 IDs](guides/choosing.md#which-box-answers) can use either box. Other IDs select a specific server. [Cluster mode](start/cluster.md) temporarily dedicates both boxes to the same model. While it runs DeepSeek, requests for Everyday go to DeepSeek too.

Open WebUI sends image, video and music jobs to services on pollux. See the [architecture overview](architecture/index.md) for routing, access and memory limits.

## Engineering notes

Compare [Qwen4 inference engines](knowledge/engines.md) on a single Strix Halo node or [DeepSeek V4.1 Flash](knowledge/deepseek.md) across both. Browse [results by topic](knowledge/index.md), read [why the lab uses this design](knowledge/decisions.md), or [run a benchmark](knowledge/speed.md) with your own prompts. Measurements describe the hardware, models and versions tested on the dates shown. The deployed configuration can change between tests.
