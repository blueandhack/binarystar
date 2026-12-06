#!/usr/bin/env bash
# Binary Star USB wizard: makes a USB stick that installs Ubuntu Server on a box
# by itself, with no screen or keyboard. Run it on the Mac, in the Terminal app:
#
#   cd ~/Projects/binarystar && ./host/usb-wizard.sh
#
# It asks every question with menus, checks each answer, shows a summary,
# and asks again before it erases anything. Ctrl-C quits at any point.
set -o pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
TMP="$(mktemp -d)"; chmod 700 "$TMP"
MAINPID=$$
trap 'rm -rf "$TMP"' EXIT
trap 'exit 1' USR1     # quit() inside $(...) signals the main script
RECOMMENDED_ISO="ubuntu-26.04.1-live-server-amd64.iso"
RECOMMENDED_URL="https://releases.ubuntu.com/26.04/$RECOMMENDED_ISO"

# ---------- look and feel ----------
title()  { gum style --foreground 215 --bold --margin "1 0 0 0" "$*"; }
say()    { gum style --margin "0 2" "$*"; }
ok()     { gum style --foreground 42 "  ✓ $*"; }
warn()   { gum style --foreground 214 "  ! $*"; }
bad()    { gum style --foreground 196 "  ✗ $*"; }
box()    { gum style --border rounded --border-foreground 215 --padding "1 2" --margin "1 0" "$@"; }
alert()  { gum style --border double --border-foreground 196 --padding "1 2" --margin "1 0" "$@"; }
quit()   { echo >&2; say "Stopped. Nothing was erased." >&2; kill -USR1 "$MAINPID" 2>/dev/null; exit 1; }
choose() { gum choose --cursor "› " --header "$1" "${@:2}" || quit; }
ask()    { gum input --width 60 --header "$1" --value "${2:-}" --placeholder "${3:-}" || quit; }
secret() { gum input --width 60 --password --header "$1" || quit; }
agree()  { gum confirm --affirmative "Yes" --negative "No" "$@"; }   # returns 1 for No
TOTAL=11
step() {
  STEP=$((STEP + 1))
  local i bar=""
  for ((i = 1; i <= TOTAL; i++)); do if (( i <= STEP )); then bar="${bar}●"; else bar="${bar}○"; fi; done
  echo; gum style --foreground 240 "  $bar  $STEP/$TOTAL"
  title "$*"
}
mask()   { local p="$1"; printf '%s%s%s' "${p:0:1}" "$(printf '%*s' $(( ${#p} - 2 )) '' | tr ' ' '*')" "${p: -1}"; }
mac_ip() { local i; i="$(route -n get default 2>/dev/null | awk '/interface:/ {print $2}')"; [[ -n "$i" ]] && ipconfig getifaddr "$i"; }
human()  { awk -v b="$1" 'BEGIN { printf "%.1f GB", b / 1e9 }'; }

# ---------- step 0: tools ----------
preflight() {
  [[ "$(uname)" == Darwin ]] || { echo "This wizard runs on a Mac." >&2; exit 1; }
  if ! command -v brew >/dev/null; then
    echo "Homebrew is needed. Install it from https://brew.sh, then run this again." >&2
    exit 1
  fi
  local missing=""
  for p in gum xorriso openssl@3; do brew list "$p" >/dev/null 2>&1 || missing="$missing $p"; done
  if [[ -n "$missing" ]]; then
    echo "This wizard needs a few small Homebrew tools:$missing"
    read -rp "Install them now? [Y/n] " a
    [[ -z "$a" || "$a" == [Yy]* ]] || { echo "Stopped."; exit 1; }
    # shellcheck disable=SC2086
    brew install $missing || exit 1
  fi
  OPENSSL3="$(brew --prefix openssl@3)/bin/openssl"
}

welcome() {
  clear
  echo
  sed 's/^/               /' "$REPO/assets/logo/terminal/eclipse.ans"   # the mark, centred: (66 - 36) / 2
  gum style --bold --align center --width 66 \
    "" "$(gum style --foreground 215 pollux)  ·  $(gum style --foreground 117 castor)"
  box --align center --width 66 "$(gum style --foreground 215 --bold 'Binary Star · USB installer wizard')" "" \
    "Makes a USB stick that installs Ubuntu Server on a box" \
    "with no screen or keyboard: about 10 minutes here, 20 on the box." "" \
    "$(gum style --foreground 240 'Arrows + Enter to pick · type to search lists · Ctrl-C quits')"
  say "You need:"
  say "  • a USB stick of 4 GB or more (it will be erased)"
  say "  • a network cable from the box to your router during the install (strongly recommended)"
  say "  • the BIOS already set up (see the README); this wizard repeats the list at the end"
  echo
  agree "Ready to start?" || quit
}

# ---------- step 1: which box ----------
pick_host() {
  step "Which box is this stick for?"
  local c
  c="$(choose "Each box gets its own stick (or rewrite the stick for the second one)." \
        "castor   (coding and agent models)" "pollux   (chat, embeddings, gateway)" "another name")"
  case "$c" in
    castor*) HOSTNAME_=castor ;;
    pollux*) HOSTNAME_=pollux ;;
    *)
      while :; do
        HOSTNAME_="$(ask "Hostname (lowercase letters, digits, dashes)" "" "e.g. vega")"
        [[ "$HOSTNAME_" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] && break
        bad "Use lowercase letters, digits and dashes, not starting or ending with a dash."
      done ;;
  esac
  ok "Hostname: $HOSTNAME_"
}

# ---------- step 2: ISO ----------
verify_iso() {   # $1 = path; sets ISO_STATUS
  local f ver dir sums want got
  f="$(basename "$1")"
  ver="$(echo "$f" | sed -nE 's/^ubuntu-([0-9]+\.[0-9]+)(\.[0-9]+)?-live-server-amd64\.iso$/\1/p')"
  if [[ -z "$ver" ]]; then ISO_STATUS="unchecked"; return; fi
  sums="$TMP/SHA256SUMS"
  if ! curl -fsS "https://releases.ubuntu.com/$ver/SHA256SUMS" -o "$sums" 2>/dev/null; then
    ISO_STATUS="offline"; return
  fi
  want="$(awk -v f="*$f" '$2 == f || $2 == substr(f, 2) { print $1 }' "$sums")"
  if [[ -z "$want" ]]; then ISO_STATUS="unlisted"; return; fi
  gum spin --spinner dot --title "Checking $f against Ubuntu's checksum…" -- \
    bash -c 'shasum -a 256 "$0" > "$1"' "$1" "$TMP/sum"
  got="$(awk '{print $1}' "$TMP/sum")"
  [[ "$got" == "$want" ]] && ISO_STATUS="good" || ISO_STATUS="bad"
}

pick_iso() {
  step "Ubuntu Server ISO"
  local found=() line c
  while IFS= read -r line; do found+=("$line"); done < <(
    ls -t "$HOME"/Downloads/ubuntu-*-live-server-amd64.iso "$HOME"/Desktop/ubuntu-*-live-server-amd64.iso 2>/dev/null)
  if [[ ${#found[@]} -gt 0 ]]; then
    c="$(choose "Which Ubuntu Server image? (26.04.1 LTS is recommended for these boxes)" \
          "${found[@]}" "Download Ubuntu Server 26.04.1 LTS (about 2.8 GB)")"
  else
    say "No Ubuntu Server ISO found in Downloads or Desktop."
    agree "Download Ubuntu Server 26.04.1 LTS now (about 2.8 GB)?" || quit
    c="Download"
  fi
  if [[ "$c" == Download* ]]; then
    ISO="$HOME/Downloads/$RECOMMENDED_ISO"
    say "Downloading to $ISO"
    curl -fL --progress-bar -o "$ISO" "$RECOMMENDED_URL" || { bad "Download failed. Check the internet connection."; quit; }
  else
    ISO="$c"
  fi
  verify_iso "$ISO"
  case "$ISO_STATUS" in
    good)      ok "Image verified against Ubuntu's published checksum." ;;
    bad)       bad "This file does NOT match Ubuntu's checksum: it is damaged or incomplete."
               agree "Delete it and download a fresh copy?" || quit
               rm -f "$ISO"; ISO="$HOME/Downloads/$RECOMMENDED_ISO"
               curl -fL --progress-bar -o "$ISO" "$RECOMMENDED_URL" || quit
               verify_iso "$ISO"; [[ "$ISO_STATUS" == good ]] || { bad "Still doesn't match. Stopping."; quit; }
               ok "Fresh copy verified." ;;
    offline)   warn "Couldn't reach releases.ubuntu.com to check the file."
               agree --default=false "Use it without checking?" || quit ;;
    *)         warn "Couldn't find this file in Ubuntu's checksum list (an older release?)."
               agree --default=false "Use it without checking?" || quit ;;
  esac
}

# ---------- step 3: user ----------
pick_user() {
  step "Your login on the box"
  while :; do
    USERNAME_="$(ask "Username (lowercase, no spaces)" "${USERNAME_:-$(whoami)}")"
    if [[ ! "$USERNAME_" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]; then
      bad "Start with a lowercase letter; use only lowercase letters, digits, - and _."
    elif [[ "$USERNAME_" == root ]]; then
      bad "Pick a name other than root."
    else break; fi
  done
  ok "Username: $USERNAME_"

  if [[ -s "$TMP/hash" ]] && agree "Use the same password as the last stick?"; then
    ok "Password: same as before"; return
  fi
  say "This password is for sudo on the box. Logging in over SSH uses your key, not this."
  local p1 p2
  while :; do
    p1="$(secret "Password (8 or more characters)")"
    if [[ ${#p1} -lt 8 ]]; then bad "Too short: use at least 8 characters."; continue; fi
    p2="$(secret "Type it again")"
    [[ "$p1" == "$p2" ]] && break
    bad "The two didn't match. Try again."
  done
  printf '%s' "$p1" | "$OPENSSL3" passwd -6 -stdin > "$TMP/hash" || { bad "Couldn't hash the password."; quit; }
  unset p1 p2
  ok "Password set (only a one-way hash goes on the stick)."
}

# ---------- step 4: SSH key ----------
pick_key() {
  step "SSH key (how your Mac logs in)"
  local keys=() labels=() k c i
  for k in "$HOME"/.ssh/*.pub; do
    [[ -f "$k" ]] || continue
    keys+=("$k")
    labels+=("$(basename "$k")   ($(awk '{print $1}' "$k")$(awk '{ if ($3) print ", " $3 }' "$k"))")
  done
  labels+=("Create a new key for Binary Star")
  c="$(choose "The box will only accept SSH logins from this key." "${labels[@]}")"
  if [[ "$c" == "Create a new key"* ]]; then
    SSH_KEY_="$HOME/.ssh/binarystar_ed25519.pub"
    if [[ -f "$SSH_KEY_" ]]; then
      ok "Using the existing $SSH_KEY_"
    else
      say "Creating ~/.ssh/binarystar_ed25519. You can set a passphrase or press Enter twice for none."
      ssh-keygen -t ed25519 -f "$HOME/.ssh/binarystar_ed25519" -C "binarystar" || quit
    fi
  else
    for i in "${!labels[@]}"; do [[ "${labels[$i]}" == "$c" ]] && SSH_KEY_="${keys[$i]}"; done
  fi
  grep -qE '^(ssh-(rsa|ed25519|dss)|ecdsa-sha2-|sk-)' "$SSH_KEY_" || { bad "$SSH_KEY_ doesn't look like a public key."; quit; }
  ok "SSH key: $SSH_KEY_"
}

# ---------- step 5: network ----------
wifi_dev() { networksetup -listallhardwareports 2>/dev/null | awk '/Wi-Fi|AirPort/ { getline; print $2; exit }'; }

# Writes $TMP/scan: "#country<TAB>CC", then "ssid<TAB>bands<TAB>security<TAB>current" per network.
# macOS hides nearby network names from Terminal unless asked with admin rights, so try sudo first.
wifi_scan() {
  local sp=""; sudo -n true 2>/dev/null && sp="sudo -n"
  $sp system_profiler SPAirPortDataType -json 2>/dev/null | python3 -c '
import json, sys
try: d = json.load(sys.stdin)
except Exception: sys.exit()
SEC = {"wpa2_personal": "WPA2", "wpa3_transition": "WPA2/WPA3", "wpa3_personal": "WPA3",
       "none": "open", "wpa_personal": "WPA", "wpa2_enterprise": "Enterprise", "wpa3_enterprise": "Enterprise"}
nets, cc = {}, ""
for itf in (d.get("SPAirPortDataType") or [{}])[0].get("spairport_airport_interfaces", []):
    cur = itf.get("spairport_current_network_information") or {}
    cc = cc or cur.get("spairport_network_country_code", "")
    items = ([(cur, 1)] if cur else []) + [(n, 0) for n in itf.get("spairport_airport_other_local_wireless_networks", [])]
    for n, c in items:
        name = n.get("_name", "")
        if not name or name == "<redacted>" or "\t" in name or "\n" in name: continue
        ch = n.get("spairport_network_channel", "")
        band = "2.4 GHz" if "2GHz" in ch else "5 GHz" if "5GHz" in ch else "6 GHz" if "6GHz" in ch else "?"
        sec = n.get("spairport_security_mode", "").split("security_mode_")[-1]
        e = nets.setdefault(name, {"b": set(), "s": set(), "c": 0})
        e["b"].add(band); e["s"].add(SEC.get(sec, sec)); e["c"] |= c
print("#country\t" + cc)
for name, e in sorted(nets.items(), key=lambda x: (-x[1]["c"], x[0].lower())):
    print("\t".join([name, " + ".join(sorted(e["b"])), " ".join(sorted(e["s"])), str(e["c"])]))
' > "$TMP/scan"
}

current_ssid() {   # needs sudo; empty if macOS won't say
  sudo -n wdutil info 2>/dev/null | sed -nE 's/^[[:space:]]*SSID[[:space:]]*:[[:space:]]*(.+)$/\1/p' | head -1 | grep -v '<redacted>'
}

keychain_wifi_pass() {   # $1 = SSID; prints the password this Mac saved, or nothing
  local p
  p="$(sudo -n security find-generic-password -D "AirPort network password" -a "$1" -w /Library/Keychains/System.keychain 2>/dev/null)"
  if [[ -z "$p" ]]; then
    say "macOS may open a window asking to allow access to the Wi-Fi password:" >&2
    say "type your Mac password there and click Allow." >&2
    p="$(security find-generic-password -D "AirPort network password" -a "$1" -w 2>/dev/null)"
  fi
  printf '%s' "$p"
}

pick_ssid() {   # sets WIFI_SSID_, WIFI_AUTH_, WIFI_COUNTRY_, WIFI_SAVED_
  say "To list nearby networks and read Wi-Fi passwords this Mac has saved, macOS wants"
  say "your Mac password. It's only used on this Mac, never stored or put on the stick."
  if agree "Use your Mac password for that? (No = you type the network name yourself)"; then
    sudo -v || warn "No admin rights: you'll type the name yourself."
  fi
  gum spin --spinner dot --title "Looking for Wi-Fi networks…" -- sleep 1
  wifi_scan
  local cur; cur="$(current_ssid)"
  WIFI_COUNTRY_="$(awk -F'\t' '$1 == "#country" { print $2 }' "$TMP/scan")"
  if [[ -z "$WIFI_COUNTRY_" && -f /usr/share/zoneinfo/zone.tab ]]; then
    WIFI_COUNTRY_="$(awk -v z="$(readlink /etc/localtime | sed 's|.*/zoneinfo/||')" '$3 == z { print $1; exit }' /usr/share/zoneinfo/zone.tab)"
  fi

  local ssids=() labels=() seen="|" n b sec c dev saved line
  if [[ -n "$cur" ]]; then ssids+=("$cur"); labels+=("★ $cur   · this Mac is on it now"); seen="$seen$cur|"; fi
  while IFS=$'\t' read -r n b sec c; do
    [[ "$n" == "#country" || -z "$n" ]] && continue
    if [[ "$c" == 1 && "$seen" != *"|$n|"* ]]; then ssids+=("$n"); labels+=("★ $n   · $b · $sec · this Mac is on it now"); seen="$seen$n|"; fi
  done < "$TMP/scan"
  while IFS=$'\t' read -r n b sec c; do
    [[ "$n" == "#country" || -z "$n" || "$seen" == *"|$n|"* ]] && continue
    ssids+=("$n"); labels+=("◉ $n   · $b · $sec · nearby"); seen="$seen$n|"
  done < "$TMP/scan"
  local nearby=$(( ${#ssids[@]} ))
  dev="$(wifi_dev)"
  saved="$(networksetup -listpreferredwirelessnetworks "$dev" 2>/dev/null | tail -n +2 | sed 's/^[[:space:]]*//')"
  while IFS= read -r n; do
    [[ -z "$n" || "$seen" == *"|$n|"* ]] && continue
    ssids+=("$n"); labels+=("○ $n   · saved on this Mac"); seen="$seen$n|"
  done <<< "$saved"
  ssids+=(""); labels+=("✎ Type the network name myself")

  if (( nearby == 0 )); then
    warn "macOS didn't reveal nearby network names, so the list shows networks this Mac has saved."
  else
    ok "Found $nearby network(s) nearby."
  fi
  c="$(printf '%s\n' "${labels[@]}" | gum filter --height 14 --indicator "›" \
        --header "Pick the Wi-Fi network for the box (type to search; ★ now · ◉ nearby · ○ saved)" \
        --placeholder "Type part of the name…")" || quit
  WIFI_SSID_=""
  local i; for i in "${!labels[@]}"; do [[ "${labels[$i]}" == "$c" ]] && WIFI_SSID_="${ssids[$i]}"; done
  if [[ -z "$WIFI_SSID_" ]]; then
    WIFI_SSID_="$(ask "Wi-Fi network name (exactly, capitals and spaces matter)" "" "MyNetwork")"
    [[ -n "$WIFI_SSID_" ]] || { bad "The network name can't be empty."; quit; }
  fi

  WIFI_SAVED_=0
  printf '%s\n' "$saved" | grep -qxF -- "$WIFI_SSID_" && WIFI_SAVED_=1
  [[ "$WIFI_SSID_" == "$cur" ]] && WIFI_SAVED_=1

  WIFI_AUTH_=psk
  line="$(awk -F'\t' -v n="$WIFI_SSID_" '$1 == n' "$TMP/scan")"
  b="$(printf '%s' "$line" | cut -f2)"; sec="$(printf '%s' "$line" | cut -f3)"
  [[ "$sec" == WPA3 ]] && { WIFI_AUTH_=sae; ok "This network is WPA3-only; the box will use WPA3."; }
  [[ "$sec" == *Enterprise* ]] && warn "This looks like a work (Enterprise) network: the box can't join it with a password alone."
  [[ "$sec" == open ]] && warn "This network has no password; the box needs one here. Pick another network."
  [[ "$b" == "6 GHz" ]] && warn "This network is only on 6 GHz, which the box's Wi-Fi may not support. A 2.4/5 GHz network is safer."
  ok "Wi-Fi network: $WIFI_SSID_${b:+ ($b)}"
}

pick_wifi_pass() {   # writes $TMP/wifi
  if [[ -s "$TMP/wifi" && "$WIFI_SSID_" == "$LAST_SSID" ]] && agree "Use the same Wi-Fi password as the last stick?"; then
    return
  fi
  local opts=() c p1 p2
  (( WIFI_SAVED_ )) && opts+=("Use the password this Mac saved for it (exact, no typos)")
  opts+=("Type it, letters shown on screen (easiest to get right)" "Type it hidden, twice")
  while :; do
    c="$(choose "Wi-Fi password for \"$WIFI_SSID_\"" "${opts[@]}")"
    case "$c" in
      Use*)
        p1="$(keychain_wifi_pass "$WIFI_SSID_")"
        if [[ -z "$p1" ]]; then
          warn "Couldn't read it (it may live only in iCloud Keychain). Type it instead."
          continue
        fi
        ok "Read the saved password from this Mac." ;;
      *shown*)
        p1="$(gum input --width 60 --header "Wi-Fi password for \"$WIFI_SSID_\" (shown as you type)")" || quit ;;
      *)
        p1="$(secret "Wi-Fi password for \"$WIFI_SSID_\"")"
        p2="$(secret "Type it again")"
        [[ "$p1" == "$p2" ]] || { bad "The two didn't match. Try again."; continue; } ;;
    esac
    if [[ ${#p1} -lt 8 || ${#p1} -gt 64 ]]; then bad "Wi-Fi passwords are 8 to 63 characters; this one has ${#p1}."; continue; fi
    while :; do
      c="$(choose "Password: $(mask "$p1")  (${#p1} characters). Correct?" \
            "Yes, that's it" "Show it to me" "No, enter it again")"
      case "$c" in
        Yes*)  break 2 ;;
        Show*) box "$(gum style --bold -- "$p1")" "$(gum style --foreground 240 "${#p1} characters; spaces count")" ;;
        *)     continue 2 ;;
      esac
    done
  done
  printf '%s' "$p1" > "$TMP/wifi"; unset p1 p2
  LAST_SSID="$WIFI_SSID_"
  ok "Wi-Fi password set."
}

pick_network() {
  step "Network"
  box "$(gum style --bold 'A network cable is the sure way.')" \
    "The cable is always set up, nothing to configure: plug it into either port on the" \
    "back of the box and into your router. Wi-Fi can be added as well, but the installer" \
    "needs internet, and if it can't join the Wi-Fi it stops with no screen to tell you."
  local c
  c="$(choose "How will the box connect?" \
        "Cable only (recommended)" \
        "Cable during the install, plus Wi-Fi for afterwards" \
        "Wi-Fi only (riskier)")"
  if [[ "$c" == "Cable only"* ]]; then
    WIFI_SSID_=""; ok "Cable. Plug it in before you start the box."; return
  fi
  pick_ssid
  pick_wifi_pass
  [[ -n "$WIFI_COUNTRY_" ]] && ok "Wi-Fi country: $WIFI_COUNTRY_ (unlocks all the 5 GHz channels your router may use)"
  [[ "$c" == Wi-Fi* ]] && warn "Wi-Fi only: if the box hasn't switched off after 45 minutes, plug in a cable and restart it."
}

# ---------- step 6: live progress ----------
pick_report() {
  step "Watch the install from this Mac"
  local ip; ip="$(mac_ip)"
  REPORT_URL_=""
  if [[ -z "$ip" ]]; then warn "This Mac isn't on a network right now, so live progress is off."; return; fi
  say "The box can send each install step, and the error log if anything fails, to this Mac."
  say "Then ./host/watch-install.py shows it live. It needs the box and this Mac on the same"
  say "home network, and this Mac keeping its address ($ip)."
  if agree "Turn on live progress?"; then
    REPORT_URL_="http://$ip:48765/$HOSTNAME_"
    ok "Live progress goes to this Mac ($ip)."
  else
    ok "Off. The watch screen can still spot the box on the network."
  fi
}

# ---------- step 7: timezone ----------
pick_tz() {
  step "Timezone"
  local mac_tz; mac_tz="$(readlink /etc/localtime | sed 's|.*/zoneinfo/||')"
  if agree "Use this Mac's timezone, $mac_tz?"; then TZ_="$mac_tz"
  else
    while :; do
      TZ_="$(ask "Timezone, like Europe/Berlin or Asia/Taipei" "" "Region/City")"
      [[ -f "/usr/share/zoneinfo/$TZ_" ]] && break
      bad "Not a known timezone name."
    done
  fi
  ok "Timezone: $TZ_"
}

# ---------- step 7: target drive ----------
pick_drive() {
  step "Which drive in the box gets ERASED"
  alert "$(gum style --foreground 196 --bold 'The installer erases one drive inside the box, without asking.')" \
    "Windows (or anything else) on that drive will be gone." "Back up Windows first if you want it (see README)."
  local c
  c="$(choose "The box has one drive unless you added a second NVMe." \
        "The largest drive  (the usual choice; the only drive in a stock box)" \
        "The smallest drive (you added a bigger NVMe for models and want Ubuntu on the small one)")"
  [[ "$c" == "The largest"* ]] && DISK_MATCH_=largest || DISK_MATCH_=smallest
  local typed
  typed="$(ask "Type ERASE to confirm the $DISK_MATCH_ drive in $HOSTNAME_ may be wiped")"
  [[ "$typed" == ERASE ]] || { bad "Not confirmed."; quit; }
  ok "Installs to the $DISK_MATCH_ drive."
}

# ---------- step 8: summary + build ----------
summary_and_build() {
  step "Check your answers"
  local net_desc="Network cable" wifi_sec="—" live="off"
  if [[ -n "$WIFI_SSID_" ]]; then
    net_desc="Cable, plus Wi-Fi **$WIFI_SSID_**"
    [[ "$WIFI_AUTH_" == sae ]] && wifi_sec="WPA3" || wifi_sec="WPA2 / WPA2+WPA3"
    wifi_sec="$wifi_sec, password $(mask "$(cat "$TMP/wifi")"), country ${WIFI_COUNTRY_:-not set}"
  fi
  [[ -n "$REPORT_URL_" ]] && live="on, to this Mac (${REPORT_URL_#http://})"
  gum format <<EOF
| Setting | Value |
| --- | --- |
| Box (hostname) | **$HOSTNAME_** |
| Ubuntu image | $(basename "$ISO") |
| Username | $USERNAME_ |
| Password | set (hashed) |
| SSH key | $(basename "$SSH_KEY_") |
| Network | $net_desc |
| Wi-Fi details | $wifi_sec |
| Live progress | $live |
| Timezone | $TZ_ |
| Drive to erase | the **$DISK_MATCH_** drive |
| After install | the box **powers off**; remove the stick |
EOF
  local c
  c="$(choose "Is this right?" "Yes, build the stick image" "No, start over" "Quit")"
  case "$c" in
    Yes*) ;;
    No*)  return 1 ;;
    *)    quit ;;
  esac

  OUT="$REPO/build/$(basename "$ISO" .iso)-$HOSTNAME_-autoinstall.iso"
  local wifi_file=""; [[ -n "$WIFI_SSID_" ]] && wifi_file="$TMP/wifi"
  if LOGIN_USER="$USERNAME_" SSH_KEY="$SSH_KEY_" ISO="$ISO" OUT="$OUT" TZNAME="$TZ_" \
     DISK_MATCH="$DISK_MATCH_" WIFI_SSID="$WIFI_SSID_" WIFI_PASS_FILE="$wifi_file" \
     WIFI_AUTH="${WIFI_AUTH_:-psk}" WIFI_COUNTRY="${WIFI_COUNTRY_:-}" REPORT_URL="$REPORT_URL_" \
     PASSWORD_HASH_FILE="$TMP/hash" \
     gum spin --spinner dot --title "Building the custom installer image…" -- \
       bash -c 'bash "$0" "$1" > "$2" 2>&1' "$HERE/make-autoinstall-iso.sh" "$HOSTNAME_" "$TMP/build.log"; then
    ok "Built and self-checked: $OUT"
  else
    bad "Building failed:"; sed 's/^/    /' "$TMP/build.log"; quit
  fi
}

# ---------- step 9: pick + write the USB ----------
list_usb() {   # prints "diskN<TAB>label" for external physical disks
  local d name size internal
  for d in $(diskutil list -plist external physical 2>/dev/null \
             | plutil -extract WholeDisks json -o - - 2>/dev/null | tr -d '[]"' | tr ',' ' ' ); do
    diskutil info -plist "$d" > "$TMP/info.plist" 2>/dev/null || continue
    internal="$(plutil -extract Internal raw -o - "$TMP/info.plist" 2>/dev/null)"
    [[ "$internal" == true ]] && continue
    name="$(plutil -extract MediaName raw -o - "$TMP/info.plist" 2>/dev/null)"
    size="$(plutil -extract TotalSize raw -o - "$TMP/info.plist" 2>/dev/null)"
    printf '%s\t%s — %s — %s\n' "$d" "$d" "${name:-unknown}" "$(human "${size:-0}")"
  done
}

pick_and_write_usb() {
  step "Write the USB stick"
  local lines=() line c disk size iso_size
  while :; do
    lines=()
    while IFS= read -r line; do [[ -n "$line" ]] && lines+=("$line"); done < <(list_usb)
    if [[ ${#lines[@]} -eq 0 ]]; then
      warn "No USB drive found."
      agree "Plug in the USB stick, then choose Yes to look again." || quit
      continue
    fi
    local labels=() l
    for l in "${lines[@]}"; do labels+=("${l#*$'\t'}"); done
    c="$(choose "Which one is your USB stick? Check the size: picking the wrong drive erases it." \
          "${labels[@]}" "Look again")"
    [[ "$c" == "Look again" ]] && continue
    disk="${c%% *}"
    break
  done

  diskutil info -plist "$disk" > "$TMP/info.plist"
  size="$(plutil -extract TotalSize raw -o - "$TMP/info.plist")"
  iso_size="$(stat -f %z "$OUT")"
  if (( size < iso_size )); then bad "That drive is smaller than the image ($(human "$iso_size"))."; quit; fi
  if (( size > 256000000000 )); then
    warn "$(human "$size") is big for a USB stick: make sure this isn't a backup drive."
  fi
  diskutil list "$disk" | sed 's/^/    /'
  alert "$(gum style --foreground 196 --bold "Everything on $disk ($(human "$size")) will be erased.")"
  local typed; typed="$(ask "Type $disk to confirm")"
  [[ "$typed" == "$disk" ]] || { bad "Not confirmed."; quit; }

  say "Your Mac password is needed to write the stick (nothing shows as you type)."
  sudo -v || quit
  diskutil unmountDisk "/dev/$disk" >/dev/null || { bad "Couldn't unmount $disk. Close any windows using it."; quit; }
  say "Writing… (2–5 minutes)"
  if ! sudo dd if="$OUT" of="/dev/r$disk" bs=4m status=progress 2> >(tee "$TMP/dd.log" >&2); then
    if grep -q "Operation not permitted" "$TMP/dd.log"; then
      alert "macOS blocked Terminal from writing to the stick." \
        "Open System Settings → Privacy & Security → Full Disk Access," \
        "turn on Terminal, quit and reopen Terminal, then run this wizard again."
    else bad "Writing failed (see above)."; fi
    quit
  fi
  sync
  ok "Written."

  if agree "Check the stick by reading it back? (about a minute, recommended)"; then
    diskutil unmountDisk "/dev/$disk" >/dev/null 2>&1
    local want got blocks
    want="$(shasum -a 256 "$OUT" | awk '{print $1}')"
    blocks=$(( (iso_size + 4194303) / 4194304 ))
    say "Reading back…"
    got="$(sudo dd if="/dev/r$disk" bs=4m count="$blocks" 2>/dev/null | head -c "$iso_size" | shasum -a 256 | awk '{print $1}')"
    if [[ "$got" == "$want" ]]; then ok "The stick matches the image exactly."
    else bad "The stick doesn't match the image. Try another USB stick or port."; quit; fi
  fi
  diskutil eject "/dev/$disk" >/dev/null 2>&1 && ok "Ejected. You can unplug the stick."
  warn "If macOS says the disk is unreadable, click Ignore (never Initialize)."
}

# ---------- step 10: SSH shortcut + what to do next ----------
finish() {
  step "Next steps"
  local cfg="$HOME/.ssh/config" priv="${SSH_KEY_%.pub}"
  if [[ -n "$SSH_KEY_" ]] && ! grep -qE "^Host[[:space:]]+$HOSTNAME_([[:space:]]|$)" "$cfg" 2>/dev/null; then
    if agree "Add a shortcut so 'ssh $HOSTNAME_' works from this Mac?"; then
      [[ -f "$cfg" ]] && cp "$cfg" "$cfg.bak-binarystar"
      printf '\nHost %s\n  HostName %s.local\n  User %s\n  IdentityFile %s\n' \
        "$HOSTNAME_" "$HOSTNAME_" "$USERNAME_" "$priv" >> "$cfg"
      chmod 600 "$cfg"
      ok "Added. Old config backed up to ~/.ssh/config.bak-binarystar"
    fi
  fi
  local net_step="Plug a network cable from either port on the back into your router."
  [[ -n "$WIFI_SSID_" ]] && net_step="Plug in a network cable for the install anyway (Wi-Fi is set up for afterwards)."
  gum format <<EOF
## On the box ($HOSTNAME_)

1. **BIOS** (Del at power-on), if not done yet: update the BIOS first, then
   *Setup → Advanced → AMD CBS → NBIO Common Options → GFX Configuration*:
   iGPU Configuration = **UMA Specified**, UMA Frame Buffer Size = **smallest**.
   Power mode = **Performance**. Leave Secure Boot on.
2. $net_step
3. Plug in the stick and power on. Tap **F7** for the boot menu and pick the USB stick
   (or in the BIOS, Del, put USB first in the boot order).
4. Wait. The install runs by itself for **15–30 minutes**, then the box **turns off**.
   Watch it live from this Mac: \`./host/watch-install.py\`
5. **Remove the stick**, then power the box on again. Otherwise it reinstalls.
6. From this Mac, after a minute or two:

\`\`\`
ssh $USERNAME_@$HOSTNAME_.local
\`\`\`

If that name doesn't resolve, find the box's address in your router's device list and use \`ssh $USERNAME_@ADDRESS\`.

7. Then follow the README from Phase 0: \`sudo ./host/setup.sh\`.

**Still on after 45 minutes?** Plug in a cable and hold the power button to restart it from
the stick, or plug in a monitor to see where it stopped.
EOF
}

# ---------- shortcut: write an image built earlier ----------
write_existing() {   # returns 1 to go on and make a new image instead
  local imgs=() labels=() f c i h
  for f in $(ls -t "$REPO"/build/*-autoinstall.iso 2>/dev/null); do
    h="$(basename "$f" | sed -E 's/.*-([a-z0-9-]+)-autoinstall\.iso$/\1/')"
    imgs+=("$f"); labels+=("Write the $h stick again (image built $(stat -f '%Sm' -t '%b %d %H:%M' "$f"))")
  done
  (( ${#imgs[@]} )) || return 1
  c="$(choose "Found images you made before. What would you like to do?" "${labels[@]}" "Make a new image (answer the questions)")"
  [[ "$c" == "Make a new"* ]] && return 1
  for i in "${!labels[@]}"; do [[ "${labels[$i]}" == "$c" ]] && OUT="${imgs[$i]}"; done
  xorriso -osirrox on -indev "$OUT" -extract /autoinstall.yaml "$TMP/ai.json" 2>/dev/null
  eval "$(python3 -c '
import json, shlex, sys
a = json.load(open(sys.argv[1]))["autoinstall"]
w = a["network"].get("wifis") or {}
ssid = next(iter(next(iter(w.values()))["access-points"]), "") if w else ""
print("HOSTNAME_=%s USERNAME_=%s WIFI_SSID_=%s" % tuple(shlex.quote(x) for x in
      (a["identity"]["hostname"], a["identity"]["username"], ssid)))' "$TMP/ai.json")" || { bad "Couldn't read that image."; quit; }
  rm -f "$TMP/ai.json"
  SSH_KEY_=""; STEP=0; TOTAL=2
  ok "Image for $HOSTNAME_ (user $USERNAME_${WIFI_SSID_:+, Wi-Fi $WIFI_SSID_})"
  pick_and_write_usb
  finish
}

# ---------- main ----------
preflight
welcome
while write_existing; do
  echo
  agree "Write another stick?" || { say "Done."; exit 0; }
done
while :; do
  STEP=0; TOTAL=11
  pick_host; pick_iso; pick_user; pick_key; pick_network; pick_report; pick_tz; pick_drive
  summary_and_build || continue
  pick_and_write_usb
  finish
  echo
  agree "Make a stick for another box now? (your answers are kept as defaults)" || break
done
say "Done. The image files in build/ hold your Wi-Fi password: delete them when both boxes are installed."
if agree "Open the live install watch now? (Ctrl-C closes it)"; then
  exec python3 "$HERE/watch-install.py"
fi
