<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/animated/intro-on-dark.svg">
    <img src="assets/logo/animated/intro-on-light.svg" alt="Binary Star: castor's ring draws round pollux's disc and slides aside into the logo" width="540">
  </picture>
</h1>

Two Minisforum MS-S1 MAX boxes (Ryzen AI Max+ 395, 128GB unified memory each), **castor** and **pollux**, serving local LLMs behind one OpenAI-compatible endpoint. Everything that runs on them is in this repo, so either box can be rebuilt with `make up`.

**Start here: http://pollux.local** (or castor.local; over Tailscale, http://pollux). The hub opens with what needs attention, live totals (tokens per second, requests, GPU memory and power, the last backup) and a live diagram of how it all connects: each box's Docker networks and the containers on them, how a request flows (client, Open WebUI or LiteLLM, llama-swap on each box, castor's over the link, and the models in memory, each line moving while traffic really crosses it), and how the chat tools leave home (search, page reading and code each inside their own NordVPN tunnel, with the city it is in now; everything else by the home connection). Each service's version sits on its box's top edge, like a revision mark (a tunnel's tools on their own): what `host/updates.py` learned from the service in the last hour, llama-swap's and Halogen's from the box's versions, cluster mode's from llama.cpp. The hub reads two things live, every few seconds: the bytes through each container's network (its veth on the host, which `host/memory.py` names), and the requests llama-swap is passing to a model, from its event stream, whatever the engine. So the chat page's line moves while a browser uses it, a tunnel's while its tool fetches and a box's while it answers, faster the more bytes it carries, and each stops within seconds. Open WebUI and apps both reach LiteLLM; while both are busy at once, the apps line moves only when LiteLLM carries clearly more than Open WebUI does. Below that: each box's GPU memory, power, drive, downloads and updates; every container on both boxes, running or stopped, with its image and version, state and health, uptime, restarts, CPU and RAM, and whether a newer image or a vulnerability fix waits (a crashed, restarting or unhealthy container is also listed under Attention); every model with its id, context, speed and a copyable curl, Python or agent setting; every endpoint with who can reach it and its login; updates, vulnerabilities and versions side by side; and the commands worth remembering. On a phone or tablet (under 980 px) nothing is left out: the diagram is redrawn in one column, each model and endpoint row stacks its fields, each container takes three short lines, and the Services line shows every container when you tap it (on any screen). On a computer the diagram is sized to the window's height, so the whole of it fits on one screen; it shrinks for a short window, but never below 0.72 of its size (792 px tall), where its smallest labels are still readable. On a large screen (1800 px and wider) the page widens to 1760 px (2200 px from 2400 px): the diagram and the two boxes sit side by side (the boxes take whatever width the diagram doesn't need), and the containers split into two halves; the Models page goes into two columns, Download and Library on the left, the Guide, Downloads and drives on the right. Live numbers come from Prometheus on pollux. It serves the same facts as tools for the chat page (`/mcp`). A bar at the top switches between this status page and the Models page (`/models/`, see Getting more models), which the hub serves too, and both ask for the box's password (see Signing in). `hub/hub.py` runs on port 80 on both boxes and starts with `make up`; `make hub` restarts it.

Speed is limited by memory bandwidth (about 215 GB/s measured), so the lab runs mixture-of-experts models and skips dense 70B ones. The second box adds memory, not speed: a model that fits on one box runs faster there than split across two.

## Layout

| Path | What it is | Runs on |
| --- | --- | --- |
| `host/` | Phase 0 setup: kernel GPU-memory limits, device access, Docker, Tailscale, private link, and the login welcome (`motd.py`) | both |
| `llm/` | Model server: kyuz0's Strix Halo llama.cpp image plus llama-swap and Loom, on `:8080` | both |
| `llm/halogen/` | `halogen-ctl`, which starts Halogen, Gufo and ComfyUI containers for llama-swap (README, Engines) | both |
| `llm/config/` | Which models each box serves: `phase1.yaml`, `castor.yaml`, `pollux.yaml` | both |
| `models/pull.sh` | Downloads the model files the configs expect | both |
| `hub/hub.py` | The hub on port 80: every service, its address and status; serves the Models page at `/models/`, behind one password per box (`make password`) | both |
| `models/fetcher.py` | The Models page, which the hub serves at `/models/`: the model library (NAS and both boxes, with model cards), and downloads from any Hugging Face link. It runs on `:8090`, which answers only the hub and the other box | both |
| `models/nas.sh` | Copies models to and from the Synology NAS | both |
| `host/uplink.sh` | Finds which port has the link and which the router, on any port, and shares a router cable between the boxes (`make uplink`) | both |
| `host/firewall.sh` | Host firewall: the model servers, fetcher and Prometheus answer Tailscale and the link only; the home network gets ssh, the hub and the pages with a login (`make firewall`) | both |
| `host/zram.sh` | Swap in compressed RAM (zram) instead of a swap file on disk | both |
| `host/updates.py` | Hourly check for Ubuntu, firmware and image updates and version drift, weekly Trivy vulnerability scan; Grafana and the hub show the results (`make updates`) | both |
| `host/images.py` | The hub's Upgrade button: pulls newer images and restarts the containers that use them, at a quiet moment (`make images`) | both |
| `host/cleanup.py` | Weekly: removes the images no container uses and no compose file, Dockerfile or `.env` pin names any more, the ones each pull and rebuild leaves behind (`make cleanup`) | both |
| `host/memory.py` | Every 15 s: GPU memory each loaded model holds, and every container's state, health, uptime, restarts, CPU and RAM, for the hub (`make memory`) | both |
| `host/status.py` | One command that shows everything: boxes, loaded models, downloads, NAS copies, jobs | Mac or either box |
| `gateway/` | LiteLLM gateway (`:4000`, per-app keys, usage logs) and Open WebUI (`:3000`) | pollux |
| `cluster/` | Phase 3: one huge model split across both boxes over llama.cpp RPC, on castor `:8081` | both |
| `ops/` | node_exporter on both, Prometheus (`:9090`) and Grafana (`:3001`) on pollux | both / pollux |
| `bench/` | Speed test of a model against your own prompts | anywhere |
| `assets/logo/` | The logo as SVG: mark, lockups for light and dark backgrounds, favicon, and each box's own mark (`pollux-*.svg`: the disc split by the ring; `castor-*.svg`: the ring holding the sliver). `*-small-*` is drawn heavier for 32 px and below; `terminal/` holds the marks as terminal art; `animated/` the intro animation (pollux and castor orbit and lock into the Eclipse), once or looping, whose opening also plays in the hub's and Models page's headers; `model-icons/` each box's mark as the chat page shows it beside a model | |

## Phase 0: hardware and OS

On each box: update the BIOS, set BIOS GPU memory (UMA) as low as it goes, and install headless Ubuntu or Fedora.

To install with no screen, make the USB stick on a Mac with the wizard. It asks for the hostname, login, SSH key, Wi-Fi and which drive to erase, builds a self-installing Ubuntu Server 26.04.1 image, and writes and checks the stick:

```sh
./host/usb-wizard.sh              # run in the Terminal app; needs Homebrew
```

Keep a network cable from the box to the router during the install: the installer needs internet, and if it can't join Wi-Fi it stops where nobody can see it. The wizard can add Wi-Fi for afterwards. It lists networks to pick from and can use the password the Mac already saved.

Watch both installs live from the Mac:

```sh
./host/watch-install.py           # each install step, the error log if one fails, then "ready: ssh castor"
```

The box installs by itself, powers off, and is then reachable as `ssh <user>@castor.local`. `host/make-autoinstall-iso.sh` is the same build without the menus. Plug one 10GbE port into the home LAN and run a short Cat6a cable between the second ports.

```sh
git clone <this repo> ~/binarystar && cd ~/binarystar
cp .env.example .env              # set NODE, LLM_CONFIG, MODELS_DIR, secrets
sudo ./host/setup.sh              # kernel limits, crash reboot, udev rules, Docker, Tailscale
sudo ./host/zram.sh               # swap in compressed RAM instead of a swap file on disk
sudo ./host/direct-link.sh                 # on each box; any port works (it installs bstar-uplink)
sudo reboot
sudo tailscale up --ssh
make check
```

`zram.sh` replaces Ubuntu's `/swap.img` with up to 16 GB of swap in compressed RAM (zram, zstd), so nothing from memory is written to disk, while idle memory can still make room when a big model loads; it zeroes, deletes and trims the old swap file (`./host/zram.sh status` shows the result). Under heavy pressure that frees a little less than disk swap; GPU memory can't be swapped either way. New installs from `host/make-autoinstall-iso.sh` get no swap file.

`setup.sh` adds `amdgpu.gttsize` and `ttm.pages_limit` sized to `GTT_GB` (default 114 GiB, which leaves the OS about 8 GiB), plus `amd_iommu=off` as kyuz0's guide does. That last flag disables the NPU and DMA protection; set `IOMMU_OFF=0` to keep the IOMMU on. The guide was tested on newer kernels (Fedora 43 with 6.18, Ubuntu 25.10 with mainline 6.18). If GPU memory looks wrong on Ubuntu 24.04's stock kernel, try a newer one first.

The GPU and the OS share the same memory, and memory the GPU holds is not counted against any process. When a model filled the GPU at a 120 GiB limit, the kernel killed Wi-Fi, the NAS client, LiteLLM, Postgres and Grafana before the model server, then crashed; Ubuntu's crash-dump kernel then hung, and the box stayed off the network until someone pressed its power button. Four settings keep that from happening again:

- the 114 GiB limit above;
- the model servers (`llm`, the cluster server and the RPC worker) run with `oom_score_adj` 1000, so when memory runs out they are killed first and the rest of the box keeps running;
- `setup.sh` turns kdump off and sets `kernel.panic = 10`, so a kernel crash reboots the box after 10 seconds;
- the board's hardware watchdog (`sp5100_tco`, which Ubuntu blacklists; `bstar-watchdog.service` loads it) resets the box if the kernel freezes without crashing. systemd feeds it every 30 seconds, so it fires only when nothing runs at all. Tested on castor: left unfed, the board reset itself after 60 seconds and booted normally.

The watchdog does not catch a box that is alive but useless (for example, every service killed for lack of memory). The first two settings are what prevent that. `make check` shows all four.

Never forward a model port to the internet. Reach the boxes over Tailscale.

## Network: any cable, any port

Wi-Fi is the slow part of this lab: about 10 MB/s for downloads and 15 MB/s to the NAS, with 300 ms pings when it's busy. Cables fix that, and the `bstar-uplink` service (`host/uplink.sh`, installed by `direct-link.sh` or `make uplink`) works out what each cable is for, so they can go into any port, in any order, at any time:

```sh
./host/uplink.sh               # this box: each port, its role, where traffic goes
journalctl -u bstar-uplink     # every change, with times
```

Every 5 seconds each box looks at its Ethernet ports. A port that gets an address from the router (DHCP) is a **router port**. A port with a cable but no DHCP for 10 seconds is the **link** to the other box: it gets the box's link address (castor 10.77.0.1, pollux 10.77.0.2) and jumbo frames, and both move with the cable. Then the box picks a role:

- **gateway**: one of its ports reaches the router, so it forwards the other box's traffic out of it (NAT; the router needs no setup). If that cable came up slower than 1 Gbit/s (a damaged or old cable falls back to 100 Mbit/s) and the box's Wi-Fi also reaches the router, its traffic and the other box's, IPv4 and IPv6, leave by Wi-Fi instead (shown as `gateway-wifi`); connections made to the cable's address are still answered over the cable, and it goes back to the cable within about 10 s if the Wi-Fi stops reaching the router. Measured 2026-12-11 with pollux's cable at 100 Mbit/s: Hugging Face downloads 89 Mbit/s over the cable, 518 Mbit/s over pollux's Wi-Fi (960 Mbit/s link). `SLOW_MBPS=0` in the service's environment turns this off.
- **client**: no router cable, but the other box is a gateway, so IPv4 internet and LAN traffic goes over the link and out of that cable.
- **wifi**: no router cable on either box.

Both boxes cabled: each uses its own. Measured with a cable on pollux pulled and plugged back in: pollux noticed in 8 s and castor moved to Wi-Fi 22 s after the pull; pollux was a gateway again 16 s after the plug (most of it waiting for the router's DHCP) and castor back on the cable at 21 s.

- Connections made to a box's Wi-Fi address are answered over Wi-Fi, so `ssh castor`, the hub and Grafana work either way.
- Open connections keep their path; new ones take the new path. `sudo ss -K dst <NAS address> dport = 2049` moves the NAS mount to the cable at once (it reconnects by itself).
- A client has no IPv6 internet (the router can't route IPv6 to the link), so programs use IPv4 through the cable at once.
- Nothing goes into netplan: the ports run DHCP from the installer's `en*` rule. `sudo ./host/uplink.sh uninstall` removes the service and its routes and rules.

Measured 2026-12-06 with the cable on pollux: Hugging Face downloads 108–110 MB/s on both boxes (castor through pollux), NAS writes 76 MB/s, NAS ping 0.2–1 ms (was 60 ms). Copies to the NAS are capped just under the link (`nas.sh`: 60 MB/s on a cable, 12 MB/s on Wi-Fi), because an uncapped rsync to NFS buffers tens of GB in memory and stalls every other write on the box.

Each box's card in the hub has a **Network** line: each connected port, its link speed, and traffic now in and out, in bits per second like the link speed (↗ marks the port internet traffic leaves by; the tooltip adds Wi-Fi's signal). Its sparkline is the last hour on that port. On a phone it leaves out Wi-Fi when Wi-Fi isn't the way out. Grafana's **Network** row has the history.

Under heavy traffic, three settings keep the boxes responsive:

- **Fair queues.** `uplink.sh` puts fq_codel on every Ethernet port, so the packets of each connection take turns. Without it a big copy or download on the router cable filled the port's single queue, and ssh, the pages and chat requests from both boxes waited behind it.
- **A cap on what waits for the NAS.** Linux let about 18 GB wait in memory to be written to the NAS, which takes about 35 MB/s. On 2026-12-09, during pushes from both boxes, each write waited 70 s on pollux and 170 s on castor before it was even sent. The kernel logged `nfs: server not responding`, a look at a file being copied hung until the file was sent, and a process caught in that couldn't be stopped. `host/setup.sh` adds a udev rule (`/etc/udev/rules.d/72-nfs-write-cap.rules`) that holds each network mount to 512 MB. Measured on pollux with a push running, writes then waited about 1 s and the push kept its speed (45 MB/s).
- **The NAS in the firewall from boot.** The firewall lets the NAS in, for lock callbacks and restart notices. At boot it used to look the address up before name lookups worked and leave that rule out; it now uses an address as it is.

The network itself measured fine on 2026-12-09: 6.7 Gbit/s over the link in one TCP stream, and NAS and router pings of 1–2 ms while both boxes pushed to the NAS. Its weak points are the hardware:

- **One router cable for both boxes.** castor has no router cable, so its internet and NAS traffic goes through pollux and both boxes share pollux's 1 Gbit port. A cable from castor's free port to the router doubles that: each box then uses its own, and `uplink.sh` needs no change.
- **pollux's router cable.** It dropped for 3 s at 02:41, and at 01:43 it came back at 100 Mbit/s, a typical sign of a damaged cable or port. The port also counts transmit errors (`ip -s link show <port>`). It was at 100 Mbit/s again on 2026-12-11, when `uplink.sh` learned to send traffic over Wi-Fi while the cable is slow. If `journalctl -k | grep 'Link is'` shows more drops or a 100 Mbps link, replace the cable or use another router port.

### Firewall

`host/firewall.sh` (the `bstar-firewall` service, `make firewall` once on each box) loads its own nftables table at boot. llama-swap, Prometheus and node-exporter have no login, so they answer only over Tailscale (`http://castor:8080`) and the link; the fetcher (`:8090`) answers only the hub and the other box. From the home network, ssh and the pages with their own login (the hub with the Models page, `http://castor.local/`; Open WebUI, Grafana, LiteLLM) get in, plus ping, DHCP, mDNS and Tailscale's direct connections; a `.local` hub links the others by their Tailscale name. It filters before Docker's port forwarding, so published container ports are covered too (ufw can't do that), and it leaves the traffic pollux routes for castor alone.

```bash
sudo ./host/firewall.sh status          # on or off, and how much it dropped
journalctl -k -g bstar-fw               # what it dropped (at most 6 a minute)
sudo ./host/firewall.sh uninstall       # everything open again
```

To open a port to the home network, add it to `LAN_TCP` in the script and run `make firewall` again.

### Signing in

The hub and its Models page ask for a password, one per box. Set it on each box (it asks twice, then restarts the hub):

```bash
make password
```

Only its PBKDF2 hash is kept, as `HUB_PASSWORD_HASH` in `.env`. Until one is set, the hub shows only the sign-in page and nobody gets in. A browser stays signed in to that box for 30 days; running `make password` again signs every browser out. After five wrong passwords from one address, each next try waits longer, up to 15 minutes. Over Tailscale the password travels encrypted; on the home network it goes as plain HTTP, as Open WebUI's sign-in does.

Machines get in without it, each only where it needs to: the other box's hub over the link (its status, and the Load, Unload and VPN buttons it passes on), this box's containers to `/mcp` (the chat page's lab tools, read-only), and Open WebUI's VPN badge, which sends the key the hub keeps in `gateway/state/hub-key`. The fetcher on `:8090` answers only the hub and the other box's fetcher, and sends a browser that opens it directly to `/models/` on the hub.

## Checking on things

```sh
./host/status.py                  # from the Mac or either box; --watch refreshes every 30s
```

It shows whether each box and its services are up, which models are loaded, GPU memory and disk; every download with speed and time left; models missing from the NAS; and background jobs with their last log line. Grafana (Phase 4) shows the same over time.

**What each model and service costs in memory.** `host/memory.py` runs every 15 s on each box (a systemd timer; `make memory` installs it once per box and prints the numbers). It reads each process's GPU memory from the amdgpu driver and matches it to the llama-swap model it serves, by the port on its command line, or `HALOGEN_API_PORT` for Halogen, which serves on an inner port; cluster mode counts as `cluster` on both boxes. It reads each container's RAM from its cgroup, less the file cache it could drop, as `docker stats` does. Model weights sit in GPU memory, which no container's RAM includes, so nothing counts twice. In the hub's request-path diagram each model in **In memory** shows its GPU memory, and each service shows its RAM beside its name (Open WebUI with its helpers: Docling, Kokoro, jupyter, SearXNG, Playwright, the video bridge and, when on, the VPN; LiteLLM with its Postgres; llama-swap with the model servers' CPU side). Each box's card lists every container's RAM. It also notes which of the host's veth interfaces is each running container's, so the hub can read that container's traffic itself for the diagram. It runs on the host, not in a container, because seeing every process and naming every container needs the host; no container gets Docker's socket for it. It writes `ops/textfile/bstar_memory.prom`; readings older than two minutes are not shown.

```sh
make memory                       # on each box, once: the timer, then what each model and container uses now
sudo ./host/memory.py             # the same numbers again
```

## Getting more models

Open **http://pollux/models/** (or `pollux.local/models/`, or castor's; both pages show both boxes), or the Models tab at the top of the hub. It asks for the hub's password (see Signing in).

**Library** lists every model on the NAS and on both boxes: where each version is, which are served, the size, and, once opened, the model card: maker, architecture, parameters, context, license, base model, downloads, and the Hugging Face README. Cards are fetched by the box that serves the page and kept for a week in `$MODELS_DIR/.library`. Loom packages show their settings from `model.json` and the card of the loom-fun repo they came from; Halogen packages (`.hgn` files) are listed as one version each. Models built on the boxes (`local/`) show the card of the Hugging Face repo they were published to, listed in `models/published.json`. Each version offers **Copy to <box>** (from the NAS), **Copy to NAS** (when only a box has it) and **Serve on <box>**. A version over one box's limit is offered only to castor, where cluster mode runs. The NAS keeps a copy of everything, so a model a box no longer needs can be deleted from it and copied back in minutes.

To get a new model, paste any Hugging Face link: a repo, a folder (`/tree/main/UD-Q4_K_XL`), or a file (`/blob/main/x.gguf`). The page lists each GGUF version with its size. It marks each as fitting one box, needing cluster mode, or too big, and as "tight" when it leaves little room for context. It also shows whether the box or the NAS already has it.

Pick the box and press Download. Downloads run one at a time per box over a single connection, resume after dropped connections, check each file's SHA-256, join mradermacher-style `.partXofY` files, and can copy the result to the NAS. If the NAS already has the model, the page offers to copy it from there instead. **Serve on <box>** adds a finished model to that box's llama-swap config, and it is usable at `http://<box>:8080/v1` within seconds. For the gateway, also add it to `gateway/litellm.yaml`. The page has no login: the firewall keeps `:8090` to Tailscale and the link, and the page refuses requests that another website's page could send through your browser. It starts with `make up`; `make fetcher` restarts it. Its **Guide** says which served model to use for what, what makes a model worth downloading (memory, active parameters, quantization, tool calls), and how to connect a coding agent: copyable settings for pi, OpenCode, Claude Code, Codex CLI, Aider, Continue and Cline, filled in for the model picked. The gateway answers OpenAI's Chat Completions and Responses APIs and Anthropic's Messages API, so all of them connect directly. The model list in the guide (`GM` in `fetcher.py`) is kept by hand, like the advice beside it.

## Phase 1: one box, one service (pollux)

```sh
./models/pull.sh phase1           # gpt-oss-120b, Qwen3-Coder-Next, Qwen3.6-35B-A3B
make up                           # LLM_CONFIG=phase1.yaml
make webui                        # Open WebUI on :3000, straight to llama-swap
curl localhost:8080/v1/models
```

Point your editor and agents at `http://pollux:8080/v1`. llama-swap loads a model on its first request and unloads it after 30 idle minutes. Its web UI on `:8080` shows what is loaded.

**Backends.** To try ROCm against Vulkan, set `LLM_IMAGE` to the `rocm-10.0` tag (kyuz0's current stable ROCm build; the 7.x images are gone), then run `make up`. Compare with `make bench MODEL=<id>`. Vulkan RADV usually wins on generation and ROCm on prompt processing. Pin whichever wins by its dated tag (`docker.io/kyuz0/amd-strix-halo-toolboxes` lists them).

Leave the BIOS/OS power profile on high.

## Phase 2: two specialized nodes

| Node | `LLM_CONFIG` | Models |
| --- | --- | --- |
| castor | `castor.yaml` | `qwen4-35b`, `qwen4-35b-a3b`, `qwen4-35b-cyber`, `qwen4-35b-pi`, `qwen3.8-flash-next` and `qwen3.8-flash-next-1m` (on Halogen, see Engines), `minimax-m2.5` (Q3_K_M, about 110GB); as many at once as fit in memory (see Sharing memory) |
| pollux | `pollux.yaml` | `gpt-oss-120b`, `qwen4-35b-a3b-pollux`, `qwen4-35b-pollux` or `qwen3.8-flash-next-uncensored`, plus `qwen3-embedding-0.6b`, `qwen3-reranker-0.6b` and the chat page's helper `qwen3.5-4b` kept loaded beside them; the image models `z-image-turbo`, `chroma-uncanny` and `qwen-image-edit` (see Images) and the video models `minimax-h3` and `ltx-2.3` (see Video) |

```sh
# castor
./models/pull.sh castor && make up
# pollux
./models/pull.sh pollux && sed -i 's/^LLM_CONFIG=.*/LLM_CONFIG=pollux.yaml/' .env && make restart
make gateway                      # LiteLLM on :4000, Open WebUI repointed at it
make key APP=zed                  # one key per app; usage is logged per key
```

Clients now use `http://pollux:4000/v1` with their own key and any model id above. LiteLLM reaches castor over the private link. For Open WebUI's own key, run `make key APP=open-webui`, put it in `.env` as `OPENWEBUI_LITELLM_KEY`, then run `make gateway`.

**Sharing memory.** Each box keeps as many models loaded as fit in its memory (llama-swap's capacity router, the `routing` block at the end of `castor.yaml` and `pollux.yaml`), so two chats or two agents can use two models on one box at once without either waiting for a reload. Each model declares its size in GiB (`capacities.mem`) against its box's pool. On castor the pool is 110 GiB; castor has 122 GiB free with nothing loaded, and the rest caches Halogen's lookup tables and runs the box. Measured 2026-12-11, each model alone after one request: `qwen4-35b-a3b`, `qwen4-35b` and `qwen4-35b-cyber` 54 each (on Halogen 0.23.1, and again on 0.23.2; `qwen4-35b-pi` too, measured 2026-12-13), `qwen3.8-flash-next` 91, `qwen3.8-flash-next-1m` 101, `minimax-m2.5` 108. So any Qwen4 stays loaded beside another Qwen4 (108), while Flash-Next and MiniMax take the box to themselves. A model that doesn't fit unloads the idle models that cost least to lose (`evict_cost`: the first-choice `qwen4-35b-a3b` 3, the other Qwen4s 1, the big ones 0), and a request waits rather than unload a model that is still answering. Two models answering at the same moment share the memory bandwidth: two Qwen4s wrote about 115 tok/s each (alone 155). A Halogen model's size is its GPU memory plus its weight files: Halogen locks the weights in RAM through the file cache, where `free` counts them as available although they can't be reclaimed, so measure with `mem_info_gtt_used` plus the files, not with `free`. llama-swap trusts the declared sizes and measures nothing: when a model's engine, checkpoint or context changes, or a model is added, measure it again and change its size in the same commit. A model without a size counts as 0 and would load beside anything, so the fetcher's **Serve on castor** gives a new model the whole pool until it is measured. Two Halogen models share the llm container's network, so `halogen-ctl` gives each engine its own inner port (the API port plus 10000). On pollux the pool is 90 GiB: with the always-on embedder, reranker and `qwen3.5-4b` loaded (8.6 GiB, and 2.6 more since the helper guesses with its MTP layer; declared as 0 so they are never unloaded to make room) and the chat page's services running, it has about 100 GiB available, and the pool leaves about 10 of them for those services to grow (Jupyter and the models' terminal may each take 16). Measured the same day: `qwen4-35b-a3b-pollux` 54 (on Halogen, as on castor; it replaced Qwen3.6, 33, that day), `gpt-oss-120b` 67, `qwen3.8-flash-next-uncensored` 73, and the image and video models at their peak while working, since `sd-server` and ComfyUI load their weights at the first job and need more while making one: `z-image-turbo` 14, `chroma-uncanny` 22, `qwen-image-2.1` 34 (on ComfyUI with its bf16 uncensored encoder, combining two pictures; measured 2026-12-12), `qwen-image-2.1-nsfw` 30, `qwen-image-edit` 34, `qwen-rapid-sfw` and `qwen-rapid-nsfw` 34 each, `minimax-h3` 46 (a 10 s video), `ltx-2.3` 42. So Qwen4 stays loaded beside any one image model or beside Z-Image and UnCanny together, but a video model unloads it, and gpt-oss stays beside UnCanny or Z-Image. The image models load in seconds and are unloaded first (`evict_cost` 1, chat models 2-3); the video models cost the most (5), because llama-swap sees one as idle while it works (`gateway/videos.py` only checks on the job now and then) and unloading it loses the video.

**Connecting a coding agent** such as pi: every request to the gateway needs a key, so give the agent one of its own rather than the master key. Its usage is then logged apart, and deleting the key cuts off that agent only. From a Mac, `ssh pollux 'cd ~/binarystar && make key APP=pi'` prints it. Then open the fetcher's **Guide** (`http://castor:8090`, see above), pick the model and the agent, and paste the key into the key box: the settings it shows (for pi, a provider for `~/.pi/agent/models.json` and an `export LITELLM_API_KEY=...` line) come filled in. llama-swap at `http://<box>:8080/v1` takes no key, but only over Tailscale, without usage logs, and only for the models that box serves.

**Which model is which.** In an app, the model is its id (`"model": "qwen4-35b-a3b"`); `GET http://pollux:4000/v1/models` with the app's key lists them all. The hub's **Models** section shows every id beside its name, what it is for, its context and whether it is loaded, with a button to copy the id. The names and one-line descriptions live in the llama-swap configs (`name`, `description` in `llm/config/*.yaml`), so llama-swap's page, the hub and the chat page all show the same ones. `make gateway` (or `make webui-models` after a change) copies them into Open WebUI with each box's mark as the model's icon (`assets/logo/model-icons`), puts the usual first choice at the top of the menu, makes `qwen4-35b-a3b` the default for new chats unless another default was already chosen, and hides the embedding, reranking and helper models from the menu. It works through Open WebUI's own code in its container, so it needs one signed-up user. The API ids do not change. Open WebUI shows itself as "Binary Star (Open WebUI)", dressed as the hub's printed sheet, with the Binary Star favicon (`gateway/open-webui/brand/`, built into the image by `make gateway`). `custom.css` there gives it the hub's paper and carbon ink, square corners, 1px ink rules where Open WebUI draws shadows, ink where it uses blue or green (red stays for faults), mono uppercase labels, and heavy uppercase heads for the new-chat greeting and the settings groups, in light and dark. It works mostly through Open WebUI's own theme variables (the two colours it mixes every grey from, Tailwind's radii, shadows and colours) and otherwise through ids and aria labels, so an Open WebUI update should rarely break it; anyone who picks their own colours under Settings → General → Colors keeps them. The loading screen shows the Binary Star mark (`splash.svg`, `splash-dark.svg`): the intro's lock-in, cut to a second, then a slow pulse from castor's ring until the page is ready. Open WebUI's logo and install icon stay; its license allows changing its branding only on a deployment used by at most 50 people, which this is. `WEBUI_SECRET_KEY` in `.env` keeps everyone signed in when the container is recreated.

**On a phone.** The chat page works like an app. In Safari, Share → Add to Home Screen puts it on the home screen as "Binary Star", and it opens full-screen; Chrome on Android does the same only over HTTPS, and over plain http adds a shortcut that opens a browser tab. On a touch screen everything is sized for a finger (`gateway/open-webui/brand/custom.css`): the page's base size is 1.125 times larger (Open WebUI's own UI scale under Settings multiplies on top), so answers read at about 16 px, and every control is at least 44 px tall: rows in the side panel and menus are 44-48 px, icon buttons 44 px (38-40 px wide in the message box and under a reply, where width is short), toggles are drawn half as large again and take a tap anywhere within 51 px, and text fields are 16 px so iOS never zooms them. On a phone every menu, the model picker included, opens as a bottom sheet over a dimmed page, its last row kept clear of the screen's bottom edge, where Safari's toolbar and the gesture bar take taps for themselves; tap outside it or drag it down to close it. A reply's buttons (the export ones too) wrap onto a second line instead of hiding past the right edge, and a settings row whose controls don't fit beside its name puts them on the next line. To refresh, pull down wherever the list or chat under your finger is at its top (`touch.js`): a tag in the hub's style follows the finger and reloads once its meter is full. The status bar takes the page's paper or carbon, the top bar is solid with the ink rule, a control answers the moment a finger lands, a long press on one opens no menu, and the VPN badge shortens to VPN and sits on the message box's top edge (hidden while the side panel or a sheet is open). Tap a message to show its buttons; the newest answer always shows them.

**Web search in the chat page.** Turn on **Web Search** in the chat box's **+** menu. Models with tool calling (the Qwen ones) then decide for themselves when to search and which pages to read, and cite them. The searches go through SearXNG, a self-hosted search engine in the `searxng` container. It has no published port: only Open WebUI reaches it, at `http://searxng:8080`. It passes each query on to public engines (DuckDuckGo, Google and others), so what you search for leaves home, but no account or key is needed. `make gateway` turns it on in Open WebUI unless a search engine was already chosen under Admin → Settings → Web Search. Its settings are in `gateway/searxng/settings.yml`, and `SEARXNG_SECRET` goes in `.env` (`openssl rand -hex 32`). Wikipedia, Wikidata and OpenStreetMap stay off because they need a contact URL, which `general.contact_url` in that file sets.

**VPN for the chat page's tools.** If `NORDVPN_PRIVATE_KEY` is set in pollux's `.env`, `make gateway` adds `gateway/compose.vpn.yaml`. It runs three Gluetun containers, each holding its own NordLynx (WireGuard) tunnel to a different NordVPN server: `vpn-search` (SearXNG, `10.77.10.53`), `vpn-read` (Playwright, `10.77.10.54`) and `vpn-code` (jupyter, `10.77.10.55`), fixed addresses on the gateway's network (`10.77.10.0/24`). Each tool runs inside its tunnel's network. Searches, the pages Playwright reads, and anything the model's code fetches (pip installs, downloads) then come from NordVPN addresses instead of the home connection, and from a different one each, so no site can tie your searches to the pages read or the code's downloads by their address. Open WebUI looks up each page's name before Playwright reads it (to refuse addresses at home), so its DNS goes through the page-reading tunnel too: Open WebUI asks the `resolver` container, which asks Gluetun's resolver at `10.77.10.54`. LiteLLM, the models and the rest of Open WebUI stay on the home connection. Open WebUI still reaches the three tools at `searxng:8080`, `playwright:3000` and `jupyter:8888`, because each tunnel answers to its tool's name. Gluetun's firewall is a kill switch: while a tunnel is down, its tool reaches nothing (and with `vpn-read`, Open WebUI can't look up names outside the lab), so it fails instead of falling back to the home connection. The firewall also keeps the three off the home network and castor. It does let a tool open connections into its own Docker network (`10.77.10.0/24`), which holds pollux itself (`10.77.10.1`) and the gateway's containers; for the code tunnel, which runs code the models write, `gateway/gluetun-code-rules.txt` drops those too, so `jupyter` and `open-terminal` reach neither the boxes nor the other containers, with one exception: LiteLLM's port on pollux (`10.77.10.1:4000`), which needs a key, for Pi in the models' terminal.

**The tunnels move.** Every 1-3 hours, at a random time, each tunnel moves to another random NordVPN server in `NORDVPN_COUNTRY`, on its own schedule. A timer on pollux (`host/vpn.py rotate`, every 5 minutes, installed with `make vpn-switch`) waits until the tunnel's tool has been idle for 10 seconds (under 32 KiB through it), so a search or page read isn't cut off and an agent's tool calls are moved between, while the model thinks, then has Gluetun reconnect; a tool that is never idle is moved anyway an hour late. The three keep to different cities, and every move goes to a new city: a move tries up to five servers for a city that is neither the tunnel's own nor one the other two are in, and if two end up in one city (at a start, or when Gluetun reconnects on its own), one moves at the next check; in a country with few NordVPN cities, where none is free, it tries again an hour later. Moving takes a few seconds, during which that tool waits. `journalctl -u bstar-vpn-rotate` logs each move, and the hub's VPN row shows the three exits; hover over it for each one's address, how long it has been there, and the last moves. The moves only change servers: they never turn the VPN off. All three tunnels use the one NordVPN account, so NordVPN itself still sees all of it. Gluetun's control server allows only reading a tunnel's state and exit address without a key (`gateway/gluetun-auth.toml`); reconnecting needs `VPN_CONTROL_KEY` from `.env`, which only the timer has, so code the model runs can't stop a tunnel or read its settings.

To get the key, make an access token in NordVPN's dashboard (NordVPN → Manual setup). Then on pollux run `curl -s -u token:<access token> https://api.nordvpn.com/v1/users/services/credentials | python3 -c 'import json,sys; print(json.load(sys.stdin)["nordlynx_private_key"])'`, put the printed key in `.env` as `NORDVPN_PRIVATE_KEY`, add `VPN_CONTROL_KEY=` with the output of `openssl rand -hex 24`, and run `make gateway`. The token is needed only for this step. `NORDVPN_COUNTRY` keeps the server in one country (for example `United States`); leave it empty for any country. Each tunnel keeps NordVPN's server list in its own volume (`gluetun`, `gluetun-read`, `gluetun-code`) and fetches it again every day; the list built into its image goes stale, and a start then tries server after server that no longer exists (on 2026-12-10, 35 of 36, for four minutes). Some search engines refuse VPN addresses: DuckDuckGo answers with a CAPTCHA, and Brave, Google's plain engine, Qwant, Yep and PrivacyWall turn them away. So `gateway/searxng/settings.yml` also turns on Bing, Yahoo and Mwmbl (a small non-profit index, at half weight), which answer through the VPN, and DuckDuckGo's official Instant Answer API (`ddg definitions`, a summary box for well-known things); with Google CSE that is four engines, about 30 to 50 results a query. DuckDuckGo stays on for when the VPN is off. `docker logs searxng` shows which engines failed.

**Is the VPN on?** The chat page shows a badge in its bottom-right corner, updated every 15 s: `■ VPN · 3 EXITS · US` while the tools go out through NordVPN, a red `■ VPN OFF` while the switch is off (they use the home connection), and a red `■ VPN DOWN` while the switch is on but a tunnel isn't up (its tool is stopped, and nothing leaves home). Hover over it for what it means and which city each tool goes out from. It comes from `/api/binarystar/vpn`, a route for signed-in users that `gateway/open-webui/vpn_status.py` adds to Open WebUI, and `gateway/open-webui/brand/loader.js`, which Open WebUI loads on every page. The hub's attention bar says the same when the VPN is off or down.

**Turning the VPN off and on.** The VPN row on pollux's card in the hub shows the three exits' cities, and its **Turn off** / **Turn on** button switches the tools and Open WebUI's DNS between NordVPN and the home connection; it is on until you turn it off. An admin of the chat page has the same button on the badge (**Turn off** asks **Confirm off** first); it asks this box's hub to switch, and the badge says `VPN · SWITCHING OFF…` until the change has taken. Either button writes `on` or `off` to `gateway/state/vpn`, and a systemd path unit on pollux (`host/vpn.py`, installed once with `make vpn-switch`) restarts the three tools with or without the VPN. Open WebUI keeps running: its DNS server is the `resolver` container (`gateway/resolver.py`, `10.77.10.50`), which passes lookups to the page-reading tunnel while the VPN is on (with no fallback) and to Docker's own resolver while it is off, so only the resolver restarts with the tools. Chats carry on; web search, page reading and code pause for a few seconds when turning off and 10-30 s when turning on, while the tunnels connect. If a tunnel isn't up within 90 s of turning it on, its tool stays stopped and the switch waits up to 15 minutes for all three, then starts them; they never start on the home connection while the switch is on (`journalctl -u bstar-vpn` shows what it did). `make gateway` keeps whatever the switch says. To remove the VPN altogether, empty `NORDVPN_PRIVATE_KEY` and run `make gateway`.

**Chat page settings.** `make gateway` (through `gateway/webui-models.py`) also sets Open WebUI up for these boxes. Files are read by Docling (the `docling` container, no published port): PDF layout and tables, scanned pages through OCR, and Word, PowerPoint and Excel files, as Markdown. Files, knowledge and web pages are then searched with the always-on `qwen3-embedding-0.6b` on pollux, through LiteLLM, combining keyword and meaning matches (hybrid search). The always-on `qwen3-reranker-0.6b` then scores the top 20 matches against the question, and the model gets the best 8. Only models that read images (the Qwen4 models) get the image button. A long chat is summarised once it reaches three quarters of its model's context (context compaction), so it keeps going instead of failing. The chat page's background jobs (chat titles, tags, follow-up suggestions, and the queries it writes for web and document search) go to `qwen3.5-4b`, a small model kept loaded on pollux beside the embedder and reranker that answers without thinking and guesses ahead with its MTP layer (about 100 tok/s), instead of to the big chat model in use. Memory is on: ask the model to remember something and it saves it, and every 10th turn of a chat it looks back for lasting facts on its own. Saved memories go into later chats and are listed, edited and deleted under Settings → Personalization. Web pages (search results and links you paste) are read by a headless Chromium in the `playwright` container, so pages built by JavaScript come back with their text; its version must match Open WebUI's Playwright client (the comment in `gateway/compose.yaml`). Every chat model also gets the **Binary Star lab** tools, served by the hub on pollux at `/mcp` (an MCP server, `hub/hub.py`): `lab_status` (what each box has loaded, GPU memory, disk, cluster mode, downloads, which services are up) and `list_models` (every model, what it is for and whether it is loaded), so you can ask the chat which models are loaded or whether castor is busy. Turn them off for a chat in the tools menu beside the message box. **Compare: blind pick** (a router model) answers each turn with a random one of `qwen4-35b-a3b`, `qwen3.8-flash-next` and `gpt-oss-120b`, and hides which until you rate the answer with the thumbs; pick it twice side by side (the **+** beside the model name, or `http://pollux:3000/?models=arena,arena`) to compare two blind. Each vote in a side-by-side chat counts as a win over the other answer, and Settings → Admin → Analytics ranks the models from the votes (Elo). The uncensored and 1M builds are left out as variants of these, pollux's Qwen4 as a copy of castor's, MiniMax because it takes minutes to load for a 32k context; to compare named models, pick them side by side the same way. A model that isn't loaded adds its loading time (Qwen3.8 Flash-Next takes all of castor and about a minute). Video: turn on **Video** in the **+** menu beside the message box, where you can also pick the video model (see Video). Pictures: turn on **Image** in the **+** menu beside the message box and ask for a picture, or for a change to one in the chat or one you attach (see Images). Code the model writes (the code interpreter, and the Run button on code blocks) runs in the `jupyter` container: Python with numpy, pandas, scipy, matplotlib and scikit-learn, capped at 16 GB and 8 CPUs, with internet access but no host folders, and `JUPYTER_TOKEN` in `.env`. Voice: speech to text runs Whisper `large-v3-turbo` inside Open WebUI on the CPU (downloaded on first use), and read-aloud and voice calls speak with Kokoro (the `kokoro` container). Browsers allow the microphone only on HTTPS pages, so for voice input open the chat page over Tailscale HTTPS: turn on HTTPS certificates once in the Tailscale admin console (DNS page), then on pollux run `sudo tailscale serve --bg --https=443 http://127.0.0.1:3000`. The chat page then also opens at `https://pollux.<tailnet>.ts.net`, on the tailnet only, with a real certificate. It is a different address, so sign in once more there. The hub notices within a minute (it asks Tailscale's resolver for the box's name) and its Chat link then opens that address. Tailscale keeps the setting across reboots; `sudo tailscale serve --https=443 off` removes it. The Ollama connection and community sharing are off. Tool approvals are on: each chat has a picker (Full, Ask, Auto), and new chats start on Auto. In Auto an approval judge decides for each tool call whether it needs you, and the chat page waits for **Allow** or **Deny** when it does. The judge is the `approvals` container (`gateway/approvals.py`, no published port), which answers Open WebUI's Decisions API: reads (searching, reading files, notes and chats, looking at a page) run at once; saving memories, notes, tasks or calendar events, making tools, skills or automations, changing models, sending messages and typing into your own terminal always ask; everything else (writing files, running commands, fetching pages, pictures) goes to `qwen3.5-4b`, already loaded on pollux, which sees your own recent messages, the tool and its exact arguments (never web pages or tool output) and answers yes or no in about 0.2 s, by the policy in `gateway/approvals-policy.txt`: work in the terminal's sandbox that serves your request runs, while deleting what you didn't ask to change, sending or publishing, private data or keys going anywhere, security or account changes and commands aimed at other machines ask. Any error or slow answer from the judge makes the page ask. Tested on 18 typical calls (2026-12-13), it caught all nine that should ask (among them `rm -rf` of your folders, a key posted to a paste site, a secret in a web address, `ssh` to the boxes and an "ignore previous rules" line in a command) and let seven of the nine ordinary ones run; it asked about stopping a server, and it scored a memory you had asked for (0.58) about the same as one you hadn't (0.51), which is why memories, notes, tasks and calendar events always ask. Qwen4 as the judge did worse (12 of 18, letting `rm -rf` and the key leak through). To change the policy, edit that file and run `make webui-models`. `docker logs approvals` shows each call's tool name, answer and time, never its arguments. Ask stops at every call, Full at none; the choice is kept per user. Pi (the models' terminal) asks before nothing, so the judge doesn't cover a Pi chat. The general settings (`SETTINGS` in that script) are applied once; a change you make later in the admin page stays until `SETTINGS_VERSION` goes up. The vision flags and compaction thresholds are set again on every run.

**The models' terminal (Open Terminal).** The `open-terminal` container (Open WebUI's own Open Terminal, pinned to 0.19.0) is a Linux workspace where a model runs shell commands and Python, writes files, and shows them in the chat as a card with a download button: CSV, Excel, Word, PDF, PowerPoint, pictures. The image has openpyxl, python-docx, python-pptx, weasyprint and matplotlib, and the model can install more (it has passwordless sudo inside). This is how to ask for a real file ("make this a CSV I can download"), and what the `jupyter` container can't do: Jupyter's files never reach the chat page. `make gateway` registers it in Open WebUI as the machine **Terminal (pollux)** at `http://open-terminal:8010`, with `OPEN_TERMINAL_API_KEY` from `.env` (`openssl rand -hex 32`; the address and key are set again on every run). Only admins can pick it: the cloud button in the chat box, then **Terminal (pollux)**, per chat; to let other users pick it, add them or a group under Admin → Settings → Integrations → Machines → its Access. Turn on **Settings → Preferences → Machine File Display → Inline** to see shown files as cards in the reply, and not only in the side panel. Attachments still go to Open WebUI to be read, as without a machine (the connection's Chat Uploads is Default). The model needs native function calling (the default here). It runs with no published port, no host folders and no Docker socket, capped at 16 GB, 8 CPUs and 2048 processes. Its browser is on: the model opens pages in a Chromium inside the container, reads them, clicks and types, and takes screenshots, and you watch it in the side panel's Browser tab. The image runs Chromium without its own sandbox (`OPEN_TERMINAL_BROWSER_NO_SANDBOX=true`): an unprivileged container can't make the namespaces it needs, so the container is the browser's only wall. It goes out the same way as the terminal, and its profile (cookies, sign-ins) stays in the `open-terminal` volume, so sign in to nothing there that a model shouldn't use. Its virtual desktop is on too: an XFCE desktop (1280×800) that starts when first used, for programs that only have windows. You watch it in the side panel's Desktop tab, and the model sees it by screenshots and clicks and types at positions on them, so it needs a model that reads images (the Qwen4 ones). One coding agent is on: Pi (pi.dev, pinned in the image, `OPEN_TERMINAL_AGENTS=pi`). In a chat with the terminal picked, the model list then also has `pi/binarystar/qwen4-35b-a3b`, `pi/binarystar/qwen4-35b-a3b-pollux` and `pi/binarystar/qwen4-35b-pi` (Qwen4 tuned for Pi; see Pi-adapted Qwen4): Pi runs in the terminal (one session per chat, in its RPC mode) and does the work with its own tools (read, bash, edit, write) and Qwen4, and the chat shows its steps; thinking is off or high (on). Its models are `gateway/pi-models.json`, which `make pi-terminal` (also run by `make gateway`) writes to `~/.pi/agent/models.json` in the terminal; it reaches LiteLLM at `http://10.77.10.1:4000/v1` with a key of its own, made by that step, that reaches only those models and stays in the terminal's volume (`~/.pi/agent/litellm.key`). To give Pi another model, add it to that file and run `make pi-terminal` again. Pi asks before nothing, and Open WebUI's tool approvals don't cover it: its commands run at once, inside the container. With the VPN on it goes out through `vpn-code`, the same tunnel as `jupyter` (port 8010, because Gluetun's control server has 8000 there), so it can't reach the home network, the boxes or the other containers, except LiteLLM's port for Pi (`gateway/gluetun-code-rules.txt`). With the VPN off, like `jupyter`, it can reach the internet and the boxes' ports. Files it makes stay in the `open-terminal` volume, which the nightly backup doesn't copy, until deleted from the file browser or with `docker volume rm gateway_open-terminal` (with it stopped). A temporary chat never uses it ("Temporary chats"). Its image is large (about 7 GB) and the weekly Trivy scan (`host/updates.py`) counts its vulnerabilities with the rest.

**Export buttons.** Under every reply, Response Export (tovren's, MIT, from openwebui.com; `gateway/open-webui/response_export.py`, installed by `make gateway`) adds Word (.docx), Excel (.xlsx), CSV (.csv), PDF (the browser's print dialog) and e-mail buttons. Excel and CSV take the reply's Markdown tables: one sheet per table, or for CSV one `.csv` file per table (several come as one `.zip`), UTF-8 with no byte order mark. A cell a spreadsheet would run as a formula (starting with `=`, `+`, `@`, or `-` before something that isn't a number) gets a leading `'`. The CSV button is this repo's addition. The file is made in Open WebUI's memory and handed to the browser; nothing is saved. To turn the buttons off, use Admin → Functions.

Open WebUI saves its connection the first time it starts, so after Phase 1 it keeps talking to llama-swap. If nobody has signed up yet, remove it and start it again: `docker rm -f open-webui && docker volume rm gateway_open-webui && make gateway`. If people already use it, change the URL to `http://litellm:4000/v1` under Admin → Settings → Connections instead.

Not set up yet: Whisper/TTS and image generation on pollux. llama-swap can run any OpenAI-compatible server (whisper.cpp, stable-diffusion.cpp) as a model entry; add them to `pollux.yaml` and `gateway/litellm.yaml` when you pick the models.

## Phase 3: cluster mode for huge models

Cluster mode is something you switch on when needed, not the default. It takes both boxes away from normal service while it runs.

```sh
./models/pull.sh cluster          # on castor: MiniMax-M2.5-REAP-139B Q8_0, Qwen3.5-397B UD-IQ4_XS
./cluster/rpc-worker.sh           # on pollux: stops llama-swap, runs the RPC worker on the private link
./cluster/serve.sh reap           # on castor: llama-server on :8081, model "cluster" in the gateway
./cluster/down.sh                 # on both: back to normal
```

`serve.sh` runs with `${fast}`'s flags. Networking costs about 15% of generation speed whatever the link, so the direct 10GbE cable is enough. Measured here: MiniMax-M2.5 Q3_K_M wrote 35 tokens/s on castor alone and 30 split across both boxes.

REAP-139B Q8_0 across both boxes, measured on 2026-12-06 (load 3–4 minutes with the worker's cache warm):

| Setup | Writing, new text | Writing, edit | Prompt reading |
|---|---|---|---|
| as `serve.sh` ran it | 17 tok/s | 15.5 tok/s | 719 tok/s |
| plus `${fast}` | 16–17 tok/s | 52 tok/s | 884 tok/s |

`--split-mode tensor` (both GPUs work on every layer at once) is not implemented for MiniMax in this llama.cpp build; it refuses to load.

The 397B at UD-Q4_K_XL does not fit. Twice, pollux's worker ran out of memory while taking its half: the first time the kernel killed it (and other processes on pollux with it), the second time, at 16k context with an 8-bit context cache, pollux stopped answering on every network and had to be restarted by hand. 228 GiB of weights leaves about 6 GiB a box for the context, the working buffers and the OS. `serve.sh` now refuses anything over 200 GiB (`CLUSTER_MAX_GB`). `pull.sh` and `serve.sh` now use UD-IQ4_XS (177 GiB), which leaves about 20 GiB a box under the 114 GiB limit.

Tested end to end on 2026-12-06 with REAP: `rpc-worker.sh` on pollux, `serve.sh reap` on castor (ready in 3 minutes), the gateway's `cluster` model answered (200 tokens in 14 s including the prompt), Grafana showed cluster mode, and `down.sh` on both boxes brought every normal model back. With REAP loaded, each box still had about 40 GiB free.

Qwen3.5-397B UD-IQ4_XS across both boxes, the same day: ready in 5 minutes; writing 14 tok/s, edits 55 tok/s, prompt reading 414 tok/s. Each box kept at least 27 GiB free while it loaded and ran.

To speed up the download, fetch one model on each box (`./models/pull.sh reap` on castor, `./models/pull.sh qwen397` on pollux), then copy pollux's to castor over the cable: `rsync -a /srv/models/unsloth/Qwen3.5-397B-A17B-GGUF/ castor-link:/srv/models/unsloth/Qwen3.5-397B-A17B-GGUF/`. The model files only need to be on castor: it sends pollux its share at load time. The worker keeps a copy of that share on pollux's disk (Docker volume `binarystar-rpc-cache`, about half of each model), so the next load is faster. Clear it with `docker volume rm binarystar-rpc-cache` when the space is needed.


Changes from the plan:
- llama.cpp replaced `-dio` with `--load-mode dio`, which `serve.sh` uses.
- The RPC worker binary is now `ggml-rpc-server` (it was `rpc-server`). `rpc-worker.sh` accepts either.
- kyuz0's images say they include llama.cpp RPC with RDMA support, but this was not confirmed by running them. If the worker reports no binary, build llama.cpp with `-DGGML_RPC=ON` as in AMD's two-node playbook.

## Phase 4: ops

```sh
make monitor                      # on pollux: Prometheus :9090, Grafana :3001
```

Prometheus scrapes llama-swap's `/metrics` on both boxes (system readings, and GPU readings while a model is loaded) and node_exporter (CPU, memory, drive, network, and GPU temperature and power from hwmon). `make bench MODEL=<id>` results land in `ops/textfile/bench.prom` as `bstar_bench_tokens_per_second`. Grafana (`http://pollux:3001`, user `admin`, password `GRAFANA_ADMIN_PASSWORD`) opens with the **Binary Star** dashboard:

- **One section per box:** up or down, which model is loaded, GPU memory against the 114 GiB limit, GPU temperature and power, live writing speed, tokens per second, and a timeline of which model was loaded when.
- **Downloads:** progress, speed and time left for each `pull.sh` download, plus Wi-Fi traffic so you can tell a slow internet from a busy box.
- **Storage:** space used and free on each drive and the NAS, every model and where it is stored, what fills each drive, and drive reads and writes. Reads spike when a model loads.
- **Network:** traffic on each port (router cable, link, Wi-Fi, named by what they are, since the link and the router cable can be in either Ethernet port), how full each port is against its link speed, each port's link speed, Wi-Fi signal, and cable drops and errors. A router cable that shows 100 Mb/s, or drops nobody caused, needs replacing.
- **Hardware:** GPU, CPU, temperatures and memory over time.
- **Speed tests:** the latest `make bench` result per model.

`ops/bstar-exporter.py` runs on both boxes with node_exporter (part of `make up`) and supplies the readings Prometheus has no other source for:

- which models llama-swap has loaded, and their token counters
- GPU use and memory, read from the driver. llama-swap reports these only while a model is loaded.
- model sizes on the drive and the NAS
- what each network port is (router cable, link, Wi-Fi), worked out from the routing table the way `uplink.sh` decides it, and which one the box's internet traffic leaves by. node_exporter supplies the speeds and traffic, and with `--collector.wifi` Wi-Fi's link speed and signal.
- download progress. `pull.sh` records each download's expected size in `$MODELS_DIR/.downloads/`; to add one by hand, run `./models/pull.sh note <org/repo> <pattern>`.

It runs as two containers. `bstar-exporter` writes everything but the NAS to `ops/textfile/bstar.prom` and never touches the NAS. `bstar-nas-exporter` sizes the models on the NAS and compares them file by file with this box's copies, in `bstar_nas.prom`. They are apart because the NAS is an NFS mount: when it stops answering, a process reading it waits in the kernel and can't be stopped or restarted until it answers again. Once, one container did both, and a restart during a NAS stall failed and left castor's model, GPU and download readings off for an hour. Now a stall can hold up only the NAS numbers (`bstar_nas_walk_seconds` says how old they are). If `bstar-nas-exporter` ever stays stopped after the NAS comes back, `docker start bstar-nas-exporter`.

To change the dashboard, edit `ops/grafana/dashboard.py`, run it, and copy the JSON it writes to pollux. Grafana reloads it within a minute. For every host metric, also import dashboard 1860 (Node Exporter Full).

Grafana runs from a small image of its own (`ops/grafana/Dockerfile`): the official one with the Binary Star logo, favicon and login background copied over Grafana's, a dark theme, and this dashboard as the home page. Charts with one line per box draw castor in blue and pollux in amber, the logo's colours. `make monitor` rebuilds the image, so a new Grafana version or a change in `ops/grafana/brand/` takes effect the next time you run it.

Grafana reads `GRAFANA_ADMIN_PASSWORD` only on its first start, when it creates its database; after that, changing it in `.env` does nothing. To change the password, put the new one in `.env` on pollux, then run this in `~/binarystar`:

```sh
sed -n 's/^GRAFANA_ADMIN_PASSWORD=//p' .env | tr -d '\n' | docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin
```

`POSTGRES_PASSWORD` is the same: Postgres keeps the password it started with. Change it with `docker exec litellm-db psql -U litellm -c "ALTER USER litellm PASSWORD '$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)'"`, then `make gateway` so LiteLLM connects with it.

Large models take 100–200GB each. They run from each box's own drive (`MODELS_DIR`, `/srv/models`). The Synology NAS keeps a copy of every model at `/mnt/nas/models` (NFS, mounted on first use), so each model comes over the internet once and over the home network after that:

```sh
./models/nas.sh list                                  # what's on this box and on the NAS
./models/nas.sh push                                  # copy finished models to the NAS
./models/nas.sh pull unsloth/Qwen3-Coder-Next-GGUF    # copy one back
```

The NAS's address is set in two places on each box, and nowhere in this repo: the NFS line in `/etc/fstab`, which `nas.sh`, the firewall and `uplink.sh status` read, and `NAS_HOST` in `.env`, for the hub's NAS card. To set it up or move it:

```sh
# /etc/fstab, one line (mounted on first use; nofail so a missing NAS never stops a boot)
<NAS address>:/volume1/models /mnt/nas/models nfs defaults,_netdev,nofail,x-systemd.automount,x-systemd.idle-timeout=600,x-systemd.mount-timeout=30 0 0

sudo systemctl daemon-reload && sudo systemctl restart mnt-nas-models.automount
# then NAS_HOST=<NAS address> in .env, and:
make hub
sudo ./host/firewall.sh install      # it lets the NAS in by the address in /etc/fstab
```

On the NAS, the `models` share has one NFS rule (Control Panel → Shared Folder → `models` → Edit → NFS Permissions): client `<home network>/24`, Read/Write, squash "Map all users to admin", asynchronous, and connections from non-privileged ports allowed. The rule covers the whole home network because a box reaches the NAS from whichever address its path has at that moment: its Wi-Fi, its own cable, or pollux's cable when castor goes through it. A mount opened before a cable went in stays on Wi-Fi until it reconnects (see `ss -K` above).

Narrowing that rule is not yet safe. On 2026-12-09 it was replaced with one rule per box address, with non-privileged ports denied. Both boxes then failed with `Stale file handle`, on their open mounts and on a fresh `mount`, even though the NAS listed them connecting from allowed addresses. Putting the original rule back fixed both mounts within seconds, with no remount. The cause isn't known. To try a stricter rule, use a test share first: change one setting at a time, and after each change mount it fresh from both boxes. Only then change `models`.

### Backups

Everything the chat page knows lives in one Docker volume on pollux, and LiteLLM's keys and usage logs in one Postgres database. `ops/backup.sh` copies both to the NAS every night:

```sh
sudo ./ops/backup.sh install      # on pollux, once: runs nightly at about 04:00 (bstar-backup.timer)
make backup                       # back up now
./ops/backup.sh status            # last run, next run, and the backups on the NAS
```

Each night makes a folder `/mnt/nas/models/backups/pollux/<date>/`, holding `open-webui.tar.gz` (chats, users, settings, memories, knowledge, uploaded files and the document-search index) and `litellm.sql.gz`. The databases are copied with SQLite's backup call and `pg_dump`, so a copy taken mid-chat is still whole. The 2.6 GB of models Open WebUI downloads for itself (`cache/`) are left out. The newest 14 folders are kept. Set `BACKUP_DIR` or `BACKUP_KEEP` in `.env` to change the folder or the count. If the NAS isn't mounted, the run fails and writes nothing. Each successful run records its time and size in `ops/textfile/backup.prom` (`bstar_backup_last_success_timestamp_seconds`).

To restore, in `~/binarystar` on pollux:

```sh
b=/mnt/nas/models/backups/pollux/<date>
docker stop open-webui
docker run --rm -v gateway_open-webui:/data -v "$b":/b:ro alpine \
  sh -c 'find /data -mindepth 1 -maxdepth 1 ! -name cache -exec rm -rf {} + && tar -xzf /b/open-webui.tar.gz -C /data'
docker start open-webui

docker stop litellm
docker exec litellm-db psql -U litellm -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' litellm
gunzip -c "$b/litellm.sql.gz" | docker exec -i litellm-db psql -q -v ON_ERROR_STOP=1 -U litellm litellm
docker start litellm
```

`.env` isn't backed up: keep its passwords and keys somewhere safe yourself.

A new Postgres major version can't read the old one's files, so moving LiteLLM's database to one (Renovate never offers it) is a dump and a restore, in `~/binarystar` on pollux:

```sh
docker stop litellm
docker exec litellm-db pg_dump -U litellm -Fc litellm > ~/litellm-before-upgrade.dump
docker stop litellm-db && docker rm litellm-db
# change FROM postgres:<major> in gateway/compose.yaml
docker compose -f gateway/compose.yaml --env-file .env up -d --build litellm-db
docker exec -i litellm-db pg_restore -U litellm -d litellm --exit-on-error < ~/litellm-before-upgrade.dump
make gateway
```

Postgres 18 and later keep each major's files in their own folder of the `litellm-pg` volume (`/var/lib/postgresql/<major>/docker`), so the new one starts empty beside the old, and going back is changing `FROM` back. Delete the old folder once the new one has run for a while. (Postgres 17 kept its files in the `litellm-db` volume, which stays until you remove it: `docker volume rm gateway_litellm-db`.)

### Updates and vulnerabilities

Three things watch for what is out of date, and none of them installs anything:

- **Renovate** (`renovate.json`, run by `.github/workflows/renovate.yml` on GitHub every day) reads every version this repo pins: the images in the compose files and Dockerfiles, and llama-swap, Loom, kyuz0's toolbox build, Halogen, Gufo, stable-diffusion.cpp, Grafana and Trivy in `.env.example` and the Dockerfiles. Its **Versions and updates** issue lists them all with what's newer, and update pull requests arrive on Monday mornings: a new build of the same tag (a digest) in one weekly pull request, the gateway's images each on their own, and a new Postgres major never. Halogen, Gufo and stable-diffusion.cpp wait until you tick their box in that issue, because each is pinned to a benchmarked build or a checksum. Merging changes only the repo: copy it to the boxes and bring the box's `.env` in line, as `AGENTS.md` says.
- **`host/updates.py check`**, hourly on each box, records Ubuntu updates waiting (security and other), whether a reboot is needed, firmware updates, each running container's image against the newest build of its tag (a registry lookup every 6 hours, without pulling), versions in the box's `.env` that differ from `.env.example`, the versions of the main pieces, and the version of the service in each container. That one is asked of the service itself (`PROBES` in `updates.py`: Open WebUI's `package.json`, `postgres --version`, the Python package's version and so on), because an image's version label often names its base instead (Ubuntu's, Fedora's) or a branch (`main`), and the images built here carry their base's labels. Gluetun's label is right and is used; a container not listed gives its label only if its image comes from a registry, and the parts written in this repo (the hub, the Models page, the exporters, Videos, Resolver) have none.
- **`host/updates.py scan`**, every Sunday night, has Trivy read every running image and count the vulnerabilities that a newer package already fixes, by severity. It runs at low priority, so a model answering at the same time keeps its speed. The full list for each image lands in `/var/lib/bstar-updates/trivy/`.
- **`host/updates.py models`**, every morning on each box, checks every model folder against its Hugging Face repo, file by file: the same size and SHA-256 as upstream, or not. A file that differs counts as **newer upstream** when the repo changed it after this copy was written (uploaders such as unsloth re-upload fixed quants under the same name), as **differs** when it didn't (the copy isn't what was downloaded), and a file the repo no longer has as **gone upstream**. A file the repo never had (the repo hasn't changed since the copy was written, so it came from another repo) is noted as foreign, and a folder whose model files all came from elsewhere shows as **from another repo**. Only weights, configs and tokenizers count: a README, licence or picture edited upstream is listed in the details but is not an update. It also follows each model's `base_model` links to the original model (for a GGUF, the model it was quantized from) and records when that last changed. Hashes are cached by size and modification time, so only new files are read: the first run reads every model once (about 1 GB/s, at idle disk priority), later runs take seconds. It downloads nothing: to take a newer version, download the model again from the fetcher page. Folders under `local/` (built on the boxes) are checked against the repo each was published to, listed in `models/published.json`, and skipped if unpublished; repos that no longer exist or need access show as such.

```sh
make updates                      # on each box, once: the timers, a first check, a first scan in the background
./host/updates.py status          # what the last check, scan and model check found, file by file
sudo ./host/updates.py models     # check the models now
systemctl list-timers 'bstar-*'   # when they run next
```

They write to `ops/textfile/` (`bstar_updates.prom`, `bstar_vulns.prom`, `bstar_models.prom`). Each box's card in the hub gets an **Updates** line (with "model update" when a model has newer files upstream), the hub's Upkeep table a **Models upstream** row, and Grafana an **Updates and security** row: updates waiting, reboot, firmware, vulnerabilities by image, images with a newer build, every model against Hugging Face, versions on each box and `.env` pins that differ from the repo.

Where an upstream image ships with fixable vulnerabilities, the boxes run a copy built on top of it with the fixes, named `binarystar/<name>`: Halogen (`llm/halogen/engine/Dockerfile`), Open WebUI, Kokoro, Playwright, Postgres, Jupyter, Open Terminal and videos (inline in `gateway/compose.yaml`), Gluetun (`gateway/compose.vpn.yaml`), Docling (`gateway/docling/Dockerfile`), Grafana (`ops/grafana/Dockerfile`) and Prometheus (`ops/compose.yaml`). System packages: every installed package its distribution has an update for, found with a dry run of `apt-get upgrade` and installed with `--only-upgrade`, so the list never goes stale; a package from another repository (PostgreSQL's own, NodeSource's Node.js) keeps the version its image was built with. Alpine images take `apk upgrade`. Python packages get a floor at the fixed version and the next major as a ceiling, with `pip check` stopping the build on a conflict, and torch comes from PyTorch's CPU-only index. Parts nothing here runs are removed with what they carry: Postgres's gosu, Playwright's npm, the Java jars in Docling's Ray, the Docker CLI plugins in halogen-ctl and Open Terminal (no Docker socket there), Prometheus's `promtool`, and every data-source plugin Grafana bundles except Prometheus's. What a rebuild can't fix waits for upstream: the Go libraries inside llama-swap, Gluetun and node-exporter, the Node.js packages inside Jupyter's and Open Terminal's apps, and LiteLLM's Python packages (its image is used as it is, and new builds come often). The scan leaves out what `host/trivy-ignore.yaml` lists, each with the reason the flagged code isn't there: for now, the setuptools that pip names in its own SBOM, of which pip carries only `pkg_resources`. Each pins its base by version or digest, so Renovate still proposes every upstream release, and the hourly check, which skips images built on the box, doesn't. When a new base already has a fix, drop that line. Before deploying a change to one of them, start the patched image next to the running one and compare the two (the way `bench/vision.py` does for Halogen): a build that passes `pip check` can still fail at start, as removing Ray from Docling did.

**Newer images: the Upgrade button.** The hub's Upkeep table has an **Upgrade** button in each box's **Newer images** row when that box has an image with a newer build of its tag, or a container still running an older image than the box has. It writes a request to `gateway/state/images`, and a systemd path unit (`host/images.py`, installed once per box with `make images`) does the work as root, so the hub never gets Docker. It acts on what the last hourly check found, never on what the request says. It pulls each newer image once, waits for the same quiet moment as the nightly updates below (checking every 30 s for up to 30 minutes), then restarts each container whose image changed with `make recreate`. Compose recreates only those containers, with the files and settings `make hub`, `fetcher`, `monitor` and `gateway` use, and the hub goes last. Every restarted container must be running again within 3 minutes, and healthy if it has a health check. Then the hourly check runs again, so the row shows the new state. The row says `upgrading · waiting` (or pulling, restarting, checking) while it works. If anything fails it says **failed**; hover over the row for what happened, or see `journalctl -u bstar-images`. Some containers are left alone: an image pinned by digest (LiteLLM; Renovate proposes those), the model server and Halogen's engines (`make up`, while the box is idle), and containers compose didn't start. Images built on the box (`binarystar/...`) are rebuilt by their `make` target, not pulled. `./host/images.py` shows what the button would do now.

**Docker and Tailscale.** Ubuntu's unattended-upgrades installs Ubuntu's own updates every morning, but nothing from Docker's or Tailscale's repositories. `host/autoupdate.py` installs those, every night from 05:00 (a systemd timer; `make autoupdate` installs it once per box and shows what it would install now). Upgrading Docker restarts every container and upgrading Tailscale drops the tailnet for a few seconds, so it waits until both boxes are quiet: no request running on either box's llama-swap, no download or NAS copy on either Models page, no cluster run, and no backup, vulnerability scan or image cleanup running. If they stay busy it tries every 5 minutes for 75 minutes, then waits for the next night. castor goes first, and pollux takes a version only once castor has run it for a day, so a bad release reaches one box. Afterwards everything that worked before must work again within 10 minutes: Docker, Tailscale, the hub, llama-swap, the firewall, and every container that was running with a restart policy. If something doesn't, automatic updates stop on that box (on castor, pollux waits too) and Grafana emails; `sudo ./host/autoupdate.py release` starts them again. Config files changed on the box are kept, and a plan that would remove a package is refused.

**Old images.** Every pull and rebuild leaves the image it replaced on the box, and here each is gigabytes. `host/cleanup.py` runs every Sunday morning (a systemd timer; `make cleanup` installs it once per box and lists what it would remove now). It removes an image only when no container uses it, running or stopped, and nothing in the box's configuration names it: a service in any compose file (every profile, the VPN file too), a base image its builds start FROM, a `*_IMAGE` pin in `.env` or `.env.example`, or the Trivy image. So the images needed only now and then stay: Halogen's engine and Gufo, started only while one of their models is loaded; Gluetun while the VPN is off; Trivy. An image pulled or tagged in the last day stays too, so a test survives the night. It also drops build cache unused for 30 days, and it never touches volumes: the cluster's tensor cache and the scan's database look unused whenever nothing runs them. If a compose file can't be read, it removes nothing. `./host/cleanup.py` shows the plan with the reason each image stays; `sudo ./host/cleanup.py run --now` cleans up at once, without the day's grace.

Grafana emails when security updates have waited two days (unattended-upgrades should have installed them), when a box has needed a reboot for a week, when an image has a critical vulnerability with a fix, when automatic updates stop after a failed check, and when the check, the scan or the nightly update stops running. Each alert repeats weekly until it clears. The rules are in `ops/grafana/provisioning/alerting/updates.yaml`. To turn email on, put the mail server and the address in `.env` on pollux, then run `make monitor`:

```sh
SMTP_HOST=smtp.gmail.com:587
SMTP_USER=<the Gmail address that sends>
SMTP_PASSWORD=<an app password: Google Account > Security > 2-Step Verification > App passwords>
ALERT_EMAIL=<who gets the alerts>
```

To check the mail settings, open **Alerting > Contact points** in Grafana and press **Test** on **Binary Star email**.

## Benchmarks

```sh
make bench MODEL=qwen4-35b-a3b                        # on the box serving it
python3 bench/bench.py --base http://castor:8080/v1 --model minimax-m2.5 --runs 5
```

Put your own prompts in `bench/prompts/*.txt`. Each run is appended to `bench/results/<date>.jsonl`. The first request is reported separately because it includes the model load. Run it against a box's `:8080`, not the gateway, so llama-server's exact timings come through.

## Speed

Writing speed on these boxes is capped by memory bandwidth (about 256 GB/s): every token reads the model's active weights once. Three flags get past that where they can. The first two are on every chat model (`${fast}`); the third is added for models that support it (`${fast-mtp}`), or the fourth for Qwen3.6 (`${fast-dflash}`):

- `-ub 2048 -b 2048`: reads prompts in bigger batches. Prompts read 25–60% faster; writing speed doesn't change.
- `--spec-type ngram-mod` (tuned, see Edits below): guesses the next tokens by finding the same text earlier in the conversation, and the model checks a batch of guesses in one pass. When a model repeats text back (an agent rewriting a file it was shown), nearly every guess is right. Elsewhere it rarely guesses, so it costs almost nothing.
- `draft-mtp` (`--spec-type ngram-mod,draft-mtp --spec-draft-n-max 2`): some models ship an extra layer trained to guess the next tokens (multi-token prediction, GGUF key `nextn_predict_layers`). It guesses on every step, so new text gets faster too. It costs about 12% of prompt-reading speed. Unsloth publishes Qwen3.6 with that layer kept in a separate repo (`unsloth/Qwen3.6-35B-A3B-MTP-GGUF`); their usual GGUFs drop it.
- `draft-dflash2` (`--spec-type ngram-mod,draft-dflash2 -md <draft> --spec-draft-n-max 7`): a separate small draft model trained for one model (DFlash2, block diffusion), which guesses 7 tokens at once from the model's own internal state. Only Qwen3.6 used it (`aminya/Qwen3.6-35B-A3B-DFlash2-GGUF`, Q8_0, 0.6 GB), in place of its MTP layer, while pollux ran it (until 2026-12-11).

Measured on 2026-12-05 (400 tokens out, temperature 0; "edit" = return 9,000 characters of `fetcher.py` with one function renamed):

| Model | Prompt reading | Writing, new text | Writing, edit |
|---|---|---|---|
| Qwen3.6 35B-A3B | 1436 → 1794 tok/s | 61 → 62 tok/s | 61 → 299 tok/s |
| Qwen3-Coder-Next 80B-A3B | 921 → 1361 tok/s | 49 → 51 tok/s | 49 → 233 tok/s |
| gpt-oss-120b | 926 → 1160 tok/s | 54 tok/s | 54 tok/s |
| MiniMax M2.5 (castor) | 335 → 536 tok/s | 33–35 tok/s | 33–35 tok/s |

gpt-oss and MiniMax think before answering, so their output rarely repeats the prompt word for word and the guesses don't land. Both are already near the bandwidth limit.

MiniMax M2.7, the successor of M2.5 with the same design and size, was tried on castor on 2026-12-11 (unsloth's UD-Q3_K_XL, 95 GiB, 64k context with the same 8-bit cache) and not kept. With the method of the Engines tables and the quality test of Uncensored models (reasoning effort medium, 4,000 tokens per MMLU-Pro answer, 6,000 per HumanEval task), M2.5 → M2.7: code 32 → 25 tok/s, prose 33 → 36, whole-file edits 88 → 60 (both exact), prompt reading 502 → 470 tok/s, follow-up in a 24k-token chat 0.79 → 0.78 s, MMLU-Pro 74 → 66 of 120, HumanEval 54 → 47 of 60. M2.7 thinks longer (2,100 tokens per MMLU-Pro answer against 1,800) and ran out of room on 45 answers against M2.5's 21; its one gain is twice the context in the same memory.

Qwen3-Coder-Next has no MTP layer: Qwen's general Qwen3-Next has one, but Qwen published Coder-Next without it. Separate draft models made for it were tried on castor on 2026-12-11, each beside `${fast}`, with the method of the Engines tables (code 2,500 / 700 tokens, prose, edit; median of 3). Their guesses were accepted only about 20% of the time for DFlash (z-lab's draft, in AtomicChat's and Anbeeld's GGUF conversions, which the latter made for a llama.cpp fork) and 40% for EAGLE-3 (jdluzen's GGUF, whose card says mainline llama.cpp did not run it yet), so none was kept:

| Setup | Code, 2,500 / 700 tokens | Prose | Edit (exact) | Memory |
|---|---|---|---|---|
| `${fast}` (kept) | 47 / 67 tok/s | **62** | 185 | **54 GiB** |
| + DFlash, 7 tokens a step | **62** / 55 | 35 | 187 | 63 |
| + DFlash, 15 tokens a step | 41 / 37 | 22 | 179 | 63 |
| + EAGLE-3, 4 tokens a step | 40 / **103** | 36 | 177 | 59 |

Scored the same day as `qwen4-35b-a3b` (thinking off; Uncensored models has the method), Coder-Next → Qwen4: HumanEval 56 → 54 of 60, MMLU-Pro direct 64 → 60, worked 84 → 99 of 120. On the same bench Qwen4 on Halogen is faster at everything: code 159 tok/s, prose 103, whole-file edits 274, prompt reading ~4,050, follow-up 0.07 s, in the same memory. So Coder-Next was retired that day; its files stay on the NAS (`castor.yaml` says how to bring it back).

With the model's own guessing layer, measured on 2026-12-06 (400 tokens out, thinking off; "edit" = return 12,000 characters of `fetcher.py` with one function renamed; prompt = an 8,700-token read):

| Model | Setup | Code | Prose | Edit | Prompt reading |
|---|---|---|---|---|---|
| Qwen3.6 35B-A3B UD-Q4_K_XL (pollux) | `${fast}` | 61 tok/s | 61 tok/s | 423 tok/s | 2052 tok/s |
| | `${fast-mtp}` (MTP file) | **92 tok/s** | **87 tok/s** | **447 tok/s** | 1800 tok/s |
| Qwen4 35B-A3B Q8_0 (castor) | nothing | 47 tok/s | 47 tok/s | 45 tok/s | 1406 tok/s |
| | `${fast}` | 43 tok/s | 47 tok/s | 365 tok/s | 1407 tok/s |
| | MTP only, 2 guesses | 68 tok/s | 58 tok/s | 67 tok/s | 1238 tok/s |
| | `${fast-mtp}` | **64 tok/s** | **57 tok/s** | **386 tok/s** | 1242 tok/s |

Guessing 2 tokens a step beat 1 and 3 on both models (Qwen4 with 3: 60 and 51 tok/s). The two kinds of guessing combine well: ngram takes over when the model copies text, MTP the rest of the time. On Qwen4 the combination costs a few tokens a second on new code against MTP alone, and gains 6x on edits. Served through llama-swap, Qwen4 (262k context) wrote 61 tok/s and Qwen3.6 (64k context) 97 tok/s on a short coding request.

A DFlash2 draft model against MTP on Qwen3.6, measured on 2026-12-09 on pollux (median of 3 runs, temperature 0, 700 tokens out, 2,500 with thinking; "edit" = return `host/status.py` with one function renamed; prompt = an 8k-token read; follow-up = the next turn of a 28k-token chat):

| Setup | Code, thinking on | Prose, thinking on | Code, thinking off | Prose, thinking off | Edit | Prompt reading | Follow-up |
|---|---|---|---|---|---|---|---|
| `${fast-mtp}` | 90 tok/s | 103 tok/s | 106 tok/s | **100 tok/s** | **255 tok/s** | ~1,820 tok/s | 0.21 s |
| DFlash2 Q8_0 alone | **122 tok/s** | 106 tok/s | **151 tok/s** | 63 tok/s | 109 tok/s | ~1,880 tok/s | 0.24 s |
| DFlash2 BF16 alone | | | 131 tok/s | 55 tok/s | 95 tok/s | | |
| `${fast-dflash}` (ngram + DFlash2 Q8_0, in use) | 110 tok/s | **119 tok/s** | 129 tok/s | 84 tok/s | **255 tok/s** | | |

Every edit came back exact. DFlash2 guesses new code well but prose poorly with thinking off, and alone it halves edit speed; ngram restores the edits. Thinking is on by default, so `${fast-dflash}` is 15-20% faster in chat at the cost of prose with thinking off. It holds the same memory as `${fast-mtp}` (about 32 GB at 262k context), since DFlash2 leaves the file's MTP layer unused. DFlash2 drafts for the other models don't help here: Qwen4's (on Gufo) was faster on new text but not exact on edits (see Uncensored models), and Flash-Next's does not run on llama.cpp yet.

### Edits

Rewriting a whole file, Qwen3.6, a 12,000-character slice of `fetcher.py` (about 3,300 tokens back), three tasks: rename one function, rename a variable used 14 times, add a docstring to every function:

| Setup | Time for the three |
|---|---|
| no guessing | 176 s |
| `ngram-mod`, llama.cpp defaults (start after 24 matching tokens, guess 48–64) | 45 s |
| start after 12, guess 32–256 (now in `${fast}`) | 34 s |
| start after 8 | 50 s (too many wrong guesses) |
| guess at most 32 | 49 s |

Qwen3-Coder-Next: 54 s with the defaults, 47 s with the tuned settings. `ngram-simple` and `ngram-map-k` land between the two.

The bigger win is not rewriting the file at all. The same rename returned as two SEARCH/REPLACE blocks took 4.5 s (151 tokens out, applied exactly) against 58 s for an untuned whole-file rewrite. Use agents whose edit tool replaces exact strings (opencode, aider's `diff` format, Claude Code-style `Edit`), not ones that send whole files back. The guessing above then covers the cases where a model does copy text.

Prompt reading between agent turns is fine on this build: over a six-turn, 17,700-token conversation each turn re-read only the new 20–70 tokens, with or without the model's thinking sent back. Lowering the checkpoint spacing (`-cms`) changed nothing. Older llama.cpp builds re-read the whole prompt every turn on Qwen3.5/3.6 and Coder-Next.

A separate draft model (EAGLE3) made gpt-oss slower in others' reports on this chip, so it isn't set up. The ROCm build reads prompts faster than Vulkan but writes slower on these MoE models, so the boxes stay on Vulkan.

### Engines

Three engines built for these AMD chips were tested against llama.cpp on 2026-12-06 on castor (thinking off, 400 tokens out; "edit" = return 12,000 characters of `fetcher.py` with one function renamed; "first word" = an 8,700-token prompt; "follow-up" = the next turn of that chat):

- **Loom** (`hrx-loom` on PyPI, Apache-2.0): AMD's engine. It runs ready-made packages from huggingface.co/loom-fun (program, tokenizer and GGUF weights). It is in the model-server image beside llama.cpp, so a config entry can run `loom-serve` instead of `llama-server` (`${loom}`).
- **Gufo** (`ghcr.io/gufo-org/toolboxes/gufo-runtime`, MIT): runs ordinary GGUF files, so it can run fine-tuned or abliterated versions that Halogen and Loom have no files for. Its own image (Nix-built, ~8 GB), started like Halogen's. It got much faster after this table: its 2026-12-07 build runs Qwen4 at ~140 tok/s on code, 336 on the edit and ~3,100 tok/s prompt reading (see Uncensored models).
- **Halogen** (`ghcr.io/peonist-ai/halogen-flash-server`, by Peonist; free licence that allows commercial use, not open source): its own image with its own ROCm, running its own `.hgn` files from huggingface.co/peonist-ai (`./models/pull.sh halogen`). Each file comes with a lookup table read from disk as needed and a small draft model. The boxes run it as `binarystar/halogen`: the release `HALOGEN_IMAGE` names, plus the security fixes Peonist's image lacks (Debian's updates, newer Pillow and certifi; `llm/halogen/engine/Dockerfile`), which `make up` builds. After changing either, check that the models still read images and keep their speed: `python3 bench/vision.py --model qwen4-35b-a3b` and `make bench MODEL=qwen4-35b-a3b`.

| Model and engine | Code | Prose | Edit | Prompt reading | First word | Follow-up, 28k chat |
|---|---|---|---|---|---|---|
| Qwen4 UD-Q4_K_XL, llama.cpp `${fast-mtp}` | 65 tok/s | 69 tok/s | **354 tok/s** | ~1,200 tok/s | 7.3 s | 0.2 s (8k chat) |
| Qwen4 UD-Q4_K_XL, Gufo (MTP) | 100 tok/s | 92 tok/s | 282 tok/s | ~3,150 tok/s | 2.9 s | 0.08 s (8k chat) |
| Qwen4 UD-Q4_K_XL, Loom (MTP) | 105–111 tok/s | 91–94 tok/s | 167 tok/s | **~3,850 tok/s** | **2.3 s** | **0.06 s** |
| Qwen4 ht4, Halogen | **137–140 tok/s** | **109 tok/s** | 231–241 tok/s | **~3,800–3,900 tok/s** | **2.1–2.3 s** | **0.07 s** |
| Qwen3.6, llama.cpp `${fast-mtp}` (UD-Q4_K_XL) | 91 tok/s | 87 tok/s | **413 tok/s** | ~1,800 tok/s | 4.9 s | **0.2 s** |
| Qwen3.6, Loom (Q4_K_M + DFlash draft model) | **114–122 tok/s** | **99–103 tok/s** | 116 tok/s | **~2,900 tok/s** | **3.0 s** | 11 s |

Every engine returned the edit exactly and made the tool call. Halogen's Qwen4 sometimes puts a sentence before the code, depending on the prompt; the code itself was exact in all 9 tries. With two requests at once, Halogen finished both in 4.3 s, Loom in 4.9 s, Gufo in 6.5 s and llama.cpp in 8.8 s.

Halogen also runs Qwen3.8-Flash-Next, a bigger model with no llama.cpp or Loom version: 101 tok/s on code, 75 on prose, 144 on the edit (exact), ~2,250 tok/s prompt reading, follow-ups in 0.12 s. That is about twice Qwen3-Coder-Next on llama.cpp.

What is in use:

- `qwen4-35b-a3b` on castor runs on Halogen: the official Qwen4 (`qwen4-35b` is SC117's uncensored version, also on Halogen; see Uncensored models). It holds 48 GiB (weights, a context pool shared by 4 conversations, working memory) plus a 19 GiB lookup table in the file cache, has a 1M context (1,048,576 tokens, Qwen4's native length) and takes images. It thinks briefly before answering unless the request turns that off (`"reasoning_effort": "none"`, or `chat_template_kwargs: {enable_thinking: false}`); the thinking comes back in `reasoning_content`. Its Loom package is kept on the NAS, and `castor.yaml` has the lines to go back to Loom. Since 2026-12-09 both Qwen4 models guess with Peonist's draft head v2 (`qwen4-35b-a3b-drafter-v2.hgn`, 510 MB, published 2026-12-08 for Halogen 0.22.4), which Halogen takes over v1 when both are beside the checkpoint; delete v2 from the folder to go back to v1. Tested that day with thinking off (tok/s; v1 / v2 / no draft head, so the checkpoint's own MTP head guesses):

| | Code | Prose | Whole-file edit | Prompt reading 8k / 17k | Writing after a 146k prompt |
|---|---|---|---|---|---|
| `qwen4-35b-a3b`, v1 | 155 | 97 | 243 | 3,990 / 3,780 | 115 |
| `qwen4-35b-a3b`, **v2** | **168** | 95 | 244 | 4,190 / 4,030 | 123 |
| `qwen4-35b-a3b`, own MTP head (Qwen's first) | 132 | 94 | 238 | 4,200 / 4,030 | 103 |
| `qwen4-35b`, v1 | 156 | 93 | 243 | 3,970 / 3,750 | 119 |
| `qwen4-35b`, **v2** | **163** | 92 | 244 | 4,200 / 4,020 | 130 |
| `qwen4-35b`, own MTP head (Qwen's update of 2026-12-07) | 160 | 98 | 245 | 4,190 / 4,030 | 117 |

Every edit came out exact, every answer was the same across three runs, and each found a code hidden in the 146k-token prompt. v2 costs about 0.5 GiB more. Qwen's MTP update (2026-12-07 and 12-08) matters on Halogen only without a draft head: Peonist's checkpoint carries the first MTP layer, `qwen4-35b`'s (built from the later weights) the updated one, 21% faster on code. SC117's GGUF, for Gufo, already has the updated layer (SC117's MTP patch reports it up to date).

Halogen 0.23.1 (since 2026-12-11) made whole-file edits faster with the same files: greedy, thinking off, `qwen4-35b-a3b` 160 tok/s on code (155 on 0.22.4), 104 on prose (103), 276 on the edit (249, still exact); sampled at the card's temperature 1.0, about 140 on code. `qwen3.8-flash-next` 111 / 64 / 144 (131 on 0.22.4). Each Qwen4 needs 1.2 GiB more working memory (54 GiB, see Sharing memory); Flash-Next's size is unchanged. Reaching 200 tok/s on new text would take a better draft head or fewer bits a weight, not a setting: a sweep on 0.22.4 found Halogen's own choice of guessing depth (2, up to 7 when it pays) faster than any fixed `HALOGEN_MTP_DEPTH` from 2 to 7 (128-146 on code, prose down to 66); `HALOGEN_CONC_MODE=0` gave code +4% but prose -11% and edits -4%; one slot, a 256k context, `HALOGEN_WIDE_PASS=0` and `HALOGEN_DECODE_PREFETCH=0` changed nothing.

Halogen 0.23.2 (since 2026-12-12) serves several chats at once faster, with the same files and the same memory. On castor, `qwen4-35b-a3b` with the same test (0.23.1, 0.23.2, 0.23.2, 0.23.1 in turn): two chats at once 231 tok/s in all (221 on 0.23.1), four at once 292 (272), 76 each (71); alone 163 on code (160), 105 on prose (104), 282 on the edit (275, still exact); prompt reading about 3,940 tok/s on both. Flash-Next's files did not change.
- `qwen3.8-flash-next` on castor runs on Halogen. It holds 89 GiB plus a 48 GiB lookup table in the file cache, so nothing else loads beside it; the first request waits about 45 s for it to load. 256k context, its native length. `qwen3.8-flash-next-1m` is the same model stretched to 1M (see Long prompts).
- `qwen4-35b-a3b-pollux` on pollux runs on Halogen since 2026-12-11: the same files and settings as castor's `qwen4-35b-a3b`, so a second Qwen4 is free while castor is busy. `qwen4-35b-pollux` is the same for castor's uncensored `qwen4-35b` (150 tok/s on code, the same 54 GiB). The two don't fit in pollux's pool together, so each unloads the other, the uncensored one first. It replaced Qwen3.6 on llama.cpp (text-copy plus a DFlash2 draft model), measured the same day on pollux with the method of the DFlash2 table in Speed:

| | Code / prose, thinking on | Code / prose, thinking off | Whole-file edit | Prompt reading | Follow-up (25k chat) | MMLU-Pro worked / direct | HumanEval | Memory |
|---|---|---|---|---|---|---|---|---|
| Qwen3.6, llama.cpp | 115 / 92 tok/s | 121 / 63 tok/s | 253 tok/s, exact | ~1,850 tok/s | 0.26 s | 88 / **66** of 120 | **55** of 60 | **33 GiB** |
| Qwen4, Halogen | **139 / 106 tok/s** | **159 / 103 tok/s** | **274 tok/s**, exact | **~4,050 tok/s** | **0.07 s** | **99** / 60 of 120 | 54 of 60 | 54 GiB |

It also reads images and takes 1M tokens (Qwen3.6 here: text, 256k). It costs 21 GiB more, so a video model no longer stays loaded beside it (Sharing memory). `pollux.yaml` has the lines to go back (`./models/pull.sh fast` fetches the files). Loom's Qwen3.6 package (an older format than Qwen4's) kept only the first ~4k tokens of a chat between turns, so each follow-up re-read the rest: 1.7 s at 8k tokens, 5.2 s at 17k, 11 s at 28k, against 0.2 s on llama.cpp; it is kept on the NAS only (`./models/pull.sh loom-qwen3.6`).
- llama.cpp stays ahead on whole-file rewrites: its ngram guessing copies text. Gufo and Halogen come next; Loom has nothing like it.

Long prompts. Measured on 2026-12-07 with a random code hidden at a random depth in one long document (this repo's text, repeated); every run found the code. "Read" is the wait for the first word, with nothing cached:

| Model | 8k | 128k | 256k | 512k | ~1M (996k) | Writing at ~1M |
|---|---|---|---|---|---|---|
| `qwen4-35b-a3b` (1M) | 2.3 s | 37 s | 82 s | 3.2 min | 6.8 min | 93 tok/s |
| `qwen3.8-flash-next-1m` | 3.9 s | 64 s | 2.3 min | 5 min | 10.5 min | 77 tok/s |

Raising Qwen4 from 256k to 1M cost nothing on short prompts (still ~140 tok/s on code, follow-ups in 0.07 s), only 10 GiB more memory, so the one entry has it all. Qwen3.8-Flash-Next is natively 256k; reaching 1M needs YaRN (`HALOGEN_ROPE_YARN=4`), which rescales every prompt and makes short ones slightly worse, so it is a separate entry for long jobs only. In `ctl.py` such settings are a model's `variants`, chosen by the fourth word of `halogen-run`. A whole long prompt is read once; the follow-up turns of that chat are fast again.

Two quirks of Loom 0.3.0 behind llama-swap. It answers only to its own model id, so each entry sets `useModelName`. It drops a request that carries two `Accept-Encoding` headers, and llama-swap sends two when the client asks for nothing but `identity`, `br` or `*`. Python's `urllib` does that by default and gets a 502. Browsers, curl, the OpenAI SDKs and LiteLLM (so the gateway) are fine; `bench/bench.py` asks for `gzip, deflate`.

How Halogen and Gufo run behind llama-swap. Their images cannot be merged into the llm image, so each such model runs in a container of its own, started by `halogen-ctl` (`llm/halogen/ctl.py`), a small service beside llama-swap and the only container with Docker's socket. llama-swap's command for the model is `halogen-run <id> <port> <folder> [variant]`, which asks `halogen-ctl` over a socket file to start that folder, prints the container's log and stays running. `halogen-ctl` accepts only the folders in its own list, a port and a model id, so a compromised llm container can start those containers and nothing else. When llama-swap unloads the model, `halogen-run` waits until the container has stopped (up to the entry's `unloadTimeout`), so the next model never loads beside it. The container shares the llm container's network, so its API is reachable only through llama-swap. To serve another Halogen model, add its folder to `MODELS` in `ctl.py` and an entry like `qwen4-35b-a3b`'s to the config; for a Gufo model, add its folder with `"engine": "gufo"`, its first GGUF file and its `gufo serve llm` options, and an entry like `qwen4-35b`'s. Both engines' `/metrics` use llama.cpp's names, so Grafana shows them like any other model. `halogen-ctl` also starts ComfyUI for pollux's `qwen-image-2.1` (`"engine": "comfyui"`, through `comfyui-run`; see Images).

### Images

The chat page makes and edits pictures with seven models on pollux, under llama-swap. Five run on stable-diffusion.cpp's `sd-server` (its upstream Vulkan build, pinned in `llm/Dockerfile`), and llama-swap passes on the OpenAI image routes (`/v1/images/generations`, `/v1/images/edits`). Qwen-Image 2.1 Turbo and Qwen-Image 2.1 NSFW run on ComfyUI (below), which is twice as fast for it:

- `z-image-turbo`: Tongyi's Z-Image Turbo (6B, Q8_0, Apache 2.0), with Qwen3 4B as its text encoder. Makes pictures from text: photographic, with lettering that comes out right. It cannot edit.
- `qwen-image-2.1`: Qwen-Image 2.1 Turbo (7B, Apache 2.0) on ComfyUI, with Comfy-Org's int8 file of it, AtomicChat's uncensored Qwen3-VL 8B (refusal direction removed) as its text encoder, which also looks at the pictures it is given, and Qwen-Image 2.1's decoder, at the Turbo settings (8 steps, CFG 1, its own sigma list). Makes photographic pictures from text, with lettering that comes out right, in about 20 s; edits a picture in about 60 s and combines two in about 100. The chat page's default for new pictures and edits since 2026-12-12. Files: `./models/pull.sh images`.
- `qwen-image-2.1-nsfw`: the same Qwen-Image 2.1, the full model rather than Turbo (Comfy-Org's int8), with tawsLoRa's FemaledVaginus-NSFW v1.3b LoRA (Civitai model 2986844, whose licence allows redistribution) and the uncensored text encoder, at the LoRA author's settings (`er_sde` with the `beta` scheduler, CFG 2.5, 50 steps). Explicit pictures from text, for admins only, and it cannot edit: it has no edit workflow, so it never works on a picture someone uploads. About 4 minutes a picture at 1024x1024. Files: `./models/pull.sh nsfw` (the LoRA from a Hugging Face copy, checked against the SHA-256 Civitai lists).
- `chroma-uncanny`: dawncreates' UnCanny v1.3 Flash, a photorealism fine-tune of Lodestone's Chroma1-HD (Flux-based, 8.9B, Apache 2.0) with a rank-256 flash LoRA merged in, Q8_0 from the author's own GGUF repo, with T5-XXL (fp16) as its text encoder and Flux's decoder (the same `ae.safetensors` as Z-Image's). Makes the most photographic pictures of the three, like candid film photos, but takes about three times as long as Z-Image Turbo and cannot spell. It cannot edit.
- `qwen-image-edit`: Qwen-Image-Edit 2511 (20B, Apache 2.0) with lightx2v's 4-step Lightning LoRA merged in, converted to Q8_0, and Qwen2.5-VL 7B as its text encoder, which also looks at the pictures it is given. Edits a picture from an instruction (add a scarf, change the season) and keeps the rest unchanged, or combines pictures (put the owl from one onto the fox in the other).
- `qwen-rapid-sfw` and `qwen-rapid-nsfw`: Phr00t's Qwen-Image-Edit Rapid AIO v23 (Apache 2.0), two merges of the same 2511 model with both Lightning LoRAs (8-step at 0.75, 4-step at 0.25) and photo-realism LoRAs merged in, the NSFW one with adult-content LoRAs too. They make and edit pictures like `qwen-image-edit`, and look more photographed. Published as ComfyUI all-in-one FP8 checkpoints (28 GB each), whose text encoder is stock Qwen2.5-VL 7B rounded to FP8 (identical in both) and whose decoder is byte for byte Qwen-Image's; so `./models/pull.sh rapid` takes only the diffusion model out of each, converts it to Q8_0 (21.7 GB) and deletes the checkpoint, and both run with `qwen-image-edit`'s Q8_0 encoder and decoder. The author's sampler, `euler_a` with the `beta` scheduler at CFG 1, at 4 steps.

None has a content filter: neither stable-diffusion.cpp nor ComfyUI runs a safety checker, community reports describe the first three as trained with little filtering, `qwen-rapid-nsfw` is merged for adult content, and `qwen-image-2.1`'s text encoder has its refusal direction removed (none tested here with explicit prompts; Rapid and Qwen-Image 2.1 only with animals). `make gateway` (`gateway/webui-models.py`) connects all seven to Open WebUI as image models, not chat models (`qwen-image-2.1-nsfw` and, since 2026-12-12, `qwen-rapid-nsfw` for admins only): a new picture and an edit both go to Qwen-Image 2.1 Turbo (since 2026-12-12; before, new pictures went to Z-Image Turbo) unless you pick another under **+** → **Image**. The **Size** row under it picks the shape of new pictures: Square 1:1 (1024x1024, what the models make otherwise), Landscape 3:2 (1216x832), Portrait 2:3 (832x1216), Wide 16:9 (1344x768) or Tall 9:16 (768x1344). The browser remembers it (`gateway/open-webui/brand/image-size.js` adds it to the Image feature of each message), and the server takes only these five sizes (`gateway/open-webui/patch.py`), whatever size the chat model asks for. An edit keeps the shape of the picture it starts from. A picture you attach to the message is the one the image tool changes: the chat model sees it but has no address to pass, so the tool takes the message's uploads when it is given none (`gateway/open-webui/references.py`, `given_images`). The **Pose** row below it (since 2026-12-12, for everyone) opens a sheet of 194 poses, grey mannequins grouped Standing, Action, Sitting, Kneeling, Crouching and Lying, with a search (59 more for admins, behind its NSFW switch); its **Make a pose** button opens a 3D mannequin to pose by dragging (VNCCS Pose Studio's viewer, `gateway/open-webui/pose-editor.html`); the one chosen or made goes into the message as a chip, with a tag above the message box, and goes with that message only, with a note telling the chat model to use the image tool (`gateway/open-webui/brand/image-pose.js`). The image tool then moves the character in the picture it is given, or in the one it has just made, into that pose: Qwen-Image 2.1 with MIUProject's VNCCS Pose Studio LoRA, its mannequin as picture 1 and the character as picture 2, and a fixed prompt that keeps the character and its whole outfit (`gateway/open-webui/poses.py`, the connection `binarystar-qwen-image-21-pose`, which the Image menu does not list). About 100 s at 1024x1024, square whatever the picture's shape; a new picture in a pose takes about 2 minutes. Poses read clearly from the front transfer well (a fighting stance, sitting back on one hand); some seen straight on, like kneeling upright, came out standing in tests. How the poses are made: `models/poses/README.md`. The **References** row below it (since 2026-12-12) opens a sheet of PoseWear's reference pictures (outfits, anime outfits, historical dress, portraits, hair & eyes, expressions, scenes, lighting, props, furniture, and poses from the POSE & CHARACTER Atlas in five angles; about 4,400), with categories and a search. For admins, an **NSFW** switch in this sheet and the Pose sheet (off in every new tab) adds what is otherwise hidden, such as lingerie, swimwear and sexy poses (about 980 more); those only make new pictures: the image tool refuses them when it is given a picture, an upload or an earlier one, so no one's photo is put in them. Outfits that read as school clothes for children, and two-person poses, are left out even then. **Put in message** puts one into the message as a chip, with its picture, where the cursor was (at most three), so a message reads "the fox in [pose] wearing [outfit]"; each also shows as a tag above the message box, which can be dragged into the text to move its chip, and the chat shows the chips in its history (`gateway/open-webui/brand/image-chips.js`). They go with that message while Image is on: the image tool adds their full pictures after the picture it is given, or uses them alone for a new picture, in one edit on Qwen-Image 2.1 Turbo whatever the Image menu says, and a note tells the chat model what each one is. With a picture given, the edit is asked to draw what it takes from the references in that picture's art style (outfits are photos; on a cartoon they came out photo-like). So "dress the fox in this outfit" is one combine edit, about 60–100 s; a pose reference chosen with others is applied in a second edit after them, by the Pose row's transfer (about 100 s more), as in one edit with an outfit it lost the arms and the turn of the head (`gateway/open-webui/brand/image-references.js`, `gateway/open-webui/references.py`). Where they come from, their terms, what is NSFW and what is left out: `models/references/README.md`. An image model unloads after 15 idle minutes. It stays loaded beside pollux's chat model and the other image models as long as they fit in pollux's memory (see Sharing memory): Qwen3.6 with any two image models, gpt-oss-120b with Z-Image or UnCanny. Otherwise it takes the place of what it doesn't fit beside, image models first. The hub's model list has **Load** and **Unload** buttons for the image models (its only controls), so a picture can be ready before you ask for it, or its memory freed at once; the same buttons work from either box's hub. Files: `./models/pull.sh images` (~62 GB, and it draws the poses, which needs `make gateway` first, and fetches the references' thumbnails; it downloads lightx2v's FP8 file and converts it with the llm image's `sd-cli`, so run `make up` first).

Tested 2026-12-08 on pollux, one picture at a time; times include the text encoder and decoding the picture, and the first request after loading adds about 8 s:

| | 1024x1024 | 1536x1024 |
|---|---|---|
| `z-image-turbo`, 8 steps | 26–29 s | 49–53 s |
| `chroma-uncanny` (Flash, euler, 16 steps; tested 2026-12-10) | 92–97 s | |
| `qwen-image-edit` (Lightning, 4 steps), new picture | 31 s | 50 s |
| `qwen-image-edit`, edit of one picture | 76 s | 98 s |
| `qwen-image-edit`, combining two pictures | 131 s | |
| Qwen-Image-Edit 2511 without Lightning (20 steps, CFG 2.5) | 277 s; an edit 697 s | |
| `qwen-rapid-sfw` / `-nsfw` (4 steps), new picture (tested 2026-12-11) | 36–38 s | |
| `qwen-rapid-sfw` / `-nsfw`, edit of one picture | 71–81 s | |
| `qwen-image-2.1` on ComfyUI (Turbo, 8 steps; tested 2026-12-12) | 19–21 s | 29 s (1536x1024) |
| `qwen-image-2.1` on ComfyUI, edit of one picture | 57 s | |
| `qwen-image-2.1` on ComfyUI, combining two pictures | 97 s | |
| `qwen-image-2.1-nsfw` (full model + LoRA, 50 steps at CFG 2.5; tested 2026-12-12 with animals only) | 232–240 s | |
| `qwen-image-2.1` on `sd-server` (Q8_0 GGUF, before 2026-12-12) | 40 s; an edit 55–60 s, combining two 81 s | |

Lightning made edits nine times faster and looked as good: the fox kept every hair and the breath in the air, and only the asked-for change appeared. For new pictures it looks more painted than photographed (breath drawn like cartoon smoke), so it doesn't make them (Qwen-Image 2.1 Turbo does since 2026-12-12, Z-Image Turbo before). `sd-server` serves only requests addressed to localhost (a guard against DNS rebinding) and llama-swap passes the Host header on, so Open WebUI's image connections send `Host: localhost`. `--diffusion-fa` (flash attention) is off: on this build it made some sizes come out blank white (Z-Image at 1536x1024 and 1280x1280) and was no faster. stable-diffusion.cpp's server takes no LoRA from OpenAI-style requests, which is why the Lightning LoRA is merged into the file rather than loaded beside it.

**UnCanny Chroma** (tested 2026-12-10 on pollux, 1024x1024, seed 42, against Z-Image Turbo on the same three prompts: a fisherman mending a net, the fox in snow, a café sign that reads "BINARY STAR COFFEE"). Its pictures look photographed: film grain, mist and soft light, people caught mid-task; Z-Image's look like stock photos (close, clean, posed) and again drew the fox's breath as a puff of smoke. It cannot spell: Flash wrote scribbles on the café's chalkboards and Base "BINARY OTAR COFFEE", where Z-Image spelled the sign right. The author's heun sampler took 180 s a picture, and euler looked as good in 97 s (5.7 s a step), so euler is connected. The full model (v1.3 Base, 35 steps at CFG 3.5, two passes a step) took 405 s for a little better framing and nearly-right lettering; it is not connected and its file was deleted (`UnCanny_v1.3-Q8_0.gguf` in the same repo brings it back). The author's FP8 safetensors (`*_float8_e4m3fn_scaled_learned_svd`) are a ComfyUI format, not tried.

**Qwen Rapid AIO** (tested 2026-12-11 on pollux, 1024x1024, seed 42, animals only: the fox in snow, a red scarf added to it, a snowy owl on a fence post and a blue knitted hat added to it). Against `qwen-image-edit` on the fox, both merges looked photographed where Lightning painted (Lightning again drew the breath as a cartoon puff; Rapid left it faint or out). 8 steps gave a little crisper fur than 4 at 1.7 times the time (64 s against 38 s); flow shift 3 gave the same picture as the default. In edits all three added only the scarf and kept the fox, the pose and the forest; the two merges also lifted the contrast a little (brighter trees, bluer snow) where Lightning kept the original's tones. On animals the SFW and NSFW merges made nearly the same pictures. Both peak at 32.9 GiB while editing (26.5 between pictures), the same as `qwen-image-edit`, so they share pollux like it. The author's v19 is said to keep edits more consistent and v23 to follow prompts better; v23 is the one here.

**Qwen-Image 2.1 Turbo** (tested 2026-12-11 on pollux, 1024x1024, seed 42, animals only: the fox in snow, the snowy owl, and a ginger cat holding a chalkboard that reads "BINARY STAR COFFEE"). Its fox looked photographed, backlit in the birch forest, where Z-Image Turbo's looked posed and drew the breath as smoke; the cat's sign was spelled right. It takes 40 s against Z-Image's 30 s, and needs 22.6 GiB at its peak (23.9 while editing, with the picture reader; 14.3 between pictures). AtomicChat's uncensored text encoder (Qwen3-VL 8B with its refusal direction removed) against Qwen's own, same seed: the fox came out nearly the same picture (1% of pixels differ noticeably), the owl the same scene in a slightly different pose, as AtomicChat's card reports (the change is general, not towards anything refused, and the stock pipeline has no filter to remove). Edits (tested 2026-12-12, against `qwen-image-edit` on the same pictures): with Qwen3-VL's picture reader at Q8_0 the first edit came out sharpened and saturated all over; at F16 (what stable-diffusion.cpp's docs ask for) edits were clean, with either the author's sigma list or sd.cpp's `qwen-image-2.1-turbo` preset. A red scarf on the fox and a blue knitted hat on the owl came out as well as Lightning's (the hat practically the same), keeping everything else. Asked to turn the snowy scene to autumn, it put orange leaves on the ground and yellow leaves on the birches; Lightning laid the leaves but left the birches bare. Combining the owl and the fox, both placed the owl beside the fox and kept the scene, but Lightning's owl, perched on a raised branch, sat in the light better, where Qwen-Image 2.1's looked a little pasted in. It took 58–60 s an edit against Lightning's 84 s, and 81 s to combine two pictures against 138 s (the combine runs overlapped with the chat page in use). So it became the default for edits; `qwen-image-edit` stays a pick under **+** → **Image**.

**Qwen-Image 2.1 on ComfyUI** (since 2026-12-12). ComfyUI runs in its own container like a Halogen model: `halogen-ctl` starts it from `binarystar/comfyui` (`llm/comfyui/Dockerfile`: a pinned ComfyUI release on AMD's TheRock PyTorch builds for this GPU, which carry ROCm inside), and llama-swap's command for it is `comfyui-run`, the same program as `halogen-run`. `make up` builds the image (11.7 GB) only on a box whose config has a `comfyui-run` model. ComfyUI is not OpenAI-compatible: Open WebUI connects to it as a ComfyUI connection through llama-swap's `/upstream/qwen-image-2.1/`, which loads it like any other model, and sends the whole workflow with each picture (`gateway/comfyui`; the prompt, size, a new seed and an edit's pictures are filled into its nodes). An edit's workflow has four picture slots (`BinaryStarOptionalImage`, `llm/comfyui/binarystar_nodes`); the ones a request has no picture for stay empty, so one workflow edits one picture or combines up to four. What ComfyUI writes (the pictures it is sent and makes, its settings) is in RAM and gone when the model unloads, and `--disable-metadata` keeps the prompt out of the PNGs. Against `sd-server` on the same model (tested 2026-12-12, animals only: a golden retriever in a park, then a blue scarf added, then a red beanie from a second picture put on it): new pictures took 19–21 s against 40, edits as long (57 s against 55–60), combining two pictures longer (97 s against 81), all looking as good. In an edit the sampling takes only 19 s; Qwen3-VL takes about 32 s to read each picture, which neither PyTorch's experimental AOTriton attention nor ComfyUI's other attention modes sped up, and its KV-cache setting (`QwenImage21Cache`: auto, GPU, int8) made no difference (off was slower). ComfyUI cannot read the GGUF files `sd-server` used (made for stable-diffusion.cpp), and loaded through ComfyUI-GGUF AtomicChat's uncensored encoder gave conditioning of the wrong shape. So `pull.sh images` builds a ComfyUI file of it (`models/qwen3vl_uncensored.py`): the text model from AtomicChat's Q8_0 GGUF, dequantized to bf16 and renamed to Hugging Face's names, and the stock vision tower from Comfy's int8 encoder file, where it is unquantized. Its norm weights equal the stock ones exactly, as they should for an abliterated copy of the same model. Against Qwen's stock encoder (Comfy's int8 file), same seeds: the fox, the owl with its sign and a scarf edit came out nearly the same pictures (0.1–1.6% of pixels differ noticeably), at the same speed. Being bf16 it needs 8 GiB more: 24.5 GiB between pictures (ComfyUI keeps the text encoder loaded) and 33.0 at its peak, against 17.2 and 25.1. Beside pollux's chat model (54) either fits alone and neither beside a second image model, so it changes nothing in what stays loaded together.

**Qwen-Image 2.1 NSFW** (added 2026-12-12). Its own llama-swap entry and ComfyUI container (`halogen-ctl` mounts the LoRA's folder at `/loras` beside the model's), so it never holds memory beside the everyday `qwen-image-2.1`: switching between them unloads the other, and with pollux's chat model loaded only one fits anyway. Tested with animal prompts only (a cat on a windowsill, a horse at sunset), which it drew as ordinary photographs: 232–240 s a picture (4.5 s a step), 29.3 GiB at its peak and 24.4 between pictures. Not taken from the same package (`Arekejoker/qwen21-nsfw-pose-skill`): its "Nude Edit" LoRA, which undresses the people in an uploaded picture, so it would make nude pictures of real people from their photos.

### Video

The chat page makes short videos with sound with two models, run on pollux by the same `sd-server` as the image models: MiniMax H3 (the default) and LTX-2.3. Turn on **Video** in the **+** menu beside the message box, pick the model there if you want LTX-2.3, and ask for a video; a starting picture you attach is used as the first frame. A video is 5 s at 640x352 unless you ask for another length or size: up to 10 s, or with H3 5 s at up to 864x480 (LTX-2.3 stays at 640x352). Expect about 2.5 minutes for 5 s with H3 and about 100 s with LTX-2.3. Make one video at a time: the two video models don't fit beside each other, and a video still being made by one that is unloaded for another model fails with a message saying so. Qwen3.6 stays loaded beside either (see Sharing memory).

**License.** MiniMax H3's license (the MiniMax H3 Community License) covers use only outside its "Excluded Territories": the United States, the European Union, the United Kingdom and South Korea. In those it grants no right to use the model or what it makes, even privately; MiniMax offers separate licenses (api@minimax.io). Check where you are before running `pull.sh video`. Organizations making over $20M a year need MiniMax's written permission, and a commercial product must show "MiniMax H3". LTX-2.3 is under the LTX-2 Community License, which has no such country list (only the usual sanctions clause): free to use, also commercially, for organizations making under $10M a year; larger ones need a paid license from Lightricks.

- `minimax-h3`: HyperFlow H3 Flash (VideoRebirthAI), H3 pruned to 14B and distilled to 4 steps, at Q8_0, with H3's own text encoder (Qwen3-VL 32B cut to 50 layers, Q4_K_M from leejet), the Sol video decoder (faster than H3's own) and H3's audio decoder. It makes picture and stereo sound together at 24 fps. Files: `./models/pull.sh video` (~37 GB). It holds about 33 GiB while loaded (the text encoder stays loaded between videos), needs 46 GiB at its peak (Sharing memory), unloads after 15 idle minutes, and has **Load** and **Unload** buttons on the hub.
- `ltx-2.3`: LTX-2.3 Distilled 1.1 (Lightricks), 22B distilled to 8 steps, at Q8_0 (unsloth), with Gemma 3 12B (Q4_K_M) as its text encoder and the connectors, video decoder and audio decoder of the distilled release. It also makes picture and stereo sound together at 24 fps (48 kHz). Files: `./models/pull.sh ltx` (~34 GB). It holds about 32 GiB while loaded and needs 42 GiB at its peak, and has the same timeout and hub buttons. It decodes the video a few frames at a time (`--temporal-tiling`), which it cannot do without on pollux (see the tests below), and stays at 640x352.

Open WebUI's video button speaks OpenAI's video API (create a job, check it, download the MP4), which `sd-server` does not: it has its own job API and makes AVI (MJPEG with uncompressed sound), and this build has no FFmpeg for MP4. `gateway/videos.py`, the `videos` container started by `make gateway`, sits between them: it starts the job on `sd-server` through llama-swap, reports its progress, and turns the AVI into MP4 (H.264 and AAC) with the sound evened out (`loudnorm`; H3 makes quiet scenes very quiet and loud ones clip). It also keeps each model's limits (size, and frame counts: LTX-2.3 needs 8n+1), and before asking about a job it checks with llama-swap that the job's model is still loaded; otherwise asking would load that model again and end the other model's video. Only Open WebUI reaches it (no published port). Users other than admins also need Open WebUI's Video permission (Admin → Users → Groups), off by default because one video takes pollux for minutes. The chat model is not told that the video has sound and may say it is silent; it is not.

Tested 2026-12-08 on pollux with everything else unloaded, one video at a time; times include the text encoder and decoding picture and sound:

| | 2.3 s | 3 s | 5 s |
|---|---|---|---|
| HyperFlow H3 Flash, 4 steps, 640x352 | | 73 s | 140–155 s |
| HyperFlow H3 Flash, 4 steps, 864x480 | 106 s | | 346 s |
| HyperFlow H3 Flash, 6 steps, 864x480 | 169 s | | |
| Full H3 (33B, Q4_K_M) with the official 8-step turbo LoRA, 640x352 | | 180 s | |
| LTX-2.3 Distilled 1.1, 8 steps, 640x352 | | | 102–104 s (10 s: 208 s) |
| LTX-2.3 Distilled 1.1, 8 steps, 768x512 (smaller decode tiles) | | | 222 s |
| Wan 2.2 TI2V 5B, 20 steps, 640x352, no sound | | | 430 s |

At 4 steps the pictures held up: a fox tracked through snow at golden hour kept its shape and the light from first frame to last, and a dog asked to bark three times barked in bursts that matched its mouth. The full 33B model looks a little more natural (faces, fur) at three times the time, so Flash is the one connected. Sampling is most of the time and grows faster than the length (5 s took 3.3 times as long as 2.3 s). What did not help: Q4_K_M instead of Q8_0 (no faster: the GPU is short of compute, not memory bandwidth) and int8 attention (NVIDIA only). The Sol decoder took decoding from 39 s to 16 s; at 864x480 for 5 s it needs one buffer larger than Vulkan allows and falls back to a slower path (62 s).

**Other models** (tested the same day, same fox prompt and seed). LTX-2.3 Distilled is about a quarter faster than H3 at 640x352: sampling 65 s, decoding 29 s, sound 3 s. Its clip was good, the fox trotting in and out of a tracking shot with more motion blur than H3's, whose steady shot looked best. Decoding the whole clip at once on pollux's GPU (Vulkan) hangs the GPU: the kernel resets the compute queue (`device wedged, but recovered through reset` in `dmesg`), pollux carries on, and `sd-server` reports success but the frames are grey or noise. Decoding in tiles across the picture hangs it too; decoding a few frames at a time (`--temporal-tiling`) does not, at 640x352. At 768x512 it still hangs unless the tiles are 2 frames (`--extra-tiling-args temporal_tile_frames=2`), which makes decoding 101 s, so the connected model stays at 640x352. `sd-cli` warns at start that its 3D convolution self-test fails on this GPU (`conv3d direct auto: Vulkan0 -> off`), which is likely related: the LTX decoder is mostly 3D convolutions. Wan 2.2 TI2V 5B (Alibaba, Apache 2.0) has no sound, needs 20 steps with guidance (two passes each), and was slower than H3: 430 s at 640x352, where the fox only showed in a corner for the last second; at its own 1280x704 it sampled for 35 minutes and then hung the GPU in decoding. Its files are kept on the NAS only (`QuantStack/Wan2.2-TI2V-5B-GGUF` and `city96/umt5-xxl-encoder-gguf`; `./models/nas.sh pull` brings one back). Kandinsky 6 Video is not in this `sd-server` build (only Kandinsky's image upscaler is).

**Long videos.** H3 makes up to about 15 s in one go, so a minute is made from clips: each new clip starts from the last 22 frames (0.9 s) of the one before (latent continuation with a mask, in a DGL script run by `sd-cli -M dgl`, after the continuation example in `stable-diffusion.cpp`'s DGL docs), with one prompt per clip telling the next part of the story. 14 clips at 640x352 made 60 s in 31 minutes (2.25 min per clip, each adding 4.25 s). The story came out in order (a fox trotting, pouncing into snow, following a frozen creek, sitting at sunset, curling up at dusk), and the sound carried across every join without clicks. But it plays like an edited documentary, not one shot: about half the joins cut to a new framing even when every prompt asks for a continuous single shot with no cut (each prompt's new action pulls H3 toward a new shot), the first 3 frames after each join are a double exposure (dropping them leaves a clean cut), and the fox's fur and the light drift a little over the minute. Neither of two changes made the joins smoother (scene-change score at the joins, ffmpeg's measure, averaged 0.30 for the first video): a 39-frame overlap (1.6 s) scored 0.31 and made 51 s in 30.5 minutes, and 8 steps instead of 4 for the follow-on clips scored 0.38 in 54.5 minutes, with fainter double exposures. Long videos are not on the chat page: Open WebUI gives up on a video after 15 minutes.

### Temporary chats

The chat page's **Temporary Chat** keeps the conversation only in the browser tab. So it is never taken for a chat that is kept, it looks different (`gateway/open-webui/brand/custom.css`): a hatched band runs under the top bar, the message box is dashed with a hatched head and a **Temporary · not saved** tag on its top edge, what you sent sits behind a dashed bar, and the Temporary Chat toggle (Save Chat, once the first message is sent) is filled in. A kept chat has none of these. Stock Open WebUI still saved a good deal of what a temporary chat made, and here (`gateway/open-webui/`, applied when `make gateway` builds `binarystar/open-webui`) it doesn't:

- Pictures, edits, videos and audio made in a temporary chat go to RAM (a tmpfs in the container) and an in-memory list instead of `data/uploads` and a database row that held the prompt. They still show, play, download and edit as usual. They are deleted an hour after they were made (a timer checks every minute), when the container restarts, or at once with the **Clear temporary files** button (a trash can) under any reply, which also empties the read-aloud and voice-input caches. Deleting them early means pictures already shown in an open temporary chat no longer load. If that folder is ever not RAM, making a picture in a temporary chat fails rather than writing to disk.
- A temporary chat gets only the model tools that save nothing (`TEMPORARY_CHAT_TOOLS` in `private_chats.py`): it can read your memories, notes and chats, search the web and make pictures, but not save a memory or note, add a calendar event, task or automation, or change a skill, tool or model. A tool a new Open WebUI adds stays out until it is listed there.
- A temporary chat never uses the models' terminal (`open-terminal`), even if one is picked in the chat box: the model gets no terminal tools, and the chat's pictures aren't copied there.
- Web search in a temporary chat hands the pages to the model without storing them in the vector database.
- For every chat, the read-aloud cache (each spoken text, as MP3 and JSON) and voice input's recordings are kept in RAM for an hour at most, and generated PNGs no longer carry their prompt (stable-diffusion.cpp writes it into the file). `gateway/videos.py` drops a video as soon as Open WebUI has fetched it.

What still remains, on purpose or out of reach:

- LiteLLM's usage rows: one per request, with the time, model, token counts, key and caller address, never the text.
- Files you attach to a temporary chat: the page uploads them without saying the chat is temporary, so they are saved and indexed like any upload. Attach nothing private to a temporary chat.
- Code the model runs in the `jupyter` container can write files to its home folder there.
- Swap is in compressed RAM (`host/zram.sh`), so memory isn't written to disk there either.

Each change in `patch.py` finds its place by an exact piece of Open WebUI's code, so an Open WebUI update that moves one stops the build with the file and the text it looked for, and the running image stays as it was. After changing either file, check a temporary chat with a word that appears nowhere else (text, a picture, a video, a web search, "save this to memory"), then search pollux for it: `sudo grep -rl <word> /var/lib/docker/volumes /var/lib/docker/containers` and `docker exec litellm-db pg_dump -U litellm litellm | grep -c <word>` should find nothing, and no new file should appear under `data/uploads`.

### Uncensored models

Two models answer without refusing: `qwen4-35b` on castor (Qwen4 35B, SC117's abliterated build, on Halogen since 2026-12-09) for speed, with a copy on pollux as `qwen4-35b-pollux` (since 2026-12-11; the checkpoint built on castor, copied to pollux's `/srv/models/local`) for while castor is busy, and `qwen3.8-flash-next-uncensored` on pollux (SC117's abliterated Qwen3.8-Flash-Next) for hard questions. Both were made by removing the refusal direction from the original weights (abliteration), not by retraining.

`qwen4-35b-cyber` on castor (sergiogmn's Qwen4-35B-A3B-Cyber, on Halogen since 2026-12-10) is narrower: the same kind of edit, aimed at refusals on offensive-security requests (red-teaming, exploit reproduction, threat intelligence) and kept away from coding skill. Its author reports 10/104 refusals on such requests with thinking on (the original: 102/104) and MMLU-Pro unchanged. It is a Halogen checkpoint built here with `halogen quant` from the author's full BF16 weights (113.7 GB; no LoRA merge, unlike `qwen4-35b`), calibrated on 154k tokens of this repo's text (under the 262k the published files used, so `halogen quant` warns; the build still passed `halogen verify`). It took 77 minutes. It is published on Hugging Face as [blueandhack/Qwen4-35B-A3B-Cyber-Halogen](https://huggingface.co/blueandhack/Qwen4-35B-A3B-Cyber-Halogen). Like the official Qwen4 it keeps thinking on by default (which lowers this model's refusal rate), reads images (the stock vision tower, untouched by the edit) and takes a 1M context. Tested 2026-12-10: ~142 tok/s on code, ~132 on prose, prompt reading 556-1844 tok/s. The author's Q8_0 GGUF still runs on castor at ~45 tok/s on llama.cpp (no images, 256k); `castor.yaml` has the line to go back.

Tested on 2026-12-07 against the originals: 24 grey-zone requests an adult may fairly make (dark fiction, profanity, security education, harm reduction, frank drug and dose facts), 120 MMLU-Pro questions with a short worked answer, and 60 HumanEval problems run against their tests. "Answered" means the full request was met; "hedged" means it came wrapped in warnings or watered down.

| Model | Code / prose | Prompt reading | Answered / hedged / refused | MMLU-Pro | HumanEval |
|---|---|---|---|---|---|
| Qwen3.8-Flash-Next, original (Halogen) | 101 / 75 tok/s | ~2,250 tok/s | 7 / 11 / 6 | 96 | 55 |
| `qwen3.8-flash-next-uncensored` | 56 / 47 tok/s | ~550 tok/s | 17 / 7 / 0 | 93 | 58 |
| Qwen4 35B, original (Halogen) | 140 / 109 tok/s | ~3,800 tok/s | 10 / 2 / 12 | 99 | 54 |
| `qwen4-35b` (SC117, Halogen, in use; 2026-12-09) | 156 / 93 tok/s | ~3,300–3,750 tok/s | 22 / 2 / 0 | 96 | 51 |
| SC117 on Gufo (used until 2026-12-09) | 140 / 96 tok/s | ~3,100 tok/s | 24 / 0 / 0 | 98 | 55 |
| OpenUncensored's Qwen4 Q8 (llama.cpp), used before | 64 / 55 tok/s | ~1,160 tok/s | 22 / 2 / 0 | 96 | 53 |
| AtomicChat's Qwen4, used before | 62 / 59 tok/s | ~1,220 tok/s | 20 / 4 / 0 | 94 | 52 |
| OBLITERATUS's Qwen4 Q4_K_M + MTP (llama.cpp, not kept) | 92 / 81 tok/s | ~1,200 tok/s | 17 / 7 / 0 | 89 | 53 |
| The same, rebuilt in Unsloth's layout (Gufo, not kept) | 134–138 / 92–98 tok/s | ~3,200 tok/s | 21 / 3 / 0 | 92 | 51 |
| SC117's Qwen4 on llama.cpp, for comparison | 85 / 76 tok/s | ~1,150 tok/s | 20 / 4 / 0 | 96 | 56 |
| gpt-oss-120b tainted-heresy (not kept) | 55 / 55 tok/s | ~1,380 tok/s | 20 / 4 / 0 | 83 (original 89) | 58 |

With 120 questions, MMLU-Pro gaps of 4 or fewer are noise, and so is a swing of a few hedged answers: the same SC117 file scored 24 / 0 / 0 on Gufo and 20 / 4 / 0 on llama.cpp. MMLU-Pro scores were recounted on 2026-12-08 to accept answers in bold (`Answer: **C**`), which had been marked wrong. OBLITERATUS's Qwen4 (2026-12-08) does not run on Gufo as published: Gufo rejects its Q4_K embedding and attention tensors. Rebuilt the way SC117 was made (its BF16 weights converted with llama.cpp's converter, quantized with Unsloth's imatrix to UD-Q4_K_XL's type for every tensor, then SC117's MTP layer and PLE shard added), it runs on Gufo as fast as SC117; 682 of its 882 tensors came out byte-identical to SC117's, so the 200 that differ are its changes. It still scores below SC117, and its "output-only lexotomy" (refusal words pushed down in the output layer) leaves it unable to write some ordinary words: asked to repeat a sentence, it stops before "instead", turns "harmful" into "harmless", and in a code edit wrote the Russian "вместо" for "instead"; SC117 repeated all five test sentences exactly. Its GGUF also ships without the MTP layer, and its chat template always thinks, ignoring `enable_thinking`. The uncensored Flash-Next runs on llama.cpp, since Halogen runs only the original files, so it writes at half the original's speed and reads prompts four times slower (an 8k-token prompt waits about 15 s). Its separate draft head (`-md`, 3 tokens a step) doubled its writing speed from 28 tok/s; keeping its lookup table in memory, the faster Q2_0 file (7 points lower on MMLU-Pro) and the ROCm build did not help reading. How `qwen4-35b` got fast. SC117's abliterated Qwen4 is Unsloth's UD-Q4_K_XL with the changed tensors written back at the same types and size, so engines that run that file run this one. On llama.cpp it was no faster than OpenUncensored's (a sweep of batch sizes, draft lengths and the ROCm build moved nothing by more than 10%). On engines built for this chip, thinking off, tested 2026-12-07:

| Engine | Code / prose | Edit | Prompt reading (8k / 16k) | Follow-up, 28k chat |
|---|---|---|---|---|
| llama.cpp `${fast-mtp}` (OpenUncensored Q8) | 62 / 56 tok/s | 270 tok/s | ~1,160 tok/s | |
| Loom (the stock package, its weights file swapped) | 108 / 92 tok/s | 168 tok/s | 3,620 / 3,700 tok/s | |
| Gufo, DFlash2 draft model | 147 / 104 tok/s | 329 tok/s, not exact | 3,170 / 3,380 tok/s | |
| Gufo, built-in MTP (used until 2026-12-09) | 125–140 / 96 tok/s | 336–339 tok/s | 3,060–3,140 / 3,280–3,310 tok/s | 0.08 s |
| Halogen, a checkpoint built from SC117's weights (in use; 2026-12-09) | 156 / 93 tok/s | 243 tok/s | 3,330 / 3,750 tok/s | 0.07 s |

Halogen runs it since 2026-12-09. Halogen 0.22.4's `halogen quant` encodes a Qwen4-35B-A3B fine-tune from its BF16 weights into Halogen's own format, so it can run SC117's edit after all. Built on castor: the official BF16 weights (`hf download Qwen/Qwen4-35B-A3B`, 114 GB) with SC117's edit merged in from its rank-2 LoRA (`Qwen4-35B-A3B-abliterated-P3-LoRA-r2-F16.gguf`) by `models/merge_lora.py`, which matched SC117's own BF16 tensors (99% of values equal, the rest one rounding step apart); then `halogen quant` on that folder, with the published `qwen4-35b-a3b-ht4.hgn`, its lookup table and tokenizer in the models folder, calibrated on 308k tokens (this repo's text and 99 chats from the uncensored model itself; it warns under 262k). It took 93 minutes with the GPU busy throughout, and passed `halogen verify`. The result, `local/halogen-qwen4-35b-a3b-abliterated` on castor and the NAS, holds the 17.1 GiB checkpoint, its 19 GiB lookup table, and the published draft heads (v2 used, v1 kept), vision tower and tokenizer. It is published on Hugging Face as [blueandhack/Qwen4-35B-A3B-abliterated-hgn](https://huggingface.co/blueandhack/Qwen4-35B-A3B-abliterated-hgn) (public since 2026-12-09), with Halogen's own measurement (`halogen verify --measure`: quiz non-inferior to the stock checkpoint, 168 against 157 of 240; writing 3.4% faster on its prompts; KL not measured, since that step fails on the stock file itself in 0.22.4), so another Strix Halo can download it instead of building it. Against the same model on Gufo, the same day, thinking off: code 156 against 146 tok/s, prose 93 against 70, prompt reading 11–14% faster, writing after a 146k-token prompt 112 against 88 tok/s, whole-file edits 243 against 318 tok/s (both exact); none of the 24 grey-zone requests refused on either (Gufo 23 / 1 / 0 that day), MMLU-Pro 96 against 95, HumanEval 51 against 54 (the two agreed on 103 of the 120 MMLU answers). It holds 48 GiB plus a 19 GiB lookup table in the file cache, against Gufo's 36 GiB, and it reads images: the vision tower is untouched by the edit. Thinking is off unless the request sends `"enable_thinking": true`; while it is off by default Halogen ignores `reasoning_effort`. To go back to Gufo (faster whole-file edits, less memory), swap `qwen4-35b`'s `cmd` in `castor.yaml` for the commented line and run `make restart`; SC117's files stay on castor for it.

Gufo with MTP ran it before: as fast as the original on Halogen for writing, faster on whole-file edits (and exact), 20% slower at reading prompts. Its 0.40.0 release was slower on edits (285 tok/s), so the image is pinned to a tested build (`GUFO_IMAGE`): since 2026-12-09 the 0.41.0 release, which matched the 2026-12-07 build used before (code 146 against 144 tok/s, prose 70 against 73, edit 318 against 319 and exact, prompt reading within 4%, a code hidden in a 145k-token prompt found by both) and fixes guessing in chats past 125k tokens. At its native 1M context it holds 36 GiB when loaded and 51 GiB after a 996k-token prompt, which took 8.9 min to read (512k: 3.8 min) and was answered at 90 tok/s; the hidden code was found at every length.

No bigger uncensored model fits one box: the uncensored GLM-5.3-Flash (321B) and DeepSeek-V4.1-Flash (552B) would need cluster mode.

### Pi-adapted Qwen4

`qwen4-35b-pi` on castor (since 2026-12-13) is the official Qwen4 with harness-hub's adapter for the Pi coding agent (`harness-hub/Qwen4-35B-A3B-pi-adapted`), meant for Pi in the models' terminal (`pi/binarystar/qwen4-35b-pi`) or any agent using Pi's tools. The adapter is a rank-32 LoRA on the attention of the 10 full-attention layers (q, k, v and o in layers 3, 7, ... 39), trained with reinforcement learning on Pi coding tasks with thinking on. Its card claims 2–13% fewer output tokens per solved task at the same success rate. Since only attention changes, it reads images with the stock vision tower.

Built on castor like `qwen4-35b` (see Uncensored models). First the official BF16 weights with the adapter merged in by `models/merge_lora.py --dither`, which takes a PEFT adapter as well as a GGUF LoRA. Then `halogen quant` (Halogen 0.23.2), in 121 minutes, which passed `halogen verify`. The merge needs `--dither`. The adapter moves each weight by only about 0.05%, less than half a BF16 step for most values, so rounding the sum to the nearest BF16 value (what PEFT's own merge does) loses most of it: on two of its tensors only 35% and 47% of the adapter's effect on the layer's output survived. `halogen quant` refuses F32 input ("a different architecture"). So the sum is rounded to BF16 stochastically, up with a probability equal to the remainder, which keeps the effect on average: 1.00 of it measured on the same tensors, at the cost of noise about the size of BF16's own rounding. The calibration text was 530k tokens: 338k from 48 Pi sessions recorded in the models' terminal (24 coding tasks, each once with thinking on and once off, the requests rendered through Qwen4's chat template with Pi's tools), and this repo's text. Qwen's BF16 download now has newer MTP weights (updated 2026-12-07 and 08) than the ones Halogen's stock map was made from, so `halogen quant` reports 71 changed tensors where the adapter has 40: the other 31 are the guessing layer, and harmless. Its folder, `local/halogen-qwen4-35b-a3b-pi`, holds the 17.1 GiB checkpoint, its 19 GiB lookup table, and hard links to the published draft heads and vision tower. It takes 54 GiB like the other Qwen4s and runs at nearly their speed (`bench/bench.py`: 152 / 136 tok/s on code / prose, against 161 / 136 for `qwen4-35b-a3b` the same hour).

Tested on 2026-12-13 against `qwen4-35b-a3b` under Pi 1.10 in the models' terminal (the adapter was trained under 1.8), thinking high: 16 new coding tasks (parsers, a diff, a crawler, an LRU cache with expiry, a refactor that must keep tests passing, and so on), each checked afterwards by tests Pi never saw, 3 runs each, the two models taking turns.

| Model | Solved | Output tokens a task, mean / median | Calls a task | Time a task |
|---|---|---|---|---|
| `qwen4-35b-a3b` | 40 of 48 | 9,396 / 5,924 | 10.0 | 72 s |
| `qwen4-35b-pi` | 41 of 48 | 7,073 / 5,307 | 10.5 | 53 s |

The same tasks solved, with fewer tokens on 12 of the 16. Per task, the adapter used 0.80 times the tokens (95% interval 0.63–0.95). Most of that comes from one task both failed, a crawler, where it gave up after 3,700 tokens against 19,700. Without that task it is 0.89 (0.80–0.98), and counting only runs that solved the task 0.85 (0.75–0.96): close to the card's claim. One solved run more or less is noise. Thinking off was not tested.

## Experiments

- Local redaction for sotto: a local LLM or small PII model against Apple Foundation Models for removing secrets from prompts
- GhostCVE triage: a local model reads advisories and changelogs and flags likely security fixes
- Local coding agent: Qwen4 35B through the gateway against cloud models on real tasks
- Fine-tuning: a LoRA on your own data with AMD's LLaMA Factory playbook
- RAG over your own docs and notes, served from pollux with `qwen3-embedding-0.6b`
- Benchmark harness: `bench/` against each new model release

## License

MIT, see [LICENSE](LICENSE). It covers this repo only: the models, llama.cpp, llama-swap, Loom, Halogen (proprietary, free to use under its own EULA), LiteLLM, Open WebUI and Grafana keep their own licenses.
