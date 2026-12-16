# Phase 3 · Cluster mode

Use cluster mode for a model that needs both machines. **Starting it stops both normal model servers.** Wait for chats, image jobs and video jobs to finish. Run the following from `~/binarystar` on the indicated box.

1. On castor, run `./models/pull.sh reap` for MiniMax M2.5 REAP 139B Q8_0 or `./models/pull.sh qwen397` for Qwen3.5 397B UD-IQ4_XS. The `cluster` preset downloads both.
2. On pollux, run `./cluster/rpc-worker.sh`. Check the log for the worker listening on the private link.
3. On castor, run `./cluster/serve.sh reap` or `./cluster/serve.sh qwen397` to match the download. Follow loading with `docker logs -f binarystar-cluster`.
4. Check `curl -fsS http://localhost:8081/health` on castor. Once ready, use the [gateway](../guides/clients.md#check-the-gateway) with model ID `cluster`. Both choices have a 65,536-token context.

When finished, run `./cluster/down.sh` on **each** box. Check `curl -fsS http://localhost:8080/v1/models` on both. Use the same recovery steps if startup fails after the worker starts.

The server uses the prompt batching and ngram settings from `${fast}`. In a test with MiniMax M2.5 Q3_K_M, castor alone wrote 35 tokens/s and the split model wrote 30 tokens/s.

## Measured performance

REAP-139B Q8_0 across both boxes, measured on 2026-12-06 (load 3–4 minutes with the worker's cache warm):

| Setup | Writing, new text | Writing, edit | Prompt reading |
|---|---|---|---|
| as `serve.sh` ran it | 17 tok/s | 15.5 tok/s | 719 tok/s |
| plus `${fast}` | 16–17 tok/s | 52 tok/s | 884 tok/s |

`--split-mode tensor` (both GPUs work on every layer at once) is not implemented for MiniMax in this llama.cpp build; it refuses to load.

The 397B at UD-Q4_K_XL does not fit. Twice, pollux's worker ran out of memory while taking its half: the first time the kernel killed it (and other processes on pollux with it), the second time, at 16k context with an 8-bit context cache, pollux stopped answering on every network and had to be restarted by hand. 228 GiB of weights leaves about 6 GiB a box for the context, the working buffers and the OS.

`serve.sh` now refuses anything over 200 GiB (`CLUSTER_MAX_GB`). `pull.sh` and `serve.sh` now use UD-IQ4_XS (177 GiB), which leaves about 20 GiB a box under the 114 GiB limit.

Tested end to end on 2026-12-06 with REAP: `rpc-worker.sh` on pollux, `serve.sh reap` on castor (ready in 3 minutes), the gateway's `cluster` model answered (200 tokens in 14 s including the prompt), Grafana showed cluster mode, and `down.sh` on both boxes brought every normal model back. With REAP loaded, each box still had about 40 GiB free.

Qwen3.5-397B UD-IQ4_XS across both boxes, the same day: ready in 5 minutes; writing 14 tok/s, edits 55 tok/s, prompt reading 414 tok/s. Each box kept at least 27 GiB free while it loaded and ran.

## Downloads and RPC

To speed up the download, fetch one model on each box (`./models/pull.sh reap` on castor, `./models/pull.sh qwen397` on pollux), then copy pollux's to castor over the cable: `rsync -a /srv/models/unsloth/Qwen3.5-397B-A17B-GGUF/ castor-link:/srv/models/unsloth/Qwen3.5-397B-A17B-GGUF/`.

The model files only need to be on castor: it sends pollux its share at load time. The worker keeps a copy of that share on pollux's disk (Docker volume `binarystar-rpc-cache`, about half of each model), so the next load is faster. Clear it with `docker volume rm binarystar-rpc-cache` when the space is needed.

Changes from the plan

- llama.cpp replaced `-dio` with `--load-mode dio`, which `serve.sh` uses.
- The RPC worker binary is now `ggml-rpc-server` (it was `rpc-server`). `rpc-worker.sh` accepts either.
- kyuz0's images say they include llama.cpp RPC with RDMA support, but this was not confirmed by running them. If the worker reports no binary, build llama.cpp with `-DGGML_RPC=ON` as in AMD's two-node playbook.
