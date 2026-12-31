---
title: "MINISFORUM MS-S1 MAX BIOS and Linux setup"
description: "Prepare a Ryzen AI Max+ 395 mini PC for local LLMs. Set UMA memory, install Ubuntu Server or Fedora and check the Radeon 8060S GPU and 10 GbE link."
keywords: ["MINISFORUM MS-S1 MAX", "AMD Ryzen AI Max+ 395", "Radeon 8060S", "UMA frame buffer", "Ubuntu Server", "Fedora"]
---

# Phase 0 · MS-S1 MAX BIOS and Linux setup {#phase-0-hardware-and-os}

The lab uses two [MINISFORUM MS-S1 MAX](https://store.minisforum.com/products/minisforum-ms-s1-max-mini-pc) mini PCs. Each has an [AMD Ryzen AI Max+ 395](https://www.amd.com/en/products/processors/laptop/ryzen/ai-300-series/amd-ryzen-ai-max-plus-395.html) processor (Strix Halo) with integrated Radeon 8060S graphics. The CPU and GPU share 128 GB of memory on each machine.

You can [run local models on one mini PC](one-box.md) before adding a second. For [two nodes](two-nodes.md), use one 10 GbE port on each for the direct link and the other for the home network. DeepSeek's faster engine in [cluster mode](cluster.md#strixfold) also needs two USB4 cables between the front ports. See [memory limits](../architecture/memory.md) to check which models fit together.

On each machine, update the BIOS, set the GPU memory reservation (UMA) as low as it goes and install headless Ubuntu or Fedora.

## Optional desktop shelf

The [shelf guide and print files](https://github.com/blueandhack/binarystar/tree/main/shelf) cover a two-tier rack for the MS-S1 MAX. Print the small joint test first. One rack uses two identical halves, two M3 × 10 mm or 12 mm screws and two nuts. It takes up 254 × 222 mm of desk space before cables.

This is a prototype. Check the supports and compare cooling under load with the boxes apart and in the rack. Keep the front and top intakes and rear exhaust clear. Add racks side by side only.

## Prepare the installer

**Back up anything you want to keep first.** The wizard overwrites the USB stick. Booting it erases the selected drive on the box, including Windows.

Press Delete at startup. In **Setup → Advanced → AMD CBS → NBIO Common Options → GFX Configuration**, select **UMA Specified** and the smallest frame buffer. Use Performance mode and leave Secure Boot on.

To install with no screen, make the USB stick on a Mac with the wizard. It asks for the hostname, login, SSH key, Wi-Fi and which drive to erase, builds a self-installing Ubuntu Server 26.04.1 image, and writes and checks the stick:

```sh
./host/usb-wizard.sh              # run in the Terminal app; needs Homebrew
```

Keep a network cable from the box to the router during the install: the installer needs internet, and if it can't join Wi-Fi it stops where nobody can see it. The wizard can add Wi-Fi for afterwards. It lists networks to pick from and can use the password the Mac already saved.

Watch both installs live from the Mac:

```sh
./host/watch-install.py           # each install step, the error log if one fails, then "ready: ssh castor"
```

Press F7 at boot to select the USB stick. After the machine powers off, remove the stick before powering it on again to avoid repeating the install.

After boot, connect to castor with `ssh <user>@castor.local`. `host/make-autoinstall-iso.sh` is the same build without the menus. Plug one 10GbE port into the home LAN and run a short Cat6a cable between the second ports.

## Prepare each host

From a local checkout on the Mac, copy the committed tree to each freshly installed box. For a single box, start with pollux and skip castor. Use the SSH names you configured during installation.

```sh
git archive HEAD | ssh pollux 'mkdir -p ~/binarystar && tar -xf - -C ~/binarystar'
git archive HEAD | ssh castor 'mkdir -p ~/binarystar && tar -xf - -C ~/binarystar'
```

On each new box, run these commands once.

```sh
cd ~/binarystar
cp .env.example .env
```

Edit the local `.env` before continuing. Set `NODE` to the box name, choose `phase1.yaml` for pollux alone or the matching box configuration for [two nodes](two-nodes.md), and check `MODELS_DIR`. Replace the `change-me` values with separate secrets. Keep the `sk-` prefix on the LiteLLM master key. See the [configuration reference](../reference/settings.md).

`setup.sh` adds `amdgpu.gttsize` and `ttm.pages_limit` sized to `GTT_GB` (default 114 GiB, which leaves the OS about 8 GiB), plus `amd_iommu=off` as kyuz0's guide does. That last flag disables the NPU and DMA protection; set `IOMMU_OFF=0` to keep the IOMMU on. The guide was tested on newer kernels (Fedora 43 with 6.18, Ubuntu 25.10 with mainline 6.18). If GPU memory looks wrong on Ubuntu 24.04's stock kernel, try a newer one first.

```sh
sudo ./host/setup.sh              # kernel limits, crash reboot, udev rules, Docker, Tailscale
sudo ./host/zram.sh               # swap in compressed RAM instead of a swap file on disk
sudo ./host/direct-link.sh        # on each box; any port works (it installs bstar-uplink)
sudo reboot
```

## Checks

Reconnect after reboot. Run these from `~/binarystar`.

```sh
cd ~/binarystar
sudo tailscale up --ssh
make check
make firewall
```

Look for the GPU device nodes, the expected TTM limit and Tailscale connectivity. The peer link needs both machines online. Check the container OOM score again after starting the server.

Never forward a model port to the internet. Reach the boxes over Tailscale.

## Prepare model downloads

The download script uses the Hugging Face CLI as the login user. Ubuntu setup installs `pipx`. Install it first on other distributions if needed. For a fresh machine using the default `MODELS_DIR`, run the following once. Substitute your chosen directory if it differs.

```sh
pipx install huggingface_hub
sudo install -d -o "$(id -u)" -g "$(id -g)" /srv/models
mkdir -p /srv/models/binarystar
```

Creating `binarystar/` as the login user keeps the directory writable for the pose and reference libraries when Open WebUI mounts it.

For gated repositories and the hub’s downloader, run `~/.local/bin/hf auth login` as the login user **before the first `make up`**. The fetcher mounts `~/.cache/huggingface/token` as a file. If the path is missing, Docker can create a directory there and block a later login. Keep the token in the Hugging Face cache.

The pollux and images presets include the gated `ideogram-ai/Ideogram-4.6-dev-Comfy` repository. Check access with the same account before [Phase 2](two-nodes.md).

## Swap and recovery

`zram.sh` replaces Ubuntu's `/swap.img` with up to 16 GB of swap in compressed RAM (zram, zstd), so nothing from memory is written to disk, while idle memory can still make room when a big model loads; it zeroes, deletes and trims the old swap file (`./host/zram.sh status` shows the result). Under heavy pressure that frees a little less than disk swap; GPU memory can't be swapped either way. New installs from `host/make-autoinstall-iso.sh` get no swap file.

The GPU and the OS share the same memory, and memory the GPU holds is not counted against any process. When a model filled the GPU at a 120 GiB limit, the kernel killed Wi-Fi, the NAS client, LiteLLM, Postgres and Grafana before the model server, then crashed; Ubuntu's crash-dump kernel then hung, and the box stayed off the network until someone pressed its power button. Four settings keep that from happening again:

- the 114 GiB limit above;
- the model servers (`llm`, the cluster server and the RPC worker) run with `oom_score_adj` 1000, so when memory runs out they are killed first and the rest of the box keeps running;
- `setup.sh` turns kdump off and sets `kernel.panic = 10`, so a kernel crash reboots the box after 10 seconds;
- the board's hardware watchdog (`sp5100_tco`, which Ubuntu blacklists; `bstar-watchdog.service` loads it) resets the box if the kernel freezes without crashing. systemd feeds it every 30 seconds, so it fires only when nothing runs at all. Tested on castor: left unfed, the board reset itself after 60 seconds and booted normally.

The watchdog does not catch a box that is alive but useless (for example, every service killed for lack of memory). The first two settings are what prevent that. `make check` shows all four.

Continue to [one box](one-box.md) or [two nodes](two-nodes.md).
