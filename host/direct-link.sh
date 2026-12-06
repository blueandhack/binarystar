#!/usr/bin/env bash
# Phase 0: the private 10 Gbit link between the boxes (a short Cat6a cable, no switch).
#
#   sudo ./host/direct-link.sh          # on each box
#
# Any port works: host/uplink.sh (the bstar-uplink service this installs) finds the port with the
# cable to the other box, gives it this box's link address and jumbo frames, and moves both if the
# cable moves. It also shares a router cable plugged into either box with the other one.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
[[ -f "$here/.env" ]] && set -a && . "$here/.env" && set +a
castor_ip="${CASTOR_LINK_IP:-10.77.0.1}"
pollux_ip="${POLLUX_LINK_IP:-10.77.0.2}"
[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }

# Names for the link addresses: configs say castor-link / pollux-link, and the service finds this
# box's own address as <hostname>-link.
sed -i '/# binarystar-link$/d' /etc/hosts
printf '%s castor-link # binarystar-link\n%s pollux-link # binarystar-link\n' "$castor_ip" "$pollux_ip" >> /etc/hosts

# Older setups pinned the link to one port in netplan; the service does it now, on any port.
if [[ -f /etc/netplan/60-binarystar-link.yaml ]]; then
  rm -f /etc/netplan/60-binarystar-link.yaml
  netplan generate
  networkctl reload
fi

"$here/host/uplink.sh" install
echo "Test from the other box in ~15 s: ping -M do -s 8972 $( [[ "$(hostname -s)" == castor ]] && echo "$castor_ip" || echo "$pollux_ip" )"
