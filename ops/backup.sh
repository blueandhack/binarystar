#!/usr/bin/env bash
# Nightly backup of the chat page and the gateway, on pollux, to the NAS.
#
#   ./ops/backup.sh run                 # back up now (make backup)
#   sudo ./ops/backup.sh install        # run it every night at about 04:00 (bstar-backup.timer)
#   sudo ./ops/backup.sh uninstall      # stop the nightly runs; the backups stay on the NAS
#   ./ops/backup.sh status              # the last run and the backups on the NAS
#   ./ops/backup.sh key > <file>        # once: make the key pair; the private key goes to <file>
#
# Each run makes one folder, $BACKUP_DIR/<box>/<date>/, holding
#
#   open-webui.tar.gz.gpg   Open WebUI's data: chats, users, settings, memories, knowledge, uploaded
#                       files and the document-search index. The databases (webui.db, the index's
#                       chroma.sqlite3) are copied with SQLite's backup call, so a copy taken while
#                       someone chats is still whole. Skip cache/ (downloaded models and audio)
#                       and temporary-chats/ (unsaved media in RAM).
#   litellm.sql.gz.gpg      pg_dump of LiteLLM's database: app keys and usage logs.
#
# and keeps the newest $BACKUP_KEEP (14) folders. BACKUP_DIR defaults to $NAS_MODELS_DIR/backups;
# set either in .env. The run stops, and changes nothing, if the NAS isn't mounted. It also writes
# bstar_backup_* readings to ops/textfile for Prometheus.
#
# Both files are encrypted for the public key in ops/backup-key.asc (gitignored). The private key is not
# on this box, so neither the NAS nor a stolen pollux can open them; keep it safe, because without it
# they can't be restored. With no public key the run stops rather than write a readable copy.
#
# To restore, see docs/pages/operations/backups.md.
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
UNIT=bstar-backup
PUBKEY=$REPO/ops/backup-key.asc

envval() { sed -n "s/^$1=//p" "$REPO/.env" 2>/dev/null | tail -1; }

# Encrypt $1 into $2 for the public key. A throwaway keyring: nothing is kept in the user's own.
seal() {
  gpg --homedir "$ring" --batch --quiet --no-autostart --trust-model always --compress-algo none \
    --recipient-file "$PUBKEY" --output "$2" --encrypt "$1"
}

do_key() {
  [ ! -e "$PUBKEY" ] || { echo "backup: $PUBKEY exists; backups made with it need its private key. Move it away first" >&2; exit 1; }
  [ ! -t 1 ] || { echo "backup: send the private key to a file: ./ops/backup.sh key > <file>" >&2; exit 1; }
  umask 077
  ring=$(mktemp -d /dev/shm/bstar-key.XXXXXX)      # RAM: the private key never touches this disk
  trap 'gpgconf --homedir "$ring" --kill all 2>/dev/null; rm -rf "$ring"' EXIT
  gpg --homedir "$ring" --batch --quiet --passphrase '' --quick-generate-key "Binary Star backup" rsa4096 encrypt never 2>/dev/null
  gpg --homedir "$ring" --batch --armor --export >"$PUBKEY.new"
  gpg --homedir "$ring" --batch --armor --export-secret-keys
  mv "$PUBKEY.new" "$PUBKEY"
  echo "backup: public key in $PUBKEY; keep the private key in a password manager" >&2
}

do_run() {
  local node nas dir keep stamp dest tmp start
  [ -s "$PUBKEY" ] || { echo "backup: no $PUBKEY, so nothing to encrypt with; run: ./ops/backup.sh key > <file>" >&2; exit 1; }
  node=$(envval NODE); node=${node:-$(hostname -s)}
  nas=$(envval NAS_MODELS_DIR); nas=${nas:-/mnt/nas/models}
  dir=$(envval BACKUP_DIR); dir=${dir:-$nas/backups}
  keep=$(envval BACKUP_KEEP); keep=${keep:-14}
  start=$(date +%s)

  # The NAS share is an automount: touching it mounts it. Refuse to write to the bare folder.
  ls "$nas" >/dev/null 2>&1 || true
  if ! mountpoint -q "$nas"; then
    echo "backup: $nas is not mounted (NAS off?); nothing written" >&2
    exit 1
  fi
  for c in open-webui litellm-db; do
    docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null | grep -q true \
      || { echo "backup: container $c is not running" >&2; exit 1; }
  done

  stamp=$(date +%Y-%m-%d)
  dest="$dir/$node/$stamp"
  tmp="$dir/$node/.$stamp.partial"
  rm -rf "$tmp"; mkdir -p "$tmp"
  # The readable copy stays on this box, for this user only, until it is encrypted.
  umask 077
  stage=$(mktemp -d /var/tmp/bstar-backup.XXXXXX); ring="$stage/ring"; mkdir "$ring"
  trap 'rm -rf "$stage"' EXIT

  # Inside the container: copy the databases with SQLite's backup call, then stream a tar of the
  # copies plus uploads/ and the index's other files to stdout.
  docker exec -i open-webui python3 - >"$stage/open-webui.tar.gz" <<'PY'
import os, sqlite3, sys, tarfile, tempfile
DATA = "/app/backend/data"
# tar.add crosses mounts. Keep unsaved media on tmpfs. Save Chat moves kept files to uploads/.
SKIP = {"cache", "temporary-chats", "webui.db", "webui.db-wal", "webui.db-shm"}
def copy_db(src, dst):
    a, b = sqlite3.connect(f"file:{src}?mode=ro", uri=True), sqlite3.connect(dst)
    a.backup(b); b.close(); a.close()
with tempfile.TemporaryDirectory() as t, tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as tar:
    copy_db(f"{DATA}/webui.db", f"{t}/webui.db")
    tar.add(f"{t}/webui.db", "webui.db")
    for name in sorted(os.listdir(DATA)):
        if name in SKIP:
            continue
        path = f"{DATA}/{name}"
        if name == "vector_db":
            for sub in sorted(os.listdir(path)):
                if sub.startswith("chroma.sqlite3"):
                    continue
                tar.add(f"{path}/{sub}", f"vector_db/{sub}")
            if os.path.exists(f"{path}/chroma.sqlite3"):
                copy_db(f"{path}/chroma.sqlite3", f"{t}/chroma.sqlite3")
                tar.add(f"{t}/chroma.sqlite3", "vector_db/chroma.sqlite3")
        else:
            tar.add(path, name)
PY
  docker exec litellm-db pg_dump -U litellm litellm | gzip >"$stage/litellm.sql.gz"

  gzip -t "$stage/open-webui.tar.gz" "$stage/litellm.sql.gz"
  local f
  for f in open-webui.tar.gz litellm.sql.gz; do seal "$stage/$f" "$tmp/$f.gpg"; done
  rm -rf "$dest"; mv "$tmp" "$dest"

  # Keep the newest $keep dated folders.
  ls -1d "$dir/$node"/????-??-?? 2>/dev/null | sort -r | tail -n +$((keep + 1)) | xargs -r rm -rf

  local bytes=$(du -sb "$dest" | cut -f1)
  local secs=$(( $(date +%s) - start ))
  local prom="$REPO/ops/textfile/backup.prom"
  if [ -d "$REPO/ops/textfile" ]; then
    printf '%s\n' \
      '# HELP bstar_backup_last_success_timestamp_seconds When the last backup finished.' \
      '# TYPE bstar_backup_last_success_timestamp_seconds gauge' \
      "bstar_backup_last_success_timestamp_seconds $(date +%s)" \
      '# HELP bstar_backup_bytes Size of the last backup.' \
      '# TYPE bstar_backup_bytes gauge' \
      "bstar_backup_bytes $bytes" \
      '# HELP bstar_backup_duration_seconds How long the last backup took.' \
      '# TYPE bstar_backup_duration_seconds gauge' \
      "bstar_backup_duration_seconds $secs" >"$prom.tmp"
    chmod 644 "$prom.tmp"      # node-exporter reads it as nobody, and the umask above is 077
    mv "$prom.tmp" "$prom"
  fi
  echo "backup: $dest ($(du -sh "$dest" | cut -f1), ${secs}s)"
}

do_install() {
  [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
  local user=${SUDO_USER:-$(stat -c %U "$REPO")}
  cat >/etc/systemd/system/$UNIT.service <<EOF
[Unit]
Description=Binary Star: back up the chat page and the gateway to the NAS
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$user
WorkingDirectory=$REPO
ExecStart=$REPO/ops/backup.sh run
EOF
  cat >/etc/systemd/system/$UNIT.timer <<EOF
[Unit]
Description=Binary Star: nightly backup to the NAS

[Timer]
OnCalendar=*-*-* 04:00
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now $UNIT.timer
  systemctl list-timers $UNIT.timer --no-pager
}

do_uninstall() {
  [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
  systemctl disable --now $UNIT.timer 2>/dev/null || true
  rm -f /etc/systemd/system/$UNIT.service /etc/systemd/system/$UNIT.timer
  systemctl daemon-reload
  echo "removed $UNIT.timer; the backups on the NAS are untouched"
}

do_status() {
  local node nas dir
  node=$(envval NODE); node=${node:-$(hostname -s)}
  nas=$(envval NAS_MODELS_DIR); nas=${nas:-/mnt/nas/models}
  dir=$(envval BACKUP_DIR); dir=${dir:-$nas/backups}
  systemctl list-timers $UNIT.timer --no-pager 2>/dev/null || true
  systemctl status $UNIT.service --no-pager -n 3 2>/dev/null | sed -n '1,3p;/backup:/p' || true
  echo; du -sh "$dir/$node"/????-??-?? 2>/dev/null || echo "no backups in $dir/$node"
}

case "${1:-}" in
  run) do_run ;;
  install) do_install ;;
  uninstall) do_uninstall ;;
  status) do_status ;;
  key) do_key ;;
  *) sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
