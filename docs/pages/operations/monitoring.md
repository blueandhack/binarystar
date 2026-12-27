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

Prometheus scrapes llama-swap's `/metrics` on both boxes (system readings, and GPU readings while a model is loaded) and node_exporter (CPU, memory, drive, network, and GPU temperature and power from hwmon). `make bench MODEL=<id>` results land in `ops/textfile/bench.prom` as `bstar_bench_tokens_per_second`. Grafana (`http://pollux:3001`, user `admin`, password `GRAFANA_ADMIN_PASSWORD`) opens with the **Binary Star** dashboard:

- **One section per box:** up, down or no models (the box is up and its model server is stopped), what is loaded, GPU memory against the 114 GiB limit, temperature, power, writing speed, GPU memory by model, and a timeline of the ten models loaded longest.
- **Models:** a table of every model used in the time range, with how long it was loaded, tokens written and read, its real writing and reading speed, peak memory and its latest `make bench` result; tokens per day; and requests running and waiting.
- **Power and hardware:** what the electricity costs a month (from the [hub](../guides/hub.md), which has the prices), energy per day, GPU power and use, temperatures, memory and CPU.
- **Containers:** state, RAM, CPU, restarts and version of each, and the eight largest over time.
- **Storage:** space used and free on each drive and the NAS, every model and where it is stored, the largest models, drive reads (up) and writes (down), and downloads that are running, waiting or failed.
- **Network:** traffic on each port (router cable, link, Wi-Fi, named by what they are, since the link and the router cable can be in either Ethernet port), how full each port is against its link speed, each port's link speed, Wi-Fi signal, and cable drops and errors. A router cable that shows 100 Mb/s, or drops nobody caused, needs replacing.
- **Updates and security:** updates waiting, reboots, vulnerabilities, the last backup, models that differ from Hugging Face, and versions.

A model removed from the configuration leaves the Models table two days later. The graphs over time still show it in the ranges when it ran.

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

To change the dashboard, edit `ops/grafana/dashboard.py`, run it, and copy the JSON it writes to pollux. Grafana reloads it within a minute. For every host metric, also import dashboard 1860 (Node Exporter Full).

Grafana runs from a small image of its own (`ops/grafana/Dockerfile`): the official one with the Binary Star logo, favicon and login background copied over Grafana's, a dark theme, and this dashboard as the home page. Charts with one line per box draw castor in blue and pollux in amber, the logo's colours. `make monitor` rebuilds the image, so a new Grafana version or a change in `ops/grafana/brand/` takes effect the next time you run it.

## Changing passwords

Grafana reads `GRAFANA_ADMIN_PASSWORD` only on its first start, when it creates its database; after that, changing it in `.env` does nothing. To change the password, put the new one in `.env` on pollux, then run this in `~/binarystar`:

```sh
sed -n 's/^GRAFANA_ADMIN_PASSWORD=//p' .env | tr -d '\n' | docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin
```

`POSTGRES_PASSWORD` is the same: Postgres keeps the password it started with. Change it with `docker exec litellm-db psql -U litellm -c "ALTER USER litellm PASSWORD '$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)'"`, then `make gateway` so LiteLLM connects with it.

## Email alerts

Grafana emails when security updates have waited two days (unattended-upgrades should have installed them), when a box has needed a reboot for a week, when an image has a critical vulnerability with a fix, when automatic updates stop after a failed check, and when the check, the scan or the nightly update stops running.

Each alert repeats weekly until it clears. The rules are in `ops/grafana/provisioning/alerting/updates.yaml`. To turn email on, put the mail server and the address in `.env` on pollux, then run `make monitor`:

```sh
SMTP_HOST=smtp.gmail.com:587
SMTP_USER=<the Gmail address that sends>
SMTP_PASSWORD=<an app password: Google Account > Security > 2-Step Verification > App passwords>
ALERT_EMAIL=<who gets the alerts>
```

To check the mail settings, open **Alerting > Contact points** in Grafana and press **Test** on **Binary Star email**.

See [updates and vulnerabilities](updates.md) and [backups](backups.md).
