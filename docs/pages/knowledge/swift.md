---
title: "Swift-Qwen4 35B tests on Ryzen AI Max+ 395"
description: "Compare Swift-Qwen4 35B with stock Qwen4 on 120 MMLU-Pro questions and 60 HumanEval tasks. See how token counts and accuracy changed on Strix Halo."
keywords: ["Swift-Qwen4 35B", "Halogen", "MMLU-Pro", "HumanEval"]
---

# Swift-Qwen4 35B vs. stock Qwen4 {#swift-qwen4}

Since 2026-12-14 the default Qwen4 on both boxes (`qwen4-35b-a3b` on castor, `qwen4-35b-a3b-pollux` on pollux) runs UkiSai's Swift-Qwen4 (`ukisai/Swift-Qwen4-35B-A3B`, Apache-2.0) in place of the stock checkpoint. It is the official Qwen4 fine-tuned to think less before it answers; its card claims 25–50% fewer thinking tokens at the same accuracy. The model names stay the same, so the chat page, the hub and the models' terminal need no change.

## Build

Built on castor with `halogen quant`, like `qwen4-35b-cyber` (see [Uncensored models](uncensored.md)), from the author's BF16 weights (106 GiB). The calibration text was this repo's text, as for Cyber, plus 40 chats in Qwen4's chat template with a thinking block, so the precision choices see the kind of text the model now writes. Only 161 of its 1,466 tensors differ from the official Qwen4. The encode took 97 minutes, and `halogen verify` passed (17.13 GiB, 1,687 tensors).

`halogen quant`'s last step, a test answer from the new file, failed: the live chat models held most of castor's GPU memory, and the driver refused to register the weights. The file itself was sound; it served normally on an idle box. Build on an idle box, or ignore that step's failure once `verify` has passed.

Its folder, `local/halogen-qwen4-35b-a3b-swift`, holds the checkpoint and its 19 GiB lookup table (copies: `halogen quant` writes them as root, and a hard link to a root-owned file is refused), and the published draft heads, vision tower and tokenizer. The draft head v2 fits it as it fits the stock checkpoint.

## Thinking test

Tested on 2026-12-14 against the stock `qwen4-35b-a3b`, thinking on: 120 MMLU-Pro questions and 60 HumanEval tasks at temperature 0.6, top_p 0.95, top_k 20, seed 1234, up to 32,768 tokens. Nothing was cut off.

| | Stock Qwen4 | Swift |
|---|---|---|
| MMLU-Pro right | 100 of 120 | 99 of 120 |
| MMLU-Pro tokens, mean / median | 1,315 / 568 | 1,034 / 465 |
| The 9 questions where the stock model thought over 2,000 tokens | 9,314 tokens, 3 right | 5,137 tokens, 4 right |
| HumanEval passed | 54 of 60 | 55 of 60 |
| HumanEval tokens, mean / median | 800 / 296 | 516 / 320 |

Swift used 21% fewer tokens on MMLU-Pro and 36% fewer on HumanEval. It answered one fewer question correctly and passed one more coding task. The saving is largest where the stock model thinks longest, which is where a chat waits longest.

## Checks

After a reboot of castor, each model alone in the same container, Swift and then the stock model:

| Check | Swift | Stock |
|---|---|---|
| A tool call, thinking on and off | correct call and arguments | the same |
| A picture ("a red fox standing in the snow") | read | read |
| Three prompts in Chinese (an explanation, a poem, code) | answered in Chinese; 302, 298, 825 tokens | 217, 290, 991 |
| Thinking off | no thinking, 12 tokens | no thinking, 9 tokens |
| A sentence hidden in the middle of 119k tokens of this repo | found, 32 s | found, 32 s |
| Speed, thinking off: code / prose / whole-file edit (`bench`-style, 3 runs) | 170 / 98 / 286 tok/s | 160 / 101 / 286 tok/s |

The speed is the same: the same architecture, size and draft head.

## Going back

The [two-node presets](../start/two-nodes.md#model-downloads) fetch the stock files under `peonist-ai/halogen-qwen4-35b-a3b-ht4`. To use them for Everyday, replace the active `cmd` in each box’s entry with the stock line shown in its comment. Keep the trailing `kv8`: the declared 44 GiB depends on it.

Check [capabilities](../reference/settings.md#model-capabilities) and [memory](../architecture/memory.md#measuring-memory) on each box. Keep the two copies in sync because the gateway can send requests to either one. Copy committed changes while idle after comparing the destination with the previous version.
