#!/usr/bin/env bash
# Phase 3, on pollux: stop the normal model server and lend this box's GPU to castor.
#   ./cluster/rpc-worker.sh            # start, for ./cluster/serve.sh reap or qwen397
#   ./cluster/rpc-worker.sh deepseek   # start DeepSeek's second half instead (cluster/deepseek.sh)
#   ./cluster/down.sh                  # stop and go back to normal service
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/host/dotenv.sh"; dotenv "$here/.env"

[[ "${1:-}" == deepseek ]] && exec "$here/cluster/deepseek.sh" 1

docker compose -f "$here/llm/compose.yaml" --env-file "$here/.env" stop llm
docker rm -f binarystar-rpc >/dev/null 2>&1 || true

# Listens only on the private link. -c caches tensors on local disk so the next
# load of the same model does not resend ~100GB over the cable.
# --oom-score-adj 1000: if memory runs out, the kernel kills this first (see llm/compose.yaml).
docker run -d --name binarystar-rpc --network host --oom-score-adj 1000 \
  --device /dev/dri --device /dev/kfd --security-opt seccomp=unconfined \
  -v binarystar-rpc-cache:/root/.cache/llama.cpp \
  --entrypoint bash "binarystar/llm:${NODE}" -c '
    bin=$(command -v ggml-rpc-server || command -v rpc-server) \
      || { echo "no RPC server binary in this image; see README Phase 3" >&2; exit 1; }
    exec "$bin" -H '"${POLLUX_LINK_IP}"' -p 50052 -c'

sleep 3; docker logs binarystar-rpc
