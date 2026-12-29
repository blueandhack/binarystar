---
title: "Back up Open WebUI and LiteLLM to a NAS"
description: "Schedule nightly backups of Open WebUI data and the LiteLLM database. Check retention, restore a backup and prepare for a Postgres upgrade."
---

# Backups

On pollux, `ops/backup.sh` copies Open WebUI data and the LiteLLM database to the [NAS](storage.md). Install the timer once to run it nightly.

```sh
sudo ./ops/backup.sh install      # on pollux, once: runs nightly at about 04:00 (bstar-backup.timer)
make backup                       # back up now
./ops/backup.sh status            # last run, next run, and the backups on the NAS
```

## The encryption key

Backups are encrypted before they reach the NAS. pollux holds only the public key, `ops/backup-key.asc`, so neither the NAS nor pollux can open them. Make the pair once, from your computer, before the first backup:

```sh
(umask 077; ssh pollux '~/binarystar/ops/backup.sh key' > ~/binarystar-backup-private.asc)
```

**Keep that private key in a password manager.** Without it no encrypted backup can be restored. Without a public key the backup stops and writes nothing. Backups named `.gz` with no `.gpg` were made before encryption and are readable by anyone who can open the share.

## What the backup includes

Each night makes a folder `/mnt/nas/models/backups/pollux/<date>/`, holding `open-webui.tar.gz.gpg` (chats, users, settings, memories, knowledge, uploaded files and the document-search index) and `litellm.sql.gz.gpg`. The databases are copied with SQLite's backup call and `pg_dump`, so a copy taken mid-chat is still whole.

The 2.6 GB of models Open WebUI downloads for itself (`cache/`) are left out. The newest 14 folders are kept. Set `BACKUP_DIR` or `BACKUP_KEEP` in `.env` to change the folder or the count. If the NAS isn't mounted, the run fails and writes nothing. Each successful run records its time and size in `ops/textfile/backup.prom` (`bstar_backup_last_success_timestamp_seconds`).

A second successful run on the same date replaces that date’s folder. The backup excludes `.env`, the Open Terminal and Jupyter volumes, and Grafana data. Keep a separate copy of any workspace files you need.

**Temporary chats.** The backup skips `temporary-chats/` and the audio caches under `cache/`. If you choose **Save Chat**, Open WebUI moves the files it keeps to `uploads/`, where the next backup includes them. See [Temporary chats](../guides/temporary-chats.md) for retention details.

Older backups could include temporary media present during the run. The fix leaves existing archives unchanged. To check one without extracting files or displaying filenames, set `b` to its directory (decrypt an encrypted one first, as under [Restore](#restore-on-pollux)) and count entries below `temporary-chats/`. An empty directory alone counts as zero.

```sh
b="/mnt/nas/models/backups/pollux/<date>"
set -o pipefail
tar -tzf "$b/open-webui.tar.gz" | awk '/^temporary-chats\/.+/ && !/\/$/ {n++} END {print n+0}'
```

## Restore on pollux

First decrypt the chosen backup into a private folder on pollux. The key goes into RAM and is removed right after. On your computer:

```sh
ssh pollux 'umask 077; mkdir -p /dev/shm/bk && cat > /dev/shm/bk/key.asc' < ~/binarystar-backup-private.asc
```

On pollux:

```sh
umask 077; mkdir -p ~/restore /dev/shm/bk/ring
gpg --homedir /dev/shm/bk/ring --batch --import /dev/shm/bk/key.asc
for f in open-webui.tar.gz litellm.sql.gz; do
  gpg --homedir /dev/shm/bk/ring --batch -o ~/restore/$f -d "/mnt/nas/models/backups/pollux/<date>/$f.gpg"
done
gpgconf --homedir /dev/shm/bk/ring --kill all; rm -rf /dev/shm/bk
```

Delete `~/restore` when you are done.

**Restoring replaces current data.** Verify the backup directory, both files and your current backup before stopping the services. Replace `<date>` with the chosen backup date.

The restore skips temporary files because the in-memory records needed to open them are gone. Run these commands from `~/binarystar` on pollux.

```sh
b="$HOME/restore"
docker stop open-webui
docker run --rm -v gateway_open-webui:/data -v "$b":/b:ro alpine \
  sh -c 'find /data -mindepth 1 -maxdepth 1 ! -name cache -exec rm -rf {} + && tar -xzf /b/open-webui.tar.gz --exclude="temporary-chats" --exclude="temporary-chats/*" -C /data'
docker start open-webui

docker stop litellm
docker exec litellm-db psql -U litellm -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' litellm
gunzip -c "$b/litellm.sql.gz" | docker exec -i litellm-db psql -q -v ON_ERROR_STOP=1 -U litellm litellm
docker start litellm
```

Keep the passwords and keys from `.env` somewhere safe so the restored services can use them.

## Upgrade Postgres

A new Postgres major version can't read the old one's files, so moving LiteLLM's database to one (Renovate never offers it) is a dump and a restore, in `~/binarystar` on pollux:

```sh
docker stop litellm
docker exec litellm-db pg_dump -U litellm -Fc litellm > ~/litellm-before-upgrade.dump
docker stop litellm-db && docker rm litellm-db
# change FROM postgres:<major> in gateway/compose.yaml
docker compose -f gateway/compose.yaml --env-file .env up -d --build litellm-db
docker exec -i litellm-db pg_restore -U litellm -d litellm --exit-on-error < ~/litellm-before-upgrade.dump
make gateway
```

Postgres 18 and later keep each major's files in their own folder of the `litellm-pg` volume (`/var/lib/postgresql/<major>/docker`), so the new one starts empty beside the old, and going back is changing `FROM` back. Delete the old folder once the new one has run for a while. (Postgres 17 kept its files in the `litellm-db` volume, which stays until you remove it: `docker volume rm gateway_litellm-db`.)
