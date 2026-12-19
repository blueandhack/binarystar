---
title: "Run Open WebUI and llama-swap on one MS-S1 MAX"
description: "Run gpt-oss-120b and Qwen3-Coder-Next on a 128 GB Strix Halo mini PC. Check the first Open WebUI reply and compare Vulkan with ROCm."
keywords: ["Open WebUI", "llama-swap", "gpt-oss-120b", "Qwen3-Coder-Next", "Strix Halo"]
---

# Phase 1 · Run Open WebUI on one MS-S1 MAX {#phase-1-one-box}

Start with [a prepared pollux](hardware.md). Set `LLM_CONFIG=phase1.yaml` in `.env` and allow about 140 GB for the three starter models. Run the following commands from `~/binarystar`.

```sh
./models/pull.sh phase1           # gpt-oss-120b, Qwen3-Coder-Next, Qwen3.6-35B-A3B
make up                           # LLM_CONFIG=phase1.yaml
make password                     # set the hub login
make webui                        # Open WebUI on :3000, straight to llama-swap
curl localhost:8080/v1/models
```

Over Tailscale, point your editor and agents at `http://pollux:8080/v1`. llama-swap loads a model on its first request and unloads it after 30 idle minutes. Its web UI on `:8080` shows what is loaded.

## Check the first reply

Open `http://pollux.local:3000` at home or `http://pollux:3000` over Tailscale. Create the first Open WebUI account and select `gpt-oss-120b`. You can also test directly on pollux.

```sh
curl -fsS http://localhost:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"gpt-oss-120b","messages":[{"role":"user","content":"What is 2 + 2?"}],"max_tokens":256}'
make status
```

The first request loads the weights. Look for a reply in `choices[0].message.content` and the model in `make status`. Phase 1 loads one model at a time. The starter IDs are `gpt-oss-120b`, `qwen3-coder-next` and `qwen3.6-35b-a3b`.

`make webui` starts only the chat container. The [two-node setup](two-nodes.md) adds per-app keys and the services for document search, code execution, voice and media.

## Backends

To try ROCm against Vulkan, set `LLM_IMAGE` to `docker.io/kyuz0/amd-strix-halo-toolboxes:rocm-10.0`, then run `make up`. Compare with `make bench MODEL=<id>`. Vulkan RADV usually wins on generation and ROCm on prompt processing. Pin whichever wins by its dated tag (`docker.io/kyuz0/amd-strix-halo-toolboxes` lists them).

Leave the BIOS/OS power profile on high.

Continue to [the gateway and two nodes](two-nodes.md).
