#!/usr/bin/env bash
# Phase 3: leave cluster mode on this box and restart the normal model server.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
docker rm -f binarystar-cluster binarystar-rpc >/dev/null 2>&1 || true
docker compose -f "$here/llm/compose.yaml" --env-file "$here/.env" start llm
