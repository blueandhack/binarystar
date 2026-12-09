#!/usr/bin/env bash
# Swap in compressed RAM (zram) instead of a swap file on disk, so nothing from memory (a temporary
# chat's prompt or picture, README "Temporary chats") is ever written to disk, while idle memory can
# still be moved aside when a big model loads. Ubuntu's installer makes /swap.img; this replaces it.
#
#   sudo ./host/zram.sh            # set up zram, then remove the swap file (safe to re-run)
#   ./host/zram.sh status
#
# zram holds up to ZRAM_MB of swapped memory, compressed (zstd, about 3:1), and uses RAM only for
# what it holds. Under heavy pressure that frees a little less than disk swap did; GPU memory (GTT)
# can't be swapped either way, so it changes nothing about how full a model may make the GPU
# (host/setup.sh, GTT_GB). The old swap file is zeroed, deleted and trimmed, so what it held is gone.
set -euo pipefail
ZRAM_MB="${ZRAM_MB:-16384}"

if [[ "${1:-install}" == status ]]; then
  swapon --show
  zramctl 2>/dev/null || true
  sysctl vm.swappiness vm.page-cluster
  awk '$3 == "swap" && $1 !~ /^#/' /etc/fstab | sed 's/^/fstab: /'
  exit 0
fi
[[ "${1:-install}" == install ]] || { echo "usage: $0 [install|status]" >&2; exit 2; }
[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }

echo "==> zram: up to ${ZRAM_MB} MB of swap in compressed RAM"
NEEDRESTART_SUSPEND=1 DEBIAN_FRONTEND=noninteractive apt-get install -y -q systemd-zram-generator >/dev/null
cat > /etc/systemd/zram-generator.conf <<EOF
# Binary Star (host/zram.sh): swap in compressed RAM, never on disk.
[zram0]
zram-size = min(ram / 8, ${ZRAM_MB})
compression-algorithm = zstd
swap-priority = 100
EOF
# zram is fast, so swap idle memory into it a little more readily than to disk, one page at a time.
cat > /etc/sysctl.d/99-bstar-zram.conf <<'EOF'
# Binary Star (host/zram.sh)
vm.swappiness = 100
vm.page-cluster = 0
EOF
sysctl -q -p /etc/sysctl.d/99-bstar-zram.conf
systemctl daemon-reload
systemctl restart systemd-zram-setup@zram0.service
systemctl start dev-zram0.swap          # the generator's swap unit turns it on
swapon --show=NAME --noheadings | grep -qx /dev/zram0 || { echo "zram0 is not swapping; the swap file stays" >&2; exit 1; }

# Swap files on disk: off, out of fstab, zeroed, deleted. Swap partitions are only reported.
mapfile -t swaps < <(awk '$3 == "swap" && $1 !~ /^#/ {print $1}' /etc/fstab)
removed=0
for f in "${swaps[@]}"; do
  if [[ ! -f "$f" ]]; then
    echo "    $f is a swap partition, not a file: left as it is"
    continue
  fi
  echo "==> removing the swap file $f"
  swapon --show=NAME --noheadings | grep -qx "$f" && swapoff "$f"
  [[ -e /etc/fstab.before-zram ]] || cp -p /etc/fstab /etc/fstab.before-zram
  awk -v f="$f" '!($1 == f && $3 == "swap")' /etc/fstab > /etc/fstab.new && mv /etc/fstab.new /etc/fstab
  size_mb=$(( $(stat -c %s "$f") / 1048576 ))
  dd if=/dev/zero of="$f" bs=1M count="$size_mb" conv=fsync status=none
  rm -f "$f"
  removed=1
done
systemctl daemon-reload
if [[ $removed == 1 ]]; then
  echo "==> trimming / so the SSD discards the freed blocks"
  fstrim -v /
fi
swapon --show
