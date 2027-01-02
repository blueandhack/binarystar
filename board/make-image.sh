#!/usr/bin/env bash
# Builds the Banana Pi BPI-R3's SD card image: OpenWrt with board/files, for the trial described in
# docs/pages/operations/banana-pi.md. Needs Docker and python3; runs on a Mac or Linux.
#   ./board/make-image.sh ~/.ssh/id_ed25519.pub     -> build/board/bpi-r3.img
# The key and the board's hardware addresses stay in build/, which git ignores. Writes to no disk.
set -euo pipefail

VERSION=25.12.7
IB_SHA=b858d8c0d7d9dce0dd36c462de5c8663729348df3b1e9fb64fe76ce4bda7d632
ENV_SHA=3cd4146465f14d9e823601771c87a59d2d1ae4074b762285b78a7d8d1c7277d5
TARGET=https://downloads.openwrt.org/releases/$VERSION/targets/mediatek/filogic
ENV_URL=https://raw.githubusercontent.com/openwrt/openwrt/v$VERSION/package/boot/uboot-mediatek/patches/430-add-bpi-r3.patch
# No Wi-Fi driver (it crashed the board when a client left) and no PPP; then tools, the .local name and metrics.
PACKAGES="-kmod-mt7915e -kmod-mt7986-firmware -mt7986-wo-firmware -wpad-basic-mbedtls -ppp -ppp-mod-pppoe
 ethtool avahi-nodbus-daemon uboot-envtools parted e2fsprogs block-mount iperf3 htop
 prometheus-node-exporter-lua prometheus-node-exporter-lua-netstat prometheus-node-exporter-lua-thermal
 prometheus-node-exporter-lua-hwmon prometheus-node-exporter-lua-openwrt"

KEY=${1:-}
[ -f "$KEY" ] || { echo "usage: $0 <your SSH public key file, *.pub>" >&2; exit 1; }
# a public key, never the private one: it is the only way in, and it goes into the image
ssh-keygen -lf "$KEY" >/dev/null && grep -qE '^(ssh-|ecdsa-|sk-)' "$KEY" || { echo "$KEY is not a public key" >&2; exit 1; }

cd "$(dirname "$0")/.."
OUT=$PWD/build/board
mkdir -p "$OUT"

fetch() {     # fetch <url> <file> <sha256>
  echo "$3  $2" | shasum -a 256 -c - >/dev/null 2>&1 && return
  echo "Downloading ${2##*/}"
  curl -fL --progress-bar -o "$2" "$1"
  echo "$3  $2" | shasum -a 256 -c -
}
fetch "$TARGET/openwrt-imagebuilder-$VERSION-mediatek-filogic.Linux-x86_64.tar.zst" "$OUT/imagebuilder.tar.zst" $IB_SHA
fetch "$ENV_URL" "$OUT/uboot-env.patch" $ENV_SHA

rm -rf "$OUT/files" "$OUT/out"
cp -R board/files "$OUT/files"
mkdir -p "$OUT/out" "$OUT/files/etc/dropbear"
awk '/^(ssh-|ecdsa-|sk-)/{print $1, $2}' "$KEY" > "$OUT/files/etc/dropbear/authorized_keys"     # without its comment

echo "Building (log: build/board/build.log)"
docker run --rm --platform linux/amd64 -v "$OUT":/w -e PACKAGES="$(echo $PACKAGES)" debian:13-slim bash -euc '
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends build-essential zstd python3 python3-setuptools perl gawk unzip rsync \
    wget ca-certificates file git libncurses-dev gettext xz-utils
  mkdir /ib; tar --zstd -xf /w/imagebuilder.tar.zst -C /ib --strip-components=1
  cp -a /w/files /files; chown -R 0:0 /files
  chmod 700 /files/etc/dropbear; chmod 600 /files/etc/dropbear/authorized_keys; chmod 755 /files/etc/init.d/stable
  cd /ib
  make image PROFILE=bananapi_bpi-r3 ROOTFS_PARTSIZE=1024 FILES=/files BIN_DIR=/w/out \
    DISABLED_SERVICES="dnsmasq odhcpd uhttpd" PACKAGES="$PACKAGES"
  chmod -R a+rX /w/out
' > "$OUT/build.log" 2>&1 || { tail -20 "$OUT/build.log" >&2; exit 1; }

python3 -I board/image.py "$OUT"
