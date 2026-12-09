#!/usr/bin/env python3
"""Quick check that a model still answers and reads images, after an engine change:
    python3 bench/vision.py --model qwen4-35b-a3b                 # on the box, through llama-swap
    python3 bench/vision.py --model qwen3.8-flash-next --text-only
Sends a plain question and two generated pictures (red and blue halves, all green) and checks that
the answers name the colours. Exits 1 if any check fails. Speed: make bench. Standard library only.
"""
import argparse, base64, json, struct, sys, time, urllib.request, zlib
ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://localhost:8080", help="llama-swap, without /v1")
ap.add_argument("--model", required=True)
ap.add_argument("--text-only", action="store_true", help="for a model that doesn't read images")
args = ap.parse_args()
BASE, MODEL = args.base.rstrip("/"), args.model

def png(w, h, pixel):
    """A PNG made of pixel(x, y) -> (r, g, b)."""
    raw = b"".join(b"\0" + b"".join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

def ask(content, max_tokens=600):
    body = {"model": MODEL, "messages": [{"role": "user", "content": content}], "max_tokens": max_tokens, "temperature": 0}
    req = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Accept-Encoding": "gzip, deflate"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.loads(r.read())
    return (d["choices"][0]["message"].get("content") or "").strip(), time.time() - t0

ok = True


def check(name, answer, words, secs):
    global ok
    good = all(w in answer.lower() for w in words)
    ok &= good
    print(("PASS " if good else "FAIL ") + f"{name} ({secs:.1f}s): {answer[:90]!r}")

img = lambda data: {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(data).decode()}}
split = png(256, 128, lambda x, y: (220, 20, 20) if x < 128 else (20, 40, 220))
green = png(200, 200, lambda x, y: (30, 180, 40))
a, s = ask("Say OK.")
check("text", a, ["ok"], s)
if args.text_only:
    print("ALL PASS" if ok else "SOME FAILED"); sys.exit(0 if ok else 1)
a, s = ask([img(split), {"type": "text", "text": "This image has two halves. Name the colour of the left half and the right half, in one short line."}])
check("image: red left, blue right", a, ["red", "blue"], s)
a, s = ask([img(green), {"type": "text", "text": "What single colour fills this image? One word."}])
check("image: green", a, ["green"], s)
print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
