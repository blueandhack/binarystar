#!/usr/bin/env bash
# Phase 3: DeepSeek V4.1 Flash 1214 across both boxes. CLUSTER_ENGINE in .env picks the engine, the same on
# both boxes: strixfold (cluster/strixfold.sh, over the USB4 cables) or strix, below: hyukudan's engine
# (cluster/strix, make strix), over the link.
# Not run directly; the cluster scripts call it with the rank:
#   ./cluster/rpc-worker.sh deepseek   # pollux first: rank 1, waits for castor on the link
#   ./cluster/serve.sh deepseek        # then castor: rank 0, serves the gateway's cluster model on :8081
#   ./cluster/down.sh                  # on each box, to go back to the normal models
# Each box needs its own copy of the model (./models/pull.sh deepseek, 421 GB) and the engine image.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/host/dotenv.sh"; dotenv "$here/.env"

rank="${1:?rank 0 (castor) or 1 (pollux)}"
[[ "${CLUSTER_ENGINE:-strix}" == strixfold ]] && exec "$here/cluster/strixfold.sh" "$rank"
repo=hyukudan/DeepSeek-V4.1-Flash-1214-strix-rotlut-S2
host_dir="${MODELS_DIR}/${repo}"
image="${STRIX_IMAGE:?set STRIX_IMAGE in .env (see .env.example)}"
port=50060                      # the two halves talk over the link on this port (TCP)

for f in DeepSeek-V4.1-Flash-1214-slim-base.gguf DeepSeek-V4.1-Flash-1214.s2-275-325.rotlut-pack \
         DeepSeek-V4.1-Flash-1214-DSpark-MXFP4.gguf; do
  [[ -f "$host_dir/$f" ]] || { echo "missing $host_dir/$f: run ./models/pull.sh deepseek" >&2; exit 1; }
done
docker image inspect "$image" >/dev/null 2>&1 || { echo "no engine image $image: run make strix" >&2; exit 1; }

if [[ "$rank" == 0 ]]; then
  name=binarystar-cluster
  # The HTTP server listens on every address, as the llama.cpp cluster does; the firewall keeps :8081
  # to Tailscale and the link (host/firewall.sh), which is how the gateway reaches it.
  role=(--transport "tcp-connect:${POLLUX_LINK_IP}:${port}" --http-bind 0.0.0.0 --http-port 8081)
else
  name=binarystar-rpc
  role=(--transport "tcp-listen:${port}")
fi

docker compose -f "$here/llm/compose.yaml" --env-file "$here/.env" stop llm
docker rm -f binarystar-cluster binarystar-rpc >/dev/null 2>&1 || true

groups=()
for d in /dev/kfd /dev/dri/renderD*; do groups+=(--group-add "$(stat -c %g "$d")"); done

# The model card's launch line, plus what our tests needed (docs/pages/knowledge/deepseek.md):
#  - the slim base needs its routed overlay named: STRIX_HYBRID_ROT_LUT_* are the GGUF's
#    deepseek41.slim.checkpoint and deepseek41.slim.pack.
#  - --dspark-max-inflight 1 and STRIX_DS41_LOOKUP=0: with two or more requests drafting in one
#    step, the engine let wrong tokens through (upstream issue #1590). One request at a time keeps
#    DSpark (about 53 tok/s on code); with more in flight it takes plain steps and stays correct.
# --oom-score-adj 1000: if memory runs out, the kernel kills this first (see llm/compose.yaml).
docker run -d --name "$name" --network host --oom-score-adj 1000 \
  --device /dev/kfd --device /dev/dri "${groups[@]}" --ulimit memlock=-1:-1 --security-opt seccomp=unconfined \
  -v "$host_dir:/models:ro" \
  -e STRIX_DS41_PACKS=/models \
  -e STRIX_HYBRID_ROT_LUT_ROUTED=auto \
  -e STRIX_HYBRID_ROT_LUT_CHECKPOINT=8ac07968d1224ad9b07c0f15f7c3eb0035d2d579ce51fc5c849bd5bafaf202ef \
  -e STRIX_HYBRID_ROT_LUT_PACK_ID=c1ff76bf6822e82672eb84db57c49ef9688bc5c1777160aaa83164156e12ecb7 \
  -e STRIX_DS41_LOOKUP=0 \
  "$image" strix-deepseek41-serve /models/DeepSeek-V4.1-Flash-1214-slim-base.gguf \
  --rank "$rank" "${role[@]}" \
  --rot-lut-pack /models/DeepSeek-V4.1-Flash-1214.s2-275-325.rotlut-pack \
  --dspark /models/DeepSeek-V4.1-Flash-1214-DSpark-MXFP4.gguf --dspark-ranks 2 --dspark-max-inflight 1 \
  --profile turbo --context 131072 --slots 8 --prefill-rows 4096 >/dev/null

echo "rank $rank started as $name. Loading takes about 10 minutes once both halves run;"
echo "follow with: docker logs -f $name"
if [[ "$rank" == 0 ]]; then
  echo 'Ready when this answers: curl -s localhost:8081/health'
else
  echo "Now run ./cluster/serve.sh deepseek on castor."
fi
