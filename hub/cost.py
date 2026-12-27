"""What each box's electricity costs a month, from the last 30 days of power readings in Prometheus and the
time-of-use prices in .env (POWER_PRICES; empty: no cost shown).

The sensor is the chip's own (the APU package). The rest of the box (drives, fans, network, the power
supply's loss) is an estimate, WALL_IDLE + WALL_PER_WATT * chip: about 35 W at the wall at idle and 170 W
at full load. Put a plug-in meter on a box to correct the two numbers.
"""
import os
import time
import urllib.parse

from .base import BOX, SNAP, get_json
from .prom import PROM, box_of

WALL_IDLE, WALL_PER_WATT = 16, 1.17
DAYS, STEP = 30, 300            # 8,640 points a box: Prometheus answers at most 11,000
MIN_HOURS = 24                  # less history than this says nothing about a month
QUERY = f"sum by (instance) (avg_over_time(node_hwmon_power_average_watt[{STEP}s]))"


def span(text, default):
    """"16-21" -> (16, 21)"""
    try:
        a, b = (int(x) for x in text.split("-"))
        return a, b
    except ValueError:
        return default


def prices(text):
    """The four prices per kWh, in .env's order, or None when they are not set (or not four numbers)."""
    try:
        v = [float(x) for x in text.split(",")]
    except ValueError:
        return None
    return dict(zip(("summer_peak", "summer_off", "winter_peak", "winter_off"), v)) if len(v) == 4 else None


PRICES = prices(os.environ.get("POWER_PRICES", ""))
PEAK = span(os.environ.get("POWER_PEAK", ""), (16, 21))         # from this hour until that one, every day
SUMMER = span(os.environ.get("POWER_SUMMER", ""), (6, 9))       # the first and last month of summer prices


def price(t):
    """The price per kWh at a time, by this box's clock (/etc/localtime)."""
    at = time.localtime(t)
    season = "summer" if SUMMER[0] <= at.tm_mon <= SUMMER[1] else "winter"
    return PRICES[f"{season}_{'peak' if PEAK[0] <= at.tm_hour < PEAK[1] else 'off'}"]


def month(rows):
    """{box: {"usd", "kwh", "watts"}} for 30 days, from {box: {time: chip watts}}. With less history than
    that, its average stands for the rest. A time only the other box has a reading for counts as off."""
    times = sorted({t for r in rows.values() for t in r})
    hours = len(times) * STEP / 3600
    if hours < MIN_HOURS:
        return {}, hours
    scale, out = DAYS * 24 / hours, {}
    for box, r in rows.items():
        kwh = {t: (WALL_IDLE + WALL_PER_WATT * w) * STEP / 3.6e6 for t, w in r.items()}
        total = sum(kwh.values())
        out[box] = {"usd": round(sum(k * price(t) for t, k in kwh.items()) * scale, 2),
                    "kwh": round(total * scale, 1), "watts": round(total * 1000 / hours, 1)}
    return out, hours


def read():
    end = int(time.time()) // STEP * STEP
    res = get_json(f"{PROM}/api/v1/query_range?" + urllib.parse.urlencode(
        {"query": QUERY, "start": end - DAYS * 86400 + STEP, "end": end, "step": STEP}), 20)["data"]["result"]
    boxes, hours = month({box_of(r["metric"]): {int(float(t)): float(v) for t, v in r["values"]} for r in res})
    return {"set": True, "box": boxes, "days": round(hours / 24)}


def cost_metrics():
    """This box's month for Prometheus (/metrics), so Grafana shows the hub's figure and needs no prices."""
    c = ((SNAP["cost"] or {}).get("box") or {}).get(BOX)
    if not c:
        return ""
    return "".join(f"# HELP {n} {h}\n# TYPE {n} gauge\n{n} {c[k]}\n" for n, h, k in (
        ("bstar_power_month_dollars", "Electricity for 30 days at the wall, estimated (hub/cost.py).", "usd"),
        ("bstar_power_month_kwh", "Energy for 30 days at the wall, estimated (hub/cost.py).", "kwh")))


def collect_cost():
    """Every ten minutes; the last figure stays while Prometheus does not answer."""
    SNAP["cost"] = {"set": bool(PRICES), "box": {}, "days": 0}
    while PRICES and PROM:
        try:
            SNAP["cost"] = read()
            wait = 600
        except Exception as e:
            print("hub: power cost:", e, flush=True)
            wait = 60
        time.sleep(wait)
