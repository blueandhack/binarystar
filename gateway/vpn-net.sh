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
# The private exit (gateway/compose.private.yaml, PRIVATE): a fifth tunnel, to your own WireGuard
# server, for the sites on its list (/private/sites, which the hub writes). Their names are looked up
# through it, dnsmasq puts the addresses it answers into the ipset "private", and a new connection to
# one of those takes the private tunnel's mark instead of the NordVPN tunnel's. The list is read again
# every 5 s; a change flushes the set and restarts dnsmasq, and each site's addresses are looked up at
# once through both exits, so a browser that still has the old answer cached goes the new way too.
#
#   vpn-net.sh start          set up and wait (the container's command)
#   vpn-net.sh use <ip>       new connections, DNS and :8000 go to the tunnel at <ip> (on the link network)
#   vpn-net.sh count <ip>     connections still open through that tunnel
#   vpn-net.sh current        the tunnel in use
#   vpn-net.sh health         the tunnel in use is connected (the container's health check)
#   vpn-net.sh sites          apply the private exit's list now (the container does it every 5 s)
#
# From compose.vpn.yaml: NAME, LAN (the gateway network), LINK, TUNNELS (their link addresses), START
# (the tunnel to start on when host/vpn.py has written none for NAME in /rotate/routes), CODE=yes
# for the code runners' network, which may open no connection into the lab but LiteLLM's port,
# READ=yes for the page-reading network, which may open none into the lab at all, and
# PRIVATE, the private exit's link address (only with compose.private.yaml).
set -eu
D=/run/net
P=/private/sites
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
  [ -f $D/dnsmasq.pid ] && kill -HUP "$(cat $D/dnsmasq.pid)" 2>/dev/null || true   # rereads the servers file, empties its cache
  echo "$1" > $D/current
}

# DNS: through the tunnel in use, to its Gluetun's resolver, but the private exit's sites through
# that one (private.conf); the tools ask 127.0.0.1, and Open WebUI's resolver (gateway/resolver.py)
# asks vpn-read at its address. Started again when the list changes: dnsmasq reads its ipset lines
# only when it starts.
dns() {
  if [ -f $D/dnsmasq.pid ]; then
    pid=$(cat $D/dnsmasq.pid); kill "$pid" 2>/dev/null || true
    while kill -0 "$pid" 2>/dev/null; do sleep 0.1; done
    rm -f $D/dnsmasq.pid
  fi
  dnsmasq --no-resolv --no-hosts --servers-file=$D/dns --conf-file=$D/private.conf \
          --listen-address="127.0.0.1,$ME" --bind-interfaces --pid-file=$D/dnsmasq.pid --user=root
}

# The private exit's sites: one name per line (the first word; the hub adds when and by whom), each
# with all its subdomains.
names() { [ -r $P ] && awk '$1 ~ /^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$/ {print $1}' $P | sort -u || true; }

sites() {
  [ -n "${PRIVATE:-}" ] || return 0
  new=$(names | while read -r s; do echo "server=/$s/$PRIVATE"; echo "ipset=/$s/private"; done)
  [ "$new" = "$(cat $D/private.conf)" ] && return 0
  echo "$new" > $D/private.conf
  ipset flush private
  dns
  n=$(names | grep -c . || true)
  echo "$NAME: the private exit carries $n site(s)" >&2
  # Each site's addresses now, through dnsmasq (the private exit's answer, which dnsmasq adds to the
  # set) and through the NordVPN tunnel (the answer a browser may still have cached).
  for s in $(names); do
    for h in "$s" "www.$s"; do
      nslookup "$h" 127.0.0.1 >/dev/null 2>&1 || true
      nslookup "$h" "$(cat $D/current)" 2>/dev/null | awk '/^Address/ {print $NF}' | grep -E '^[0-9.]+$' \
        | while read -r a; do ipset add private "$a" -exist; done || true
    done
  done
}

start() {
  mkdir -p $D
  # A restart keeps the container's files (after a reboot, Docker restarts it rather than making a new
  # one), so dnsmasq's pid file from the last run is still here; use's kill -HUP would then hit a gone
  # process, and set -e would end the container in a restart loop (2026-12-14). Nothing runs yet.
  rm -f $D/dnsmasq.pid
  lan=$(dev_of "$LAN"); link=$(dev_of "$LINK")
  ME=$(ip -o -4 addr show dev "$lan" | awk '{split($4, a, "/"); print a[1]; exit}')

  # Routing: the two local networks directly, the rest by the connection's mark, a table per tunnel.
  ip rule add to "$LAN" lookup main pref 100
  ip rule add to "$LINK" lookup main pref 101
  for t in $TUNNELS; do
    ip route replace default via "$t" dev "$link" table "$(mark_of "$t")"
    ip rule add fwmark "$(mark_of "$t")" lookup "$(mark_of "$t")" pref 200
  done
  if [ -n "${PRIVATE:-}" ]; then
    ip route replace default via "$PRIVATE" dev "$link" table "$(mark_of "$PRIVATE")"
    ip rule add fwmark "$(mark_of "$PRIVATE")" lookup "$(mark_of "$PRIVATE")" pref 200
    ipset create private hash:ip timeout 3600 -exist   # an address dnsmasq gave, for an hour after
  fi

  # Marks: a new connection to the internet takes the tunnel in use (the rule in pick); every packet of
  # it after that goes the same way.
  iptables -t mangle -N pick
  iptables -t mangle -A pick -m mark --mark 0 -j MARK --set-mark 0
  iptables -t mangle -A OUTPUT -j CONNMARK --restore-mark
  iptables -t mangle -A OUTPUT -o lo -j RETURN
  iptables -t mangle -A OUTPUT -d "$LAN" -j RETURN
  iptables -t mangle -A OUTPUT -d "$LINK" -j RETURN
  if [ -n "${PRIVATE:-}" ]; then    # a site on the private exit's list: its tunnel, not the one in use
    iptables -t mangle -A OUTPUT -m mark --mark 0 -m set --match-set private dst \
             -j MARK --set-mark "$(mark_of "$PRIVATE")"
  fi
  iptables -t mangle -A OUTPUT -j pick
  iptables -t mangle -A OUTPUT -j CONNMARK --save-mark

  # Out. Docker's resolver (127.0.0.11) would ask the home network's, so the tools get none.
  iptables -A OUTPUT -d 127.0.0.11 -j DROP
  iptables -A OUTPUT -o lo -j ACCEPT
  if [ "${CODE:-}" = yes ] || [ "${READ:-}" = yes ]; then
    # The code runners: no new connection into the gateway network (pollux, every container) but
    # LiteLLM's port, which needs a key (Pi in the models' terminal); the page-reading browser: none
    # at all, so a page whose name is pointed into the lab after Open WebUI checked it (DNS
    # rebinding) reaches nothing there, and the browser can fetch pages itself, through the tunnel
    # (gateway/open-webui/web_route.py). Open WebUI reaching playwright, and the resolver asking
    # this network's DNS, are connections in, not out. On the link network, only the tunnels' DNS
    # and control server, whose every route but two reads needs VPN_CONTROL_KEY.
    if [ "${CODE:-}" = yes ]; then
      iptables -A OUTPUT -o "$lan" -d 10.77.10.1 -p tcp --dport 4000 -j ACCEPT
    fi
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
  iptables -t nat -A PREROUTING -i "$lan" -d "$ME" -j ctl
  iptables -t nat -A POSTROUTING -o "$link" -m conntrack --ctstate DNAT -j MASQUERADE
  iptables -A FORWARD -m conntrack --ctstate DNAT -j ACCEPT
  iptables -P FORWARD DROP

  # The tunnel to start on: the one host/vpn.py last moved this tool to, else START.
  t=$(awk -v n="$NAME" '$1 == n {print $2}' /rotate/routes 2>/dev/null || true)
  case " $TUNNELS " in *" $t "*) ;; *) t=$START ;; esac
  use "$t"

  echo "$ME" > $D/me
  : > $D/private.conf
  dns
  echo "nameserver 127.0.0.1" > /etc/resolv.conf
  echo "$NAME: on $t${PRIVATE:+, private exit at $PRIVATE}" >&2
  trap 'exit 0' TERM INT
  while :; do
    sites || echo "$NAME: applying the private exit's sites failed; again in 5 s" >&2
    sleep 5 & wait $!
  done
}

case "${1:-}" in
start) start ;;
use) use "$2" ;;
count)   # open connections only: no TIME_WAIT and the like; UDP that has seen an answer
  conntrack -L -m "$(mark_of "$2")" 2>/dev/null | grep -E '^tcp .* ESTABLISHED |^udp .*ASSURED' | grep -c . || true ;;
current) cat $D/current ;;
health) curl -sf -m 3 "http://$(cat $D/current):8000/v1/vpn/status" | grep -q '"running"' ;;
sites) ME=$(cat $D/me); sites ;;
*) sed -n '2,/^set -eu/p' "$0" | sed '$d'; exit 2 ;;
esac
