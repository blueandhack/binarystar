#!/usr/bin/env bash
# Phase 0: configure the second 10GbE port as a private link to the other box.
# No switch, no gateway: a short Cat6a cable between the two boxes.
#
#   sudo ./host/direct-link.sh castor enp2s0     # on castor
#   sudo ./host/direct-link.sh pollux enp2s0     # on pollux
#
# Find the port name with: ip -br link   (the one that shows UP once the cable is in)
set -euo pipefail

node="${1:?usage: direct-link.sh castor|pollux <interface>}"
iface="${2:?usage: direct-link.sh castor|pollux <interface>}"
here="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
[[ -f "$here/.env" ]] && set -a && . "$here/.env" && set +a
castor_ip="${CASTOR_LINK_IP:-10.77.0.1}"
pollux_ip="${POLLUX_LINK_IP:-10.77.0.2}"

case "$node" in
  castor) ip="$castor_ip" ;;
  pollux) ip="$pollux_ip" ;;
  *) echo "node must be castor or pollux" >&2; exit 1 ;;
esac

[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }
. /etc/os-release

if [[ "$ID" == ubuntu || "$ID" == debian ]] && command -v netplan >/dev/null; then
  cat > /etc/netplan/60-binarystar-link.yaml <<EOF
network:
  version: 2
  ethernets:
    ${iface}:
      addresses: [${ip}/30]
      mtu: 9000
      dhcp4: false
      dhcp6: false
EOF
  chmod 600 /etc/netplan/60-binarystar-link.yaml
  netplan apply
else
  nmcli con delete binarystar-link >/dev/null 2>&1 || true
  nmcli con add type ethernet ifname "$iface" con-name binarystar-link \
    ipv4.method manual ipv4.addresses "${ip}/30" ipv6.method disabled 802-3-ethernet.mtu 9000
  nmcli con up binarystar-link
fi

# Names for the link addresses, so configs can say castor-link / pollux-link.
sed -i '/# binarystar-link$/d' /etc/hosts
printf '%s castor-link # binarystar-link\n%s pollux-link # binarystar-link\n' "$castor_ip" "$pollux_ip" >> /etc/hosts

echo "Link up on $iface as $ip. Test from the other box: ping -M do -s 8972 $ip"
