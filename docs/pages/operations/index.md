---
title: "Maintain a two-node local AI lab"
description: "Check the health of both inference nodes, set up alerts, review software updates and plan NAS backups and recovery."
---

# Running the lab

Run `./host/status.py` from the Mac or either box. [Read the status report](status.md) to narrow a problem down to a host, service or model, then [troubleshoot the symptom](troubleshooting.md).

## Keep watch

- [Set up monitoring](monitoring.md) on pollux for dashboards and alerts.
- [See what each app sends outside](monitoring.md#what-goes-outside), and which apps are blocked from the internet.
- [Review updates and vulnerabilities](updates.md) before deploying changes.

## Storage and recovery

The boxes load models from local drives. The [NAS](storage.md) holds shared copies of the weights and a separate set of encrypted [nightly backups](backups.md) for Open WebUI and LiteLLM.

Before a restore, [check what the backup includes](backups.md#what-the-backup-includes). Temporary chat media is excluded. To keep a conversation, use **Save Chat** while the [temporary chat](../guides/temporary-chats.md) is still open.
