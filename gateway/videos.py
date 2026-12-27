#!/usr/bin/env python3
"""Video for the chat page: OpenAI's video API (/v1/videos) for stable-diffusion.cpp and ComfyUI.

Open WebUI's video button (+ -> Video) speaks OpenAI's video API: create a job with POST /v1/videos,
check GET /v1/videos/{id} until it is done, then download GET /v1/videos/{id}/content. pollux's model
server runs MiniMax H3 Flash, full H3 with HMNSFW V3, Singularity Ref2VA, LTX-2.5 and Wan 2.2 with sd-server (llm/config/pollux.yaml,
README "Video"). sd-server has its own job API (/sdcpp/v1/vid_gen) and makes
AVI with uncompressed sound (silent on Wan). This turns one into the other and makes the AVI an MP4 that browsers
play, with the sound evened out (H3 makes quiet scenes very quiet and loud ones clip).

Wan Animate and Animate 2 use ComfyUI on the same box. Only the original uses SDPose.
Runs as "videos" in gateway/compose.yaml, reached only by Open WebUI (no published port). Standard
library and ffmpeg only.
"""
import base64
import email.parser
import email.policy
import http.server
import json
import math
import os
import secrets
import socketserver
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LLM = os.environ.get("LLM_URL", "http://host.docker.internal:8080").rstrip("/")
PORT = int(os.environ.get("PORT", "8000"))

# What a request may ask for. Time grows faster than length or size (pollux, README "Video"): with H3,
# 5 s at 640x352 takes ~2.5 min, 5 s at 864x480 ~6 min. Bigger videos are limited to 5 s.
# LTX-2.5 stays at about 640x352's area: larger sizes hung pollux's GPU while
# decoding LTX-2.3 (768x512). SMALL_AREA holds the shapes of the chat page's Size row (brand/image-size.js:
# 640x352, 352x640, 480x480, 576x384, 384x576), the largest 480x480; LTX-2.5 decodes each of them.
# frames: how many frames a length takes (H3 rounds the count itself; LTX needs 8n+1).
SMALL_AREA = 480 * 480
MENU_SIZES = {(640, 352), (352, 640), (480, 480), (576, 384), (384, 576)}
SINGULARITY = "minimax-h3-singularity"
MODELS = {
    "minimax-h3": {"max_area": 864 * 480, "frames": lambda s: s * 24},
    # Ref2VA takes pictures, a clip and audio as references. TurboFusion is baked in.
    SINGULARITY: {"max_area": SMALL_AREA, "max_seconds": 5, "frames": lambda s: s * 24},
    # Full H3: render at most 5 s at a time, continuing from a frame of the previous clip.
    "minimax-h3-nsfw": {
        "max_area": SMALL_AREA, "max_seconds": 30, "clip_seconds": 5, "frames": lambda s: s * 24,
        "lora": [
            {"path": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", "multiplier": 1.0},
            {"path": "HMNSFW-Extreme-Realism.safetensors", "multiplier": 0.8},
        ],
    },
    "ltx-2.5": {"max_area": SMALL_AREA, "frames": lambda s: s * 24 + 1},
}
DEFAULT_MODEL = "minimax-h3"
DEFAULT_SIZE, DEFAULT_SECONDS = (640, 352), 5
MAX_SECONDS, MAX_SECONDS_LARGE = 10, 5
FPS = 24

# Wan 2.2: the 5B checkpoint accepts text or first/last frames. A14B has separate
# checkpoints for text, image pairs and VACE references, each with two experts.
WAN = "wan-2.2"
TEXT, IMAGE, VIDEO = (f"{WAN}-{mode}" for mode in ("t2v", "i2v", "v2v"))
ANIMATE = "wan-2.2-animate"
ANIMATE2 = "wan-2.2-animate-2"
ANIMATE_ENGINES = (ANIMATE, ANIMATE2)
REMIX = IMAGE + "-remix-3"
# Keep both Animate choices grouped under the picker's v2v prefix.
ANIMATE_PICK = VIDEO + "-animate"
ANIMATE2_PICK = VIDEO + "-animate-2"
WAN_ADMIN = {}


def adapters(high=None, low=None):
    return [{"path": name + ".safetensors", "multiplier": 1.0, "is_high_noise": stage}
            for name, stage in ((high, True), (low, False)) if name]


def wan_model(model, engine, label=None, extra=()):
    fps = 24 if engine == WAN else 16
    config = {"engine": engine, "max_area": SMALL_AREA, "max_seconds": 5,
              "fps": fps, "frames": lambda s: s * fps + 1}
    if engine in (TEXT, IMAGE, VIDEO):
        variant = "I2V" if engine == IMAGE else "T2V-v1.1"
        stem = f"Wan2.2-Lightning_{variant}-A14B-4steps-lora_"
        config["lora"] = adapters(stem + "HIGH_fp16", stem + "LOW_fp16")
    if extra:
        config.setdefault("lora", []).extend(extra)
    MODELS[model] = config
    if label:
        WAN_ADMIN[model] = f"Wan 2.2 {'5B' if engine == WAN else '14B'} · {label}"


wan_model(WAN, WAN)
wan_model(VIDEO, VIDEO)
wan_model(ANIMATE_PICK, ANIMATE, "Animate (image + motion video)")
wan_model(ANIMATE2_PICK, ANIMATE2, "Animate 2 Distilled (image + motion video)")
wan_model(REMIX, REMIX, "Remix 3.0 (image to video)")
wan_model(TEXT, TEXT, "Text · Lightning")
wan_model(IMAGE, IMAGE, "Image · Lightning")
wan_model(WAN + "-cowgirl", WAN, "Cowgirl", adapters(low="c0wg1rl.2_wan22"))
wan_model(WAN + "-oral", WAN, "Oral", adapters(low="wan2.2_bl0wj0b"))
wan_model(IMAGE + "-oral", IMAGE, "Image · Oral insertion",
          adapters("wan2.2-i2v-high-oral-insertion-v1.0", "wan2.2-i2v-low-oral-insertion-v1.0"))


def wan_pair(slug, name, high=None, low=None):
    # VACE-Fun extends the 14B text backbone. Keep text and video inputs
    # separate so a missing attachment never starts a text-only render.
    for engine, kind in ((VIDEO, "Video"), (TEXT, "Text")):
        wan_model(f"{engine}-{slug}", engine, f"{kind} · {name}", adapters(high, low))


wan_pair("nsfw", "NSFW", high="NSFW-22-H-e8")
wan_pair("innie", "Innie", low="Wan2.2-T2V-INNIE-LOW")
wan_pair("cumshot", "Cumshot", "wan2.2_highnoise_cumshot_v.1.0", "wan2.2_lownoise_cumshot_v1.0")
for slug, name in (("body", "Body Shots"), ("body-v2", "Body Shots v2"), ("doggy", "Doggy Style"),
                   ("hand", "Hand in Panties"), ("orgasm", "Orgasm")):
    version = " v2" if slug == "body-v2" else ""
    stem = f"Wan2.2{version} - T2V - {name.removesuffix(' v2')} "
    # The high-noise filename in this pair has two spaces before the dash.
    wan_pair(slug, name, stem + (" " if slug == "doggy" else "") + "- HIGH 14B", stem + "- LOW 14B")

JOBS = {}         # our id -> {"sd": sd-server job id, "created", "seconds", "size", "mp4", "error"}
LOCK = threading.Lock()
KEEP = 3600       # drop a video after an hour without a poll
OVERHANG = 4      # spare frames for the next starting frame and 100 ms of audio overlap


def sd(model, path, body=None, timeout=60):
    """A JSON request through llama-swap, which starts the model first if it isn't loaded.
    sd-server refuses requests whose Host is not localhost, so say localhost."""
    req = urllib.request.Request(f"{LLM}/upstream/{model}{path}", headers={"Host": "localhost"},
                                 data=json.dumps(body).encode() if body is not None else None)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def loaded(model):
    """Whether llama-swap still has the model running. Loading the other video model, or a picture
    model, takes its place and ends its jobs; asking that model about a job would load it again and
    end the other one's, back and forth."""
    with urllib.request.urlopen(f"{LLM}/running", timeout=10) as r:
        return any(m.get("model") == model and m.get("state") == "ready"
                   for m in json.load(r).get("running") or [])


def size_of(text, max_area):
    """'WxH' -> (w, h) within max_area, keeping the shape, in multiples of 32 (what both models take)."""
    try:
        w, h = (int(v) for v in str(text).lower().split("x"))
        assert w > 0 and h > 0
    except (ValueError, AssertionError):
        return DEFAULT_SIZE
    scale = min(1.0, math.sqrt(max_area / (w * h)))
    w, h = max(32, round(w * scale / 32) * 32), max(32, round(h * scale / 32) * 32)
    # Rounding both sides up can put a custom size over the measured memory limit.
    if w * h > max_area:
        if w >= h:
            w = max_area // h // 32 * 32
        else:
            h = max_area // w // 32 * 32
    return w, h


def seconds_of(text, size, limit=MAX_SECONDS):
    try:
        s = int(float(text))
    except (TypeError, ValueError, OverflowError):
        s = DEFAULT_SECONDS
    if size[0] * size[1] > SMALL_AREA:
        limit = min(limit, MAX_SECONDS_LARGE)
    return max(1, min(s, limit))


def clip_lengths(seconds, limit):
    """Balance the parts so a 6 s video is 3 + 3, without a 1 s tail."""
    count = math.ceil(seconds / limit)
    length, extra = divmod(seconds, count)
    return [length + (i < extra) for i in range(count)]


def next_frame(avi, seconds):
    """The frame immediately after the last one we keep becomes the next clip's first frame."""
    png = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-an",
                          "-vf", f"select=eq(n\\,{seconds * FPS})", "-frames:v", "1",
                          "-c:v", "png", "-f", "image2pipe", "pipe:1"],
                         input=avi, stdout=subprocess.PIPE, check=True, timeout=60).stdout
    if not png:
        raise ValueError("H3 returned too few frames to continue the video")
    return "data:image/png;base64," + base64.b64encode(png).decode()


def control_frames(source, w, h, seconds, *, raw=False):
    """Sample a bounded sequence for VACE or Animate. Keep seekable input and JPEGs on tmpfs."""
    if not isinstance(source, bytes) or not source or len(source) > 50 * 1024 * 1024:
        raise ValueError("Attach one video up to 50 MiB for Wan 2.2 video to video.")
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "input"
        src.write_bytes(source)
        try:
            subprocess.run(["ffmpeg", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file",
                            "-format_whitelist", "mov,matroska,webm,avi", "-i", str(src), "-map", "0:V:0",
                            "-vf", f"fps=16,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
                            "-frames:v", str(seconds * 16), "-q:v", "3", f"{d}/%03d.jpg"],
                           check=True, timeout=60)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            raise ValueError("Cannot read the video. Attach an MP4, MOV, WebM or AVI clip.") from e
        frames = [f.read_bytes() for f in sorted(Path(d).glob("*.jpg"))]
    if not raw:
        frames = ["data:image/jpeg;base64," + base64.b64encode(frame).decode() for frame in frames]
    if len(frames) < 2:
        raise ValueError("Attach a video with at least two frames.")
    # Wan takes 4n+1 frames. Hold the last frame for the fractional second.
    count = math.ceil(len(frames) / 16) * 16 + 1
    return frames + [frames[-1]] * (count - len(frames))


def h3_media(source, seconds, *, audio=False):
    """Convert a bounded reference to the native sd-server decoder's WAV or MJPEG AVI."""
    kind = "audio" if audio else "video"
    if not isinstance(source, bytes) or not source or len(source) > 50 * 1024 * 1024:
        raise ValueError(f"Attach one {kind} reference up to 50 MiB.")
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "input"
        src.write_bytes(source)
        # A pipe leaves RIFF lengths unknown, which sd-server rejects for both formats.
        dest = Path(d) / ("reference.wav" if audio else "reference.avi")
        # Bound the extra visual tokens in a mixed reference job on pollux.
        if not audio:
            seconds = min(seconds, 2)
        streams = (["-map", "0:a:0"] if audio else
                   ["-map", "0:V:0", "-map", "0:a:0?", "-vf",
                    "fps=24,scale=320:320:force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-c:v", "mjpeg", "-q:v", "3"])
        try:
            subprocess.run(["ffmpeg", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file",
                            "-format_whitelist", "mov,matroska,webm,avi,mp3,wav,flac,ogg", "-i", str(src),
                            "-t", str(seconds), *streams, "-ac", "2", "-ar", "32000", "-c:a", "pcm_s16le",
                            str(dest)], check=True, timeout=60)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            raise ValueError(f"Cannot read the {kind} reference.") from e
        mime = "audio/wav" if audio else "video/x-msvideo"
        return f"data:{mime};base64," + base64.b64encode(dest.read_bytes()).decode()


def to_mp4(clips, lengths, silent=False):
    """Join H3 clips on exact frame boundaries and smooth the sound across each cut."""
    with tempfile.TemporaryDirectory() as d:
        dst = os.path.join(d, "out.mp4")
        inputs, filters = [], []
        count = len(clips)
        for i, avi in enumerate(clips):
            src = os.path.join(d, f"{i}.avi")
            with open(src, "wb") as f:
                f.write(avi)
            inputs.extend(["-i", src])
            if count > 1:
                # Use the spare audio after the cut so crossfading never shortens the video.
                end = lengths[i] + (0.1 if i < count - 1 else 0)
                filters.append(f"[{i}:v]trim=end_frame={lengths[i] * FPS},setpts=PTS-STARTPTS[v{i}]")
                filters.append(f"[{i}:a]apad,atrim=end={end},asetpts=PTS-STARTPTS[a{i}]")
        normalize = "loudnorm=I=-18:TP=-1.5:LRA=11"
        if count > 1:
            filters.append("".join(f"[v{i}]" for i in range(count)) + f"concat=n={count}:v=1:a=0[v]")
            filters.append("".join(f"[a{i}]" for i in range(count)) +
                           f"acrossfade=n={count}:d=0.1,{normalize}[a]")
            inputs.extend(["-filter_complex", ";".join(filters), "-map", "[v]", "-map", "[a]"])
        elif silent:
            inputs.extend(["-an", "-t", str(lengths[0])])
        else:
            inputs.extend(["-af", normalize])
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *inputs,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                        "-movflags", "+faststart", dst], check=True, timeout=300)
        with open(dst, "rb") as f:
            return f.read()


def animate_workflow(engine, prompt, picture, motion, w, h, length):
    """Animate uses SDPose and face crops. Animate 2 conditions on the clip itself."""
    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}

    second = engine == ANIMATE2
    graph = {
        "picture": node("LoadImage", image=picture),
        "motion": node("LoadVideo", file=motion),
        "frames": node("GetVideoComponents", video=["motion", 0]),
        "vision": node("CLIPVisionLoader", clip_name="clip_vision_h.safetensors"),
        "appearance": node("CLIPVisionEncode", clip_vision=["vision", 0], image=["picture", 0],
                           crop="none" if second else "center"),
        "text": node("CLIPLoader", clip_name="umt5_xxl_int8_convrot.safetensors", type="wan"),
        "positive": node("CLIPTextEncode", clip=["text", 0], text=prompt),
        "negative": node("ConditioningZeroOut", conditioning=["positive", 0]),
        "vae": node("VAELoader", vae_name="Wan2.1_VAE.safetensors"),
        "shift": node("ModelSamplingSD3", model=["cache" if second else "distill", 0], shift=5.0),
        "sample": node("KSampler", model=["shift", 0], positive=["animate", 0], negative=["animate", 1],
                       latent_image=["animate", 2], seed=secrets.randbits(48), steps=10 if second else 4, cfg=1.0,
                       sampler_name="lcm" if second else "euler", scheduler="simple", denoise=1.0),
        "trim": node("TrimVideoLatent", samples=["sample", 0], trim_amount=["animate", 3]),
        "decode": node("VAEDecodeTiled", samples=["trim", 0], vae=["vae", 0], tile_size=512,
                       overlap=64, temporal_size=32, temporal_overlap=8),
        "movie": node("CreateVideo", images=["decode", 0], fps=16.0),
        "save": node("SaveVideo", video=["movie", 0], filename_prefix=secrets.token_hex(16), format="mp4", codec="auto"),
    }
    inputs = dict(positive=["positive", 0], negative=["negative", 0], vae=["vae", 0],
                  reference_image=["picture", 0], clip_vision_output=["appearance", 0],
                  width=w, height=h, length=length, batch_size=1, video_frame_offset=0)
    if second:
        graph.update({
            "first": node("ImageFromBatch", image=["frames", 0], batch_index=0, length=1),
            "drive": node("CLIPVisionEncode", clip_vision=["vision", 0], image=["first", 0], crop="none"),
            "animate": node("WanAnimate2ToVideo", **inputs, pose_video=["frames", 0],
                            positive_pose=["positive", 0], clip_vision_output_pose=["drive", 0],
                            pose_strength=1.0, pose_start_percent=0.0, pose_end_percent=1.0,
                            reference_image_strength=1.0),
            "wan": node("UNETLoader", unet_name="wan_animate_2_distill_int8_convrot.safetensors",
                        weight_dtype="default"),
            "cache": node("WanAnimate2Cache", model=["wan", 0], device="gpu", dtype="int8"),
        })
    else:
        graph.update({
            "pose": node("CheckpointLoaderSimple", ckpt_name="sdpose_wholebody_fp16.safetensors"),
            "points": node("SDPoseKeypointExtractor", model=["pose", 0], vae=["pose", 2],
                           image=["frames", 0], batch_size=4),
            "body": node("SDPoseDrawKeypoints", keypoints=["points", 0], draw_body=True, draw_hands=True,
                         draw_face=False, draw_feet=False, draw_head=True, stick_width=3,
                         face_point_size=2, score_threshold=0.3),
            "boxes": node("SDPoseFaceBBoxes", keypoints=["points", 0], scale=1.5, force_square=True),
            "faces": node("CropByBBoxes", image=["frames", 0], bboxes=["boxes", 0], output_width=512,
                          output_height=512, padding=0, keep_aspect="pad"),
            "animate": node("WanAnimateToVideo", **inputs, pose_video=["body", 0], face_video=["faces", 0],
                            continue_motion_max_frames=5),
            "wan": node("UNETLoader", unet_name="wan2.2_animate_14B_int8_convrot.safetensors", weight_dtype="default"),
            "distill": node("LoraLoaderModelOnly", model=["wan", 0], strength_model=1.0,
                            lora_name="lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank64_bf16.safetensors"),
        })
    return graph


def animate_upload(engine, data, suffix):
    """Give each job private, unpredictable filenames in the engine's RAM-backed input folder."""
    name = secrets.token_hex(16) + suffix
    boundary = secrets.token_hex(16)
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n').encode()
    req = urllib.request.Request(f"{LLM}/upstream/{engine}/upload/image",
                                 data=head + data + f"\r\n--{boundary}--\r\n".encode(),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["name"]


def animate_start(engine, prompt, image, frames, w, h):
    # Normalize the still and strip metadata. Only the bounded, resampled frames
    # go to ComfyUI. Never let LoadVideo decode an unbounded user upload.
    try:
        picture = subprocess.run(["ffmpeg", "-loglevel", "error", "-protocol_whitelist", "pipe",
                                  "-f", "image2pipe", "-i", "pipe:0", "-vf",
                                  f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
                                  "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "pipe:1"],
                                 input=image, stdout=subprocess.PIPE, check=True, timeout=60).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise ValueError("Cannot read the character image. Attach a PNG or JPEG.") from e
    if not picture:
        raise ValueError("Attach a readable character image.")
    movie = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "mjpeg", "-r", "16", "-i", "pipe:0",
                            "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p",
                            "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"],
                           input=b"".join(frames), stdout=subprocess.PIPE, check=True, timeout=60).stdout
    graph = animate_workflow(engine, prompt, animate_upload(engine, picture, ".png"),
                             animate_upload(engine, movie, ".mp4"), w, h, len(frames))
    return sd(engine, "/prompt", {"prompt": graph}, timeout=300)["prompt_id"]


def animate_poll(vid, job):
    key = job["sd"]
    result = sd(job["engine"], f"/history/{key}").get(key)
    if not result:
        return 200, describe(vid, "in_progress", 0, stage="animating")
    try:
        if result["status"]["status_str"] != "success":
            raise ValueError("Wan Animate failed. Check the character image and motion clip.")
        item = result["outputs"]["save"]["images"][0]
        query = urllib.parse.urlencode({"filename": item["filename"], "subfolder": item["subfolder"], "type": "output"})
        with urllib.request.urlopen(f"{LLM}/upstream/{job['engine']}/view?{query}", timeout=90) as response:
            job["mp4"] = to_mp4([response.read()], job["lengths"], silent=True)
        return 200, describe(vid, "completed", 100)
    except Exception as e:
        job["error"] = f"Could not finish the animation. {e}"
        return 200, describe(vid, "failed", 100, job["error"])


def parse_form(headers, body):
    """Preserve repeated input_reference files in the order Open WebUI sends them."""
    ctype = headers.get("Content-Type") or ""
    if ctype.startswith("application/json"):
        fields = json.loads(body or b"{}")
        if not isinstance(fields, dict) or "pictures" in fields:
            raise ValueError("Use multipart uploads for pictures.")
        return fields
    msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body)
    out = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        value = data if part.get_filename() else data.decode("utf-8", "replace")
        if name == "input_reference":
            out.setdefault("pictures", []).append((value, part.get_content_type()))
        elif name in out or name == "pictures":
            raise ValueError("Send each field once, except reference pictures.")
        else:
            out[name] = value
    return out


def create(form):
    prompt = str(form.get("prompt") or "").strip()
    if not prompt:
        return 400, {"error": {"message": "prompt is required"}}
    model = str(form.get("model") or DEFAULT_MODEL)
    if model not in MODELS:
        return 400, {"error": {"message": f"unknown video model {model}"}}
    config = MODELS[model]
    engine = config.get("engine", model)
    source = form.get("input_video")
    audio = form.get("input_audio")
    pictures = form.get("pictures", [])
    if "input_reference" in form:
        pictures = [(form["input_reference"], form.get("input_reference_type"))]
    limit = {SINGULARITY: 4, VIDEO: 1, ANIMATE: 1, ANIMATE2: 1, TEXT: 0}.get(engine, 2)
    if len(pictures) > limit:
        message = {0: "Choose an image preset for pictures.", 1: "Attach just one picture."}.get(
            limit, f"This model accepts at most {limit} pictures.")
        return 400, {"error": {"message": message}}
    if any(not isinstance(data, bytes) or not data for data, _ in pictures):
        return 400, {"error": {"message": "Attach a PNG or JPEG as the reference picture."}}
    image = pictures[0][0] if pictures else None
    if engine == VIDEO and not image and source is None:
        return 400, {"error": {"message": "Attach a reference picture, a source video or both for VACE."}}
    if audio is not None and engine != SINGULARITY:
        return 400, {"error": {"message": "Choose Singularity to use reference audio."}}
    if engine == SINGULARITY and "<lora:" in prompt.lower():
        return 400, {"error": {"message": "Singularity already includes TurboFusion. Remove extra LoRAs."}}
    if engine.startswith(WAN) and "<lora:" in prompt.lower():
        return 400, {"error": {"message": "Choose the adapter in the Video menu."}}
    if source is not None and engine not in (SINGULARITY, VIDEO, *ANIMATE_ENGINES):
        return 400, {"error": {"message": "Choose Wan video to video, Animate or Singularity for a clip."}}
    if engine in (IMAGE, REMIX, *ANIMATE_ENGINES) and not image:
        message = ("Attach one character picture and one motion video for Wan Animate." if engine in ANIMATE_ENGINES
                   else "Attach a starting image for this Wan 2.2 model.")
        return 400, {"error": {"message": message}}
    w, h = size_of(form.get("size"), config["max_area"])
    if (engine.startswith(WAN) or engine == SINGULARITY) and (w, h) not in MENU_SIZES:
        w, h = DEFAULT_SIZE
    seconds = seconds_of(form.get("seconds"), (w, h), config.get("max_seconds", MAX_SECONDS))
    frames = None
    if engine in ANIMATE_ENGINES or (engine == VIDEO and source is not None):
        try:
            frames = control_frames(source, w, h, seconds, raw=engine in ANIMATE_ENGINES)
        except ValueError as e:
            return 400, {"error": {"message": str(e)}}
        seconds = (len(frames) - 1) // 16
    lengths = clip_lengths(seconds, config.get("clip_seconds", seconds))
    body = end_image = None
    if engine in ANIMATE_ENGINES:
        try:
            job_id = animate_start(engine, prompt, image, frames, w, h)
        except ValueError as e:
            return 400, {"error": {"message": str(e)}}
    else:
        body = {"prompt": prompt, "width": w, "height": h, "video_frames": config["frames"](lengths[0]),
                "fps": config.get("fps", FPS), "seed": -1, "output_format": "avi"}
        if engine == VIDEO:
            body["vace_strength"] = 1.0
            if frames:
                body["control_frames"] = frames
        if len(lengths) > 1:
            body["video_frames"] += OVERHANG
        if "lora" in config:
            body["lora"] = config["lora"]
        urls = [f"data:{mime or 'image/png'};base64," + base64.b64encode(data).decode()
                for data, mime in pictures]
        if engine == SINGULARITY:
            if urls:
                body["ref_images"] = urls
            try:
                if source is not None:
                    body["ref_videos"] = [h3_media(source, seconds)]
                if audio is not None:
                    body["ref_audios"] = [h3_media(audio, seconds, audio=True)]
            except ValueError as e:
                return 400, {"error": {"message": str(e)}}
        elif urls:
            # VACE treats init_image as a reference, the other engines as frame one.
            body["init_image"] = urls[0]
            if len(urls) == 2:
                if len(lengths) == 1:
                    body["end_image"] = urls[1]
                else:
                    end_image = urls[1]
        job = sd(engine, "/sdcpp/v1/vid_gen", body, timeout=300)  # waits while llama-swap loads the model
        job_id = job["id"]
    vid = "video_" + job_id.removeprefix("job_")
    with LOCK:
        JOBS[vid] = {"sd": job_id, "model": model, "engine": engine, "created": int(time.time()), "seconds": seconds,
                     "lengths": lengths, "clips": [], "end_image": end_image, "body": body if len(lengths) > 1 else None,
                     "lock": threading.Lock(), "last": time.monotonic(),
                     "size": f"{w}x{h}", "mp4": None, "error": None}
    return 200, describe(vid, "queued", 0)


def describe(vid, status, progress, error=None, **stage):
    """A job as OpenAI's API gives it. Beside it, sd-server's stage and, while it samples, its step and
    steps, which the chat page's progress bar reads (gateway/open-webui/progress.py)."""
    j = JOBS[vid]
    out = {"id": vid, "object": "video", "model": j["model"], "status": status, "progress": progress,
           "created_at": j["created"], "seconds": str(j["seconds"]), "size": j["size"], **stage}
    if error:
        out["error"] = {"message": error}
    return out


def check(vid):
    with LOCK:
        j = JOBS.get(vid)
        if j:
            j["last"] = time.monotonic()
    if not j:
        return 404, {"error": {"message": f"no video {vid}"}}
    # Two polls for the same completed clip must never launch two continuations.
    with j["lock"]:
        try:
            return poll_clip(vid, j)
        finally:
            if j["mp4"] or j["error"]:
                j["clips"].clear()
                j["body"] = j["end_image"] = None


def poll_clip(vid, j):
    if j["mp4"]:
        return 200, describe(vid, "completed", 100)
    if j["error"]:
        return 200, describe(vid, "failed", 100, j["error"])
    index, count = len(j["clips"]), len(j["lengths"])
    if not loaded(j["engine"]):
        j["error"] = (f"{j['model']} was unloaded before the video was done: another video or picture "
                      "model took its place on pollux. Make one video at a time.")
        return 200, describe(vid, "failed", 100, j["error"])
    if j["engine"] in ANIMATE_ENGINES:
        return animate_poll(vid, j)
    job = sd(j["engine"], f"/sdcpp/v1/jobs/{j['sd']}")
    status = job.get("status")
    if status == "completed":
        try:
            avi = base64.b64decode(job["result"]["b64_json"])
            j["clips"].append(avi)
            if index + 1 < count:
                body = j["body"]
                body["init_image"] = next_frame(avi, j["lengths"][index])
                body["video_frames"] = j["lengths"][index + 1] * FPS + OVERHANG
                if index + 2 == count and j["end_image"]:
                    body["video_frames"] -= OVERHANG  # keep the endpoint inside the final cut
                    body["end_image"] = j["end_image"]
                j["sd"] = sd(j["engine"], "/sdcpp/v1/vid_gen", body, timeout=300)["id"]
                return clip_progress(vid, index + 1, count, 0)
            j["mp4"] = to_mp4(j["clips"], j["lengths"], silent=j["engine"].startswith(WAN))
            return 200, describe(vid, "completed", 100)
        except Exception as e:
            j["error"] = f"could not process video clip {index + 1} of {count}: {e}"
    elif status in ("failed", "cancelled"):
        err = job.get("error")
        j["error"] = (err.get("message") if isinstance(err, dict) else err) or f"the video job {status}"
    if j["error"]:
        return 200, describe(vid, "failed", 100, j["error"])
    # Progress: sampling is most of the time; count it as 0-90%, and the decoding after it as the rest.
    p = job.get("progress") or {}
    stage, done, total = p.get("stage"), p.get("completed"), p.get("total")
    # A14B reports two two-step samplers, with the low-noise model loading
    # between them. Keep the first two steps when that second sampler starts.
    if j["engine"] in (VIDEO, IMAGE, TEXT, REMIX):
        if stage == "loading" and j.get("sampled"):
            j["second_expert"] = True
            stage, done = "sampling", 0
        if stage == "sampling":
            j["sampled"] = True
            done, total = (done or 0) + (2 if j.get("second_expert") else 0), 4
    if count > 1:
        # Keep the chat's time estimate running across the intermediate decodes and loads.
        if stage not in ("vae_decode", "audio_decode", "encoding"):
            return clip_progress(vid, index, count, (done or 0) if stage == "sampling" else 0)
        if index + 1 < count:
            return clip_progress(vid, index + 1, count, 0)
    pct = 0
    if stage == "sampling" and total:
        pct = int(90 * (done or 0) / total)
    elif stage in ("vae_decode", "audio_decode", "encoding"):
        pct = 95
    return 200, describe(vid, "queued" if status == "queued" else "in_progress", pct,
                         stage=stage, step=done, steps=total)


def clip_progress(vid, index, count, done):
    steps = 8  # full H3 with Turbo (llm/config/pollux.yaml)
    step = index * steps + done
    return 200, describe(vid, "in_progress", int(95 * step / (count * steps)),
                         stage="sampling", step=step, steps=count * steps)


def tidy():
    while True:
        time.sleep(300)
        with LOCK:
            for vid in [v for v, j in JOBS.items() if time.monotonic() - j["last"] > KEEP]:
                del JOBS[vid]


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/content" in self.path or self.command == "POST":
            print(f"{self.command} {self.path} {args[1] if len(args) > 1 else ''}", flush=True)

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parts = self.path.split("?")[0].strip("/").split("/")
        try:
            if parts == ["v1", "models"]:
                return self.send(200, {"object": "list", "data": [
                    {"id": m, "object": "model", "owned_by": "binarystar", "video": True} for m in MODELS]})
            if len(parts) == 3 and parts[:2] == ["v1", "videos"]:
                return self.send(*check(parts[2]))
            if len(parts) == 4 and parts[:2] == ["v1", "videos"] and parts[3] == "content":
                j = JOBS.get(parts[2])
                if not j or not j["mp4"]:
                    return self.send(404, {"error": {"message": "the video is not ready"}})
                self.send(200, j["mp4"], "video/mp4")
                with LOCK:            # Open WebUI fetches it once; keep no copy (README, "Temporary chats")
                    JOBS.pop(parts[2], None)
                return
            self.send(404, {"error": {"message": "not found"}})
        except Exception as e:
            self.send(502, {"error": {"message": str(e)}})

    def do_POST(self):
        if self.path.split("?")[0].rstrip("/") != "/v1/videos":
            return self.send(404, {"error": {"message": "not found"}})
        try:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send(*create(parse_form(self.headers, body)))
        except ValueError as e:
            self.send(400, {"error": {"message": str(e)}})
        except urllib.error.HTTPError as e:
            self.send(502, {"error": {"message": f"model server: {e.code} {e.read()[:300].decode('utf-8', 'replace')}"}})
        except Exception as e:
            self.send(502, {"error": {"message": str(e)}})


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    threading.Thread(target=tidy, daemon=True).start()
    print(f"videos on :{PORT}, models {', '.join(MODELS)} at {LLM}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
