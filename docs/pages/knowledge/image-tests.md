# Image benchmarks

See [Images](../guides/images.md) for the models and controls.

Tested 2026-12-08 on pollux, one picture at a time; times include the text encoder and decoding the picture, and the first request after loading adds about 8 s:

| | 1024x1024 | 1536x1024 |
|---|---|---|
| `z-image-turbo`, 8 steps | 26–29 s | 49–53 s |
| `chroma-uncanny` (Flash, euler, 16 steps; tested 2026-12-10) | 92–97 s | |
| `qwen-image-edit` (Lightning, 4 steps), new picture | 31 s | 50 s |
| `qwen-image-edit`, edit of one picture | 76 s | 98 s |
| `qwen-image-edit`, combining two pictures | 131 s | |
| Qwen-Image-Edit 2511 without Lightning (20 steps, CFG 2.5) | 277 s; an edit 697 s | |
| `qwen-rapid-sfw` / `-nsfw` (4 steps), new picture (tested 2026-12-11) | 36–38 s | |
| `qwen-rapid-sfw` / `-nsfw`, edit of one picture | 71–81 s | |
| `qwen-image-2.1` on ComfyUI (Turbo, 8 steps; tested 2026-12-12) | 19–21 s | 29 s (1536x1024) |
| `qwen-image-2.1` on ComfyUI, edit of one picture | 57 s | |
| `qwen-image-2.1` on ComfyUI, combining two pictures | 97 s | |
| `qwen-image-2.1-nsfw` (full model + LoRA, 50 steps at CFG 2.5; tested 2026-12-12 with animals only) | 232–240 s | |
| `qwen-image-2.1` on `sd-server` (Q8_0 GGUF, before 2026-12-12) | 40 s; an edit 55–60 s, combining two 81 s | |

Lightning made edits nine times faster and looked as good: the fox kept every hair and the breath in the air, and only the asked-for change appeared. For new pictures it looks more painted than photographed (breath drawn like cartoon smoke), so it doesn't make them (Qwen-Image 2.1 Turbo does since 2026-12-12, Z-Image Turbo before).

`sd-server` serves only requests addressed to localhost (a guard against DNS rebinding) and llama-swap passes the Host header on, so Open WebUI's image connections send `Host: localhost`. `--diffusion-fa` (flash attention) is off: on this build it made some sizes come out blank white (Z-Image at 1536x1024 and 1280x1280) and was no faster. stable-diffusion.cpp's server takes no LoRA from OpenAI-style requests, which is why the Lightning LoRA is merged into the file rather than loaded beside it.

## UnCanny Chroma

**UnCanny Chroma** (tested 2026-12-10 on pollux, 1024x1024, seed 42, against Z-Image Turbo on the same three prompts: a fisherman mending a net, the fox in snow, a café sign that reads "BINARY STAR COFFEE"). Its pictures look photographed: film grain, mist and soft light, people caught mid-task; Z-Image's look like stock photos (close, clean, posed) and again drew the fox's breath as a puff of smoke.

It cannot spell: Flash wrote scribbles on the café's chalkboards and Base "BINARY OTAR COFFEE", where Z-Image spelled the sign right. The author's heun sampler took 180 s a picture, and euler looked as good in 97 s (5.7 s a step), so euler is connected. The full model (v1.3 Base, 35 steps at CFG 3.5, two passes a step) took 405 s for a little better framing and nearly-right lettering; it is not connected and its file was deleted (`UnCanny_v1.3-Q8_0.gguf` in the same repo brings it back).

The author's FP8 safetensors (`*_float8_e4m3fn_scaled_learned_svd`) are a ComfyUI format, not tried.

## Qwen Rapid AIO

**Qwen Rapid AIO** (tested 2026-12-11 on pollux, 1024x1024, seed 42, animals only: the fox in snow, a red scarf added to it, a snowy owl on a fence post and a blue knitted hat added to it). Against `qwen-image-edit` on the fox, both merges looked photographed where Lightning painted (Lightning again drew the breath as a cartoon puff; Rapid left it faint or out). 8 steps gave a little crisper fur than 4 at 1.7 times the time (64 s against 38 s); flow shift 3 gave the same picture as the default.

In edits all three added only the scarf and kept the fox, the pose and the forest; the two merges also lifted the contrast a little (brighter trees, bluer snow) where Lightning kept the original's tones. On animals the SFW and NSFW merges made nearly the same pictures.

Both peak at 32.9 GiB while editing (26.5 between pictures), the same as `qwen-image-edit`, so they share pollux like it. The author's v19 is said to keep edits more consistent and v23 to follow prompts better; v23 is the one here.

## Qwen-Image 2.1 Turbo

**Qwen-Image 2.1 Turbo** (tested 2026-12-11 on pollux, 1024x1024, seed 42, animals only: the fox in snow, the snowy owl, and a ginger cat holding a chalkboard that reads "BINARY STAR COFFEE"). Its fox looked photographed, backlit in the birch forest, where Z-Image Turbo's looked posed and drew the breath as smoke; the cat's sign was spelled right.

It takes 40 s against Z-Image's 30 s, and needs 22.6 GiB at its peak (23.9 while editing, with the picture reader; 14.3 between pictures). AtomicChat's uncensored text encoder (Qwen3-VL 8B with its refusal direction removed) against Qwen's own, same seed: the fox came out nearly the same picture (1% of pixels differ noticeably), the owl the same scene in a slightly different pose, as AtomicChat's card reports (the change is general, not towards anything refused, and the stock pipeline has no filter to remove).

Edits (tested 2026-12-12, against `qwen-image-edit` on the same pictures): with Qwen3-VL's picture reader at Q8_0 the first edit came out sharpened and saturated all over; at F16 (what stable-diffusion.cpp's docs ask for) edits were clean, with either the author's sigma list or sd.cpp's `qwen-image-2.1-turbo` preset.

A red scarf on the fox and a blue knitted hat on the owl came out as well as Lightning's (the hat practically the same), keeping everything else. Asked to turn the snowy scene to autumn, it put orange leaves on the ground and yellow leaves on the birches; Lightning laid the leaves but left the birches bare.

Combining the owl and the fox, both placed the owl beside the fox and kept the scene, but Lightning's owl, perched on a raised branch, sat in the light better, where Qwen-Image 2.1's looked a little pasted in. It took 58–60 s an edit against Lightning's 84 s, and 81 s to combine two pictures against 138 s (the combine runs overlapped with the chat page in use).

So it became the default for edits; `qwen-image-edit` stays a pick under **+** → **Image**.

## ComfyUI

**Qwen-Image 2.1 on ComfyUI** (since 2026-12-12). ComfyUI runs in its own container like a Halogen model: `halogen-ctl` starts it from `binarystar/comfyui` (`llm/comfyui/Dockerfile`: a pinned ComfyUI release on AMD's TheRock PyTorch builds for this GPU, which carry ROCm inside), and llama-swap's command for it is `comfyui-run`, the same program as `halogen-run`.

`make up` builds the image (11.7 GB) only on a box whose config has a `comfyui-run` model. ComfyUI is not OpenAI-compatible: Open WebUI connects to it as a ComfyUI connection through llama-swap's `/upstream/qwen-image-2.1/`, which loads it like any other model, and sends the whole workflow with each picture (`gateway/comfyui`; the prompt, size, a new seed and an edit's pictures are filled into its nodes).

An edit's workflow has four picture slots (`BinaryStarOptionalImage`, `llm/comfyui/binarystar_nodes`); the ones a request has no picture for stay empty, so one workflow edits one picture or combines up to four. What ComfyUI writes (the pictures it is sent and makes, its settings) is in RAM and gone when the model unloads, and `--disable-metadata` keeps the prompt out of the PNGs.

Against `sd-server` on the same model (tested 2026-12-12, animals only: a golden retriever in a park, then a blue scarf added, then a red beanie from a second picture put on it): new pictures took 19–21 s against 40, edits as long (57 s against 55–60), combining two pictures longer (97 s against 81), all looking as good.

In an edit the sampling takes only 19 s; Qwen3-VL takes about 32 s to read each picture, which neither PyTorch's experimental AOTriton attention nor ComfyUI's other attention modes sped up, and its KV-cache setting (`QwenImage21Cache`: auto, GPU, int8) made no difference (off was slower).

ComfyUI cannot read the GGUF files `sd-server` used (made for stable-diffusion.cpp), and loaded through ComfyUI-GGUF AtomicChat's uncensored encoder gave conditioning of the wrong shape. So `pull.sh images` builds a ComfyUI file of it (`models/qwen3vl_uncensored.py`): the text model from AtomicChat's Q8_0 GGUF, dequantized to bf16 and renamed to Hugging Face's names, and the stock vision tower from Comfy's int8 encoder file, where it is unquantized.

Its norm weights equal the stock ones exactly, as they should for an abliterated copy of the same model. Against Qwen's stock encoder (Comfy's int8 file), same seeds: the fox, the owl with its sign and a scarf edit came out nearly the same pictures (0.1–1.6% of pixels differ noticeably), at the same speed.

Being bf16 it needs 8 GiB more: 24.5 GiB between pictures (ComfyUI keeps the text encoder loaded) and 33.0 at its peak, against 17.2 and 25.1. Beside pollux's chat model (54) either fits alone and neither beside a second image model, so it changes nothing in what stays loaded together.

## Qwen-Image 2.1 NSFW

**Qwen-Image 2.1 NSFW** (added 2026-12-12). Its own llama-swap entry and ComfyUI container (`halogen-ctl` mounts the LoRA's folder at `/loras` beside the model's), so it never holds memory beside the everyday `qwen-image-2.1`: switching between them unloads the other, and with pollux's chat model loaded only one fits anyway.

Tested with animal prompts only (a cat on a windowsill, a horse at sunset), which it drew as ordinary photographs: 232–240 s a picture (4.5 s a step), 29.3 GiB at its peak and 24.4 between pictures. Not taken from the same package (`Arekejoker/qwen21-nsfw-pose-skill`): its "Nude Edit" LoRA, which undresses the people in an uploaded picture, so it would make nude pictures of real people from their photos.
