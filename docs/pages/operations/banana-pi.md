---
title: "Banana Pi BPI-R3 on trial"
description: "Build a quiet, headless OpenWrt image for a Banana Pi BPI-R3, start it from an SD card, and see whether it stays up before anything depends on it."
---

# Banana Pi on trial

A BPI-R3 router board (MediaTek MT7986, 2 GB) that used to freeze. It runs OpenWrt from an SD card as an ordinary device on the home network: **nothing depends on it** until it has run a week without a hang or crash. Don't connect a box through it before then.

## What the image does

`board/files/` holds its settings and `board/make-image.sh` builds it.

| Setting | Why |
| --- | --- |
| No Wi-Fi driver | It can crash the kernel when a client leaves ([openwrt #13198](https://github.com/openwrt/openwrt/issues/13198)) |
| Packet lists off on every port (`rx-gro-list`, `tx-gso-list`) | They can crash the Ethernet driver ([openwrt #24194](https://github.com/openwrt/openwrt/issues/24194)) |
| Fan always on, full speed from 60 °C | By default it is off below 60 °C |
| All ports are one switch, with its address from the router | Any port works; it serves no addresses or DNS to others |
| Only the normal system ever starts | OpenWrt's recovery system, which starts after a crash, takes `192.168.1.1` and hands out addresses: on a home network that can be the router's own address. So **don't use the stock image** there |
| SSH with your key only | The root password is locked |
| A record of every start | `/root/crash/boots.log` says how the run before it ended: `clean`, `panic` (a crash), `hang` (the watchdog restarted it) or `power`. Crash logs are kept beside it |

There is no web page for its settings.

## Build and start it

You need Docker, `python3` and an SSH key:

```sh
./board/make-image.sh ~/.ssh/id_ed25519.pub     # your public key; writes build/board/bpi-r3.img
```

1. Write `build/board/bpi-r3.img` to an SD card with balenaEtcher or Raspberry Pi Imager (**Use custom**, no customisation). This erases the card, including the record of earlier starts.
2. With the power off, put the card in and set all four boot switches (SW1, A to D) to **High**: up, away from the board.
3. Plug the fan into **CN23**, the header with speed control. CN22 has none.
4. Connect one cable from any port to the router, then the power.
5. After a minute or two: `ssh root@bpi-r3.local`.
6. Give it a fixed address in the router, set `BPI_R3_IP` in `.env` on pollux, and run `make monitor` there. Grafana's [Banana Pi page](monitoring.md) then shows it.

`build/board/mac.json` keeps the board's hardware address, so the router still knows it after a rebuild. Git ignores that folder: keep a copy, or expect a new address.

## Is it stable?

```sh
ssh root@bpi-r3.local 'uptime; cat /root/crash/boots.log; ls /root/crash'
```

One `power` line per time you plugged it in is fine. A `hang` or `panic` is not. The board has no clock battery, so a start is first recorded with an old time; the line below it gives the real one.
