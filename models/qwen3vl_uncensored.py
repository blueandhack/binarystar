"""Build Qwen-Image 2.1's uncensored text encoder for ComfyUI (models/pull.sh, img_q21).

AtomicChat's uncensored Qwen3-VL 8B (refusal direction removed) is published only as GGUF, which
ComfyUI's Qwen-Image 2.1 cannot use. This takes its text model from the Q8_0 GGUF, dequantized to
bf16 and renamed to the Hugging Face names Comfy's encoder files use, and the stock vision tower from
Comfy's int8 encoder file (where it is kept in bf16; abliteration leaves it alone), and writes one bf16
safetensors file in the layout of Comfy-Org's qwen3vl_8b_bf16.

    python3 qwen3vl_uncensored.py UNCENSORED.gguf qwen3vl_8b_int8_convrot.safetensors OUT.safetensors

Runs in binarystar/comfyui (llm/comfyui), which has torch, safetensors and gguf. It checks that every
tensor of Comfy's file has a counterpart with the right shape, and that the norm weights (unquantized
in both files, untouched by abliteration) equal the stock ones.
"""
import sys
import gguf
import numpy as np
import torch
from safetensors import safe_open
from safetensors.torch import save_file

src, stock_path, out_path = sys.argv[1:4]
TOP = {"token_embd": "model.embed_tokens", "output": "lm_head", "output_norm": "model.norm"}
BLOCK = {"attn_q": "self_attn.q_proj", "attn_k": "self_attn.k_proj", "attn_v": "self_attn.v_proj",
         "attn_output": "self_attn.o_proj", "attn_q_norm": "self_attn.q_norm", "attn_k_norm": "self_attn.k_norm",
         "attn_norm": "input_layernorm", "ffn_norm": "post_attention_layernorm",
         "ffn_gate": "mlp.gate_proj", "ffn_up": "mlp.up_proj", "ffn_down": "mlp.down_proj"}

out = {}
for t in gguf.GGUFReader(src).tensors:
    base, kind = t.name.rsplit(".", 1)
    if base.startswith("blk."):
        _, n, part = base.split(".", 2)
        name = f"model.layers.{n}.{BLOCK[part]}.{kind}"
    else:
        name = f"{TOP[base]}.{kind}"
    w = np.array(gguf.quants.dequantize(t.data, t.tensor_type), dtype=np.float32)
    out[name] = torch.from_numpy(w).to(torch.bfloat16)

stock = safe_open(stock_path, "pt")
want = {}
for k in stock.keys():
    if k.endswith((".comfy_quant", ".weight_scale")):
        continue
    shape = list(stock.get_slice(k).get_shape())
    if k.startswith("model.visual."):
        out[k] = stock.get_tensor(k).to(torch.bfloat16)
    elif k.endswith("norm.weight"):
        diff = (out[k].float() - stock.get_tensor(k).float()).abs().max().item()
        if diff > 1e-3:
            sys.exit(f"{k} differs from the stock encoder by {diff}: not the same base model")
    want[k] = shape
if set(want) != set(out):
    sys.exit(f"tensors differ from Comfy's encoder: {sorted(set(want) ^ set(out))[:10]}")
for k, shape in want.items():
    if list(out[k].shape) != shape:
        sys.exit(f"{k}: shape {list(out[k].shape)}, Comfy's encoder has {shape}")
save_file(out, out_path, metadata={"format": "pt"})
print(f"wrote {len(out)} tensors to {out_path}")
