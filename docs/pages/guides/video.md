---
title: "Generate local video with Wan 2.2, MiniMax H3 and LTX-2.5"
description: "Remake a clip with Wan 2.2 VACE or make videos with sound in Open WebUI. Compare MiniMax H3 Flash and LTX-2.5, set the frame size and duration, or start with an image."
keywords: ["Wan 2.2 Animate 14B", "Wan 2.2 VACE", "MiniMax H3 Flash", "LTX-2.5", "Open WebUI", "local video generation"]
---

# Generate video with Wan 2.2, MiniMax H3 and LTX-2.5 {#video}

Turn on **Video** in the **+** menu beside the chat box, choose a model and ask for a video. MiniMax H3 Flash is the default. LTX-2.5 also makes video with sound. Admins have two more choices with sound, **MiniMax H3 NSFW (HMNSFW V3, up to 30 s)** and **MiniMax H3 Singularity V3 × 10ErosMax**. For a silent clip, choose [Wan 2.2](#wan-22) and start with text, an image or a source video. Both Animate models use ComfyUI. The other models run on pollux with `sd-server`.

Long menus show **Default** and six groups. Open a group to see its choices. The current model’s group opens automatically. Search checks every group. The picker only shows models your account can use.

| Group | What to attach | Choices |
|---|---|---|
| Video with sound | Text alone, a starting picture or a start and end pair | MiniMax H3, LTX-2.5, MiniMax H3 NSFW |
| Video with sound | Optional references, up to four pictures, one clip and one audio file | [Singularity](#singularity) |
| Text or image (5B) | Optional starting picture and optional second picture for the end | Wan 5B and its presets |
| Text to video | Nothing | Wan 14B Lightning and text presets |
| Image to video | One starting picture and an optional ending picture | Remix 3.0, Wan 14B Lightning and image presets |
| Video to video | One reference picture, one source clip or both | VACE and video presets |
| Image + motion video | One character picture and one motion clip | Animate and Animate 2 Distilled |

**Picture order matters.** With **Video** on, attach pictures to the current message or choose them from **+ → References**. The tool uses the uploads first, then the catalog pictures in message order. For a transition, attach the starting picture first and the ending picture second. For example, show the same toy boat at the dock and then on open water, and ask for a slow departure. With full H3 on a long clip, only the last segment gets the ending picture. VACE and Singularity use pictures for appearance. Animate takes one character picture.

With **Video** alone selected, a native chat requests the video tool on the first call. If you also turn on **Image**, the chat model chooses a tool and the reference chips go to Image. The default is 5 s at 640x352. H3 Flash and LTX-2.5 can make up to 10 s. H3 Flash can also go up to 864x480 for clips of 5 s or less. Full H3 with HMNSFW V3 can make [up to 30 s](#minimax-h3-with-hmnsfw-v3) at any of the five sizes below.

The **Size** row under **Video** (shown while Video is on) picks the shape, for all models: Square 1:1 (480x480), Landscape 3:2 (576x384), Portrait 2:3 (384x576), Wide 16:9 (640x352, what the models make otherwise) or Tall 9:16 (352x640). Each is about the same area, so each takes about as long as 640x352. The browser remembers it (`gateway/open-webui/brand/image-size.js`, which also holds the picture sizes, adds it to the Video feature of each message), and the server takes only these five sizes (`gateway/open-webui/patch.py`), whatever size the chat model asks for. With Wide chosen, a size the chat model asks for still counts, so H3 Flash can still make 864x480. A starting picture of another shape is cropped from its middle to the chosen shape. Expect about 2.5 minutes for 5 s with H3 Flash and about 100 s with LTX-2.5; the message shows the percent and the time left while it runs ([Progress and time left](images.md#progress-and-time-left)). Make one video at a time. Unloading a model while it is generating a clip loses the job.

Everyday stays loaded on pollux beside any video model except `minimax-h3-nsfw` and `minimax-h3-singularity` ([90 GiB pool](../architecture/memory.md#pollux)). A chat there is slower while a video is being made. Expect a reload when switching between video and pollux's other chat models.

## Wan 2.2 {#wan-22}

To change an existing clip, select **+ → Video → Video to video → VACE**. Attach one MP4, MOV, WebM or AVI up to 50 MiB to that message. Choose a size close to the clip’s shape and describe the result. For example, “Remake this clip as a watercolor animation of waves rolling onto a beach. Keep the movement of the waves.”

VACE uses the sequence of frames to guide the new video. It can change details, colors and timing. The gateway takes up to the first five seconds, center-crops to the chosen shape, samples 16 frames per second and holds the last frame to the next whole second. The result is a silent MP4. Add a picture to guide appearance, or send just the picture and describe the motion. With neither input, or with an unreadable clip, the job stops. To start with text alone, pick **Wan 2.2 5B** (24 fps, also up to five seconds).

On pollux, run `./models/pull.sh wan-v2v` for VACE or `./models/pull.sh wan` for 5B. Run `./models/pull.sh wan-loras` for both, the two additional 14B engines and the [adapter collection](../reference/model-credits.md#video-and-music). Then run `make gateway`. The hub has one Load and Unload pair per engine.

The **Wan 2.2 · admins only** connection has no access grants. Its **Video to video** presets take the same inputs as VACE. **Text to video** uses the 14B text model and **Image to video** requires a starting picture. The two **5B** adapters work with text or one or two pictures. The 14B adapter presets apply Lightning to both noise stages, plus the chosen adapter on the stages available in the collection. The Video presets reuse adapters for the text backbone on VACE. Their effect can vary. Selecting an unavailable model gives an error instead of switching to the default.

### Remix 3.0

In an admin chat, choose **+ → Video → Image to video → Remix 3.0**. Attach a starting picture, optionally a second picture for the end, and describe how it should move. Remix uses its own high- and low-noise checkpoints without a separate Lightning adapter. It makes a silent clip up to five seconds at 16 fps. To follow a source clip, choose one of the Animate models below. Install Remix on pollux with `./models/pull.sh wan-remix` and `make gateway`.

### Wan 2.2 Animate 14B and Animate 2 Distilled {#wan-animate}

In an admin chat, open **+ → Video → Image + motion video** and choose **Animate** or **Animate 2 Distilled**. Attach both files to the same message.

- Use a PNG or JPEG of the character. Pick a frame shape that keeps the character visible after a center crop.
- Add one MP4, MOV, WebM or AVI up to 50 MiB showing the motion. Choose a clip with one clearly visible person and a similar framing to the picture.
- Describe the animation. For example, “Animate the robot from the picture. Follow the wave in the clip and keep the camera still.”

**Animate 2 Distilled** uses the motion clip directly and encodes its first frame separately. It runs ten LCM steps. The five-second square test took about ten minutes on pollux.

For **Animate**, SDPose finds the body and hand positions and crops the face from the motion clip. Wan Animate uses those signals to animate the character. The scene may change. This mode does not replace a person in the original background. Output is a silent MP4 at 16 fps, up to five seconds. A five-second [test on pollux](../knowledge/video-tests.md#wan-22-on-pollux) took about four minutes. As with VACE, the last frame of a short clip is held to the next whole second.

On pollux, run `./models/pull.sh wan-animate` for Animate or `./models/pull.sh wan-animate-2` for Animate 2, then `make up` and `make gateway`. The two models share [encoders and a decoder](../reference/model-credits.md) and have separate Load and Unload buttons in the hub.

## Watching

A video in a reply plays in Binary Star's player rather than the browser's bare one (`gateway/open-webui/brand/video-player.js`, since 2026-12-16). Its box keeps the video's shape before it loads, so the chat doesn't jump, and shows the first frame. It plays inside the chat, also on an iPhone. While paused, the corner names the model that made it, with its size and length (`LTX-2.5 · 640 × 352 · 5.2 s`); videos made before 2026-12-16 show only the size and length.

- Tap or click the picture to play and pause. With a finger, drag sideways across it to scrub (the width is the whole clip, at most 10 s of a longer one).
- The ruler under it has a tick each second: tap or drag it to seek. The time shows to a tenth of a second.
- **Loop** (on by default), speed (1×, 0.5×, 0.25×, 2×), sound, **Save** and full screen. The browser remembers loop, sound and speed. On a phone, **Save** opens the share sheet, where **Save Video** puts it in Photos; elsewhere it downloads a file named after the chat (`fox-on-green-hill-video-01.mp4`). Full screen keeps these controls and turns a phone sideways for a wide video; an iPhone, which has no full screen for a web page, uses its own player.
- On a computer: previous and next frame (16 a second on Wan 14B, 24 on the others), a double click for full screen, and keys while the player has focus: Space or K play and pause, left and right go a second, comma and period a frame, Home and End, M sound, F full screen, L loop.
- One video plays at a time, and a video scrolled out of view pauses.

## MiniMax H3 Singularity V3 × 10ErosMax {#singularity}

In an admin chat, choose **+ → Video → Video with sound → MiniMax H3 Singularity V3 × 10ErosMax**. Describe a scene or attach up to four pictures to guide the subject’s appearance. For example, attach a picture of a toy boat and ask “Show the boat from `<Picture 1>` bobbing on a lake, with the sound of small waves.” Ref2VA can move the camera or change the setting from the first frame. To start on the exact picture, use H3 Flash.

You can also attach one MP4, MOV, WebM or AVI clip and one audio file (WAV, MP3, M4A, FLAC or Ogg), each up to 50 MiB. The gateway uses the first two seconds of the clip and up to five seconds of separate audio, each capped at the output duration. It scales the clip to fit within 320×320, samples at 24 fps and keeps its soundtrack. Separate audio adds another reference. The model generates a new soundtrack. For an edit that follows the motion of a clip, choose VACE.

This preset accepts up to five seconds at any of the five menu sizes, with stereo sound. It uses the [TurboFusion INT8 checkpoint](../reference/model-credits.md#video-and-music) with the eight-step adapter already included. It shares the H3 encoder and decoders. A [five-second square clip with mixed references](../knowledge/video-tests.md#mixed-references) took 3 min 46 s on pollux. Flash remains the faster choice for text alone.

**Resolution in chat.** Choose **Wide** for 640×352. Asking for 720p or 1080p in the prompt still leaves Singularity within the five menu sizes. The [higher-resolution tests](../knowledge/video-tests.md#singularity-hd) used a separate engine process on pollux. They cover native HD and Full HD for short clips and a five-second 864×480 clip upscaled to 1080p. The chat menu has no upscaling option.

Check the [H3 license](#models-and-licenses) before running `./models/pull.sh video-singularity` on pollux. It verifies the checkpoint’s SHA-256 and downloads about 21 GB if Flash is present. Then run `make gateway`. On an existing installation this adds the option once to the admin video connection if it still has no access grants. Pollux reserves [55 GiB](../architecture/memory.md#pollux) while Singularity is loaded.

## MiniMax H3 with HMNSFW V3

Choose **+** → **Video** → **Video with sound** → **MiniMax H3 NSFW** and ask for the length explicitly, for example “Make a 30-second video of waves breaking below a lighthouse at sunrise, with the camera still and the sound of surf.” Allow [about 40 minutes for 30 s](../knowledge/video-tests.md#longer-h3-clips). If you leave out the length, the default is 5 s.

For 6–30 s, the gateway divides the request into clips of at most 5 s. It reuses the prompt and takes the first frame after each cut as the starting picture for the next clip. A 30 s request produces one MP4 from six clips. The progress bar counts all 48 sampling steps. The gateway blends 100 ms of sound at each join. Motion can change at a cut and speech can restart, so one continuous action and ambient sound work best.

Open WebUI waits up to an hour for a video (`VIDEO_GENERATION_TIMEOUT` in `gateway/compose.yaml`). Leave the model loaded until the video appears. If a clip fails, the job fails and the gateway discards the intermediate clips.

Run `./models/pull.sh video-nsfw` on pollux after checking the H3 license below. This downloads about 22 GB if you already have H3 Flash. It also fetches the shared text encoder and decoders if needed. The script checks the [HMNSFW V3 file](https://huggingface.co/Sentinel7/h3/blob/main/2834417/3446189/README.md) against its SHA-256 and hard-links both adapters into the directory that `sd-server` reads.

The **MiniMax H3 NSFW** option (`minimax-h3-nsfw`) takes [about 5.5 minutes for 5 s](../knowledge/video-tests.md#full-h3-with-hmnsfw-v3). It uses the full H3 FL2VA model at Q4_K_M because the LoRA targets attention weights that Flash splits into smaller matrices. The gateway applies HMNSFW V3 at 0.8 and the official eight-step Turbo adapter at 1.0 on each request. No trigger word is needed. The ordinary `minimax-h3` keeps its four-step Flash setup.

Open WebUI grants access per connection. The separate `binarystar-video-nsfw` connection has no grants, so only admins can select it, even when a group has Video permission.

## Models and licenses

See [video model credits](../reference/model-credits.md#video-and-music) for the original releases, distilled checkpoints and adapters.

**License.** MiniMax H3's license (the MiniMax H3 Community License) covers use only outside its "Excluded Territories": the United States, the European Union, the United Kingdom and South Korea. In those it grants no right to use the model or what it makes, even privately; MiniMax offers separate licenses.

Check where you are before running `pull.sh video`, `pull.sh video-nsfw` or `pull.sh video-singularity`. Organizations making over $20M a year need MiniMax's written permission, and a commercial product must show "MiniMax H3". LTX-2.5 is under the LTX-2.x Community License, which has no such country list (only the usual sanctions clause): free to use, also commercially, for organizations making under $10M a year; larger ones need a paid license from Lightricks.

- `minimax-h3`: HyperFlow H3 Flash (VideoRebirthAI), H3 pruned to 14B and distilled to 4 steps, at Q8_0, with H3's own text encoder (Qwen3-VL 32B cut to 50 layers, Q4_K_M from leejet), the Sol video decoder (faster than H3's own) and H3's audio decoder. It makes picture and stereo sound together at 24 fps. Files: `./models/pull.sh video` (~37 GB). It holds about 33 GiB while loaded (the text encoder stays loaded between videos), needs 46 GiB at its peak ([Sharing memory](../architecture/memory.md)), unloads after 15 idle minutes, and has **Load** and **Unload** buttons on the hub.
- `ltx-2.5`: LTX-2.5 Distilled (Lightricks), 22B distilled to 8 steps, at Q8_0 (unsloth's copy of Lightricks' release), with LTX's own Gemma 4 12B text encoder (its text projection built in; `pull.sh` converts it to Q8_0), the "conv" video decoder (the default one is a diffusion decoder `sd-server` doesn't run) and the audio decoder. It also makes picture and stereo sound together at 24 fps (48 kHz). Files: `./models/pull.sh ltx` (~47 GB down, ~38 GB kept). It needs 44 GiB at its peak, and has the same timeout and hub buttons. It decodes the video a few frames at a time (`--temporal-tiling`), which LTX models cannot do without on pollux (see the [video tests](../knowledge/video-tests.md)), and stays at about 640x352's area (up to 480x480, the Size row's square). It replaced LTX-2.3 on 2026-12-14: as fast, and it follows the prompt more closely.

Open WebUI's video button speaks OpenAI's video API (create a job, check it, download the MP4), which `sd-server` does not: it has its own job API and makes AVI (MJPEG, with uncompressed sound on H3 and LTX), and this build has no FFmpeg for MP4. `gateway/videos.py`, the `videos` container started by `make gateway`, sits between them: it starts the job on `sd-server` through llama-swap, reports its progress, and turns the AVI into MP4 (H.264, with AAC when present) with the sound evened out (`loudnorm`; H3 makes quiet scenes very quiet and loud ones clip).

It also keeps each model's limits (size, and frame counts: LTX needs 8n+1), and before asking about a job it checks with llama-swap that the job's model is still loaded; otherwise asking would load that model again and end the other model's video. Only Open WebUI reaches it (no published port).

Users other than admins also need Open WebUI's Video permission (Admin → Users → Groups), off by default because one video takes pollux for minutes. Wan makes silent video. H3 and LTX include sound.

## Long videos

For clips up to 30 s in chat, see [MiniMax H3 with HMNSFW V3](#minimax-h3-with-hmnsfw-v3). The following experiment used a separate command-line workflow to make a minute of video. H3 makes up to about 15 s in one go, so a minute is made from clips: each new clip starts from the last 22 frames (0.9 s) of the one before (latent continuation with a mask, in a DGL script run by `sd-cli -M dgl`, after the continuation example in `stable-diffusion.cpp`'s DGL docs), with one prompt per clip telling the next part of the story. 14 clips at 640x352 made 60 s in 31 minutes (2.25 min per clip, each adding 4.25 s).

The story came out in order (a fox trotting, pouncing into snow, following a frozen creek, sitting at sunset, curling up at dusk), and the sound carried across every join without clicks. But it plays like an edited documentary, not one shot: about half the joins cut to a new framing even when every prompt asks for a continuous single shot with no cut (each prompt's new action pulls H3 toward a new shot), the first 3 frames after each join are a double exposure (dropping them leaves a clean cut), and the fox's fur and the light drift a little over the minute.

Neither of two changes made the joins smoother (scene-change score at the joins, ffmpeg's measure, averaged 0.30 for the first video): a 39-frame overlap (1.6 s) scored 0.31 and made 51 s in 30.5 minutes, and 8 steps instead of 4 for the follow-on clips scored 0.38 in 54.5 minutes, with fainter double exposures.

[Compare video quality and speed](../knowledge/video-tests.md).
