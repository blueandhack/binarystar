#!/usr/bin/env python3
"""Video for the chat page: OpenAI's video API (/v1/videos) in front of stable-diffusion.cpp.

Open WebUI's video button (+ -> Video) speaks OpenAI's video API: create a job with POST /v1/videos,
check GET /v1/videos/{id} until it is done, then download GET /v1/videos/{id}/content. pollux's model
server runs MiniMax H3 as "minimax-h3" (llm/config/pollux.yaml, README "Video") with sd-server, which
has its own job API (/sdcpp/v1/vid_gen) and makes AVI with uncompressed sound. This turns one into the
other and makes the AVI an MP4 that browsers play, with the sound evened out (H3 makes quiet scenes
very quiet and loud ones clip).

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
MODEL = os.environ.get("VIDEO_MODEL", "minimax-h3")
PORT = int(os.environ.get("PORT", "8000"))

# What a request may ask for. Time grows faster than length or size (pollux, README "Video"): 5 s at
# 640x352 takes ~2.5 min, 5 s at 864x480 ~6 min. Open WebUI gives up after 15 min, so bigger videos
# are limited to 5 s.
DEFAULT_SIZE, DEFAULT_SECONDS = (640, 352), 5
MAX_AREA, MAX_SECONDS, MAX_SECONDS_LARGE = 864 * 480, 10, 5
FPS = 24          # H3's only frame rate

JOBS = {}         # our id -> {"sd": sd-server job id, "created", "seconds", "size", "mp4", "error"}
LOCK = threading.Lock()
KEEP = 3600       # finished videos are kept an hour; Open WebUI fetches them at once


def sd(path, body=None, timeout=60):
    """A request to sd-server through llama-swap, which starts the model first if it isn't loaded.
    sd-server refuses requests whose Host is not localhost, so say localhost."""
    req = urllib.request.Request(f"{LLM}/upstream/{MODEL}{path}", headers={"Host": "localhost"},
                                 data=json.dumps(body).encode() if body is not None else None)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def size_of(text):
    """'WxH' -> (w, h) within MAX_AREA, keeping the shape, in multiples of 32 (what H3 takes)."""
    try:
        w, h = (int(v) for v in str(text).lower().split("x"))
        assert w > 0 and h > 0
    except (ValueError, AssertionError):
        return DEFAULT_SIZE
    scale = min(1.0, math.sqrt(MAX_AREA / (w * h)))
    return max(32, round(w * scale / 32) * 32), max(32, round(h * scale / 32) * 32)


def seconds_of(text, size):
    try:
        s = int(float(text))
    except (TypeError, ValueError):
        s = DEFAULT_SECONDS
    limit = MAX_SECONDS if size[0] * size[1] <= DEFAULT_SIZE[0] * DEFAULT_SIZE[1] else MAX_SECONDS_LARGE
    return max(1, min(s, limit))


def to_mp4(avi):
    """AVI (MJPEG and PCM) -> MP4 (H.264 and AAC) that starts playing before it has all loaded."""
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in.avi"), os.path.join(d, "out.mp4")
        with open(src, "wb") as f:
            f.write(avi)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-af", "loudnorm=I=-18:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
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
    w, h = size_of(form.get("size") or f"{DEFAULT_SIZE[0]}x{DEFAULT_SIZE[1]}")
    seconds = seconds_of(form.get("seconds"), (w, h))
    body = {"prompt": prompt, "width": w, "height": h, "video_frames": seconds * FPS, "fps": FPS,
            "seed": -1, "output_format": "avi"}
    image = form.get("input_reference")
    if isinstance(image, (bytes, bytearray)) and image:     # a starting picture: image to video
        body["init_image"] = f"data:{form.get('input_reference_type') or 'image/png'};base64," + \
            base64.b64encode(image).decode()
    job = sd("/sdcpp/v1/vid_gen", body, timeout=300)        # waits while llama-swap loads the model
    vid = "video_" + job["id"].removeprefix("job_")
    with LOCK:
        JOBS[vid] = {"sd": job["id"], "created": int(time.time()), "seconds": seconds, "size": f"{w}x{h}",
                     "mp4": None, "error": None}
    return 200, describe(vid, "queued", 0)


def describe(vid, status, progress, error=None):
    j = JOBS[vid]
    out = {"id": vid, "object": "video", "model": MODEL, "status": status, "progress": progress,
           "created_at": j["created"], "seconds": str(j["seconds"]), "size": j["size"]}
    if error:
        out["error"] = {"message": error}
    return out


def check(vid):
    with LOCK:
        j = JOBS.get(vid)
    if not j:
        return 404, {"error": {"message": f"no video {vid}"}}
    if j["mp4"]:
        return 200, describe(vid, "completed", 100)
    if j["error"]:
        return 200, describe(vid, "failed", 100, j["error"])
    if j.get("busy"):         # another check is making the MP4
        return 200, describe(vid, "in_progress", 98)
    job = sd(f"/sdcpp/v1/jobs/{j['sd']}")
    status = job.get("status")
    if status == "completed":
        j["busy"] = True
        try:
            j["mp4"] = to_mp4(base64.b64decode(job["result"]["b64_json"]))
            return 200, describe(vid, "completed", 100)
        except Exception as e:
            j["error"] = f"could not make the MP4: {e}"
        finally:
            j["busy"] = False
    elif status in ("failed", "cancelled"):
        err = job.get("error")
        j["error"] = (err.get("message") if isinstance(err, dict) else err) or f"the video job {status}"
    if j["error"]:
        return 200, describe(vid, "failed", 100, j["error"])
    # Progress: sampling is most of the time; count it as 0-90%, and the decoding after it as the rest.
    p = job.get("progress") or {}
    stage, done, total = p.get("stage"), p.get("completed"), p.get("total")
    pct = 0
    if stage == "sampling" and total:
        pct = int(90 * (done or 0) / total)
    elif stage in ("vae_decode", "audio_decode", "encoding"):
        pct = 95
    return 200, describe(vid, "queued" if status == "queued" else "in_progress", pct)


def tidy():
    while True:
        time.sleep(300)
        with LOCK:
            for vid in [v for v, j in JOBS.items() if time.time() - j["created"] > KEEP]:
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
                    {"id": MODEL, "object": "model", "owned_by": "binarystar", "video": True}]})
            if len(parts) == 3 and parts[:2] == ["v1", "videos"]:
                return self.send(*check(parts[2]))
            if len(parts) == 4 and parts[:2] == ["v1", "videos"] and parts[3] == "content":
                j = JOBS.get(parts[2])
                if not j or not j["mp4"]:
                    return self.send(404, {"error": {"message": "the video is not ready"}})
                return self.send(200, j["mp4"], "video/mp4")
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
    print(f"videos on :{PORT}, model {MODEL} at {LLM}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
