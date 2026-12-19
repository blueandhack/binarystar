---
title: "Local image generation and editing in Open WebUI"
description: "Choose Z-Image Turbo, Qwen-Image, Ideogram or an editing model. Set image size, use reference pictures and track progress on the Radeon 8060S."
keywords: ["Qwen-Image 2.1", "Z-Image Turbo", "Ideogram 4.6", "ComfyUI", "Open WebUI"]
---

# Generate and edit images in Open WebUI {#images}

The chat page makes and edits pictures with eight models on pollux, under llama-swap. Five run on stable-diffusion.cpp's `sd-server` (its upstream Vulkan build, pinned in `llm/Dockerfile`), and llama-swap passes on the OpenAI image routes (`/v1/images/generations`, `/v1/images/edits`). Qwen-Image 2.1 Turbo, Qwen-Image 2.1 NSFW and Ideogram 4.6 run on [ComfyUI](../knowledge/image-tests.md#comfyui), which is twice as fast for Qwen-Image:

- `z-image-turbo`: Tongyi's Z-Image Turbo (6B, Q8_0, Apache 2.0), with Qwen3 4B as its text encoder. Makes pictures from text: photographic, with lettering that comes out right. It cannot edit.
- `qwen-image-2.1`: Qwen-Image 2.1 Turbo (7B, Apache 2.0) on ComfyUI, with Comfy-Org's int8 file of it, AtomicChat's uncensored Qwen3-VL 8B (refusal direction removed) as its text encoder, which also looks at the pictures it is given, and Qwen-Image 2.1's decoder, at the Turbo settings (8 steps, CFG 1, its own sigma list). Makes photographic pictures from text, with lettering that comes out right, in about 20 s; edits a picture in about 60 s and combines two in about 100. The chat page's default for new pictures and edits since 2026-12-12. Files: `./models/pull.sh images`.
- `qwen-image-2.1-nsfw`: the same Qwen-Image 2.1, the full model rather than Turbo (Comfy-Org's int8), with tawsLoRa's FemaledVaginus-NSFW v1.3b LoRA (Civitai model 2986844, whose licence allows redistribution) and the uncensored text encoder, at the LoRA author's settings (`er_sde` with the `beta` scheduler, CFG 2.5, 50 steps). Explicit pictures from text, for admins only, and it cannot edit: it has no edit workflow, so it never works on a picture someone uploads. About 4 minutes a picture at 1024x1024. Files: `./models/pull.sh nsfw` (the LoRA from a Hugging Face copy, checked against the SHA-256 Civitai lists).
- `ideogram-4.6`: Ideogram 4.6 dev (Ideogram's non-commercial licence) on ComfyUI, with Ideogram's int8 file of it, the stock Qwen3-VL 8B (int8) as its text encoder and FLUX.2's decoder, at Ideogram's settings (12 steps, its own scheduler, CFG 1). Makes pictures from text in about 35 s, with lettering that comes out right and natural light; edits a picture in about 45 s and combines up to four, and after an edit puts back every pixel it wasn't asked to change, so the rest of the picture stays exactly as it was. The prompt goes in as written: Ideogram's Magic Prompt, which rewrites it first, added 50-85 s a picture and invented details ([tests](../knowledge/image-tests.md#ideogram-46)). Files: `./models/pull.sh ideogram` (~19 GB; the repository is gated, so accept Ideogram's licence on its Hugging Face page first, signed in as the token's account).
- `chroma-uncanny`: dawncreates' UnCanny v1.3 Flash, a photorealism fine-tune of Lodestone's Chroma1-HD (Flux-based, 8.9B, Apache 2.0) with a rank-256 flash LoRA merged in, Q8_0 from the author's own GGUF repo, with T5-XXL (fp16) as its text encoder and Flux's decoder (the same `ae.safetensors` as Z-Image's). Makes the most photographic pictures of the three, like candid film photos, but takes about three times as long as Z-Image Turbo and cannot spell. It cannot edit.
- `qwen-image-edit`: Qwen-Image-Edit 2511 (20B, Apache 2.0) with lightx2v's 4-step Lightning LoRA merged in, converted to Q8_0, and Qwen2.5-VL 7B as its text encoder, which also looks at the pictures it is given. Edits a picture from an instruction (add a scarf, change the season) and keeps the rest unchanged, or combines pictures (put the owl from one onto the fox in the other).
- `qwen-rapid-sfw` and `qwen-rapid-nsfw`: Phr00t's Qwen-Image-Edit Rapid AIO v23 (Apache 2.0), two merges of the same 2511 model with both Lightning LoRAs (8-step at 0.75, 4-step at 0.25) and photo-realism LoRAs merged in, the NSFW one with adult-content LoRAs too. They make and edit pictures like `qwen-image-edit`, and look more photographed. Published as ComfyUI all-in-one FP8 checkpoints (28 GB each), whose text encoder is stock Qwen2.5-VL 7B rounded to FP8 (identical in both) and whose decoder is byte for byte Qwen-Image's; so `./models/pull.sh rapid` takes only the diffusion model out of each, converts it to Q8_0 (21.7 GB) and deletes the checkpoint, and both run with `qwen-image-edit`'s Q8_0 encoder and decoder. The author's sampler, `euler_a` with the `beta` scheduler at CFG 1, at 4 steps.

None has a content filter: neither stable-diffusion.cpp nor ComfyUI runs a safety checker, community reports describe the first three as trained with little filtering, `qwen-rapid-nsfw` is merged for adult content, and `qwen-image-2.1`'s text encoder has its refusal direction removed (none tested here with explicit prompts; Rapid and Qwen-Image 2.1 only with animals).

`make gateway` (`gateway/webui-models.py`) connects all eight to Open WebUI as image models, not chat models (`qwen-image-2.1-nsfw` and, since 2026-12-12, `qwen-rapid-nsfw` for admins only): a new picture and an edit both go to Qwen-Image 2.1 Turbo (since 2026-12-12; before, new pictures went to Z-Image Turbo) unless you pick another under **+** → **Image**.

**Picking a model.** **+** → **Image** lists the models by what they are for, each under a heading and by a plain name (since 2026-12-14; `IMAGE_CONNECTIONS` in `gateway/webui-models.py`, the names shown through a small patch in `gateway/open-webui/patch.py`). Models marked "Generate and edit" can also change a picture you give them; the others only make new ones.

| Heading | Name in the menu | Model | Pick it for |
|---|---|---|---|
| Everyday | Qwen-Image 2.1 (default) | `qwen-image-2.1` | Nearly everything: new pictures in about 20 s, lettering that comes out right, edits and combinations. What **Default** uses. |
| Photo looks | Z-Image Turbo: photo, spells | `z-image-turbo` | A second photographic look for new pictures, with correct lettering. |
| Photo looks | Qwen Rapid: photo edits | `qwen-rapid-sfw` | Edits that should look more photographed. |
| Photo looks | UnCanny Chroma: film photo | `chroma-uncanny` | Candid film-photo pictures. About 100 s, no lettering. |
| Older | Qwen-Image-Edit 2511 | `qwen-image-edit` | The edit model used before Qwen-Image 2.1, kept for comparison. |
| Adults only | Qwen-Image 2.1 NSFW | `qwen-image-2.1-nsfw` | Admins only: explicit new pictures. About 4 minutes, never edits. |
| Adults only | Qwen Rapid NSFW | `qwen-rapid-nsfw` | Admins only: explicit pictures from Phr00t's NSFW merge. |

**+** → **Video** works the same way: MiniMax H3 (the default, about 2.5 minutes for 5 s), LTX-2.5 (about 100 s) and, for admins, [MiniMax H3 with HMNSFW V3](video.md#minimax-h3-with-hmnsfw-v3).

## Progress and time left

While a picture or video is being made, its message shows a status line (Making the picture, Changing the picture, Making the video) with a bar under it: the percent, the time left, the sampling step and the time so far, for example `54% · about 45 s left · step 4 of 8 · 0:50 so far`. When it is done the line says which model made it and how long it took (Video made by LTX-2.5 in 1 min 30 s); when one reply makes several, the last line counts them, timed from the first one's start (4 pictures made by Qwen-Image 2.1 in 1 min 20 s, since 2026-12-18). It names the model Open WebUI ran it on, the one chosen in the **+** menu or else the admin's default, by its name in that menu. The saved file keeps the name too (`data.binarystar_model` in its metadata, since 2026-12-16), for the picture viewer and the video player. A temporary chat's files keep no metadata, so there only the line names the model. Each step of a pass gives the time per step, so the steps left give the rest; the end (decoding, saving) and, before the first step, the whole job are estimated from the last five of the same model and size (`binarystar-timings.json` in Open WebUI's data volume). The first job of a model and size has no estimate until its second step: the bar runs without a percent. Z-Image Turbo, UnCanny, Qwen-Image-Edit 2511 and the Qwen Rapid models (stable-diffusion.cpp's picture API) report no steps, so theirs comes only from earlier jobs. A model that has to load first makes that job take longer than the estimate. A step that runs longer than the ones before it drops the time left until the next step: LTX-2.5's last step took about 30 s against 3 to 12 s for the others, and stable-diffusion.cpp says it is on step 7 of 8 until decoding starts.

The numbers come from ComfyUI's step messages and from the video jobs (`gateway/videos.py` passes on stable-diffusion.cpp's stage and step), followed in `gateway/open-webui/progress.py`. Open WebUI keeps every status line in the chat, so only the start and end lines are status lines: `brand/progress.js` asks `/api/binarystar/progress` for the running numbers each second while a job's line is on the page.

## Sizes and uploads

The **Size** row under **Image** (shown while Image is on) picks the shape of new pictures: Square 1:1 (1024x1024, what the models make otherwise), Landscape 3:2 (1216x832), Portrait 2:3 (832x1216), Wide 16:9 (1344x768) or Tall 9:16 (768x1344). The browser remembers it (`gateway/open-webui/brand/image-size.js` adds it to the Image feature of each message), and the server takes only these five sizes (`gateway/open-webui/patch.py`), whatever size the chat model asks for.

An edit keeps the shape of the picture it starts from. A picture you attach to the message is the one the image tool changes. The chat model gets each picture in the chat with an address written beside it, so it can name the one to change (an earlier upload, or a picture it made) instead of making an address up (`label_pictures` in `gateway/open-webui/references.py`). A saved chat sends an upload as its bare file id, which becomes `/api/v1/files/<id>/content`; a temporary chat sends the picture itself with no id, so it gets a name from its content, `picture-<hash>`, that the tool turns back into the picture (kept in RAM, the newest 24). The tool still checks what it is given (`given_images`): an address with the id of a file the page holds is that file, whatever the model wrapped around it (an invented site, a terminal path); another site's address counts only when you wrote it. With nothing usable and nothing attached, the tool tells the model so, rather than drawing a new picture. The model also sees each picture the image tool made, after the tool's result and with its address beside it, as it sees an upload (`made_picture_parts`). Before, it got only their addresses in the tool's result, all named `generated-image.png`. Asked to go back to "the picture with the fox on the green hill", which it had made from two uploads, it passed the uploads it could see in 3 of 12 replays. Shown the pictures, it picked the right one in 22 of 24 (2026-12-15). The line above them matters: Open WebUI's own, which asks the model to analyze the pictures, left it at 18 of 24, so it now just says what they are. Measured on 2026-12-15 by replaying captured chat-page requests (12 tries a case): a temporary chat named the right picture in 24 of 48 before (made-up links on other sites, invented file ids, and no way to go back to an earlier upload) and 48 of 48 after; a saved chat with a terminal, 35 of 48 before and every image call after. A model that reads text only (the Flash-Next ones) can't take a picture: the page won't attach one to it, and when a chat switches to it after pictures were sent, each picture reaches it as a note with its address (`hide_pictures`), so it still answers, and can still have the image tool change one, instead of the engine turning the whole request down. The tool's prompt isn't marked required, though every model writes it: llama.cpp's tool-call grammar makes a model write required parameters first, and No refusals Flash-Next, which starts with `image_urls`, then left the prompt empty and repeated the rest in 6 of 12 calls (0 of 11 with it optional, 2026-12-15). An empty prompt gets an error back, so the model writes it again, rather than an edit with no instruction.

## Pose transfer

The **Pose** row in the Image menu (since 2026-12-12, for everyone) opens a sheet of 194 poses, grey mannequins grouped Standing, Action, Sitting, Kneeling, Crouching and Lying, with a search (59 more for admins, behind its NSFW switch); its **Make a pose** button opens a 3D mannequin to pose by dragging (VNCCS Pose Studio's viewer, `gateway/open-webui/pose-editor.html`); the one chosen or made goes into the message as a chip, with a tag above the message box, and goes with that message only, with a note telling the chat model to use the image tool (`gateway/open-webui/brand/image-pose.js`).

The image tool then moves the character in the picture it is given, or in the one it has just made, into that pose: Qwen-Image 2.1 with MIUProject's VNCCS Pose Studio LoRA, its mannequin as picture 1 and the character as picture 2, and a fixed prompt that keeps the character and its whole outfit (`gateway/open-webui/poses.py`, the connection `binarystar-qwen-image-21-pose`, which the Image menu does not list).

About 100 s at 1024x1024, square whatever the picture's shape; a new picture in a pose takes about 2 minutes. Poses read clearly from the front transfer well (a fighting stance, sitting back on one hand); some seen straight on, like kneeling upright, came out standing in tests.

How the poses are made: [models/poses/README.md](https://github.com/blueandhack/binarystar/blob/main/models/poses/README.md).

## References

The **References** row in the Image menu (since 2026-12-12) opens a sheet of PoseWear's reference pictures (outfits, anime outfits, historical dress, portraits, hair & eyes, expressions, scenes, lighting, props, furniture, and poses from the POSE & CHARACTER Atlas in five angles; about 4,400), with categories and a search.

For admins, an **NSFW** switch in this sheet and the Pose sheet (off in every new tab) adds what is otherwise hidden, such as lingerie, swimwear and sexy poses (about 980 more). Admins can use these references and poses for new pictures and to edit uploads or earlier pictures.

Outfits that read as school clothes for children, and two-person poses, are left out even then. **Put in message** puts one into the message as a chip, with its picture, where the cursor was (at most three), so a message reads "the fox in [pose] wearing [outfit]"; each also shows as a tag above the message box, which can be dragged into the text to move its chip, and the chat shows the chips in its history (`gateway/open-webui/brand/image-chips.js`).

They go with that message while Image is on: the image tool adds their full pictures after the picture it is given, or uses them alone for a new picture, in one edit on Qwen-Image 2.1 Turbo whatever the Image menu says, and a note tells the chat model what each one is.

With a picture given, the edit is asked to draw what it takes from the references in that picture's art style (outfits are photos; on a cartoon they came out photo-like). So "dress the fox in this outfit" is one combine edit, about 60–100 s; a pose reference chosen with others is applied in a second edit after them, by the Pose row's transfer (about 100 s more), as in one edit with an outfit it lost the arms and the turn of the head (`gateway/open-webui/brand/image-references.js`, `gateway/open-webui/references.py`).

Where they come from, their terms, what is NSFW and what is left out: [models/references/README.md](https://github.com/blueandhack/binarystar/blob/main/models/references/README.md).

## Looking at pictures

A reply with several pictures shows them as a grid instead of one under another at the chat's full width (`brand/custom.css`, since 2026-12-18): two or four pictures two across, three or more three across, two across on a phone. Each keeps its own shape and has its number in the corner, so you can ask for "the third one". A reply with one picture shows it at most three quarters of the window's height.

Clicking a picture in a chat opens Binary Star's viewer instead of Open WebUI's bare preview (`gateway/open-webui/brand/image-viewer.js`, since 2026-12-14). It holds every picture in the chat, in order, as a strip along the bottom, with previous and next beside the picture, its number ("02 / 03"), who it came from and its size in pixels in the head. For a picture a model made, "who" is the model that made it (Qwen-Image 2.1), not the chat model that called it; on a phone it is a tag on the picture. Pictures made before 2026-12-16 show the chat model. A picture sent back for an edit is listed once.

- Zoom: the head's minus and plus buttons, the readout between them (click it to fit the picture again) and 1:1 for actual size; the mouse wheel or a trackpad pinch zooms at the pointer, two fingers on a phone; a double click or double tap switches between fit and actual size. Drag moves a zoomed picture. From 400% the pixels are drawn square.
- Download names the file after the chat (`red-panda-bamboo-02.png`); Open shows the picture in a new tab; Copy puts it on the clipboard as a PNG, where the browser allows it (over HTTPS, not plain HTTP).
- Keys: left and right, Home and End, `+` `-` `0` `1`, Ctrl/Cmd+C, Ctrl/Cmd+S, Esc. On a phone, swipe sideways for the next picture and down to close.

## Model loading and downloads

For the model cards and conversions behind each download, see [image model credits](../reference/model-credits.md#images).

An image model unloads after 15 idle minutes. It stays loaded beside pollux's chat model and the other image models as long as they fit in pollux's memory (see [Sharing memory](../architecture/memory.md)): Qwen4 with any one image model, gpt-oss-120b with Z-Image, UnCanny or Ideogram.

Otherwise it takes the place of what it doesn't fit beside, image models first. The hub's model list has **Load** and **Unload** buttons for the image models, so a picture can be ready before you ask for it, or its memory freed at once; the same buttons work from either box's hub.

On pollux, run `make up` with `LLM_CONFIG=pollux.yaml` before converting weights. Both `./models/pull.sh pollux` and `./models/pull.sh images` fetch Qwen-Image-Edit, Z-Image Turbo, Qwen-Image 2.1 Turbo, Ideogram and UnCanny. [Check Ideogram access](../start/hardware.md#prepare-model-downloads) first. Rapid and the full Qwen-Image 2.1 variant have separate downloads listed above.

The `images` preset also tries to build the pose and reference libraries. The `pollux` preset skips them. After `make gateway` builds the browser image, you can populate either picker separately or retry a failed build.

```sh
./models/pull.sh poses
./models/pull.sh references
```

[Compare image quality and speed](../knowledge/image-tests.md).
