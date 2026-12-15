#!/bin/sh
# Binary Star: a chat tool's network with the VPN on (gateway/compose.vpn.yaml, host/vpn.py).
#
# vpn-search, vpn-read and vpn-code run this. Their tool runs inside their network (network_mode), so
# it keeps the address and name Open WebUI knows (searxng at 10.77.10.53, and so on), while its way out
# is one of the four Gluetun tunnels on the internal link network (10.77.11.0/24): this network routes
# what leaves for the internet to that tunnel, which sends it on through NordVPN.
#
# Moving to another tunnel (`use`) is a route change, not a restart: new connections take the new
# tunnel at once, and each open one keeps the tunnel it started on until it ends (its mark, below),
# so nothing in flight breaks. host/vpn.py connects the spare tunnel to a new server first, then
# moves the tool to it, and takes the old tunnel as the next spare once nothing is left on it.
#
# The kill switch: nothing leaves on the gateway network's side but to the gateway network, and the
# link network is internal, so with no tunnel up the tool reaches nothing, never the home line.
#
#   vpn-net.sh start          set up and wait (the container's command)
#   vpn-net.sh use <ip>       new connections, DNS and :8000 go to the tunnel at <ip> (on the link network)
#   vpn-net.sh count <ip>     connections still open through that tunnel
#   vpn-net.sh current        the tunnel in use
#   vpn-net.sh health         the tunnel in use is connected (the container's health check)
#
# From compose.vpn.yaml: NAME, LAN (the gateway network), LINK, TUNNELS (their link addresses), START
# (the tunnel to start on when host/vpn.py has written none for NAME in /rotate/routes), and CODE=yes
# for the code runners' network, which may open no connection into the lab but LiteLLM's port.
set -eu
D=/run/net
mark_of() { echo "${1##*.}"; }                                 # a tunnel's mark and table: its last octet
dev_of() { ip -o -4 route show "$1" | awk '{print $3; exit}'; }

use() {
  case " $TUNNELS " in *" $1 "*) ;; *) echo "not a tunnel: $1" >&2; exit 2 ;; esac
  # main's default route only lets a new connection's first route lookup through (a packet is routed
  # once before mangle marks it, then again by its mark); it leads to a tunnel too, never home
  ip route replace default via "$1" table main
  iptables -t mangle -R pick 1 -m mark --mark 0 -j MARK --set-mark "$(mark_of "$1")"
  iptables -t nat -R ctl 1 -p tcp --dport 8000 -j DNAT --to-destination "$1:8000"
  echo "server=$1" > $D/dns.tmp && mv $D/dns.tmp $D/dns
  [ -f $D/dnsmasq.pid ] && kill -HUP "$(cat $D/dnsmasq.pid)"   # rereads the servers file, empties its cache
  echo "$1" > $D/current
}

start() {
  mkdir -p $D
  # A restart keeps the container's files (after a reboot, Docker restarts it rather than making a new
  # one), so dnsmasq's pid file from the last run is still here; use's kill -HUP would then hit a gone
  # process, and set -e would end the container in a restart loop (2026-12-14). Nothing runs yet.
  rm -f $D/dnsmasq.pid
  lan=$(dev_of "$LAN"); link=$(dev_of "$LINK")
  me=$(ip -o -4 addr show dev "$lan" | awk '{split($4, a, "/"); print a[1]; exit}')

  # Routing: the two local networks directly, the rest by the connection's mark, a table per tunnel.
  ip rule add to "$LAN" lookup main pref 100
  ip rule add to "$LINK" lookup main pref 101
  for t in $TUNNELS; do
    ip route replace default via "$t" dev "$link" table "$(mark_of "$t")"
    ip rule add fwmark "$(mark_of "$t")" lookup "$(mark_of "$t")" pref 200
  done

  # Marks: a new connection to the internet takes the tunnel in use (the rule in pick); every packet of
  # it after that goes the same way.
  iptables -t mangle -N pick
  iptables -t mangle -A pick -m mark --mark 0 -j MARK --set-mark 0
  iptables -t mangle -A OUTPUT -j CONNMARK --restore-mark
  iptables -t mangle -A OUTPUT -o lo -j RETURN
  iptables -t mangle -A OUTPUT -d "$LAN" -j RETURN
  iptables -t mangle -A OUTPUT -d "$LINK" -j RETURN
  iptables -t mangle -A OUTPUT -j pick
  iptables -t mangle -A OUTPUT -j CONNMARK --save-mark

  # Out. Docker's resolver (127.0.0.11) would ask the home network's, so the tools get none.
  iptables -A OUTPUT -d 127.0.0.11 -j DROP
  iptables -A OUTPUT -o lo -j ACCEPT
  if [ "${CODE:-}" = yes ]; then
    # The code runners: no new connection into the gateway network (pollux, every container) but
    # LiteLLM's port, which needs a key (Pi in the models' terminal); on the link network, only the
    # tunnels' DNS and control server, whose every route but two reads needs VPN_CONTROL_KEY.
    iptables -A OUTPUT -o "$lan" -d 10.77.10.1 -p tcp --dport 4000 -j ACCEPT
    iptables -A OUTPUT -o "$lan" -d "$LAN" -m conntrack --ctstate NEW -j DROP
    iptables -A OUTPUT -o "$link" -d "$LINK" -p udp --dport 53 -j ACCEPT
    iptables -A OUTPUT -o "$link" -d "$LINK" -p tcp -m multiport --dports 53,8000 -j ACCEPT
    iptables -A OUTPUT -o "$link" -d "$LINK" -m conntrack --ctstate NEW -j DROP
  fi
  iptables -A OUTPUT -o "$lan" -d "$LAN" -j ACCEPT
  iptables -A OUTPUT -o "$link" -j ACCEPT
  iptables -P OUTPUT DROP

  # In: the gateway network reaches the tool; nothing opens a connection from the link network.
  iptables -A INPUT -i "$link" -m conntrack --ctstate NEW -j DROP

  # :8000 on this address is the control server of the tunnel in use, where the hub and the chat
  # page's badge read the tool's exit (gateway/gluetun-auth.toml), as when the tool ran in Gluetun.
  iptables -t nat -N ctl
  iptables -t nat -A ctl -p tcp --dport 8000 -j RETURN
  iptables -t nat -A PREROUTING -i "$lan" -d "$me" -j ctl
  iptables -t nat -A POSTROUTING -o "$link" -m conntrack --ctstate DNAT -j MASQUERADE
  iptables -A FORWARD -m conntrack --ctstate DNAT -j ACCEPT
  iptables -P FORWARD DROP

  # The tunnel to start on: the one host/vpn.py last moved this tool to, else START.
  t=$(awk -v n="$NAME" '$1 == n {print $2}' /rotate/routes 2>/dev/null || true)
  case " $TUNNELS " in *" $t "*) ;; *) t=$START ;; esac
  use "$t"

  # DNS: through the tunnel in use, to its Gluetun's resolver; the tools ask 127.0.0.1, and Open
  # WebUI's resolver (gateway/resolver.py) asks vpn-read at its address.
  dnsmasq --no-resolv --no-hosts --servers-file=$D/dns --listen-address="127.0.0.1,$me" --bind-interfaces \
          --pid-file=$D/dnsmasq.pid --user=root
  echo "nameserver 127.0.0.1" > /etc/resolv.conf
  echo "$NAME: on $t" >&2
  trap 'exit 0' TERM INT
  sleep infinity & wait
}

case "${1:-}" in
start) start ;;
use) use "$2" ;;
count)   # open connections only: no TIME_WAIT and the like; UDP that has seen an answer
  conntrack -L -m "$(mark_of "$2")" 2>/dev/null | grep -E '^tcp .* ESTABLISHED |^udp .*ASSURED' | grep -c . || true ;;
current) cat $D/current ;;
health) curl -sf -m 3 "http://$(cat $D/current):8000/v1/vpn/status" | grep -q '"running"' ;;
*) sed -n '2,/^set -eu/p' "$0" | sed '$d'; exit 2 ;;
esac
