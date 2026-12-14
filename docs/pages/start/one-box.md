# Phase 1 · One box

Start with [a prepared pollux](hardware.md). Set `LLM_CONFIG=phase1.yaml` in `.env` and allow about 140 GB for the three starter models. Run the following commands from `~/binarystar`.

```sh
./models/pull.sh phase1           # gpt-oss-120b, Qwen3-Coder-Next, Qwen3.6-35B-A3B
make up                           # LLM_CONFIG=phase1.yaml
make password                     # set the hub login
make webui                        # Open WebUI on :3000, straight to llama-swap
curl localhost:8080/v1/models
```

Over Tailscale, point your editor and agents at `http://pollux:8080/v1`. llama-swap loads a model on its first request and unloads it after 30 idle minutes. Its web UI on `:8080` shows what is loaded.

## Backends

To try ROCm against Vulkan, set `LLM_IMAGE` to the `rocm-10.0` tag (kyuz0's current stable ROCm build; the 7.x images are gone), then run `make up`. Compare with `make bench MODEL=<id>`. Vulkan RADV usually wins on generation and ROCm on prompt processing. Pin whichever wins by its dated tag (`docker.io/kyuz0/amd-strix-halo-toolboxes` lists them).

Leave the BIOS/OS power profile on high.

Continue to [the gateway and two nodes](two-nodes.md).
