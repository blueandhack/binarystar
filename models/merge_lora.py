#!/usr/bin/env python3
"""Merge a LoRA into the official Qwen/Qwen4-35B-A3B BF16 safetensors, the first step of building a
Halogen checkpoint of a Qwen4 fine-tune: qwen4-35b (README, "Uncensored models") and qwen4-35b-pi
(README, "Pi-adapted Qwen4").

  python3 -m venv venv && venv/bin/pip install gguf numpy      # numpy alone for a PEFT adapter
  venv/bin/python models/merge_lora.py [--dither] LORA[,LORA...] SRC_DIR OUT_DIR

Each LORA is either a llama.cpp GGUF LoRA, such as Qwen4-35B-A3B-abliterated-P3-LoRA-r2-F16.gguf from
SC117/Qwen4-35B-A3B-abliterated-UD-GGUF, or a PEFT adapter's adapter_model.safetensors with its
adapter_config.json beside it, such as harness-hub/Qwen4-35B-A3B-pi-adapted (plain LoRA only: no
DoRA, rsLoRA or per-module ranks). SRC_DIR is the official BF16 download (hf download
Qwen/Qwen4-35B-A3B). OUT_DIR, on the same disk, gets hard links to every unchanged file and rewritten
copies of the shards that hold an edited tensor (17 of 33 for SC117's LoRA, 3 for the pi adapter).
Each edit: W_bf16 <- bf16(W + scale * B @ A), scale = alpha / rank, computed in fp32. Several LoRAs
(comma-separated, e.g. SC117's and the pi adapter for qwen4-35b-pi-uncensored) are summed in fp32
and rounded once. With --dither the
sum is rounded to BF16 stochastically (up with a probability equal to the remainder, seeded, so a rerun
gives the same files), so each value equals W + scale * B @ A on average. For an edit much smaller than
a BF16 step this matters: the pi adapter's delta is ~0.05% of each weight, and rounding to nearest (what
PEFT's merge does too) drops every value moved by less than half a step, leaving only 35-47% of its
effect on the layer's output (measured 2026-12-13). halogen quant takes only the stock model's dtypes,
so F32 is refused.
ssm_out's lora_a is stored in llama.cpp's de-interleaved V-head order (GGUF block j = HF head
(j % 16) * 2 + j // 16, 128 wide); it is put back in HF order before merging. Checked 2026-12-09
against SC117's UD-Q8_K_XL, whose dense writers are BF16: 99% of values equal, the rest one rounding
step of the LoRA's F16 factors apart; routed experts equal up to Q8_0 rounding.
"""
import json, os, re, shutil, struct, sys
import numpy as np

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
    from gguf import GGUFReader                     # only for a GGUF LoRA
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


def load_peft(path):
    """A PEFT LoRA: base_model.model.<name>.lora_A.weight (r, in) and .lora_B.weight (out, r)."""
    cfg = json.load(open(os.path.join(os.path.dirname(path), "adapter_config.json")))
    assert cfg["peft_type"] == "LORA" and not cfg.get("use_dora") and not cfg.get("use_rslora"), cfg
    assert not cfg.get("rank_pattern") and not cfg.get("alpha_pattern"), "per-module ranks not handled"
    scale = cfg["lora_alpha"] / cfg["r"]
    n, head = read_header(path)
    types = {"F32": np.float32, "F16": np.float16}
    t = {}
    with open(path, "rb") as f:
        for name, info in head.items():
            if name == "__metadata__":
                continue
            s, e = info["data_offsets"]
            f.seek(8 + n + s)
            if info["dtype"] == "BF16":
                arr = bf16_to_f32(np.frombuffer(f.read(e - s), dtype=np.uint16))
            else:
                arr = np.frombuffer(f.read(e - s), dtype=types[info["dtype"]]).astype(np.float32)
            t[name] = arr.reshape(info["shape"])
    edits = {}
    for name in t:
        m = re.match(r"base_model\.model\.(.+)\.lora_A\.weight$", name)
        if m:
            edits[m.group(1) + ".weight"] = (t[name], t[name.replace("lora_A", "lora_B")], scale)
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


def f32_to_bf16_dither(f, rng):
    u = f.view(np.uint32)
    noise = rng.integers(0, 1 << 16, size=u.shape, dtype=np.uint32)
    return ((u.astype(np.uint64) + noise) >> 16).astype(np.uint16)   # truncating magnitude + noise: unbiased


def rewrite(src, dst, todo, rng=None):
    n, head = read_header(src)
    base = 8 + n
    shutil.copyfile(src, dst + ".part")              # byte copy; edited tensors are patched in place
    with open(src, "rb") as f, open(dst + ".part", "r+b") as g:
        for name, parts in todo.items():
            info = head[name]; assert info["dtype"] == "BF16", (name, info["dtype"])
            s, e = info["data_offsets"]; shape = info["shape"]
            f.seek(base + s)
            w = bf16_to_f32(np.frombuffer(f.read(e - s), dtype=np.uint16)).reshape(shape)
            delta = sum(np.matmul(b, a) * scale for a, b, scale in parts)   # (out, in) or (E, out, in)
            assert delta.shape == w.shape, (name, delta.shape, w.shape)
            exact = np.ascontiguousarray(w + delta, dtype=np.float32)
            new = f32_to_bf16_dither(exact, rng) if rng is not None else f32_to_bf16(exact)
            changed = int((new != f32_to_bf16(np.ascontiguousarray(w))).sum())
            g.seek(base + s); g.write(new.tobytes())
            print(f"  {name}: {changed} of {new.size} values changed, |delta|/|W| = "
                  f"{np.linalg.norm(delta) / np.linalg.norm(w):.2e}", flush=True)
    os.replace(dst + ".part", dst)


def main():
    rng = np.random.default_rng(0) if "--dither" in sys.argv else None
    LORA, SRC, OUT = [a for a in sys.argv[1:] if a != "--dither"][:3]
    edits = {}
    for path in LORA.split(","):
        one = load_peft(path) if path.endswith(".safetensors") else load_lora(path)
        print(f"{path}: {len(one)} edited tensors", flush=True)
        for name, e in one.items():
            edits.setdefault(name, []).append(e)
    print(f"{len(edits)} edited tensors, {sum(len(v) > 1 for v in edits.values())} by more than one LoRA", flush=True)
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
                rewrite(os.path.join(SRC, rel), dst, by_shard[rel], rng)
            elif not os.path.exists(dst):
                os.link(os.path.join(SRC, rel), dst)
    missing = set(edits) - {n for s in by_shard.values() for n in s}
    assert not missing, missing
    print("done", flush=True)


if __name__ == "__main__":
    main()
