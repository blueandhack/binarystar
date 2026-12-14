# Binary Star

Two MINISFORUM MS-S1 MAX machines serve local models through one OpenAI-compatible endpoint. **Pollux** runs the gateway, chat and monitoring. **Castor** runs models alongside pollux and leads inference when a model needs both machines.

## Start here

| I want to… | Where to start |
| --- | --- |
| Build a lab | [Prepare the hardware](start/hardware.md) → [Run one box](start/one-box.md) → [Connect both](start/two-nodes.md) |
| Use an existing lab | [Open the hub](guides/hub.md) · [Choose a model](guides/choosing.md) · [Connect an app](guides/clients.md) |
| Run a larger model | [Check memory](architecture/memory.md) · [Use cluster mode](start/cluster.md) |
| Fix a problem | [Check status](operations/status.md) · [Troubleshoot](operations/troubleshooting.md) · [Restore a backup](operations/backups.md) |
| Look up a setting | [Commands](reference/commands.md) · [Endpoints](reference/endpoints.md) · [Configuration](reference/settings.md) |

## How requests reach a model

![Open WebUI and API clients send requests to LiteLLM on pollux. LiteLLM routes to llama-swap locally or over the private 10 GbE link to castor.](assets/routing.svg)

In normal operation, one box answers each request. [Cluster mode](start/cluster.md) temporarily dedicates both boxes to the same model. The [repository map](architecture/layout.md) shows where the services live.

## Engineering notes

Read [why the lab uses this design](knowledge/decisions.md), compare [engine measurements](knowledge/engines.md), or [run a benchmark](knowledge/speed.md) with your own prompts. Measurements describe the hardware, models and versions tested on the dates shown. The deployed configuration can change between tests.
