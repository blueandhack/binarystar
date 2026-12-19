---
title: "Open WebUI, LiteLLM and llama-swap endpoints"
description: "Look up local service URLs, ports and login requirements for chat, model APIs, the hub and monitoring on the home network and Tailscale."
---

# Endpoints

These addresses use the Tailscale names of the two machines. On the home network, start with `http://pollux.local` or `http://castor.local`. See [access rules](../architecture/access.md) before changing how you connect.

| Service | Address | Access |
| --- | --- | --- |
| [Hub](../guides/hub.md) | `http://pollux/` or `http://castor/` | Password for that box |
| [Model library](../guides/models.md) | `/models/` on either hub | Same login as the hub |
| [Chat](../guides/chat.md) | `http://pollux:3000` | Open WebUI account |
| [LiteLLM](../guides/clients.md) | `http://pollux:4000/v1` | App key, Phase 2 onward |
| Direct model server | `http://<box>:8080/v1` | Tailscale or private link, no key |
| [Cluster](../start/cluster.md) | `http://castor:8081/v1` | Tailscale or private link during cluster mode. Apps can also use `cluster` through LiteLLM. |
| [Grafana](../operations/monitoring.md) | `http://pollux:3001` | Grafana login |
| Node metrics | `http://<box>:9100/metrics` | Tailscale or private link |
| Prometheus | `http://pollux:9090` | Tailscale or private link |
| [Push (ntfy)](../guides/assistant.md#notifications-on-your-phone) | `http://pollux:2586` | Tailscale, with the phone's ntfy login (`make ntfy-phone`) |

For [voice input](../guides/chat.md#voice-and-https), use the HTTPS address printed by Tailscale Serve. Open WebUI uses separate internal connections for [images](../guides/images.md) and [video](../guides/video.md). These models have no routes in `gateway/litellm.yaml`.

Use **Connect** in the hub for examples with the exact model IDs. A browser reaches the model library through the hub. Port `8090` is reserved for the hub and peer fetcher.
