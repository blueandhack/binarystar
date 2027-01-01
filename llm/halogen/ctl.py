#!/usr/bin/env python3
"""halogen-ctl: starts and stops Halogen, Gufo and ComfyUI containers for llama-swap, and nothing else.

Halogen and Gufo (README, "Engines") each ship as their own image with their own runtime, and ComfyUI
(README, "Images") needs PyTorch, so they cannot run inside the llm image the way llama.cpp and Loom do. llama-swap starts each model as a process in
its own container; for a Halogen, Gufo or ComfyUI model that process is halogen-run (run.py; comfyui-run is the same program), which asks this
service, over a socket file shared by the two containers, to start one model on one port.

Only this container sees Docker's socket. It accepts a model folder from MODELS below, a port
number, a model id and optionally one of that model's variants, nothing else, so whatever might take over the llm container can start
these containers and no others.

One connection is one model run:
  client -> {"folder": "/models/peonist-ai/halogen-qwen4-35b-a3b-ht4", "port": 5800, "id": "qwen4-35b-a3b"}\\n
            (plus "variant": "1m" for a named set of extra settings in that model's "variants")
  service -> the container's log, line by line
  client closes its side (llama-swap stopping the model) -> container stopped and removed,
  "halogen-ctl: stopped" sent, connection closed. If the container exits by itself the
  connection is closed, so llama-swap sees the model process end.

The container shares the llm container's network, so the engine's API answers llama-swap at
127.0.0.1:<port> and is reachable from outside only through llama-swap. Behind that API Halogen runs
its engine on a second, inner port (HALOGEN_PORT, 8730 in the image); sharing one network, two
Halogen models loaded at once (castor.yaml's capacity router allows that) would both want 8730, and
the second would fail with "bind: Address already in use". So each gets <port> + INNER.
"""
import json, os, re, socket, socketserver, stat, subprocess, sys, threading

SOCK = "/run/halogen/ctl.sock"
INNER = 10000                     # the engine's inner port is the API port plus this
IMAGE = os.environ.get("HALOGEN_IMAGE", "binarystar/halogen")   # make up builds it (halogen/engine)
GUFO_IMAGE = os.environ.get("GUFO_IMAGE", "ghcr.io/gufo-org/toolboxes/gufo-runtime:0.46.0@sha256:2f943a0adcc5ecc08e64abf3f28ad9ef24f228be6636cf2e62ddc20f4d4ff75c")
COMFYUI_IMAGE = os.environ.get("COMFYUI_IMAGE", "binarystar/comfyui")   # make up builds it (comfyui/)
MODELS_DIR = os.environ["MODELS_DIR"]          # the host path; Docker resolves the mounts
LLM = os.environ.get("LLM_CONTAINER", "llm")
LABEL = "binarystar.halogen=1"

# model folder (under MODELS_DIR, as models/pull.sh fetches it) -> its engine and settings.
# Halogen: environment, and whether its tokenizer/ is mounted at /tokenizer (the docs ask that for
# Qwen4, not Flash-Next). Gufo ("engine": "gufo"): the GGUF file in the folder (the first shard)
# and the rest of the `gufo serve llm` command line. ComfyUI ("engine": "comfyui"): nothing more; the
# folder is Comfy-Org's repository (comfyui/extra_model_paths.yaml), and the workflow comes with each
# request (gateway/comfyui).
# Qwen4's 8-bit context cache (castor: castor.yaml asks for it by adding "kv8" to the command). Halogen
# keeps one pool of positions for all of a model's chats, reserved when it loads; at 8 bits a 1M pool
# takes 14.1 GiB instead of 24.7, so the model holds 42.4 GiB instead of 53.0 and two Qwen4s fit on
# castor together. Measured 2026-12-15 against the full-precision cache: the same answers (needles to
# 1,046,291 tokens, values chained across 400k, word problems), and faster: 172-186 against 153-168
# tok/s on code, 3,325 against 2,815 tok/s reading a 1M prompt (docs: Sharing memory).
QWEN4_VARIANTS = {"kv8": {"HALOGEN_KV8": "1"}}
# The same with Halogen's block drafter instead of the draft head (castor's qwen4-35b-code): it guesses
# whole blocks of tokens, so code and file edits come faster and Chinese slower (docs/pages/knowledge/
# block-drafter.md). Only for a folder that holds qwen4-35b-a3b-dflash2-ht5-mixed.hgn. The file changes
# nothing for "kv8": Halogen drafts with the draft head on a 4-bit checkpoint unless told "block".
QWEN4_BLOCK_VARIANTS = {**QWEN4_VARIANTS, "kv8-block": {"HALOGEN_KV8": "1", "HALOGEN_DRAFTER": "block"}}

MODELS = {
    "peonist-ai/halogen-qwen4-35b-a3b-ht4": {
        "tokenizer": True,
        # Qwen4 is natively 1,048,576 tokens (Halogen reads it from the checkpoint), so it gets all of it:
        # the same speed on short prompts as at 256k, for 10 GiB more memory (48 GiB in all).
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-ht4.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576"},
        "variants": QWEN4_VARIANTS,
    },
    "peonist-ai/halogen-qwen3.8-flash-next": {
        "tokenizer": False, "env": {},
        # Flash-Next is natively 262,144; its card stretches it to 1M by static YaRN (factor 4). That
        # rescales every prompt (Halogen measured +0.4-0.6% perplexity on short text), so it is its own
        # model entry, not the default (README, "Engines").
        "variants": {"1m": {"HALOGEN_ROPE_YARN": "4", "HALOGEN_CTX": "1048576"}},
    },
    # Mistral 5 Nano (castor's nemochonk-nano-95b; docs/pages/knowledge/nemochonk.md): Quat3rnion's
    # community Loom program for Halogen with its prepared weights, both in one folder. The program
    # brings its own context (1M), tokenizer and drafting, so none of Qwen4's settings apply. Four
    # chats at once. Replies may run to 65,536 tokens: the package's installer would stop a request
    # that names no limit at 8,192, in the middle of a long think. Requests that name no temperature
    # get Mistral's 1.0: the program's own default is greedy, and Pi, which names none, then thought
    # in circles to its limit. The AMD driver's calls it makes are refused under Docker's default
    # seccomp profile (PERMISSION_DENIED at the first request), as for Gufo and ComfyUI.
    "Quat3rnion/NemoChonk-Nano-95B-A7B-Preview-Halogen-Loom": {
        "tokenizer": False,
        "env": {"HALOGEN_CHECKPOINT": "/models", "HALOGEN_LOOM_PRESET": "chat", "HALOGEN_LOOM_MODE": "native",
                "HALOGEN_KV_SLOTS": "4", "HALOGEN_MAX_TOKENS_DEFAULT": "65536", "HALOGEN_MAX_TOKENS_CAP": "65536",
                "HALOGEN_TEMPERATURE": "1.0", "HALOGEN_TOP_P": "1.0"},
        "seccomp": "unconfined",
    },
    # SC117's uncensored Qwen4 as a Halogen checkpoint, built here with `halogen quant` from the
    # official BF16 weights plus SC117's LoRA (models/merge_lora.py; README, "Uncensored models").
    # Settings as the official Qwen4 above, but thinking off unless the request sends
    # enable_thinking: true (Halogen then ignores reasoning_effort), so answers start at once as on Gufo. Folder: the checkpoint and its lookup table, the published draft
    # heads (Halogen takes v2 over v1), vision tower and tokenizer.
    "local/halogen-qwen4-35b-a3b-abliterated": {
        "tokenizer": True,
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-abliterated.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576", "HALOGEN_ENABLE_THINKING": "0"},
        "variants": QWEN4_VARIANTS,
    },
    # sergiogmn's Qwen4-35B-A3B-Cyber as a Halogen checkpoint, built here with `halogen quant` from
    # the author's full BF16 weights (no LoRA merge; README, "Uncensored models"). Same settings as
    # the official Qwen4 above: thinking on by default (it lowers the model's refusal rate on
    # security work), 1M context, and the stock vision tower (the edit leaves it untouched, so it
    # reads images). Folder: the checkpoint and its lookup table, the published draft heads, vision
    # tower and tokenizer.
    "local/halogen-qwen4-35b-a3b-cyber": {
        "tokenizer": True,
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-cyber.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576"},
        "variants": QWEN4_VARIANTS,
    },
    # harness-hub's pi-adapted Qwen4 as a Halogen checkpoint (README, "Pi-adapted Qwen4"): the official
    # BF16 weights with the author's LoRA merged in by models/merge_lora.py --dither, then `halogen
    # quant` on pi sessions and this repo's text. Same settings as the official Qwen4: thinking on by
    # default (the adapter was trained and measured with it on), 1M context, the stock vision tower
    # (the LoRA touches only attention, so it reads images). Folder as for Cyber above.
    # pi2 has the adapter as retrained on 2026-12-18 (served since 2026-12-27); pi has the first one,
    # kept to go back to.
    "local/halogen-qwen4-35b-a3b-pi2": {
        "tokenizer": True,
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-pi2.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576"},
        "variants": QWEN4_VARIANTS,
    },
    "local/halogen-qwen4-35b-a3b-pi": {
        "tokenizer": True,
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-pi.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576"},
        "variants": QWEN4_VARIANTS,
    },
    # The first adapter with SC117's abliteration too (qwen4-35b-pi-uncensored): both LoRAs merged in one pass
    # by models/merge_lora.py --dither. Thinking on by default, as above (qwen4-35b has it off).
    "local/halogen-qwen4-35b-a3b-pi-abliterated": {
        "tokenizer": True,
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-pi-abliterated.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576"},
        "variants": QWEN4_VARIANTS,
    },
    # UkiSai's Swift-Qwen4 as a Halogen checkpoint (the default Qwen4 on both boxes since 2026-12-14;
    # docs/pages/knowledge/swift.md): the official Qwen4 fine-tuned to think less before it answers,
    # built here with `halogen quant` from the author's BF16 weights and calibrated on Qwen4 chats
    # with thinking. Same settings and folder as the Pi variant above; the stock folder above stays
    # for going back.
    "local/halogen-qwen4-35b-a3b-swift": {
        "tokenizer": True,
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-swift.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576"},
        "variants": QWEN4_BLOCK_VARIANTS,
    },
    # Bottlecap AI's ThinkingCap-Qwen4 as a Halogen checkpoint (castor's qwen4-35b-thinkingcap, on trial
    # beside Everyday since 2026-12-16; docs/pages/knowledge/thinkingcap.md): the official Qwen4
    # fine-tuned to stop thinking sooner on hard questions, built and calibrated as Swift above.
    "local/halogen-qwen4-35b-a3b-thinkingcap": {
        "tokenizer": True,
        "env": {"HALOGEN_CHECKPOINT": "/models/qwen4-35b-a3b-thinkingcap.hgn", "HALOGEN_VISION_TOWER": "1",
                "HALOGEN_CTX": "1048576"},
        "variants": QWEN4_VARIANTS,
    },
    # The same model on Gufo (qwen4-35b before 2026-12-09; castor.yaml has the line to go back).
    "SC117/Qwen4-35B-A3B-abliterated-UD-GGUF": {
        "engine": "gufo",
        "file": "UD-Q4_K_XL/Qwen4-35B-A3B-abliterated-UD-Q4_K_XL-00001-of-00002.gguf",
        # Qwen4's built-in guessing layer (MTP); DFlash2 was 5-8% faster on new text but not exact
        # on whole-file edits. One request at a time, at the model's native 1M context (Gufo's
        # default; it takes memory as the context grows: 36 GiB loaded, 51 GiB after a 996k prompt).
        # Thinking off unless the request asks for it (reasoning_effort), so answers start at once.
        "args": ["--speculative", "mtp", "-j", "1", "--think", "off"],
    },
    # Qwen-Image 2.1 Turbo on ComfyUI (pollux's qwen-image-2.1; README, "Images"): Comfy-Org's int8
    # model and the decoder, and AtomicChat's uncensored Qwen3-VL 8B text encoder (models/pull.sh), with
    # the VNCCS Pose Studio LoRA at /loras for the chat page's Pose picker (models/poses/README.md).
    "Comfy-Org/Qwen-Image-2.1": {"engine": "comfyui", "loras": "MIUProject/VNCCS_PoseStudio_QI2.1"},
    # The same model with tawsLoRa's NSFW LoRA, for pictures from text (pollux's qwen-image-2.1-nsfw):
    # its own container, so it never holds memory beside the everyday one. "folder" is what is mounted
    # at /models, "loras" the folder mounted at /loras.
    "comfyui/qwen-image-2.1-nsfw": {"engine": "comfyui", "folder": "Comfy-Org/Qwen-Image-2.1",
                                    "loras": "IMOON007/qwen2_1-femaledVaginus-nsfw"},
    # Ideogram 4.6 dev on ComfyUI (pollux's ideogram-4.6): its int8 model, Qwen3-VL 8B and FLUX.2's
    # decoder, all from Ideogram's own ComfyUI repository (models/pull.sh ideogram).
    "ideogram-ai/Ideogram-4.6-dev-Comfy": {"engine": "comfyui"},
    # A character picture and a motion clip. pull.sh groups the weights by ComfyUI folder.
    "binarystar/wan-animate": {"engine": "comfyui", "loras": "binarystar/wan-animate/loras"},
    # ACE Music V1 Flash on ComfyUI (pollux's ace-music, the chat page's songs): Comfy-Org's int8
    # checkpoint, the language model, diffusion model and decoder in one file (models/pull.sh music).
    "Comfy-Org/ACE-Music-V1-Flash": {"engine": "comfyui"},
}
MODEL_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def gpu_groups():
    """The host's group ids for the GPU device files: the image has no "render" group to add by name."""
    paths = ["/host-dev/kfd"]
    if os.path.isdir("/host-dev/dri"):
        paths += [os.path.join("/host-dev/dri", f) for f in os.listdir("/host-dev/dri") if f.startswith("renderD")]
    return sorted({str(os.stat(p).st_gid) for p in paths if os.path.exists(p)} | {"44"})


def docker(*args, **kw):
    return subprocess.run(["docker", *args], capture_output=True, text=True, **kw)


def container(folder, model_id):
    return f"{'comfyui' if MODELS[folder].get('engine') == 'comfyui' else 'halogen'}-{model_id}"


def image_of(folder):
    return {"gufo": GUFO_IMAGE, "comfyui": COMFYUI_IMAGE}.get(MODELS[folder].get("engine"), IMAGE)


def run_args(folder, port, model_id, variant=None):
    m = MODELS[folder]
    path = os.path.join(MODELS_DIR, m.get("folder", folder))
    args = ["run", "-d", "--name", container(folder, model_id), "--label", LABEL,
            "--network", f"container:{LLM}", "--ipc=host",
            "--device", "/dev/kfd", "--device", "/dev/dri",
            "--ulimit", "memlock=-1:-1", "--oom-score-adj", "1000",
            "-v", f"{path}:/models:ro"]
    for g in gpu_groups():
        args += ["--group-add", g]
    if m.get("engine") == "comfyui":
        # What ComfyUI writes (the pictures it is sent and makes, its settings) goes to RAM and is gone
        # when the model unloads: nothing of a chat's pictures lands on the box's disk.
        for d in ("/work", "/opt/comfyui/user"):
            args += ["--tmpfs", f"{d}:uid=1000,gid=1000,mode=0700"]
        if m.get("loras"):
            args += ["-v", f"{os.path.join(MODELS_DIR, m['loras'])}:/loras:ro"]
        return args + ["--security-opt", "seccomp=unconfined", COMFYUI_IMAGE,
                       "--listen", "127.0.0.1", "--port", str(port), "--temp-directory", "/work",
                       "--input-directory", "/work/input", "--output-directory", "/work/output"]
    if m.get("engine") == "gufo":
        return args + ["--security-opt", "seccomp=unconfined", GUFO_IMAGE,
                       "gufo", "serve", "llm", "-m", f"/models/{m['file']}",
                       "-i", "127.0.0.1", "-p", str(port), "--served-model-name", model_id, *m["args"]]
    if m.get("seccomp"):
        args += ["--security-opt", f"seccomp={m['seccomp']}"]
    if m["tokenizer"]:
        args += ["-v", f"{path}/tokenizer:/tokenizer:ro"]
    env = {"HALOGEN_API_PORT": str(port), "HALOGEN_PORT": str(port + INNER), "HALOGEN_MODEL_ID": model_id, **m["env"],
           **(m.get("variants", {}).get(variant) or {})}
    for k, v in env.items():
        args += ["-e", f"{k}={v}"]
    return args + [IMAGE]


def remove(name):
    docker("stop", "-t", "20", name, timeout=60)
    docker("rm", "-f", name, timeout=60)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        conn = self.request
        def say(text):
            try:
                conn.sendall(text.encode() if isinstance(text, str) else text)
            except OSError:
                pass
        conn.settimeout(10)
        try:
            req = json.loads(self.rfile.readline(1024))
            folder, port, model_id = str(req["folder"]), int(req["port"]), str(req["id"])
            variant = req.get("variant") or None
        except Exception:
            return say("halogen-ctl: bad request\n")
        folder = folder.removeprefix("/models/").strip("/")
        if folder not in MODELS or not 1024 <= port <= 65535 - INNER or not MODEL_ID.match(model_id) \
                or (variant is not None and variant not in MODELS[folder].get("variants", {})):
            return say(f"halogen-ctl: refusing {folder!r} as {model_id!r} on {port}; known: {', '.join(MODELS)}\n")
        conn.settimeout(None)
        name = container(folder, model_id)
        docker("rm", "-f", name)
        started = docker(*run_args(folder, port, model_id, variant))
        if started.returncode:
            return say(f"halogen-ctl: docker run failed: {started.stderr.strip()}\n")
        say(f"halogen-ctl: started {name} ({image_of(folder)}{', ' + variant if variant else ''}) for port {port}\n")

        done = threading.Event()
        logs = subprocess.Popen(["docker", "logs", "-f", name], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        def pump():                       # container log -> client; ends when the container does
            for line in logs.stdout:
                say(line)
            done.set()
        def watch():                      # client closed its side (or died) -> stop
            try:
                while conn.recv(1024):
                    pass
            except OSError:
                pass
            done.set()
        threading.Thread(target=pump, daemon=True).start()
        threading.Thread(target=watch, daemon=True).start()
        done.wait()
        remove(name)
        logs.kill()
        say("halogen-ctl: stopped\n")


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def main():
    # Containers left from before a restart of this service have no client any more.
    stale = docker("ps", "-aq", "--filter", f"label={LABEL}").stdout.split()
    for cid in stale:
        remove(cid)
    if os.path.exists(SOCK) and stat.S_ISSOCK(os.stat(SOCK).st_mode):
        os.unlink(SOCK)
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    with Server(SOCK, Handler) as srv:
        os.chmod(SOCK, 0o660)
        print(f"halogen-ctl: {len(MODELS)} models, images {IMAGE}, {GUFO_IMAGE} and {COMFYUI_IMAGE}, groups {gpu_groups()}, listening on {SOCK}", flush=True)
        srv.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
