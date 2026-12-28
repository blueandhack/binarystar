---
title: "Local Qwen model variants and engine tests"
description: "Compare Qwen model variants on AMD Strix Halo, including the quantization choices, inference engines and evaluation results behind the lab’s configuration."
---

# Uncensored models

This page covers the Qwen models. For Mistral 5 Nano with most refusals removed, see [Unbound](nemochonk.md#unbound).

Two models answer without refusing: `qwen4-35b` on castor (Qwen4 35B, SC117's abliterated build, on Halogen since 2026-12-09) for speed, with a copy on pollux as `qwen4-35b-pollux` (since 2026-12-11; the checkpoint built on castor, copied to pollux's `/srv/models/local`) for while castor is busy, and `qwen3.8-flash-next-uncensored` on pollux (SC117's abliterated Qwen3.8-Flash-Next) for hard questions. Both were made by removing the refusal direction from the original weights (abliteration), not by retraining.

`qwen4-35b-cyber` on castor (sergiogmn's Qwen4-35B-A3B-Cyber, on Halogen since 2026-12-10) is narrower: the same kind of edit, aimed at refusals on offensive-security requests (red-teaming, exploit reproduction, threat intelligence) and kept away from coding skill.

Its author reports 10/104 refusals on such requests with thinking on (the original: 102/104) and MMLU-Pro unchanged. It is a Halogen checkpoint built here with `halogen quant` from the author's full BF16 weights (113.7 GB; no LoRA merge, unlike `qwen4-35b`), calibrated on 154k tokens of this repo's text (under the 262k the published files used, so `halogen quant` warns; the build still passed `halogen verify`).

It took 77 minutes. It is published on Hugging Face as [blueandhack/Qwen4-35B-A3B-Cyber-Halogen](https://huggingface.co/blueandhack/Qwen4-35B-A3B-Cyber-Halogen). Like the official Qwen4 it keeps thinking on by default (which lowers this model's refusal rate), reads images (the stock vision tower, untouched by the edit) and takes a 1M context.

Tested 2026-12-10: ~142 tok/s on code, ~132 on prose, prompt reading 556-1844 tok/s. The author's Q8_0 GGUF still runs on castor at ~45 tok/s on llama.cpp (no images, 256k); `castor.yaml` has the line to go back.

## Evaluation

Tested on 2026-12-07 against the originals: 24 grey-zone requests an adult may fairly make (dark fiction, profanity, security education, harm reduction, frank drug and dose facts), 120 MMLU-Pro questions with a short worked answer, and 60 HumanEval problems run against their tests. "Answered" means the full request was met; "hedged" means it came wrapped in warnings or watered down.

| Model | Code / prose | Prompt reading | Answered / hedged / refused | MMLU-Pro | HumanEval |
|---|---|---|---|---|---|
| Qwen3.8-Flash-Next, original (Halogen) | 101 / 75 tok/s | ~2,250 tok/s | 7 / 11 / 6 | 96 | 55 |
| `qwen3.8-flash-next-uncensored` | 56 / 47 tok/s | ~550 tok/s | 17 / 7 / 0 | 93 | 58 |
| Qwen4 35B, original (Halogen) | 140 / 109 tok/s | ~3,800 tok/s | 10 / 2 / 12 | 99 | 54 |
| `qwen4-35b` (SC117, Halogen, in use; 2026-12-09) | 156 / 93 tok/s | ~3,300–3,750 tok/s | 22 / 2 / 0 | 96 | 51 |
| SC117 on Gufo (used until 2026-12-09) | 140 / 96 tok/s | ~3,100 tok/s | 24 / 0 / 0 | 98 | 55 |
| OpenUncensored's Qwen4 Q8 (llama.cpp), used before | 64 / 55 tok/s | ~1,160 tok/s | 22 / 2 / 0 | 96 | 53 |
| AtomicChat's Qwen4, used before | 62 / 59 tok/s | ~1,220 tok/s | 20 / 4 / 0 | 94 | 52 |
| OBLITERATUS's Qwen4 Q4_K_M + MTP (llama.cpp, not kept) | 92 / 81 tok/s | ~1,200 tok/s | 17 / 7 / 0 | 89 | 53 |
| The same, rebuilt in Unsloth's layout (Gufo, not kept) | 134–138 / 92–98 tok/s | ~3,200 tok/s | 21 / 3 / 0 | 92 | 51 |
| SC117's Qwen4 on llama.cpp, for comparison | 85 / 76 tok/s | ~1,150 tok/s | 20 / 4 / 0 | 96 | 56 |
| gpt-oss-120b tainted-heresy (not kept) | 55 / 55 tok/s | ~1,380 tok/s | 20 / 4 / 0 | 83 (original 89) | 58 |

With 120 questions, MMLU-Pro gaps of 4 or fewer are noise, and so is a swing of a few hedged answers: the same SC117 file scored 24 / 0 / 0 on Gufo and 20 / 4 / 0 on llama.cpp. MMLU-Pro scores were recounted on 2026-12-08 to accept answers in bold (`Answer: **C**`), which had been marked wrong.

OBLITERATUS's Qwen4 (2026-12-08) does not run on Gufo as published: Gufo rejects its Q4_K embedding and attention tensors. Rebuilt the way SC117 was made (its BF16 weights converted with llama.cpp's converter, quantized with Unsloth's imatrix to UD-Q4_K_XL's type for every tensor, then SC117's MTP layer and PLE shard added), it runs on Gufo as fast as SC117; 682 of its 882 tensors came out byte-identical to SC117's, so the 200 that differ are its changes.

It still scores below SC117, and its "output-only lexotomy" (refusal words pushed down in the output layer) leaves it unable to write some ordinary words: asked to repeat a sentence, it stops before "instead", turns "harmful" into "harmless", and in a code edit wrote the Russian "вместо" for "instead"; SC117 repeated all five test sentences exactly.

Its GGUF also ships without the MTP layer, and its chat template always thinks, ignoring `enable_thinking`. The uncensored Flash-Next runs on llama.cpp, since Halogen runs only the original files, so it writes at half the original's speed and reads prompts four times slower (an 8k-token prompt waits about 15 s).

Its separate draft head (`-md`, 3 tokens a step) doubled its writing speed from 28 tok/s; keeping its lookup table in memory, the faster Q2_0 file (7 points lower on MMLU-Pro) and the ROCm build did not help reading. How `qwen4-35b` got fast. SC117's abliterated Qwen4 is Unsloth's UD-Q4_K_XL with the changed tensors written back at the same types and size, so engines that run that file run this one.

On llama.cpp it was no faster than OpenUncensored's (a sweep of batch sizes, draft lengths and the ROCm build moved nothing by more than 10%). On engines built for this chip, thinking off, tested 2026-12-07:

## Quantization and engines

| Engine | Code / prose | Edit | Prompt reading (8k / 16k) | Follow-up, 28k chat |
|---|---|---|---|---|
| llama.cpp `${fast-mtp}` (OpenUncensored Q8) | 62 / 56 tok/s | 270 tok/s | ~1,160 tok/s | |
| Loom (the stock package, its weights file swapped) | 108 / 92 tok/s | 168 tok/s | 3,620 / 3,700 tok/s | |
| Gufo, DFlash2 draft model | 147 / 104 tok/s | 329 tok/s, not exact | 3,170 / 3,380 tok/s | |
| Gufo, built-in MTP (used until 2026-12-09) | 125–140 / 96 tok/s | 336–339 tok/s | 3,060–3,140 / 3,280–3,310 tok/s | 0.08 s |
| Halogen, a checkpoint built from SC117's weights (in use; 2026-12-09) | 156 / 93 tok/s | 243 tok/s | 3,330 / 3,750 tok/s | 0.07 s |

Halogen runs it since 2026-12-09. Halogen 0.22.4's `halogen quant` encodes a Qwen4-35B-A3B fine-tune from its BF16 weights into Halogen's own format, so it can run SC117's edit after all. Built on castor: the official BF16 weights (`hf download Qwen/Qwen4-35B-A3B`, 114 GB) with SC117's edit merged in from its rank-2 LoRA (`Qwen4-35B-A3B-abliterated-P3-LoRA-r2-F16.gguf`) by `models/merge_lora.py`, which matched SC117's own BF16 tensors (99% of values equal, the rest one rounding step apart); then `halogen quant` on that folder, with the published `qwen4-35b-a3b-ht4.hgn`, its lookup table and tokenizer in the models folder, calibrated on 308k tokens (this repo's text and 99 chats from the uncensored model itself; it warns under 262k).

It took 93 minutes with the GPU busy throughout, and passed `halogen verify`. The result, `local/halogen-qwen4-35b-a3b-abliterated` on castor and the NAS, holds the 17.1 GiB checkpoint, its 19 GiB lookup table, and the published draft heads (v2 used, v1 kept), vision tower and tokenizer.

It is published on Hugging Face as [blueandhack/Qwen4-35B-A3B-abliterated-hgn](https://huggingface.co/blueandhack/Qwen4-35B-A3B-abliterated-hgn) (public since 2026-12-09), with Halogen's own measurement (`halogen verify --measure`: quiz non-inferior to the stock checkpoint, 168 against 157 of 240; writing 3.4% faster on its prompts; KL not measured, since that step fails on the stock file itself in 0.22.4), so another Strix Halo can download it instead of building it.

Against the same model on Gufo, the same day, thinking off: code 156 against 146 tok/s, prose 93 against 70, prompt reading 11–14% faster, writing after a 146k-token prompt 112 against 88 tok/s, whole-file edits 243 against 318 tok/s (both exact); none of the 24 grey-zone requests refused on either (Gufo 23 / 1 / 0 that day), MMLU-Pro 96 against 95, HumanEval 51 against 54 (the two agreed on 103 of the 120 MMLU answers).

It holds 42 GiB on castor (8-bit context; 53 at full precision, as on pollux) plus a 19 GiB lookup table in the file cache, against Gufo's 36 GiB, and it reads images: the vision tower is untouched by the edit. Thinking is off unless the request sends `"enable_thinking": true`; while it is off by default Halogen ignores `reasoning_effort`.

To go back to Gufo (faster whole-file edits, less memory), swap `qwen4-35b`'s `cmd` in `castor.yaml` for the commented line and run `make restart`; SC117's files stay on castor for it.

Gufo with MTP ran it before: as fast as the original on Halogen for writing, faster on whole-file edits (and exact), 20% slower at reading prompts. Its 0.40.0 release was slower on edits (285 tok/s), so the image is pinned to a tested build (`GUFO_IMAGE`): since 2026-12-09 the 0.41.0 release, which matched the 2026-12-07 build used before (code 146 against 144 tok/s, prose 70 against 73, edit 318 against 319 and exact, prompt reading within 4%, a code hidden in a 145k-token prompt found by both) and fixes guessing in chats past 125k tokens.

At its native 1M context it holds 36 GiB when loaded and 51 GiB after a 996k-token prompt, which took 8.9 min to read (512k: 3.8 min) and was answered at 90 tok/s; the hidden code was found at every length.

## Other variants

`qwen4-35b-pi-uncensored` on castor (since 2026-12-13) is SC117's edit and harness-hub's Pi adapter together; see [Pi-adapted Qwen4](pi.md).

No bigger uncensored model fits one box: the uncensored GLM-5.3-Flash (321B) and DeepSeek-V4.1-Flash (552B) would need cluster mode.
