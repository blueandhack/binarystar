---
title: "Synology NAS storage for local AI models"
description: "Mount a Synology NFS share for model weights, check permissions and copy models to local drives so the two nodes can reuse downloads."
---

# NAS storage

Large models take 100–200GB each. They run from each box's own drive (`MODELS_DIR`, `/srv/models`). The Synology NAS keeps a copy of every model at `/mnt/nas/models` (NFS, mounted on first use), so each model comes over the internet once and over the home network after that:

```sh
./models/nas.sh list                                  # what's on this box and on the NAS
./models/nas.sh push                                  # copy finished models to the NAS
./models/nas.sh pull unsloth/Qwen3-Coder-Next-GGUF    # copy one back
```

## Configure the mount

The NAS's address is set in two places on each box, and nowhere in this repo: the NFS line in `/etc/fstab`, which `nas.sh`, the firewall and `uplink.sh status` read, and `NAS_HOST` in `.env`, for the hub's NAS card. To set it up or move it:

```sh
# /etc/fstab, one line (mounted on first use; nofail so a missing NAS never stops a boot)
<NAS address>:/volume1/models /mnt/nas/models nfs defaults,_netdev,nofail,x-systemd.automount,x-systemd.idle-timeout=600,x-systemd.mount-timeout=30 0 0

sudo systemctl daemon-reload && sudo systemctl restart mnt-nas-models.automount
# then NAS_HOST=<NAS address> in .env, and:
make hub
sudo ./host/firewall.sh install      # it lets the NAS in by the address in /etc/fstab
```

## NFS permissions

On the NAS, the `models` share has one NFS rule (Control Panel → Shared Folder → `models` → Edit → NFS Permissions): client `<home network>/24`, Read/Write, squash "Map all users to admin", asynchronous, and connections from non-privileged ports allowed. The rule covers the whole home network because a box reaches the NAS from whichever address its path has at that moment: its Wi-Fi, its own cable, or pollux's cable when castor goes through it.

A mount opened before a cable went in stays on Wi-Fi until it reconnects (see [network routing](../architecture/network.md)).

Narrowing that rule is not yet safe. On 2026-12-09 it was replaced with one rule per box address, with non-privileged ports denied. Both boxes then failed with `Stale file handle`, on their open mounts and on a fresh `mount`, even though the NAS listed them connecting from allowed addresses.

Putting the original rule back fixed both mounts within seconds, with no remount. The cause isn't known. To try a stricter rule, use a test share first: change one setting at a time, and after each change mount it fresh from both boxes. Only then change `models`.
