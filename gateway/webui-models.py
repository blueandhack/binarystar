#!/usr/bin/env python3
"""Give every model in Open WebUI a plain name, a one-line description and its box's icon.

Open WebUI lists models by their API ids (qwen4-35b-a3b, ...), which say little. The names and
descriptions live in the llama-swap configs (llm/config/*.yaml: name, description), so this reads
them from both boxes' llama-swap, adds the box's mark (assets/logo/model-icons) and saves them in
Open WebUI as its own model settings, through Open WebUI's own code inside its container. The
API ids do not change. Run on pollux after changing a name or adding a model:

    make webui-models

Models only the gateway knows (cluster) are described here. The embedding model is hidden from
the chat menu; apps still reach it through the API.

It also turns on web search through the searxng container (gateway/compose.yaml), unless a search
engine was already chosen in the admin page (Admin -> Settings -> Web Search).
"""
import base64, json, os, pathlib, subprocess, sys, urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
ICONS = REPO / "assets" / "logo" / "model-icons"
BOXES = {"castor": f"http://{os.environ.get('CASTOR_LINK_IP', 'castor')}:8080",
         "pollux": "http://127.0.0.1:8080"}
EXTRA = [{"id": "cluster", "box": "cluster", "name": "Cluster: one huge model on both boxes",
          "description": "Answers only while cluster mode is on (README, Phase 3): Qwen3.5 397B or MiniMax "
                         "REAP 139B across both boxes. Slow (~14 tok/s for the 397B)."}]
HIDDEN = {"qwen3-embedding-0.6b"}
# The chat menu's order: the usual first choice first. The hub lists models in the same order (hub/hub.py, ORDER).
ORDER = ["qwen4-35b-a3b", "qwen3.8-flash-next", "qwen3.8-flash-next-1m", "qwen3-coder-next", "qwen3.6-35b-a3b", "gpt-oss-120b",
         "qwen4-35b", "qwen3.8-flash-next-uncensored", "minimax-m2.5", "cluster", "qwen3-embedding-0.6b"]
DEFAULT = "qwen4-35b-a3b"      # for new chats, unless a default was already chosen in the admin page
WEB_SEARCH = {"web.search.enable": True, "web.search.engine": "searxng",
              "web.search.searxng_query_url": "http://searxng:8080/search?q=<query>"}

# Runs inside the open-webui container, reading the list from stdin.
INSIDE = r'''
import asyncio, json, sys
from open_webui.models.models import Models, ModelForm
from open_webui.models.users import Users
from open_webui.models.config import Config

async def main():
    req = json.load(sys.stdin)
    data = req["models"]
    owner = await Users.get_super_admin_user() or await Users.get_first_user()
    if not owner:
        sys.exit("open-webui has no users yet: sign up first, then run this again")
    for m in data:
        current = await Models.get_model_by_id(m["id"])
        meta = dict((current.meta.model_dump() if current else {}) or {})
        meta.update(description=m["description"], profile_image_url=m["icon"])
        if not current and m.get("hidden"):
            meta["hidden"] = True                      # kept on later updates; change it in the admin page
        form = ModelForm(id=m["id"], base_model_id=None, name=m["name"], meta=meta,
                         params=current.params.model_dump() if current else {},
                         access_grants=[{"principal_type": "user", "principal_id": "*", "permission": "read"}])
        if current:
            await Models.update_model_by_id(m["id"], form, user_id=owner.id)
        else:
            await Models.insert_new_model(form, owner.id)
        print(f"  {m['id']:<22} {m['name']}{'  (hidden from chat)' if m.get('hidden') else ''}")
    ids = {m["id"] for m in data}
    settings = {"ui.model_order_list": [i for i in req["order"] if i in ids] + sorted(ids - set(req["order"]))}
    if not await Config.get("ui.default_models"):
        settings["ui.default_models"] = req["default"]
    if not await Config.get("web.search.engine"):
        settings.update(req["web_search"])
    await Config.upsert(settings)
    print("  order:", ", ".join(settings["ui.model_order_list"]))
    if "ui.default_models" in settings:
        print("  default for new chats:", req["default"])
    if "web.search.engine" in settings:
        print("  web search: on, through searxng")

asyncio.run(main())
'''


def icon(box):
    return "data:image/png;base64," + base64.b64encode((ICONS / f"{box}.png").read_bytes()).decode()


def main():
    models = []
    for box, base in BOXES.items():
        try:
            with urllib.request.urlopen(f"{base}/v1/models", timeout=10) as r:
                data = json.load(r)["data"]
        except Exception as e:
            print(f"  {box}: no answer from llama-swap ({e}); its models keep their current names", file=sys.stderr)
            continue
        for m in data:
            models.append({"id": m["id"], "box": box, "name": m.get("name") or m["id"],
                           "description": m.get("description") or ""})
    models += EXTRA
    for m in models:
        m["icon"] = icon(m["box"])
        m["hidden"] = m["id"] in HIDDEN
    print(f"open-webui: naming {len(models)} models")
    # Open WebUI's code needs its secret key: from .env (WEBUI_SECRET_KEY), or else the file its start
    # script made in the container.
    subprocess.run(["docker", "exec", "-i", "-w", "/app/backend", "open-webui", "sh", "-c",
                    'WEBUI_SECRET_KEY="${WEBUI_SECRET_KEY:-$(cat .webui_secret_key)}" exec python3 -c "$1"', "sh", INSIDE],
                   input=json.dumps({"models": models, "order": ORDER, "default": DEFAULT, "web_search": WEB_SEARCH}).encode(), check=True)


if __name__ == "__main__":
    main()
