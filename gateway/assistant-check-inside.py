"""The Assistant's check, the part that runs inside the open-webui container (gateway/assistant-check.py
sends it, with Binary Star's sources on stdin as JSON, and prints what it answers). Each check is one
line of the answer: {"check": name, "ok": bool, "why": text}. Nothing here changes a setting; the
page check makes one chat and deletes it, and so does the chat check."""
import ast
import asyncio
import importlib
import inspect
import json
import re
import sys
import time
import types
import urllib.error
import urllib.request
import uuid
from datetime import timedelta

IN = json.load(sys.stdin)
RES = []
MISSING = object()
BASE = "http://127.0.0.1:8080"
# POSTs the chat page makes that only read (or keep its own session): the page check lets these through
READ_POSTS = {"/api/v1/auths/sessions/refresh/browser"}     # its own session, revoked at the end


def note(name, ok, why="", quiet=False):
    """quiet: a result the probes compare before and after an upgrade, but that alone doesn't fail the check
    (a route Open WebUI's code names that this Open Terminal never had)."""
    RES.append({"check": name, "ok": bool(ok), "why": re.sub(r"\s+", " ", str(why))[:500], **({"quiet": True} if quiet else {})})


def http(url, data=None, headers=None, method=None, timeout=20):
    """(status, content type, body)"""
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, body, {**({"Content-Type": "application/json"} if body else {}), **(headers or {})},
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def code():
    """Every name Binary Star's code takes from Open WebUI is still there, and each call still fits its
    signature (the number of arguments, the keywords)."""
    problems = []
    for fname, text in IN["files"].items():
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            problems.append(f"{fname}: {e}")
            continue
        bound = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("open_webui"):
                try:
                    mod = importlib.import_module(node.module)
                except Exception as e:
                    problems.append(f"{fname}:{node.lineno}: import {node.module}: {e!r}")
                    continue
                for a in node.names:
                    if hasattr(mod, a.name):
                        bound[a.asname or a.name] = getattr(mod, a.name)
                        continue
                    try:
                        bound[a.asname or a.name] = importlib.import_module(f"{node.module}.{a.name}")
                    except Exception:
                        problems.append(f"{fname}:{node.lineno}: {node.module} has no {a.name}")
            elif isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.startswith("open_webui"):
                        try:
                            m = importlib.import_module(a.name)
                        except Exception as e:
                            problems.append(f"{fname}:{node.lineno}: import {a.name}: {e!r}")
                            continue
                        if a.asname:
                            bound[a.asname] = m
        # a name the file also sets itself may be something else where it's used
        shadow = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        shadow |= {a.arg for n in ast.walk(tree) if isinstance(n, ast.arguments) for a in n.args + n.kwonlyargs}
        shadow |= {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        bound = {k: v for k, v in bound.items() if k not in shadow}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in bound \
                    and isinstance(node.ctx, ast.Load) and not hasattr(bound[node.value.id], node.attr):
                problems.append(f"{fname}:{node.lineno}: {node.value.id}.{node.attr} is gone")
            if not isinstance(node, ast.Call):
                continue
            f, name = node.func, None
            if isinstance(f, ast.Name) and f.id in bound:
                name, fn = f.id, bound[f.id]
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in bound:
                name, fn = f"{f.value.id}.{f.attr}", getattr(bound[f.value.id], f.attr, MISSING)
            if not name or fn is MISSING or not callable(fn) or isinstance(fn, types.ModuleType) \
                    or any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                continue
            try:
                sig = inspect.signature(fn)
            except (TypeError, ValueError):
                continue
            try:
                sig.bind(*range(len(node.args)), **{k.arg: 0 for k in node.keywords})
            except TypeError as e:
                problems.append(f"{fname}:{node.lineno}: {name}(): {e}")
    note("code: Open WebUI's names and calls", not problems, "; ".join(sorted(set(problems))[:8]) or
         f"{sum(len(t) for t in IN['files'].values()) // 1000} kB of Binary Star's code read")


def settings():
    """Each setting gateway/webui-models.py writes is one Open WebUI still reads (a renamed one would be
    written and then ignored: the approvals' judge among them)."""
    import pathlib
    root = pathlib.Path("/app/backend/open_webui")
    text = "\n".join(p.read_text(errors="replace") for p in root.rglob("*.py")
                     if not p.name.startswith(("binarystar_", "private_chats")))
    gone = [k for k in IN["settings"] if not k.startswith("binarystar.")
            and f"'{k}'" not in text and f'"{k}"' not in text]
    note("settings: each one still read", not gone, ("no longer read: " + ", ".join(gone)) if gone
         else f"{len(IN['settings'])} settings")


def routes():
    """The routes Binary Star adds still answer (a missing one gets the page's HTML instead)."""
    gone = []
    for method, path in IN["routes"]:
        st, ctype, _ = http(BASE + re.sub(r"\{[^}]+\}", "x", path), {} if method in ("POST", "PUT") else None, method=method)
        if st == 404 or (st == 200 and "text/html" in ctype and path.startswith("/api/")):
            gone.append(f"{method} {path}")
    note("routes: Binary Star's", not gone, ("missing: " + ", ".join(gone)) if gone else f"{len(IN['routes'])} routes")


def origins():
    """Other sites can't read the chat page: no CORS answer for a foreign page, and the live connection takes
    the page's own host (any address it is opened at) but not another site."""
    def ask(path, host, origin):
        req = urllib.request.Request(BASE + path, headers={"Host": host, "Origin": origin})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.headers.get("Access-Control-Allow-Origin")
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Access-Control-Allow-Origin")
    socket = "/ws/socket.io/?EIO=4&transport=polling"
    own, _ = ask(socket, "chat.check.invalid", "https://chat.check.invalid")
    other, _ = ask(socket, "chat.check.invalid", "https://elsewhere.invalid")
    _, acao = ask("/api/config", "chat.check.invalid", "https://elsewhere.invalid")
    note("origins: other sites can't read the chat page", own == 200 and other != 200 and acao in (None, ""),
         f"live connection from its own host {own}, from another site {other}; API's answer to another site: {acao or 'none'}")


async def owner_token():
    from open_webui.models.users import Users
    from open_webui.models.auths import Auths
    from open_webui.utils.auth import create_token
    owner = await Users.get_super_admin_user() or await Users.get_first_user()
    auth, _, _ = await Auths.get_auth_user_session(owner.id, None)
    tok = create_token(data={"id": owner.id, "typ": "automation", "session_stamp": auth.session_stamp},
                       expires_delta=timedelta(minutes=15))
    return owner, tok


async def assistant(owner):
    from open_webui.config import Config
    from open_webui.models.models import Models
    from open_webui.models.automations import Automations
    from open_webui.utils.tools import connect_mcp_server

    m = await Models.get_model_by_id("assistant")
    if not m:
        note("assistant: the model", False, "no model with the id assistant")
    else:
        meta = m.meta.model_dump() if hasattr(m.meta, "model_dump") else dict(m.meta or {})
        params = m.params.model_dump() if hasattr(m.params, "model_dump") else dict(m.params or {})
        tools = meta.get("toolIds") or []
        need = {"server:mcp:binarystar-assistant", "server:mcp:binarystar"}
        note("assistant: the model", need <= set(tools) and "binarystar-assistant_" in (params.get("system") or ""),
             f"tools {tools}; its prompt names the tools: {'binarystar-assistant_' in (params.get('system') or '')}")

    # Open WebUI's own path to a tool server, as in a chat (the account's header filled in)
    req = types.SimpleNamespace(cookies={}, headers={}, state=types.SimpleNamespace(),
                                app=types.SimpleNamespace(state=types.SimpleNamespace()))
    for sid, need in (("binarystar-assistant", {"remind_me", "send_push", "watcher_status"}), ("binarystar", {"lab_status"})):
        try:
            got = await asyncio.wait_for(connect_mcp_server(req, sid, owner, {}), 60)
            if not got:
                note(f"tools: {sid}", False, "Open WebUI doesn't find or allow this tool server")
                continue
            client, specs = got
            names = {s.get("name") for s in specs}
            try:
                await client.disconnect()
            except Exception:
                pass
            note(f"tools: {sid}", need <= names, f"{len(names)} tools" + (f"; missing {sorted(need - names)}" if need - names else ""))
        except Exception as e:
            note(f"tools: {sid}", False, repr(e))

    url = await Config.get("chat.tool_permissions.auto.decisions.api_base_url")
    st, _, _ = http("http://approvals:8000/health")
    note("approvals: the judge", url == "http://approvals:8000/v1" and st == 200, f"Open WebUI asks {url}; it answers {st}")
    st, _, body = http("http://assistant:8000/health")
    note("assistant: the service", st == 200, body[:120].decode(errors="replace"))

    # an automation has no browser to send its local time: the prompt's date must be the account's own
    if owner.timezone:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from open_webui.utils.task import prompt_template
        got = await prompt_template("{{CURRENT_DATE}}", owner)
        want = datetime.now(ZoneInfo(owner.timezone)).strftime("%Y-%m-%d")
        note("prompts: today's date in the account's zone", got == want, f"{got} ({owner.timezone}: {want})")

    now = time.time()
    autos = {(a.meta or {}).get("binarystar"): a for a in await Automations.get_active_by_user(owner.id) or []}
    for kind in ("morning-brief", "weekly-review", "evening-wrapup"):
        a = autos.get(kind)
        nxt = float(getattr(a, "next_run_at", 0) or 0)
        while nxt > 1e11:
            nxt /= 1000
        # one the owner deleted or paused is their choice: listed, never a failure
        note(f"automation: {kind}", a and nxt > now - 3600,
             "not there or paused (Automations in the sidebar)" if not a else f"next run in {(nxt - now) / 3600:.1f} h",
             quiet=not a)


async def terminal():
    """Open Terminal: its key works, a command runs, and each route Open WebUI's code and the approvals call
    is there (asked one by one: some aren't in its API's list). Each route is a result of its own."""
    import pathlib
    from open_webui.config import Config
    term = next((c for c in await Config.get("machines.connections") or [] if "open-terminal" in (c.get("url") or "")), None)
    if not term:
        note("terminal: Open Terminal", False, "not connected as a machine")
        return
    base, h = term["url"].rstrip("/"), {"Authorization": f"Bearer {term.get('key', '')}"}
    st, _, body = http(base + "/execute", {"command": "echo bstar-check"}, headers=h)
    st0, _, _ = http(base + "/execute", {"command": "echo bstar-check"})
    note("terminal: Open Terminal", st == 200 and st0 in (401, 403),
         f"a command with the key: {st}; without: {st0}")
    text = "\n".join(p.read_text(errors="replace") for p in pathlib.Path("/app/backend/open_webui").rglob("*.py"))
    theirs = {"/" + u.rstrip("/") for u in
              re.findall(r"['\"]/((?:execute|files|browser|desktop|api/terminals)[A-Za-z0-9_/{}]*)['\"]", text)}
    for u in sorted(theirs | set(IN["terminal_paths"])):
        st, _, body = http(base + re.sub(r"\{[^}]+\}", "x", u), headers=h)
        try:
            gone = st == 404 and json.loads(body).get("detail") == "Not Found"
        except ValueError:
            gone = st == 404
        note(f"terminal route: {u}", not gone, f"answers {st}", quiet=u not in IN["terminal_paths"])


async def page(owner, tok):
    """The chat page in a browser: every brand script loads without an error, the Assistant's rows are
    in the sidebar, and a tool call shows by its readable name."""
    if not IN.get("browser"):
        return
    from playwright.async_api import async_playwright
    from open_webui.models.auths import Auths
    from open_webui.models.auth_sessions import AuthSessions
    from open_webui.utils.sessions import AUTH_PATH, REFRESH_COOKIE, start_session
    h = {"Authorization": f"Bearer {tok}"}
    u1, a1, cid, sid, now = str(uuid.uuid4()), str(uuid.uuid4()), None, None, int(time.time())
    call = "fc_" + uuid.uuid4().hex[:24]
    user = {"id": u1, "parentId": None, "childrenIds": [a1], "role": "user", "content": "Any new mail?", "timestamp": now,
            "models": ["assistant"]}
    asst = {"id": a1, "parentId": u1, "childrenIds": [], "role": "assistant", "content": "Nothing new.", "model": "assistant",
            "timestamp": now, "done": True,
            "output": [{"type": "function_call", "id": call, "call_id": call, "name": "binarystar-assistant_mail_unread",
                        "arguments": "{}", "status": "completed"},
                       {"type": "function_call_output", "id": "fco_" + call[3:], "call_id": call,
                        "output": [{"type": "input_text", "text": "No unread mail."}], "status": "completed"},
                       {"type": "message", "id": "msg_" + call[3:], "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "Nothing new."}]}]}
    chat = {"title": "Binary Star check", "models": ["assistant"], "messages": [user, asst],
            "history": {"messages": {u1: user, a1: asst}, "currentId": a1}}
    try:
        st, _, body = http(BASE + "/api/v1/chats/new", {"chat": chat}, h)
        cid = json.loads(body)["id"] if st == 200 else None
        if not cid:
            note("page: the chat page", False, f"couldn't make the test chat: {st}")
            return
        st, _, index = http(BASE + "/")
        want = set(re.findall(r"/static/([a-z-]+\.js)\?v=", index.decode(errors="replace")))
        async with async_playwright() as p:
            b = await p.chromium.connect(IN["browser"], timeout=30_000)
            # the page sets the account's timezone from the browser's: this one is the account's own, and
            # every write the page tries is refused (a check changes nothing), except the session's refresh
            ctx = await b.new_context(viewport={"width": 1280, "height": 900}, locale="en-US",
                                      timezone_id=owner.timezone or "UTC")
            writes = []

            async def guard(route):
                rq = route.request
                path = rq.url.split("8080", 1)[-1].split("?")[0]
                if rq.method in ("GET", "HEAD", "OPTIONS") or path in READ_POSTS:
                    return await route.continue_()
                writes.append(f"{rq.method} {path}")
                await route.abort()
            await ctx.route("**/api/**", guard)
            # signed in as a browser is, with a session of its own (Settings > Account lists it as
            # "Binary Star check" while the check runs), revoked at the end
            auth, _, _ = await Auths.get_auth_user_session(owner.id, None)
            sess = await start_session(owner.id, {"auth_method": "password", "auth_time": int(time.time()),
                                                  "session_stamp": auth.session_stamp, "mfa_verified": False},
                                       name="Binary Star check", browser=True, renewable=False)
            sid = sess["session_id"]
            await ctx.add_cookies([{"name": "token", "value": sess["token"], "url": "http://open-webui:8080/"},
                                   {"name": REFRESH_COOKIE, "value": sess["refresh_token"],
                                    "url": "http://open-webui:8080" + AUTH_PATH}])
            await ctx.add_init_script("localStorage.setItem('locale', 'en-US');")
            pg = await ctx.new_page()
            errors, loaded, refused = [], {}, []
            pg.on("pageerror", lambda e: errors.append(f"{getattr(e, 'message', e)} {getattr(e, 'stack', '') or ''}"))

            def seen(r):
                name = r.url.split("?")[0].rsplit("/", 1)[-1]
                if "/static/" in r.url and name.endswith(".js"):
                    loaded[name] = r.status
                if "/api/" in r.url and r.status >= 400:
                    refused.append(f"{r.url.split('8080', 1)[-1].split('?')[0]} {r.status}")
            pg.on("response", seen)
            await pg.goto(f"http://open-webui:8080/c/{cid}", wait_until="domcontentloaded", timeout=60_000)
            try:
                await pg.wait_for_selector("#chat-input", timeout=45_000)
            except Exception:
                text = (await pg.evaluate("() => document.body.innerText"))[:160]
                note("page: the chat page", False, f"no message box after 45 s at {pg.url}: {text!r}" + (f"; refused: {refused[:6]}" if refused else "")
                     + (f"; errors: {errors[:2]}" if errors else ""))
                return
            await pg.wait_for_timeout(4000)
            missing = sorted(f for f in want if loaded.get(f) != 200)
            ours = [e for e in errors if "/static/" in e]
            note("page: brand scripts", not missing and not ours,
                 (f"not loaded: {', '.join(missing)}; " if missing else f"{len(want)} loaded; ")
                 + (f"errors: {' | '.join(e[:200] for e in ours[:3])}" if ours else "no errors")
                 + (f"; writes refused: {', '.join(sorted(set(writes)))}" if writes else ""))
            rows = await pg.evaluate("""() => ({overview: !!document.getElementById('bstar-overview-button'),
                journal: !!document.getElementById('bstar-journal-button'), letter: !!document.getElementById('bstar-letter-button'), camera: !!document.getElementById('camera-input')})""")
            note("page: the Assistant's rows", all(rows.values()), ", ".join(f"{k} {'there' if v else 'missing'}" for k, v in rows.items()))
            # the Journal opens and draws a day (its "read" is a write, which this browser refuses)
            await pg.evaluate("() => window.bstarJournal && window.bstarJournal.open()")
            await pg.wait_for_timeout(2500)
            day = await pg.evaluate("""() => { const j = document.getElementById('bstar-jr'); return j && {
                day: !!j.querySelector('.j-day strong'), marks: j.querySelectorAll('.j-d b').length, wide: j.scrollWidth - j.clientWidth,
                errors: j.querySelectorAll('.j-page .j-red').length}; }""")
            note("page: the Journal", day and day["day"] and day["wide"] <= 0 and not day["errors"],
                 f"{day['marks']} reports on the calendar, {day['wide']} px too wide, {day['errors']} errors" if day else "it didn't open")
            await pg.evaluate("() => window.bstarJournal && window.bstarJournal.close()")
            text = ""
            for _ in range(10):
                text = await pg.evaluate("() => document.body.innerText")
                if "Nothing new" in text:
                    break
                await pg.wait_for_timeout(1000)
            note("page: tools by readable names", "binarystar-assistant_" not in text and re.search(r"(?i)unread mail", text),
                 "a tool call shows as Unread mail" if "binarystar-assistant_" not in text and re.search(r"(?i)unread mail", text)
                 else ("the raw name shows" if "binarystar-assistant_" in text else "the tool call isn't on the page"))
            await b.close()
    except Exception as e:
        note("page: the chat page", False, repr(e))
    finally:
        if cid:
            http(BASE + f"/api/v1/chats/{cid}", headers=h, method="DELETE")
        if sid:
            await AuthSessions.revoke(sid, owner.id)


async def chat(owner, tok):
    """One real question to the Assistant, which must answer with its own tool (read-only: unread mail)."""
    if not IN.get("chat"):
        return
    h = {"Authorization": f"Bearer {tok}"}
    q = "How many unread emails do I have? Only the number."
    u1, a1, now, cid = str(uuid.uuid4()), str(uuid.uuid4()), int(time.time()), None
    user = {"id": u1, "parentId": None, "childrenIds": [a1], "role": "user", "content": q, "timestamp": now, "models": ["assistant"]}
    asst = {"id": a1, "parentId": u1, "childrenIds": [], "role": "assistant", "content": "", "model": "assistant", "timestamp": now, "done": False}
    try:
        st, _, body = http(BASE + "/api/v1/chats/new", {"chat": {"title": "Binary Star check", "models": ["assistant"],
                           "messages": [user, asst], "history": {"messages": {u1: user, a1: asst}, "currentId": a1}}}, h)
        cid = json.loads(body)["id"]
        t = time.monotonic()
        http(BASE + "/api/chat/completions", {"model": "assistant", "messages": [{"role": "user", "content": q}], "chat_id": cid,
             "id": a1, "parent_id": u1, "session_id": "check-" + uuid.uuid4().hex[:8], "stream": True, "features": {},
             "tool_ids": ["server:mcp:binarystar", "server:mcp:binarystar-assistant"], "params": {"function_calling": "native"}},
             h, timeout=300)
        m = {}
        for _ in range(60):
            await asyncio.sleep(5)
            _, _, body = http(BASE + f"/api/v1/chats/{cid}", headers=h)
            m = json.loads(body)["chat"]["history"]["messages"].get(a1, {})
            if m.get("done"):
                break
        calls = [o.get("name", "") for o in m.get("output") or [] if o.get("type") == "function_call"]
        used = any(c.startswith("binarystar-assistant_") for c in calls)
        note("chat: a question to the Assistant", m.get("done") and used and not m.get("error"),
             f"{int(time.monotonic() - t)} s; tools {calls or 'none'}" + (f"; error {m.get('error')}" if m.get("error") else ""))
    except Exception as e:
        note("chat: a question to the Assistant", False, repr(e))
    finally:
        if cid:
            http(BASE + f"/api/v1/chats/{cid}", headers=h, method="DELETE")


async def main():
    for step in (code, settings, routes, origins):
        try:
            step()
        except Exception as e:
            note(step.__name__, False, repr(e))
    try:
        owner, tok = await owner_token()
    except Exception as e:
        note("accounts: the owner", False, repr(e))
        return
    for step in (assistant(owner), terminal(), page(owner, tok), chat(owner, tok)):
        try:
            await step
        except Exception as e:
            note("check", False, repr(e))


asyncio.run(main())
print("BSTAR-CHECK " + json.dumps(RES))
