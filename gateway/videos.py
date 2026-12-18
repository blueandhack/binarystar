#!/usr/bin/env python3
"""Video for the chat page: OpenAI's video API (/v1/videos) in front of stable-diffusion.cpp.

Open WebUI's video button (+ -> Video) speaks OpenAI's video API: create a job with POST /v1/videos,
check GET /v1/videos/{id} until it is done, then download GET /v1/videos/{id}/content. pollux's model
server runs MiniMax H3 Flash, full H3 with HMNSFW V3, and LTX-2.5 with sd-server (llm/config/pollux.yaml,
README "Video"). sd-server has its own job API (/sdcpp/v1/vid_gen) and makes
AVI with uncompressed sound. This turns one into the other and makes the AVI an MP4 that browsers
play, with the sound evened out (H3 makes quiet scenes very quiet and loud ones clip).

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
import socketserver
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

LLM = os.environ.get("LLM_URL", "http://host.docker.internal:8080").rstrip("/")
PORT = int(os.environ.get("PORT", "8000"))

# What a request may ask for. Time grows faster than length or size (pollux, README "Video"): with H3,
# 5 s at 640x352 takes ~2.5 min, 5 s at 864x480 ~6 min. Bigger videos are limited to 5 s.
# LTX-2.5 stays at about 640x352's area: larger sizes hung pollux's GPU while
# decoding LTX-2.3 (768x512). SMALL_AREA holds the shapes of the chat page's Size row (brand/image-size.js:
# 640x352, 352x640, 480x480, 576x384, 384x576), the largest 480x480; LTX-2.5 decodes each of them.
# frames: how many frames a length takes (H3 rounds the count itself; LTX needs 8n+1).
SMALL_AREA = 480 * 480
MODELS = {
    "minimax-h3": {"max_area": 864 * 480, "frames": lambda s: s * 24},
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

JOBS = {}         # our id -> {"sd": sd-server job id, "created", "seconds", "size", "mp4", "error"}
LOCK = threading.Lock()
KEEP = 3600       # drop a video after an hour without a poll
OVERHANG = 4      # spare frames for the next starting frame and 100 ms of audio overlap


def sd(model, path, body=None, timeout=60):
    """A request to sd-server through llama-swap, which starts the model first if it isn't loaded.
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


def to_mp4(clips, lengths):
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
        else:
            inputs.extend(["-af", normalize])
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *inputs,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                        "-movflags", "+faststart", dst], check=True, timeout=300)
        with open(dst, "rb") as f:
            return f.read()


def parse_form(headers, body):
    """multipart/form-data (what Open WebUI sends) or JSON -> {name: str or bytes}."""
    ctype = headers.get("Content-Type") or ""
    if ctype.startswith("application/json"):
        return json.loads(body or b"{}")
    msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body)
    out = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        out[name] = data if part.get_filename() else data.decode("utf-8", "replace")
        if part.get_filename():
            out[name + "_type"] = part.get_content_type()
    return out


def create(form):
    prompt = str(form.get("prompt") or "").strip()
    if not prompt:
        return 400, {"error": {"message": "prompt is required"}}
    model = str(form.get("model") or DEFAULT_MODEL)
    if model not in MODELS:
        return 400, {"error": {"message": f"unknown video model {model}; this offers {', '.join(MODELS)}"}}
    config = MODELS[model]
    w, h = size_of(form.get("size"), config["max_area"])
    seconds = seconds_of(form.get("seconds"), (w, h), config.get("max_seconds", MAX_SECONDS))
    lengths = clip_lengths(seconds, config.get("clip_seconds", seconds))
    body = {"prompt": prompt, "width": w, "height": h, "video_frames": config["frames"](lengths[0]),
            "fps": FPS, "seed": -1, "output_format": "avi"}
    if len(lengths) > 1:
        body["video_frames"] += OVERHANG
    if "lora" in config:
        body["lora"] = config["lora"]
    image = form.get("input_reference")
    if isinstance(image, (bytes, bytearray)) and image:     # a starting picture: image to video
        body["init_image"] = f"data:{form.get('input_reference_type') or 'image/png'};base64," + \
            base64.b64encode(image).decode()
    job = sd(model, "/sdcpp/v1/vid_gen", body, timeout=300)  # waits while llama-swap loads the model
    vid = "video_" + job["id"].removeprefix("job_")
    with LOCK:
        JOBS[vid] = {"sd": job["id"], "model": model, "created": int(time.time()), "seconds": seconds,
                     "lengths": lengths, "clips": [], "body": body if len(lengths) > 1 else None,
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
                j["body"] = None


def poll_clip(vid, j):
    if j["mp4"]:
        return 200, describe(vid, "completed", 100)
    if j["error"]:
        return 200, describe(vid, "failed", 100, j["error"])
    index, count = len(j["clips"]), len(j["lengths"])
    if not loaded(j["model"]):
        j["error"] = (f"{j['model']} was unloaded before the video was done: another video or picture "
                      "model took its place on pollux. Make one video at a time.")
        return 200, describe(vid, "failed", 100, j["error"])
    job = sd(j["model"], f"/sdcpp/v1/jobs/{j['sd']}")
    status = job.get("status")
    if status == "completed":
        try:
            avi = base64.b64decode(job["result"]["b64_json"])
            j["clips"].append(avi)
            if index + 1 < count:
                body = j["body"]
                body["init_image"] = next_frame(avi, j["lengths"][index])
                body["video_frames"] = j["lengths"][index + 1] * FPS + OVERHANG
                j["sd"] = sd(j["model"], "/sdcpp/v1/vid_gen", body, timeout=300)["id"]
                return clip_progress(vid, index + 1, count, 0)
            j["mp4"] = to_mp4(j["clips"], j["lengths"])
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
