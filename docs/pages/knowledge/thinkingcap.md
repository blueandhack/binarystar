---
title: "ThinkingCap vs. stock Qwen4 35B on Strix Halo"
description: "Compare reasoning length and answer accuracy for ThinkingCap and stock Qwen4. Review the Halogen build and the limits of the test."
---

# ThinkingCap-Qwen4

Since 2026-12-16 castor also serves BottleCap AI's ThinkingCap-Qwen4 (`bottlecapai/ThinkingCap-Qwen4-35B-A3B`, Apache-2.0) as `qwen4-35b-thinkingcap`, "Shorter thinking: Qwen4 35B ThinkingCap" in the chat menu. It is the official Qwen4 fine-tuned to stop thinking sooner when more thinking would not help. It is on trial beside Everyday ([Swift-Qwen4](swift.md)), which stays the default.

## Build

Built on castor with `halogen quant` from the author's BF16 weights (revision `e13234b`, 106 GiB), as [Swift](swift.md#build) was: the calibration text was this repo's text plus 40 chats in Qwen4's chat template with a thinking block (923 KB in all). The encode took 96 minutes. `halogen verify`'s static checks passed (container, family, binding: 1,005 tensors in the base's shapes; 17.13 GiB, 1,687 tensors). Its `--measure` step was skipped: it needs the GPU to itself for about 2.2 hours.

It is published on Hugging Face as [blueandhack/halogen-thinkingcap-qwen4-35b-a3b](https://huggingface.co/blueandhack/halogen-thinkingcap-qwen4-35b-a3b) (public since 2026-12-16), with the draft heads, vision tower and tokenizer, and a card with the tests below, so another Strix Halo can download it instead of building it.

Its folder, `local/halogen-qwen4-35b-a3b-thinkingcap`, holds the checkpoint and its 19 GiB lookup table (copies of `halogen quant`'s root-owned output), the card, and hard links to Swift's draft heads, vision tower and tokenizer. It holds 44 GiB like the other Qwen4s on castor: 24.9 GiB GPU memory with its context at 8 bits (`kv8`), plus 18.4 GB of weights in the file cache (measured alone, Halogen 0.23.5).

## Thinking test

Tested on 2026-12-16 against Everyday (Swift) and Peonist's stock Qwen4 checkpoint, thinking on: 120 MMLU-Pro questions and 60 HumanEval tasks, picked at random with seed 1234, at temperature 0.6, top_p 0.95, top_k 20, seed 1234, up to 32,768 tokens, four at a time. All three ran on Halogen 0.23.5 on castor with the same settings: Swift through llama-swap, the other two in test containers. The items are not the same as in [Swift's test](swift.md#thinking-test), so its numbers there don't compare with these. Nothing was cut off.

| | Stock Qwen4 | Swift (Everyday) | ThinkingCap |
|---|---|---|---|
| MMLU-Pro right | 100 of 120 | 97 of 120 | 97 of 120 |
| MMLU-Pro tokens, mean / median / longest | 1,692 / 490 / 28,140 | 878 / 348 / 8,174 | 738 / 392 / 4,631 |
| The 13 questions where Swift thought over 2,000 tokens | | 57,487 tokens, 8 right | 24,033 tokens, 8 right |
| The 17 where stock thought over 2,000 tokens: mean tokens, right | 8,708, 12 | 3,057, 11 | 2,016, 10 |
| HumanEval passed | 57 of 60 | 58 of 60 | 58 of 60 |
| HumanEval tokens, mean / median | 525 / 337 | 385 / 282 | 332 / 254 |
| All 180 items: tokens, time for the run | 234,460, 1,076 s | 128,416, 602 s | 108,445, 488 s |

Each got two questions right that the other missed. ThinkingCap used 16% fewer tokens on MMLU-Pro and 14% fewer on HumanEval, but its median is a little higher: on easy questions it thinks as much as Swift. The saving is on the long ones, 58% on the 13 where Swift thought longest. At Everyday's ~165 tok/s that is about 27 s of thinking against 11 s per hard question. This is one run at temperature 0.6, so a question or two either way is noise.

Against the stock model, ThinkingCap wrote 54% fewer tokens, 77% fewer on stock's 17 longest thinks (five of stock's answers ran past 9,000 tokens). Stock got 3 MMLU-Pro questions right that ThinkingCap missed and none the other way: too few to tell from chance, but the same direction as BottleCap AI's own figures (76.7% against 77.9% averaged over seven benchmarks). Swift's 97 is the same cost.

## Checks

Each model on castor, the same requests:

| Check | Stock | Swift | ThinkingCap |
|---|---|---|---|
| A tool call, thinking on and off | correct call and arguments | the same | the same |
| A picture (a red circle and a blue square) | described right | described right | described right |
| Three prompts in Chinese (an explanation, a poem, code) | answered in Chinese; 273, 1,512, 894 tokens | answered in Chinese; 259, 1,483, 657 tokens | answered in Chinese; 281, 1,099, 722 tokens |
| Thinking off | no thinking, 6 tokens | no thinking, 7 tokens | no thinking, 7 tokens |
| A sentence hidden in 127k tokens of this repo | found, 31 s | found, 38 s | found, 31 s |
| Speed, thinking off: code / prose / whole-file edit (best of 3) | 175 / 103 / 278 tok/s | 190 / 103 / 274 tok/s | 177 / 103 / 276 tok/s |

ThinkingCap runs at the stock model's speed; Swift was 7% faster than both on code.

## Not tested

Long agent sessions with many tool calls (the models' terminal, Pi), long writing and many-turn chats. These are what the trial is for.
