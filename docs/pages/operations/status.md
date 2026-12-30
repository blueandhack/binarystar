---
title: "Check GPU memory and local LLM server health"
description: "Read GPU, model and storage measurements in the hub or terminal. Compare both nodes and check memory use by model and container."
---

# Checking on things

```sh
./host/status.py                  # from the Mac or either box; --watch refreshes every 30s
```

It shows whether each box and its services are up, which models are loaded, GPU memory and disk; every download with speed and time left; models missing from the NAS; and background jobs with their last log line. [Grafana (Phase 4)](monitoring.md) shows the same over time.

The script uses non-interactive SSH. From a Mac it uses `castor` and `pollux` as configured in SSH. Between hosts it uses `castor-link` and `pollux-link`. If readings are missing, check that SSH works without a password prompt and that Prometheus is running on pollux.

## Compare the two boxes

In the [hub](../guides/hub.md), open **Status** and scroll to **Boxes**. Check **GPU memory** for room to load a model and **Model drive** for room to download its files. Expand **Services** for the memory used by each container.

[![Side-by-side GPU, memory, storage and network readings for pollux and castor](../assets/screenshots/boxes.webp)](../assets/screenshots/boxes.webp)

*In this example, pollux has more GPU memory free. Check the [model’s memory requirements](../architecture/memory.md) before loading it alongside another model.*

## What each model and service costs in memory

`host/memory.py` runs every 15 s on each box (a systemd timer; `make memory` installs it once per box and prints the numbers). It reads each process's GPU memory from the amdgpu driver and matches it to the llama-swap model it serves, by the port on its command line, or `HALOGEN_API_PORT` for Halogen, which serves on an inner port, and the halves' port for StrixFold's second half; cluster mode counts as `cluster` on both boxes.

It reads each container's RAM from its cgroup, less the file cache it could drop, as `docker stats` does. Model weights sit in GPU memory, which no container's RAM includes, so nothing counts twice. In the hub's request-path diagram each model in **In memory** shows its GPU memory, and each service shows its RAM beside its name (Open WebUI with its helpers: Docling, Kokoro, jupyter, SearXNG, Playwright, the video bridge and, when on, the VPN; LiteLLM with its Postgres; llama-swap with the model servers' CPU side).

Each box's card lists every container's RAM. It also notes which of the host's veth interfaces is each running container's, so the hub can read that container's traffic itself for the diagram. It runs on the host, not in a container, because seeing every process and naming every container needs the host; no container gets Docker's socket for it.

It writes `ops/textfile/bstar_memory.prom`; readings older than two minutes are not shown.

```sh
make memory                       # on each box, once: the timer, then what each model and container uses now
sudo ./host/memory.py             # the same numbers again
```
