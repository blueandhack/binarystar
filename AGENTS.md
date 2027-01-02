# Notes for coding agents

Binary Star is a two-box home lab (castor and pollux) that serves local LLMs. The [docs](docs/pages/index.md)
cover the lab. These notes cover what an agent most needs: this repo is **public**, so nothing that
belongs to one home goes into it, and the boxes are changed by copying files, not by git.

## Keep home-specific values out of the repo

Each value below lives on the boxes, or is asked for when a script runs. Code reads it from there;
docs and examples use a placeholder. Never write the real value into a tracked file, a commit
message or a code default.

| Value | Where it lives | In the repo, write |
|---|---|---|
| Passwords and keys (LiteLLM master key, Postgres, Grafana, Open WebUI secret) | `.env` on each box (gitignored) | the `change-me` placeholders in `.env.example` |
| The hub's password (hub and Models page) | its PBKDF2 hash, `HUB_PASSWORD_HASH` in `.env` on each box, written by `make password` | the empty line in `.env.example`; never a hash of a real password |
| Alert email address, mail server login (`ALERT_EMAIL`, `SMTP_*`) | `.env` on pollux | the empty lines in `.env.example`, `<who gets the alerts>` |
| The assistant's Google access (OAuth client, and each account's refresh token: Gmail reading and drafts, Google Calendar) | `/etc/credstore.encrypted/bstar-gmail-client` and `bstar-gmail-u-<account>` on pollux, encrypted with its TPM (`make gmail-client`, then each account's Connect in the chat page's Settings); containers get only hour-long access tokens in `/run/binarystar/gmail/<account>` | nothing; never in `.env`, a file in the repo, a command line or a log |
| Plaid's keys and each account's bank tokens | `/etc/credstore.encrypted/bstar-plaid-client` and `bstar-plaid-u-<account>` on pollux, encrypted with its TPM (`make plaid-client`, then Connect a bank in the chat page's Settings); balances and transactions only in `/run/binarystar/plaid/<account>` (RAM) | nothing; never in `.env`, a file in the repo, a command line or a log; no real transactions in tests or examples |
| The backups' key pair | public: `ops/backup-key.asc` on pollux (gitignored); private: only with the owner, off the boxes (`ops/backup.sh key`) | nothing |
| The assistant's key (`ASSISTANT_KEY`) | `.env` on pollux | the `change-me` line in `.env.example` |
| The assistant's web push key (VAPID), and each account's devices, watcher, reminders | the `assistant` volume on pollux (`/data`, and `/data/users/<account>`), made by the assistant on first use | nothing |
| What the Assistant remembers about each account's person | Open WebUI's database on pollux (Settings → Personalization → Memory); the hub gets only how many | nothing; no real facts about a person in examples |
| NordVPN key and country, the tunnels' control key (`NORDVPN_PRIVATE_KEY`, `NORDVPN_COUNTRY`, `VPN_CONTROL_KEY`) | `.env` on pollux | the empty lines in `.env.example`, `<access token>` |
| The private exit: the owner's WireGuard server's address, its keys and pollux's tunnel address (`PRIVATE_EXIT_*`) | `.env` on pollux, written by `make private-exit < pollux.conf`; the `.conf` stays outside the repo | the empty lines in `.env.example`; never the server's address |
| The private exit's sites (which sites the owner signs in to or buys from) | `gateway/state/private-exit/sites` on pollux, written by the hub | nothing; examples use `example.com` |
| What electricity costs (`POWER_PRICES`, `POWER_PEAK`, `POWER_SUMMER`) | `.env` on each box | the empty line in `.env.example`; never the home's plan or utility |
| Hugging Face token | `~/.cache/huggingface/token` on each box | nothing; read the file |
| GitHub token for the hub's Approve button | `/etc/credstore.encrypted/bstar-github-token` on each box, encrypted with that box's TPM (`make github-token`) | nothing; never in `.env`, a file in the repo, a command line or a log |
| NAS address | NFS line in each box's `/etc/fstab`, and `NAS_HOST` in `.env` | `<NAS address>`; scripts read `/etc/fstab` (`findmnt --fstab -t nfs,nfs4`) |
| The Banana Pi router board's address (`BPI_R3_IP`) | `.env` on pollux | the empty line in `.env.example` |
| The Banana Pi's image: the SSH key that may sign in, the board's hardware addresses | `build/board/` where `board/make-image.sh` ran (gitignored) | nothing |
| Other home-network addresses (a Mac, the router) | nowhere; found at run time | `<this Mac's address>`, or an obvious example like `192.168.1.50` |
| Tailscale | the tailnet | the box names `castor` and `pollux` (MagicDNS), never `100.x` or `fd7a:` addresses or the tailnet's `*.ts.net` name |
| Wi-Fi name and password, login password, SSH key, timezone | asked by `host/usb-wizard.sh` on the Mac | nothing; never write them to a file in the repo |
| People | none | no real names, emails or usernames in files or examples |

These are project names, not personal data, and stay as they are: `castor`, `pollux`, the link
network `10.77.0.0/30` (`CASTOR_LINK_IP`, `POLLUX_LINK_IP`, `<box>-link` in `/etc/hosts`), and the
hardware (MINISFORUM MS-S1 MAX, a Synology NAS).

When you run commands on a box, real addresses show up in their output. Use them to do the work,
but put placeholders in what you commit.

Before each commit, check the staged changes:

```sh
git diff --cached | grep -nE '^\+' | grep -nE '192\.168\.[0-9]+\.[0-9]+|\b100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.[0-9]+\.[0-9]+|fd7a:115c|\.ts\.net|\b(sk|hf|ghp|tskey|github_pat)[-_][A-Za-z0-9]{12,}|BEGIN [A-Z ]*PRIVATE KEY|@[a-z0-9-]+\.(com|net|org)'
```

An address in a placeholder such as `192.168.1.50` is fine; anything else this finds needs a look.

## Changing a home-specific setting

| To change | Edit on each box | Then run |
|---|---|---|
| NAS address | `/etc/fstab` NFS line, and `NAS_HOST` in `.env` | `sudo systemctl daemon-reload && sudo systemctl restart mnt-nas-models.automount`, `make hub`, `sudo ./host/firewall.sh install` |
| LiteLLM master key, Open WebUI secret | `.env` | `make gateway` |
| The hub's password (hub and Models page) | nothing: `make password` asks for it and writes the hash to `.env` | `make password` (it restarts the hub, which signs every browser out) |
| The GitHub token for Approve: a new one, or none | nothing: `make github-token` asks for it (or reads it from stdin), checks it with GitHub and keeps it encrypted | `make github-token` on each box; `make github-token ARGS=--remove` deletes it. Revoke the old one on GitHub (Settings, Developer settings, Fine-grained tokens) |
| Grafana admin password (pollux) | `GRAFANA_ADMIN_PASSWORD` in `.env`. Grafana reads it only on its first start, so `make monitor` alone changes nothing | `sed -n 's/^GRAFANA_ADMIN_PASSWORD=//p' .env \| tr -d '\n' \| docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin` |
| Postgres password (pollux) | `POSTGRES_PASSWORD` in `.env`. Postgres reads it only on its first start | `docker exec litellm-db psql -U litellm -c "ALTER USER litellm PASSWORD '$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)'"`, then `make gateway` |
| Alert email: address, mail server, app password (pollux) | `ALERT_EMAIL`, `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` in `.env` | `make monitor`, then Test on Grafana's contact point |
| The assistant's Gmail: another address, or none (pollux) | nothing | that person's chat page Settings → Preferences → Gmail: Disconnect, then Connect (Google's sign-in); `make gmail-logout` disconnects every account |
| The assistant's Google OAuth client (pollux) | nothing: `make gmail-client` asks and keeps it encrypted | `make gmail-client` (it prints the redirect URI to give Google) |
| Plaid: sandbox or production, or a new secret (pollux) | nothing: `make plaid-client` asks and keeps it encrypted | `make plaid-client`; `make plaid-logout` removes every bank (on the Trial plan, removed ones still count toward the 10) |
| The assistant's key (pollux) | `ASSISTANT_KEY` in `.env` | `make gateway` |
| The assistant's watcher: on or off, quiet hours, limits, rules (pollux) | nothing: it keeps them per account in the `assistant` volume | that person asks their Assistant in a chat (`watcher_settings`, `watcher_rules`, `watcher_pause`) |
| The private exit: another WireGuard server, or none (pollux) | nothing: `make private-exit` reads the server's `.conf` for pollux from stdin | `ssh pollux 'cd ~/binarystar && make private-exit' < pollux.conf` from the Mac; `make private-exit ARGS=--remove` on pollux removes it. It runs `make gateway hub` |
| NordVPN for the chat page's tools: key, country, or removing it (pollux) | `NORDVPN_PRIVATE_KEY`, `NORDVPN_COUNTRY` in `.env` (empty key: no VPN). To turn it off and on, use the hub's VPN row or the chat page's badge (admins) instead | `make gateway`, then `docker logs vpn-search 2>&1 \| grep -i 'public ip'` (and `vpn-read`, `vpn-code`) |
| Electricity prices, peak hours, summer months | `POWER_PRICES`, `POWER_PEAK`, `POWER_SUMMER` in `.env` | `make hub` |
| A port the home network may reach | `LAN_TCP` in `host/firewall.sh` (in the repo; it is not personal) | `sudo ./host/firewall.sh install` |
| DeepSeek cluster mode's engine | `CLUSTER_ENGINE` in `.env`, the same on both boxes | nothing: it counts at the next Turn on (switch cluster mode off first) |
| Link addresses | `CASTOR_LINK_IP` / `POLLUX_LINK_IP` in `.env`, and `/etc/hosts` | `make up` |

## Deploying to the boxes

- The repo is public on GitHub (`blueandhack/binarystar`); `~/binarystar` on castor and pollux is
  a plain copy, not a git checkout. Deploy by copying committed files over ssh (`ssh castor`,
  `ssh pollux`), never uncommitted work that isn't yours.
- Before overwriting a file on a box, check that it still matches the version you started from
  (compare checksums), so an edit made on the box isn't lost.
- Then restart what reads it: `make hub`, `make fetcher` (both boxes), `make gateway` and
  `make monitor` (pollux), `make restart` for a llama-swap config, `make up` after an `llm/`
  image change. LiteLLM reads `gateway/litellm.yaml` only when it starts; `make gateway` restarts
  it when that file has changed and leaves it running when it hasn't.
- `host/updates.py`, `host/autoupdate.py`, `host/memory.py` and `host/cleanup.py` run from `~/binarystar` by systemd timers, and
  `host/vpn.py` by a path unit and a timer on pollux, `host/gmail.py` and `host/plaid.py` by timers and path units on pollux, `host/cluster.py` by a path unit, a timer and a boot unit (the hub's Cluster row), and the package `host/upgrades/` by a path unit and timers (the hub's Upgrades list), so a copied file takes effect at its next run; rerun
  `sudo ./host/<script>.py install` (`sudo python3 host/upgrades install`) only when its `UNITS` change. The hub's Deploy button (`host/upgrades`) deploys
  merged Renovate changes the same way, and refuses a file that isn't a committed version. When a Renovate pull request changes a pin in `.env.example`, set the same value in each
  box's `.env` before rebuilding, or Grafana's Updates and security page will list it among the `.env` pins that differ.
- `host/uplink.sh` and `host/firewall.sh` run as services from a copy in `/usr/local/sbin`.
  `sudo ./host/firewall.sh install` reloads the firewall at once. Reinstalling `uplink.sh` briefly
  resets the routing between the boxes, so do it only for a change to its logic.
- `host/egress.py` runs as the service `bstar-egress` from `~/binarystar`: after copying a change, `sudo ./host/egress.py install`.
  A new container goes in one of its lists (`LOCAL` blocks it from the internet, `QUIET` keeps only totals, `KNOWN`), or an
  email says an unknown app sends data outside.
- After a firewall change, check that ssh still works over the home network (`ssh castor` uses
  `castor.local`) and that the pages still open over Tailscale. For a risky change, first schedule
  an undo: `sudo systemd-run --on-active=180 nft delete table inet bstar_fw`.

## The Assistant's code

`gateway/assistant/` is a package; [Changing it](docs/pages/guides/assistant.md#changing-it) says where a new tool goes
(its module, `tools.py`, `approvals.py`, `webui-models.py`, `tool-names.js`). Run `make test` (on a Mac:
`cd gateway && python3 -m unittest test_assistant`) before deploying it: it fails when those disagree. To try code
in the running container, import the package with `ASSISTANT_DATA` set to a scratch folder, not by patching
`home()` in one module: each module has its own copy of the names it imports.

## Tests

`make test` runs the offline tests: the Assistant's (on pollux), the hub's, the Models page's, `host/upgrades/`'s, `host/vpn.py`'s, `host/cluster.py`'s and `host/plaid.py`'s. On a Mac, run
the lines of the Makefile's `test` target from `~/binarystar`. They also run on the boxes, beside the real
llama-swap, hubs and Docker. So a test must never reach anything real: fake the network (refuse every URL you don't
fake) and the commands (docker, systemctl, make), and use scratch folders. A new feature's tests go in the
same files. The hub's guide ([Changing it](docs/pages/guides/hub.md#changing-it)) says where a new button goes.

## Model capabilities

Each model's `capabilities` in `llm/config/castor.yaml` and `pollux.yaml` (`context`, `in`, `tools`)
must match what its engine really does. llama-swap learns these from the engine only once a model
has loaded, so the hub and the chat page (`gateway/webui-models.py`: the summarising point, the
image button) rely on the config, and a value set there overrides the engine's even while loaded.

- When a model's `cmd`, checkpoint, engine, `-c`, or its `HALOGEN_CTX` or variant in
  `llm/halogen/ctl.py` changes, or a model is added, update its capabilities in the same commit.
- Take the values from the engine, not from the description: with the box idle, load the model
  (`curl localhost:8080/upstream/<id>/v1/models`), read its entry in `localhost:8080/v1/models`
  (`context_length`, `capabilities.function_calling`, `architecture.input_modalities`), then
  unload it (`curl -X POST localhost:8080/api/models/unload/<id>`).
- Each model also declares its memory, `capacities.mem` in GiB, which decides what stays loaded
  together (see [Sharing memory](docs/pages/architecture/memory.md)). Re-measure it in the same commit as any of the changes
  above: load the model alone on an idle box (on pollux, beside only the always-on models), make it
  work, and take the rise in `mem_info_gtt_used` (`/sys/class/drm/card*/device/`) plus, on Halogen,
  the size of its weight files (not the `*-ngram.hgn` table). `free` undercounts Halogen, whose
  locked weights look like file cache. Image and video models (`sd-server`) load their weights at
  the first job and need more while working: take the peak during the largest picture or video the
  chat page asks for. A model without `capacities` counts as 0 and loads beside anything, so only
  pollux's always-on models go without one.
- Models not for chat (embedding, reranker) report tool calling from their chat template; they keep
  `disableAuto: true`.
- A copied config reloads llama-swap at once (`--watch-config`), and the reload unloads every
  model, so deploy one while the box is idle.

## Documentation

Keep the README short. Update the relevant guide under `docs/pages/` when behavior changes.
Keep dated measurements and decision history in `docs/pages/knowledge/`. Link pages with relative
Markdown paths and list new pages in `docs/zensical.toml`. See [Preview the docs](README.md#preview-the-docs)
for the strict build. The generated site stays out of git.

## Commits

Conventional Commits: `type(scope): subject`, for example `fix(hub): ...` or `feat(host): ...`.
