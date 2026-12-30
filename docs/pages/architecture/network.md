---
title: "10 GbE networking and failover for two AI PCs"
description: "Connect two MS-S1 MAX mini PCs with a direct Ethernet link. See how the hosts identify cables, choose a gateway and handle Wi-Fi failover."
---

# Network and failover

Wi-Fi is the slow part of this lab: about 10 MB/s for downloads and 15 MB/s to the NAS, with 300 ms pings when it's busy. Cables fix that, and the `bstar-uplink` service (`host/uplink.sh`, installed by `direct-link.sh` or `make uplink`) works out what each cable is for, so they can go into any port, in any order, at any time:

```sh
./host/uplink.sh               # this box: each port, its role, where traffic goes
journalctl -u bstar-uplink     # every change, with times
```

## Cable detection and routing

Every 5 seconds each box looks at its Ethernet ports. A port that gets an address from the router (DHCP) is a **router port**. A port with a cable but no DHCP for 10 seconds is the **link** to the other box: it gets the box's link address (castor 10.77.0.1, pollux 10.77.0.2) and jumbo frames, and both move with the cable. Then the box picks a role:

- **gateway**: one of its ports reaches the router, so it forwards the other box's traffic out of it (NAT; the router needs no setup). If that cable came up slower than 1 Gbit/s (a damaged or old cable falls back to 100 Mbit/s) and the box's Wi-Fi also reaches the router, its traffic and the other box's, IPv4 and IPv6, leave by Wi-Fi instead (shown as `gateway-wifi`); connections made to the cable's address are still answered over the cable, and it goes back to the cable within about 10 s if the Wi-Fi stops reaching the router. Measured 2026-12-11 with pollux's cable at 100 Mbit/s: Hugging Face downloads 89 Mbit/s over the cable, 518 Mbit/s over pollux's Wi-Fi (960 Mbit/s link). `SLOW_MBPS=0` in the service's environment turns this off.
- **client**: no router cable, but the other box is a gateway, so IPv4 internet and LAN traffic goes over the link and out of that cable.
- **wifi**: no router cable on either box.

Both boxes cabled: each uses its own. Measured with a cable on pollux pulled and plugged back in: pollux noticed in 8 s and castor moved to Wi-Fi 22 s after the pull; pollux was a gateway again 16 s after the plug (most of it waiting for the router's DHCP) and castor back on the cable at 21 s.

- Connections made to a box's Wi-Fi address are answered over Wi-Fi, so `ssh castor`, the hub and Grafana work either way.
- Open connections keep their path; new ones take the new path. `sudo ss -K dst <NAS address> dport = 2049` moves the NAS mount to the cable at once (it reconnects by itself).
- A client has no IPv6 internet (the router can't route IPv6 to the link), so programs use IPv4 through the cable at once.
- Nothing goes into netplan: the ports run DHCP from the installer's `en*` rule. `sudo ./host/uplink.sh uninstall` removes the service and its routes and rules.
- Thunderbolt and USB4 cables between the boxes are not link candidates. Linux loads `thunderbolt-net` for them by itself at boot, and its `thunderbolt0` and `thunderbolt1` look like Ethernet ports. On 2026-12-17, after a reboot with two cables in, pollux put its link address on one of them while castor kept the 10 GbE port, and the boxes lost each other until the driver was unloaded. `uplink.sh` now skips any port on the Thunderbolt bus; `make cables` gives the two front USB4 ports their own addresses, `10.77.20.0/30` and `10.77.21.0/30`, for [StrixFold](../start/cluster.md#strixfold), and the firewall lets only its ports in over them.

Measured 2026-12-06 with the cable on pollux: Hugging Face downloads 108–110 MB/s on both boxes (castor through pollux), NAS writes 76 MB/s, NAS ping 0.2–1 ms (was 60 ms). Copies to the NAS are capped just under the link (`nas.sh`: 60 MB/s on a cable, 12 MB/s on Wi-Fi), because an uncapped rsync to NFS buffers tens of GB in memory and stalls every other write on the box.

Each box's card in the hub has a **Network** line: each connected port, its link speed, and traffic now in and out, in bits per second like the link speed (↗ marks the port internet traffic leaves by; the tooltip adds Wi-Fi's signal). Its sparkline is the last hour on that port. On a phone it leaves out Wi-Fi when Wi-Fi isn't the way out. Grafana's **Network** page has the history.

## Throughput and stalls

Under heavy traffic, three settings keep the boxes responsive:

- **Fair queues.** `uplink.sh` puts fq_codel on every Ethernet port, so the packets of each connection take turns. Without it a big copy or download on the router cable filled the port's single queue, and ssh, the pages and chat requests from both boxes waited behind it.
- **A cap on what waits for the NAS.** Linux let about 18 GB wait in memory to be written to the NAS, which takes about 35 MB/s. On 2026-12-09, during pushes from both boxes, each write waited 70 s on pollux and 170 s on castor before it was even sent. The kernel logged `nfs: server not responding`, a look at a file being copied hung until the file was sent, and a process caught in that couldn't be stopped. `host/setup.sh` adds a udev rule (`/etc/udev/rules.d/72-nfs-write-cap.rules`) that holds each network mount to 512 MB. Measured on pollux with a push running, writes then waited about 1 s and the push kept its speed (45 MB/s).
- **The NAS in the firewall from boot.** The firewall lets the NAS in, for lock callbacks and restart notices. At boot it used to look the address up before name lookups worked and leave that rule out; it now uses an address as it is.

The network itself measured fine on 2026-12-09: 6.7 Gbit/s over the link in one TCP stream, and NAS and router pings of 1–2 ms while both boxes pushed to the NAS. Its weak points are the hardware:

- **One router cable for both boxes.** castor has no router cable, so its internet and NAS traffic goes through pollux and both boxes share pollux's 1 Gbit port. A cable from castor's free port to the router doubles that: each box then uses its own, and `uplink.sh` needs no change.
- **pollux's router cable.** It dropped for 3 s at 02:41, and at 01:43 it came back at 100 Mbit/s, a typical sign of a damaged cable or port. The port also counts transmit errors (`ip -s link show <port>`). It was at 100 Mbit/s again on 2026-12-11, when `uplink.sh` learned to send traffic over Wi-Fi while the cable is slow. If `journalctl -k | grep 'Link is'` shows more drops or a 100 Mbps link, replace the cable or use another router port.

See [firewall and sign-in](access.md) and [NAS storage](../operations/storage.md).
