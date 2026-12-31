---
title: "Review and deploy updates for the local AI stack"
description: "Check Docker image versions, vulnerability fixes and Renovate changes. Follow the hub workflow to review and deploy upgrades on both nodes."
---

# Updates and vulnerabilities

These checks report available updates without installing them.

- **Renovate** (`renovate.json`, run by `.github/workflows/renovate.yml` on GitHub every day) reads every version this repo pins: the images in the compose files and Dockerfiles, and llama-swap, Loom, kyuz0's toolbox build, Halogen, Gufo, stable-diffusion.cpp, Grafana and Trivy in `.env.example` and the Dockerfiles. Its **Versions and updates** issue lists them all with what's newer, and update pull requests arrive on Monday mornings: a new build of the same tag (a digest) in one weekly pull request, the gateway's images each on their own, and a new Postgres major never. Halogen, Gufo and stable-diffusion.cpp wait until you tick their box in that issue, because each is pinned to a benchmarked build or a checksum. The DeepSeek engine's Dockerfile (`cluster/strix/Dockerfile`) isn't watched at all: its ROCm base and `STRIX_COMMIT` move together, by hand, after the HumanEval check in [DeepSeek V4.1 Flash](../knowledge/deepseek.md). Merging changes only the repo: copy it to the boxes and bring the box's `.env` in line, as `AGENTS.md` says.
- **`host/updates.py check`**, hourly on each box, records Ubuntu updates waiting (security and other), whether a reboot is needed, firmware updates, each running container's image against the newest build of its tag (a registry lookup every 6 hours, without pulling), versions in the box's `.env` that differ from `.env.example`, the versions of the main pieces, and the version of the service in each container. That one is asked of the service itself (`PROBES` in `updates.py`: Open WebUI's `package.json`, `postgres --version`, the Python package's version and so on), because an image's version label often names its base instead (Ubuntu's, Fedora's) or a branch (`main`), and the images built here carry their base's labels. Gluetun's label is right and is used; a container not listed gives its label only if its image comes from a registry, and the parts written in this repo (the hub, the Models page, the exporters, Videos, Resolver) have none.
- **`host/updates.py scan`**, every Sunday night, has Trivy read every running image and count the vulnerabilities that a newer package already fixes, by severity. It runs at low priority, so a model answering at the same time keeps its speed. The full list for each image lands in `/var/lib/bstar-updates/trivy/`.
- **`host/updates.py models`**, every morning on each box, checks every model folder against its Hugging Face repo, file by file: the same size and SHA-256 as upstream, or not. A file that differs counts as **newer upstream** when the repo changed it after this copy was written (uploaders such as unsloth re-upload fixed quants under the same name), as **differs** when it didn't (the copy isn't what was downloaded), and a file the repo no longer has as **gone upstream**. A file the repo never had (the repo hasn't changed since the copy was written, so it came from another repo) is noted as foreign, and a folder whose model files all came from elsewhere shows as **from another repo**. Only weights, configs and tokenizers count: a README, licence or picture edited upstream is listed in the details but is not an update. It also follows each model's `base_model` links to the original model (for a GGUF, the model it was quantized from) and records when that last changed. Hashes are cached by size and modification time, so only new files are read: the first run reads every model once (about 1 GB/s, at idle disk priority), later runs take seconds. It downloads nothing: to take a newer version, download the model again from the fetcher page. Folders under `local/` (built on the boxes) are checked against the repo each was published to, listed in `models/published.json`, and skipped if unpublished; repos that no longer exist or need access show as such.

```sh
make updates                      # on each box, once: the timers, a first check, a first scan in the background
./host/updates.py status          # what the last check, scan and model check found, file by file
sudo ./host/updates.py models     # check the models now
systemctl list-timers 'bstar-*'   # when they run next
```

They write to `ops/textfile/` (`bstar_updates.prom`, `bstar_vulns.prom`, `bstar_models.prom`). Each box's card in the hub gets an **Updates** line (with "model update" when a model has newer files upstream), the hub's Upkeep table a **Models upstream** row, and Grafana an **Updates and security** page: updates waiting, reboot, firmware, vulnerabilities by image, images with a newer build, every model against Hugging Face, versions on each box and `.env` pins that differ from the repo.

## Image fixes

Where an upstream image ships with fixable vulnerabilities, the boxes run a copy built on top of it with the fixes, named `binarystar/<name>`: Halogen (`llm/halogen/engine/Dockerfile`), Open WebUI, Kokoro, Playwright, Postgres, Jupyter, Open Terminal and videos (inline in `gateway/compose.yaml`), Gluetun (`gateway/compose.vpn.yaml`), Docling (`gateway/docling/Dockerfile`), Grafana (`ops/grafana/Dockerfile`) and Prometheus (`ops/compose.yaml`).

System packages: every installed package its distribution has an update for, found with a dry run of `apt-get upgrade` and installed with `--only-upgrade`, so the list never goes stale; a package from another repository (PostgreSQL's own, NodeSource's Node.js) keeps the version its image was built with.

Alpine images take `apk upgrade`. Python packages get a floor at the fixed version and the next major as a ceiling, with `pip check` stopping the build on a conflict, and torch comes from PyTorch's CPU-only index. Parts nothing here runs are removed with what they carry: Postgres's gosu, Playwright's npm, the Java jars in Docling's Ray, the Docker CLI plugins in halogen-ctl and Open Terminal (no Docker socket there), Prometheus's `promtool`, and every data-source plugin Grafana bundles except Prometheus's.

What a rebuild can't fix waits for upstream: the Go libraries inside llama-swap, Gluetun and node-exporter, the Node.js packages inside Jupyter's and Open Terminal's apps, and LiteLLM's Python packages (its image is used as it is, and new builds come often). The scan leaves out what `host/trivy-ignore.yaml` lists, each with the reason the flagged code isn't there: for now, the setuptools that pip names in its own SBOM, of which pip carries only `pkg_resources`.

Each pins its base by version or digest, so Renovate still proposes every upstream release, and the hourly check, which skips images built on the box, doesn't. When a new base already has a fix, drop that line. Before deploying a change to one of them, start the patched image next to the running one and compare the two (the way `bench/vision.py` does for Halogen): a build that passes `pip check` can still fail at start, as removing Ray from Docling did.

## Upgrades

The hub's **Upgrades** section lists every upgrade waiting for either box, one row each: what it is, the version it goes from and to, how big a step that is, a verdict (**safe**, **check** or **breaking**), and what it restarts. Hover over a row for every reason, the lines of the release notes it quotes, and what else a deploy would bring.

`host/upgrades` makes the list on each box every 6 hours, after each run, and within 5 minutes of a Renovate change merged on GitHub (a git request every 5 minutes sees `main` move; timers and a path unit, which `make upgrades` installs once per box before printing the list). There are three kinds:

- **A newer build of an image's tag** (from the hourly check, as above), or a container still on an older image than the box has. **Upgrade** pulls it and restarts what uses it. Images pinned by digest, the model server and containers compose didn't start are left to their own way.
- **A version update from Renovate** (its Dependency Dashboard issue on GitHub): waiting for approval, for its Monday schedule, or open as a pull request. A pull request already merged leaves the list at once, though the dashboard lists it until Renovate's next run. When one name is pinned at several versions (Python is `3.15-alpine` in the compose files and `3.12-slim` for ComfyUI), the row shows the place the update moves. On a box with a GitHub token (below), **Approve** (or **Get now**, for one waiting for Monday) is a button: the box ticks it on the dashboard and runs Renovate's workflow, so the pull request opens within minutes, and the row says **Approved** until it does. Without a token, the same words link to the dashboard to tick it yourself; Renovate then opens the pull request at its next daily run. **Review** opens the pull request to merge. Nothing on the boxes changes yet.
- **A Renovate change merged on GitHub that a box doesn't have.** **Deploy** writes the files as they are on GitHub's main, sets the same pin in `.env` when the change moved one in `.env.example`, and runs the `make` targets those files need: `make up` for `llm/` (every model on that box unloads), `make gateway`, `make monitor`, `make node`, `make hub` or `make fetcher`. It first checks that each file on the box is a committed version. A file edited on the box (copied before it was committed) stops the deploy and the row says **by hand**, unless the file already has the change, or a later one to the same lines.

The verdict is the worst of three readings. **The size of the step**: a major version, or a minor one before 1.0, may change behaviour. **The release notes** from the old version to the new one: the project's GitHub releases, else its `CHANGELOG.md`, else the commits between the two builds.

Lines saying breaking, removed, renamed, deprecated, migrate, no longer or incompatible are quoted, with the items under a "Breaking changes" heading. Such a line makes the row **check** only when it is about something the lab uses: it names an option, variable or key in the lab's lines (`--ctx-size`, `HALOGEN_CTX`, `apiKeys`), the helper model says so, or the helper couldn't read the notes.

Listed breaking changes stay **check** for a quick look even when the helper sees nothing for the lab. **The helper model**: `qwen3.5-4b`, always loaded on pollux, reads the notes beside the lines of this repo that use the dependency (the options our model configs pass, the compose and Dockerfile lines) and says in a sentence whether anything affects the lab.

It is a 4B model, so treat its sentence as a hint, never as an all-clear. A model engine (Halogen, Gufo, the llama.cpp toolbox, stable-diffusion.cpp) is always **check**: benchmark it, and re-measure each model's memory and capabilities (see "Model capabilities" in `AGENTS.md`).

So are floating tags (`latest`, `main-stable`) and any update without release notes. A new Python version under a Dockerfile looks up each package the Dockerfile pins with `==` in the index it installs from: one without a build for that Python makes the row **breaking** (ComfyUI's PyTorch build has none for 3.15).

The notes and the helper's answers are cached per version pair. Without a token, GitHub allows 60 lookups an hour for the home's address, and a scan uses about a dozen.

The buttons work as the VPN switch does: the hub writes the request to `gateway/state/upgrade`, and the box does the work as root, so the hub never gets Docker or the repo. The box acts on its own list, never on what the request says. It waits for the same quiet moment as the nightly updates below: no request on either box, no download, no backup, scan or cleanup, and no container the lab didn't start (a test run by hand with `docker run`).

It checks every 30 s for up to 30 minutes, and the row says `waiting…` meanwhile. Afterwards, everything that worked before must work again within 10 minutes: Docker, the hub, llama-swap, the firewall, and every container with a restart policy (healthy, if it has a health check). On pollux it also takes [the Assistant's check](../guides/assistant.md#upgrades-of-open-webui-and-open-terminal): each of its checks that passed before must pass again, so an Open WebUI or Open Terminal upgrade that leaves every container healthy but breaks the Assistant is rolled back too.

If not, it **rolls back**: the old image under its tag, or the old files and `.env` lines (kept in `/var/lib/bstar-upgrades/backup/`), and the same `make` targets. The row then says why. Each box keeps a read-only copy of the repo's history from the public GitHub repo (`/var/lib/bstar-upgrades/repo.git`) to tell committed versions from local edits; `~/binarystar` stays a plain copy.

`python3 host/upgrades` (from `~/binarystar`) prints the list with every reason; `journalctl -u bstar-upgrades` shows each run. Its offline tests (`host/test_upgrades.py`, run by `make test`) cover the verdicts, Renovate's dashboard, the merged changes a box lacks (on a scratch git repository) and the Deploy and Upgrade runs with their rollback. Docker, systemctl and make are fakes there.

## The GitHub token for Approve

A fine-grained token for this repository alone, with two permissions: Issues (to tick the dashboard) and Actions (to run Renovate's workflow), read and write, and a one-year expiry. It can't read or change code, merge anything or reach other repositories. On GitHub: Settings, Developer settings, Fine-grained tokens, Generate new token.

Then on each box, `make github-token` asks for it without showing it, checks it with GitHub, and keeps it with `systemd-creds` in `/etc/credstore.encrypted/bstar-github-token`: readable by root alone, and encrypted with the box's TPM and its host key, so a copy of the file (a backup, a disk taken out) is useless on any other machine.

It never goes into `.env`, the repo, a command line or a log, and the hub never sees it: the hub only writes the request, as for the other buttons, and systemd hands the token to `host/upgrades`' own services (`ImportCredential`) while they run. With it, the box's GitHub lookups also get 5,000 an hour instead of 60.

When it expires, or to replace it, run `make github-token` again; `make github-token ARGS=--remove` deletes it, and revoking it on GitHub stops it at once.

## Docker and Tailscale

Ubuntu's unattended-upgrades installs Ubuntu's own updates every morning, but nothing from Docker's or Tailscale's repositories. `host/autoupdate.py` installs those, every night from 05:00 (a systemd timer; `make autoupdate` installs it once per box and shows what it would install now).

Upgrading Docker restarts every container and upgrading Tailscale drops the tailnet for a few seconds, so it waits until both boxes are quiet: no request running on either box's llama-swap, no download or NAS copy on either Models page, no cluster run, no backup, vulnerability scan or image cleanup running, and no container on the box that the lab didn't start. A test run by hand with `docker run` (a new engine, say) can hold most of the memory, and restarting the model server or Docker under it can wedge the GPU; the updates wait until it is gone, and the hub's note names it.

If they stay busy it tries every 5 minutes for 75 minutes, then waits for the next night. castor goes first, and pollux takes a version only once castor has run it for a day, so a bad release reaches one box. Afterwards everything that worked before must work again within 10 minutes: Docker, Tailscale, the hub, llama-swap, the firewall, and every container that was running with a restart policy.

If something doesn't, automatic updates stop on that box (on castor, pollux waits too) and Grafana emails; `sudo ./host/autoupdate.py release` starts them again. Config files changed on the box are kept, and a plan that would remove a package is refused.

## Old images

Every pull and rebuild leaves the image it replaced on the box, and here each is gigabytes. `host/cleanup.py` runs every Sunday morning (a systemd timer; `make cleanup` installs it once per box and lists what it would remove now). It removes an image only when no container uses it, running or stopped, and nothing in the box's configuration names it: a service in any compose file (every profile, the VPN file too), a base image its builds start FROM, a `*_IMAGE` pin in `.env` or `.env.example`, or the Trivy image.

So the images needed only now and then stay: Halogen's engine and Gufo, started only while one of their models is loaded; Gluetun while the VPN is off; Trivy. An image pulled or tagged in the last day stays too, so a test survives the night. It also drops build cache unused for 30 days, then the least recently used until about 20 GB is left on castor and 60 GB on pollux (`BUILD_CACHE_MAX`), because frequent rebuilds keep old layers looking recent. It never touches volumes: the cluster's tensor cache and the scan's database look unused whenever nothing runs them.

If a compose file can't be read, it removes nothing. `./host/cleanup.py` shows the plan with the reason each image stays; `sudo ./host/cleanup.py run --now` cleans up at once, without the day's grace.

See [email alerts](monitoring.md#email-alerts).
