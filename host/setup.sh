#!/usr/bin/env bash
# Phase 0: prepare one box. Run on each box as root after the BIOS update and with
# the BIOS GPU memory (UMA) set as low as it goes.
#
#   sudo GTT_GB=120 ./host/setup.sh
#
# Lets the GPU use GTT_GB of the 128GB through the kernel's TTM/GTT limits,
# opens the GPU device nodes to containers, and installs Docker and Tailscale.
# Safe to re-run. Reboot afterwards.
set -euo pipefail

GTT_GB="${GTT_GB:-120}"          # 110-120 leaves 8-18GB for the OS and containers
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
