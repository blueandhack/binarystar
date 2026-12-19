---
title: "Binary Star commands for models and services"
description: "Look up the commands to inspect both nodes, start services, manage local models and run maintenance tasks. See where to run each command."
---

# Commands

Run commands from `~/binarystar` with the box’s own `.env` in place. `make help` lists the targets in that copy.

## Inspect

| Command | Where | Result |
| --- | --- | --- |
| `./host/status.py --watch` | Mac or either box | Refresh both boxes’ [status](../operations/status.md) every 30 seconds |
| `make check` | Either box | Check GPU limits, devices, link and Tailscale |
| `make status` | Either box | List loaded models |
| `make logs` | Either box | Follow the model server log |
| `./host/updates.py status` | Either box | Show [pending updates](../operations/updates.md) |
| `./ops/backup.sh status` | Pollux | Check [backup history](../operations/backups.md) |

## Apply changes

| Command | Where | Effect |
| --- | --- | --- |
| `make up` | Either box | Build images and start the model server, hub, fetcher and node metrics |
| `make restart` | Either box | Recreate the model server and unload models |
| `make hub` or `make fetcher` | Either box | Recreate the named service |
| `make password` | Either box | Set the [hub password](../architecture/access.md#signing-in) and sign out existing browsers on that box |
| `make webui` | Pollux | Start [Phase 1 chat](../start/one-box.md) directly against llama-swap |
| `make gateway` | Pollux | Build and apply the gateway and chat stack |
| `make key APP=<app>` | Pollux | Create a separate [app key](../guides/clients.md) |
| `make webui-models` | Pollux | Apply [chat settings](../guides/chat.md#applying-settings) and refresh models after the first sign-up |
| `make pi-terminal` | Pollux | Refresh [Pi’s models and key permissions](../guides/terminal.md#pi) |
| `make desktop-terminal` | Pollux | Apply [desktop settings](../guides/terminal.md#browser-and-desktop) |
| `make terminal-tools` | Pollux | Refresh the terminal’s [workspace tools guide](../guides/terminal.md#tools-and-databases) |
| `make node` | Either box | Start or update the [metrics exporters](../operations/monitoring.md#exporters) |
| `make monitor` | Pollux | Start or update [monitoring](../operations/monitoring.md) |
| `make backup` | Pollux | Back up Open WebUI and LiteLLM to the NAS |
| `make bench MODEL=<id>` | Serving box | Run the [benchmark](../knowledge/speed.md) |

## Install host services

Run these once where needed. `make up` starts the containers. These targets install separate systemd services, timers or path units. Use `systemctl list-timers 'bstar-*'` to check the schedules.

| Command | Where | Effect |
| --- | --- | --- |
| `make uplink` | Both | Install [cable detection and routing](../architecture/network.md) and briefly reset routes |
| `make firewall` | Both | Install and apply [firewall rules](../architecture/access.md) immediately |
| `make memory` | Both | Collect [model and container readings](../operations/status.md) every 15 seconds |
| `make updates` | Both | Schedule [update checks, model checks and scans](../operations/updates.md) |
| `make upgrades` | Both | Enable the hub’s [Upgrades list and actions](../operations/updates.md#upgrades) |
| `make autoupdate` | Both | Schedule nightly [Docker and Tailscale updates](../operations/updates.md#docker-and-tailscale) |
| `make cleanup` | Both | Schedule weekly [image cleanup](../operations/updates.md#old-images) |
| `make vpn-switch` | Pollux | Enable the [VPN switch and tunnel rotation](../guides/vpn.md#turning-the-vpn-off-and-on) |
| `sudo ./ops/backup.sh install` | Pollux | Schedule [nightly backups](../operations/backups.md) to the NAS |
