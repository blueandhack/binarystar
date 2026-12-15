# kyuz0's Strix Halo llama.cpp build plus llama-swap, so one container loads
# models on request. Base image is chosen in .env (LLM_IMAGE): vulkan-radv or rocm-10.0.
# Also stable-diffusion.cpp's sd-server, for the image models, and AMD's Loom engine (loom-serve),
# which some models use instead of llama.cpp: see README, "Engines".
ARG LLM_IMAGE=docker.io/kyuz0/amd-strix-halo-toolboxes:vulkan-radv

FROM alpine:3@sha256:69447917796609cfd4bc55d0e4989e311549510ca3c5ee4eb768e25dce5f78bc AS swap
ARG LLAMA_SWAP_VERSION=283
RUN apk add --no-cache curl tar \
 && curl -fsSL "https://github.com/mostlygeek/llama-swap/releases/download/v${LLAMA_SWAP_VERSION}/llama-swap_${LLAMA_SWAP_VERSION}_linux_amd64.tar.gz" \
    | tar -xz -C /usr/local/bin llama-swap

# stable-diffusion.cpp's sd-server, for the image models (README, "Images"): the upstream Vulkan
# build, pinned to a release and its SHA-256. It runs on the same RADV driver as llama.cpp.
# Upstream builds it on Ubuntu 24.04 since master-1217 (26.04 before); the image here is newer than
# both, so either runs. A new SD_CPP_VERSION needs that release's SHA-256 (README, "Images").
FROM alpine:3@sha256:69447917796609cfd4bc55d0e4989e311549510ca3c5ee4eb768e25dce5f78bc AS sd
ARG SD_CPP_VERSION=master-1247-bb5af6a
ARG SD_CPP_UBUNTU=24.04
ARG SD_CPP_SHA256=f6edff1c512b77f1a13d164b5a7f94417418e684f9cbc2c07cb6994058732eed
RUN apk add --no-cache curl unzip \
 && curl -fsSL -o /sd.zip "https://github.com/leejet/stable-diffusion.cpp/releases/download/${SD_CPP_VERSION}/sd-master-${SD_CPP_VERSION##*-}-bin-Linux-Ubuntu-${SD_CPP_UBUNTU}-x86_64-vulkan.zip" \
 && echo "${SD_CPP_SHA256}  /sd.zip" | sha256sum -c - \
 && unzip -q /sd.zip -d /opt/sd && chmod 755 /opt/sd/sd-server /opt/sd/sd-cli

FROM ${LLM_IMAGE}
ARG LOOM_VERSION=0.3.0
COPY --from=swap /usr/local/bin/llama-swap /usr/local/bin/llama-swap
COPY --from=sd /opt/sd /opt/sd
RUN printf '#!/bin/sh\nLD_LIBRARY_PATH=/opt/sd exec /opt/sd/sd-server "$@"\n' > /usr/local/bin/sd-server \
 && chmod 755 /usr/local/bin/sd-server
RUN python3 -m venv /opt/loom \
 && /opt/loom/bin/pip install --no-cache-dir "pip>=26.2.0,<27" \
 && /opt/loom/bin/pip install --no-cache-dir "hrx-loom==${LOOM_VERSION}" \
 && ln -s /opt/loom/bin/loom-serve /usr/local/bin/loom-serve
# Halogen, Gufo and ComfyUI models run in their own containers, started through halogen-ctl
# (halogen/ctl.py). comfyui-run is the same program, named so the hub can tell the engines apart.
COPY halogen/run.py /usr/local/bin/halogen-run
RUN ln -s halogen-run /usr/local/bin/comfyui-run
EXPOSE 8080
ENTRYPOINT ["llama-swap", "--listen", "0.0.0.0:8080", "--config", "/config/llama-swap.yaml", "--watch-config"]
