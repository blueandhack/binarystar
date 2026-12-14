"""Build the public homepage and mount the Zensical handbook at /docs/."""

from html.parser import HTMLParser
from pathlib import Path
import re
from shutil import copyfile, copytree
import subprocess
import sys
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
ORIGIN = "https://binarystarlab.com/"
SITEMAP = "http://www.sitemaps.org/schemas/sitemap/0.9"


class HomeLinks(HTMLParser):
    """Zensical checks the handbook's links. Check the homepage's links too."""

    def handle_starttag(self, tag, attrs):
        for key, url in attrs:
            if key not in ("src", "href") or not url or not url.startswith(("/", "#")):
                continue
            path, _, anchor = url.partition("#")
            target = PUBLIC / path.lstrip("/")
            if target.is_dir():
                target /= "index.html"
            if not target.is_file() or (anchor and f'id="{anchor}"' not in target.read_text()):
                raise ValueError(f"Broken homepage link: {url}")


def build():
    subprocess.run(
        [sys.executable, "-m", "zensical", "build", "--clean", "--strict"],
        cwd=ROOT, check=True,
    )
    copytree(ROOT / "home", PUBLIC, dirs_exist_ok=True)
    copyfile(ROOT.parent / "assets/logo/mark-on-light.svg", PUBLIC / "static/mark-on-light.svg")
    copytree(ROOT / "site", PUBLIC / "docs", dirs_exist_ok=True)
    copyfile(PUBLIC / "docs/404.html", PUBLIC / "404.html")
    HomeLinks().feed((PUBLIC / "index.html").read_text(encoding="utf-8"))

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
    ET.indent(sitemap)
    sitemap.write(PUBLIC / "sitemap.xml", encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    build()
