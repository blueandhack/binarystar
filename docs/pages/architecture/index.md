---
title: "How a two-node local LLM server works"
description: "Trace a chat request from Open WebUI or an API client through LiteLLM to llama-swap. Explore the network, access rules and memory pools."
---

# Architecture

In [two-node mode](../start/two-nodes.md), Open WebUI and API clients send chat requests to LiteLLM on pollux. LiteLLM picks a box that serves the requested model. Each box runs its own llama-swap instance.

[![Chat requests go through LiteLLM to pollux or across the private link to castor.](../assets/routing.svg)](../assets/routing.svg)

- [Network and failover](network.md) explains how the boxes identify the private link and share an internet connection.
- [Firewall and sign-in](access.md) lists the services you can reach from each network, the credentials they require, and what guards outgoing traffic.
- [Sharing memory](memory.md) explains which models can stay loaded together and when a model has to unload.
- [Repository layout](layout.md) maps each service to its source and configuration files.
