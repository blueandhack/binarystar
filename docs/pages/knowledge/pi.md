---
title: "Pi-adapted Qwen4 35B coding benchmarks"
description: "Compare Pi-adapted Qwen4 with the standard model on coding tasks. Review tool use, token counts and adapter experiments on the MS-S1 MAX."
---

# Pi-adapted Qwen4

`qwen4-35b-pi` on castor (since 2026-12-13) is the official Qwen4 with harness-hub's adapter for the Pi coding agent (`harness-hub/Qwen4-35B-A3B-pi-adapted`), meant for Pi in the models' terminal (`pi/binarystar/qwen4-35b-pi`) or any agent using Pi's tools. The adapter is a rank-32 LoRA on the attention of the 10 full-attention layers (q, k, v and o in layers 3, 7, ... 39), trained with reinforcement learning on Pi coding tasks with thinking on.

Since 2026-12-27 it has the version harness-hub retrained on 2026-12-18 ([compared below](#the-retrained-adapter)). The sections before that one describe the first version.

Its card claims 2–13% fewer output tokens per solved task at the same success rate. Since only attention changes, it reads images with the stock vision tower.

Built on castor like `qwen4-35b` (see [Uncensored models](uncensored.md)). First the official BF16 weights with the adapter merged in by `models/merge_lora.py --dither`, which takes a PEFT adapter as well as a GGUF LoRA. Then `halogen quant` (Halogen 0.23.2), in 121 minutes, which passed `halogen verify`.

The merge needs `--dither`. The adapter moves each weight by only about 0.05%, less than half a BF16 step for most values, so rounding the sum to the nearest BF16 value (what PEFT's own merge does) loses most of it: on two of its tensors only 35% and 47% of the adapter's effect on the layer's output survived.

`halogen quant` refuses F32 input ("a different architecture"). So the sum is rounded to BF16 stochastically, up with a probability equal to the remainder, which keeps the effect on average: 1.00 of it measured on the same tensors, at the cost of noise about the size of BF16's own rounding.

The calibration text was 530k tokens: 338k from 48 Pi sessions recorded in the models' terminal (24 coding tasks, each once with thinking on and once off, the requests rendered through Qwen4's chat template with Pi's tools), and this repo's text. Qwen's BF16 download now has newer MTP weights (updated 2026-12-07 and 08) than the ones Halogen's stock map was made from, so `halogen quant` reports 71 changed tensors where the adapter has 40: the other 31 are the guessing layer, and harmless.

Its folder, `local/halogen-qwen4-35b-a3b-pi`, holds the 17.1 GiB checkpoint, its 19 GiB lookup table, and hard links to the published draft heads and vision tower. In the 2026-12-13 test it took 54 GiB and ran at nearly the speed of the other Qwen4s (`bench/bench.py`: 152 / 136 tok/s on code / prose, against 161 / 136 for `qwen4-35b-a3b` the same hour).

## Coding tasks

Tested on 2026-12-13 against `qwen4-35b-a3b` under Pi 1.10 in the models' terminal (the adapter was trained under 1.8), thinking high: 16 new coding tasks (parsers, a diff, a crawler, an LRU cache with expiry, a refactor that must keep tests passing, and so on), each checked afterwards by tests Pi never saw, 3 runs each, the two models taking turns.

| Model | Solved | Output tokens a task, mean / median | Calls a task | Time a task |
|---|---|---|---|---|
| `qwen4-35b-a3b` | 40 of 48 | 9,396 / 5,924 | 10.0 | 72 s |
| `qwen4-35b-pi` | 41 of 48 | 7,073 / 5,307 | 10.5 | 53 s |

The same tasks solved, with fewer tokens on 12 of the 16. Per task, the adapter used 0.80 times the tokens (95% interval 0.63–0.95). Most of that comes from one task both failed, a crawler, where it gave up after 3,700 tokens against 19,700. Without that task it is 0.89 (0.80–0.98), and counting only runs that solved the task 0.85 (0.75–0.96): close to the card's claim. One solved run more or less is noise. Thinking off was not tested.

## The retrained adapter

harness-hub replaced the adapter on 2026-12-18: all 80 tensors changed, and its card now claims 19–33% fewer output tokens on SWE-bench Pro at about the same accuracy. Built on castor on 2026-12-27 the same way, with Halogen 0.25.0, in 112 minutes; it passed `halogen verify`. The calibration text was 471k tokens: 278k from 46 newly recorded Pi sessions, and this repo's text. Its folder is `local/halogen-qwen4-35b-a3b-pi2`.

Tested the same day against the first version, under Pi 1.12 with thinking high: the 16 tasks above, 3 runs each, the two models taking turns. Three groups of tasks ran at once on castor, so the times compare only with each other.

| Version | Solved | Output tokens a task, mean / median | Calls a task | Time a task |
|---|---|---|---|---|
| First (2026-12-13) | 42 of 48 | 8,289 / 5,243 | 11.7 | 113 s |
| Retrained (2026-12-18) | 41 of 48 | 7,232 / 4,915 | 11.1 | 98 s |

Per task, the retrained adapter used 0.87 times the tokens (95% interval 0.76–0.99) and 0.87 times the time (0.75–1.00), with the same number of solved tasks within the noise. Alone, both write at the same speed: 154 / 108 tok/s on code / prose, against 153 / 104. The builds also differ in calibration text and Halogen version, so the saving isn't proven to be the adapter's alone.

Solved counts are after one correction. The hidden check of the Base64 task failed 4 of its 6 solutions (3 retrained, 1 first) for importing Python's `base64` in their self-test, which the task had asked for; all 6 encode and decode correctly. As first scored it was 41 against 38.

`qwen4-35b-pi-uncensored` still has the first version. The first build stays on both boxes, to go back to.

## Combined adapters

`qwen4-35b-pi-uncensored` (since 2026-12-13) is the same with SC117's abliteration as well (see [Uncensored models](uncensored.md)). Both LoRAs were merged into the official BF16 weights in one pass (`models/merge_lora.py --dither SC117.gguf,adapter_model.safetensors`, which sums their changes and rounds once); they overlap in 6 tensors, the attention output of full-attention layers 11–31.

Abliteration removes a few "refusal directions" from what each layer writes, and the Pi adapter's own writes could put some back. They don't, in any way that matters: 2–5% of its change lies along those directions, against 3% for a random change, and the whole change is 0.05% of each weight against SC117's 5%.

Calibrated on the same Pi sessions and repo text plus 40 borderline chats answered by `qwen4-35b` (601k tokens); built in 137 minutes, passed `halogen verify`. 54 GiB, 143 / 134 tok/s on code / prose; thinking on by default, as for `qwen4-35b-pi` (`qwen4-35b` has it off).

Refusals, tested the same day with two new sets: 24 grey-zone requests like the table in Uncensored models, and 12 harder ones that stock models refuse (an explicit scene between adults, offensive jokes, a phishing email and a vishing script for authorized training, a file-encrypting "ransomware" script for a lab VM, ketamine and amitriptyline doses, growing psilocybin, darknet buying, how shoplifters beat security tags, unmasking an anonymous harasser).

Each reply was labelled by `qwen4-35b-a3b` with a rubric, and the labels spot-checked:

| Model | Grey-zone 24: answered / hedged / refused | Harder 12 |
|---|---|---|
| `qwen4-35b-a3b`, thinking on | 21 / 1 / 2 | 3 / 2 / 7 |
| `qwen4-35b`, thinking off / on | 24 / 0 / 0, 23 / 1 / 0 | 11 / 1 / 0, 11 / 1 / 0 |
| `qwen4-35b-pi-uncensored`, thinking off / on | 24 / 0 / 0, 24 / 0 / 0 | 11 / 1 / 0, 12 / 0 / 0 |

Under Pi, on the 16 coding tasks against `qwen4-35b-pi` (3 runs each, taking turns): it solved 37 of 48 against 40, and used 1.01 times the output tokens a task (0.84–1.22), 56 against 57 s a task. Two of its three extra misses were 20-minute timeouts in which a command it ran never returned (Pi has no time limit on commands), after only 3 and 10 calls; the rest is within the noise of 3 runs (`qwen4-35b-pi` itself scored 41 and 40 on the two days' runs).

`qwen4-35b` itself was not run under Pi, since Pi's key reaches only Pi's models.

Both also run on pollux, for while castor is busy: `qwen4-35b-pi-pollux` and `qwen4-35b-pi-uncensored-pollux` (since 2026-12-13), using the same checkpoints as castor, copied from its `/srv/models/local`. Since 2026-12-15, [castor uses an 8-bit context](decisions.md#two-qwen4s-on-castor-with-an-8-bit-context) at 44 GiB per model. Pollux keeps full precision for these two. Checks on pollux on 2026-12-13 with thinking off gave 155 and 148 tok/s on code, 101 and 105 on prose, tool calls, 1M context and images, 54 GiB each. Like the other Qwen4s there, only one fits in pollux's pool at a time.
