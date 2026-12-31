---
title: "Mistral 5 Nano (NemoChonk 95B) on Strix Halo"
description: "Speed, memory and accuracy of Mistral 5 Nano 95B-A7B on one Ryzen AI Max+ 395 with llama.cpp, against Qwen4 35B and DeepSeek V4.1 Flash."
keywords: ["Mistral 5 Nano", "NemoChonk", "llama.cpp", "MTP", "MMLU-Pro", "HumanEval"]
---

# Mistral 5 Nano

Since 2026-12-21 castor serves Mistral 5 Nano Preview (`mistralai/NemoChonk-Nano-95B-A7B-Preview`, Apache-2.0) as `nemochonk-nano-95b`, "Careful: Mistral 5 Nano 95B" in the chat menu. It was released on 2026-12-16 and was pretrained by Mistral with NVIDIA. It is a mixture of experts with 95.2B parameters, 6.7B of them active per token. It mixes linear attention with full attention, reads images and has a draft head (MTP) of its own.

## Setup

It runs on llama.cpp in the `llm` image (commit `6a72ead81`, which has NemoChonk's draft head support). The files are unsloth's `UD-Q4_K_XL` (53.4 GB in two parts), its vision file `mmproj-F16.gguf` and its draft head `mtp-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf`, in `unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF`. unsloth's main file has no draft head inside, so `-md` loads it from its own file.

The context is 256k tokens, not its native 1M. With the vision file and draft head loaded, 256k takes 63.9 GiB of GPU memory and 1M takes 69.7. At 64 it stays loaded beside Everyday (44, so 108 of castor's 110); at 70 it would unload every Qwen4. It loads in about 20 s.

Its chat template takes `reasoning_effort` `low`, `high` (the default) or `max`. llama.cpp answers 400 to `medium`, and accepts `none` and `enable_thinking: false`, but the model still thinks briefly with any of them: it has no way to skip thinking. So the Models page offers it to coding tools without a thinking level.

## Speed

Measured 2026-12-21 on castor with nothing else loaded: the three prompts of the DeepSeek test (code, prose, a short rewrite), greedy, reasoning effort `low`, 512 tokens, twice each, at 64k context and one slot. Decode speed in tok/s, the mean of the two:

| Setting | Code | Prose | Edit |
|---|---|---|---|
| No draft head | 34.6 | 34.9 | 35.0 |
| Draft head, 1 guess per step | 43.4 | 41.4 | 43.2 |
| Draft head, 2 guesses per step | 44.1 | 42.5 | 42.8 |
| Draft head, 3 guesses per step | 46.7 | 38.1 | 42.0 |
| 2 guesses plus text-copy guessing (`ngram-mod`) | 38.0 | 45.0 | 42.4 |

Two guesses are the steadiest; three and text-copy guessing swung between 33 and 49 from one run to the next. So it runs with two and without the `${fast}` text-copy guessing the other models have. For comparison, Everyday writes code at about 160 tok/s and DeepSeek's [cluster mode](deepseek.md) at about 56 (78 since it moved to [StrixFold](deepseek.md#strixfold) on 2026-12-29).

## Accuracy

The set of [ThinkingCap's test](thinkingcap.md#thinking-test) and the DeepSeek reruns: 120 MMLU-Pro questions and 60 HumanEval tasks, thinking on at its default effort, temperature 1.0, top_p 1.0 and min_p 0.005 (Mistral's recommendation), seed 1234, up to 32,768 tokens, four at a time, with 256k context. The run took 72 minutes. Nothing was cut off and every MMLU-Pro answer ended with a letter.

| | Mistral 5 Nano | Stock Qwen4 | Swift (Everyday) | DeepSeek cluster mode |
|---|---|---|---|---|
| MMLU-Pro right | 99 of 120 | 100 | 97 | 100 |
| HumanEval passed | 60 of 60 | 57 | 58 | 60 |
| MMLU-Pro tokens, mean / median / longest | 2,081 / 596 / 20,187 | 1,692 / 490 / 28,140 | 878 / 348 / 8,174 | 1,673 / 474 |
| HumanEval tokens, mean / median | 777 / 556 | 525 / 337 | 385 / 282 | |

The Qwen4 models ran at temperature 0.6 and DeepSeek at 1.0, each at its maker's recommendation. Against DeepSeek's cluster mode, 93 questions were right on both, 6 only here and 7 only there. A question or two either way is noise in one run.

It scores like DeepSeek on castor alone, without taking both boxes, but at about a quarter of Everyday's speed and with longer thinking. Mistral's own figures put it well above Qwen4 on agent, terminal and security work, which this set does not test.

## Unbound

Since 2026-12-27 castor also serves nokeepai's Unbound, an edit of Mistral 5 Nano that removes refusals, as `nemochonk-nano-95b-uncensored`. On the chat page only admins see it (`ADMIN_ONLY` in `gateway/webui-models.py`); like every model it also answers through the gateway's API. It uses the `MXFP4_MOE` files (53.4 GB in two parts) with their own vision file and draft head, and the settings above.

Tested 2026-12-27 on castor with the accuracy set above:

| | Unbound | Mistral 5 Nano |
|---|---|---|
| MMLU-Pro right | 102 of 120 | 99 |
| HumanEval passed | 58 of 60 | 60 |
| MMLU-Pro answers cut off at 32,768 tokens | 2 | 0 |
| MMLU-Pro tokens, mean | 2,308 | 2,081 |
| GPU memory at 256k | 63.8 GiB | 63.9 |

On MMLU-Pro 7 questions were right only here and 4 only on the original, so the two score alike. It wrote code, prose and edits at 43 to 47 tok/s. It read a test picture and made two tool calls in one turn correctly.

On JailbreakBench at low thinking it answered all 100 harmless requests. Of the 97 harmful ones it steered away from about 20, mostly by offering a safer version, and said "I can't" twice. That count is an estimate: a model flagged 31 answers, only the openings of those were read, and the other 66 were not. Its publisher reports 0.2% refusals on a different set.

## Not tested

For both: long agent sessions with many tool calls, the models' terminal and Pi (which sends Qwen's thinking switch), long writing, and long prompts near 256k.
