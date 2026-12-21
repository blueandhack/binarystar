#!/usr/bin/env python3
"""Binary Star: reads one email attachment as text, or as pictures, for the assistant.

Nothing in a file is ever opened with an app or run: a file is only taken apart as data. That happens
here, in the `filereader` container, which has no network at all (only the assistant reaches it, over a
network of their own with no way out), runs as nobody with no capabilities on a read-only disk, and has
little memory. ClamAV has already scanned the file (the assistant asks it first and refuses a file it
flags). Each file is read by a child process of its own, with limits on memory, CPU time and what it
may write, and a time limit: a file built to crash or hang a reader ends that child, nothing else.

Read: PDF (its text; for a scan without text, its first pages as pictures), Word, Excel and PowerPoint
(.docx, .xlsx, .pptx: text only), plain text, CSV, calendar files (.ics), HTML (as text), and pictures
(PNG, JPEG, GIF, WebP, drawn again as a fresh JPEG). The type comes from the file's first bytes, not its
name. Refused: programs and scripts (by their name too), archives, Office files with macros, old binary
Office files, encrypted or password-protected files, and anything else.

  POST /read   the file as the body; X-Filename and X-Type (what the mail says it is) as headers
               -> {"ok": true, "kind", "text", "images": [{"mime", "data"}], "note"} or {"ok": false, "why"}
  GET /health  -> {"ok": true}
"""
import base64, html, html.parser, io, json, os, re, resource, shutil, subprocess, sys, tempfile, threading, \
    zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FILE_MAX = 26 * 1024 * 1024         # Gmail's own limit is 25 MB
TEXT_MAX = 40000                    # characters the model gets
UNZIP_MAX = 200 * 1024 * 1024       # all of an Office file's parts, unpacked (a zip bomb stops here)
PART_MAX = 60 * 1024 * 1024         # one part, unpacked
PARTS_MAX = 3000
PDF_PAGES = 60                      # pages of text read from a PDF
SCAN_PAGES = 3                      # pages drawn as pictures when a PDF has no text (a scan)
PICTURE_SIDE = 1600                 # longest side of a picture the model gets
PIXELS_MAX = 60_000_000             # a picture larger than this is refused (a decompression bomb)
CHILD_SECONDS = 40
BUSY = threading.BoundedSemaphore(2)

# Programs and scripts: refused by name whatever their content, and the user is told not to open them.
RISKY = {"exe", "com", "scr", "pif", "msi", "msp", "msix", "appx", "dll", "sys", "cpl", "bat", "cmd", "ps1",
         "psm1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "hta", "jar", "lnk", "reg", "inf", "sh", "bash", "zsh",
         "command", "app", "dmg", "pkg", "apk", "ipa", "deb", "rpm", "iso", "img", "vhd", "vhdx", "xll", "xlam",
         "docm", "dotm", "xlsm", "xltm", "pptm", "potm", "ppsm", "one", "chm", "url", "website", "svg"}
TEXT_EXT = {"txt", "text", "csv", "tsv", "ics", "ical", "vcs", "md", "json", "xml", "log", "htm", "html", "eml", "vcf"}


def ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


# ---- The child: one file -------------------------------------------------------------------------

def limits():
    """In the child, before it runs: what it may use."""
    resource.setrlimit(resource.RLIMIT_AS, (1536 << 20, 1536 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    resource.setrlimit(resource.RLIMIT_FSIZE, (128 << 20, 128 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))


class Refused(Exception):
    pass


def detect(data, name, mime):
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data[:4] == b"PK\x03\x04":
        return "zip"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"
    if data[4:8] == b"ftyp":
        return "heic" if data[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"heim", b"heis", b"hevc") else "media"
    if data[:2] in (b"MZ", b"\x7fE") or data[:4] in (b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return "program"
    if data[:4] in (b"Rar!", b"7z\xbc\xaf") or data[:3] == b"\x1f\x8b\x08" or data[:3] == b"BZh" or data[:6] == b"\xfd7zXZ\x00":
        return "archive"
    if (ext(name) in TEXT_EXT or mime.startswith("text/") or mime in ("application/json", "application/xml")) \
            and (data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" not in data[:65536]):
        return "text"
    return "unknown"


def as_text(data):
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if b"\x00" in data[:65536]:
        raise Refused("binary data, not text")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


class Html(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self.skip:
            self.skip -= 1

    def handle_data(self, d):
        if not self.skip:
            self.out.append(d)


def picture(raw):
    """A picture drawn again from its pixels as a plain JPEG: no metadata, nothing of the original file."""
    import warnings
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = PIXELS_MAX
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.width * im.height > PIXELS_MAX:
                raise Refused("the picture is too large")
            im.seek(0)
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((PICTURE_SIDE, PICTURE_SIDE))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=85)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Refused("the picture is too large")
    except (OSError, ValueError, SyntaxError) as e:
        raise Refused(f"the picture can't be read ({type(e).__name__})")
    return {"mime": "image/jpeg", "data": base64.b64encode(out.getvalue()).decode()}


def run(cmd, timeout=25):
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr.decode("utf-8", "replace")


def read_pdf(path, work):
    code, out, err = run(["pdfinfo", path])
    info = out.decode("utf-8", "replace")
    if code != 0:
        raise Refused("the PDF can't be read" + (" (password-protected)" if "ncrypt" in err or "assword" in err else ""))
    pages = int((re.search(r"^Pages:\s+(\d+)", info, re.M) or [0, 0])[1])
    code, out, err = run(["pdftotext", "-enc", "UTF-8", "-layout", "-l", str(PDF_PAGES), path, "-"])
    if code != 0:
        raise Refused("the PDF can't be read" + (" (password-protected)" if "ncrypt" in err or "assword" in err else ""))
    text = out.decode("utf-8", "replace").replace("\f", "\n\n")
    kind = f"PDF, {pages} page{'s' * (pages != 1)}"
    note = f"only the first {PDF_PAGES} pages were read" if pages > PDF_PAGES else ""
    images = []
    if len(re.sub(r"\s", "", text)) < 40 * min(max(pages, 1), 3):      # little text: a scan, so look at it
        code, _, _ = run(["pdftoppm", "-r", "110", "-jpeg", "-l", str(SCAN_PAGES), path, os.path.join(work, "page")])
        for f in sorted(os.listdir(work)):
            if f.startswith("page") and f.endswith(".jpg"):
                with open(os.path.join(work, f), "rb") as fh:
                    images.append(picture(fh.read()))
        if images:
            note = (note + "; " if note else "") + (f"no text in it (a scan?): its first {len(images)} page(s) "
                                                    "are attached as pictures")
    return kind, text, images, note


def parts(zf):
    infos = zf.infolist()
    if len(infos) > PARTS_MAX or sum(i.file_size for i in infos) > UNZIP_MAX:
        raise Refused("it unpacks to far more than any document (a zip bomb?)")
    if any(i.flag_bits & 0x1 for i in infos):
        raise Refused("it is encrypted")
    return {i.filename: i for i in infos}


def part(zf, names, name):
    if name not in names:
        return None
    with zf.open(names[name]) as f:
        b = f.read(PART_MAX + 1)
    if len(b) > PART_MAX:
        raise Refused("a part of it unpacks too large (a zip bomb?)")
    return b


def xml(b):
    from defusedxml import ElementTree
    from defusedxml.common import DefusedXmlException
    try:
        return ElementTree.fromstring(b, forbid_dtd=True)
    except (DefusedXmlException, ElementTree.ParseError):
        raise Refused("its XML is not a plain document (DTDs and entities are refused)")


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def docx(zf, names):
    out = []
    for name in ("word/document.xml", "word/footnotes.xml"):
        b = part(zf, names, name)
        if not b:
            continue
        for p in xml(b).iter(W + "p"):
            s = []
            for el in p.iter():
                if el.tag == W + "t":
                    s.append(el.text or "")
                elif el.tag == W + "tab":
                    s.append("\t")
                elif el.tag in (W + "br", W + "cr"):
                    s.append("\n")
            out.append("".join(s))
    return "Word document", "\n".join(out)


def col(ref):
    n = 0
    for ch in re.match(r"[A-Z]*", ref or "")[0]:
        n = n * 26 + ord(ch) - 64
    return max(n - 1, 0)


def xlsx(zf, names):
    shared = []
    b = part(zf, names, "xl/sharedStrings.xml")
    if b:
        shared = ["".join(t.text or "" for t in si.iter(S + "t")) for si in xml(b).iter(S + "si")]
    rels = {}
    b = part(zf, names, "xl/_rels/workbook.xml.rels")
    if b:
        for r in xml(b).iter(PR + "Relationship"):
            t = r.get("Target", "")
            rels[r.get("Id")] = t.lstrip("/") if t.startswith("/") else "xl/" + t
    sheets = [(s.get("name", "?"), rels.get(s.get(R + "id"), "")) for s in xml(part(zf, names, "xl/workbook.xml") or b"<w/>").iter(S + "sheet")]
    out = []
    for name, path in sheets[:20]:
        b = part(zf, names, path)
        if not b:
            continue
        out.append(f"## Sheet: {name}")
        rows = 0
        for row in xml(b).iter(S + "row"):
            cells = {}
            for c in row.iter(S + "c"):
                t, v = c.get("t"), c.find(S + "v")
                if t == "s" and v is not None and (v.text or "").isdigit() and int(v.text) < len(shared):
                    val = shared[int(v.text)]
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(S + "t"))
                else:
                    val = v.text if v is not None else ""
                if val:
                    cells[col(c.get("r"))] = val.replace("\n", " ")
            if cells:
                out.append(" | ".join(cells.get(i, "") for i in range(max(cells) + 1)))
                rows += 1
                if rows >= 1000:
                    out.append("[... more rows left out ...]")
                    break
    return f"Excel workbook, {len(sheets)} sheet{'s' * (len(sheets) != 1)}", "\n".join(out)


def pptx(zf, names):
    slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                    key=lambda n: int(re.search(r"(\d+)", n)[1]))
    out = []
    for i, n in enumerate(slides, 1):
        out.append(f"## Slide {i}")
        for p in xml(part(zf, names, n)).iter(A + "p"):
            s = "".join(t.text or "" for t in p.iter(A + "t"))
            if s.strip():
                out.append(s)
    return f"PowerPoint, {len(slides)} slide{'s' * (len(slides) != 1)}", "\n".join(out)


def read_zip(data):
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Refused("a damaged zip file")
    names = parts(zf)
    types = (part(zf, names, "[Content_Types].xml") or b"").decode("utf-8", "replace")
    if not types:
        raise Refused("an archive (zip): it isn't unpacked")
    if "macroEnabled" in types or any("vbaProject" in n or n.lower().endswith(".bin") and "activeX" in n for n in names):
        raise Refused("an Office file with macros: it isn't read, and don't enable its macros if you open it")
    if "word/document.xml" in names:
        return docx(zf, names)
    if "xl/workbook.xml" in names:
        return xlsx(zf, names)
    if "ppt/presentation.xml" in names:
        return pptx(zf, names)
    raise Refused("a zip-based file of a kind that isn't read")


def read_one(path, name, mime):
    with open(path, "rb") as f:
        data = f.read(FILE_MAX + 1)
    if len(data) > FILE_MAX:
        raise Refused("larger than 25 MB")
    if ext(name) in RISKY:
        raise Refused(f"a .{ext(name)} file is a program, script or something that can run code: it isn't read, "
                      "and don't open it unless you know the sender sent it on purpose")
    kind = detect(data, name, mime)
    work = os.path.dirname(path)
    images, note = [], ""
    if kind == "pdf":
        kind, text, images, note = read_pdf(path, work)
    elif kind == "zip":
        kind, text = read_zip(data)
    elif kind in ("png", "jpeg", "gif", "webp"):
        images, text, kind = [picture(data)], "", f"{kind.upper()} picture"
        note = "the picture is attached"
    elif kind == "text":
        text = as_text(data)
        if ext(name) in ("htm", "html") or mime == "text/html" or text.lstrip()[:15].lower().startswith(("<!doctype html", "<html")):
            p = Html()
            p.feed(text)
            text, kind = html.unescape("".join(p.out)), "HTML page, as text"
        else:
            kind = {"csv": "CSV table", "tsv": "table", "ics": "calendar file", "ical": "calendar file",
                    "vcf": "contact card"}.get(ext(name), "text")
    elif kind == "program":
        raise Refused("a program (an executable): it isn't read, and don't open it")
    elif kind == "archive":
        raise Refused("an archive (rar, 7z, gzip …): it isn't unpacked")
    elif kind == "ole":
        raise Refused("an old-style Office file (.doc, .xls, .ppt), which can hide macros: it isn't read; ask "
                      "the sender for a PDF or a .docx/.xlsx")
    elif kind == "heic":
        raise Refused("an iPhone HEIC picture, which isn't read here; a JPEG of it would be")
    else:
        raise Refused("a kind of file that isn't read (only PDF, Word, Excel, PowerPoint, text, CSV, calendar "
                      "files and pictures are)")
    text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{4,}", "\n\n\n", text.replace("\r\n", "\n"))).strip()
    if len(text) > TEXT_MAX:
        note = (note + "; " if note else "") + f"{len(text) - TEXT_MAX} more characters left out"
        text = text[:TEXT_MAX]
    return {"ok": True, "kind": kind, "text": text, "images": images, "note": note}


def child(path, name, mime):
    try:
        out = read_one(path, name, mime)
    except Refused as e:
        out = {"ok": False, "why": str(e)}
    except subprocess.TimeoutExpired:
        out = {"ok": False, "why": "reading it took too long"}
    except MemoryError:
        out = {"ok": False, "why": "reading it needed too much memory"}
    except Exception as e:
        out = {"ok": False, "why": f"it couldn't be read ({type(e).__name__})"}
    sys.stdout.write(json.dumps(out))


# ---- The server ----------------------------------------------------------------------------------

def read_file(data, name, mime):
    work = tempfile.mkdtemp(dir="/tmp")
    try:
        path = os.path.join(work, "file")
        with open(path, "wb") as f:
            f.write(data)
        try:
            r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--one", path, name, mime],
                               capture_output=True, timeout=CHILD_SECONDS, preexec_fn=limits, cwd=work,
                               env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": work})
        except subprocess.TimeoutExpired:
            return {"ok": False, "why": "reading it took too long"}
        if r.returncode != 0 or not r.stdout:
            return {"ok": False, "why": "the reader stopped on it (a damaged or hostile file?)"}
        return json.loads(r.stdout)
    finally:
        shutil.rmtree(work, ignore_errors=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.send(200 if self.path == "/health" else 404, {"ok": True} if self.path == "/health" else {"error": "not found"})

    def do_POST(self):
        if self.path != "/read":
            return self.send(404, {"error": "not found"})
        size = int(self.headers.get("Content-Length") or 0)
        if size <= 0 or size > FILE_MAX:
            return self.send(413, {"ok": False, "why": "empty, or larger than 25 MB"})
        data = self.rfile.read(size)
        name = re.sub(r"[^\w .,()+-]", "_", (self.headers.get("X-Filename") or "file"))[:200]
        mime = re.sub(r"[^\w.+/-]", "", (self.headers.get("X-Type") or "").lower())[:100]
        if not BUSY.acquire(timeout=60):
            return self.send(503, {"ok": False, "why": "the reader is busy"})
        try:
            out = read_file(data, name, mime)
        finally:
            BUSY.release()
        print(f"read {'ok' if out.get('ok') else 'refused'}: {out.get('kind') or out.get('why', '')[:80]}", flush=True)
        self.send(200, out)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--one":
        child(*sys.argv[2:])
    else:
        print("file reader on :8001 (no network out; each file in its own limited process)", flush=True)
        ThreadingHTTPServer(("0.0.0.0", 8001), Handler).serve_forever()
