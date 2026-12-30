#!/usr/bin/env bash
# The two USB4 cables between the boxes, front port to front port: what StrixFold's halves talk over
# (cluster/strixfold.sh). Linux makes a network interface for each (thunderbolt-net).
#   sudo ./cluster/cables.sh install    # once per box (make cables): an address for each port, kept by systemd-networkd
#   ./cluster/cables.sh up              # load the driver, wait until both cables answer (what the cluster scripts run)
#   ./cluster/cables.sh status
#   sudo ./cluster/cables.sh uninstall
# networkd gives a port its address again when a cable comes back: a drop removes the interface with it.
# Never set one of these interfaces down while a cable is in: on Linux 7.0 that crashed castor (docs,
# knowledge/deepseek.md). The firewall lets only the engine's ports in over them (host/firewall.sh).
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/host/dotenv.sh"; dotenv "$here/.env"
# The front ports of the MS-S1 MAX. Each has its own controller, so a cable goes to the same port on both boxes.
PORTS=(${CABLE_PORTS:-pci-0000:bf:00.5 pci-0000:bf:00.6})
UNITS="${UNIT_DIR:-/etc/systemd/network}"
case "${NODE:-}" in castor) me=1 peer=2 ;; pollux) me=2 peer=1 ;; *) echo "NODE in .env must be castor or pollux" >&2; exit 1 ;; esac
root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }

install_units() {
  local k
  for k in 0 1; do
    cat > "$UNITS/05-bstar-cable$k.network" <<EOF
# Binary Star: USB4 cable $k between the boxes (cluster/cables.sh)
[Match]
Path=${PORTS[$k]}
Driver=thunderbolt-net

[Link]
MTUBytes=65520
RequiredForOnline=no

[Network]
Address=10.77.2$k.$me/30
DHCP=no
IPv6AcceptRA=no
LinkLocalAddressing=no
EOF
    chmod 644 "$UNITS/05-bstar-cable$k.network"
  done
  networkctl reload
  echo "installed: 10.77.20.$me and 10.77.21.$me on the front USB4 ports"
}

answers() { ping -c1 -W1 "10.77.2$1.$peer" >/dev/null 2>&1; }

case "${1:-status}" in
  install) [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }; install_units ;;
  uninstall) [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
    rm -f "$UNITS"/05-bstar-cable[01].network; networkctl reload; echo "removed" ;;
  up)
    [ -f "$UNITS/05-bstar-cable0.network" ] || { echo "the USB4 cables have no addresses: make cables" >&2; exit 1; }
    root modprobe thunderbolt_net
    # the other box may load its driver a little later: its half starts at the same time
    end=$(( SECONDS + ${CABLE_WAIT_S:-120} ))
    while (( SECONDS < end )); do answers 0 && answers 1 && exit 0; sleep 1; done
    for k in 0 1; do answers $k || echo "USB4 cable $k doesn't answer: check the front ports" >&2; done; exit 1 ;;
  status) for k in 0 1; do answers $k && echo "cable $k: up" || echo "cable $k: no answer"; done ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac
