---
title: "Set up a two-node LiteLLM gateway for local LLMs"
description: "Connect two MINISFORUM MS-S1 MAX machines over 10 GbE. Configure llama-swap and Open WebUI, check model downloads and create a key for each app."
keywords: ["LiteLLM", "Open WebUI", "llama-swap", "10 GbE", "MINISFORUM MS-S1 MAX"]
---

# Phase 2 · Connect two MS-S1 MAX nodes with LiteLLM {#phase-2-two-nodes}

[Prepare both hosts](hardware.md) and run the commands below from `~/binarystar` on the named box. Set `NODE=castor` and `LLM_CONFIG=castor.yaml` on castor. Set `NODE=pollux` and `LLM_CONFIG=pollux.yaml` on pollux, including when upgrading from Phase 1. Keep the existing secrets.

**Start with `gpt-oss-120b` on pollux.** Both the Phase 1 and pollux download presets include it. The chat menu defaults to Everyday, which needs a separate Swift-Qwen4 checkpoint. A model ID can appear in the menu and API before its files are on disk.

## Start the services

On **castor**, download the preset and start the model server. MiniMax M2.5 is the configured chat model you can test with this preset alone.

```sh
./models/pull.sh castor
make up
curl -fsS http://localhost:8080/v1/models
```

On **pollux**, [sign in to Hugging Face](hardware.md#prepare-model-downloads) and check access to [Ideogram](../guides/images.md#model-loading-and-downloads) before starting the preset. Build the images first because the download script uses them to convert weights.

```sh
make up
./models/pull.sh pollux
curl -fsS http://localhost:8080/v1/models
curl -fsS http://castor-link:8080/v1/models
make gateway
```

Both lists should return on pollux. The second checks the private link. On each new box run [`make password`](../architecture/access.md#signing-in) once for the hub. Skip it where a password is already set.

## Switch Open WebUI from Phase 1

On a fresh two-node install, follow these steps too. The connection may already point at LiteLLM.

1. Once LiteLLM is up, run `make key APP=open-webui` on pollux. Store the returned key as `OPENWEBUI_LITELLM_KEY` in pollux’s `.env` and run `make gateway` again. Without this setting Compose falls back to the master key.
2. Open `http://pollux:3000` over Tailscale or `http://pollux.local:3000` at home. Sign in or create the first account. Open WebUI remembers its first connection. Under **Settings → Admin → Connections**, check the OpenAI connection and set **both** the URL (`http://litellm:4000/v1`) and the Open WebUI app key. This keeps existing accounts and chats.
3. Run `make webui-models` on pollux once the first account exists and both model servers answer. This applies the [chat settings](../guides/chat.md#applying-settings) if the first `make gateway` ran too early.
4. Start a chat with **Second opinion** (`gpt-oss-120b`). For an independent check, [send a request with an app key](../guides/clients.md#check-the-gateway). Try `minimax-m2.5` to test the route to castor. Its first load can take minutes.

## Model downloads

The presets in `models/pull.sh` cover part of the active model list in `llm/config/`. They also download some files for earlier configurations.

| Command or files | What they provide in Phase 2 |
| --- | --- |
| `./models/pull.sh castor` | MiniMax M2.5 Q3_K_M, plus Qwen3-Coder-Next and alternative Qwen4 files |
| `./models/pull.sh halogen` on castor | Both Flash-Next contexts (`qwen3.8-flash-next` and `qwen3.8-flash-next-1m`) and stock Qwen4 |
| `./models/pull.sh pollux` | gpt-oss, uncensored Flash-Next, the embedder, reranker, chat helper, speech recognition, stock Qwen4, [ACE Music](../guides/music.md) and five [image models](../guides/images.md#model-loading-and-downloads) |
| `$MODELS_DIR/local/` | [Swift-Qwen4](../knowledge/swift.md#build), [Pi variants](../knowledge/pi.md) and [other custom checkpoints](../knowledge/uncensored.md) built separately or copied from the [NAS](../operations/storage.md) |
| Separate downloads on castor | [Mistral 5 Nano](../knowledge/nemochonk.md#setup) and its [Unbound variant](../knowledge/nemochonk.md#unbound), which have no preset. Use the [Models page](../guides/models.md). |
| Separate downloads on pollux | [Rapid, additional image weights, poses and references](../guides/images.md#model-loading-and-downloads) and [video models](../guides/video.md) |

For Everyday, both boxes expect `local/halogen-qwen4-35b-a3b-swift` under `MODELS_DIR`. The stock Halogen download goes to a different folder. If you only have the stock weights, keep using Second opinion or follow the [stock Qwen4 instructions](../knowledge/swift.md#going-back).

LiteLLM routes `qwen4-35b-a3b`, `qwen4-35b-code` and `qwen4-35b` to the less busy of two copies, preferring castor on a tie. Install the matching files on **both** boxes before relying on a shared ID. Everyday (code) uses Everyday’s folder plus [one drafter file](../knowledge/block-drafter.md#setup). The corresponding `-pollux` IDs always select pollux. See [Choosing a model](../guides/choosing.md) for the menu and [Sharing memory](../architecture/memory.md) for which models can stay loaded together.

Next, [connect an app](../guides/clients.md), set up [monitoring](../operations/monitoring.md) or try [cluster mode](cluster.md).
