#!/usr/bin/env python3
"""Speech to text for the chat page: Cohere Transcribe 2 through transcribe.cpp, behind the OpenAI shape
Open WebUI calls (POST /v1/audio/transcriptions, multipart: file, model, language, response_format).

Any audio ffmpeg can read (the browser's webm/opus, mp3, m4a, wav) is decoded to 16 kHz mono and handed to
one loaded model; requests take turns on it. The answer is {"text": ...}, or plain text with
response_format=text. With no language, or one the model doesn't know, it detects the language itself.
Only Open WebUI reaches it, by its compose name: no published port, no key."""
import email.parser, email.policy, json, logging, os, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import transcribe_cpp

MODEL = os.environ.get("STT_MODEL", "/models/handy-computer/cohere-transcribe-2.0-gguf/cohere-transcribe-2.0-Q8_0.gguf")
NAME = os.environ.get("STT_MODEL_NAME", "cohere-transcribe-2")
THREADS = int(os.environ.get("STT_THREADS", "8"))
MAX_BYTES = int(os.environ.get("STT_MAX_MB", "100")) << 20       # upload cap
MAX_SECONDS = int(os.environ.get("STT_MAX_MINUTES", "60")) * 60   # decoded audio cap
LANGS = {"en", "fr", "de", "it", "es", "pt", "el", "nl", "pl", "zh", "ja", "ko", "vi", "ar"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s stt: %(message)s")
log = logging.getLogger("stt")
t0 = time.monotonic()
model = transcribe_cpp.Model(MODEL, backend="cpu")
session = model.session(n_threads=THREADS)
lock = threading.Lock()
log.info("loaded %s in %.1fs, %d threads", os.path.basename(MODEL), time.monotonic() - t0, THREADS)


def decode(audio: bytes) -> bytes:
    """Any container ffmpeg reads -> 16 kHz mono float32 PCM."""
    p = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                        "-t", str(MAX_SECONDS), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
                       input=audio, capture_output=True, timeout=300)
    if p.returncode != 0:
        raise ValueError("could not read the audio: " + p.stderr.decode(errors="replace").strip()[-200:])
    return p.stdout


def form(headers, body: bytes) -> dict:
    """multipart/form-data -> {name: bytes}"""
    msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + body)
    if not msg.is_multipart():
        raise ValueError("expected multipart/form-data")
    return {part.get_param("name", header="content-disposition"): part.get_payload(decode=True) or b""
            for part in msg.iter_parts()}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def error(self, code, message):
        self.reply(code, {"error": {"message": message, "type": "invalid_request_error"}})

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"status": "ok"})
        elif self.path == "/v1/models":
            self.reply(200, {"object": "list", "data": [{"id": NAME, "object": "model", "owned_by": "binarystar"}]})
        else:
            self.error(404, "not found")

    def body(self) -> bytes:
        """The request body, sent whole (Content-Length) or in chunks, as Open WebUI streams a file."""
        if "chunked" not in self.headers.get("Transfer-Encoding", "").lower():
            size = int(self.headers.get("Content-Length") or 0)
            if size > MAX_BYTES:
                raise OverflowError
            return self.rfile.read(size)
        parts, total = [], 0
        while True:
            size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
            if size == 0:
                while self.rfile.readline() not in (b"\r\n", b"\n", b""):   # trailers
                    pass
                return b"".join(parts)
            total += size
            if total > MAX_BYTES:
                raise OverflowError
            parts.append(self.rfile.read(size))
            self.rfile.readline()                                             # the CRLF after each chunk

    def do_POST(self):
        if self.path.rstrip("/") not in ("/v1/audio/transcriptions", "/audio/transcriptions"):
            return self.error(404, "not found")
        try:
            raw = self.body()
        except (OverflowError, ValueError) as e:
            self.close_connection = True
            if isinstance(e, ValueError):
                return self.error(400, "malformed request body")
            return self.error(413, f"the upload must be at most {MAX_BYTES >> 20} MB")
        if not raw:
            return self.error(400, "empty request")
        try:
            fields = form(self.headers, raw)
            audio = fields.get("file")
            if not audio:
                return self.error(400, "no file")
            lang = (fields.get("language") or b"").decode().strip().lower().split("-")[0] or None
            fmt = (fields.get("response_format") or b"json").decode().strip()
            pcm = decode(audio)
        except (ValueError, KeyError, subprocess.TimeoutExpired) as e:
            return self.error(400, str(e))
        seconds = len(pcm) / 4 / 16000
        if seconds < 0.1:
            text = ""
        else:
            started = time.monotonic()
            with lock:
                text = session.run(memoryview(pcm).cast("f"), language=lang if lang in LANGS else None,
                                   timestamps="none").text.strip()
            log.info("%.1fs of audio in %.2fs (%s)", seconds, time.monotonic() - started, lang or "auto")
        if fmt == "text":
            return self.reply(200, text.encode(), "text/plain")
        body = {"text": text}
        if fmt == "verbose_json":
            body.update({"task": "transcribe", "duration": round(seconds, 2), "segments": []})
        self.reply(200, body)

    def log_message(self, *args):  # requests are logged above, without their content
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("STT_PORT", "8000"))), Handler).serve_forever()
