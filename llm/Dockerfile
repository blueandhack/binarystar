# kyuz0's Strix Halo llama.cpp build plus llama-swap, so one container loads
# models on request. Base image is chosen in .env (LLM_IMAGE): vulkan-radv or rocm-10.0.
# Also AMD's Loom engine (loom-serve), which some models use instead of llama.cpp: see
# README, "Engines".
ARG LLM_IMAGE=docker.io/kyuz0/amd-strix-halo-toolboxes:vulkan-radv

FROM alpine:3 AS swap
ARG LLAMA_SWAP_VERSION=280
RUN apk add --no-cache curl tar \
 && curl -fsSL "https://github.com/mostlygeek/llama-swap/releases/download/v${LLAMA_SWAP_VERSION}/llama-swap_${LLAMA_SWAP_VERSION}_linux_amd64.tar.gz" \
    | tar -xz -C /usr/local/bin llama-swap

FROM ${LLM_IMAGE}
ARG LOOM_VERSION=0.3.0
COPY --from=swap /usr/local/bin/llama-swap /usr/local/bin/llama-swap
RUN python3 -m venv /opt/loom \
 && /opt/loom/bin/pip install --no-cache-dir "hrx-loom==${LOOM_VERSION}" \
 && ln -s /opt/loom/bin/loom-serve /usr/local/bin/loom-serve
# Halogen models run in their own containers, started through halogen-ctl (halogen/ctl.py).
COPY halogen/run.py /usr/local/bin/halogen-run
EXPOSE 8080
ENTRYPOINT ["llama-swap", "--listen", "0.0.0.0:8080", "--config", "/config/llama-swap.yaml", "--watch-config"]
