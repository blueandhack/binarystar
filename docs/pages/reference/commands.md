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
| `make assistant-check` | Pollux | Check that [the Assistant works](../guides/assistant.md#upgrades-of-open-webui-and-open-terminal) with this Open WebUI and Open Terminal |
| `make test` | Either box | Run the offline tests. On a Mac, run the lines of the `test` target. |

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
| `make backup` | Pollux | Back up Open WebUI and LiteLLM to the NAS, once the [encryption key](../operations/backups.md#the-encryption-key) is set up |
| `make bench MODEL=<id>` | Serving box | Run the [benchmark](../knowledge/speed.md) |
| `make down` | Either box | Stop everything this repo started on that box |

## Connect accounts and services

Each command asks for what it needs, or reads it from standard input. Keys and tokens for Google, Plaid and GitHub stay encrypted with the box’s TPM.

| Command | Where | Effect |
| --- | --- | --- |
| `make gmail-client` | Pollux | Store the [Google OAuth client](../guides/assistant.md#once-your-google-oauth-client) that accounts connect Gmail with |
| `make gmail-logout` | Pollux | Revoke and delete every account’s Google access |
| `make plaid-client` | Pollux | Store the Plaid keys that accounts connect [banks](../guides/assistant.md#banks) with |
| `make plaid-logout` | Pollux | Remove every account’s banks |
| `make private-exit < pollux.conf` | Pollux | Set up the [private exit](../guides/vpn.md#the-private-exit). `ARGS=--remove` removes it. |
| `make github-token` | Both | Store the [token for the hub’s Approve button](../operations/updates.md#the-github-token-for-approve). `ARGS=--remove` deletes it. |

## Install host services

Run these once where needed. `make up` starts the containers. These targets install separate systemd services, timers or path units. Use `systemctl list-timers 'bstar-*'` to check the schedules.

| Command | Where | Effect |
| --- | --- | --- |
| `make uplink` | Both | Install [cable detection and routing](../architecture/network.md) and briefly reset routes |
| `make firewall` | Both | Install and apply [firewall rules](../architecture/access.md) immediately |
| `make egress` | Both | Count [what each app sends outside](../operations/monitoring.md#what-goes-outside) and block the ones that need nothing there |
| `make memory` | Both | Collect [model and container readings](../operations/status.md) every 15 seconds |
| `make updates` | Both | Schedule [update checks, model checks and scans](../operations/updates.md) |
| `make upgrades` | Both | Enable the hub’s [Upgrades list and actions](../operations/updates.md#upgrades) |
| `make autoupdate` | Both | Schedule nightly [Docker and Tailscale updates](../operations/updates.md#docker-and-tailscale) |
| `make cleanup` | Both | Schedule weekly [image cleanup](../operations/updates.md#old-images) |
| `make vpn-switch` | Pollux | Enable the [VPN switch and tunnel rotation](../guides/vpn.md#turning-the-vpn-off-and-on) |
| `make cluster-switch` | Both | Enable the hub’s [Cluster row](../start/cluster.md#deepseek-v41-flash) |
| `make strixfold` | castor | Build [StrixFold](../start/cluster.md#strixfold), DeepSeek's faster engine, about 20 minutes |
| `make cables` | Both | Addresses for the two USB4 cables that StrixFold uses |
| `make strix` | Both | Build [hyukudan’s engine](../start/cluster.md#hyukudans-engine), the slower alternative for DeepSeek, about 20 minutes |
| `sudo ./ops/backup.sh install` | Pollux | Schedule [nightly backups](../operations/backups.md) to the NAS |
