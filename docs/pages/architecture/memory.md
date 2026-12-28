---
title: "LLM memory on a 128 GB Ryzen AI Max+ 395 mini PC"
description: "Check Qwen4, gpt-oss-120b and image model memory budgets on the MS-S1 MAX. See which models can stay loaded together and how to measure peak use."
keywords: ["Strix Halo", "128 GB unified memory", "llama-swap", "Qwen4 35B", "gpt-oss-120b"]
---

# Which models fit in 128 GB of unified memory? {#sharing-memory}

On each [MINISFORUM MS-S1 MAX](../start/hardware.md), the Ryzen AI Max+ 395 CPU and Radeon 8060S GPU share 128 GB. In [Phase 2](../start/two-nodes.md), llama-swap adds up the `capacities.mem` values in each box’s config. Models can stay loaded together when the total fits the pool. The pool leaves room for the OS, services and file cache.

| Box | Pool | Example that fits | Example that needs a swap |
| --- | ---: | --- | --- |
| [Castor](#castor) | 110 GiB | Two Qwen4s (88 GiB) | Three Qwen4s (132 GiB) |
| [Pollux](#pollux) | 90 GiB | Everyday and MiniMax H3 (90 GiB) | Everyday and MiniMax H3 NSFW (99 GiB) |

For example, gpt-oss-120b in MXFP4 uses a 67 GiB budget on pollux. Z-Image Turbo adds 14 GiB, so both can stay loaded at 81 GiB. Adding Everyday (44 GiB) to gpt-oss-120b would require 111 GiB. See [how these models perform](../knowledge/index.md) and [which model to choose](../guides/choosing.md).

Chat models expire after an idle hour in Phase 2. Image and video models expire after 15 idle minutes. Phase 1 loads one model at a time with a 30-minute timeout.

## Castor

On castor the pool is 110 GiB; castor has 122 GiB free with nothing loaded, and the rest caches Halogen's lookup tables and runs the box. Each model was measured alone after a request:

| Model on castor | Reserves | Measured |
| --- | ---: | --- |
| `qwen4-35b-a3b`, `qwen4-35b`, `qwen4-35b-cyber`, `qwen4-35b-pi`, `qwen4-35b-pi-uncensored` | 44 GiB each | 2026-12-15 |
| `qwen4-35b-thinkingcap` | 44 GiB | 2026-12-16 |
| `qwen4-35b-code` | 43 GiB | 2026-12-24 |
| `nemochonk-nano-95b` (256k context, vision file and draft head) | 64 GiB | 2026-12-21 |
| `nemochonk-nano-95b-uncensored` | 64 GiB | 2026-12-27 |
| `qwen3.8-flash-next` | 91 GiB | 2026-12-11 |
| `qwen3.8-flash-next-1m` | 101 GiB | 2026-12-11 |
| `minimax-m2.5` | 108 GiB | 2026-12-11 |

All seven Qwen4s on castor keep their context at 8 bits (`HALOGEN_KV8`, the `kv8` variants in `llm/halogen/ctl.py`). That took each from 54 to 44 (24.9 GPU and 18.4 of weight files, measured on Halogen 0.23.4). So any two Qwen4s stay loaded together (88) but not three (132). Either Mistral 5 Nano stays loaded beside one Qwen4 (108) but not two. Flash-Next and MiniMax take the box to themselves. At full precision two Qwen4s (108) left castor too little memory for their lookup tables, and on 2026-12-14 the kernel stalled compacting memory until Halogen stopped answering (see [Design decisions](../knowledge/decisions.md#two-qwen4s-on-castor-with-an-8-bit-context)).

Switching the second Qwen4 takes 14-18 s with its files in the file cache (about 1 s to stop the old engine, the rest the new one starting) and about 24 s without them. Halogen reserves a model's whole context pool when it loads, in contiguous 2 MiB blocks, and its chats share it: a 1M pool serves one 1M-token prompt or eight shorter chats, but it doesn't grow or shrink while the model runs.

## Eviction and concurrency

A model that doesn't fit unloads the idle models that cost least to lose (`evict_cost`: the first-choice `qwen4-35b-a3b` 3, the other Qwen4s 1, the big ones 0), and a request waits rather than unload a model that is still answering. Two models answering at the same moment share the memory bandwidth: two Qwen4s wrote about 100 tok/s each with one chat on each (alone about 160), and about 340 tok/s in all with four chats on each (one alone: about 285).

## Measuring memory

A Halogen model's size is its GPU memory plus its weight files: Halogen locks the weights in RAM through the file cache, where `free` counts them as available although they can't be reclaimed, so measure with `mem_info_gtt_used` plus the files, not with `free`. llama-swap trusts the declared sizes and measures nothing: when a model's engine, checkpoint or context changes, or a model is added, measure it again and change its size in the same commit.

1. Start with an idle box. On pollux leave only the embedder, reranker and chat helper loaded. Record `/sys/class/drm/card*/device/mem_info_gtt_used` in bytes.
2. Load the model alone and give it work. Measure the increase over the baseline. For images and video, capture the peak during the largest job the chat page supports. Loading the server alone misses the weights and working buffers.
3. For Halogen, add the locked weight files. Exclude the `*-ngram.hgn` lookup table. Convert the total to GiB and round up for `capacities.mem`.
4. [Verify the model’s capabilities](../reference/settings.md#model-capabilities) before unloading it.

A missing size counts as zero. Only pollux’s three background models omit it. The [fetcher](../guides/models.md#serve-a-gguf) reserves the whole pool for a new GGUF until measured. For simultaneous Halogen models, `halogen-ctl` assigns each a separate inner port (API port plus 10000).

## Pollux

On pollux the pool is 90 GiB: with the always-on embedder, reranker and `qwen3.5-4b` loaded (8.6 GiB, and 2.6 more since the helper guesses with its MTP layer; counted outside the pool with `ttl: 0` so they stay loaded after first use) and the chat page's services running, it has about 100 GiB available, and the pool leaves about 10 of them for those services to grow (Jupyter and the models' terminal may each take 16).

Measured on 2026-12-11 unless dated otherwise: `qwen4-35b-a3b-pollux` 44 (with its context at 8 bits since 2026-12-25, measured that day; 54 before), `qwen4-35b-code-pollux` 43 (measured 2026-12-25), `qwen4-35b-pollux`, `qwen4-35b-pi-pollux` and `qwen4-35b-pi-uncensored-pollux` 54 each (the last two measured 2026-12-13), `gpt-oss-120b` 67, `qwen3.8-flash-next-uncensored` 73, and the image and video models at their peak while working, since `sd-server` and ComfyUI load their weights at the first job and need more while making one: `z-image-turbo` 14, `chroma-uncanny` 22, `ideogram-4.6` 22 (a 1536x1024 picture on ComfyUI; measured 2026-12-14), `qwen-image-2.1` 34 (on ComfyUI with its bf16 uncensored encoder, combining two pictures; measured 2026-12-12), `qwen-image-2.1-nsfw` 46 ([four-picture edit](../knowledge/image-tests.md#reference-inputs), measured 2026-12-27), `qwen-image-edit` 34, `qwen-rapid-sfw` and `qwen-rapid-nsfw` 34 each, `minimax-h3` 46 (a 10 s video), `minimax-h3-nsfw` 55 ([30 s at 480x480](../knowledge/video-tests.md#longer-h3-clips), measured 2026-12-17), `ltx-2.5` 44 (a 10 s video; measured 2026-12-14), `ace-music` 28 (a 4-minute song's 15 steps, on ComfyUI; [measured 2026-12-16](../knowledge/ace-music.md#memory)).

[Wan 2.2 measurements](../knowledge/video-tests.md#wan-22-on-pollux) on 2026-12-22 set the reservations at 31 GiB for `wan-2.2`, 45 for `wan-2.2-v2v`, and 41 each for `wan-2.2-t2v` and `wan-2.2-i2v`. The 5B model and `wan-2.2-animate` (36 GiB) each fit alongside any Qwen4, and all of them alongside Everyday. On 2026-12-23, measurements at 480x480 for five seconds gave reservations of 37 GiB for `wan-2.2-animate-2` and 40 GiB for `wan-2.2-i2v-remix-3`.

## Which models fit together

On pollux, Everyday (44) fits beside any one image, music or video model except `minimax-h3-nsfw` and [Singularity](../knowledge/video-tests.md#singularity) (55 each). MiniMax H3 Flash makes 90 GiB and LTX-2.5 88, both [tested while chatting](../knowledge/decisions.md#everyday-beside-a-video-on-pollux). It also fits with Z-Image and UnCanny or Ideogram, or both of the last two (88). Everyday (code) (43) fits with the same models, and beside Everyday (87). The other Qwen4s (54) fit beside any one image model except full Qwen-Image 2.1, or Z-Image and either UnCanny or Ideogram (90). With gpt-oss, choose one of those three smaller image models.

The router prefers the idle combination with the lowest total `evict_cost`, breaking ties by unloading fewer models. Images and the secondary Qwen4 variants cost 1, gpt-oss and Flash-Next cost 2, and Everyday costs 3. Video costs 5 because a job can look idle between checks by `gateway/videos.py`. **Wait for a video to finish before unloading its model or starting a job that needs its memory.**

See [live memory readings](../operations/status.md) and the [engine benchmarks](../knowledge/engines.md).
