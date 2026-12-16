# Phase 2 · Two nodes

Prepare [both hosts](hardware.md) and set `NODE` and `LLM_CONFIG` on each. The table describes configured models. The download presets cover only part of the catalog. Check the [model library](../guides/models.md) for missing files, including locally built checkpoints.

| Node | `LLM_CONFIG` | Models |
| --- | --- | --- |
| castor | `castor.yaml` | `qwen4-35b`, `qwen4-35b-a3b`, `qwen4-35b-cyber`, `qwen4-35b-pi`, `qwen4-35b-pi-uncensored`, `qwen3.8-flash-next` and `qwen3.8-flash-next-1m` (on Halogen, see [Engines](../knowledge/engines.md)), `minimax-m2.5` (Q3_K_M, about 110GB); as many at once as fit in memory (see [Sharing memory](../architecture/memory.md)) |
| pollux | `pollux.yaml` | `gpt-oss-120b`, `qwen4-35b-a3b-pollux`, `qwen4-35b-pollux`, `qwen4-35b-pi-pollux`, `qwen4-35b-pi-uncensored-pollux` or `qwen3.8-flash-next-uncensored`, plus `qwen3-embedding-0.6b`, `qwen3-reranker-0.6b` and the chat page's helper `qwen3.5-4b` kept loaded beside them; eight image models (see [Images](../guides/images.md)) and the video models `minimax-h3`, `minimax-h3-nsfw` and `ltx-2.5` (see [Video](../guides/video.md)) |

## Start the services

Run each block on the indicated host from `~/binarystar`. When moving from Phase 1, change `LLM_CONFIG` to `pollux.yaml` in pollux’s `.env` first. The new model set needs the ComfyUI image that `make up` builds. Set a [hub password](../architecture/access.md#signing-in) on each box the first time.

```sh
# castor
./models/pull.sh castor && make up
```

```sh
# pollux
make up                           # build the images used by the converters first
./models/pull.sh pollux
make gateway                      # LiteLLM on :4000, Open WebUI repointed at it
make key APP=zed                  # one key per app; usage is logged per key
```

Clients now use `http://pollux:4000/v1` with their own key and any model id above. LiteLLM reaches castor over the private link. For Open WebUI's own key, run `make key APP=open-webui`, put it in `.env` as `OPENWEBUI_LITELLM_KEY`, then run `make gateway`.

## Switch Open WebUI from Phase 1

Open WebUI saves its connection the first time it starts, so after Phase 1 it keeps talking to llama-swap. Only on an empty installation, if nobody has signed up yet and you can discard the volume, remove it and start it again: `docker rm -f open-webui && docker volume rm gateway_open-webui && make gateway`. If people already use it, change the URL to `http://litellm:4000/v1` under Admin → Settings → Connections instead.

For the next step, [connect an app](../guides/clients.md), try [cluster mode](cluster.md) or set up [monitoring](../operations/monitoring.md).
