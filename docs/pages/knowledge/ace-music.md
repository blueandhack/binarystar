---
title: "ACE Music V1 Flash benchmarks on Strix Halo"
description: "See how long ACE Music takes to generate songs on the MS-S1 MAX. Compare requested and actual durations and check transcribed English and Mandarin lyrics."
---

# ACE Music tests

See [Music](../guides/music.md) for how songs are made on the chat page.

Tested 2026-12-16 on pollux, with only the always-on models loaded. ACE Music V1 Flash ran on ComfyUI v0.49.0 (`binarystar/comfyui` built with `COMFYUI_VERSION=v0.49.0`), as Comfy-Org's int8 checkpoint (`ace_music_v1_flash_int8_convrot.safetensors`, 6.9 GB), in the graph of Comfy-Org's template `audio_ace_music_flash.json`: plan and ABC score, then music tokens, then 15 steps (`ab3` sampler, CFG 1) and the audio decoder, saved as MP3 (V0). The sung words were checked by transcribing each song back with the chat page's speech to text (Cohere Transcribe 2).

| Song | Asked | Made | Took | Words heard back |
|---|---|---|---|---|
| Indie pop, English, male voice | 60 s | 59.6 s | 84 s (the model loading first) | all, exactly |
| Mandarin ballad, female voice | 45 s | 44.7 s | 60 s | all but one character (诉 heard as 松) |
| Lo-fi hip hop, no vocals | 40 s | 40.0 s | 58 s | none, as asked |
| Alternative rock, English, verses, choruses and a guitar-solo bridge | 240 s | 239.1 s | 298 s | (not checked) |

All 48 kHz stereo. A song takes about 1.25 times its length. For the 4-minute song the stages took:

| Stage | Time |
|---|---|
| Plan and ABC score (the language model) | about 70 s |
| Music tokens (5,964, at 44 a second) | 135 s |
| 15 steps, decoding, saving | about 65 s |

## Memory

GPU memory (GTT) above idle: 7.1 GiB once loaded, through the plan, score and music tokens. During the 15 steps of the 4-minute song it rose to 27.4 GiB, and it stayed there until the container stopped (PyTorch keeps what it has taken). So `ace-music` declares `mem: 28` and the tool keeps songs to 4 minutes. Decoding the audio in tiles (`VAEDecodeAudioTiled`, 512 with 64 overlap) changed neither the peak (also at the steps) nor the time (308 s), so the workflow keeps the template's decoder.
