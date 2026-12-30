#!/usr/bin/env bash
# Phase 3, on castor: serve one model split across both boxes, on :8081.
# Start ./cluster/rpc-worker.sh on pollux first.
#   ./cluster/serve.sh reap       # MiniMax-M2.5-REAP-139B Q8_0, about 17 tokens/s
#   ./cluster/serve.sh qwen397    # Qwen3.5-397B-A17B UD-IQ4_XS (177 GiB), about 14 tokens/s
#   ./cluster/serve.sh deepseek   # DeepSeek V4.1 Flash, about 73 tokens/s on code (CLUSTER_ENGINE in .env)
#                                 # (start ./cluster/rpc-worker.sh deepseek on pollux first; cluster/deepseek.sh)
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/host/dotenv.sh"; dotenv "$here/.env"

[[ "${1:-}" == deepseek ]] && exec "$here/cluster/deepseek.sh" 0

case "${1:-}" in
  reap)    model=/models/mradermacher/MiniMax-M2.5-REAP-139B-A10B-GGUF/MiniMax-M2.5-REAP-139B-A10B.Q8_0.gguf; ctx=65536 ;;
  qwen397) model=/models/unsloth/Qwen3.5-397B-A17B-GGUF/UD-IQ4_XS/Qwen3.5-397B-A17B-UD-IQ4_XS-00001-of-00005.gguf; ctx=65536 ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac

# Each box gives the GPU 114 GiB (host/setup.sh); the context and working buffers need about
# 10 GiB a box on top of the weights. A model over the limit does not fail cleanly: it takes
# the OS's memory too (it froze pollux on 2026-12-06). CLUSTER_MAX_GB=0 skips the check.
max_gb="${CLUSTER_MAX_GB:-200}"
host_model="${MODELS_DIR}${model#/models}"
if [[ "${host_model}" == *-00001-of-* ]]; then
  gb=$(( $(du -cb "${host_model%-00001-of-*}"-0*.gguf | tail -1 | cut -f1) / 1024**3 ))
else
  gb=$(( $(stat -c %s "$host_model") / 1024**3 ))
fi
if (( max_gb > 0 && gb > max_gb )); then
  echo "$1 is ${gb} GiB of weights; both boxes together safely hold ${max_gb} GiB. Use a smaller file." >&2
  exit 1
fi

docker compose -f "$here/llm/compose.yaml" --env-file "$here/.env" stop llm
docker rm -f binarystar-cluster >/dev/null 2>&1 || true

# --load-mode dio (direct I/O) avoids load hangs on very large models; it replaced -dio.
docker run -d --name binarystar-cluster --network host --oom-score-adj 1000 \
  --device /dev/dri --device /dev/kfd --security-opt seccomp=unconfined \
  -v "${MODELS_DIR}:/models:ro" \
  --entrypoint llama-server "binarystar/llm:${NODE}" \
  --host 0.0.0.0 --port 8081 --alias cluster \
  -m "$model" -c "$ctx" -ngl 999 -fa on --load-mode dio --jinja --metrics \
  -ub 2048 -b 2048 --spec-type ngram-mod \
  --spec-ngram-mod-n-match 12 --spec-ngram-mod-n-min 32 --spec-ngram-mod-n-max 256 \
  --rpc "${POLLUX_LINK_IP}:50052"

echo "Loading; follow with: docker logs -f binarystar-cluster"
echo "Ready when this answers: curl -s localhost:8081/health"
