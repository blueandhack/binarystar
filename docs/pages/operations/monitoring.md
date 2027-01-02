---
title: "Monitor local LLMs with Grafana and Prometheus"
description: "Start the monitoring stack, collect GPU and container metrics on both machines and configure Grafana alerts for the lab."
---

# Phase 4 · Monitoring

```sh
make monitor                      # on pollux: Prometheus :9090, Grafana :3001
```

Run [`make memory`](status.md#what-each-model-and-service-costs-in-memory) once on each box for per-container and per-model readings. The [upkeep timers](../reference/commands.md#install-host-services) are installed separately. `make monitor` alone does not schedule updates, scans or backups.

Prometheus polls both hubs every 2 seconds for live token counts. Its other jobs run every 15 seconds. The `cluster` target on castor’s port 8081 only answers during [cluster mode](../start/cluster.md).

Prometheus scrapes llama-swap's `/metrics` on both boxes (system readings, and GPU readings while a model is loaded) and node_exporter (CPU, memory, drive, network, and GPU temperature and power from hwmon). `make bench MODEL=<id>` results land in `ops/textfile/bench.prom` as `bstar_bench_tokens_per_second`. Grafana (`http://pollux:3001`, user `admin`, password `GRAFANA_ADMIN_PASSWORD`) opens with the **Overview**. The buttons at the top lead to a page per subject and keep the time range you chose:

- **Overview:** what needs attention (a box down, a hot GPU, a nearly full drive, a stopped container, a slow cable, a failed download, late updates or backups), then castor on the left and pollux on the right: up, down or no models (the box is up and its model server is stopped), what is loaded, and the GPU's memory, temperature and power. Below: which models were in memory, tokens and electricity per day, the [monthly cost](../guides/hub.md) and the space used.
- **Models:** a table of every model used in the time range, with how long it was loaded, tokens written and read, its real writing and reading speed, its latest `make bench` result, prompts answered from cache, guesses kept and peak memory. Then per box: models in memory, GPU memory by model against the 114 GiB limit, and writing and reading speed while it worked. A model's colour says what it is for (everyday, pictures, video and so on), the same in every graph.
- **Hardware and power:** what the electricity costs a month (from the hub, which has the prices), energy per day, power, temperatures, GPU and CPU use, time lost waiting for memory or the drive, and where each box's memory goes.
- **Services:** whether each box, its hub and its model server answer, and every container's state, memory, CPU, restarts, age and version.
- **Storage:** space used and free on each drive and the NAS, every model and where it is stored, the largest models, downloads that are running, waiting or failed, and drive reads (up) and writes (down).
- **Network:** traffic on each port (router cable, link, Wi-Fi, named by what they are, since the link and the router cable can be in either Ethernet port), link speeds, how full each port is, Wi-Fi signal, and cable drops and errors. A router cable that shows 100 Mb/s, or drops nobody caused, needs replacing. Below them, [what goes outside](#what-goes-outside).
- **Updates and security:** updates waiting, reboots, vulnerabilities, models that differ from Hugging Face, versions, what the nightly update installed, and the size of the backups.
- **Banana Pi:** a [BPI-R3 router board on trial](banana-pi.md): uptime, hangs and crashes, temperature, memory and its ports. It stays out of the other pages, because Prometheus renames its `node_*` metrics to `board_*`. Put its address in `BPI_R3_IP` in `.env` on pollux, and give it a fixed address in the router, or a new address looks like a board that is down. Without a board the page is empty.

A model removed from the configuration leaves the Models table two days later. The graphs over time still show it in the ranges when it ran.

## What goes outside

```sh
make egress                       # on each box, once: the bstar-egress service, then the numbers so far
./host/egress.py                  # what each app has sent, and what was refused
sudo ./host/egress.py uninstall   # nothing blocked or counted
```

`host/egress.py` counts what each app sends to the internet and which company owns the address. It counts data sent, not received, and never looks inside: the traffic is encrypted, so it can say who sent how much to whom, not what.

- **Blocked** (`LOCAL` in the script): the model engines, LiteLLM, its database, speech, the document reader, video, the approval judge, Prometheus and the exporters reach the home network and the other box, but nothing outside.
- **Totals only** (`QUIET`): search, page reading, code, the terminal, the chat page and the VPN. Their destinations would be a list of the sites you visit, so they are not kept.
- **Counted by company** (`KNOWN`, and the box's own programs): the Assistant, Grafana's email, ClamAV, the hub, the fetcher, Tailscale, Docker and the system.

Companies come from [iptoasn.com](https://iptoasn.com)'s table, fetched whole once a month, so no address is looked up outside. A name lookup that Docker makes for a container isn't counted. The Overview's **Needs attention** shows the same warnings as the [emails](#email-alerts), so they are seen without a mail server too. The blocks follow a container's address when it restarts, within a second; while the service is stopped, the last rules stay.

## Exporters

`ops/bstar-exporter.py` runs on both boxes with node_exporter (part of `make up`) and supplies the readings Prometheus has no other source for:

- which models llama-swap has loaded, and their token counters
- GPU use and memory, read from the driver. llama-swap reports these only while a model is loaded.
- model sizes on the drive and the NAS
- what each network port is (router cable, link, Wi-Fi), worked out from the routing table the way `uplink.sh` decides it, and which one the box's internet traffic leaves by. node_exporter supplies the speeds and traffic, and with `--collector.wifi` Wi-Fi's link speed and signal.
- download progress. `pull.sh` records each download's expected size in `$MODELS_DIR/.downloads/`; to add one by hand, run `./models/pull.sh note <org/repo> <pattern>`.

It runs as two containers. `bstar-exporter` writes everything but the NAS to `ops/textfile/bstar.prom` and never touches the NAS. `bstar-nas-exporter` sizes the models on the NAS and compares them file by file with this box's copies, in `bstar_nas.prom`. They are apart because the NAS is an NFS mount: when it stops answering, a process reading it waits in the kernel and can't be stopped or restarted until it answers again.

Once, one container did both, and a restart during a NAS stall failed and left castor's model, GPU and download readings off for an hour. Now a stall can hold up only the NAS numbers (`bstar_nas_walk_seconds` says how old they are). If `bstar-nas-exporter` ever stays stopped after the NAS comes back, `docker start bstar-nas-exporter`.

## Dashboard and image

To change a page, edit `ops/grafana/dashboard.py`, run it, and copy the JSON files it writes (one per page) to pollux. A new model whose name matches none of the patterns in `KINDS` gets a colour of its own until you add it there. The attention rules are in `ISSUES`; they only show on the page, and the [emails](#email-alerts) have their own. Grafana reloads it within a minute. For every host metric, also import dashboard 1860 (Node Exporter Full).

Grafana runs from a small image of its own (`ops/grafana/Dockerfile`): the official one with the Binary Star logo, favicon and login background copied over Grafana's, a dark theme, and the Overview as the home page. Charts with one line per box draw castor in blue and pollux in amber, the logo's colours. `make monitor` rebuilds the image, so a new Grafana version or a change in `ops/grafana/brand/` takes effect the next time you run it.

## Changing passwords

Grafana reads `GRAFANA_ADMIN_PASSWORD` only on its first start, when it creates its database; after that, changing it in `.env` does nothing. To change the password, put the new one in `.env` on pollux, then run this in `~/binarystar`:

```sh
sed -n 's/^GRAFANA_ADMIN_PASSWORD=//p' .env | tr -d '\n' | docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin
```

`POSTGRES_PASSWORD` is the same: Postgres keeps the password it started with. Change it with `docker exec litellm-db psql -U litellm -c "ALTER USER litellm PASSWORD '$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)'"`, then `make gateway` so LiteLLM connects with it.

## Email alerts

Grafana emails when security updates have waited two days (unattended-upgrades should have installed them), when a box has needed a reboot for a week, when an image has a critical vulnerability with a fix, when automatic updates stop after a failed check, and when the check, the scan or the nightly update stops running.

It also emails when a home-only app tries to reach the internet, when an unknown container sends data outside, when an app sends over 500 MB in a day and four times its usual (after its first week), and when the counting stops (`outside.yaml`, from [what goes outside](#what-goes-outside)).

To keep the inbox quiet, everything open goes into one email, at most one a day. The outside-traffic alerts have their own, at most one every 6 hours. A problem that stays repeats weekly, and nothing is sent when one clears. The rules are in `ops/grafana/provisioning/alerting/updates.yaml`. To turn email on, put the mail server and the address in `.env` on pollux, then run `make monitor`:

```sh
# Gmail
SMTP_HOST=smtp.gmail.com:587
SMTP_USER=<the Gmail address that sends>
SMTP_PASSWORD=<an app password: Google Account > Security > 2-Step Verification > App passwords>
ALERT_EMAIL=<who gets the alerts>
```

```sh
# or Cloudflare Email Sending, with a domain on Cloudflare
SMTP_HOST=smtp.mx.cloudflare.net:465
SMTP_USER=api_token                       # this word, as it is
SMTP_PASSWORD=<an API token with only Email Sending: Edit>
SMTP_FROM=<any name>@<the domain added under Email Sending>
ALERT_EMAIL=<who gets the alerts; on the free plan, a verified destination address>
```

To check the mail settings, open **Alerting > Contact points** in Grafana and press **Test** on **Binary Star email**.

See [updates and vulnerabilities](updates.md) and [backups](backups.md).
