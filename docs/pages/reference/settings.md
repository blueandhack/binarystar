# Configuration

Copy [`.env.example`](https://github.com/blueandhack/binarystar/blob/main/.env.example) to `.env` on a new box. Keep existing installations’ files in place. Make and Docker Compose both read the file. Put comments on separate lines.

| Setting | Where to change it | Apply the change |
| --- | --- | --- |
| Box and model set | `NODE`, `LLM_CONFIG`, `MODELS_DIR` on the box | [Start the services](../start/two-nodes.md) with `make up` |
| Hub sign-in | `make password` on each box | The command writes the hash and restarts the hub |
| Model definitions | `llm/config/<box>.yaml` | The watch process reloads the file and unloads models. Copy changes while idle. |
| App routing | `gateway/litellm.yaml` | `make gateway` on pollux |
| Chat and app secrets | `WEBUI_SECRET_KEY`, `LITELLM_MASTER_KEY` on pollux | `make gateway` |
| Database and dashboard passwords | `POSTGRES_PASSWORD`, `GRAFANA_ADMIN_PASSWORD` | Follow [password rotation](../operations/monitoring.md#changing-passwords) for an existing installation |
| Alerts | `ALERT_EMAIL` and `SMTP_*` on pollux | `make monitor` and [test delivery](../operations/monitoring.md#email-alerts) |
| Model archive | `NAS_HOST` and the NFS mount on both boxes | Follow the [mount procedure](../operations/storage.md#configure-the-mount) |
| Tool traffic | `NORDVPN_PRIVATE_KEY`, `NORDVPN_COUNTRY`, `VPN_CONTROL_KEY` on pollux | Follow the [VPN guide](../guides/vpn.md) |

Generate each secret separately. For example, `openssl rand -hex 32` produces a random value. Keep real addresses, keys, credentials and hashes off the public repository. The GitHub token for upgrades uses [encrypted storage](../operations/updates.md#the-github-token-for-approve) on each box.
