#!/usr/bin/env bash
# Phase 0: prepare one box. Run on each box as root after the BIOS update and with
# the BIOS GPU memory (UMA) set as low as it goes.
#
#   sudo ./host/setup.sh            # or GTT_GB=110 to leave the OS more room
#
# Lets the GPU use GTT_GB of the 128GB through the kernel's TTM/GTT limits,
# opens the GPU device nodes to containers, and installs Docker and Tailscale.
# Safe to re-run. Reboot afterwards.
set -euo pipefail

# 114 leaves the OS and containers about 8GB. At 120 a model that filled the GPU starved the OS:
# the kernel killed Wi-Fi, NFS and every container, then crashed (pollux, 2026-12-06).
GTT_GB="${GTT_GB:-114}"
IOMMU_OFF="${IOMMU_OFF:-1}"      # amd_iommu=off: what kyuz0's guide uses; disables the NPU and DMA protection

[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }
. /etc/os-release

gtt_mb=$((GTT_GB * 1024))
pages=$((GTT_GB * 1024 * 1024 / 4))   # 4 KiB pages
params="amdgpu.gttsize=${gtt_mb} ttm.pages_limit=${pages}"
[[ "$IOMMU_OFF" == 1 ]] && params="amd_iommu=off ${params}"

echo "==> Kernel parameters: ${params}"
if command -v amd-ttm >/dev/null; then
  # Debian-based systemd-boot images (Ryzen AI Halo) ship amd-ttm instead of GRUB.
  amd-ttm --set "${GTT_GB}"
else
  grub=/etc/default/grub
  cp -n "$grub" "${grub}.binarystar.bak"
  # Drop any earlier values of these keys, then append ours.
  sed -i -E 's/ ?(amd_iommu|amdgpu\.gttsize|ttm\.pages_limit)=[^ "]*//g' "$grub"
  sed -i -E "s/^GRUB_CMDLINE_LINUX=\"([^\"]*)\"/GRUB_CMDLINE_LINUX=\"\1 ${params}\"/" "$grub"
  sed -i -E 's/GRUB_CMDLINE_LINUX=" /GRUB_CMDLINE_LINUX="/' "$grub"
  case "$ID" in
    ubuntu|debian) update-grub ;;
    fedora)        grub2-mkconfig -o /boot/grub2/grub.cfg ;;
    *) echo "unknown distro $ID: regenerate grub.cfg yourself" >&2 ;;
  esac
fi

echo "==> After a kernel crash, reboot in 10s"
# Ubuntu's kdump boots a second kernel to save a memory dump. On these boxes the GPU driver
# fails in that kernel and it hangs for good, so the box never comes back by itself. Turn it
# off (which also frees the 4GB it reserves) and let the kernel reboot instead.
if systemctl list-unit-files kdump-tools.service >/dev/null 2>&1; then
  systemctl disable --now kdump-tools 2>/dev/null || true
  [[ -f /etc/default/kdump-tools ]] && sed -i -E 's/^USE_KDUMP=.*/USE_KDUMP=0/' /etc/default/kdump-tools
fi
# The crashkernel= reservation comes from this GRUB snippet; GRUB reads only *.cfg here.
[[ -f /etc/default/grub.d/kdump-tools.cfg ]] && mv /etc/default/grub.d/kdump-tools.cfg /etc/default/grub.d/kdump-tools.cfg.off
echo 'kernel.panic = 10' > /etc/sysctl.d/90-binarystar-panic.conf
sysctl -q -p /etc/sysctl.d/90-binarystar-panic.conf
command -v update-grub >/dev/null && update-grub

echo "==> Hardware watchdog: reset the board if the whole system freezes"
# The board's AMD TCO timer resets the machine unless something writes to it every 60s; systemd
# does that, so it fires only when the kernel itself has frozen. Ubuntu blacklists the driver
# (sp5100_tco), which stops it loading at boot but not an explicit modprobe, so a small unit
# loads it. Tested on castor: unfed, the board reset itself 60s later and booted normally.
cat > /etc/systemd/system/bstar-watchdog.service <<'EOF2'
[Unit]
Description=Binary Star: load the board's hardware watchdog (Ubuntu blacklists sp5100_tco)
DefaultDependencies=no
After=systemd-modules-load.service
Before=sysinit.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/modprobe sp5100_tco

[Install]
WantedBy=sysinit.target
EOF2
mkdir -p /etc/systemd/system.conf.d
cat > /etc/systemd/system.conf.d/90-binarystar-watchdog.conf <<'EOF2'
[Manager]
RuntimeWatchdogSec=60s
RebootWatchdogSec=5min
EOF2
systemctl daemon-reload
systemctl enable --now bstar-watchdog.service
systemctl daemon-reexec          # systemd opens /dev/watchdog0 and starts feeding it

echo "==> GPU device access for containers"
cat > /etc/udev/rules.d/70-kfd.rules <<'EOF'
SUBSYSTEM=="kfd", KERNEL=="kfd", MODE="0666"
SUBSYSTEM=="drm", KERNEL=="renderD*", MODE="0666"
EOF
udevadm control --reload-rules && udevadm trigger
if [[ -n "${SUDO_USER:-}" ]]; then usermod -aG video,render "$SUDO_USER"; fi

echo "==> Wi-Fi power saving off (it slows the MS-S1 MAX's MT7925 card)"
echo 'ACTION=="add", SUBSYSTEM=="net", KERNEL=="wlp*", RUN+="/usr/sbin/iw dev $name set power_save off"' \
  > /etc/udev/rules.d/71-wifi-powersave-off.rules
for w in /sys/class/net/wlp*; do [[ -e "$w" ]] && iw dev "$(basename "$w")" set power_save off 2>/dev/null || true; done

echo "==> Cap how much is waiting to be written to the NAS"
# Linux lets about 15% of memory (~18GB here) wait to be written to a mount. The NAS takes ~35MB/s,
# so a copy to it could leave a 15GB backlog: each write then queued for minutes, the kernel
# logged "nfs: server not responding", any look at a file being written hung until it was sent,
# and a process caught in that couldn't be stopped (castor, 2026-12-09). strict_limit plus
# max_bytes hold it to 512MB per network mount; a copy then simply goes at the NAS's pace.
# Network and FUSE mounts are the 0:* devices; local drives, zram and loop devices are not.
echo 'ACTION=="add", SUBSYSTEM=="bdi", KERNEL=="0:*", ATTR{strict_limit}="1", ATTR{max_bytes}="536870912"' \
  > /etc/udev/rules.d/72-nfs-write-cap.rules
udevadm control --reload-rules
for b in /sys/class/bdi/0:*; do
  [[ -e "$b/max_bytes" ]] && echo 1 > "$b/strict_limit" && echo 536870912 > "$b/max_bytes"
done

echo "==> Basic tools (in case the installer had no internet)"
if command -v apt-get >/dev/null; then
  apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q avahi-daemon git make curl iw pipx
elif command -v dnf >/dev/null; then
  dnf install -y avahi nss-mdns git make curl && systemctl enable --now avahi-daemon
fi

echo "==> Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
[[ -n "${SUDO_USER:-}" ]] && usermod -aG docker "$SUDO_USER"
systemctl enable --now docker

echo "==> Tailscale (remote access; never publish model ports to the internet)"
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
systemctl enable --now tailscaled
echo "    then run: sudo tailscale up --ssh"

echo "==> Login welcome (host/motd.py: the box's mark, loaded models and its pages)"
repo="$(cd "$(dirname "$0")/.." && pwd)"
ln -sf "${repo}/host/motd.py" /etc/update-motd.d/05-binarystar
chmod 755 "${repo}/host/motd.py"

echo "==> Done. Reboot, then check: cat /proc/cmdline; and see README 'Checks'."
