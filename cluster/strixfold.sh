#!/usr/bin/env bash
# Phase 3: DeepSeek V4.1 Flash 1214 (3.25 bits, with the no-refusals add-on) across both boxes on StrixFold,
# over the two USB4 cables. cluster/deepseek.sh runs it when CLUSTER_ENGINE in .env is strixfold:
#   ./cluster/rpc-worker.sh deepseek   # pollux: rank 1
#   ./cluster/serve.sh deepseek        # castor: rank 0, serves the gateway's cluster model on :8081
#   ./cluster/down.sh                  # on each box, to go back to the normal models
# Needs, once per box: make strixfold (the engine), its half of the model in STRIXFOLD_DIR and make cables
# (docs/pages/start/cluster.md). The halves start in either order.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/host/dotenv.sh"; dotenv "$here/.env"

rank="${1:?rank 0 (castor) or 1 (pollux)}"
image="${STRIXFOLD_IMAGE:?set STRIXFOLD_IMAGE in .env (see .env.example)}"
dir="${STRIXFOLD_DIR:-$(dirname "$here")/strixfold}"
[[ "$rank" == 0 ]] && name=binarystar-cluster || name=binarystar-rpc

[[ "$rank" == 0 ]] && pictures=(bundle/vision/vision.safetensors pil/PIL/__init__.py) || pictures=()
for f in deploy/DEPLOY.json bundle/inputs_manifest.json bundle/model/chat_template.jinja \
         "bundle/rank$rank/rank-cache/rank${rank}of2-fitq2-325.bin" "bundle/sidecars/rank${rank}of2-fitq2-325-unbound.bin" \
         bundle/ds-kit-1m/rope.json bundle/ds-kit-1m/vision/gate_bias_vl.safetensors ${pictures[@]+"${pictures[@]}"}; do
  [[ -f "$dir/$f" ]] || { echo "missing $dir/$f: see docs, Cluster mode" >&2; exit 1; }
done
docker image inspect "$image" >/dev/null 2>&1 || { echo "no engine image $image: run make strixfold" >&2; exit 1; }
"$here/cluster/cables.sh" up       # before the models stop: without both cables there is nothing to start

docker compose -f "$here/llm/compose.yaml" --env-file "$here/.env" stop llm
docker rm -f binarystar-cluster binarystar-rpc >/dev/null 2>&1 || true

# The engine runs as the folder's owner, also when host/cluster.py starts this as root.
owner="$(stat -c %u:%g "$dir")"
conf="$(mktemp "$dir/cluster.conf.XXXXXX")"
{ cat "$dir/src/tools/dsv41-hip/serve.conf"; echo
  echo "BUNDLE_SHA256=$(sha256sum "$dir/bundle/inputs_manifest.json" | cut -d' ' -f1)"
  cat "$here/cluster/strixfold/serve.conf"; } > "$conf"
chown "$owner" "$conf"; chmod 644 "$conf"; mv "$conf" "$dir/cluster.conf"

groups=()
for d in /dev/kfd /dev/dri/renderD*; do groups+=(--group-add "$(stat -c %g "$d")"); done
# --oom-score-adj 1000: if memory runs out, the kernel kills this first (see llm/compose.yaml).
docker run -d --name "$name" --network host --oom-score-adj 1000 \
  --device /dev/kfd --device /dev/dri "${groups[@]}" -u "$owner" --ulimit memlock=-1:-1 \
  --cap-drop ALL --security-opt no-new-privileges --security-opt seccomp=unconfined \
  -e HOME=/w -e USER=strixfold -e TF_SERVE_CONF=/w/cluster.conf -e RUN_ID=cluster \
  -v "$dir:/w" -v "$here/cluster/strixfold/run.sh:/run.sh:ro" \
  "$image" bash /run.sh "$rank" >/dev/null

echo "rank $rank started as $name. Loading takes about a minute once both halves run;"
echo "follow with: docker logs -f $name"
if [[ "$rank" == 0 ]]; then echo 'Ready when this answers: curl -s localhost:8081/health'
else echo "Now run ./cluster/serve.sh deepseek on castor."; fi
