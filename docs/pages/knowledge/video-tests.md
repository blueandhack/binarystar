# Video benchmarks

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

Its files are kept on the NAS only (`QuantStack/Wan2.2-TI2V-5B-GGUF` and `city96/umt5-xxl-encoder-gguf`; `./models/nas.sh pull` brings one back). Kandinsky 6 Video is not in this `sd-server` build (only Kandinsky's image upscaler is).
