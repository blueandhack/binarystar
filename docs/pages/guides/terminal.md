---
title: "Run code and Pi in the Open WebUI terminal"
description: "Enable Open Terminal for shell commands, Python, browser tasks and Pi. Learn where files persist and how the container connects to the network."
---

# The models’ terminal

The `open-terminal` container (Open Terminal, pinned in `gateway/compose.yaml`) is a Linux workspace where a model runs shell commands and Python, writes files, and shows them in the chat as a card with a download button: CSV, Excel, Word, PDF, PowerPoint, pictures.

The image has openpyxl, python-docx, python-pptx, weasyprint and matplotlib, and the model can install more (it has passwordless sudo inside). This is how to ask for a real file ("make this a CSV I can download"), and what the `jupyter` container can't do: Jupyter's files never reach the chat page.

## Enable the terminal

`make gateway` registers it in Open WebUI as the machine **Terminal (pollux)** at `http://open-terminal:8010`, with `OPEN_TERMINAL_API_KEY` from `.env` (`openssl rand -hex 32`; the address and key are set again on every run). Only admins can pick it: the cloud button in the chat box, then **Terminal (pollux)**, per chat; to let other users pick it, add them or a group under Admin → Settings → Integrations → Machines → its Access.

Turn on **Settings → Preferences → Machine File Display → Inline** to see shown files as cards in the reply, and not only in the side panel. Attachments still go to Open WebUI to be read, as without a machine (the connection's Chat Uploads is Default). The model needs native function calling (the default here).

It runs with no published port, no host folders and no Docker socket, capped at 16 GB, 8 CPUs and 2048 processes.

On a phone or tablet, a row of keys under the terminal, the Browser tab and the Desktop tab adds Esc, Tab, Ctrl and the arrows, which a touch keyboard lacks, and on the Browser and Desktop tabs a Type key that opens the keyboard; the Desktop's row also shows it at its own size and pans it: see [On a phone](chat.md#on-a-phone).

## Tools and databases

Since 2026-12-15 the image also has the tools for development work: gdb, lldb, valgrind, strace, ltrace and lsof; clang beside gcc; ripgrep (`rg`), `fd`, `jq`, `yq`, shellcheck and HTTPie (`http`); and the `psql`, `mariadb` and `redis-cli` clients. Only the home folder is kept (the `open-terminal` volume), so a package the model installs with `sudo apt` is gone at the next rebuild. Add one for good to the `open-terminal` build in `gateway/compose.yaml`.

Languages go into the home folder instead, through [mise](https://mise.jdx.dev) (pinned in the image, watched by Renovate): `mise use -g go@latest`, `rust`, `java@21`, another Node or Python. They stay in `~/.local/share/mise` across rebuilds, and its shims lead the PATH.

Postgres, MariaDB and Redis are in the image, and `db start` (`stop`, `status`, or one name: `db start postgres`) starts them, as nothing else would: the container has no init system. Their data stays in `~/db`. Each listens on 127.0.0.1 without a password (Postgres 5432, user and database `user`; MariaDB 3306, user `user`; Redis 6379), and `psql` and `mariadb` connect with no options. With the VPN on, `jupyter` shares that address, so it can reach them too. When Debian moves to a new Postgres major, `db` refuses the old data and says so: dump it before the rebuild, or move `~/db/postgres` aside.

The models learn all this from a skill, `gateway/terminal-tools.md`, which `make terminal-tools` (also run by `make gateway`) writes to `~/.agents/skills/workspace-tools/SKILL.md`, where Open Terminal and Pi both find it. Update it with the image.

## Browser and desktop

Its browser is on: the model opens pages in a Chromium inside the container, reads them, clicks and types, and takes screenshots, and you watch it in the side panel's Browser tab. The image runs Chromium without its own sandbox (`OPEN_TERMINAL_BROWSER_NO_SANDBOX=true`): an unprivileged container can't make the namespaces it needs, so the container is the browser's only wall.

It goes out the same way as the terminal, and its profile (cookies, sign-ins) stays in the `open-terminal` volume, so sign in to nothing there that a model shouldn't use. In a chat on Auto, submitting a form, signing in, buying, accepting terms or cookies, and typing a password or card number wait for your **Allow** ([tool approvals](chat.md#tool-approvals)). For a sign-in, type the password yourself in the Browser tab. Its virtual desktop is on too: an XFCE desktop (1280×800) that starts when first used, for programs that only have windows.

You watch it in the side panel's Desktop tab, and the model sees it by screenshots and clicks and types at positions on them, so it needs a model that reads images (the Qwen4 ones).

The desktop draws in software inside a VNC server, and every repaint reaches the tab as a picture, so `make desktop-terminal` (also run by `make gateway`, since 2026-12-15) makes it lighter to send: xfwm4's compositor is off (no shadows or whole-window repaints), windows move and resize as an outline, and the backdrop is a flat colour (the hub's ink) instead of a picture. The settings are XFCE's own, in the `open-terminal` volume: set at once if the desktop is running, otherwise at its next start. The tab is also smoother at the desktop's own size (full screen, or **Fill** or **1:1** on a phone) than shrunk into the side panel.

## Pi

One coding agent is on: Pi (pi.dev, pinned in the image, `OPEN_TERMINAL_AGENTS=pi`). In a chat with the terminal picked, the model list then also has `pi/binarystar/qwen4-35b-a3b`, `pi/binarystar/qwen4-35b-a3b-pollux`, `pi/binarystar/qwen4-35b-pi`, `pi/binarystar/qwen4-35b-pi-uncensored` and their copies on pollux, `pi/binarystar/qwen4-35b-pi-pollux` and `pi/binarystar/qwen4-35b-pi-uncensored-pollux` (Qwen4 tuned for Pi, the uncensored ones also without refusals; see [Pi-adapted Qwen4](../knowledge/pi.md)), `pi/binarystar/qwen4-35b-code` on castor and `pi/binarystar/qwen4-35b-code-pollux` on pollux (Everyday, faster at code and edits; see [Block drafter](../knowledge/block-drafter.md)), `pi/binarystar/qwen4-35b-thinkingcap` on castor (Qwen4 tuned to think less, on trial; see [ThinkingCap](../knowledge/thinkingcap.md)), and `pi/binarystar/qwen4-35b-cyber` on castor for authorized security work (see [Uncensored models](../knowledge/uncensored.md); not tuned for Pi): Pi runs in the terminal (one session per chat, in its RPC mode) and does the work with its own tools (read, bash, edit, write) and Qwen4, and the chat shows its steps; thinking is off or high (on).

Its models are `gateway/pi-models.json`, which `make pi-terminal` (also run by `make gateway`) writes to `~/.pi/agent/models.json` in the terminal; it reaches LiteLLM at `http://10.77.10.1:4000/v1` with a key of its own, made by that step, that reaches only those models and stays in the terminal's volume (`~/.pi/agent/litellm.key`).

To give Pi another model, add it to that file and run `make pi-terminal` again. **Pi runs commands immediately inside the container.** Open WebUI’s [tool approvals](chat.md#tool-approvals) do not apply to Pi.

## Networking and storage

With the VPN on it goes out through `vpn-code`, the same network as `jupyter` (port 8010, because 8000 there leads to its tunnel's control server), so it can't reach the home network, the boxes or the other containers, except LiteLLM's port for Pi (`gateway/vpn-net.sh`).

With the VPN off, like `jupyter`, it can reach the internet and the boxes' ports. Files it makes stay in the `open-terminal` volume, which the nightly backup doesn't copy, until deleted from the file browser or with `docker volume rm gateway_open-terminal` (with it stopped).

A temporary chat never uses it (see [Temporary chats](temporary-chats.md)). Its image is large (about 9 GB, with the tools and databases) and the weekly Trivy scan (`host/updates.py`) counts its vulnerabilities with the rest.
