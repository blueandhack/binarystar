---
title: "Halogen block drafter vs. draft head for Qwen4 35B"
description: "Compare Halogen's block drafter with its draft head on Qwen4 35B and Strix Halo: faster code and file edits, slower Chinese, and how much one load differs from the next."
---

# Block drafter

Since 2026-12-24 castor also serves Everyday's Qwen4 ([Swift](swift.md)) with Halogen's block drafter, as `qwen4-35b-code`, "Everyday (code): Qwen4 35B" in the chat menu. It writes code and edits files faster, and Chinese slower. Everyday keeps the draft head.

Both guess upcoming tokens, which the model then checks, so they change the speed and not the answer. The draft head (`qwen4-35b-a3b-drafter-v2.hgn`) guesses one token after another; the block drafter (`qwen4-35b-a3b-dflash2-ht5-mixed.hgn`, 305 MB) guesses a block at once.

## Speed

Tested on 2026-12-24 on castor alone, Halogen 0.24.2, the Swift checkpoint with its context at 8 bits and 1M tokens. Up to 1,000 tokens a reply, at temperature 0, or 1.0 with a fixed seed for thinking. Each setup was loaded twice, in the order block, head, head, block, after a discarded warm-up load.

| | Draft head | Block drafter | Change |
|---|---|---|---|
| Whole-file edit (2 prompts) | 263 tok/s | 316 tok/s | +20% |
| Code (2) | 147 tok/s | 172 tok/s | +17% |
| Thinking on (4) | 134 tok/s | 146 tok/s | +9% |
| English prose (2) | 101 tok/s | 103 tok/s | +2% |
| Chinese (2) | 94 tok/s | 80 tok/s | −16% |
| Four chats at once, in all | 231 tok/s | 232 tok/s | the same |

Each prompt got the same reply from both, and every edit came back exact.

The draft head's speed differs from one load to the next, by up to about 25% on the same prompt (144 or 167 tok/s on one); the block drafter's barely does. An earlier run the same day, with three code prompts, had code only 2% faster and edits 34%. At the draft head's best, code gains a few percent. So compare several loads, never one.

## On pollux

Since 2026-12-25 pollux has a copy, `qwen4-35b-code-pollux`, and requests for `qwen4-35b-code` go to it while castor's is busy. Measured there that day, two loads of each, thinking off: whole-file edits 251 to 327 tok/s (every one exact), code 161 to 166, English prose 107 to 102, Chinese 91 to 80. So on pollux the gain is nearly all in edits.

It stays loaded beside pollux's Everyday (87 of 90 GiB). With four chats on each and a 104k-token document read by both at once, nothing failed and memory pressure stayed at about 0. Each chat wrote about 30-37 tok/s.

## Accuracy

Tested on pollux on 2026-12-25 with the questions, settings and seeds of [Everyday's 8-bit test](decisions.md#everyday-beside-a-video-on-pollux): 120 MMLU-Pro questions and 60 HumanEval tasks, thinking on, three rounds. Nothing was cut off. The Everyday columns are from that test.

| Right | Everyday (code) | Everyday, 8-bit context | Everyday, full precision |
|---|---|---|---|
| Round 1, of 180 | 155 | 153 | 160 |
| Round 2 | 158 | 159 | 158 |
| Round 3 | 160 | 160 | 153 |
| MMLU-Pro, all rounds, of 360 | 299 | 298 | 296 |
| HumanEval, all rounds, of 180 | 174 | 174 | 175 |
| All, of 540 | 473 | 472 | 471 |
| Four codes hidden in an 888,212-token document | 4 of 4 | 4 of 4 | 4 of 4 |

So the block drafter shows no loss, though a very small one can't be ruled out.

## Setup

It is the `kv8-block` variant of Swift's folder in `llm/halogen/ctl.py` (`HALOGEN_DRAFTER=block`), so it needs no second copy of the weights. Each box needs the drafter, which comes from Peonist's stock package:

```sh
cd "$MODELS_DIR/local/halogen-qwen4-35b-a3b-swift"
curl -fLO https://huggingface.co/peonist-ai/halogen-qwen4-35b-a3b-ht4/resolve/main/qwen4-35b-a3b-dflash2-ht5-mixed.hgn
```

The file doesn't change Everyday: on a 4-bit checkpoint Halogen uses the draft head unless told otherwise.
