"""How the playwright browser's requests get fetched, for page reading and screenshots.

Open WebUI's page reader (retrieval/web/utils.SafePlaywrightURLLoader, for web search and fetch_url)
renders pages in the playwright container's Chromium but fetches every request itself, from the
open-webui container (_intercept_navigation): the browser would look a name up again after Open
WebUI checked it, so a site could point it into the lab in between (DNS rebinding). Open WebUI's
own connection is the home one, so with the VPN on the pages it read still saw the home address
(measured 2026-12-20: the reader's fetches came from home, the browser's own from NordVPN); only
the name lookups went through the tunnel.

With the VPN on, the browser runs in vpn-read's network, which opens no connection into the lab
(gateway/vpn-net.sh, READ=yes) and none to the home network. There rebinding leads nowhere, so the
browser fetches for itself, through the page-reading tunnel. The browser never follows a redirect
on its own (Playwright's request filter wouldn't see the next request): each request is fetched
with no redirects (route.fetch, max_redirects=0) and each new address checked (validate_url) before
the next. With the VPN off the browser sits on the gateway network beside the lab, and requests
are fetched from Open WebUI as before, through its pinned connection (get_ssrf_safe_session).

patch.py copies this file into Open WebUI as utils/binarystar_web_route.py: the reader uses
through_browser while the VPN is on; the screenshot tool (screenshot.py) uses fetch, either way.
"""
import asyncio
import socket
import time
import urllib.parse

READ_NET = "10.77.10.54"    # vpn-read (gateway/compose.vpn.yaml), whose alias is playwright with the VPN on
HOPS = 10                   # redirects followed
MOST_BYTES = 40 * 1024 * 1024   # one response fetched from Open WebUI
_walled = {"at": 0.0, "yes": False}


def browser_walled() -> bool:
    """The browser is in vpn-read's network: the VPN is on, and it can reach neither the lab nor home.

    The name playwright is vpn-read's alias only while the VPN is on; otherwise it is the playwright
    container's own address on the gateway network. Looked up again every 30 s."""
    now = time.monotonic()
    if now - _walled["at"] > 30:
        try:
            _walled["yes"] = socket.gethostbyname("playwright") == READ_NET
        except OSError:
            _walled["yes"] = False
        _walled["at"] = now
    return _walled["yes"]


async def public(url: str) -> bool:
    """Open WebUI's web-fetch check (http or https, a public address, the filter list)."""
    from starlette.concurrency import run_in_threadpool
    from open_webui.retrieval.web.utils import validate_url
    try:
        return bool(await run_in_threadpool(validate_url, url))
    except Exception:
        return False


async def through_browser(route, check=public, timeout: float = 30, main_moves: bool = False):
    """Fetch the request in the browser, hop by hop, each new address checked.

    Returns ("done", url) when the browser got the response, ("refused", url) when a hop failed the
    check, or ("moved", url) when main_moves is set and the page itself redirects: the caller then
    opens url as a new page load (which comes through here again), so the page knows its address."""
    req = route.request
    main = main_moves and req.is_navigation_request() and req.frame.parent_frame is None
    url = req.url
    for _ in range(HOPS + 1):
        resp = await route.fetch(url=url, max_redirects=0, timeout=timeout * 1000)
        location = resp.headers.get("location")
        if not (300 <= resp.status < 400 and location):
            await route.fulfill(response=resp)
            return "done", url
        url = urllib.parse.urljoin(url, location)
        if not await check(url):
            await route.abort()
            return "refused", url
        if main:
            await route.abort()
            return "moved", url
    await route.abort()
    return "refused", url


async def from_open_webui(route, session, check=public, timeout: float = 30, main_moves: bool = False):
    """The same, fetched by Open WebUI through its pinned connection (the VPN off)."""
    import aiohttp
    from open_webui.retrieval.web.utils import _forwardable_request_headers, _fulfillable_response_headers

    req = route.request
    main = main_moves and req.is_navigation_request() and req.frame.parent_frame is None
    headers = _forwardable_request_headers(await req.all_headers())
    url, data, cookies = req.url, req.post_data_buffer, []
    for _ in range(HOPS + 1):
        async with session.request(req.method, url, headers=headers, data=data, allow_redirects=False,
                                   timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            if (r.content_length or 0) > MOST_BYTES:
                await route.abort()
                return "refused", url
            chunks, size = [], 0
            async for chunk in r.content.iter_chunked(1 << 16):   # read(n) gives only what has arrived
                size += len(chunk)
                if size > MOST_BYTES:
                    await route.abort()
                    return "refused", url
                chunks.append(chunk)
            body = b"".join(chunks)
            pairs = list(r.headers.items())
            status, location = r.status, r.headers.get("Location")
        if not (300 <= status < 400 and location):
            await route.fulfill(status=status, headers=_fulfillable_response_headers(cookies + pairs), body=body)
            return "done", url
        cookies += [(k, v) for k, v in pairs if k.lower() == "set-cookie"]
        url = urllib.parse.urljoin(url, location)
        if not await check(url):
            await route.abort()
            return "refused", url
        if main:
            await route.abort()
            return "moved", url
        data = None if status in (301, 302, 303) else data
    await route.abort()
    return "refused", url


async def fetch(route, session, check=public, timeout: float = 30, main_moves: bool = False):
    """through_browser with the VPN on, from_open_webui with it off."""
    if browser_walled():
        return await through_browser(route, check, timeout, main_moves)
    return await from_open_webui(route, session, check, timeout, main_moves)
