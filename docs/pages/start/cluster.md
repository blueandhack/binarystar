---
title: "Run DeepSeek and Qwen3.5 397B on two MS-S1 MAX PCs"
description: "Set up cluster mode for DeepSeek V4.1 Flash, Qwen3.5 397B or MiniMax M2.5 REAP on two Ryzen AI Max+ 395 nodes. Check readiness and return to normal service."
keywords: ["DeepSeek V4.1 Flash", "StrixFold", "Qwen3.5 397B", "MiniMax M2.5 REAP", "llama.cpp RPC", "USB4", "10 GbE"]
---

# Phase 3 · Run DeepSeek and Qwen in cluster mode {#phase-3-cluster-mode}

Use cluster mode for a model that needs both machines. **Starting it stops both normal model servers.** Wait for chats, image jobs and video jobs to finish. Run the following from `~/binarystar` on the indicated box.

1. On castor, run `./models/pull.sh reap` for MiniMax M2.5 REAP 139B Q8_0 or `./models/pull.sh qwen397` for Qwen3.5 397B UD-IQ4_XS. The `cluster` preset downloads both. For DeepSeek V4.1 Flash, see [below](#deepseek-v41-flash).
2. On pollux, run `./cluster/rpc-worker.sh`. Check the log for the worker listening on the private link.
3. On castor, run `./cluster/serve.sh reap` or `./cluster/serve.sh qwen397` to match the download. Follow loading with `docker logs -f binarystar-cluster`.
4. Check `curl -fsS http://localhost:8081/health` on castor. Once ready, use the [gateway](../guides/clients.md#check-the-gateway) with model ID `cluster`. Both choices have a 65,536-token context.

When finished, run `./cluster/down.sh` on **each** box. Check `curl -fsS http://localhost:8080/v1/models` on both. Use the same recovery steps if startup fails after the worker starts.

The server uses the prompt batching and ngram settings from `${fast}`. In a test with MiniMax M2.5 Q3_K_M, castor alone wrote 35 tokens/s and the split model wrote 30 tokens/s.

## DeepSeek V4.1 Flash

DeepSeek V4.1 Flash runs on one of two engines. `CLUSTER_ENGINE` in `.env` picks it, and must be the same on both boxes:

| | `strixfold` | `strix` |
|---|---|---|
| Engine | [StrixFold](https://github.com/akamotaco/StrixFoldQ) | [hyukudan's](https://github.com/hyukudan/strix-halo-engine-lab) |
| Code / prose, one chat | 78 / 47 tokens/s | 53 / 33 tokens/s |
| Between the boxes | two USB4 cables | the private link |
| Ready after | about a minute | about 10 minutes |
| Refusals | rarely: it loads the no-refusals add-on | as DeepSeek made it |
| Pictures | read, since 2026-12-30 | not set up |

The [tests](../knowledge/deepseek.md#strixfold) have the details. To change engine, switch cluster mode off, edit `CLUSTER_ENGINE` on both boxes and switch it on again.

The chat page lists it for every account as **No refusals: DeepSeek V4.1 Flash on both boxes**. It answers only while cluster mode is on. It also stands in for Everyday then, so the [Assistant](../guides/assistant.md) and its briefs keep working.

### StrixFold

1. Connect the **front** USB4 ports of the two boxes with two cables, each to the same port on the other box. The rear ports dropped the link and lost packets in our test.
2. On each box, run `make cables` once. It gives the two ports their addresses (`10.77.20.0/30` and `10.77.21.0/30`), which systemd-networkd puts back when a cable returns. Run `make firewall` too, which lets the engine's ports in over the cables only.
3. On each box, add `kho=off` to `GRUB_CMDLINE_LINUX` in `/etc/default/grub`, then run `sudo update-grub` and reboot. StrixFold wants 6 GiB free after loading, and pollux had only 5.2 until this gave back the memory that Linux reserves for kexec handover. `host/setup.sh` doesn't add it.
4. Copy `CLUSTER_ENGINE`, `STRIXFOLD_COMMIT` and `STRIXFOLD_IMAGE` from `.env.example` into `.env` on each box.
5. On castor, run `make strixfold` (about 20 minutes, a 31 GB image). Copy the image to pollux with `docker save`, and the `src` and `deploy` folders of `STRIXFOLD_DIR` (default: `strixfold` beside this repo's folder).
6. Prepare each box's half of the model with StrixFold's own tools (its `BUILD_AND_RUN.md`), from [AdrienBrault's 3.25-bit FITQ2 build](https://huggingface.co/AdrienBrault/DeepSeek-V4.1-Flash-1214-FITQ2-3.25bpw) and [StrixFold's companion files](https://huggingface.co/akamotaco/DeepSeek-V4.1-Flash-1214-FITQ2-3.25bpw-StrixFold), which include the add-on. Each half takes about 210 GB. The [test page](../knowledge/deepseek.md#strixfold) lists what we ran into.
7. For pictures, take the `vision` folder (971 MB) of the same companion files. Copy all of it to `bundle/vision` on castor, and `gate_bias_vl.safetensors` to `bundle/ds-kit/vision` on both boxes. To do without them, set `MODALITIES=text` in `cluster/strixfold/serve.conf` on both boxes and remove the vision files from the check in `cluster/strixfold.sh`.
8. Make the position tables for the 1M context (512 MB, a few seconds). StrixFold's own steps make them for 131,072 tokens. On castor, in `STRIXFOLD_DIR`, copy `bundle/ds-kit` to `bundle/ds-kit-1m`, then run in the engine's image, with that folder as `/w`: `/w/venvs/inputs/bin/python3 /w/src/tools/dsv41-hip/make_rope_tables.py /w/bundle/model/config.json /w/bundle/ds-kit-1m 1048576 --reference /w/src/tools/dsv41-hip/assets/rope_reference_1048576.json`. It checks the result against StrixFold's checksums. Copy `bundle/ds-kit-1m` to pollux.

A cable that drops, even for two seconds, stops both halves. They start again by themselves in about a minute, and the hub's row says *restarting* meanwhile. Chats that were running fail and need to be sent again. After 8 minutes without the other half, or 6 stops within an hour, the box goes back to its own models.

Four chats can run at once, sharing 1,048,576 tokens of context. One chat may use nearly all of it (1,046,510 tokens, the reply included). Reading that much takes about 11 minutes the first time; follow-ups start in about 1.4 seconds while the engine still keeps the chat. Meanwhile, requests with at most 8,192 new tokens (`FILL_CUT_IN` in `cluster/strixfold/serve.conf`) start within a few seconds but write only 2 to 3 tok/s. Longer ones wait until the reading is done. [Measurements](../knowledge/deepseek.md#strixfold).

### hyukudan's engine

Built here from a pinned commit. Both boxes keep their own copy of the model, and the two halves talk over the private link.

Once, on each box:

1. Run `make strix` to build the engine image (`STRIX_IMAGE`, about 20 minutes). It needs `STRIX_COMMIT` and `STRIX_IMAGE` in `.env`, copied from `.env.example`. To build it only once, copy the image to the other box instead: `docker save binarystar/strix:d34f3598fd | ssh pollux-link docker load`.
2. Run `./models/pull.sh deepseek` (421 GB). To download it only once, run it on one box and copy the folder to the other over the link: `rsync -a /srv/models/hyukudan/ pollux-link:/srv/models/hyukudan/`.

### Switch it on

Once on each box, run `make cluster-switch`. It installs `host/cluster.py`, which the hub's Cluster row uses.

To switch it on, use the Cluster row of either box on the hub: click **Turn on**, then **Confirm** within 6 seconds. The hub refuses while a model is answering on either box, so wait for chats, image jobs and video jobs to finish. Each box's half stops its models, and the two find each other on the link. The row counts the minutes while it loads. When castor's row says *ready on :8081*, pick the `cluster` model on the chat page or in the gateway. Its context is about 131,000 tokens, and it calls tools. If a half stops before it is ready, or stops for good later, the box goes back to its models, and the row shows why.

**Turn off** on either row puts both boxes back on their models in a few seconds. Each model then loads at its first request, as after a restart: Everyday's first chat waited 26 s in the test on 2026-12-18. It also ends the other cluster models when they were started by hand. A reboot ends cluster mode too: each box starts its own models again.

The row says *engine test running, not on :8081* when the engine runs in a container that `cluster/` didn't start, such as a benchmark. That is not cluster mode, so port 8081 doesn't answer, and the row has no button until the test ends. The Models page says *Engine test* on the box's card.

Without the hub, the same by hand:

1. On pollux, run `./cluster/rpc-worker.sh deepseek`. Its half waits for castor.
2. On castor, run `./cluster/serve.sh deepseek`. Follow it with `docker logs -f binarystar-cluster`.
3. It is ready when `curl -fsS http://localhost:8081/health` answers on castor.
4. To switch it off, run `./cluster/down.sh` on each box, as for the other cluster models.

Each half holds 110 to 112 GiB of the 114 GiB GPU limit, so nothing else loads beside it: not even pollux's helper and embedding models, so chat titles and document search wait too. On hyukudan's engine, one chat at a time gets DSpark's speculative decoding. While more are running, the engine takes plain steps, about 14 tokens/s each. That limit works around an engine bug that put stray tokens into replies when several chats drafted at once ([the details](../knowledge/deepseek.md#the-stray-tokens)). The commit in use since 2026-12-29 passed one check without it, but [the upstream issue](https://github.com/hyukudan/strix-halo-engine-lab/issues/1590) is still open, so the limit stays.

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

See [cluster model credits](../reference/model-credits.md#cluster-models) for the original DeepSeek, Qwen and MiniMax releases and the files each engine uses.

To speed up the download, fetch one model on each box (`./models/pull.sh reap` on castor, `./models/pull.sh qwen397` on pollux), then copy pollux's to castor over the cable: `rsync -a /srv/models/unsloth/Qwen3.5-397B-A17B-GGUF/ castor-link:/srv/models/unsloth/Qwen3.5-397B-A17B-GGUF/`.

The model files only need to be on castor: it sends pollux its share at load time. The worker keeps a copy of that share on pollux's disk (Docker volume `binarystar-rpc-cache`, about half of each model), so the next load is faster. Clear it with `docker volume rm binarystar-rpc-cache` when the space is needed.

Changes from the plan

- llama.cpp replaced `-dio` with `--load-mode dio`, which `serve.sh` uses.
- The RPC worker binary is now `ggml-rpc-server` (it was `rpc-server`). `rpc-worker.sh` accepts either.
- kyuz0's images say they include llama.cpp RPC with RDMA support, but this was not confirmed by running them. If the worker reports no binary, build llama.cpp with `-DGGML_RPC=ON` as in AMD's two-node playbook.
