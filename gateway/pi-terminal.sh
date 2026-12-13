#!/bin/sh
# Pi in the models' terminal (README, "The models' terminal"): writes gateway/pi-models.json to
# ~/.pi/agent/models.json in the open-terminal container, and gives Pi a LiteLLM key of its own that
# reaches only the models listed there. The key stays in ~/.pi/agent/litellm.key in the container's
# volume (models.json reads it with `!cat`), never in the repo. Run again after changing
# pi-models.json: the file is rewritten and the same key's model list updated. Run on pollux, from
# ~/binarystar, with LITELLM_MASTER_KEY set (make pi-terminal reads it from .env).
set -eu
cd "$(dirname "$0")/.."
: "${LITELLM_MASTER_KEY:?set LITELLM_MASTER_KEY (make pi-terminal reads it from .env)}"
LITELLM=http://localhost:4000

docker exec -i open-terminal sh -c 'mkdir -p ~/.pi/agent && cat > ~/.pi/agent/models.json' < gateway/pi-models.json

models=$(python3 -c 'import json
print(json.dumps([m["id"] for p in json.load(open("gateway/pi-models.json"))["providers"].values() for m in p["models"]]))')

key=$(docker exec open-terminal cat /home/user/.pi/agent/litellm.key 2>/dev/null || true)
if [ -n "$key" ]; then
    printf '{"key":"%s","models":%s}' "$key" "$models" \
      | curl -fsS -o /dev/null "$LITELLM/key/update" -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
          -H 'Content-Type: application/json' --data-binary @-
    echo "pi-terminal: models.json written; its key kept, now for $models"
else
    printf '{"key_alias":"pi-terminal","metadata":{"app":"pi-terminal"},"models":%s}' "$models" \
      | curl -fsS "$LITELLM/key/generate" -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
          -H 'Content-Type: application/json' --data-binary @- \
      | python3 -c 'import json,sys; print(json.load(sys.stdin)["key"], end="")' \
      | docker exec -i open-terminal sh -c 'umask 077 && cat > ~/.pi/agent/litellm.key'
    echo "pi-terminal: models.json written; a new key for $models"
fi
