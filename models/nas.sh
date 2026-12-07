#!/usr/bin/env bash
# Keep a copy of the model files on the NAS, so a model is downloaded from the
# internet once and copied over the home network after that (minutes, not hours).
# Models still run from the box's own drive (MODELS_DIR): loading from the NAS is too slow.
#
#   ./models/nas.sh list                                 # what's on the NAS, what's on this box
#   ./models/nas.sh push                                 # copy every finished model here to the NAS
#   ./models/nas.sh push unsloth/Qwen3-Coder-Next-GGUF   # or just one
#   ./models/nas.sh pull unsloth/Qwen3-Coder-Next-GGUF   # copy one model from the NAS to this box
#   ./models/nas.sh pull all                             # copy everything from the NAS
#
# Only finished files are copied: files still downloading (*.incomplete) are skipped,
# and a run that stops halfway picks up where it left off.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
[[ -f "$here/.env" ]] && set -a && . "$here/.env" && set +a
local_dir="${MODELS_DIR:?set MODELS_DIR in .env}"
nas_dir="${NAS_MODELS_DIR:-/mnt/nas/models}"

ls "$nas_dir" >/dev/null 2>&1 || { echo "NAS not reachable at $nas_dir (is it on? see /etc/fstab)" >&2; exit 1; }
command -v rsync >/dev/null || sudo apt-get install -y -q rsync

# -rlt: no owners or permissions (the NAS maps every user to its admin); --partial resumes big files.
copy() { rsync -rlt --partial --info=progress2,stats1 --human-readable \
           --exclude '*.incomplete' --exclude '*.lock' "${@:3}" "$1" "$2"; }

# Copies to the NAS are capped just under what the link to it carries. Uncapped, rsync reads the
# drive far faster than NFS can send, and Linux holds the difference in memory: tens of GB, which
# then slows every other write on the box and makes any look at that file wait until it is sent
# (on castor over Wi-Fi: the fetcher page hung, downloads stopped). Measured: ~76 MB/s over
# pollux's cable, ~15 MB/s over Wi-Fi. Override with NAS_BWLIMIT (rsync units, e.g. 40m; 0 = off).
push_limit() {
  local host dev=
  host="$(findmnt -no SOURCE -t nfs,nfs4 "$nas_dir" 2>/dev/null | head -1 | cut -d: -f1)"
  [ -n "$host" ] && dev="$(ip route get "$host" 2>/dev/null | grep -o 'dev [^ ]*' | cut -d' ' -f2)"
  case "$dev" in wl*) echo "--bwlimit=${NAS_BWLIMIT:-12m}" ;; *) echo "--bwlimit=${NAS_BWLIMIT:-60m}" ;; esac
}

models_in() {   # prints org/repo for every model folder under $1
  find "$1" -mindepth 2 -maxdepth 2 -type d -not -path '*/.*' 2>/dev/null | sed "s|^$1/||" | sort
}

case "${1:-}" in
  list)
    printf '%-55s %10s %10s\n' MODEL "THIS BOX" NAS
    { models_in "$local_dir"; models_in "$nas_dir"; } | sort -u | while read -r m; do
      l="$(du -sh "$local_dir/$m" 2>/dev/null | cut -f1 || true)"; n="$(du -sh "$nas_dir/$m" 2>/dev/null | cut -f1 || true)"
      printf '%-55s %10s %10s\n' "$m" "${l:--}" "${n:--}"
    done ;;
  push)
    if [[ -n "${2:-}" ]]; then
      [[ -d "$local_dir/$2" ]] || { echo "Not on this box: $2 (see: nas.sh list)" >&2; exit 1; }
      echo "==> $local_dir/$2 -> NAS ($(push_limit))"; mkdir -p "$nas_dir/$2"; copy "$local_dir/$2/" "$nas_dir/$2/" "$(push_limit)"
    else
      echo "==> $local_dir -> NAS $nas_dir ($(push_limit))"; copy "$local_dir/" "$nas_dir/" "$(push_limit)"
    fi ;;
  pull)
    m="${2:?usage: nas.sh pull <org/repo>|all}"
    if [[ "$m" == all ]]; then
      copy "$nas_dir/" "$local_dir/"
    else
      [[ -d "$nas_dir/$m" ]] || { echo "Not on the NAS: $m (see: nas.sh list)" >&2; exit 1; }
      mkdir -p "$local_dir/$m"
      copy "$nas_dir/$m/" "$local_dir/$m/"
    fi ;;
  *)
    sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
