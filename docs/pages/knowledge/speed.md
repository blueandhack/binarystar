---
title: "Benchmark local LLMs on AMD Ryzen AI Max+ 395"
description: "Measure prompt processing and generation speed on Strix Halo. Compare gpt-oss-120b, MiniMax M2.5 and Qwen results with llama.cpp settings for each test."
keywords: ["AMD Ryzen AI Max+ 395", "llama.cpp", "gpt-oss-120b", "Qwen3-Coder-Next", "speculative decoding"]
---

# How to benchmark local LLMs on AMD Ryzen AI Max+ 395 {#speed}

These benchmarks measure local LLM inference on the [MINISFORUM MS-S1 MAX](../start/hardware.md) with AMD Ryzen AI Max+ 395. For a comparison using the same Qwen4 prompts, see [llama.cpp, Halogen, Loom and Gufo](engines.md).

## Run a benchmark

```sh
make bench MODEL=qwen4-35b-a3b                        # on the box serving it
python3 bench/bench.py --base http://castor:8080/v1 --model minimax-m2.5 --runs 5
```

Use the prompts in `bench/prompts/` or pass `--prompts <directory>` to test your own `.txt` files. The script sends a separate warm-up request that includes any model load. It then runs each prompt three times by default, appends each run to `bench/results/<date>.jsonl` and reports the median for each prompt.

Use port `8080` to preserve engine timings. When the engine omits generation speed, the script divides completion tokens by total elapsed time, including prompt processing, and labels the result estimated. `make bench` also writes medians to `ops/textfile/bench.prom` for [Grafana](../operations/monitoring.md).

## Bandwidth and speculative decoding

Generating a token typically reads the model’s active weights once. Memory bandwidth limits how fast that can happen. The llama.cpp tests below compare larger prompt batches and several ways to guess upcoming tokens. Check the active `cmd` in `llm/config/` to see which settings a model uses today. For the current Qwen4 setup, see [Halogen on castor](engines.md#halogen-on-castor).

- `-ub 2048 -b 2048`: reads prompts in bigger batches. Prompts read 25–60% faster; writing speed doesn't change.
- `--spec-type ngram-mod` (tuned, see [Edits](edits.md)): guesses the next tokens by finding the same text earlier in the conversation, and the model checks a batch of guesses in one pass. When a model repeats text back (an agent rewriting a file it was shown), nearly every guess is right. Elsewhere it rarely guesses, so it costs almost nothing.
- `draft-mtp` (`--spec-type ngram-mod,draft-mtp --spec-draft-n-max 2`): some models ship an extra layer trained to guess the next tokens (multi-token prediction, GGUF key `nextn_predict_layers`). It guesses on every step, so new text gets faster too. It costs about 12% of prompt-reading speed. Unsloth publishes Qwen3.6 with that layer kept in a separate repo (`unsloth/Qwen3.6-35B-A3B-MTP-GGUF`); their usual GGUFs drop it.
- `draft-dflash2` (`--spec-type ngram-mod,draft-dflash2 -md <draft> --spec-draft-n-max 7`): a separate small draft model trained for one model (DFlash2, block diffusion), which guesses 7 tokens at once from the model's own internal state. Only Qwen3.6 used it (`aminya/Qwen3.6-35B-A3B-DFlash2-GGUF`, Q8_0, 0.6 GB), in place of its MTP layer, while pollux ran it (until 2026-12-11).

## Baseline results

Measured on 2026-12-05 (400 tokens out, temperature 0; "edit" = return 9,000 characters of `fetcher.py` with one function renamed):

| Model | Prompt reading | Writing, new text | Writing, edit |
|---|---|---|---|
| Qwen3.6 35B-A3B | 1436 → 1794 tok/s | 61 → 62 tok/s | 61 → 299 tok/s |
| Qwen3-Coder-Next 80B-A3B | 921 → 1361 tok/s | 49 → 51 tok/s | 49 → 233 tok/s |
| gpt-oss-120b | 926 → 1160 tok/s | 54 tok/s | 54 tok/s |
| MiniMax M2.5 (castor) | 335 → 536 tok/s | 33–35 tok/s | 33–35 tok/s |

gpt-oss and MiniMax think before answering, so their output rarely repeats the prompt word for word and the guesses don't land. Both are already near the bandwidth limit.

MiniMax M2.7, the successor of M2.5 with the same design and size, was tried on castor on 2026-12-11 (unsloth's UD-Q3_K_XL, 95 GiB, 64k context with the same 8-bit cache) and not kept. With the method of the Engines tables and the quality test of Uncensored models (reasoning effort medium, 4,000 tokens per MMLU-Pro answer, 6,000 per HumanEval task), M2.5 → M2.7: code 32 → 25 tok/s, prose 33 → 36, whole-file edits 88 → 60 (both exact), prompt reading 502 → 470 tok/s, follow-up in a 24k-token chat 0.79 → 0.78 s, MMLU-Pro 74 → 66 of 120, HumanEval 54 → 47 of 60.

M2.7 thinks longer (2,100 tokens per MMLU-Pro answer against 1,800) and ran out of room on 45 answers against M2.5's 21; its one gain is twice the context in the same memory.

DeepSeek V4.1 Flash was tried on castor on 2026-12-14 in the only build that fits one box: ISTA-DASLab's GSQ-RCO Coder, which removes half of the experts (192 of 384 per layer, kept for code, tools, long context and images) and stores the rest in 67 GiB, plus a 103 GiB Engram table read from disk one row per token. It ran on the installed llama.cpp in a side container at 128k context and was not kept. It needs `--load-mode mmap --lazy-mode on`: without them llama.cpp copies the Engram table into memory and is killed for running out of it. Loaded, it holds 74 GiB of GPU memory, 84 with unsloth's DSpark draft. With thinking off (greedy, median of 3), code / prose / whole-file edit: 22.5 / 22.5 / 22.1 tok/s plain, 19 / 24 / 55 with `${fast}`, 29 / 21 / 55 with `${fast}` and the DSpark draft (`draft-dspark`). Edits re-wrapped one docstring line, so none were exact. Prompt reading: 378 tok/s at 8.7k tokens, 220 tok/s at 32.6k (2.5 minutes). Images work. Halogen Qwen4 on the same box: 163 / 105 / 282 tok/s, ~4,000 reading.

Ornith 1.5 122B (unsloth's UD-Q4_K_XL, 74 GiB, a Qwen3.5-family model) was tried against `gpt-oss-120b` on pollux on 2026-12-14 and not kept. In a side container on the installed llama.cpp at 128k context it holds 80 GiB (gpt-oss 67). With its own MTP layer (`${fast-mtp}`), thinking off: code 37 tok/s, prose 28, whole-file edits 84 (exact); with `${fast}` only, 24 / 25 / 86. Prompt reading 721 tok/s, follow-up in a 24k-token chat 0.51 s. gpt-oss-120b, same method: 52 / 56 / 250 (exact), reading 1,320, follow-up 0.34 s. Quality, with the test of Uncensored models (gpt-oss at reasoning effort medium, Ornith with thinking on; 4,000 tokens per MMLU-Pro answer, 6,000 per HumanEval task): MMLU-Pro gpt-oss 90 of 120, Ornith 89 (18 answers ran out of room, 89 of the 102 it finished); HumanEval gpt-oss 57 of 60, Ornith 56. Ornith thinks about twice as long (1,430 tokens per MMLU-Pro answer against 700).

## Qwen3-Coder-Next

Qwen3-Coder-Next has no MTP layer: Qwen's general Qwen3-Next has one, but Qwen published Coder-Next without it. Separate draft models made for it were tried on castor on 2026-12-11, each beside `${fast}`, with the method of the Engines tables (code 2,500 / 700 tokens, prose, edit; median of 3).

Their guesses were accepted only about 20% of the time for DFlash (z-lab's draft, in AtomicChat's and Anbeeld's GGUF conversions, which the latter made for a llama.cpp fork) and 40% for EAGLE-3 (jdluzen's GGUF, whose card says mainline llama.cpp did not run it yet), so none was kept:

| Setup | Code, 2,500 / 700 tokens | Prose | Edit (exact) | Memory |
|---|---|---|---|---|
| `${fast}` (kept) | 47 / 67 tok/s | **62** | 185 | **54 GiB** |
| + DFlash, 7 tokens a step | **62** / 55 | 35 | 187 | 63 |
| + DFlash, 15 tokens a step | 41 / 37 | 22 | 179 | 63 |
| + EAGLE-3, 4 tokens a step | 40 / **103** | 36 | 177 | 59 |

Scored the same day as `qwen4-35b-a3b` (thinking off; Uncensored models has the method), Coder-Next → Qwen4: HumanEval 56 → 54 of 60, MMLU-Pro direct 64 → 60, worked 84 → 99 of 120. On the same bench Qwen4 on Halogen is faster at everything: code 159 tok/s, prose 103, whole-file edits 274, prompt reading ~4,050, follow-up 0.07 s, in the same memory. So Coder-Next was retired that day; its files stay on the NAS (`castor.yaml` says how to bring it back).

## Multi-token prediction

With the model's own guessing layer, measured on 2026-12-06 (400 tokens out, thinking off; "edit" = return 12,000 characters of `fetcher.py` with one function renamed; prompt = an 8,700-token read):

| Model | Setup | Code | Prose | Edit | Prompt reading |
|---|---|---|---|---|---|
| Qwen3.6 35B-A3B UD-Q4_K_XL (pollux) | `${fast}` | 61 tok/s | 61 tok/s | 423 tok/s | 2052 tok/s |
| | `${fast-mtp}` (MTP file) | **92 tok/s** | **87 tok/s** | **447 tok/s** | 1800 tok/s |
| Qwen4 35B-A3B Q8_0 (castor) | nothing | 47 tok/s | 47 tok/s | 45 tok/s | 1406 tok/s |
| | `${fast}` | 43 tok/s | 47 tok/s | 365 tok/s | 1407 tok/s |
| | MTP only, 2 guesses | 68 tok/s | 58 tok/s | 67 tok/s | 1238 tok/s |
| | `${fast-mtp}` | **64 tok/s** | **57 tok/s** | **386 tok/s** | 1242 tok/s |

Guessing 2 tokens a step beat 1 and 3 on both models (Qwen4 with 3: 60 and 51 tok/s). The two kinds of guessing combine well: ngram takes over when the model copies text, MTP the rest of the time. On Qwen4 the combination costs a few tokens a second on new code against MTP alone, and gains 6x on edits. Served through llama-swap, Qwen4 (262k context) wrote 61 tok/s and Qwen3.6 (64k context) 97 tok/s on a short coding request.

## DFlash2 compared with MTP

A DFlash2 draft model against MTP on Qwen3.6, measured on 2026-12-09 on pollux (median of 3 runs, temperature 0, 700 tokens out, 2,500 with thinking; "edit" = return `host/status.py` with one function renamed; prompt = an 8k-token read; follow-up = the next turn of a 28k-token chat):

| Setup | Code, thinking on | Prose, thinking on | Code, thinking off | Prose, thinking off | Edit | Prompt reading | Follow-up |
|---|---|---|---|---|---|---|---|
| `${fast-mtp}` | 90 tok/s | 103 tok/s | 106 tok/s | **100 tok/s** | **255 tok/s** | ~1,820 tok/s | 0.21 s |
| DFlash2 Q8_0 alone | **122 tok/s** | 106 tok/s | **151 tok/s** | 63 tok/s | 109 tok/s | ~1,880 tok/s | 0.24 s |
| DFlash2 BF16 alone | | | 131 tok/s | 55 tok/s | 95 tok/s | | |
| `${fast-dflash}` (ngram + DFlash2 Q8_0, used until 2026-12-11) | 110 tok/s | **119 tok/s** | 129 tok/s | 84 tok/s | **255 tok/s** | | |

Every edit came back exact. DFlash2 guesses new code well but prose poorly with thinking off, and alone it halves edit speed; ngram restores the edits. Thinking is on by default, so `${fast-dflash}` is 15-20% faster in chat at the cost of prose with thinking off.

It holds the same memory as `${fast-mtp}` (about 32 GB at 262k context), since DFlash2 leaves the file's MTP layer unused. DFlash2 drafts for the other models don't help here: Qwen4's (on Gufo) was faster on new text but not exact on edits (see [Uncensored models](uncensored.md)), and Flash-Next's does not run on llama.cpp yet.
