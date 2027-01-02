#!/usr/bin/env python3
"""Turns ImageBuilder's SD card image into the trial's: python3 board/image.py <build folder> (make-image.sh runs it).

Two changes, so that a crash can never turn the board into a second router on the home network. OpenWrt's stock boot
settings start a recovery system after a crash, and that one takes 192.168.1.1 and hands out addresses:
  - a ready-made U-Boot environment that only ever starts the normal system
  - an empty recovery partition
"""
import json
import os
import re
import struct
import sys
import zlib
from pathlib import Path

MIB = 1 << 20
ENV, ENV_SIZE = 4 * MIB, 0x40000            # two copies, one after the other
RECOVERY, INSTALL = 12 * MIB, 44 * MIB
SYSTEM = 64 * MIB
IMAGE = 256 * MIB                           # padded with zeros, so an old system's settings on the card are wiped


def environment(patch, macs):
    """The stock SD card environment as U-Boot would leave it after its first boot, with the trial's changes."""
    part = next(p for p in re.split(r"(?m)^--- /dev/null\n", patch) if p.startswith("+++ b/defenvs/bananapi_bpi-r3_sdmmc_env"))
    env = {}
    for line in part.split("\n")[2:]:
        if not line.startswith("+"):
            break
        key, value = line[1:].split("=", 1)
        env[key] = value
    for key in ("_firstboot", "_init_env", "_create_env", "_switch_to_menu", "_bootmenu_update_title"):
        env.pop(key, None)
    env["bootmenu_0"] = env.pop("bootmenu_0d")
    env["bootdelay"] = env["bootmenu_delay"] = "3"
    env["bootcmd"] = "run boot_production ; reset"
    env["ipaddr"], env["serverip"] = "10.254.254.2", "10.254.254.1"        # never the router's address
    env["ethaddr"], env["eth1addr"] = macs
    data = b"".join(f"{k}={v}".encode() + b"\0" for k, v in env.items()) + b"\0"
    size = ENV_SIZE - 5
    assert len(data) < size, "the environment does not fit"
    data = data.ljust(size, b"\0")
    crc = struct.pack("<I", zlib.crc32(data))
    return crc + b"\x01" + data + crc + b"\x00" + data


def addresses(path):
    """The board has no address of its own. Made once, then kept, so the router's reservation survives a new image."""
    if not path.exists():
        r = os.urandom(4).hex(":")
        path.write_text(json.dumps([f"02:{r}:10", f"02:{r}:11"]))
    return json.loads(path.read_text())


def main(build):
    sdcard, = (build / "out").glob("*-sdcard.img.gz")
    system, = (build / "out").glob("*-squashfs-sysupgrade.itb")
    # OpenWrt appends its signature after the gzip data, which gzip.open refuses
    image = bytearray(zlib.decompressobj(wbits=31).decompress(sdcard.read_bytes()))
    itb = system.read_bytes()
    body = bytes(image[SYSTEM:])
    assert body[:4] == b"\xd0\x0d\xfe\xed" and itb.startswith(body[:len(itb)]), "the system is not where it should be"
    env = environment((build / "uboot-env.patch").read_text(), addresses(build / "mac.json"))
    assert not any(image[ENV:ENV + len(env)]), "something else is where the environment goes"
    image[ENV:ENV + len(env)] = env
    image[RECOVERY:INSTALL] = bytes(INSTALL - RECOVERY)
    assert len(image) <= IMAGE
    image += bytes(IMAGE - len(image))
    target = build / "bpi-r3.img"
    target.write_bytes(image)
    print(f"Ready: {target}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
