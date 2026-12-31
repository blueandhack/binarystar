<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/animated/intro-on-dark.svg">
    <img src="assets/logo/animated/intro-on-light.svg" alt="Binary Star: castor's ring draws round pollux's disc and slides aside into the logo" width="540">
  </picture>
</h1>

Binary Star serves local language models to chat and coding agents through one OpenAI-compatible endpoint. Open WebUI also runs tools, makes and edits images, makes short videos and songs, and gives each account an [Assistant](docs/pages/guides/assistant.md) for mail, calendar and briefs. The two MINISFORUM MS-S1 MAX boxes, **castor** and **pollux**, each have an AMD Ryzen AI Max+ 395 (Strix Halo), Radeon 8060S graphics and 128 GB of unified memory.

[Project home](https://binarystarlab.com/) · **[Read the documentation](https://binarystarlab.com/docs/)** · [Install](docs/pages/start/hardware.md) · [Connect an app](docs/pages/guides/clients.md) · [Troubleshoot](docs/pages/operations/troubleshooting.md)

[![Binary Star hub showing two active requests, GPU memory and the last backup](docs/pages/assets/screenshots/status.webp)](docs/pages/assets/screenshots/status.webp)

*[Browse the hub screenshots](https://binarystarlab.com/#hub) with sample data. See [request routing](docs/pages/guides/hub.md), [client setup](docs/pages/guides/clients.md) and the [model library](docs/pages/guides/models.md).*

## How it works

```text
Open WebUI or API client
           │
    LiteLLM on pollux
           ├── llama-swap on pollux ── local models
           └── private 10 GbE link ─── llama-swap on castor ── local models
```

Pollux hosts chat, the gateway and monitoring. Both boxes serve models and run the same hub. For `qwen4-35b-a3b`, `qwen4-35b-code` and `qwen4-35b`, LiteLLM picks the less busy copy and prefers castor on a tie. If one box’s model server is stopped, [the other answers](docs/pages/guides/choosing.md#which-box-answers).

The lab measures about 215 GB/s of memory bandwidth per box. A model that fits on one box runs faster there. Compare [Qwen4 on one box](docs/pages/knowledge/engines.md) with [DeepSeek V4.1 Flash on two](docs/pages/knowledge/deepseek.md). [Cluster mode](docs/pages/start/cluster.md) puts both boxes to work when a model needs the extra memory: DeepSeek writes code at about 78 tokens/s there, over two USB4 cables between the boxes, and answers for the default chat model and the Assistant meanwhile.

## Get started

1. **[Phase 0 · Hardware and OS](docs/pages/start/hardware.md)** covers BIOS settings, the USB installer, host setup and [checks](docs/pages/start/hardware.md#checks). Back up the target drive before booting the installer.
2. **[Phase 1 · One box](docs/pages/start/one-box.md)** starts pollux with three models and Open WebUI.
3. **[Phase 2 · Two nodes](docs/pages/start/two-nodes.md)** adds castor, LiteLLM and per-app keys. Check [which files the presets install](docs/pages/start/two-nodes.md#model-downloads) before choosing the default [Swift-Qwen4](docs/pages/knowledge/swift.md).
4. **[Phase 3 · Cluster mode](docs/pages/start/cluster.md)** is optional. It temporarily dedicates both boxes to one model.
5. **[Phase 4 · Monitoring](docs/pages/operations/monitoring.md)** adds Grafana, Prometheus and alerts.

## Use a running lab

Open [pollux.local](http://pollux.local/) or [castor.local](http://castor.local/) on the home network. Over Tailscale, use [pollux](http://pollux/) or [castor](http://castor/). Each hub has its own [sign-in](docs/pages/architecture/access.md#signing-in).

- **Status** shows health, loaded models, memory, power and live request traffic.
- **Connect** lists model IDs, endpoints and client examples. Apps use `http://pollux:4000/v1` with their own key.
- **Models** lets you [download, copy and serve models](docs/pages/guides/models.md).
- **Containers** and **Upkeep** show service health, versions and pending upgrades.
- **Assistant** shows each chat account’s connections and daily check.

From the Mac or either box, run `./host/status.py --watch` to check both hosts every 30 seconds.

## Documentation

| Topic | Pages |
| --- | --- |
| Hardware | [3D-printable two-tier shelf for the MS-S1 MAX](shelf/README.md) |
| Architecture | [Layout](docs/pages/architecture/layout.md) · [Network](docs/pages/architecture/network.md) · [Firewall](docs/pages/architecture/access.md) · [Sharing memory](docs/pages/architecture/memory.md) |
| Chat | [Choosing a model](docs/pages/guides/choosing.md) · [Chat page settings](docs/pages/guides/chat.md) · [The Assistant](docs/pages/guides/assistant.md) · [The models’ terminal](docs/pages/guides/terminal.md) · [Temporary chats](docs/pages/guides/temporary-chats.md) · [VPN for the chat page’s tools](docs/pages/guides/vpn.md) |
| Media | [Images](docs/pages/guides/images.md) · [Video](docs/pages/guides/video.md) · [Music](docs/pages/guides/music.md) |
| Operations | [Hub](docs/pages/guides/hub.md) · [Monitoring](docs/pages/operations/monitoring.md) · [NAS storage](docs/pages/operations/storage.md) · [Outside traffic](docs/pages/operations/monitoring.md#what-goes-outside) · [Backups](docs/pages/operations/backups.md) · [Updates and vulnerabilities](docs/pages/operations/updates.md) |
| Reference | [Commands](docs/pages/reference/commands.md) · [Configuration](docs/pages/reference/settings.md) · [Endpoints](docs/pages/reference/endpoints.md) |
| Benchmarks | [Speed](docs/pages/knowledge/speed.md) · [Edits](docs/pages/knowledge/edits.md) · [Engines](docs/pages/knowledge/engines.md) · [Images](docs/pages/knowledge/image-tests.md) · [Video](docs/pages/knowledge/video-tests.md) · [Music](docs/pages/knowledge/ace-music.md) |
| Engineering notes | [Design decisions](docs/pages/knowledge/decisions.md) · [Uncensored models](docs/pages/knowledge/uncensored.md) · [Pi-adapted Qwen4](docs/pages/knowledge/pi.md) · [Swift](docs/pages/knowledge/swift.md) · [Block drafter](docs/pages/knowledge/block-drafter.md) · [ThinkingCap](docs/pages/knowledge/thinkingcap.md) · [Mistral 5 Nano](docs/pages/knowledge/nemochonk.md) · [DeepSeek V4.1 Flash](docs/pages/knowledge/deepseek.md) · [Experiments](docs/pages/knowledge/experiments.md) |

## Preview the docs

With Python 3.11 or newer, run these commands from the repository root. No lab hardware or `.env` is required.

```sh
cd docs
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python build.py
.venv/bin/python -m http.server --bind 127.0.0.1 --directory public 8000
```

Open the [homepage](http://127.0.0.1:8000/) or [handbook](http://127.0.0.1:8000/docs/). Edit the homepage in [docs/home](docs/home/), Markdown in [docs/pages](docs/pages/) and navigation in [docs/zensical.toml](docs/zensical.toml). Run `.venv/bin/python build.py` from `docs/` again to check links and rebuild `docs/public/`. For a live preview of just the handbook, use `.venv/bin/zensical serve`.

## License

Built by [yujia.dev](https://yujia.dev/) · [Model credits and resources](docs/pages/reference/model-credits.md)

[MIT](LICENSE) covers this repository. The models, llama.cpp, llama-swap, Loom, Halogen, LiteLLM, Open WebUI and Grafana retain their own licenses. Halogen is proprietary and free to use under its own EULA.
