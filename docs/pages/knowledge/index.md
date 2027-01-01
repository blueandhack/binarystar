---
title: "AMD Strix Halo benchmarks for local LLMs and media"
description: "Compare Qwen4, gpt-oss-120b and DeepSeek V4.1 Flash tokens per second on Ryzen AI Max+ 395 mini PCs. See Radeon 8060S image, video and music timings."
keywords: ["AMD Ryzen AI Max+ 395", "Strix Halo", "Radeon 8060S", "LLM benchmarks", "tokens per second"]
---

# Strix Halo benchmarks on the MS-S1 MAX {#engineering-notes}

Each [MINISFORUM MS-S1 MAX](../start/hardware.md) has an AMD Ryzen AI Max+ 395 processor, Radeon 8060S graphics and 128 GB of unified memory. Qwen4 35B, Mistral 5 Nano 95B and gpt-oss-120b each run on a single mini PC. DeepSeek V4.1 Flash splits one model across two PCs, over USB4 cables or 10 GbE.

## How fast do local LLMs run?

These December 2026 tests measured output tokens per second with one request at a time. The prompts, weights and engines vary by test. Follow each link for the settings and full results.

| Model | Tokens/s | Task | Setup |
| --- | ---: | --- | --- |
| [Qwen4 35B](engines.md) | 137–140 | Generate code | One node, Halogen ht4 |
| [Qwen4 35B](engines.md) | 65 | Generate code | One node, llama.cpp UD-Q4_K_XL |
| [Swift-Qwen4 35B, block drafter](block-drafter.md#speed) | 172 | Generate code | One node, Halogen 0.24.2 (Everyday (code)) |
| [Mistral 5 Nano 95B](nemochonk.md#halogen-speed) | 134–140 | Generate code | One node, Halogen |
| [Mistral 5 Nano 95B](nemochonk.md#speed) | 44 | Generate code | One node, llama.cpp with its draft head |
| [gpt-oss-120b](speed.md#baseline-results) | 54 | Write new text | One node, llama.cpp |
| [DeepSeek V4.1 Flash](deepseek.md#strixfold) | 78 | Generate code | Two nodes, StrixFold over two USB4 cables (cluster mode) |
| [DeepSeek V4.1 Flash](deepseek.md#speed) | 53 | Generate code | Two nodes, hyukudan's Strix Halo engine over 10 GbE |
| [DeepSeek V4.1 Flash](deepseek.md#speed) | 15.6 | Generate code | Two nodes, llama.cpp RPC |

For a single PC, check [which models fit together in 128 GB](../architecture/memory.md). For two PCs, see [why the lab usually serves separate requests](decisions.md) and [when to split a model across both nodes](../start/cluster.md).

## Chat and coding

- [Run a benchmark](speed.md) with your own prompts or compare [inference engines](engines.md) on the same hardware.
- [Compare edit times](edits.md) when a model returns a whole file after a small change.
- Compare the Qwen4 variants for [Pi](pi.md), [Swift](swift.md) and [ThinkingCap](thinkingcap.md), or read the tests of [uncensored models](uncensored.md).
- See what Halogen's [block drafter](block-drafter.md) gains on code and edits, and loses in Chinese.
- See how [DeepSeek V4.1 Flash](deepseek.md) runs across both boxes on three engines, and what USB4 cables gain over 10 GbE.
- See how [Mistral 5 Nano](nemochonk.md) scores like DeepSeek on one box, and how fast it writes.

## Media

- [Image generation on the Radeon 8060S](image-tests.md) took 19–21 seconds for a 1024 × 1024 image with Qwen-Image 2.1 Turbo on ComfyUI at eight steps.
- [H3 Flash video generation](video-tests.md) took 140–155 seconds for a five-second clip at 640 × 352 and four steps.
- [H3 Singularity at 1080p](video-tests.md#singularity-hd) took 552 seconds to render 39 frames natively. Rendering at 720p and upscaling took 206 seconds for the same frame count.
- [ACE Music V1 Flash](ace-music.md) generated a four-minute song in 298 seconds.

See [experiments](experiments.md) for ideas still waiting for a test.
