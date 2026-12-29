"""Keep a reply's web sources private: no icon requests to Google (run by the image build in gateway/compose.yaml).

Open WebUI shows each source with an icon from google.com/s2/favicons, so the reader's browser told Google
which sites every answer used. Each icon becomes the page's own favicon. The site's name stays behind the #,
which a browser never sends.

Browsers keep the files under _app/immutable for a year without asking again, so a changed one also needs a
new address: an import map in index.html (never cached) sends every import of it to ?v=<hash>.
"""
import hashlib, json, pathlib, sys

BUILD = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "/app/build")
GOOGLE = "https://www.google.com/s2/favicons?sz=32&domain="
LOCAL = "/static/favicon.png#"

imports = {}
for p in sorted((BUILD / "_app").rglob("*.js")):
    text = p.read_text()
    if GOOGLE in text:
        text = text.replace(GOOGLE, LOCAL)
        p.write_text(text)
        url = "/" + p.relative_to(BUILD).as_posix()
        imports[url] = f"{url}?v={hashlib.sha256(text.encode()).hexdigest()[:12]}"
    if "google.com/s2/favicons" in text:
        sys.exit(f"local_icons.py: {p.name} asks Google for icons in a new way: read it and update GOOGLE")
if not imports:
    sys.exit("local_icons.py: no Google icon addresses found: see how Open WebUI gets its sources' icons now")

index = BUILD / "index.html"
html = index.read_text()
if html.count("<head>") != 1 or "importmap" in html:
    sys.exit("local_icons.py: index.html has no single <head>, or an import map of its own")
for url, new in imports.items():
    html = html.replace(f'"{url}"', f'"{new}"')      # its modulepreload link, if it has one
tag = f'<script type="importmap">{json.dumps({"imports": imports})}</script>'
index.write_text(html.replace("<head>", "<head>\n\t\t" + tag))
print(f"local_icons.py: {len(imports)} file(s) no longer ask Google for icons")
