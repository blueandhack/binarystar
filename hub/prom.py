"""What Prometheus (on pollux) knows that the hub can't see itself: speeds, requests, power, containers,
versions, backups, and the last hour for the sparklines.
"""
import math
import os
import time
import urllib.parse

from .base import BOX, PEER_IP, PEER_URL, PORTS, SNAP, get_json


def prom_base():
    """Prometheus runs on pollux. pollux's hub asks it on localhost, castor's over the link."""
    if os.environ.get("PROM"):
        return os.environ["PROM"].rstrip("/")
    if 9090 in PORTS.get(BOX, []):
        return "http://127.0.0.1:9090"
    if PEER_URL:
        return f"http://{PEER_IP}:9090"
    return ""


PROM = prom_base()


def num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 4) if math.isfinite(f) else None


def pq(q):
    return get_json(f"{PROM}/api/v1/query?" + urllib.parse.urlencode({"query": q}), 4)["data"]["result"]


def box_of(metric):
    return metric.get("instance", "").split(":")[0]


# Instant readings, one value per box: (key, PromQL).
PER_BOX = [
    ("gen_tps", "sum by (instance) (rate(bstar_llm_tokens_predicted_total[1m]))"),
    ("prompt_tps", "sum by (instance) (rate(bstar_llm_prompt_tokens_total[1m]))"),
    ("inflight", "sum by (instance) (bstar_llm_requests_processing)"),
    ("queued", "sum by (instance) (bstar_llm_requests_deferred)"),
    ("tok24h", "sum by (instance) (increase(bstar_llm_tokens_predicted_total[24h]))"),
    ("gpu_busy", "bstar_gpu_busy_percent"),
    ("gpu_temp", "max by (instance) (llamaswap_gpu_temperature_celsius)"),
    ("gpu_watts", "max by (instance) (node_hwmon_power_average_watt)"),
    ("gpu_used", "bstar_gpu_memory_used_bytes"),
    ("gpu_limit", "bstar_gpu_memory_limit_bytes"),
    ("boot", "node_boot_time_seconds"),
    ("exporter_age", "time() - bstar_exporter_last_run_seconds"),
    ("mem_age", "time() - bstar_memory_last_run_seconds"),
]

# Power is from node_exporter, not llama-swap, which says nothing while its model server is stopped.
# The last hour, one point a minute, for the sparklines.
SERIES = [
    ("gen", "sum by (instance) (rate(bstar_llm_tokens_predicted_total[2m]))"),
    ("watts", "max by (instance) (node_hwmon_power_average_watt)"),
    ("gpu", "bstar_gpu_memory_used_bytes"),
    # traffic on the port this box's internet traffic leaves by, in and out, bits per second
    ("net", 'sum by (instance) ((rate(node_network_receive_bytes_total[2m]) + rate(node_network_transmit_bytes_total[2m]))'
            ' * on(instance, device) bstar_net_port{internet="1"}) * 8'),
]

# Network ports, per box and device: (key, PromQL), bits per second. The role (router cable, link,
# Wi-Fi) comes from bstar-exporter; speeds, traffic and Wi-Fi signal from node_exporter.
NICS = '{device=~"enp.*|wlp.*"}'
NET = [
    ("rx", f"rate(node_network_receive_bytes_total{NICS}[1m]) * 8"),
    ("tx", f"rate(node_network_transmit_bytes_total{NICS}[1m]) * 8"),
    ("speed", f"node_network_speed_bytes{NICS} * 8 > 0"),
    ("wrx", "node_wifi_station_receive_bits_per_second"),
    ("wtx", "node_wifi_station_transmit_bits_per_second"),
    ("dbm", "node_wifi_station_signal_dbm"),
]
SPAN, STEP = 3600, 60


def metrics():
    """What Prometheus knows that the hub can't see itself: speeds, requests, power, versions, backups."""
    out = {"ok": True, "t": int(time.time()), "box": {}, "targets": [], "bench": {}, "backup": {}}
    box = lambda m: out["box"].setdefault(box_of(m), {})
    for key, q in PER_BOX:
        for r in pq(q):
            box(r["metric"])[key] = num(r["value"][1])
    for key, q in (("speed", "bstar_llm_predicted_tokens_seconds"), ("kv", "bstar_llm_kv_cache_usage_ratio"),
                   ("busy", "bstar_llm_requests_processing")):
        for r in pq(q):
            box(r["metric"]).setdefault(key, {})[r["metric"].get("model", "")] = num(r["value"][1])
    # host/memory.py: GPU memory per model (and other GPU users), RAM per container.
    for key, q, label in (("gmem", "bstar_model_gpu_memory_bytes", "model"),
                          ("gother", "bstar_gpu_memory_other_bytes", "process"),
                          ("cmem", "bstar_container_memory_bytes", "container")):
        for r in pq(q):
            box(r["metric"]).setdefault(key, {})[r["metric"].get(label, "")] = num(r["value"][1])
    # Every container (host/memory.py, every 15 s), with host/updates.py's image checks (hourly) and
    # vulnerability scan (weekly) beside it.
    for r in pq("bstar_container_info"):
        m = r["metric"]
        box(m).setdefault("ct", {})[m.get("container", "")] = {k: m.get(k, "") for k in ("image", "state", "health", "project", "policy")}
    for key, q in (("started", "bstar_container_started_seconds"), ("finished", "bstar_container_finished_seconds"),
                   ("exit", "bstar_container_exit_code"), ("restarts", "bstar_container_restarts"),
                   ("restarts_1h", "delta(bstar_container_restarts[1h])"),
                   ("cpu", "rate(bstar_container_cpu_seconds_total[1m])"), ("ram", "bstar_container_memory_bytes"),
                   ("newer", "bstar_image_outdated"), ("stale", "bstar_container_restart_needed")):
        for r in pq(q):
            c = box(r["metric"]).get("ct", {}).get(r["metric"].get("container", ""))
            if c is not None:
                c[key] = num(r["value"][1])
    for r in pq("bstar_container_image_info"):
        c = box(r["metric"]).get("ct", {}).get(r["metric"].get("container", ""))
        if c is not None and r["metric"].get("version"):
            c["version"] = r["metric"]["version"]
    for r in pq('bstar_image_vulnerabilities{severity=~"CRITICAL|HIGH"} > 0'):
        m = r["metric"]
        box(m).setdefault("vuln", {}).setdefault(m.get("image", ""), {})[m.get("severity", "").lower()] = num(r["value"][1])
    for r in pq("bstar_net_port"):
        d = box(r["metric"]).setdefault("net", {}).setdefault(r["metric"].get("device", ""), {})
        d["role"], d["inet"] = r["metric"].get("role", ""), r["metric"].get("internet") == "1"
    for key, q in NET:
        for r in pq(q):
            box(r["metric"]).setdefault("net", {}).setdefault(r["metric"].get("device", ""), {})[key] = num(r["value"][1])
    for r in pq("bstar_version_info"):
        box(r["metric"]).setdefault("versions", {})[r["metric"].get("component", "")] = r["metric"].get("version", "")
    out["targets"] = [{"job": r["metric"].get("job"), "instance": r["metric"].get("instance"), "up": r["value"][1] == "1"}
                      for r in pq("up")]
    for r in pq("avg by (model, phase) (bstar_bench_tokens_per_second)"):
        out["bench"].setdefault(r["metric"].get("model", ""), {})[r["metric"].get("phase", "")] = num(r["value"][1])
    for key, q in (("ts", "bstar_backup_last_success_timestamp_seconds"), ("bytes", "bstar_backup_bytes")):
        for r in pq(q):
            out["backup"][key] = num(r["value"][1])
    return out


def series():
    end = int(time.time()) // STEP * STEP
    start = end - SPAN
    out = {"start": start, "step": STEP}
    for key, q in SERIES:
        res = get_json(f"{PROM}/api/v1/query_range?" + urllib.parse.urlencode(
            {"query": q, "start": start, "end": end, "step": STEP}), 6)["data"]["result"]
        for r in res:
            pts = [None] * (SPAN // STEP + 1)
            for t, v in r["values"]:
                i = round((float(t) - start) / STEP)
                if 0 <= i < len(pts):
                    pts[i] = num(v)
            out.setdefault(key, {})[box_of(r["metric"])] = pts
    return out


def collect_prom():
    n = 0
    while True:
        try:
            m = metrics()
            if n % 3 == 0 or "series" not in (SNAP["prom"] or {}):
                m["series"] = series()
            else:
                m["series"] = SNAP["prom"]["series"]
            SNAP["prom"] = m
        except Exception as e:
            if SNAP["prom"]:
                SNAP["prom"]["ok"] = False
            else:
                SNAP["prom"] = {"ok": False, "error": str(e)}
            print("hub: prometheus:", e, flush=True)
        n += 1
        time.sleep(10)
