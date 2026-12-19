---
title: "Troubleshoot Open WebUI and local model servers"
description: "Diagnose missing models, slow startup, interrupted replies, GPU memory pressure and routing problems on a two-node LiteLLM installation."
---

# Troubleshooting

Start with `./host/status.py` from the Mac or either box. Check whether one host, one service or a single model is affected. The hub’s **Attention** list links to the affected service when more detail is available.

## The hub opens but I cannot sign in

Each box has its own password. An empty `HUB_PASSWORD_HASH` leaves sign-in disabled. [Set the password](../architecture/access.md#signing-in) on the affected box. This signs existing browsers out.

## A model is missing or slow to start

1. Check the [model library](../guides/models.md) for the weight files on the serving box.
2. Check the hub’s **Connect** page for the exact ID. The [chat menu](../guides/choosing.md) shows only a subset.
3. Compare the local model list with the [gateway response](../guides/clients.md#check-the-gateway). After changing `gateway/litellm.yaml`, run `make gateway` on pollux.
4. Watch `make logs` on the serving box. A request may wait for another model to finish before the [memory pool](../architecture/memory.md) can accommodate it.

## Chat still uses the first box

Open WebUI persists its first connection. Check [the Phase 1 transition](../start/two-nodes.md#switch-open-webui-from-phase-1) and check the saved URL and key. Keep the existing volume.

## A chat model works only sometimes

For [shared Qwen4 IDs](../guides/choosing.md#which-box-answers), check the files on both boxes. A second request can reach pollux while castor is busy. The stock weights in the download presets do not supply [Swift-Qwen4](../start/two-nodes.md#model-downloads). Check each host’s `make logs` and test the explicit `-pollux` ID to isolate that copy.

## Chat has no tools or friendly model names

Create the first Open WebUI account and run `make webui-models` on pollux. Check its output for an unreachable model server. If a media picker opens but a job fails, check the separate [image](../guides/images.md#model-loading-and-downloads) and [video](../guides/video.md) downloads.

## NAS metrics disappeared

Check `./host/uplink.sh` on each box, then [the NFS mount](storage.md). The NAS exporter can wait on a stalled mount while other metrics continue to update. Once the NAS responds, check [exporter recovery](monitoring.md#exporters).

## A model or GPU fills memory

Run `make check` on that host and compare the TTM limit with [host setup](../start/hardware.md#checks). For Halogen, include locked weights when [measuring memory](../architecture/memory.md#measuring-memory). For an oversized model, check the [cluster measurements](../start/cluster.md#measured-performance) before loading it.

## A reply stops mid-sentence

A model on llama.cpp (the `${server}` line in `llm/config/<box>.yaml`) stops a reply at 65,536 tokens unless the request asks for another `max_tokens`. The chat page then shows the reply cut short, with **Continue Response**. No real reply has come near it: the longest in LiteLLM's records is 30,973 tokens, and the cap is there for a model that loops (a replayed request to No refusals Flash-Next ran to 256,000 tokens in 15 minutes before it, 2026-12-15). Halogen models have no such cap. To change it, edit `-n` in that line on each box, copying the file while the box is idle.
