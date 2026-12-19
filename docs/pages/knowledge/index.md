---
title: "AMD Strix Halo local AI benchmarks and tests"
description: "Explore Ryzen AI Max+ 395 benchmarks for chat, coding, image generation, video and music, plus DeepSeek V4.1 Flash tests across two nodes."
---

# Engineering notes

The [design decisions](decisions.md) explain why the lab usually runs each request on one box. The measurements below describe the hardware, model versions and settings used for each test.

## Chat and coding

- [Run a benchmark](speed.md) with your own prompts or compare [inference engines](engines.md) on the same hardware.
- [Compare edit times](edits.md) when a model returns a whole file after a small change.
- Compare the Qwen4 variants for [Pi](pi.md), [Swift](swift.md) and [ThinkingCap](thinkingcap.md), or read the tests of [uncensored models](uncensored.md).
- See how [DeepSeek V4.1 Flash](deepseek.md) runs across both boxes, and why cluster mode limits its speculation.

## Media

Check how generation time changes with [image resolution](image-tests.md), [video length](video-tests.md) and [song duration](ace-music.md).

See [experiments](experiments.md) for ideas still waiting for a test.
