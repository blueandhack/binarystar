---
title: "Faster code edits with llama.cpp and Qwen"
description: "Compare n-gram speculation settings for Qwen3.6 and Qwen3-Coder-Next. See how targeted edits change the time to rewrite a Python file."
---

# Edits

Rewriting a whole file, Qwen3.6, a 12,000-character slice of `fetcher.py` (about 3,300 tokens back), three tasks: rename one function, rename a variable used 14 times, add a docstring to every function:

| Setup | Time for the three |
|---|---|
| no guessing | 176 s |
| `ngram-mod`, llama.cpp defaults (start after 24 matching tokens, guess 48–64) | 45 s |
| start after 12, guess 32–256 (now in `${fast}`) | 34 s |
| start after 8 | 50 s (too many wrong guesses) |
| guess at most 32 | 49 s |

Qwen3-Coder-Next: 54 s with the defaults, 47 s with the tuned settings. `ngram-simple` and `ngram-map-k` land between the two.

The bigger win is not rewriting the file at all. The same rename returned as two SEARCH/REPLACE blocks took 4.5 s (151 tokens out, applied exactly) against 58 s for an untuned whole-file rewrite. Use agents whose edit tool replaces exact strings (opencode, aider's `diff` format, Claude Code-style `Edit`), not ones that send whole files back. The guessing above then covers the cases where a model does copy text.

Prompt reading between agent turns is fine on this build: over a six-turn, 17,700-token conversation each turn re-read only the new 20–70 tokens, with or without the model's thinking sent back. Lowering the checkpoint spacing (`-cms`) changed nothing. Older llama.cpp builds re-read the whole prompt every turn on Qwen3.5/3.6 and Coder-Next.

A separate draft model (EAGLE3) made gpt-oss slower in others' reports on this chip, so it isn't set up. The ROCm build reads prompts faster than Vulkan but writes slower on these MoE models, so the boxes stay on Vulkan.

See [speed tests](speed.md) and [engines](engines.md).
