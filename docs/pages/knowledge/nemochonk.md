---
title: "Mistral 5 Nano (NemoChonk 95B) on Strix Halo"
description: "Speed, memory and accuracy of Mistral 5 Nano 95B-A7B on one Ryzen AI Max+ 395 with Halogen and llama.cpp, against Qwen4 35B and DeepSeek V4.1 Flash."
keywords: ["Mistral 5 Nano", "NemoChonk", "Halogen", "llama.cpp", "MTP", "MMLU-Pro", "HumanEval"]
---

# Mistral 5 Nano

Since 2026-12-21 castor serves Mistral 5 Nano Preview (`mistralai/NemoChonk-Nano-95B-A7B-Preview`, Apache-2.0) as `nemochonk-nano-95b`, "Careful: Mistral 5 Nano 95B" in the chat menu. It was released on 2026-12-16 and was pretrained by Mistral with NVIDIA. It is a mixture of experts with 95.2B parameters, 6.7B of them active per token. It mixes linear attention with full attention, reads images and has a draft head (MTP) of its own.

Since 2027-01-01 it runs on Halogen, about three times as fast at the same accuracy. The sections from [llama.cpp](#setup) on describe its first setup, which [Unbound](#unbound) still uses.

## Halogen

The engine is Halogen 0.27.1, the one that serves the Qwen4s. The model is a community package for it: Quat3rnion's `nemochonk` program from [peonist-ai/textiles](https://github.com/peonist-ai/textiles) and its prepared weights, `Quat3rnion/NemoChonk-Nano-95B-A7B-Preview-Halogen-Loom` (62 GB). The package brings its own tokenizer, chat template, vision part and drafting. To install it on castor, take the program at the tested commit and let its installer fetch the weights, which it pins to a commit too:

```sh
git clone --filter=blob:none --no-checkout https://github.com/peonist-ai/textiles.git && cd textiles
git sparse-checkout set tools programs/Quat3rnion/nemochonk && git checkout b5b3e921ef902dc6bccedf1705926a7fc1a9fd59
python3 tools/install.py Quat3rnion/nemochonk --variant stock --dest /srv/models/textiles
mv /srv/models/textiles/Quat3rnion/nemochonk /srv/models/Quat3rnion/NemoChonk-Nano-95B-A7B-Preview-Halogen-Loom
```

The installer clones the program again, from the newest commit unless `--repo "$PWD" --ref <branch>` names this copy. Don't use its `run.sh`: `llm/halogen/ctl.py` starts the model, with three settings the package leaves open:

- **Temperature 1.0 when a request names none.** The package's own default is greedy. Pi names none, and in the first try its `ini` task thought in circles to the 32,768-token limit and wrote no file.
- **Replies up to 65,536 tokens.** The installer's default stops a request without a limit at 8,192, which a long think can pass.
- **Docker's seccomp profile off,** as for Gufo and ComfyUI. With it, the driver refused the first request (`PERMISSION_DENIED`).

### Speed {#halogen-speed}

Measured 2026-12-31 on castor beside one loaded, idle Qwen4, both engines with the same prompts, greedy, thinking off (llama.cpp still thinks a little). Tok/s, lowest and highest of the runs:

| | Halogen | llama.cpp |
|---|---|---|
| Code | 134-140 | 42-45 |
| English prose | 109-117 | 42 |
| Chinese | 87 | 32 |
| Whole-file edit | 238-241 | 56 |
| Reading 6,500 tokens | 3,157-3,590 | 797 |
| Reading 69,000 tokens | 3,351-3,417 | 655 |
| Four chats at once, together | 242-248 | 91 |

### Accuracy {#halogen-accuracy}

The set and settings [below](#accuracy), without `min_p`, which the package ignores. Nothing was cut off.

| | Halogen, seed 1234 | Halogen, seed 2 | llama.cpp, seed 1234 |
|---|---|---|---|
| MMLU-Pro right, of 120 | 97 | 102 | 99 |
| HumanEval passed, of 60 | 58 | 59 | 60 |
| MMLU-Pro tokens, mean / median | 3,014 / 580 | 2,195 / 531 | 2,081 / 596 |
| Seconds per MMLU-Pro question, median | 11 | 11 | 34 |

The three HumanEval misses in 120 against none in 60 are too few to tell from chance.

**Pi:** the 16 hidden-check coding tasks, three runs each, thinking high, 40 minutes at most per run. It solved 46 of 48; llama.cpp solved 48 on 2026-12-21 and Everyday 42. Both misses were the same task, `md-table` (column widths with Japanese text), which Everyday missed twice as well. It wrote 12,009 tokens a run on average, against 10,127. The median run took 185 s against 241, with three runs at once here.

### Limits

- **Long prompts:** it found four of four codes hidden in prompts of 58k, 161k and 253k tokens, and in four of 81k read at once. A 253k-token prompt took 102 s.
- **Context:** the engine takes 1M tokens. The chat page and the coding tools are told 256k, as before, because the context takes memory as chats fill it: about 6 GiB for each 1M tokens, by the package's own figures.
- **Thinking:** `reasoning_effort` takes `none`, `low`, `medium` (the same as `high`), `high` (the default) and `max`. `none` and `enable_thinking: false` really turn it off, which llama.cpp could not.
- **No forced tool calls.** A request with `tool_choice` `required`, or naming a tool, gets a 400. The chat page's Image and Video buttons name one, so for this model `gateway/open-webui/references.py` offers only that tool and adds a note to call it. In a test of 12 messages with each button, including "hello", the model called it all 24 times.
- **Pictures:** JPEG, PNG, WebP and GIF up to 4,096 pixels a side. It refuses AVIF, CMYK JPEGs and anything wider with a 400. The chat page shrinks uploads to 2,048 pixels first.
- **Memory:** 56 GiB of GPU memory after loading, 64.4 after the long prompts above. It loads in about 30 s and stays loaded beside one Qwen4, with 37 GiB still available. A second Qwen4 unloads it.
- Several tool calls in one turn, JSON schemas and follow-ups from the cache work.

## llama.cpp {#setup}

It ran on llama.cpp in the `llm` image (commit `6a72ead81`, which has NemoChonk's draft head support). The files are unsloth's `UD-Q4_K_XL` (53.4 GB in two parts), its vision file `mmproj-F16.gguf` and its draft head `mtp-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf`, in `unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF`. unsloth's main file has no draft head inside, so `-md` loads it from its own file.

The context is 256k tokens, not its native 1M. With the vision file and draft head loaded, 256k takes 63.9 GiB of GPU memory and 1M takes 69.7. At 64 it stays loaded beside Everyday (44, so 108 of castor's 110); at 70 it would unload every Qwen4. It loads in about 20 s.

Its chat template takes `reasoning_effort` `low`, `high` (the default) or `max`. llama.cpp answers 400 to `medium`, and accepts `none` and `enable_thinking: false`, but the model still thinks briefly with any of them: it has no way to skip thinking. So the Models page offers it to coding tools without a thinking level.

## Speed on llama.cpp {#speed}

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

Since 2026-12-27 castor also serves nokeepai's Unbound, an edit of Mistral 5 Nano that removes refusals, as `nemochonk-nano-95b-uncensored`. On the chat page only admins see it (`ADMIN_ONLY` in `gateway/webui-models.py`); like every model it also answers through the gateway's API. It uses the `MXFP4_MOE` files (53.4 GB in two parts) with their own vision file and draft head on llama.cpp, with the settings above.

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

Long writing, for both. For Unbound also long agent sessions with many tool calls, the models' terminal and Pi, and long prompts near 256k.
