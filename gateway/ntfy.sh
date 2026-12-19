#!/usr/bin/env bash
# Keeps the logins of ntfy, the assistant's push to your phone (gateway/compose.yaml, "ntfy"), in step.
# ntfy lets nothing in without a login, and keeps its users (bcrypt hashes) in the ntfy volume.
#
#   ./gateway/ntfy.sh          the assistant's user: write-only on the topic, with NTFY_PUBLISH_PASSWORD
#                              from .env (make ntfy; make gateway runs it too)
#   ./gateway/ntfy.sh phone    asks for a password for the phone's user, read-only on the topic, which the
#                              ntfy app signs in with (make ntfy-phone; again to change it)
#   ./gateway/ntfy.sh https    an HTTPS address for the app: Tailscale Serve on port 8443 of pollux's
#                              Tailscale name, written to NTFY_BASE_URL in .env (make ntfy-https; then
#                              make gateway). The app's server must be that address exactly, or an
#                              iPhone's wake-ups miss it. tailscale serve --https=8443 off undoes it
#
# Passwords go to ntfy in its environment, never on a command line.
set -euo pipefail
cd "$(dirname "$0")/.."
TOPIC=assistant
PHONE_USER=${NTFY_PHONE_USER:-phone}
HTTPS_PORT=8443   # 2586 is Docker's on every address, so Tailscale can't take it too

if [ "${1:-}" = https ]; then
  name=$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
  case $name in *.ts.net) ;; *) echo "ntfy: HTTPS needs Tailscale's MagicDNS name (got \"$name\")" >&2; exit 1 ;; esac
  sudo tailscale serve --bg --https="$HTTPS_PORT" http://127.0.0.1:2586 >/dev/null
  set_env() { if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else printf '%s=%s\n' "$1" "$2" >> .env; fi; }
  url="https://$name:$HTTPS_PORT"
  set_env NTFY_BASE_URL "$url"
  echo "ntfy: $url (Tailscale only), now NTFY_BASE_URL in .env. Run make gateway, then use that"
  echo "      address as the ntfy app's server. http://pollux:2586 keeps working."
  # Tapping a notification opens the chat page: its HTTPS address too, when Tailscale serves it at /
  # (the chat page's HTTPS address, docs "Chat"), unless .env already names another
  if [ -z "$(sed -n 's/^ASSISTANT_CHAT_URL=//p' .env | tail -n 1)" ] && tailscale serve status --json |
     python3 -c 'import json,sys; sys.exit("/" not in json.load(sys.stdin).get("Web",{}).get(sys.argv[1]+":443",{}).get("Handlers",{}))' "$name"; then
    set_env ASSISTANT_CHAT_URL "https://$name/"
    echo "      Tapping a notification opens https://$name/ (ASSISTANT_CHAT_URL)."
  fi
  exit 0
fi

running() { [ "$(docker inspect -f '{{.State.Running}}' ntfy 2>/dev/null)" = true ]; }
has_user() { docker exec ntfy ntfy user list 2>&1 | grep -qE "^user $1 "; }
set_user() {    # name, permission; the password in $NTFY_PASSWORD
  if has_user "$1"; then
    docker exec -e NTFY_PASSWORD ntfy ntfy user change-pass "$1" >/dev/null
  else
    docker exec -e NTFY_PASSWORD ntfy ntfy user add --role=user "$1" >/dev/null
  fi
  docker exec ntfy ntfy access "$1" "$TOPIC" "$2" >/dev/null
}

running || { echo "ntfy: not running (make gateway starts it)" >&2; exit 1; }
for _ in $(seq 20); do docker exec ntfy ntfy user list >/dev/null 2>&1 && break; sleep 0.5; done

if [ "${1:-}" = phone ]; then
  read -rsp "Password for the ntfy app's user \"$PHONE_USER\": " a; echo
  read -rsp "Again: " b; echo
  [ -n "$a" ] && [ "$a" = "$b" ] || { echo "ntfy: the two don't match (or are empty); nothing changed" >&2; exit 1; }
  NTFY_PASSWORD=$a set_user "$PHONE_USER" read-only
  base=$(sed -n 's/^NTFY_BASE_URL=//p' .env | tail -n 1)
  echo "ntfy: \"$PHONE_USER\" can read the topic \"$TOPIC\". In the ntfy app, add the server ${base:-http://pollux:2586}"
  echo "      with that user and password, then subscribe to \"$TOPIC\"."
  exit 0
fi

pw=$(sed -n 's/^NTFY_PUBLISH_PASSWORD=//p' .env | tail -n 1)
if [ -z "$pw" ] || [ "$pw" = change-me ]; then
  echo "ntfy: NTFY_PUBLISH_PASSWORD is not set in .env, so the assistant doesn't use ntfy (the chat app's own notifications still come)"
  exit 0
fi
NTFY_PASSWORD=$pw set_user assistant write-only
echo "ntfy: the assistant can publish to \"$TOPIC\"$(has_user "$PHONE_USER" && echo ", and \"$PHONE_USER\" can read it" || echo "; make ntfy-phone adds a login for your phone")"
