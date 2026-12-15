# ComfyUI, for the image models that run on it instead of stable-diffusion.cpp (README, "Images").
# make up builds it as binarystar/comfyui on a box whose llama-swap config has a comfyui-run entry,
# and halogen-ctl (halogen/ctl.py) starts one container per model from it, as it does for Halogen.
#
# PyTorch from AMD's TheRock builds for Strix Halo (gfx1151), which ship ROCm inside the wheels, so the
# image needs no ROCm of its own. ComfyUI is pinned to a release; its other Python packages are what
# its requirements.txt resolves to at build time. gguf is for models/qwen3vl_uncensored.py, which
# models/pull.sh runs in this image.
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
ARG COMFYUI_VERSION=v0.48.0
ARG TORCH_INDEX=https://rocm.nightlies.amd.com/v2/gfx1151/
ARG TORCH_BUILD=rocm7.13.0a20260513
RUN apt-get update \
 && apt-get install -y --no-install-recommends git libgl1 libglib2.0-0 libgomp1 \
 && rm -rf /var/lib/apt/lists/*
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10
RUN pip install --no-cache-dir --root-user-action=ignore --index-url ${TORCH_INDEX} \
      "torch==2.10.0+${TORCH_BUILD}" "torchvision==0.25.0+${TORCH_BUILD}" "torchaudio==2.10.0+${TORCH_BUILD}"
RUN git clone --depth 1 --branch ${COMFYUI_VERSION} https://github.com/Comfy-Org/ComfyUI /opt/comfyui \
 && rm -rf /opt/comfyui/.git \
 && pip install --no-cache-dir --root-user-action=ignore -r /opt/comfyui/requirements.txt \
 && pip install --no-cache-dir --root-user-action=ignore "gguf==0.19.0" \
 && pip check
# Fixes for vulnerabilities the weekly scan finds (host/updates.py scan), after the steps above so
# PyTorch's layers stay cached. Pillow comes with torchvision from AMD's index, whose copy stops at
# 12.2, and ComfyUI's Pillow>=10.1 accepts it, so take it from PyPI: a floor, the next major as a
# ceiling, pip check stops the build if anything no longer fits. System packages: every update
# Debian has for them.
RUN pip install --no-cache-dir --root-user-action=ignore \
      "pillow>=13.0.0,<14" "fsspec>=2026.6.0,<2027" "filelock>=4.2.1,<5" \
 && pip check \
 && apt-get update \
 && apt-get install -y --only-upgrade --no-install-recommends \
      $(apt-get -s upgrade | awk '/^Inst / && / \([^ ]+ (Debian|Ubuntu)[-:]/ {print $2}') \
 && rm -rf /var/lib/apt/lists/*
COPY extra_model_paths.yaml /opt/comfyui/extra_model_paths.yaml
COPY binarystar_nodes /opt/comfyui/custom_nodes/binarystar_nodes
RUN useradd -m -u 1000 comfy
USER comfy
WORKDIR /opt/comfyui
# halogen-ctl adds --listen 127.0.0.1 --port <port>, and puts what ComfyUI writes in RAM (ctl.py).
# --disable-metadata: no prompt or workflow inside the PNGs it saves.
ENTRYPOINT ["python3", "main.py", "--disable-auto-launch", "--disable-metadata"]
