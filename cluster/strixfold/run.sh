#!/usr/bin/env bash
# Inside the container: run this box's half, and start it again when it stops. A cable that drops, even
# for two seconds, stops both halves; loading again takes about a minute. It gives up, and the container
# stops, after GIVE_UP_S without the two halves linked, or after MAX_STARTS starts in an hour.
# host/cluster.py then puts the box back on its own models.
set -u
rank=$1 run=/w/run/cluster
: "${TOOLS:=/w/src/tools/dsv41-hip}" "${GIVE_UP_S:=480}" "${MAX_STARTS:=6}" "${PAUSE_S:=5}"
pid='' stopping='' starts=() linked=$(date +%s)
trap 'stopping=1; [ -z "$pid" ] || kill -TERM "$pid" 2>/dev/null' TERM INT
while :; do
  now=$(date +%s) recent=()
  for t in ${starts[@]+"${starts[@]}"}; do (( now - t < 3600 )) && recent+=("$t"); done
  starts=(${recent[@]+"${recent[@]}"} "$now")
  if (( ${#starts[@]} > MAX_STARTS )); then echo "cluster: stopped $MAX_STARTS times within an hour, giving up"; exit 1; fi
  rm -rf "$run"
  if bash "$TOOLS/serve-rank$rank.sh" start; then
    pid=$(cat "$run/rank$rank.pid")
    [ -z "$stopping" ] || kill -TERM "$pid" 2>/dev/null
    tail --pid="$pid" -n +1 -f "$run/rank$rank.log" & t=$!
    # rank 1 says loaded_s once it has linked to rank 0; rank 0 answers /health once both are up
    while kill -0 "$pid" 2>/dev/null; do
      if [ "$rank" = 1 ]; then grep -q '"loaded_s"' "$run/rank1.log" 2>/dev/null && linked=$(date +%s)
      else curl -fsS -m 3 -o /dev/null http://127.0.0.1:8081/health 2>/dev/null && linked=$(date +%s); fi
      (( $(date +%s) - linked > GIVE_UP_S )) && kill -TERM "$pid" 2>/dev/null
      sleep 2 & wait $!
    done
    wait "$t" 2>/dev/null; pid=''
  fi
  [ -z "$stopping" ] || exit 0
  if (( $(date +%s) - linked > GIVE_UP_S )); then echo "cluster: the other half didn't come within $((GIVE_UP_S / 60)) min, giving up"; exit 1; fi
  echo "cluster: this half stopped, starting it again in ${PAUSE_S} s"
  sleep "$PAUSE_S" & wait $!
done
