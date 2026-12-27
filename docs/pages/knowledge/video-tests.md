---
title: "AI video benchmarks on AMD Radeon 8060S"
description: "Compare H3, LTX and Wan video generation times on a Ryzen AI Max+ 395 mini PC. See how resolution, clip length and decoding settings affect runtime."
keywords: ["Radeon 8060S", "H3 Flash", "LTX", "Wan 2.2", "video generation"]
---

# Video generation benchmarks on AMD Radeon 8060S {#video-benchmarks}

See [Video](../guides/video.md) for the models and controls.

Tested 2026-12-08 on pollux with everything else unloaded, one video at a time; times include the text encoder and decoding picture and sound:

| | 2.3 s | 3 s | 5 s |
|---|---|---|---|
| HyperFlow H3 Flash, 4 steps, 640x352 | | 73 s | 140–155 s |
| HyperFlow H3 Flash, 4 steps, 864x480 | 106 s | | 346 s |
| HyperFlow H3 Flash, 6 steps, 864x480 | 169 s | | |
| Full H3 (33B, Q4_K_M) with the official 8-step turbo LoRA, 640x352 | | 180 s | |
| LTX-2.3 Distilled 1.1, 8 steps, 640x352 | | | 102–104 s (10 s: 208 s) |
| LTX-2.3 Distilled 1.1, 8 steps, 768x512 (smaller decode tiles) | | | 222 s |
| Wan 2.2 TI2V 5B, 20 steps, 640x352, no sound | | | 430 s |

At 4 steps the pictures held up: a fox tracked through snow at golden hour kept its shape and the light from first frame to last, and a dog asked to bark three times barked in bursts that matched its mouth. The full 33B model looks a little more natural (faces, fur) at three times the time, so Flash is the one connected.

Sampling is most of the time and grows faster than the length (5 s took 3.3 times as long as 2.3 s). What did not help: Q4_K_M instead of Q8_0 (no faster: the GPU is short of compute, not memory bandwidth) and int8 attention (NVIDIA only). The Sol decoder took decoding from 39 s to 16 s; at 864x480 for 5 s it needs one buffer larger than Vulkan allows and falls back to a slower path (62 s).

## Other models

**Other models** (tested the same day, same fox prompt and seed). LTX-2.3 Distilled is about a quarter faster than H3 at 640x352: sampling 65 s, decoding 29 s, sound 3 s. Its clip was good, the fox trotting in and out of a tracking shot with more motion blur than H3's, whose steady shot looked best.

Decoding the whole clip at once on pollux's GPU (Vulkan) hangs the GPU: the kernel resets the compute queue (`device wedged, but recovered through reset` in `dmesg`), pollux carries on, and `sd-server` reports success but the frames are grey or noise. Decoding in tiles across the picture hangs it too; decoding a few frames at a time (`--temporal-tiling`) does not, at 640x352.

At 768x512 it still hangs unless the tiles are 2 frames (`--extra-tiling-args temporal_tile_frames=2`), which makes decoding 101 s, so the connected model stays at 640x352. `sd-cli` warns at start that its 3D convolution self-test fails on this GPU (`conv3d direct auto: Vulkan0 -> off`), which is likely related: the LTX decoder is mostly 3D convolutions.

Wan 2.2 TI2V 5B (Alibaba, Apache 2.0) has no sound, needs 20 steps with guidance (two passes each), and was slower than H3: 430 s at 640x352, where the fox only showed in a corner for the last second; at its own 1280x704 it sampled for 35 minutes and then hung the GPU in decoding.

Kandinsky 6 Video is not in this `sd-server` build (only Kandinsky's image upscaler is).

## Wan 2.2 on pollux

On 2026-12-22, each Wan engine ran alone beside the always-on models in an isolated copy of pollux’s serving image. The [Video menu](../guides/video.md#wan-22) limits Wan to five seconds and five shapes. The largest by area is 480x480. All four runs below used that size, temporal tiling and a cold load. The times include loading and decoding. Memory is the peak rise in `mem_info_gtt_used`.

| Input and model | Frames | Time | Peak GiB | Reserved GiB |
| --- | ---: | ---: | ---: | ---: |
| Starting image, TI2V 5B Q8_0 | 121 | 317 s | 29.50 | 31 |
| Source clip, VACE-Fun A14B Q4_K_M | 81 | 300 s | 42.55 | 45 |
| Text, T2V A14B Q4_K_M | 81 | 217 s | 38.76 | 41 |
| Starting image, I2V A14B Q4_K_M | 81 | 244 s | 38.86 | 41 |

The separate Wan 2.2 Animate 14B test on 2026-12-22 used ComfyUI on pollux with the always-on models beside it. A character PNG and a five-second motion clip of a waving robot produced a 480x480 silent H.264 MP4 with 80 frames at 16 fps. SDPose processed 81 frames, including the repeated last frame. The int8 Animate checkpoint ran four Euler steps with LightX2V T2V v2 rank 64, CFG 1 and shift 5. The first job took 248 s from submission through MP4 conversion. The peak rise in `mem_info_gtt_used` was 33.37 GiB, with 36 GiB reserved. The robot test verified body motion. It did not evaluate facial expressions.

On 2026-12-23, two separate cold runs on pollux used the same fictional dancer image, a 480x480 frame and a five-second target. Each produced 80 frames at 16 fps after trimming. The memory column measures the peak rise in `mem_info_gtt_used` with only background models running. The time measures job submission through generation, before final delivery in chat.

| Engine | Motion input | Sampler | Time | Peak | Reserved |
|---|---|---|---:|---:|---:|
| Animate 2 Distilled int8 | Clip and motion description | 10 LCM steps with int8 pose cache | 620 s | 34.46 GiB | 37 GiB |
| Remix 3.0 I2V Q4_K_M | Motion description | 2 Euler steps per expert | 224 s | 37.12 GiB | 40 GiB |

The Animate 2 benchmark used separate descriptions of the subject and the motion. Chat sends the same prompt to both inputs. Both engines used shift 5 and CFG 1. Remix ran without additional adapters.

The VACE input was a five-second MP4 with a moving square. The gateway supplied 80 different frames and repeated the last frame once. The engine logged 81 control frames. Each 14B run applied both Lightning files (1,200 of 1,200 tensors per expert). The pool leaves an extra GiB above the rounded peak for a 5B adapter and two for a 14B pair. These runs did not measure the effect of each optional preset.

## LTX-2.5

**LTX-2.5 Distilled** against LTX-2.3 Distilled 1.1 (tested 2026-12-14 on pollux, both on `sd-server` master-1243 with the same flags: 8 steps, CFG 1, 640x352, 24 fps, `--temporal-tiling`, seed 42; the five requests the chat page sends, through `/sdcpp/v1/vid_gen`). LTX-2.5 ran at Q8_0 (unsloth) with LTX's Gemma 4 12B encoder converted to Q8_0, the "conv" video decoder and the audio decoder.

| | LTX-2.3 | LTX-2.5 |
|---|---|---|
| A fox trotting through snow, tracking shot, 5 s | 104 s | 102 s |
| A woman in a raincoat who says "It's finally raining!", 5 s | 88 s | 92 s |
| Waves on volcanic rocks, drone shot, 5 s | 88 s | 90 s |
| The fox picture turning to the camera and walking toward it, 5 s | 120 s | 122 s |
| The fox stopping, sniffing, then leaping into a snowdrift, 10 s | 192 s | 196 s |
| Peak memory, a 10 s video | 41.7 GiB | 44.0 GiB |

LTX-2.5 followed the prompts more closely: rain falling on a wet street where LTX-2.3's street stayed dry, the leap into the snowdrift that LTX-2.3's fox never made, the fox looking at the camera as asked where LTX-2.3's turned away, and the tracking shot at the fox's height (with more motion blur) where LTX-2.3 filmed it from a distance. Both spoke the woman's line; the chat page's speech to text heard "Oh, it's finally raining." from LTX-2.3 and "It's finally raining." from LTX-2.5. It took LTX-2.3's place the same day.

**LTX-2.5 at the Size row's shapes** (2026-12-15, pollux, `sd-server` as above, the fox prompt, seed 42). Before this, LTX stayed at 640x352, as the 768x512 hang above was found with LTX-2.3. The chat page's Size row now offers four more shapes of about the same area, and each decoded cleanly with `--temporal-tiling` (no `device wedged` in `dmesg`, no grey or noise frames):

| Size | 5 s | Peak memory, 5 s |
|---|---|---|
| 352x640 (9:16) | 105 s | 44.1 GiB |
| 480x480 (1:1) | 93 s | 44.4 GiB |
| 576x384 (3:2) | 90 s | 44.1 GiB |
| 384x576 (2:3) | 90 s | (another model loaded) |

10 s at 480x480 took 228 s, with other models loaded beside it, so its memory is not known. Peak memory is the rise in `mem_info_gtt_used` over the always-on models; the 0.1–0.4 GiB above the 44.0 measured on 2026-12-14 is within what one reading varies, so `ltx-2.5` keeps 44. A starting picture of another shape is cropped from its middle to the requested shape, then scaled (`fit_keyframe` in `sd-server`'s LTX template; H3's `fit_canvas` does the same).

## Video reference tests {#video-reference-tests}

On 2026-12-27, pollux rendered one-second 480×480 clips with synthetic pictures of red and blue blocks. Each job started cold, with the three background models resident. The times include loading the model and polling for the AVI. They exclude MP4 conversion. These tests check that each engine completes a conditioned job. They do not score visual fidelity or estimate memory at the maximum duration.

| Engine | Input | Seconds elapsed | Peak GiB above idle |
| --- | --- | ---: | ---: |
| H3 Flash | Start and end | 42 | 38.32 |
| Full H3 with HMNSFW V3 | Start and end | 117 | 44.93 |
| LTX-2.5 | Start and end | 45 | 41.89 |
| Wan VACE | Picture and 17 control frames | 81 | 37.71 |
| Wan 5B | Start and end | 72 | 27.15 |
| Wan A14B I2V | Start and end | 51 | 33.75 |
| Wan Remix 3.0 | Start and end | 42 | 30.98 |

The offline suite checks the [input rules](../guides/video.md#video) for all 30 picker choices, including adapter presets that share an engine. It also checks that a long H3 request sends the ending picture to the final segment only.

## Singularity V3 × 10ErosMax Ref2VA {#singularity}

On 2026-12-26, pollux ran [Singularity](../guides/video.md#singularity) and Flash with the same text prompt and seed 42. A red fox trots through snow in a pine forest at golden hour, with a side tracking shot and the sound of footsteps. The reference run also used the first frame from Flash and asked for the fox from `<Picture 1>`.

| Model and input | Time for 5 s at 480x480 | Peak GPU memory above idle |
| --- | ---: | ---: |
| Flash Q8_0, text, four steps | 85 s | 46.85 GiB |
| Singularity INT8, text, eight steps | 135 s | 52.58 GiB |
| Singularity INT8, text and reference picture, eight steps | 141 s | 54.34 GiB |

Times include engine startup, loading weights and rendering 124 frames at 24 fps with stereo sound. They exclude MP4 conversion. Flash ran while the new checkpoint was downloading, with the embedder and helper resident. Both Singularity runs started with only the three background models loaded. This run set the original 55 GiB reservation for Singularity.

The text-only Singularity clip showed more detail in the fur and stronger backlighting. The fox briefly reached the edge of the frame. Flash kept the fox in frame and finished 50 seconds sooner. With a reference, Singularity retained the darker coat and snow-covered trees from Flash's picture. These observations cover one scene and seed.

The [INT8 ConvRot checkpoint](../reference/model-credits.md#video-and-music) includes TurboFusion. The test used `sd-server` master-1307, Euler, the beta schedule, CFG 1, video shift 12 and audio shift 3, with Flash’s Qwen3-VL encoder and Sol and audio decoders. The gateway sends the picture in `ref_images` and applies no extra adapter.

### Mixed references {#mixed-references}

On 2026-12-27, pollux completed a five-second 480×480 Singularity job in **226 seconds** with four colored squares, a two-second 320×320 test clip with sound and five seconds of separate audio. The peak above the three background models was **41.98 GiB**. This was a cold run through the AVI response using the segmented settings below. The gateway keeps the existing 55 GiB reservation to leave room for variation across reference combinations.

The original settings failed during diffusion with a five-second 480×480 reference clip. A retry at two seconds and 320×320 also failed, and the kernel reported a GPU reset and successful recovery. The working configuration uses segmented compute, smaller attention chunks and tiled decoding. The chat gateway limits video references to the smaller input tested here. The generated clip can still run for five seconds. Input WAV and AVI files need finalized length headers, so the gateway writes them to temporary RAM storage before sending them to the engine.

### Singularity at higher resolutions {#singularity-hd}

On 2026-12-27, pollux rendered **39 frames (1.625 s at 24 fps)** in 9 min 12 s at native 1080p. Rendering at 720p and upscaling to 1080p took 3 min 26 s. These tests ran separately from the [chat preset](../guides/video.md#singularity).

Each run used the TurboFusion INT8 checkpoint, eight Euler steps, seed 42 and this text prompt without a reference picture.

> A single red fox with a white-tipped tail trots from left to right through fresh powder snow in a snowy pine forest at golden hour. A smooth side tracking shot follows the fox, its paws kicking up soft snow. Natural sound of footsteps crunching in the snow and a gentle winter breeze. No music.

Each short render started a fresh model process beside the three background models. Times include loading, sampling and decoding to AVI with stereo audio. They exclude MP4 conversion. GPU memory is the peak increase in `mem_info_gtt_used` above idle.

| Render size | Delivered size | Render time | Peak GPU memory |
| --- | --- | ---: | ---: |
| 640×352 | 640×352 | 46 s | 43.24 GiB |
| 864×480 | 864×480 | 72 s | 46.33 GiB |
| 1280×736 | 1280×720 | 177 s | 38.68 GiB |
| 1920×1088 | 1920×1080 | 552 s | 41.16 GiB |

The two smaller sizes used the installed settings. At 1280×736, adding decoder tiling alone failed in the first sampling step with `diffusion compute failed`. Both HD sizes succeeded with the flags below. Changing how the engine splits the work also changes peak memory, so the smaller memory readings at HD apply only to this setup. The test did not isolate which flag was necessary.

```text
--segmented-compute on --attn-type diffusion=flash
--model-args minimax_h3_attn_chunk_budget=0.125
--vae-tiling --vae-tile-size 512x384 --vae-tile-overlap 0.25
```

The [H3 engine](https://github.com/leejet/stable-diffusion.cpp/blob/0a45f1e/docs/models/minimax_h3.md) rounds dimensions up to multiples of 32. A center crop removed the extra rows before MP4 encoding. Varying the resolution changes the composition even with the same seed.

#### Upscaling to 1080p

For the same 39 frames, the [Real-ESRGAN general x4v3 model](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) ran on the Radeon 8060S in FP16 through Spandrel in the ComfyUI image. Each run used a fresh container. The input was center-cropped to 626×352, 854×480 or 1280×720. The network enlarged each frame fourfold, then antialiased bicubic resizing brought it down to 1920×1080. The MP4 kept the source audio in stereo.

| Source | Extra time including MP4 encoding | Render plus upscale |
| --- | ---: | ---: |
| 640×352 | 14.0 s | 60 s |
| 864×480 | 17.8 s | 89 s |
| 1280×720 | 28.2 s | 206 s |

Totals use unrounded times. The 352p upscale smoothed the fox’s coat. Starting at 720p kept more fur detail and gave a 1080p file in about 37% of the native render time. This is one prompt and one run per setting. The smaller input changes the scene, so compare each upscale with its own source to see what the upscaler did.

#### Five-second request

Rendering 864×480 with the segmented settings above took 301 s for 124 frames. Upscaling added 26 s, for **5 min 27 s total**. Everyday was also loaded for this test. The 1920×1080 MP4 kept all 124 frames at 24 fps (5.17 s) and stereo audio. Five-second native 720p and 1080p renders remain untested.

## Full H3 with HMNSFW V3

On 2026-12-15, pollux made a 5 s clip of a fox trotting through snow at 480x480, the largest area on the Size row, in 324 s with sound. The full FL2VA Q4_K_M checkpoint ran on `sd-server` with the same encoder and decoders as Flash, Euler, Beta, shift 12, CFG 1, eight steps and seed 42. The engine reported that it applied all 420 HMNSFW V3 tensors at 0.8 and all 624 Turbo tensors at 1.0.

An image job started during sampling, so the overall memory reading included both models. The video process alone peaked at 52.6 GiB during decoding (`drm-resident-gtt`). Repeating the same 5 s decode with one sampling step and only the always-on models beside it gave the same 52.6 GiB rise in `mem_info_gtt_used`. Pollux initially reserved 53 GiB for this model.

### Longer H3 clips

On 2026-12-17, pollux ran full H3 with both adapters at 480x480 on `sd-server` master-1254. Two sampling steps instead of eight let us measure the cost of a step and test the decoder on longer clips.

- **10 s in one pass** took 323 s for the two-step test. Sampling took 230 s, then the decoder exceeded Vulkan's single-buffer limit and succeeded by decoding a few frames at a time. Peak memory was 53.0 GiB above the idle baseline. At about 112 s per additional step, eight steps would take roughly 17 minutes.
- **15 s in one pass** failed as sampling began. Vulkan reported `ErrorDeviceLost` and the model process exited. The server recovered and could start a new model process.

The gateway instead made a 30 s lighthouse scene in six 5 s clips with all eight steps per clip. Each clip rendered 124 frames at 24 fps. The gateway kept frames 0–119 and used frame 120 as the next starting picture, with the same prompt and both LoRAs. It crossfaded the spare audio into the next clip over 100 ms. Times below are cumulative from this run, including polling every 5 s. The intermediate MP4s used the first two and first three clips.

| Length | Render time | Video frames | Peak GPU memory above idle |
|---|---|---|---|
| 10 s | 13 min 6 s | 240 | 54.7 GiB |
| 15 s | 19 min 52 s | 360 | 54.7 GiB |
| 30 s | 40 min 10 s | 720 | 54.7 GiB |

All three MP4s had matching video and stereo audio durations. The lighthouse stayed aligned across all five joins, with some loss of detail over the 30 s. The first clip peaked at 52.7 GiB. Continuing from a picture reached 54.7 GiB, so pollux reserves 55 GiB.
