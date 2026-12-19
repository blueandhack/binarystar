#!/usr/bin/env bash
# Keeps the logins of ntfy, the assistant's push to your phone (gateway/compose.yaml, "ntfy"), in step.
# ntfy lets nothing in without a login, and keeps its users (bcrypt hashes) in the ntfy volume.
#
#   ./gateway/ntfy.sh          the assistant's user: write-only on the topic, with NTFY_PUBLISH_PASSWORD
#                              from .env (make ntfy; make gateway runs it too)
#   ./gateway/ntfy.sh phone    asks for a password for the phone's user, read-only on the topic, which the
#                              ntfy app signs in with (make ntfy-phone; again to change it)
#
# Passwords go to ntfy in its environment, never on a command line.
set -euo pipefail
cd "$(dirname "$0")/.."
TOPIC=assistant
PHONE_USER=${NTFY_PHONE_USER:-phone}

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
  echo "ntfy: \"$PHONE_USER\" can read the topic \"$TOPIC\". In the ntfy app, add the server http://pollux:2586"
  echo "      with that user and password, then subscribe to \"$TOPIC\"."
  exit 0
fi

pw=$(sed -n 's/^NTFY_PUBLISH_PASSWORD=//p' .env | tail -n 1)
if [ -z "$pw" ] || [ "$pw" = change-me ]; then
  echo "ntfy: NTFY_PUBLISH_PASSWORD is not set in .env, so the assistant can't send notifications"
  exit 0
fi
NTFY_PASSWORD=$pw set_user assistant write-only
echo "ntfy: the assistant can publish to \"$TOPIC\"$(has_user "$PHONE_USER" && echo ", and \"$PHONE_USER\" can read it" || echo "; make ntfy-phone adds a login for your phone")"
