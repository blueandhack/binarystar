#!/usr/bin/env bash
# Binary Star networking, automatic: which port is which, and sharing a router cable.
#
# Runs as the bstar-uplink service on both boxes (install: sudo ./host/uplink.sh install, or
# make uplink). Every 5 seconds it looks at every Ethernet port and decides what it is plugged into:
#
#   router port   it got an address from the router (DHCP)
#   link port     it has a cable but no DHCP for 10 s: the cable to the other box. It gets this
#                 box's link address (castor 10.77.0.1, pollux 10.77.0.2, from /etc/hosts) and
#                 jumbo frames, wherever it is plugged in; the address moves if the cable moves.
#   unplugged     no cable
#
# Every Ethernet port also gets fq_codel, which sends each connection's packets in turn. With the
# default (pfifo_fast, one queue of up to 1000 packets) a big copy or download on the router
# cable fills the queue and every other connection of both boxes waits behind it.
#
# Then it picks the box's role:
#
#   gateway   one of its ports reaches the router: it forwards the other box's traffic out of it
#             (NAT, so the router needs no setup). If that cable came up slower than SLOW_MBPS
#             (1000: a damaged or old cable falls back to 100 Mb/s) and the box's Wi-Fi also
#             reaches the router, its internet and LAN traffic, IPv4 and IPv6, and the other box's,
#             leave by Wi-Fi instead (state "gateway-wifi"; a 960 Mb/s Wi-Fi link downloaded 5x
#             faster than a 100 Mb/s cable). Connections made to the cable's address are still
#             answered over the cable. Back on the cable within ~10 s if the Wi-Fi stops reaching
#             the router; SLOW_MBPS=0 in the service's environment turns this off.
#   client    no router cable, but the other box is a working gateway: IPv4 internet and LAN
#             traffic goes over the link and out of the other box's cable instead of Wi-Fi
#   wifi      neither: plain Wi-Fi
#
# Any cable in any port, plugged or pulled at any time: both boxes follow within ~10-15 s.
# Both boxes cabled: each uses its own. Nothing is written to netplan; the ports just run DHCP
# (the installer's "en*" rule). Stopping the service (uninstall) leaves plain Wi-Fi plus DHCP.
#
#   sudo ./host/uplink.sh install     # install and start the service on this box
#   sudo ./host/uplink.sh uninstall   # stop it and remove its routes and rules (the link address stays
#                                     # until the next reboot; nothing else sets it after that)
#   ./host/uplink.sh status           # ports, role, and where traffic goes
#
# Details:
# - Connections made to the box's Wi-Fi address are answered over Wi-Fi, so ssh, the hub and
#   Grafana keep working on either address.
# - Open connections keep their path; new ones take the new path. To move the NAS mount to the
#   cable at once: sudo ss -K dst <NAS> dport = 2049 (the kernel reconnects by itself).
# - IPv6 internet is off on a client (the router can't route IPv6 to the link), so programs use
#   IPv4 through the cable at once. Tailscale is untouched (its rules come first).
set -u

EVERY=${EVERY:-5}
GRACE=${GRACE:-10}             # seconds with a cable and no DHCP before a port counts as the link
LINKNET=10.77.0.0/30
PROBE_TABLE=177                # "everything via the other box", used to test it
WIFI_TABLE=178                 # replies to connections that arrived over Wi-Fi
CABLE_TABLE=179                # replies to connections that arrived over a slow router cable
PROBE_PREF=5300                # after Tailscale's rules (5210-5270), before main (32766)
WIFI_PREF=5310
CABLE_PREF=5320
SLOW_MBPS=${SLOW_MBPS:-1000}   # a router cable slower than this hands the internet to Wi-Fi (0: never)
STATE=/run/bstar-uplink        # role, read by host/status.py
PORTS_FILE=/run/bstar-uplink.ports

declare -A UP_SINCE
ROLE=wifi LINK_PORT= WIRED= ROUTER= LAN= ME= PEER= WIFI=
ROUTER_PORTS=()
C_LAN= C_ROUTER=               # what client_on routed, so client_off removes exactly that
USE_WIFI= VIA_WIFI= WFAILS=0   # a gateway with a slow cable: should / does its traffic leave by Wi-Fi
W_DEV= W_LAN= W_ROUTER= W_V6=  # what wifi_uplink_on routed, so wifi_uplink_off removes exactly that

log() { echo "uplink: $*"; }

fair_queues() { # fq_codel on every Ethernet port (the ports keep pfifo_fast from before sysctl ran)
  local p
  for p in $(eth_ports); do
    tc qdisc show dev "$p" root 2>/dev/null | grep -q fq_codel || tc qdisc replace dev "$p" root fq_codel 2>/dev/null
  done
}

# ------------------------------------------------------------------ what is plugged where

identity() {   # this box's link address from /etc/hosts (<hostname>-link), and the other end
  ME=$(getent ahostsv4 "$(hostname -s)-link" 2>/dev/null | awk 'NR==1{print $1}')
  case "$ME" in
    10.77.0.1) PEER=10.77.0.2 ;;
    10.77.0.2) PEER=10.77.0.1 ;;
    *) PEER= ;;
  esac
}

eth_ports() {  # physical, wired: has a device, not wireless, not a Thunderbolt cable
  local i
  for i in /sys/class/net/*; do
    # thunderbolt-net (thunderbolt0, 1...) loads by itself when a USB4 or Thunderbolt cable joins the
    # boxes. It is for tests, not the link: counted here, each box could put its link address on a
    # different cable and the boxes would lose each other.
    [ "$(basename "$(readlink -f "$i/device/subsystem" 2>/dev/null)")" = thunderbolt ] && continue
    [ -e "$i/device" ] && [ ! -d "$i/wireless" ] && [ "$(cat "$i/type" 2>/dev/null)" = 1 ] && basename "$i"
  done
}

wifi_port() {
  local i
  for i in /sys/class/net/*; do [ -d "$i/wireless" ] && { basename "$i"; return; }; done
}

carrier() { [ "$(cat "/sys/class/net/$1/carrier" 2>/dev/null)" = 1 ]; }
speed() { local s; s=$(cat "/sys/class/net/$1/speed" 2>/dev/null); [ "${s:-0}" -gt 0 ] 2>/dev/null && echo "$s" || echo 0; }
has_lease() { ip -4 -o addr show dev "$1" scope global dynamic 2>/dev/null | grep -q inet; }
has_link_ip() { [ -n "$ME" ] && ip -4 -o addr show dev "$1" 2>/dev/null | grep -q " $ME/"; }
subnet_of() { ip -4 route show dev "$1" proto kernel scope link 2>/dev/null | awk '$1 !~ /^10\.77\./{print $1; exit}'; }

classify() {   # sets ROUTER_PORTS (fastest first) and LINK_PORT
  local now p rp=() lp=() s
  now=$(date +%s)
  ROUTER_PORTS=() LINK_PORT=
  for p in $(eth_ports); do
    if ! carrier "$p"; then unset "UP_SINCE[$p]"; continue; fi
    [ -n "${UP_SINCE[$p]:-}" ] || UP_SINCE[$p]=$now
    if has_lease "$p"; then
      rp+=("$(speed "$p") $p")
    elif has_link_ip "$p" || [ $((now - UP_SINCE[$p])) -ge "$GRACE" ]; then
      lp+=("$(speed "$p") $p")
    fi
  done
  [ ${#rp[@]} -gt 0 ] && mapfile -t ROUTER_PORTS < <(printf '%s\n' "${rp[@]}" | sort -rn | awk '{print $2}')
  for s in "${lp[@]}"; do has_link_ip "${s#* }" && LINK_PORT=${s#* }; done      # keep it where it is
  if [ -z "$LINK_PORT" ] && [ ${#lp[@]} -gt 0 ]; then
    LINK_PORT=$(printf '%s\n' "${lp[@]}" | sort -rn | awk 'NR==1{print $2}')
  fi
  return 0
}

place_link() { # the link address and jumbo frames on LINK_PORT only
  local p
  [ -n "$ME" ] || return 0
  for p in $(eth_ports); do
    if [ "$p" != "$LINK_PORT" ]; then
      if has_link_ip "$p"; then ip addr del "$ME/30" dev "$p" 2>/dev/null; log "link address off $p"; fi
      [ "$(cat "/sys/class/net/$p/mtu")" -gt 1500 ] && ip link set "$p" mtu 1500
    fi
  done
  if [ -n "$LINK_PORT" ]; then
    [ "$(cat "/sys/class/net/$LINK_PORT/mtu")" = 9000 ] || ip link set "$LINK_PORT" mtu 9000
    if ! has_link_ip "$LINK_PORT"; then
      ip addr add "$ME/30" dev "$LINK_PORT" 2>/dev/null && log "link cable found on $LINK_PORT ($ME)"
    fi
  fi
  return 0
}

find_router() { # the router, its network, and a router port that really reaches it
  local p r
  r=$(ip -4 route show default 2>/dev/null | grep -v "via ${PEER:-none} " | awk '/ via /{for(i=1;i<NF;i++) if($i=="via"){print $(i+1); exit}}')
  [ -n "$r" ] && ROUTER=$r
  WIRED=
  for p in "${ROUTER_PORTS[@]}"; do
    [ -n "$ROUTER" ] || break
    if ping -n -q -c 1 -W 1 -I "$p" "$ROUTER" >/dev/null 2>&1 || ping -n -q -c 1 -W 2 -I "$p" "$ROUTER" >/dev/null 2>&1; then
      WIRED=$p; break
    fi
  done
  WIFI=$(wifi_port)
  LAN=$( { [ -n "$WIRED" ] && subnet_of "$WIRED"; [ -n "$WIFI" ] && subnet_of "$WIFI"; } | head -1)
  [ -n "$LAN" ] || LAN=$C_LAN
  # A slow router cable: use the Wi-Fi instead while it reaches the router (one lost ping is not
  # a lost Wi-Fi). Its LAN must be the cable's, so the router and the NAS stay the same.
  USE_WIFI=
  if [ -n "$WIRED" ] && [ "$SLOW_MBPS" -gt 0 ] 2>/dev/null && [ "$(speed "$WIRED")" -lt "$SLOW_MBPS" ] \
     && [ -n "$WIFI" ] && has_lease "$WIFI" && [ "$(subnet_of "$WIFI")" = "$LAN" ]; then
    if ping -n -q -c 1 -W 1 -I "$WIFI" "$ROUTER" >/dev/null 2>&1 || ping -n -q -c 1 -W 2 -I "$WIFI" "$ROUTER" >/dev/null 2>&1; then
      USE_WIFI=1 WFAILS=0
    elif [ -n "$VIA_WIFI" ] && [ $((WFAILS += 1)) -lt 2 ]; then
      USE_WIFI=1
    fi
  fi
  return 0
}

# ------------------------------------------------------------------ client: use the other box

peer_ok() {    # the other box forwards for us: reach the router through it, from our link address
  [ -n "$PEER" ] && [ -n "$LINK_PORT" ] && [ -n "$ROUTER" ] || return 1
  ip route replace table $PROBE_TABLE "$LINKNET" dev "$LINK_PORT"
  ip route replace table $PROBE_TABLE default via "$PEER" dev "$LINK_PORT" mtu 1500
  ip rule show pref $PROBE_PREF | grep -q . || ip rule add pref $PROBE_PREF from "$ME" lookup $PROBE_TABLE
  ping -n -q -c 1 -W 1 -I "$ME" "$ROUTER" >/dev/null 2>&1 || ping -n -q -c 1 -W 2 -I "$ME" "$ROUTER" >/dev/null 2>&1
}

client_on() {  # re-asserted every pass: networkd may drop routes it didn't make
  local w=
  if [ -n "$C_LAN$C_ROUTER" ] && { [ "$C_LAN" != "$LAN" ] || [ "$C_ROUTER" != "$ROUTER" ]; }; then client_off; fi
  C_LAN=$LAN C_ROUTER=$ROUTER
  ip route replace default via "$PEER" metric 50 mtu 1500
  [ -n "$LAN" ] && ip route replace "$LAN" via "$PEER" metric 50 mtu 1500
  ip route replace "$ROUTER" via "$PEER" metric 50 mtu 1500     # DHCP adds a /32 for the router
  ip -6 route replace unreachable default metric 1
  [ -n "$WIFI" ] && w=$(ip -4 -o addr show dev "$WIFI" scope global | awk '{print $4}' | cut -d/ -f1 | head -1)
  if [ -n "$w" ] && [ -n "$LAN" ]; then
    ip route replace table $WIFI_TABLE "$LAN" dev "$WIFI" src "$w"
    ip route replace table $WIFI_TABLE default via "$ROUTER" dev "$WIFI"
    if ! ip rule show pref $WIFI_PREF | grep -q "from $w "; then
      while ip rule del pref $WIFI_PREF 2>/dev/null; do :; done
      ip rule add pref $WIFI_PREF from "$w" lookup $WIFI_TABLE
    fi
  fi
}

client_off() {
  [ -n "$PEER" ] && ip route del default via "$PEER" metric 50 2>/dev/null
  [ -n "$C_LAN" ] && ip route del "$C_LAN" via "$PEER" metric 50 2>/dev/null
  [ -n "$C_ROUTER" ] && ip route del "$C_ROUTER" via "$PEER" metric 50 2>/dev/null
  ip -6 route del unreachable default metric 1 2>/dev/null
  while ip rule del pref $WIFI_PREF 2>/dev/null; do :; done
  ip route flush table $WIFI_TABLE 2>/dev/null
  C_LAN= C_ROUTER=
}

# ------------------------------------------------------------------ gateway: share our cable

fwd_chain() { iptables -n -L DOCKER-USER >/dev/null 2>&1 && echo DOCKER-USER || echo FORWARD; }

ensure() {     # ensure <table> <chain> <rule...>: add the rule unless it is already there
  local t=$1 c=$2; shift 2
  iptables -t "$t" -C "$c" "$@" 2>/dev/null || iptables -t "$t" -A "$c" "$@"
}

gateway_on() { # re-asserted every pass, so a Docker restart or a firewall reload can't undo it.
  # The rules name no port: they follow whichever port is the link and whichever reaches the router.
  local c; c=$(fwd_chain)
  sysctl -qw net.ipv4.ip_forward=1
  iptables -N BSTAR-FWD 2>/dev/null; iptables -t nat -N BSTAR-NAT 2>/dev/null; iptables -t mangle -N BSTAR-MSS 2>/dev/null
  ensure filter BSTAR-FWD -s "$LINKNET" ! -d "$LINKNET" -j ACCEPT
  ensure filter BSTAR-FWD -d "$LINKNET" -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
  ensure nat BSTAR-NAT -s "$LINKNET" ! -d "$LINKNET" -j MASQUERADE
  ensure mangle BSTAR-MSS -s "$LINKNET" -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
  iptables -C "$c" -j BSTAR-FWD 2>/dev/null || iptables -I "$c" 1 -j BSTAR-FWD
  iptables -t nat -C POSTROUTING -j BSTAR-NAT 2>/dev/null || iptables -t nat -I POSTROUTING 1 -j BSTAR-NAT
  iptables -t mangle -C FORWARD -j BSTAR-MSS 2>/dev/null || iptables -t mangle -I FORWARD 1 -j BSTAR-MSS
}

gateway_off() { # empty chains forward nothing; ip_forward stays as Docker set it
  iptables -F BSTAR-FWD 2>/dev/null; iptables -t nat -F BSTAR-NAT 2>/dev/null; iptables -t mangle -F BSTAR-MSS 2>/dev/null
  return 0
}

wifi_uplink_on() { # re-asserted every pass. Routes at metric 40 come before DHCP's (cable 100,
  # Wi-Fi 600), so the box's own traffic and the other box's (NAT names no port) leave by Wi-Fi.
  local w c v6
  w=$(ip -4 -o addr show dev "$WIFI" scope global | awk '{print $4}' | cut -d/ -f1 | head -1)
  c=$(ip -4 -o addr show dev "$WIRED" scope global | awk '{print $4}' | cut -d/ -f1 | head -1)
  [ -n "$w" ] && [ -n "$LAN" ] && [ -n "$ROUTER" ] || return 0
  v6=$(ip -6 route show default dev "$WIFI" proto ra 2>/dev/null | awk '/ via /{for(i=1;i<NF;i++) if($i=="via"){print $(i+1); exit}}')
  if [ -n "$W_DEV" ] && { [ "$W_DEV" != "$WIFI" ] || [ "$W_LAN" != "$LAN" ] || [ "$W_ROUTER" != "$ROUTER" ] || [ "$W_V6" != "$v6" ]; }; then
    wifi_uplink_off
  fi
  W_DEV=$WIFI W_LAN=$LAN W_ROUTER=$ROUTER W_V6=$v6
  ip route replace default via "$ROUTER" dev "$WIFI" metric 40
  ip route replace "$LAN" dev "$WIFI" src "$w" metric 40
  ip route replace "$ROUTER" dev "$WIFI" src "$w" metric 40     # DHCP adds a /32 for the router
  [ -n "$v6" ] && ip -6 route replace default via "$v6" dev "$WIFI" metric 40
  if [ -n "$c" ]; then                                           # answer the cable's address over the cable
    ip route replace table $CABLE_TABLE "$LAN" dev "$WIRED" src "$c"
    ip route replace table $CABLE_TABLE default via "$ROUTER" dev "$WIRED"
    if ! ip rule show pref $CABLE_PREF | grep -q "from $c "; then
      while ip rule del pref $CABLE_PREF 2>/dev/null; do :; done
      ip rule add pref $CABLE_PREF from "$c" lookup $CABLE_TABLE
    fi
  fi
}

wifi_uplink_off() {
  if [ -n "$W_DEV" ]; then
    ip route del default via "$W_ROUTER" dev "$W_DEV" metric 40 2>/dev/null
    ip route del "$W_LAN" dev "$W_DEV" metric 40 2>/dev/null
    ip route del "$W_ROUTER" dev "$W_DEV" metric 40 2>/dev/null
    [ -n "$W_V6" ] && ip -6 route del default via "$W_V6" dev "$W_DEV" metric 40 2>/dev/null
  fi
  if ip rule show pref $CABLE_PREF | grep -q .; then
    while ip rule del pref $CABLE_PREF 2>/dev/null; do :; done
    ip route flush table $CABLE_TABLE 2>/dev/null
  fi
  W_DEV= W_LAN= W_ROUTER= W_V6=
  return 0
}

cleanup() {    # back to plain DHCP + Wi-Fi (the link address stays unless "all")
  local p w r
  identity
  client_off; gateway_off; wifi_uplink_off
  w=$(wifi_port)     # Wi-Fi routes a run that was killed left behind (only this script uses metric 40)
  if [ -n "$w" ]; then
    ip -4 route show dev "$w" | grep -E " metric 40( |$)" | while read -r r; do ip route del $r dev "$w" 2>/dev/null; done
    ip -6 route show default dev "$w" | grep -E " metric 40( |$)" | while read -r r; do ip -6 route del $r dev "$w" 2>/dev/null; done
  fi
  while ip rule del pref $PROBE_PREF 2>/dev/null; do :; done
  ip route flush table $PROBE_TABLE 2>/dev/null
  iptables -D "$(fwd_chain)" -j BSTAR-FWD 2>/dev/null; iptables -X BSTAR-FWD 2>/dev/null
  iptables -t nat -D POSTROUTING -j BSTAR-NAT 2>/dev/null; iptables -t nat -X BSTAR-NAT 2>/dev/null
  iptables -t mangle -D FORWARD -j BSTAR-MSS 2>/dev/null; iptables -t mangle -X BSTAR-MSS 2>/dev/null
  if [ "${1:-}" = all ]; then
    for p in $(eth_ports); do has_link_ip "$p" && ip addr del "$ME/30" dev "$p"; done
  fi
  rm -f "$STATE" "$PORTS_FILE"
  return 0
}

# ------------------------------------------------------------------ loop

run() {
  local fails=0 want p desc last_desc= st
  cleanup
  trap 'log "stopping, back to plain routing"; cleanup; exit 0' TERM INT
  identity
  [ -n "$ME" ] || log "no $(hostname -s)-link in /etc/hosts: the link to the other box is not managed"
  log "started"
  echo wifi > "$STATE"
  while true; do
    identity
    classify
    place_link
    fair_queues
    find_router
    if [ -n "$WIRED" ]; then
      want=gateway; fails=0
    elif peer_ok; then
      want=client; fails=0
    elif [ "$ROLE" = client ] && [ $((fails += 1)) -lt 2 ]; then
      want=client                                   # one lost ping is not a lost cable
    else
      want=wifi
    fi
    if [ "$want" != "$ROLE" ]; then
      case "$ROLE" in gateway) gateway_off; wifi_uplink_off; VIA_WIFI= ;; client) client_off ;; esac
      if [ "$want" = gateway ]; then
        while ip rule del pref $PROBE_PREF 2>/dev/null; do :; done
        ip route flush table $PROBE_TABLE 2>/dev/null
      fi
      log "$ROLE -> $want"
      ROLE=$want
    fi
    case "$ROLE" in
      gateway)
        gateway_on
        if [ -n "$USE_WIFI" ]; then
          [ -n "$VIA_WIFI" ] || log "router cable $WIRED is $(speed "$WIRED") Mb/s, under $SLOW_MBPS: traffic leaves by Wi-Fi ($WIFI)"
          VIA_WIFI=1; wifi_uplink_on
        elif [ -n "$VIA_WIFI" ]; then
          log "traffic leaves by the router cable $WIRED again"; VIA_WIFI=; wifi_uplink_off
        fi ;;
      client) client_on ;;
    esac
    st=$ROLE; [ "$ROLE" = gateway ] && [ -n "$VIA_WIFI" ] && st=gateway-wifi
    [ "$(cat "$STATE" 2>/dev/null)" = "$st" ] || echo "$st" > "$STATE"
    desc=""
    for p in $(eth_ports); do
      if [ "$p" = "$LINK_PORT" ]; then desc+="$p=link "
      elif [ "$p" = "$WIRED" ] && [ -n "$VIA_WIFI" ]; then desc+="$p=router(slow) "
      elif [ "$p" = "$WIRED" ]; then desc+="$p=router "
      elif [[ " ${ROUTER_PORTS[*]:-} " == *" $p "* ]]; then desc+="$p=router(no-reply) "
      elif carrier "$p"; then desc+="$p=waiting "
      else desc+="$p=unplugged "; fi
    done
    [ -n "$VIA_WIFI" ] && desc+="$WIFI=internet "
    echo "$desc" > "$PORTS_FILE"
    if [ "$desc" != "$last_desc" ]; then log "ports: $desc"; last_desc=$desc; fi
    sleep "$EVERY"
  done
}

status() {
  local role ports p n nas
  role=$(cat "$STATE" 2>/dev/null || echo "not running")
  ports=$(cat "$PORTS_FILE" 2>/dev/null)
  identity
  echo "role: $role"
  case "$role" in
    gateway) echo "  sharing this box's router cable with the other box ($PEER)" ;;
    gateway-wifi) echo "  the router cable is slower than ${SLOW_MBPS} Mb/s: this box's traffic and the other box's ($PEER) leave by Wi-Fi" ;;
    client) echo "  using the other box's router cable over the link ($PEER)" ;;
    wifi) echo "  on Wi-Fi: no router cable on either box" ;;
  esac
  for p in $ports; do
    n=${p%%=*}
    echo "  port $n: ${p#*=}$(carrier "$n" && [ "$(speed "$n")" -gt 0 ] && echo ", $(speed "$n") Mb/s")"
  done
  nas=$(findmnt --fstab -t nfs,nfs4 -no SOURCE 2>/dev/null | head -1 | cut -d: -f1)   # the NAS, from /etc/fstab
  for p in 1.1.1.1 $nas "$PEER"; do
    [ -n "$p" ] && echo "  to $p: $(ip route get "$p" 2>/dev/null | head -1 | sed 's/ uid.*//')"
  done
}

do_install() {
  [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
  install -m 755 "$0" /usr/local/sbin/bstar-uplink
  cat > /etc/systemd/system/bstar-uplink.service <<'EOF'
[Unit]
Description=Binary Star: find the link and router ports, share a router cable (host/uplink.sh)
After=network-online.target docker.service
Wants=network-online.target

[Service]
ExecStart=/usr/local/sbin/bstar-uplink run
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable bstar-uplink >/dev/null 2>&1
  systemctl restart bstar-uplink
  echo "bstar-uplink installed and running; see: journalctl -u bstar-uplink"
}

do_uninstall() {
  [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
  systemctl disable --now bstar-uplink 2>/dev/null
  rm -f /etc/systemd/system/bstar-uplink.service /usr/local/sbin/bstar-uplink
  systemctl daemon-reload
  cleanup
  echo "bstar-uplink removed"
}

case "${1:-status}" in
  run) run ;;
  status) status ;;
  install) do_install ;;
  uninstall) do_uninstall ;;
  *) sed -n '2,36p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
