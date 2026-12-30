#!/usr/bin/env bash
# Binary Star host firewall: the web pages and model servers answer only the boxes' own networks.
#
# Runs as the bstar-firewall service on both boxes (install: sudo ./host/firewall.sh install, or
# make firewall). It loads one nftables table of its own, inet bstar_fw, and touches nothing else:
# Docker's and Tailscale's rules stay as they are.
#
# A new connection to this box is let in when it comes
#
#   over Tailscale            tailscale0: the Mac, the phone and the other devices on the tailnet
#   over the link             10.77.0.0/30, and only on the port that holds the link address
#   over the USB4 cables      10.77.20.0/30 and 10.77.21.0/30, only to the ports of DeepSeek's two halves
#   from a container          docker0 and the compose networks (br-*)
#   from this box itself      lo
#   from the NAS              the NFS server in /etc/fstab (lock callbacks, restart notices)
#
# From the home network (Wi-Fi or a router cable) only these get in: ssh (22) and the pages that
# have their own login: the hub (80, which also serves the Models page at /models/), Open WebUI
# (3000), Grafana (3001) and LiteLLM (4000), so http://castor.local/ and http://pollux.local/ work;
# plus ping, IPv6 neighbour discovery, DHCP, mDNS and Tailscale's direct connections (UDP 41641).
# The ones with no login are dropped from there: llama-swap :8080, cluster :8081, the fetcher :8090
# (which answers only the hub and the other box anyway), Prometheus :9090, node-exporter :9100,
# rpcbind :111. Open those over Tailscale (http://castor:8080 etc.); the hub links them that way.
#
# The rules guard only traffic addressed to this box, before Docker's port forwarding, so they cover
# published container ports too (ufw can't: Docker's forwarding goes around it). Traffic the box
# routes for the other one (uplink.sh's shared router cable) passes untouched. Replies to
# connections the box made itself always get back in.
#
#   sudo ./host/firewall.sh install     # install, load now and at every boot (before the network)
#   sudo ./host/firewall.sh uninstall   # remove the service and the table: everything open again
#   sudo ./host/firewall.sh status      # loaded or not, and how much it has dropped
#   ./host/firewall.sh rules            # print the rules it would load
#
# To let one more port in from the home network: add it to LAN_TCP / LAN_UDP below and run
# install again. Dropped connections are logged (at most 6 a minute): journalctl -k -g bstar-fw
set -u

TABLE="inet bstar_fw"
LINKNET=10.77.0.0/30
CABLENET="10.77.20.0/30, 10.77.21.0/30"   # cluster/cables.sh
CABLE_TCP=29620-29660                      # cluster/strixfold.sh
LAN_TCP="22, 80, 3000, 3001, 4000"   # ssh, hub, Open WebUI, Grafana, LiteLLM (each asks for a login)
LAN_UDP="68, 546, 5353, 41641"   # DHCP, DHCPv6, mDNS, Tailscale direct

nas_hosts() {   # the NFS servers this box mounts (IPv4 addresses, comma separated)
  # An address is used as it is: at boot this runs before name lookups work, and getent then
  # printed nothing even for an address, so the NAS rule was left out until the next reload.
  findmnt --fstab -t nfs,nfs4 -no SOURCE 2>/dev/null | cut -d: -f1 | sort -u |
    while read -r h; do
      if [[ "$h" =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then echo "$h"; else getent ahostsv4 "$h" | awk 'NR==1{print $1}'; fi
    done | paste -sd, -
}

rules() {
  local nas; nas=$(nas_hosts)
  cat <<EOF
table $TABLE
delete table $TABLE
table $TABLE {
  chain guard {
    # mangle priority: after conntrack, before Docker's DNAT, so published ports are matched too
    type filter hook prerouting priority mangle; policy accept;

    fib daddr type != local accept              # routed for the other box, broadcast, multicast
    iif lo accept
    ct state established,related accept         # replies to this box's own connections

    iifname "tailscale0" accept
    iifname "docker0" accept
    iifname "br-*" accept
    ip saddr $LINKNET fib saddr . iif oif exists accept   # the link, on the port the link is on
    iifname "thunderbolt*" ip saddr { $CABLENET } tcp dport $CABLE_TCP accept   # the USB4 cables
$( [ -n "$nas" ] && echo "    ip saddr { $nas } accept                    # the NAS" )

    meta l4proto { icmp, ipv6-icmp } accept     # ping, path MTU, IPv6 neighbour discovery
    tcp dport { $LAN_TCP } accept
    udp dport { $LAN_UDP } accept

    limit rate 6/minute burst 6 packets log prefix "bstar-fw drop: " level info
    counter drop
  }
}
EOF
}

need_root() { [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }; }

apply() {
  need_root
  rules | nft -f - && echo "bstar-fw: loaded"
}

off() {
  need_root
  nft delete table $TABLE 2>/dev/null; echo "bstar-fw: removed, everything open"
}

status() {
  if nft list table $TABLE >/dev/null 2>&1; then
    echo "firewall: on"
    nft list table $TABLE | awk '/counter packets/{print "  dropped from the home network: " $3 " packets"}'
    echo "  service: $(systemctl is-enabled bstar-firewall 2>/dev/null || echo not installed)"
  else
    echo "firewall: off"
  fi
}

do_install() {
  need_root
  install -m 755 "$0" /usr/local/sbin/bstar-firewall
  cat > /etc/systemd/system/bstar-firewall.service <<'EOF'
[Unit]
Description=Binary Star: host firewall, pages and models for Tailscale and the link only (host/firewall.sh)
DefaultDependencies=no
After=local-fs.target
Before=network-pre.target shutdown.target
Wants=network-pre.target
Conflicts=shutdown.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/bstar-firewall apply
ExecReload=/usr/local/sbin/bstar-firewall apply
ExecStop=/usr/local/sbin/bstar-firewall off

[Install]
WantedBy=sysinit.target
EOF
  systemctl daemon-reload
  systemctl enable bstar-firewall >/dev/null 2>&1
  systemctl restart bstar-firewall
  echo "bstar-firewall installed and loaded; see: sudo $0 status"
}

do_uninstall() {
  need_root
  systemctl disable --now bstar-firewall 2>/dev/null
  rm -f /etc/systemd/system/bstar-firewall.service /usr/local/sbin/bstar-firewall
  systemctl daemon-reload
  off
}

case "${1:-status}" in
  apply) apply ;;
  off) off ;;
  rules) rules ;;
  status) status ;;
  install) do_install ;;
  uninstall) do_uninstall ;;
  *) sed -n '2,37p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
