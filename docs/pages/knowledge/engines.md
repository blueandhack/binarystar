---
title: "Qwen4 35B benchmarks on Strix Halo with four engines"
description: "Compare llama.cpp, Halogen, Loom and Gufo on the Ryzen AI Max+ 395. See Qwen4 tokens per second for code, prose and edits, plus time to first word."
keywords: ["Qwen4 35B", "Strix Halo", "llama.cpp", "Halogen", "Loom", "Gufo"]
---

# Qwen4 35B inference benchmarks on AMD Strix Halo {#engines}

These tests compare llama.cpp, Halogen, Loom and Gufo on one [MINISFORUM MS-S1 MAX](../start/hardware.md) with an AMD Ryzen AI Max+ 395 processor and Radeon 8060S graphics. For Qwen4 35B, Halogen generated code and prose fastest in this test. llama.cpp took the lead when the model had to reproduce a file with one change.

The December 6, 2026 run on castor used 400 output tokens with thinking off. The edit test returned 12,000 characters of `fetcher.py` with one function renamed. The first word test used an 8,700-token prompt. The follow-up was the next turn of that chat.

- **Loom** (`hrx-loom` on PyPI, Apache-2.0): AMD's engine. It runs ready-made packages from huggingface.co/loom-fun (program, tokenizer and GGUF weights). It is in the model-server image beside llama.cpp, so a config entry can run `loom-serve` instead of `llama-server` (`${loom}`).
- **Gufo** (`ghcr.io/gufo-org/toolboxes/gufo-runtime`, MIT): runs ordinary GGUF files, so it can run fine-tuned or abliterated versions that Halogen and Loom have no files for. Its own image (Nix-built, ~8 GB), started like Halogen's. It got much faster after this table: its 2026-12-07 build runs Qwen4 at ~140 tok/s on code, 336 on the edit and ~3,100 tok/s prompt reading (see [Uncensored models](uncensored.md)).
- **Halogen** (`ghcr.io/peonist-ai/halogen-flash-server`, by Peonist; free licence that allows commercial use, not open source): its own image with its own ROCm, running its own `.hgn` files from huggingface.co/peonist-ai (`./models/pull.sh halogen`). Each file comes with a lookup table read from disk as needed and a small draft model. The boxes run it as `binarystar/halogen`: the release `HALOGEN_IMAGE` names, plus the security fixes Peonist's image lacks (Debian's updates, newer Pillow and certifi; `llm/halogen/engine/Dockerfile`), which `make up` builds. It also patches one wait in the entrypoint (`gtt-wait.py`): after the engine exits, the stock script waits up to 6 s for the whole box's GPU memory to fall under 1 GiB, which never happens while another model is loaded, so each unload took 7 s instead of 1 and warned of a driver leak that wasn't there (measured 2026-12-15). The patched script waits only for the memory this engine added. After changing either, check that the models still read images and keep their speed: `python3 bench/vision.py --model qwen4-35b-a3b` and `make bench MODEL=qwen4-35b-a3b`.

| Model and engine | Code | Prose | Edit | Prompt reading | First word | Follow-up, 28k chat |
|---|---|---|---|---|---|---|
| Qwen4 UD-Q4_K_XL, llama.cpp `${fast-mtp}` | 65 tok/s | 69 tok/s | **354 tok/s** | ~1,200 tok/s | 7.3 s | 0.2 s (8k chat) |
| Qwen4 UD-Q4_K_XL, Gufo (MTP) | 100 tok/s | 92 tok/s | 282 tok/s | ~3,150 tok/s | 2.9 s | 0.08 s (8k chat) |
| Qwen4 UD-Q4_K_XL, Loom (MTP) | 105–111 tok/s | 91–94 tok/s | 167 tok/s | **~3,850 tok/s** | **2.3 s** | **0.06 s** |
| Qwen4 ht4, Halogen | **137–140 tok/s** | **109 tok/s** | 231–241 tok/s | **~3,800–3,900 tok/s** | **2.1–2.3 s** | **0.07 s** |
| Qwen3.6, llama.cpp `${fast-mtp}` (UD-Q4_K_XL) | 91 tok/s | 87 tok/s | **413 tok/s** | ~1,800 tok/s | 4.9 s | **0.2 s** |
| Qwen3.6, Loom (Q4_K_M + DFlash draft model) | **114–122 tok/s** | **99–103 tok/s** | 116 tok/s | **~2,900 tok/s** | **3.0 s** | 11 s |

Every engine returned the edit exactly and made the tool call. Halogen's Qwen4 sometimes puts a sentence before the code, depending on the prompt; the code itself was exact in all 9 tries. With two requests at once, Halogen finished both in 4.3 s, Loom in 4.9 s, Gufo in 6.5 s and llama.cpp in 8.8 s.

The same test on the original Qwen3.8-Flash-Next used Halogen. The results were 101 tok/s on code, 75 on prose, 144 on the edit (exact), ~2,250 tok/s prompt reading, follow-ups in 0.12 s. That is about twice Qwen3-Coder-Next on llama.cpp.

## Halogen on castor

On 2026-12-14, [Swift-Qwen4](swift.md) replaced stock Qwen4 under the same Everyday ID, `qwen4-35b-a3b`. Earlier tests of that ID used the stock checkpoint. The separate `qwen4-35b` ID uses the [uncensored variant](uncensored.md).

Castor’s seven Qwen4 models run on Halogen with [8-bit context](decisions.md#two-qwen4s-on-castor-with-an-8-bit-context). Each has a 1,048,576-token pool shared across up to eight conversations and can read images. The router budgets 44 GiB per model (43 for Everyday (code)), with space outside the pool for the 19 GiB lookup tables.

Everyday thinks briefly before answering unless the request turns that off (`"reasoning_effort": "none"`, or `chat_template_kwargs: {enable_thinking: false}`). The thinking comes back in `reasoning_content`. The stock model’s Loom package is kept on the NAS, and `castor.yaml` has the lines to go back to Loom.

Since 2026-12-09 both Qwen4 models guess with Peonist's draft head v2 (`qwen4-35b-a3b-drafter-v2.hgn`, 510 MB, published 2026-12-08 for Halogen 0.22.4), which Halogen takes over v1 when both are beside the checkpoint; delete v2 from the folder to go back to v1. Tested that day with thinking off (tok/s; v1 / v2 / no draft head, so the checkpoint's own MTP head guesses):

| | Code | Prose | Whole-file edit | Prompt reading 8k / 17k | Writing after a 146k prompt |
|---|---|---|---|---|---|
| `qwen4-35b-a3b`, v1 | 155 | 97 | 243 | 3,990 / 3,780 | 115 |
| `qwen4-35b-a3b`, **v2** | **168** | 95 | 244 | 4,190 / 4,030 | 123 |
| `qwen4-35b-a3b`, own MTP head (Qwen's first) | 132 | 94 | 238 | 4,200 / 4,030 | 103 |
| `qwen4-35b`, v1 | 156 | 93 | 243 | 3,970 / 3,750 | 119 |
| `qwen4-35b`, **v2** | **163** | 92 | 244 | 4,200 / 4,020 | 130 |
| `qwen4-35b`, own MTP head (Qwen's update of 2026-12-07) | 160 | 98 | 245 | 4,190 / 4,030 | 117 |

Every edit came out exact, every answer was the same across three runs, and each found a code hidden in the 146k-token prompt. v2 costs about 0.5 GiB more. Qwen's MTP update (2026-12-07 and 12-08) matters on Halogen only without a draft head: Peonist's checkpoint carries the first MTP layer, `qwen4-35b`'s (built from the later weights) the updated one, 21% faster on code. SC117's GGUF, for Gufo, already has the updated layer (SC117's MTP patch reports it up to date).

Halogen 0.23.1 (since 2026-12-11) made whole-file edits faster with the same files: greedy, thinking off, `qwen4-35b-a3b` 160 tok/s on code (155 on 0.22.4), 104 on prose (103), 276 on the edit (249, still exact); sampled at the card's temperature 1.0, about 140 on code.

`qwen3.8-flash-next` 111 / 64 / 144 (131 on 0.22.4). Each Qwen4 needs 1.2 GiB more working memory (54 GiB, see [Sharing memory](../architecture/memory.md)); Flash-Next's size is unchanged. Reaching 200 tok/s on new text would take a better draft head or fewer bits a weight, not a setting: a sweep on 0.22.4 found Halogen's own choice of guessing depth (2, up to 7 when it pays) faster than any fixed `HALOGEN_MTP_DEPTH` from 2 to 7 (128-146 on code, prose down to 66); `HALOGEN_CONC_MODE=0` gave code +4% but prose -11% and edits -4%; one slot, a 256k context, `HALOGEN_WIDE_PASS=0` and `HALOGEN_DECODE_PREFETCH=0` changed nothing.

Halogen 0.23.2 (since 2026-12-12) serves several chats at once faster, with the same files and the same memory. On castor, `qwen4-35b-a3b` with the same test (0.23.1, 0.23.2, 0.23.2, 0.23.1 in turn): two chats at once 231 tok/s in all (221 on 0.23.1), four at once 292 (272), 76 each (71); alone 163 on code (160), 105 on prose (104), 282 on the edit (275, still exact); prompt reading about 3,940 tok/s on both. Flash-Next's files did not change.

Halogen 0.25.0 (since 2026-12-27, on both boxes) runs at the same speed as 0.24.2 and holds the same GPU memory, and tool calls work. The other engines moved the same day: the llama.cpp toolbox to its 2026-12-27 build and stable-diffusion.cpp to master-1352. On llama.cpp, `qwen3.8-flash-next-uncensored` writes short answers about 12% slower (85.5 to about 75 tok/s over 8 repeats) and code faster (43.4 to 47.3); both Mistral 5 Nanos stay within the noise. A five-second LTX-2.5 clip took 91 s against 99, and MiniMax H3 took the same time as before. The models on ComfyUI, Wan 2.2 and the peak memory of 10-second videos were not tested again.

Halogen 0.27.0, llama-swap 287 and the llama.cpp toolbox of 2026-12-30 replaced them on both boxes on 2026-12-30. Everyday (140 tokens/s on code, 24.9 GiB) and Flash-Next (92 tokens/s, 27.1 GiB) on Halogen run as before. On llama.cpp, gpt-oss-120b reads long prompts faster (4 runs in one load each: about 1,390 tokens/s, 1,100 before) and writes at the same speed; Mistral 5 Nano, the uncensored Flash-Next and Z-Image pictures (21 s) are unchanged. The other image and video models were not run again. Halogen 0.27.1 and the toolbox's second build of that day (llama.cpp 13842) followed the same evening, at the same speeds.

On 2026-12-31 the llama.cpp toolbox moved to that day's build (llama.cpp 13851), ComfyUI to 0.50.0 and Gufo, which no model uses, to 0.46.0. With the previous toolbox image and the new one in turn, two loads each, Mistral 5 Nano (reading 970 tokens/s, writing 41 to 48) and the uncensored Flash-Next (reading 562, writing 35 to 50) run at the same speed. On ComfyUI, new pictures from Qwen-Image 2.1 and Ideogram 4.6 are identical pixel for pixel; Qwen's edits look the same and take the same 23 s. A 30-second song takes 50 s as before, peaks at 26.4 GiB, and its words were transcribed right. A two-second Wan Animate clip took 146 s against 128, and Animate 2 223 s against 237 (one run each).

That evening the toolbox moved again, to the build of 2027-01-01 (llama.cpp 13878). With the two images in turn, two loads each, both models read and write at the same speed.

`qwen3.8-flash-next` on castor runs on Halogen. It holds 89 GiB plus a 48 GiB lookup table in the file cache, so nothing else loads beside it; the first request waits about 45 s for it to load. 256k context, its native length. `qwen3.8-flash-next-1m` is the same model stretched to 1M (see [Long prompts](engines.md#long-prompts)).

Inkling 2 Mini, Peonist's Halogen preview (`halogen-flash-server:0.20.7-inkling-preview` with `peonist-ai/halogen-inkling-2-mini`, 18 GB), was tried on castor on 2026-12-14 in a side container at 128k context and not kept. It always thinks first: `reasoning_effort` `none` still thinks about 200 tokens, and `enable_thinking` is ignored. With thinking, greedy, median of 3: code 83 tok/s, prose 53, whole-file edits 107 (exact), prompt reading 2,379 tok/s, a follow-up in a 25k-token chat 0.26 s; 20 GiB of GPU memory; images work. `HALOGEN_PLD=1` made it slower (code 74, edits 80). On Strata (2026-12-11) it ran 61 / 39 / 46; Halogen's Qwen4 with thinking runs 139 / 106, edits 274, reading ~4,050.

Halogen also runs small models on the chip's NPU beside a GPU model (`HALOGEN_NPU_MODELS`, Peonist's `halogen-npu-*` files: embedders, rerankers, guards, speech). They do not start on these boxes: `amd_iommu=off` (see [Hardware](../start/hardware.md)) leaves the NPU driver unable to bind a program (`SVA bind device failed, ret -19`), and the NPU engine exits. The NPU stays off. Moving the embedder and reranker there would free about 1-2 GiB of GPU memory but be slower: castor's GPU (llama.cpp, pollux's settings) embeds a 100-token text in 19 ms and eight in 77 ms, where Peonist reports 52 and 182 ms on the NPU; reranking 10 passages of 200 tokens takes 246 ms on the GPU.

## Halogen on pollux

Pollux serves Everyday as `qwen4-35b-a3b-pollux`, the uncensored variant as `qwen4-35b-pollux` and the [Pi variants](pi.md) as `qwen4-35b-pi-pollux` and `qwen4-35b-pi-uncensored-pollux`. It uses the same checkpoints as castor. Everyday and Everyday (code), `qwen4-35b-code-pollux`, keep their context at 8 bits, take [44 and 43 GiB](../architecture/memory.md#pollux) and fit together; the others keep full precision at 54, so each needs every other Qwen4 unloaded. The gateway [shares traffic](../guides/choosing.md#which-box-answers) for the first two IDs under their unsuffixed names.

On 2026-12-11, stock Qwen4 replaced Qwen3.6 on pollux. The following comparison used the [DFlash2 test method](speed.md#dflash2-compared-with-mtp). The uncensored Qwen4 copy also wrote 150 tok/s on code.

| | Code / prose, thinking on | Code / prose, thinking off | Whole-file edit | Prompt reading | Follow-up (25k chat) | MMLU-Pro worked / direct | HumanEval | Memory |
|---|---|---|---|---|---|---|---|---|
| Qwen3.6, llama.cpp | 115 / 92 tok/s | 121 / 63 tok/s | 253 tok/s, exact | ~1,850 tok/s | 0.26 s | 88 / **66** of 120 | **55** of 60 | **33 GiB** |
| Qwen4, Halogen | **139 / 106 tok/s** | **159 / 103 tok/s** | **274 tok/s**, exact | **~4,050 tok/s** | **0.07 s** | **99** / 60 of 120 | 54 of 60 | 54 GiB |

It also reads images and takes 1M tokens (Qwen3.6 here: text, 256k). It costs 21 GiB more, so a video model no longer stays loaded beside it ([Sharing memory](../architecture/memory.md)). `pollux.yaml` has the lines to go back (`./models/pull.sh fast` fetches the files).

Loom's Qwen3.6 package (an older format than Qwen4's) kept only the first ~4k tokens of a chat between turns, so each follow-up re-read the rest: 1.7 s at 8k tokens, 5.2 s at 17k, 11 s at 28k, against 0.2 s on llama.cpp; it is kept on the NAS only (`./models/pull.sh loom-qwen3.6`).

llama.cpp stays ahead on whole-file rewrites: its ngram guessing copies text. Gufo and Halogen come next; Loom has nothing like it.

## Long prompts

Measured on 2026-12-07 with a random code hidden at a random depth in one long document (this repo's text, repeated); every run found the code. "Read" is the wait for the first word, with nothing cached:

| Model | 8k | 128k | 256k | 512k | ~1M (996k) | Writing at ~1M |
|---|---|---|---|---|---|---|
| `qwen4-35b-a3b` (1M) | 2.3 s | 37 s | 82 s | 3.2 min | 6.8 min | 93 tok/s |
| `qwen3.8-flash-next-1m` | 3.9 s | 64 s | 2.3 min | 5 min | 10.5 min | 77 tok/s |

Raising Qwen4 from 256k to 1M cost nothing on short prompts (still ~140 tok/s on code, follow-ups in 0.07 s), only 10 GiB more memory, so the one entry has it all. Qwen3.8-Flash-Next is natively 256k; reaching 1M needs YaRN (`HALOGEN_ROPE_YARN=4`), which rescales every prompt and makes short ones slightly worse, so it is a separate entry for long jobs only.

In `ctl.py` such settings are a model's `variants`, chosen by the optional argument after the model folder in `halogen-run`. A whole long prompt is read once; the follow-up turns of that chat are fast again.

## Running behind llama-swap

Two quirks of Loom 0.3.0 behind llama-swap. It answers only to its own model id, so each entry sets `useModelName`. It drops a request that carries two `Accept-Encoding` headers, and llama-swap sends two when the client asks for nothing but `identity`, `br` or `*`. Python's `urllib` does that by default and gets a 502. Browsers, curl, the OpenAI SDKs and LiteLLM (so the gateway) are fine; `bench/bench.py` asks for `gzip, deflate`.

How Halogen and Gufo run behind llama-swap. Their images cannot be merged into the llm image, so each such model runs in a container of its own, started by `halogen-ctl` (`llm/halogen/ctl.py`), a small service beside llama-swap and the only container with Docker's socket. llama-swap's command for the model is `halogen-run <id> <port> <folder> [variant]`, which asks `halogen-ctl` over a socket file to start that folder, prints the container's log and stays running.

`halogen-ctl` accepts only the folders in its own list, a port and a model id, so a compromised llm container can start those containers and nothing else. When llama-swap unloads the model, `halogen-run` waits until the container has stopped (up to the entry's `unloadTimeout`), so the next model never loads beside it.

The container shares the llm container's network, so its API is reachable only through llama-swap. To serve another Halogen model, add its folder to `MODELS` in `ctl.py` and an entry like `qwen4-35b-a3b`'s to the config; for a Gufo model, add its folder with `"engine": "gufo"`, its first GGUF file and its `gufo serve llm` options, and an entry like `qwen4-35b`'s.

Both engines' `/metrics` use llama.cpp's names, so Grafana shows them like any other model. `halogen-ctl` also starts ComfyUI for pollux's `qwen-image-2.1` (`"engine": "comfyui"`, through `comfyui-run`; see [Images](../guides/images.md)).
