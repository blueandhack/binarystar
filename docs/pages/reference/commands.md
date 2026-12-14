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
| `make gateway` | Pollux | Build and apply the gateway and chat stack |
| `make key APP=<app>` | Pollux | Create a separate [app key](../guides/clients.md) |
| `make webui-models` | Pollux | Refresh Open WebUI model metadata |
| `make monitor` | Pollux | Start or update [monitoring](../operations/monitoring.md) |
| `make backup` | Pollux | Back up Open WebUI and LiteLLM to the NAS |
| `make bench MODEL=<id>` | Serving box | Run the [benchmark](../knowledge/speed.md) |
