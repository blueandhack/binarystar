---
title: "Configure Binary Star and llama-swap models"
description: "Find environment settings, model capabilities and configuration files for the two nodes. See how to apply changes to the running services."
---

# Configuration

Copy [`.env.example`](https://github.com/blueandhack/binarystar/blob/main/.env.example) to `.env` on a new box. Keep existing installations’ files in place. Make and Docker Compose both read the file. Put comments on separate lines.

| Setting | Where to change it | Apply the change |
| --- | --- | --- |
| Box and model set | `NODE`, `LLM_CONFIG`, `MODELS_DIR` on the box | [Start the services](../start/two-nodes.md) with `make up` |
| Hub sign-in | `make password` on each box | The command writes the hash and restarts the hub |
| Model definitions | `llm/config/<box>.yaml` | The watch process reloads the file and unloads models. Copy changes while idle. |
| App routing | `gateway/litellm.yaml` | `make gateway` on pollux |
| Open WebUI’s gateway key | `OPENWEBUI_LITELLM_KEY` on pollux | Run `make gateway` and check the [saved connection](../start/two-nodes.md#switch-open-webui-from-phase-1) |
| Search and code tools | `SEARXNG_SECRET`, `JUPYTER_TOKEN`, `OPEN_TERMINAL_API_KEY` on pollux | `make gateway` |
| The Assistant’s key | `ASSISTANT_KEY` on pollux | `make gateway` |
| Google and Plaid access for the Assistant | `make gmail-client` and `make plaid-client` on pollux, kept encrypted outside `.env` | Each account then connects its own [Gmail](../guides/assistant.md#connect-gmail) and [banks](../guides/assistant.md#banks) |
| Electricity prices | `POWER_PRICES`, `POWER_PEAK`, `POWER_SUMMER` on both boxes | `make hub` updates the [Power cost row](../guides/hub.md) |
| NAS backup folder and retention | `BACKUP_DIR`, `BACKUP_KEEP` on pollux | Read on the next [backup](../operations/backups.md) |
| Backup encryption key | `./ops/backup.sh key` on pollux, run once from your computer | The next backup uses it. [Keep the private key](../operations/backups.md#the-encryption-key) off the boxes. |
| Chat and app secrets | `WEBUI_SECRET_KEY`, `LITELLM_MASTER_KEY` on pollux | `make gateway` |
| Database and dashboard passwords | `POSTGRES_PASSWORD`, `GRAFANA_ADMIN_PASSWORD` | Follow [password rotation](../operations/monitoring.md#changing-passwords) for an existing installation |
| Alerts | `ALERT_EMAIL` and `SMTP_*` on pollux | `make monitor` and [test delivery](../operations/monitoring.md#email-alerts) |
| Model archive | `NAS_HOST` and the NFS mount on both boxes | Follow the [mount procedure](../operations/storage.md#configure-the-mount) |
| DeepSeek’s engine in cluster mode | `CLUSTER_ENGINE`, the same on both boxes. `STRIXFOLD_*` and `STRIX_*` pin each engine’s version. | Switch [cluster mode](../start/cluster.md#deepseek-v41-flash) off first. The change counts the next time it is turned on. |
| Tool traffic | `NORDVPN_PRIVATE_KEY`, `NORDVPN_COUNTRY`, `VPN_CONTROL_KEY` on pollux | Follow the [VPN guide](../guides/vpn.md) |
| Private exit for walled sites | `PRIVATE_EXIT_*` on pollux, written by `make private-exit < pollux.conf` | The command restarts the gateway and hub ([private exit](../guides/vpn.md#the-private-exit)) |

Generate each secret separately. For example, `openssl rand -hex 32` produces a random value. Keep real addresses, keys, credentials and hashes off the public repository. The GitHub token for upgrades uses [encrypted storage](../operations/updates.md#the-github-token-for-approve) on each box.

## Model capabilities

For a new chat model or a change to its engine, checkpoint, command or context, check the model on an idle box. Record [memory use](../architecture/memory.md#measuring-memory) during the same test. This example uses Everyday on castor.

```sh
id=qwen4-35b-a3b
curl -fsS "http://localhost:8080/upstream/$id/v1/models"
curl -fsS http://localhost:8080/v1/models
python3 bench/vision.py --model "$id"
curl -fsS -X POST "http://localhost:8080/api/models/unload/$id"
```

Use `--text-only` for a text-only model. Compare the loaded entry with the engine’s response. Set `capabilities.context` from `context_length`, `in` from `architecture.input_modalities` and `tools` from `capabilities.function_calling`. Explicit values override detection, so check the engine if the lists disagree. Keep `disableAuto: true` on the embedder and reranker.

Commit those fields and `capacities.mem` with the model change. Compare the box’s config with the version you started from before copying the committed file. The watch process unloads models on reload. Once both boxes answer, run `make webui-models` on pollux to refresh vision support and the point at which chats are summarised.
