---
title: "Model credits, checkpoints and inference resources"
description: "Find the original model cards, fine-tunes, GGUF files and Halogen builds behind Binary Star’s chat, coding, image, video, music and voice models."
keywords: ["Qwen4 35B", "Swift-Qwen4", "gpt-oss-120b", "DeepSeek V4.1 Flash", "GGUF", "Halogen"]
---

# Model credits and resources

Use the API ID from [Choosing a model](../guides/choosing.md) to find the original release and the files Binary Star runs. A **model card** describes the publisher’s release. A **checkpoint** contains weights, sometimes converted by another team for a particular engine. Check the license on each release and adapter before using or redistributing them. Binary Star’s [MIT license](https://github.com/blueandhack/binarystar/blob/main/LICENSE) covers the project code.

## Chat and coding

**Everyday** uses [UkiSai’s Swift-Qwen4](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B), a fine-tune of [Qwen4 35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B). The [four-engine benchmark](../knowledge/engines.md) used stock Qwen4. The [Swift comparison](../knowledge/swift.md) measures the change in token use and accuracy.

| API ID | Model publisher and files |
| --- | --- |
| `qwen4-35b-a3b` | Binary Star builds the Swift checkpoint locally with Halogen. See the [build notes](../knowledge/swift.md#build). The [Peonist ht4 package](https://huggingface.co/peonist-ai/halogen-qwen4-35b-a3b-ht4) contains the stock model. |
| `qwen4-35b-code` and `qwen4-35b-code-pollux` | The same Swift checkpoint as `qwen4-35b-a3b`, with Peonist's block drafter from the [ht4 package](https://huggingface.co/peonist-ai/halogen-qwen4-35b-a3b-ht4). See the [test](../knowledge/block-drafter.md). |
| `qwen4-35b-thinkingcap` | [BottleCap AI’s ThinkingCap](https://huggingface.co/bottlecapai/ThinkingCap-Qwen4-35B-A3B) · [Binary Star’s Halogen conversion](https://huggingface.co/blueandhack/halogen-thinkingcap-qwen4-35b-a3b) · [test results](../knowledge/thinkingcap.md) |
| `qwen4-35b-pi` and `qwen4-35b-pi-uncensored` | [harness-hub’s Pi adapter](https://huggingface.co/harness-hub/Qwen4-35B-A3B-pi-adapted) for Qwen4. The second build also includes SC117’s changes. See the [Pi adapter tests](../knowledge/pi.md). |
| `qwen4-35b` | [SC117’s Qwen4 variant](https://huggingface.co/SC117/Qwen4-35B-A3B-abliterated-UD-GGUF) · [Binary Star’s Halogen conversion](https://huggingface.co/blueandhack/Qwen4-35B-A3B-abliterated-hgn) |
| `qwen4-35b-cyber` | [sergiogmn’s Qwen4 Cyber](https://huggingface.co/sergiogmn/Qwen4-35B-A3B-Cyber-GGUF) · [Binary Star’s Halogen conversion](https://huggingface.co/blueandhack/Qwen4-35B-A3B-Cyber-Halogen) |
| `nemochonk-nano-95b` | [Mistral 5 Nano Preview (NemoChonk 95B)](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview) · [Quat3rnion’s Halogen program](https://github.com/peonist-ai/textiles/tree/main/programs/Quat3rnion/nemochonk) and [weights](https://huggingface.co/Quat3rnion/NemoChonk-Nano-95B-A7B-Preview-Halogen-Loom) · [test results](../knowledge/nemochonk.md) |
| `nemochonk-nano-95b-uncensored` | [nokeepai’s Unbound GGUF files](https://huggingface.co/nokeepai/Mistral-5-Nano-95B-A7B-Unbound-GGUF) of Mistral 5 Nano · [test results](../knowledge/nemochonk.md#unbound) |
| `qwen3.8-flash-next` and `qwen3.8-flash-next-1m` | [Qwen3.8 Flash-Next](https://huggingface.co/Qwen/Qwen3.8-Flash-Next) · [Peonist’s Halogen files](https://huggingface.co/peonist-ai/halogen-qwen3.8-flash-next) with two context settings |
| `qwen3.8-flash-next-uncensored` | [SC117’s GGUF variant](https://huggingface.co/SC117/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-GGUF) |
| `gpt-oss-120b` | [OpenAI’s gpt-oss-120b](https://huggingface.co/openai/gpt-oss-120b) · [ggml-org’s MXFP4 GGUF](https://huggingface.co/ggml-org/gpt-oss-120b-GGUF) |
| `minimax-m2.5` | [MiniMax M2.5](https://huggingface.co/MiniMaxAI/MiniMax-M2.5) · [Unsloth’s GGUF](https://huggingface.co/unsloth/MiniMax-M2.5-GGUF) |
| `qwen3-coder-next` | [Qwen3-Coder-Next](https://huggingface.co/Qwen/Qwen3-Coder-Next) · [Unsloth’s GGUF](https://huggingface.co/unsloth/Qwen3-Coder-Next-GGUF) |
| `qwen3.6-35b-a3b` | [Qwen3.6 35B-A3B](https://huggingface.co/Qwen/Qwen3.6-35B-A3B) · [Unsloth’s MTP GGUF](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-MTP-GGUF) · [aminya’s DFlash2 draft model](https://huggingface.co/aminya/Qwen3.6-35B-A3B-DFlash2-GGUF) |

The `-pollux` suffix selects the copy on pollux. The [one-box setup](../start/one-box.md) starts with gpt-oss-120b, Qwen3-Coder-Next and Qwen3.6. Check the [two-node downloads](../start/two-nodes.md#model-downloads) for additional files.

## Cluster models

The `cluster` API ID serves the model selected in [cluster mode](../start/cluster.md). Each model spans both machines.

| Original release | Files for the two-node lab |
| --- | --- |
| [DeepSeek V4.1 Flash](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash) | [hyukudan’s 1214 rot-lut S2 pack](https://huggingface.co/hyukudan/DeepSeek-V4.1-Flash-1214-strix-rotlut-S2) and [Strix Halo engine](https://github.com/hyukudan/strix-halo-engine-lab) · [benchmarks](../knowledge/deepseek.md) |
| DeepSeek V4.1 Flash, on StrixFold | [AdrienBrault’s 1214 FITQ2 3.25-bit build](https://huggingface.co/AdrienBrault/DeepSeek-V4.1-Flash-1214-FITQ2-3.25bpw), [akamotaco’s companion files and no-refusals add-on](https://huggingface.co/akamotaco/DeepSeek-V4.1-Flash-1214-FITQ2-3.25bpw-StrixFold) and [StrixFold](https://github.com/akamotaco/StrixFoldQ) |
| [Qwen3.5 397B-A17B](https://huggingface.co/Qwen/Qwen3.5-397B-A17B) | [Unsloth’s UD-IQ4_XS GGUF](https://huggingface.co/unsloth/Qwen3.5-397B-A17B-GGUF) for llama.cpp RPC |
| [MiniMax M2.5](https://huggingface.co/MiniMaxAI/MiniMax-M2.5) | [mradermacher’s REAP 139B GGUF](https://huggingface.co/mradermacher/MiniMax-M2.5-REAP-139B-A10B-GGUF) for llama.cpp RPC |

## Images

See [image generation and editing](../guides/images.md) for the controls, adapters and download presets. The [image benchmarks](../knowledge/image-tests.md) compare speeds at different resolutions.

| API ID | Original model and community releases |
| --- | --- |
| `z-image-turbo` | [Tongyi’s Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) · [leejet’s GGUF](https://huggingface.co/leejet/Z-Image-Turbo-GGUF) |
| `qwen-image-edit` | [Qwen-Image-Edit 2511](https://huggingface.co/Qwen/Qwen-Image-Edit-2511) · [LightX2V’s Lightning release](https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning) |
| `qwen-rapid-sfw` and `qwen-rapid-nsfw` | [Phr00t’s Rapid AIO v23 merges](https://huggingface.co/Phr00t/Qwen-Image-Edit-Rapid-AIO) of Qwen-Image-Edit 2511 |
| `qwen-image-2.1` and `qwen-image-2.1-nsfw` | [Qwen-Image 2.1](https://huggingface.co/Qwen/Qwen-Image-2.1) · [Comfy-Org’s Turbo and full checkpoints](https://huggingface.co/Comfy-Org/Qwen-Image-2.1) · [AtomicChat’s text encoder](https://huggingface.co/AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF) |
| `ideogram-4.6` | [Ideogram’s 4.6 dev release for ComfyUI](https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy) |
| `chroma-uncanny` | [dawncreates’ UnCanny Flash GGUF](https://huggingface.co/dawncreates/UnCanny-Photorealism-Chroma-GGUF), a fine-tune of Lodestone’s Chroma1-HD |

[Pose transfer](../guides/images.md#pose-transfer) uses [MIUProject’s VNCCS Pose Studio adapter](https://huggingface.co/MIUProject/VNCCS_PoseStudio_QI2.1).

## Video and music

| API ID | Original model and files |
| --- | --- |
| `minimax-h3` | [MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) · [VideoRebirthAI’s HyperFlow H3 Flash](https://huggingface.co/VideoRebirthAI/hyperflow-h3-flash) · [Comfy-Org’s decoders](https://huggingface.co/Comfy-Org/MiniMax-H3) |
| `minimax-h3-nsfw` | [leejet’s full H3 GGUF](https://huggingface.co/leejet/MiniMax-H3-GGUF) with [Sentinel7’s adapter](https://huggingface.co/Sentinel7/h3) |
| `minimax-h3-singularity` | [Singularity V3 × 10ErosMax Ref2VA, TurboFusion INT8](https://huggingface.co/OliviaRossi/Minimax-H3-SingularityV3-x-10ErosMax-Ref2VA) · [Singularity V3](https://huggingface.co/DataifyResearch/Minimax-h3_Singularity_V3) · [10Eros-Max](https://huggingface.co/TenStrip/10Eros-Max) · [Turbo Fusion](https://huggingface.co/lightx2v/Minimax-H3-Turbo-Fusion) |
| `ltx-2.5` | [Lightricks’ LTX-2.5](https://huggingface.co/Lightricks/LTX-2.5) · [Unsloth’s distilled GGUF](https://huggingface.co/unsloth/LTX-2.5-GGUF) |
| `wan-2.2` | [Wan TI2V 5B](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B) · [QuantStack GGUF and VAE](https://huggingface.co/QuantStack/Wan2.2-TI2V-5B-GGUF) · [UMT5 encoder](https://huggingface.co/city96/umt5-xxl-encoder-gguf) |
| `wan-2.2-v2v` | [Wan 2.2 VACE-Fun A14B](https://huggingface.co/alibaba-pai/Wan2.2-VACE-Fun-A14B) · [QuantStack GGUF](https://huggingface.co/QuantStack/Wan2.2-VACE-Fun-A14B-GGUF) |
| `wan-2.2-animate` | [Wan 2.2 Animate 14B](https://huggingface.co/Wan-AI/Wan2.2-Animate-14B) · Comfy-Org [int8 model and UMT5](https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged), [CLIP Vision](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged) and [SDPose](https://huggingface.co/Comfy-Org/SDPose) · [Wan 2.1 decoder](https://huggingface.co/QuantStack/Wan2.2-T2V-A14B-GGUF/tree/main/VAE) · [LightX2V T2V v2 rank 64](https://huggingface.co/Kijai/WanVideo_comfy/tree/main/Lightx2v) |
| `wan-2.2-animate-2` | [Comfy-Org Wan Animate 2 Distilled int8](https://huggingface.co/Comfy-Org/Wan-Animate-2) · Uses the same encoders and decoder as Animate |
| `wan-2.2-i2v-remix-3` | [Wan 2.2 Remix I2V 3.0 GGUF](https://huggingface.co/BigDannyPt/Wan-2.2-Remix-GGUF/tree/main/I2V/v3.0) · Q4_K_M high and low |
| `wan-2.2-t2v`, `wan-2.2-i2v` | QuantStack [text model and shared 14B decoder](https://huggingface.co/QuantStack/Wan2.2-T2V-A14B-GGUF) · [image model](https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF) |
| Wan adapters | [Lightning T2V](https://huggingface.co/Kijai/WanVideo_comfy/tree/8260d429d19fd7a72304cad059160b95d843913f/LoRAs/Wan22-Lightning/old) · [Admin collection including Lightning I2V](https://huggingface.co/rahul7star/wan2.2Lora/tree/b8fcf2bd8e190dc2e369b108e1dbd4836f1da7d4/wan2.2) |
| `ace-music` | [ACE Music](https://acemusic.ai/) · [ACE Music V1 Flash model card](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash) · [Comfy-Org’s int8 checkpoint](https://huggingface.co/Comfy-Org/ACE-Music-V1-Flash) |

Review the [video model licenses](../guides/video.md#models-and-licenses) and [ACE Music terms](../guides/music.md#license) before downloading the files.

## Document search, chat tools and voice

| Task | Model and files |
| --- | --- |
| Document embeddings | [Qwen3-Embedding 0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) · [Qwen’s GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF) · `qwen3-embedding-0.6b` |
| Search result ranking | [Qwen3-Reranker 0.6B](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B) · [ggml-org’s GGUF](https://huggingface.co/ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF) · `qwen3-reranker-0.6b` |
| Chat helper | [Qwen3.5 4B](https://huggingface.co/Qwen/Qwen3.5-4B) · [ggml-org’s GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) · `qwen3.5-4b` |
| Speech to text | [Cohere Transcribe 2.0](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) · [Handy’s GGUF](https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf) |
| Read aloud | [Kokoro 82M by hexgrad](https://huggingface.co/hexgrad/Kokoro-82M) |

## Reproduce the setup

- [Download presets](https://github.com/blueandhack/binarystar/blob/main/models/pull.sh) list the exact repository names, file patterns and conversions.
- [Model configurations](https://github.com/blueandhack/binarystar/tree/main/llm/config) map API IDs to engines, context sizes and memory budgets.
- [Local inference benchmarks](../knowledge/index.md) link the hardware and test settings to the measured results.
