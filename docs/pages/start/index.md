---
title: "Build a local AI lab on one or two MS-S1 MAX PCs"
description: "Set up one MINISFORUM MS-S1 MAX for local chat, then add a second node for model routing, cluster inference and monitoring."
keywords: ["MINISFORUM MS-S1 MAX", "local AI server", "two-node inference"]
---

# Build a local AI server on the MS-S1 MAX {#get-started}

Start with pollux. You can try chat on one machine before setting up castor.

1. [Prepare the hardware and OS](hardware.md). Back up the target drive before booting the USB installer, then check that the GPU and network are ready.
2. [Run one box](one-box.md). Install the first models on pollux and send a message in Open WebUI.
3. [Connect both boxes](two-nodes.md). Add castor, check the private link and set up LiteLLM so apps can use one endpoint.

For models that need both machines, [try cluster mode](cluster.md). Both boxes can serve separate requests in normal use. You can [set up monitoring](../operations/monitoring.md) without switching to cluster mode.
