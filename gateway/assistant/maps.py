"""Maps in the chat, and the Home address's suggestions in Settings.

show_map draws a place, or the drive to it, as a picture for the chat: OpenStreetMap's tiles (kept 7 days
in /data/tiles, as its tile policy asks, fetched one at a time with this app's name), toned down so the
route and the pins stand out, with OpenStreetMap's credit. A link opens the same in openstreetmap.org.
"""
import base64, io, math, os, re, threading, time, urllib.parse, urllib.request

from .core import DATA, WEB_AGENT, web_json
from .leave import fmt_minutes
from .weather import IMPERIAL, OSRM, PLACES, geocode, km_between, place_name, units, weather_home


TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"


TILE_DIR = DATA / "tiles"


TILE_LOCK = threading.Lock()


MAP_W, MAP_H, MAP_PAD = 800, 520, 70


INK, ROUTE, PAPER = (17, 17, 17), (214, 40, 40), (255, 255, 255)


def world_px(lat, lon, z):
    n = 256 * 2 ** z
    lr = math.radians(max(-85.05, min(85.05, lat)))
    return (lon + 180) / 360 * n, (1 - math.log(math.tan(lr) + 1 / math.cos(lr)) / math.pi) / 2 * n


def tile(z, x, y):
    n = 2 ** z
    if not 0 <= y < n:
        return None
    x %= n
    f = TILE_DIR / str(z) / str(x) / f"{y}.png"
    if f.is_file() and time.time() - f.stat().st_mtime < 7 * 86400:
        return f.read_bytes()
    with TILE_LOCK:
        try:
            req = urllib.request.Request(TILES.format(z=z, x=x, y=y), headers={"User-Agent": WEB_AGENT})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = r.read(2 * 10 ** 6)
        except OSError:
            return f.read_bytes() if f.is_file() else None
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, f)
    return data


def tiles_tidy():
    """At most about 4,000 tiles kept: the oldest go first."""
    files = sorted(TILE_DIR.glob("*/*/*.png"), key=lambda f: f.stat().st_mtime) if TILE_DIR.is_dir() else []
    for f in files[:max(0, len(files) - 4000)]:
        f.unlink(missing_ok=True)


def render_map(pins, line=None, zoom=0):
    """A PNG: pins [(lat, lon, letter)], an optional line [(lat, lon)], fitted, or at zoom around one pin."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    pts = [(p[0], p[1]) for p in pins] + list(line or [])
    if zoom:
        z = int(zoom)
    else:
        z = 17
        while z > 2:
            xs, ys = zip(*(world_px(a, b, z) for a, b in pts))
            if max(xs) - min(xs) <= MAP_W - 2 * MAP_PAD and max(ys) - min(ys) <= MAP_H - 2 * MAP_PAD:
                break
            z -= 1
        if len(pts) == 1:
            z = min(z, 15)
    xs, ys = zip(*(world_px(a, b, z) for a, b in pts))
    x0, y0 = (max(xs) + min(xs)) / 2 - MAP_W / 2, (max(ys) + min(ys)) / 2 - MAP_H / 2
    im = Image.new("RGB", (MAP_W, MAP_H), (238, 238, 238))
    for tx in range(int(x0 // 256), int((x0 + MAP_W) // 256) + 1):
        for ty in range(int(y0 // 256), int((y0 + MAP_H) // 256) + 1):
            data = tile(z, tx, ty)
            if data:
                try:
                    im.paste(Image.open(io.BytesIO(data)).convert("RGB"), (int(tx * 256 - x0), int(ty * 256 - y0)))
                except OSError:
                    pass
    im = Image.blend(im, ImageOps.grayscale(im).convert("RGB"), 0.55)      # the route and pins first
    d = ImageDraw.Draw(im)
    if line and len(line) > 1:
        path = [(world_px(a, b, z)[0] - x0, world_px(a, b, z)[1] - y0) for a, b in line]
        d.line(path, fill=PAPER, width=9, joint="curve")
        d.line(path, fill=ROUTE, width=5, joint="curve")
    font = ImageFont.load_default(size=15)
    for lat, lon, letter in pins:
        px, py = world_px(lat, lon, z)
        px, py = px - x0, py - y0
        d.ellipse((px - 13, py - 13, px + 13, py + 13), fill=INK, outline=PAPER, width=3)
        if letter:
            d.text((px, py), letter, fill=PAPER, font=font, anchor="mm")
        else:
            d.ellipse((px - 4, py - 4, px + 4, py + 4), fill=PAPER)
    credit = "© OpenStreetMap contributors"
    small = ImageFont.load_default(size=11)
    w = d.textlength(credit, font=small)
    d.rectangle((MAP_W - w - 12, MAP_H - 18, MAP_W, MAP_H), fill=PAPER)
    d.text((MAP_W - w - 6, MAP_H - 16), credit, fill=INK, font=small)
    out = io.BytesIO()
    im.convert("P", palette=Image.Palette.ADAPTIVE, colors=128).save(out, "PNG", optimize=True)   # a third the size
    return out.getvalue(), z


def show_map(place="", to="", start="", zoom=0):
    h = PLACES.load().get("home")
    if str(to or "").strip():
        origin = geocode(start) if str(start or "").strip() else h
        if not origin:
            return ("Home isn't set: ask the user for their town or address (Settings, or weather_home), or give start."
                    if not str(start or "").strip() else f"No place called {str(start)[:80]!r} was found.")
        dest = geocode(to)
        if not dest:
            raise ValueError(f"no place called {str(to)[:80]!r} was found: try the full address, or a town with its state")
        line, road = None, None
        if km_between(origin, dest) <= 1500:
            try:
                r = web_json(OSRM + "%.5f,%.5f;%.5f,%.5f?overview=full&geometries=geojson" % (
                    origin["lon"], origin["lat"], dest["lon"], dest["lat"]))
                if r.get("code") == "Ok":
                    road = r["routes"][0]
                    coords = road["geometry"]["coordinates"]
                    step = max(1, len(coords) // 600)
                    line = [(c[1], c[0]) for c in coords[::step]] + [(coords[-1][1], coords[-1][0])]
            except (OSError, ValueError, KeyError, IndexError):
                pass
        png, z = render_map([(origin["lat"], origin["lon"], "A"), (dest["lat"], dest["lon"], "B")], line or
                            [(origin["lat"], origin["lon"]), (dest["lat"], dest["lon"])])
        frm = "home" if origin is h else str(start).strip()[:80]
        dist = (f"{road['distance'] / 1609.34:.0f} mi" if units() == "imperial" else f"{road['distance'] / 1000:.0f} km") if road else ""
        link = ("https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route="
                f"{origin['lat']:.5f}%2C{origin['lon']:.5f}%3B{dest['lat']:.5f}%2C{dest['lon']:.5f}")
        text = (f"A map of the drive from {frm} (A) to {str(to).strip()[:80]} (B, {place_name(dest)})"
                + (f": {dist}, about {fmt_minutes(road['duration'])} without traffic" if road else
                   ": no road route, so a straight line") + f". The picture shows in the chat; this link opens it in "
                f"OpenStreetMap, to move around and zoom: {link}")
    else:
        p = geocode(place) if str(place or "").strip() else h
        if not p:
            if str(place or "").strip():
                raise ValueError(f"no place called {str(place)[:80]!r} was found: try the full address, or a town with its state")
            return "Give a place, or set home first (Settings, or weather_home)."
        z = int(zoom) if zoom else (16 if re.search(r"\d", str(place or "x")) else 13)
        png, z = render_map([(p["lat"], p["lon"], "")], zoom=max(3, min(18, z)))
        link = f"https://www.openstreetmap.org/?mlat={p['lat']:.5f}&mlon={p['lon']:.5f}#map={z}/{p['lat']:.5f}/{p['lon']:.5f}"
        text = (f"A map of {str(place).strip()[:80] or 'home'} ({place_name(p)}). The picture shows in the chat; this link "
                f"opens it in OpenStreetMap, to move around and zoom: {link}")
    try:
        tiles_tidy()
    except OSError:
        pass
    return [{"type": "text", "text": text}, {"type": "image", "data": base64.b64encode(png).decode(), "mimeType": "image/png"}]


MAP_TOOLS = [
    {"name": "show_map",
     "description": "Show a map in the chat (OpenStreetMap): of a place (an address, a place or a town; empty for "
                    "home), or with to, the drive there from home or from start, drawn as a route. Gives a link to "
                    "open it in OpenStreetMap too.",
     "inputSchema": {"type": "object", "properties": {
         "place": {"type": "string"}, "to": {"type": "string", "description": "Draw the route to here"},
         "start": {"type": "string", "description": "Where the route starts, when not home"},
         "zoom": {"type": "integer", "description": "3 (a continent) to 18 (a building); fitted when not given"}}}},
]


PHOTON = "https://photon.komoot.io/api/"     # OpenStreetMap search made for typing (Nominatim's rules forbid it)


def suggest_places(q):
    """Up to 5 addresses or places for what is typed so far (Photon), near home first when it is set."""
    q = re.sub(r"\s+", " ", str(q or "")).strip()[:120]
    if len(q) < 3:
        return []
    params = {"q": q, "limit": 8, "lang": "en"}
    h = PLACES.load().get("home")
    if h:
        params |= {"lat": round(h["lat"], 1), "lon": round(h["lon"], 1)}
    got = web_json(PHOTON + "?" + urllib.parse.urlencode(params), timeout=8)
    out, seen = [], set()
    for f in got.get("features") or []:
        p, xy = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
        if len(xy) < 2:
            continue
        street = " ".join(str(x) for x in (p.get("housenumber"), p.get("street")) if x)
        town = p.get("city") or p.get("town") or p.get("village") or p.get("county") or ""
        name = p.get("name") or ""
        label = ", ".join(x for x in (name if name and name != street else "", street, town,
                                      " ".join(str(x) for x in (p.get("state"), p.get("postcode")) if x),
                                      str(p.get("countrycode") or "").upper()) if x)
        if not label or label in seen:
            continue
        seen.add(label)
        out.append({"label": label[:160], "name": str(town or name or label)[:80], "region": str(p.get("state") or "")[:60],
                    "country": str(p.get("countrycode") or "").upper()[:2], "lat": round(float(xy[1]), 6), "lon": round(float(xy[0]), 6)})
        if len(out) >= 5:
            break
    return out


def home_pick(pick):
    """A suggestion the person chose: kept as it is, with no second lookup that could land elsewhere."""
    lat, lon = float(pick.get("lat")), float(pick.get("lon"))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("that place has no position")
    got = {"name": str(pick.get("name") or "")[:80], "region": str(pick.get("region") or "")[:60],
           "country": str(pick.get("country") or "").upper()[:2], "lat": lat, "lon": lon,
           "label": re.sub(r"\s+", " ", str(pick.get("label") or ""))[:160]}
    with PLACES.lock:
        p = PLACES.load()
        p["home"] = {**got, "units": "imperial" if got["country"] in IMPERIAL else "metric", "t": int(time.time())}
        PLACES.save(p)
    return f"Home is now {got['label'] or place_name(got)}."


def home_route(r):
    """The chat page's Settings: where home is, and setting it (the user typing it is their own word)."""
    if isinstance(r.get("pick"), dict):
        said = home_pick(r["pick"])
    elif r.get("place") is not None:
        said = weather_home(str(r["place"])[:200])
    else:
        said = ""
    h = PLACES.load().get("home")
    return {"home": (h.get("label") or place_name(h)) if h else "", "units": (h or {}).get("units", ""), "said": said}
