"""Build the public homepage and mount the Zensical handbook at /docs/."""

from argparse import ArgumentParser
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from shutil import copyfile, copytree
import subprocess
import sys
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
ORIGIN = "https://binarystarlab.com/"
SITEMAP = "http://www.sitemaps.org/schemas/sitemap/0.9"


class Page(HTMLParser):
    def __init__(self, file):
        super().__init__()
        self.title = ""
        self.description = ""
        self.canonical = ""
        self.in_head = False
        self.in_title = False
        self.in_json_ld = False
        self.structured_data = []
        self.ids = set()
        self.links = []
        self.feed(file.read_text(encoding="utf-8"))
        self.close()

    def handle_data(self, data):
        if self.in_title:
            self.title += data.strip()
        if self.in_json_ld:
            self.structured_data.append(json.loads(data))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "script":
            self.in_json_ld = False
        elif tag == "head":
            self.in_head = False

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            self.in_head = True
        if self.in_head:
            fields = dict(attrs)
            if tag == "title":
                self.in_title = True
            elif tag == "script" and fields.get("type") == "application/ld+json":
                self.in_json_ld = True
            elif tag == "meta" and fields.get("name") == "description":
                self.description = (fields.get("content") or "").strip()
            elif tag == "link" and fields.get("rel") == "canonical":
                self.canonical = fields.get("href")
        for key, value in attrs:
            if key == "id":
                self.ids.add(value)
            elif key in ("src", "href") and value:
                self.links.append(value)


def check_links(sitemap):
    # Only count pages in this build. A previous preview can leave stale files in public/.
    pages = {}
    seen = {}
    for loc in sitemap.iter(f"{{{SITEMAP}}}loc"):
        path = urlsplit(loc.text).path
        page = Page(PUBLIC / path.lstrip("/") / "index.html")
        if page.canonical != loc.text:
            raise ValueError(f"Canonical URL for {path} does not match sitemap: {page.canonical}")
        data = {item["@type"]: item for item in page.structured_data}
        kind = "WebSite" if path == "/" else "TechArticle"
        if data.get(kind, {}).get("url") != page.canonical:
            raise ValueError(f"Missing or incorrect {kind} URL for {path}")
        if path not in ("/", "/docs/"):
            crumbs = data.get("BreadcrumbList", {}).get("itemListElement", [])
            if len(crumbs) < 2 or crumbs[-1]["item"] != page.canonical:
                raise ValueError(f"Missing or incorrect breadcrumbs for {path}")
            for position, crumb in enumerate(crumbs, 1):
                if crumb["position"] != position or not crumb["name"].strip():
                    raise ValueError(f"Invalid breadcrumb {position} for {path}")
                page.links.append(crumb["item"])
        for field, value in (("title", page.title), ("description", page.description)):
            if not value:
                raise ValueError(f"Missing {field} on {path}")
            key = (field, value)
            if key in seen:
                raise ValueError(f"Duplicate {field} on {path} and {seen[key]}")
            seen[key] = path
        pages[path] = page

    search = json.loads((PUBLIC / "docs/search.json").read_text(encoding="utf-8"))
    pages["/docs/"].links.extend(item["location"] for item in search["items"])

    host = urlsplit(ORIGIN).netloc
    for source, page in pages.items():
        # A section needs its own landing page even if every link goes to an article.
        parent = urljoin(source, "../")
        if parent not in pages:
            raise ValueError(f"Missing section index: {parent} (parent of {source})")
        base = urljoin(ORIGIN, source)
        for link in page.links:
            url = urlsplit(urljoin(base, link))
            if url.netloc != host:
                continue
            path = unquote(url.path)
            if path.endswith("/index.html"):
                path = path.removesuffix("index.html")
            if path in pages:
                if url.fragment and unquote(url.fragment) not in pages[path].ids:
                    raise ValueError(f"Missing anchor in {source}: {link}")
            elif path.endswith("/") or not (PUBLIC / path.lstrip("/")).is_file():
                raise ValueError(f"Broken link in {source}: {link}")


def add_analytics():
    # Tag only the public pages. Legacy redirects count once at their destination.
    tag = (ROOT / "google-tag.html").read_text(encoding="utf-8")
    for page in [PUBLIC / "index.html", *(PUBLIC / "docs").rglob("*.html")]:
        html = page.read_text(encoding="utf-8")
        if html.count("<head>") != 1 or "googletagmanager.com/gtag/js" in html:
            raise ValueError(f"Expected one untagged head in {page}")
        page.write_text(html.replace("<head>", "<head>\n" + tag, 1), encoding="utf-8")


def build(*, production=False):
    subprocess.run(
        [sys.executable, "-m", "zensical", "build", "--clean", "--strict"],
        cwd=ROOT, check=True,
    )
    copytree(ROOT / "home", PUBLIC, dirs_exist_ok=True)
    copyfile(ROOT.parent / "assets/logo/mark-on-light.svg", PUBLIC / "static/mark-on-light.svg")
    copytree(ROOT / "site", PUBLIC / "docs", dirs_exist_ok=True)
    if production:
        add_analytics()
    copyfile(PUBLIC / "docs/404.html", PUBLIC / "404.html")

    # Keep old handbook bookmarks working on GitHub Pages, including URL fragments.
    ET.register_namespace("", SITEMAP)
    sitemap = ET.parse(PUBLIC / "docs/sitemap.xml")
    for loc in sitemap.iter(f"{{{SITEMAP}}}loc"):
        if not loc.text.startswith(ORIGIN + "docs/"):
            raise ValueError(f"Unexpected handbook URL: {loc.text}")
        path = loc.text.removeprefix(ORIGIN + "docs/")
        if not path:
            continue
        if not re.fullmatch(r"(?:[\w-]+/)+", path) or path.startswith("docs/"):
            raise ValueError(f"Unexpected redirect path: {path}")
        redirect = PUBLIC / path / "index.html"
        redirect.parent.mkdir(parents=True, exist_ok=True)
        redirect.write_text(f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<title>Binary Star documentation</title>
<link rel="canonical" href="{loc.text}">
<script>location.replace("/docs/{path}" + location.search + location.hash)</script>
<meta http-equiv="refresh" content="0;url=/docs/{path}">
</head><body><a href="/docs/{path}">Open this guide</a></body></html>
""", encoding="utf-8")

    home = ET.SubElement(sitemap.getroot(), f"{{{SITEMAP}}}url")
    ET.SubElement(home, f"{{{SITEMAP}}}loc").text = ORIGIN
    check_links(sitemap)
    ET.indent(sitemap)
    sitemap.write(PUBLIC / "sitemap.xml", encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--production", action="store_true", help="Include Google Analytics")
    build(production=parser.parse_args().production)
