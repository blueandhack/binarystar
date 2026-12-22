"""The page and the sign-in page, from hub/page/.
"""
import pathlib

from .base import BOX, OTHER


def esc_html(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


PAGE_DIR = pathlib.Path(__file__).resolve().parent / "page"


def page_file(name):
    return (PAGE_DIR / name).read_text(encoding="utf-8")


# The page (page/hub.html), with its style (page/hub.css) and script (page/hub.js) inlined: one request
# draws it, with the status already in it (send_page). %BOX% and %PEER% name this box and the other.
PAGE = (page_file("hub.html").replace("/* hub.css */", page_file("hub.css"), 1).replace("// hub.js\n", page_file("hub.js"), 1)
        .replace("%BOX%", BOX).replace("%PEER%", OTHER))

# The page's five views (Pages, in its script): one page and one status feed, so switching is instant
# and the live numbers keep running. Each path serves it with its view marked.
VIEWS = {"status": "Status", "connect": "Connect", "containers": "Containers", "upkeep": "Upkeep",
         "assistant": "Assistant"}
VIEW_PATHS = {"/": "status", "/index.html": "status", "/connect": "connect", "/containers": "containers",
              "/upkeep": "upkeep", "/assistant": "assistant"}

# The sign-in page: the hub's masthead, the form, and what the password covers. %BOX%, %NEXT%, %MSG%
# and %OFF% are filled in per request (login_page).
LOGIN = page_file("login.html")
