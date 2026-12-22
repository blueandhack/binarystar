#!/usr/bin/env python3
"""Does the Assistant still work with this Open WebUI and this Open Terminal? On pollux:

  python3 gateway/assistant-check.py            # each check, one line, ok or FAILED and why
  python3 gateway/assistant-check.py --chat     # also one real question to the Assistant (make assistant-check)
  python3 gateway/assistant-check.py --json     # for host/autoupdate.py's probes

Binary Star reaches into Open WebUI in many places: its own Python modules (gateway/open-webui), the
settings and the Assistant model gateway/webui-models.py writes, the tool servers, the approvals'
judge, the brand scripts on the page. An upgrade of Open WebUI or Open Terminal can move any of them
while every container still says healthy. So an upgrade (the hub's Upgrade and Deploy buttons,
host/upgrades.py, and the nightly updates, host/autoupdate.py) runs this before and after: a check
that passed before and fails after for 10 minutes rolls the upgrade back. The checks:

  code      every name Binary Star's code imports from Open WebUI is still there, and each call to one
            still fits its signature (read from the code: gateway/open-webui/*.py and webui-models.py)
  settings  every setting webui-models.py writes is one Open WebUI still reads (a renamed one would be
            ignored without a word, the approvals' judge among them)
  routes    the routes Binary Star adds to Open WebUI answer
  assistant the Assistant model has its tools and prompt; Open WebUI's own MCP client lists the
            Assistant's and the lab's tools, as in a chat; the assistant and approvals services answer;
            the Morning brief, Weekly review and Evening wrap-up are scheduled
  terminal  Open Terminal takes its key, has every route Open WebUI and the approvals call, runs a command
  page      the chat page in a browser (a throwaway one from the playwright image, on the gateway's own
            network, removed after): every brand script loads without an error, Overview and Snap a
            letter are in the sidebar, and a tool call shows by its readable name (brand/tool-names.js)
  chat      (--chat) a question the Assistant answers with its own tool: how many unread emails

The page and chat checks make one chat each, as the owner, and delete it. Nothing else changes. The
last result is kept in gateway/state/assistant-check.json.
"""
import ast
import json
import os
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
STATE = HERE / "state" / "assistant-check.json"
IMAGE = "binarystar/playwright"


def sh(*cmd, inp=None, timeout=120):
    try:
        r = subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout} s"


def sources():
    files = {f"open-webui/{p.name}": p.read_text() for p in sorted((HERE / "open-webui").glob("[a-z]*.py"))}
    wm = (HERE / "webui-models.py").read_text()
    keys = set(re.findall(r'settings\["([^"{}]+)"\]', wm))
    for node in ast.parse(wm).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == "INSIDE":
                files["webui-models.py (INSIDE)"] = ast.literal_eval(node.value)
            elif node.targets[0].id == "SETTINGS" and isinstance(node.value, ast.Dict):
                keys |= {k.value for k in node.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    routes = sorted({(m.upper(), p) for f in (HERE / "open-webui").glob("[a-z]*.py")
                     for m, p in re.findall(r'@router\.(get|post|put|delete)\(\s*["\']([^"\']+)', f.read_text())})
    terminal = sorted(set(re.findall(r'f"\{TERMINAL\}(/[a-z/_]+)"', (HERE / "approvals.py").read_text())))
    return {"files": files, "settings": sorted(keys), "routes": routes, "terminal_paths": terminal}


def start_browser():
    """A throwaway Playwright server on open-webui's network; (name, ws url) or (None, why)."""
    rc, out, _ = sh("docker", "inspect", "open-webui", "--format", "{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}")
    nets = out.split()
    if rc or not nets:
        return None, "open-webui isn't running"
    name = f"bstar-check-browser-{os.getpid()}"
    rc, _, err = sh("docker", "run", "-d", "--rm", "--name", name, "--network", nets[0], "--init", "--ipc", "private",
                    "--shm-size", "512m", "--memory", "2g", IMAGE, "node", "/opt/playwright/node_modules/playwright/cli.js",
                    "run-server", "--port", "3000", "--host", "0.0.0.0")
    if rc:
        return None, f"couldn't start a browser: {err.strip()[-200:]}"
    for _ in range(30):
        if "Listening" in sh("docker", "logs", name)[1]:
            return name, f"ws://{name}:3000/"
        time.sleep(1)
    sh("docker", "rm", "-f", name)
    return None, "the browser didn't start in 30 s"


def check(browser=True, chat=False):
    data = sources()
    name, ws, results = None, None, []
    if browser:
        name, ws = start_browser()
        if not name:
            results.append({"check": "page: the chat page", "ok": False, "why": ws})
            ws = None
    data.update(browser=ws, chat=chat)
    try:
        rc, out, err = sh("docker", "exec", "-i", "-w", "/app/backend", "open-webui", "sh", "-c",
                          'WEBUI_SECRET_KEY="${WEBUI_SECRET_KEY:-$(cat .webui_secret_key)}" PYTHONPATH=/app/backend '
                          'exec python3 -c "$1"', "sh", (HERE / "assistant-check-inside.py").read_text(),
                          inp=json.dumps(data), timeout=600 if chat else 300)
    finally:
        if name:
            sh("docker", "rm", "-f", name)
    line = next((l for l in out.splitlines() if l.startswith("BSTAR-CHECK ")), None)
    if not line:
        return results + [{"check": "the check itself", "ok": False,
                           "why": f"open-webui gave no answer (exit {rc}): {(err or out).strip()[-300:]}"}]
    return results + json.loads(line[len("BSTAR-CHECK "):])


def main():
    args = sys.argv[1:]
    res = check(browser="--no-browser" not in args, chat="--chat" in args)
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"time": int(time.time()), "results": res}, indent=1))
    except OSError:
        pass
    if "--json" in args:
        print(json.dumps(res))
    else:
        shown = [r for r in res if not r.get("quiet")]
        for r in res:
            if r.get("quiet") and not r["ok"] and not r["check"].startswith("terminal route: "):
                print(f"note    {r['check']}: {r['why']}")
        for r in shown:
            if r["check"].startswith("terminal route: "):
                continue
            print(f"{'ok    ' if r['ok'] else 'FAILED'}  {r['check']}: {r['why']}")
        routes = [r for r in res if r["check"].startswith("terminal route: ")]
        if routes:
            lost = [r["check"][16:] for r in routes if not r["ok"] and not r.get("quiet")]
            absent = [r["check"][16:] for r in routes if not r["ok"] and r.get("quiet")]
            print(f"{'FAILED' if lost else 'ok    '}  terminal routes: {sum(r['ok'] for r in routes)} of {len(routes)} there"
                  + (f"; the approvals' gone: {', '.join(lost)}" if lost else "")
                  + (f"; named in Open WebUI's code but never in this Open Terminal: {', '.join(absent)}" if absent else ""))
        bad = sum(not r["ok"] for r in shown)
        print(f"\n{len(shown) - bad} of {len(shown)} passed" + ("" if not bad else ": an Open WebUI or Open Terminal upgrade that breaks one that passed before is rolled back"))
    sys.exit(1 if any(not r["ok"] and not r.get("quiet") for r in res) else 0)


if __name__ == "__main__":
    main()
