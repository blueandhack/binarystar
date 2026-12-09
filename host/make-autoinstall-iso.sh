#!/usr/bin/env bash
# Build an Ubuntu Server ISO that installs itself with no screen or keyboard:
# your username, password, SSH key, hostname and (optionally) Wi-Fi are baked in.
# Most people should run the guided version instead: ./host/usb-wizard.sh
#
#   ./host/make-autoinstall-iso.sh castor
#   WIFI_SSID="MyNetwork" ./host/make-autoinstall-iso.sh pollux
#
# Optional settings (environment):
#   LOGIN_USER      login name (default: your Mac username)
#   SSH_KEY         public key file (default ~/.ssh/id_rsa.pub)
#   ISO             source ISO (default ~/Downloads/ubuntu-26.04.1-live-server-amd64.iso)
#   OUT             output ISO (default build/<iso name>-<host>-autoinstall.iso)
#   TZNAME          timezone (default: this Mac's)
#   DISK_MATCH      largest | smallest: which internal drive to ERASE (default largest)
#   WIFI_SSID       Wi-Fi network name; leave unset for wired only
#   WIFI_IFACE      Wi-Fi device name (default wlp99s0, the MS-S1 MAX's; Ubuntu won't match Wi-Fi by pattern)
#   WIFI_AUTH       psk (WPA2, or WPA2/WPA3 mixed; default) | sae (WPA3 only)
#   WIFI_COUNTRY    two-letter Wi-Fi country code, e.g. US (unlocks all 5/6 GHz channels)
#   REPORT_URL      e.g. http://<this Mac's address>:48765/castor: the installer sends its progress
#                   and any error there; ./host/watch-install.py shows it
#   PASSWORD_HASH_FILE, WIFI_PASS_FILE   files holding the answers, so nothing is asked
#
# WARNING: the result ERASES the chosen drive in the box with no question asked,
# then powers off. Remove the USB stick before turning the box back on.
# The output ISO contains your Wi-Fi password and a password hash: don't share it.
set -euo pipefail

host="${1:?usage: make-autoinstall-iso.sh <hostname>}"
user="${LOGIN_USER:-$(whoami)}"
key_file="${SSH_KEY:-$HOME/.ssh/id_rsa.pub}"
iso="${ISO:-$HOME/Downloads/ubuntu-26.04.1-live-server-amd64.iso}"
disk_match="${DISK_MATCH:-largest}"
tz="${TZNAME:-$(readlink /etc/localtime | sed 's|.*/zoneinfo/||')}"
here="$(cd "$(dirname "$0")/.." && pwd)"
out="${OUT:-$here/build/$(basename "$iso" .iso)-${host}-autoinstall.iso}"

[[ -f "$iso" ]]      || { echo "ISO not found: $iso" >&2; exit 1; }
[[ -f "$key_file" ]] || { echo "SSH public key not found: $key_file" >&2; exit 1; }
[[ "$disk_match" == largest || "$disk_match" == smallest ]] || { echo "DISK_MATCH must be largest or smallest" >&2; exit 1; }
[[ "${WIFI_AUTH:-psk}" == psk || "${WIFI_AUTH:-psk}" == sae ]] || { echo "WIFI_AUTH must be psk or sae" >&2; exit 1; }
[[ -z "${WIFI_COUNTRY:-}" || "${WIFI_COUNTRY:-}" =~ ^[A-Z]{2}$ ]] || { echo "WIFI_COUNTRY must be two capital letters" >&2; exit 1; }
[[ -z "${REPORT_URL:-}" || "${REPORT_URL:-}" =~ ^http://[A-Za-z0-9.:-]+/[a-z0-9-]+$ ]] || { echo "REPORT_URL must look like http://IP:PORT/name" >&2; exit 1; }

for pkg in xorriso openssl@3; do
  brew list "$pkg" >/dev/null 2>&1 || brew install "$pkg"
done
openssl3="$(brew --prefix openssl@3)/bin/openssl"

if [[ -n "${PASSWORD_HASH_FILE:-}" ]]; then
  hash="$(cat "$PASSWORD_HASH_FILE")"
else
  echo "Login password for '$user' on $host (used for sudo; SSH uses your key):"
  hash="$("$openssl3" passwd -6)"     # prompts twice, never echoed
fi

wifi_pass=""
if [[ -n "${WIFI_SSID:-}" ]]; then
  if [[ -n "${WIFI_PASS_FILE:-}" ]]; then
    wifi_pass="$(cat "$WIFI_PASS_FILE")"
  else
    read -rsp "Wi-Fi password for '${WIFI_SSID}': " wifi_pass; echo
  fi
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
umask 077

# Build the config as JSON (valid YAML) so no SSID or key can break the quoting.
HOST="$host" USER_NAME="$user" HASH="$hash" KEY="$(cat "$key_file")" TZNAME="$tz" \
DISK_MATCH="$disk_match" WIFI_SSID="${WIFI_SSID:-}" WIFI_PASS="$wifi_pass" \
WIFI_IFACE="${WIFI_IFACE:-wlp99s0}" WIFI_AUTH="${WIFI_AUTH:-psk}" WIFI_COUNTRY="${WIFI_COUNTRY:-}" REPORT_URL="${REPORT_URL:-}" \
python3 - > "$work/autoinstall.yaml" <<'PY'
import base64, json, os
e = os.environ
key = e["KEY"].strip()
net = {"version": 2,
       "ethernets": {"wired": {"match": {"name": "en*"}, "dhcp4": True, "optional": True}}}
if e["WIFI_SSID"]:
    ap = {"password": e["WIFI_PASS"]}
    if e["WIFI_AUTH"] == "sae":
        ap = {"auth": {"key-management": "sae", "password": e["WIFI_PASS"]}}
    # Keyed by the exact device name: networkd rejects "match:" for Wi-Fi and the whole install fails.
    wifi = {"dhcp4": True, "optional": True, "access-points": {e["WIFI_SSID"]: ap}}
    if e["WIFI_COUNTRY"]:
        wifi["regulatory-domain"] = e["WIFI_COUNTRY"]
    net["wifis"] = {e["WIFI_IFACE"]: wifi}

# Every extra command ends in "|| true": a failed report or download must never stop the install.
key_b64 = base64.b64encode((key + "\n").encode()).decode()
early = [
    # Let your key log in to the running installer too (ssh installer@<its address>), to read its logs.
    "sh -c 'id installer >/dev/null 2>&1 || exit 0; install -d -m 700 -o installer -g installer "
    "/home/installer/.ssh; echo %s | base64 -d >> /home/installer/.ssh/authorized_keys; "
    "chown installer:installer /home/installer/.ssh/authorized_keys' || true" % key_b64,
]
late = [
    # Not on the ISO, so they need internet; host/setup.sh installs them later if this fails.
    "timeout 600 curtin in-target -- sh -c 'apt-get update -q && DEBIAN_FRONTEND=noninteractive "
    "apt-get install -y -q avahi-daemon git make curl' || true",
]
errors = []
url = e["REPORT_URL"]
if url:
    # In the background, retrying for 5 minutes, so a slow network never delays the install.
    early.append("sh -c '(for i in $(seq 30); do curl -s -m 5 --data-binary \"$(hostname -I)\" %s/started"
                 " && break; sleep 10; done) >/dev/null 2>&1 &' || true" % url)
    late.append("curl -s -m 5 --data-binary 'installed, powering off' %s/done || true" % url)
    errors.append("sh -c 'tail -n 80 /var/log/installer/subiquity-server-debug.log 2>/dev/null"
                  " | curl -s -m 10 --data-binary @- %s/error' || true" % url)

cfg = {
    "version": 1,
    "locale": "en_US.UTF-8",
    "keyboard": {"layout": "us"},
    "timezone": e["TZNAME"],
    "identity": {"hostname": e["HOST"], "username": e["USER_NAME"], "password": e["HASH"]},
    "ssh": {"install-server": True, "allow-pw": False, "authorized-keys": [key]},
    "network": net,
    # No /swap.img: host/zram.sh sets up swap in compressed RAM instead.
    "storage": {"swap": {"size": 0},
                "layout": {"name": "lvm", "sizing-policy": "all",
                           "match": {"size": e["DISK_MATCH"]}}},
    "early-commands": early,
    "late-commands": late,
    "shutdown": "poweroff",
}
if errors:
    cfg["error-commands"] = errors
if url:
    cfg["reporting"] = {"hook": {"type": "webhook", "endpoint": url}}
print(json.dumps({"autoinstall": cfg}, indent=2))
PY

# Add "autoinstall" to the boot line so the installer doesn't stop to ask for confirmation.
xorriso -osirrox on -indev "$iso" -extract /boot/grub/grub.cfg "$work/grub.cfg" 2>/dev/null
chmod u+w "$work/grub.cfg"
sed 's| ---| autoinstall ---|' "$work/grub.cfg" > "$work/grub.new"
grep -q 'autoinstall ---' "$work/grub.new" || { echo "could not patch grub.cfg" >&2; exit 1; }

mkdir -p "$(dirname "$out")"
rm -f "$out"
xorriso -indev "$iso" -outdev "$out" \
  -map "$work/autoinstall.yaml" /autoinstall.yaml \
  -map "$work/grub.new" /boot/grub/grub.cfg \
  -boot_image any replay >"$work/xorriso.log" 2>&1 || { cat "$work/xorriso.log" >&2; exit 1; }

# Check the result really carries the settings and the boot change.
xorriso -osirrox on -indev "$out" -extract /autoinstall.yaml "$work/check.yaml" 2>/dev/null
xorriso -osirrox on -indev "$out" -extract /boot/grub/grub.cfg "$work/check.cfg" 2>/dev/null
grep -q "\"hostname\": \"$host\"" "$work/check.yaml" && grep -q 'autoinstall ---' "$work/check.cfg" \
  || { echo "built ISO failed its self-check" >&2; exit 1; }

echo "Built: $out"
echo "Hostname $host, user $user, SSH key $(basename "$key_file"), erases the $disk_match drive${WIFI_SSID:+, Wi-Fi \"$WIFI_SSID\"}${REPORT_URL:+, reports to $REPORT_URL}"
