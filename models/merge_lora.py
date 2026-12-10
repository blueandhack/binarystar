#!/usr/bin/env python3
"""Merge SC117's rank-2 abliteration LoRA (GGUF) into the official Qwen/Qwen4-35B-A3B BF16 safetensors,
the first step of building qwen4-35b's Halogen checkpoint (README, "Uncensored models").

  python3 -m venv venv && venv/bin/pip install gguf numpy
  venv/bin/python models/merge_lora.py LORA.gguf SRC_DIR OUT_DIR

LORA.gguf is Qwen4-35B-A3B-abliterated-P3-LoRA-r2-F16.gguf from SC117/Qwen4-35B-A3B-abliterated-UD-GGUF;
SRC_DIR the official BF16 download (hf download Qwen/Qwen4-35B-A3B). OUT_DIR, on the same disk, gets
hard links to every unchanged file and rewritten copies of the shards that hold an edited tensor
(17 of 33). Each edit: W_bf16 <- bf16(W + scale * B @ A), scale = alpha / rank, computed in fp32.
ssm_out's lora_a is stored in llama.cpp's de-interleaved V-head order (GGUF block j = HF head
(j % 16) * 2 + j // 16, 128 wide); it is put back in HF order before merging. Checked 2026-12-09
against SC117's UD-Q8_K_XL, whose dense writers are BF16: 99% of values equal, the rest one rounding
step of the LoRA's F16 factors apart; routed experts equal up to Q8_0 rounding.
"""
import json, os, re, shutil, struct, sys
import numpy as np
from gguf import GGUFReader

P = "model.language_model.layers.{}."
HF = {"ssm_out": "linear_attn.out_proj.weight", "attn_output": "self_attn.o_proj.weight",
      "ffn_down_shexp": "mlp.shared_expert.down_proj.weight", "ffn_down_exps": "mlp.experts.down_proj"}


def gguf_to_hf_cols(a, heads=32, k=16, width=128):
    """a: (..., heads*width) in GGUF block order -> HF head order."""
    out = np.empty_like(a)
    for j in range(heads):
        h = (j % k) * 2 + j // k
        out[..., h * width:(h + 1) * width] = a[..., j * width:(j + 1) * width]
    return out


def load_lora(path):
    r = GGUFReader(path)
    alpha = float(r.fields["adapter.lora.alpha"].contents())
    t = {x.name: np.array(x.data, dtype=np.float32) for x in r.tensors}
    edits = {}
    for name in t:
        m = re.match(r"blk\.(\d+)\.(\w+)\.weight\.lora_a$", name)
        if not m:
            continue
        layer, kind = int(m.group(1)), m.group(2)
        a, b = t[name], t[name[:-1] + "b"]          # a: (..., r, in)  b: (..., out, r)
        rank = a.shape[-2]
        if kind == "ssm_out":
            a = gguf_to_hf_cols(a)
        edits[P.format(layer) + HF[kind]] = (a, b, alpha / rank)
    return edits


def bf16_to_f32(u16):
    return (u16.astype(np.uint32) << 16).view(np.float32)


def f32_to_bf16(f):
    u = f.view(np.uint32)
    return ((u + 0x7FFF + ((u >> 16) & 1)) >> 16).astype(np.uint16)   # round to nearest even (no NaNs here)


def read_header(path):
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return n, json.loads(f.read(n))


def rewrite(src, dst, todo):
    n, head = read_header(src)
    base = 8 + n
    shutil.copyfile(src, dst + ".part")              # byte copy; edited tensors are patched in place
    with open(src, "rb") as f, open(dst + ".part", "r+b") as g:
        for name, (a, b, scale) in todo.items():
            info = head[name]; assert info["dtype"] == "BF16", (name, info["dtype"])
            s, e = info["data_offsets"]; shape = info["shape"]
            f.seek(base + s)
            w = bf16_to_f32(np.frombuffer(f.read(e - s), dtype=np.uint16)).reshape(shape)
            delta = np.matmul(b, a) * scale                 # (out, in) or (E, out, in)
            assert delta.shape == w.shape, (name, delta.shape, w.shape)
            new = f32_to_bf16(np.ascontiguousarray(w + delta, dtype=np.float32))
            changed = int((new != f32_to_bf16(np.ascontiguousarray(w))).sum())
            g.seek(base + s); g.write(new.tobytes())
            print(f"  {name}: {changed} of {new.size} values changed, |delta|/|W| = "
                  f"{np.linalg.norm(delta) / np.linalg.norm(w):.2e}", flush=True)
    os.replace(dst + ".part", dst)


def main():
    LORA, SRC, OUT = sys.argv[1:4]
    edits = load_lora(LORA)
    print(f"{len(edits)} edited tensors", flush=True)
    wmap = json.load(open(os.path.join(SRC, "model.safetensors.index.json")))["weight_map"]
    by_shard = {}
    for name, e in edits.items():
        by_shard.setdefault(wmap[name], {})[name] = e
    os.makedirs(OUT, exist_ok=True)
    for root, dirs, files in os.walk(SRC):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), SRC)
            dst = os.path.join(OUT, rel); os.makedirs(os.path.dirname(dst), exist_ok=True)
            if rel in by_shard:
                print(f"{rel}: {len(by_shard[rel])} tensors", flush=True)
                if os.path.exists(dst):
                    os.remove(dst)
                rewrite(os.path.join(SRC, rel), dst, by_shard[rel])
            elif not os.path.exists(dst):
                os.link(os.path.join(SRC, rel), dst)
    missing = set(edits) - {n for s in by_shard.values() for n in s}
    assert not missing, missing
    print("done", flush=True)


if __name__ == "__main__":
    main()
