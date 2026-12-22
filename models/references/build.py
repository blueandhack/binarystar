"""Builds the chat page's References sheet (models/references/README.md). Run by models/pull.sh
references:

  python3 -I build.py references.json <out folder>

Reads PoseWear's catalogs at the pinned commit, leaves out what references.json excludes, marks what
it calls NSFW ("x": 1), downloads each picture's small copy (thumbnail) and writes, in <out folder>:

  index.json         the collections: id, name, kind, count and categories, and nsfw_count and
                     nsfw_categories (the NSFW entries, which count and categories leave out)
  <collection>.json  its entries: id, name, category, description, and each view (angle) with its
                     thumbnail's path here and its full picture's address
  <collection>/t/    the thumbnails
  <collection>/x/    the NSFW entries' thumbnails, which Open WebUI shows only to admins

Full pictures are not downloaded here: Open WebUI fetches one the first time someone attaches it
(gateway/open-webui/references.py), from the hosts references.json allows. Thumbnails a previous run
left in <out folder> are reused. Standard library only.
"""
import concurrent.futures
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "binarystar-references"
SAFE = re.compile(r"[^A-Za-z0-9_-]+")


def get(url: str, tries: int = 3) -> bytes:
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            last = e
        except OSError as e:
            last = e
        time.sleep(2 * (k + 1))
    raise last


def short(text: str, limit: int = 64) -> str:
    """A name from a description: its first clause, without a leading article."""
    t = re.split(r"[:;,]| with | in a | on a ", text.strip(), maxsplit=1)[0].strip()
    t = re.sub(r"^(a|an|the)\s+", "", t, flags=re.I)
    if len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0] + "…"
    return t[:1].upper() + t[1:]


def outfit_name(text: str) -> str:
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) > 1 and parts[0].endswith("outfit"):
        parts = parts[1:]
    t = ", ".join(parts[:3])
    if len(t) > 64:
        t = t[:64].rsplit(" ", 1)[0] + "…"
    return t[:1].upper() + t[1:]


def atlas_items(conf: dict) -> list:
    """The POSE & CHARACTER Atlas (anhao/ai-pose-gallery-zh, which PoseWear's gallery reads) as catalog
    entries: one per pose with its five angles, its English name, and a category of family and kind.
    Families not named in "families" (the two-person poses) are left out."""
    rows = json.loads(get(conf["data"]))
    names = json.loads(get(conf["names"]))
    terms = json.loads(get(conf["terms"]))
    nsfw_families, nsfw_cats = set(conf["nsfw_families"]), set(conf["nsfw_categories"])
    poses: dict = {}
    for r in rows:
        base = r["id"].rsplit("_", 1)[0]
        family = base.rsplit("_", 1)[0]
        if family not in conf["families"]:
            continue
        cat = r.get("分类") or ""
        e = poses.setdefault(base, {
            "id": base, "cat": f"{conf['families'][family]} · {terms.get(cat, cat)}",
            "en": names.get(base) or r.get("姿势名称") or base, "ti": r.get("姿势名称") or "",
            "zh": r.get("检索") or "", "nsfw": family in nsfw_families or cat in nsfw_cats, "angles": []})
        e["angles"].append({"en": terms.get(r.get("角度"), r.get("角度") or ""),
                            "t": conf["files"] + r["缩略图"], "o": conf["files"] + r["原图"]})
    return list(poses.values())


def add_uniforms(outfits: list, anime: list) -> None:
    """Also list CharaDB's uniforms in Outfits. Reuse the filtered entries, including their
    access flags and thumbnail paths. Some sailor suits are labelled only by category."""
    seen = {e["id"] for e in outfits}
    for e in anime:
        if e["id"] not in seen and ("uniform" in e["c"] or "uniform" in e["s"]):
            outfits.append({**e, "c": "uniforms", "s": f'uniforms 制服 {e["c"]} {e["s"]}'})
            seen.add(e["id"])


def main() -> int:
    conf_path, out = sys.argv[1], sys.argv[2]
    conf = json.load(open(conf_path, encoding="utf-8"))
    words = conf["words"]
    hosts = set(conf["hosts"])
    asset = conf["asset_host"]
    nsfw_cats = set(conf["nsfw_categories"])
    part = out.rstrip("/") + ".part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)

    def url(value: str) -> str:
        u = value if value.startswith(("http://", "https://")) else asset + value.lstrip("/")
        p = urllib.parse.urlsplit(u)
        if p.scheme != "https" or p.hostname not in hosts:
            raise ValueError(f"not an allowed host: {u}")
        return u

    index, jobs = [], []
    for c in conf["collections"]:
        items = atlas_items(c["atlas"]) if "atlas" in c else json.loads(get(conf["catalogs"] + c["file"]))
        skip_ids = set(conf["exclude_ids"].get(c["id"], []))
        nsfw_ids = set(conf["nsfw_ids"].get(c["id"], []))
        os.makedirs(os.path.join(part, c["id"], "t"))
        os.makedirs(os.path.join(part, c["id"], "x"))
        entries, left_out = [], 0
        for it in items:
            cat_raw = it.get(c["category"]) or ""
            if it.get("id") in skip_ids:
                left_out += 1
                continue
            nsfw = cat_raw in nsfw_cats or it.get("id") in nsfw_ids or bool(it.get("nsfw"))
            en = (it.get("en") or "").strip()
            if c["id"] == "portraits":
                name = f"{words.get(it.get('len'), it.get('len'))} hair, {words.get(cat_raw, cat_raw).lower()}"
            elif c["kind"] == "pose":
                name = en if len(en) <= 72 else en[:72].rsplit(" ", 1)[0] + "…"
            elif c["kind"] == "outfit" and c["id"] != "dress":
                name = outfit_name(en)
            else:
                name = short(en or it.get("ti") or it["id"])
            views = it.get("angles") or [it]
            angles = []
            for k, v in enumerate(views):
                thumb, full = v.get("t"), v.get("o") or v.get("i") or v.get("m")
                if not thumb or not full:
                    continue
                ext = os.path.splitext(urllib.parse.urlsplit(url(thumb)).path)[1] or ".webp"
                rel = f"{c['id']}/{'x' if nsfw else 't'}/{SAFE.sub('_', it['id'])}_{k}{ext}"
                angles.append({"l": v.get("en", "") if v is not it else "", "t": rel, "o": url(full)})
                jobs.append((url(thumb), rel))
            if not angles:
                continue
            entries.append({"id": it["id"], "n": name, "c": words.get(cat_raw, cat_raw), "d": en, "a": angles,
                            "s": " ".join(str(it.get(k) or "") for k in ("en", "kw", "ti", "zh", "ja")).lower(),
                            **({"x": 1} if nsfw else {})})
        index.append({"id": c["id"], "name": c["name"], "kind": c["kind"],
                      "_entries": entries, "_left_out": left_out})

    groups = {c["id"]: c["_entries"] for c in index}
    if "outfits" in groups and "anime" in groups:
        add_uniforms(groups["outfits"], groups["anime"])

    def fetch(job):
        src, rel = job
        dest = os.path.join(part, rel)
        old = os.path.join(out, rel)
        if os.path.isfile(old) and os.path.getsize(old) > 0:
            shutil.copyfile(old, dest)
            return rel, True
        try:
            data = get(src)
        except Exception:
            return rel, False
        with open(dest, "wb") as f:
            f.write(data)
        return rel, True

    missing = set()
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for k, (rel, ok) in enumerate(pool.map(fetch, jobs), 1):
            if not ok:
                missing.add(rel)
            if k % 500 == 0:
                print(f"    {k} of {len(jobs)} thumbnails", flush=True)

    for c in index:
        entries = []
        for e in c.pop("_entries"):
            e["a"] = [a for a in e["a"] if a["t"] not in missing]
            if e["a"]:
                entries.append(e)
        # count and categories leave the NSFW entries out; nsfw_count and nsfw_categories are with them
        plain = [e for e in entries if not e.get("x")]
        c["count"], c["nsfw_count"] = len(plain), len(entries) - len(plain)
        c["categories"] = sorted({e["c"] for e in plain if e["c"]})
        c["nsfw_categories"] = sorted({e["c"] for e in entries if e["c"]} - set(c["categories"]))
        print(f"    {c['name']}: {len(plain)}, NSFW {c['nsfw_count']} (left out {c.pop('_left_out')})")
        with open(os.path.join(part, c["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump({"items": entries}, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(part, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"collections": index}, f, ensure_ascii=False)
    print(f"    {len(jobs) - len(missing)} thumbnails, {len(missing)} missing on the host")
    if not sum(c["count"] for c in index):
        return 1
    shutil.rmtree(out, ignore_errors=True)
    os.rename(part, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
