#!/usr/bin/env bash
# Phase 3, on castor: serve one model split across both boxes, on :8081.
# Start ./cluster/rpc-worker.sh on pollux first.
#   ./cluster/serve.sh reap       # MiniMax-M2.5-REAP-139B Q8_0, about 15 tokens/s
#   ./cluster/serve.sh qwen397    # Qwen3.5-397B-A17B UD-Q4_K_XL, about 12 tokens/s
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
set -a; . "$here/.env"; set +a

case "${1:-}" in
  reap)    model=/models/mradermacher/MiniMax-M2.5-REAP-139B-A10B-GGUF/MiniMax-M2.5-REAP-139B-A10B.Q8_0.gguf; ctx=65536 ;;
  qwen397) model=/models/unsloth/Qwen3.5-397B-A17B-GGUF/UD-Q4_K_XL/Qwen3.5-397B-A17B-UD-Q4_K_XL-00001-of-00006.gguf; ctx=65536 ;;
  *) sed -n '2,6p' "$0"; exit 1 ;;
esac

docker compose -f "$here/llm/compose.yaml" --env-file "$here/.env" stop llm
docker rm -f binarystar-cluster >/dev/null 2>&1 || true

# --load-mode dio (direct I/O) avoids load hangs on very large models; it replaced -dio.
docker run -d --name binarystar-cluster --network host \
  --device /dev/dri --device /dev/kfd --security-opt seccomp=unconfined \
  -v "${MODELS_DIR}:/models:ro" \
  --entrypoint llama-server "binarystar/llm:${NODE}" \
  --host 0.0.0.0 --port 8081 --alias cluster \
  -m "$model" -c "$ctx" -ngl 999 -fa on --load-mode dio --jinja --metrics \
  --rpc "${POLLUX_LINK_IP}:50052"

echo "Loading; follow with: docker logs -f binarystar-cluster"
echo "Ready when this answers: curl -s localhost:8081/health"
