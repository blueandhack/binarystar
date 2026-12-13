"""The chat page's References sheet (models/references/README.md), on the server side. Copied into
Open WebUI as utils/binarystar_references.py by patch.py, which also registers its routes. For a
signed-in user:

GET /api/binarystar/references                    the collections: id, name, kind, count, categories
                                                  (and nsfw_count, nsfw_categories), and nsfw: whether
                                                  this user may turn NSFW on (admins)
GET /api/binarystar/references/list/<collection>  its entries: id, name (n), category (c),
                                                  description (d), search text (s) and views (a); with
                                                  ?nsfw=1, for an admin, also the NSFW ones ("x": 1)
GET /api/binarystar/references/files/<collection>/t/<file>   a thumbnail (x/<file>: an NSFW one, admins)

NSFW (models/references/README.md, "NSFW"): the outfits references.json calls NSFW, and the poses
poses.json does (poses.py), are only for admins, only for a new picture: never applied to a picture
given to the image tool, an upload or an earlier picture, so no one's photo can be put in lingerie or
a sexual pose (adult_refusal, which the image tool asks before it does anything).

The references chosen in the sheet (brand/image-references.js, at most 3) ride on the Image feature of
the next message, features.image_generation.references = [{"c": collection, "id": entry, "v": view}],
beside the model pick, the size and the pose. The image tool (patched by patch.py) then adds their full
pictures after the pictures it is given, or uses them alone for a new picture, and runs the edit on
the everyday Qwen-Image 2.1, whatever is picked in the Image menu (reference_form).

models/pull.sh references writes the collections and thumbnails to $MODELS_DIR/binarystar/references,
mounted read-only at /binarystar-models. Full pictures are fetched the first time one is used,
only from the catalogs' two image hosts and without following redirects, and kept in Open
WebUI's data volume (cache/binarystar-references).
"""
import base64
import json
import mimetypes
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from open_webui.utils.auth import get_verified_user

router = APIRouter()
FOLDER = "/binarystar-models/references"
CACHE = "/app/backend/data/cache/binarystar-references"
HOSTS = {"pwimg.0vo.pro", "charadb-2fi.pages.dev", "raw.githubusercontent.com"}   # references.json "hosts"
NAME = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
FILE = re.compile(r"^[A-Za-z0-9_-]{1,100}\.(webp|jpg|jpeg|png)$")
TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
MAX_BYTES = 20 * 1024 * 1024
MAX_REFERENCES = 3
EVERYDAY = "binarystar-qwen-image-21:qwen-image-2.1"   # gateway/webui-models.py
_lists: dict = {}


def _read(name: str):
    path = os.path.join(FOLDER, name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _collections() -> list:
    try:
        return list(_read("index.json").get("collections") or [])
    except (OSError, ValueError, AttributeError):
        return []


def _items(collection: str) -> list:
    """A collection's entries, read again only when its file changes."""
    if not NAME.match(collection) or collection not in {c.get("id") for c in _collections()}:
        raise HTTPException(status_code=404)
    path = os.path.join(FOLDER, collection + ".json")
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        raise HTTPException(status_code=404)
    if _lists.get(collection, (None,))[0] != stamp:
        _lists[collection] = (stamp, _read(collection + ".json").get("items") or [])
    return _lists[collection][1]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _fetch(src: str, dest_stem: str) -> str:
    parts = urllib.parse.urlsplit(src)
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        raise HTTPException(status_code=404)
    req = urllib.request.Request(src, headers={"User-Agent": "binarystar-references"})
    try:
        with _opener.open(req, timeout=30) as r:
            kind = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if kind not in TYPES:
                raise HTTPException(status_code=502, detail="not a picture")
            data = r.read(MAX_BYTES + 1)
    except (urllib.error.URLError, OSError):
        raise HTTPException(status_code=502, detail="the picture's host did not answer")
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=502, detail="picture too large")
    os.makedirs(os.path.dirname(dest_stem), exist_ok=True)
    dest = dest_stem + TYPES[kind]
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest_stem))
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    return dest


def _is_admin(user) -> bool:
    return getattr(user, "role", None) == "admin"


def _entry(collection: str, item: str) -> dict | None:
    try:
        return next((e for e in _items(collection) if e.get("id") == item), None)
    except HTTPException:
        return None


def _is_picture(f) -> bool:
    if not isinstance(f, dict) or not f.get("url"):
        return False
    kind = str(f.get("content_type") or (f.get("meta") or {}).get("content_type") or "")
    return f.get("type") == "image" or (kind.startswith("image/") and kind != "image/svg+xml")


def uploaded_images(metadata: dict | None) -> list:
    """The pictures attached to this message (its uploads), as the image tool takes them."""
    message = (metadata or {}).get("user_message") or {}
    files = message.get("files") if isinstance(message, dict) and message.get("files") else (metadata or {}).get("files")
    return [f["url"] for f in files or [] if _is_picture(f)][:4]


def _message_text(metadata: dict | None) -> str:
    content = ((metadata or {}).get("user_message") or {}).get("content") or ""
    if isinstance(content, list):
        content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else ""


def _real_picture(url, metadata: dict | None):
    """url if it can be a real picture, in the form the image tool takes, else None. The chat model
    sees an upload but has no address for it, and sometimes makes one up (a file name, or an invented
    https:// address): only the chat's own files, data URLs, a web address the user wrote in the
    message, and a path on a terminal the chat uses can be real."""
    if not isinstance(url, str):
        return None
    if url.startswith("data:image/") or url.startswith("/api/v1/files/"):
        return url
    if url.startswith(("http://", "https://")):
        path = urllib.parse.urlsplit(url).path
        if path.startswith("/api/v1/files/"):
            return path            # this chat page's own file, by its full address
        return url if url in _message_text(metadata) else None
    if url.startswith("/"):
        return url if (metadata or {}).get("machine_id") else None
    return None


def given_images(image_urls, metadata: dict | None) -> list | None:
    """The pictures for the image tool: those the chat model passed that can be real (_real_picture),
    or else the message's uploads. With neither, what it passed is kept, so the tool's error tells it."""
    kept = [u for u in (_real_picture(x, metadata) for x in image_urls or []) if u]
    return kept or uploaded_images(metadata) or (list(image_urls) if image_urls else None)


def adult_refusal(metadata: dict | None, user, has_picture: bool) -> str | None:
    """Why this message's NSFW references or pose can't be used, or None when they can (or there are none)."""
    from open_webui.utils.binarystar_poses import is_nsfw_pose, requested_pose

    nsfw_refs = [r for r in _requested(metadata)
                 if (_entry(str(r.get("c", "")), str(r.get("id", ""))) or {}).get("x")]
    pose = requested_pose(metadata)
    if not nsfw_refs and not (pose and is_nsfw_pose(pose)):
        return None
    if not _is_admin(user):
        return "NSFW references and poses are for admins only."
    if has_picture:
        return ("NSFW references and poses only make new pictures: they are never applied to a picture given "
                "to the image tool (an upload or an earlier picture). Call the image tool again without a "
                "picture, describing the new picture to make.")
    return None


def _picture_path(collection: str, item: str, view: int) -> str:
    """A reference's full picture on disk: from the cache, or fetched once from its host."""
    if not NAME.match(item) or not isinstance(view, int) or not 0 <= view < 16:
        raise HTTPException(status_code=404)
    entry = next((e for e in _items(collection) if e.get("id") == item), None)
    if not entry or view >= len(entry.get("a") or []):
        raise HTTPException(status_code=404)
    stem = os.path.join(CACHE, collection, f"{item}_{view}")
    path = next((stem + ext for ext in set(TYPES.values()) if os.path.isfile(stem + ext)), None)
    return path or _fetch(entry["a"][view].get("o") or "", stem)


def _requested(metadata: dict | None) -> list:
    requested = ((metadata or {}).get("features") or {}).get("image_generation")
    refs = requested.get("references") if isinstance(requested, dict) else None
    if not isinstance(refs, list):
        return []
    return [r for r in refs if isinstance(r, dict)][:MAX_REFERENCES]


def _data_url(path: str) -> str:
    kind = mimetypes.guess_type(path)[0] or "image/png"
    with open(path, "rb") as f:
        return f"data:{kind};base64," + base64.b64encode(f.read()).decode()


class Refs(list):
    """The references' full pictures (data URLs), with each one's kind ("outfit", "pose", ...)."""
    kinds: list = []


async def reference_images(metadata: dict | None) -> list:
    """The full pictures of the references this message asks for, as data URLs (those it can get)."""
    kinds = {c.get("id"): c.get("kind") for c in _collections()}
    out, out_kinds = Refs(), []
    for r in _requested(metadata):
        try:
            path = await run_in_threadpool(_picture_path, str(r.get("c", "")), str(r.get("id", "")), r.get("v", 0))
            out.append(await run_in_threadpool(_data_url, path))
            out_kinds.append(kinds.get(str(r.get("c", ""))) or "")
        except HTTPException:
            continue
    out.kinds = out_kinds
    return out


def _split(refs) -> tuple:
    """(the references for the first edit, the pose reference for a second one or None). A pose reference
    with other references is applied on its own after them, like the Pose picker's mannequin: in one edit
    with an outfit it lost the arms and the turn of the head."""
    kinds = list(getattr(refs, "kinds", []) or [])
    pairs = list(zip(refs, kinds + [""] * (len(refs) - len(kinds))))
    others = [u for u, k in pairs if k != "pose"]
    poses = [u for u, k in pairs if k == "pose"]
    # Off for now: a plain edit with the atlas line drawing as picture 2 copied the mannequin's body
    # (tested 2026-12-12); the pose LoRA (poses.py) is the next thing to try for this step.
    return (list(refs), None)


NOTES = ("\n\n(References chosen in the + menu", "\n\n(Pose chosen in the + menu")
# A reference or pose placed in the message (brand/image-references.js) is a chip, saved in the message
# as <@ref:<collection>/<id>/<view>|<label>> or <@pose:<id>|<label>>.
CHIP = re.compile(r"<@(?:ref|pose):[^|>]*(?:\|([^>]*))?>")


def strip_notes(prompt: str) -> str:
    """The message without the notes the + menu adds for the chat model (brand/image-*.js). The older
    image path, for chats set to legacy function calling, sends the message itself as the prompt."""
    if not isinstance(prompt, str):
        return prompt
    for note in NOTES:
        prompt = prompt.split(note, 1)[0]
    return CHIP.sub(lambda m: (m.group(1) or "").strip(), prompt)


def strip_message_notes(messages) -> None:
    """Take the notes off the last user message too: on the older path the picture is made before the
    chat model answers, and a note telling it to call the image tool would only confuse it."""
    for message in reversed(messages if isinstance(messages, list) else []):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            message["content"] = strip_notes(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    part["text"] = strip_notes(part.get("text"))
        return


STYLE = ("\nKeep the art style of picture 1 (its line work, shading and colours) and draw everything taken "
         "from the other pictures in that same style, not as a photo pasted on.")
POSE_STEP = ("Put the character from picture 1 into the exact pose of the figure in picture 2: its body, arms, "
             "hands, legs, the turn of its head and the viewing angle. Keep the character of picture 1 unchanged: "
             "its face, its outfit, its art style and the background. Picture 2 is only a pose guide: do not copy "
             "its drawing style, its body or its lines.")


def reference_form(prompt: str, images: list, refs: list):
    """The edit with the references after the pictures given (four pictures at most), on the everyday model.
    With a picture given, the prompt asks for the references in its art style (outfits are photos)."""
    from open_webui.routers.images import EditImageForm

    first, _ = _split(refs)
    given = images[: 4 - len(first)]
    return EditImageForm(prompt=(prompt or "") + (STYLE if given else ""), image=given + first, model=EVERYDAY)


def reference_pose_form(image: str, refs: list):
    """The second edit, when a pose reference came with other references: the result into that pose."""
    from open_webui.routers.images import EditImageForm

    _, pose = _split(refs)
    return EditImageForm(prompt=POSE_STEP, image=[image, pose], model=EVERYDAY) if pose else None


@router.get("/api/binarystar/references")
async def references(user=Depends(get_verified_user)):
    admin = _is_admin(user)
    hide = ("nsfw_count", "nsfw_categories")
    return {"nsfw": admin,
            "collections": [c if admin else {k: v for k, v in c.items() if k not in hide} for c in _collections()]}


@router.get("/api/binarystar/references/list/{collection}")
async def reference_list(collection: str, nsfw: int = 0, user=Depends(get_verified_user)):
    items = await run_in_threadpool(_items, collection)
    with_nsfw = bool(nsfw) and _is_admin(user)
    # the full pictures' addresses stay on the server
    return {"items": [{**e, "a": [{"l": a.get("l", ""), "t": a["t"]} for a in e["a"]]}
                      for e in items if with_nsfw or not e.get("x")]}


@router.get("/api/binarystar/references/thumb/{collection}/{item}/{view}")
async def reference_thumb(collection: str, item: str, view: int, user=Depends(get_verified_user)):
    """A reference's thumbnail by its id, for the chips in the message box and the chat (brand/image-references.js)."""
    entry = await run_in_threadpool(_entry, collection, item)
    if not entry or (entry.get("x") and not _is_admin(user)) or not 0 <= view < len(entry.get("a") or []):
        raise HTTPException(status_code=404)
    path = os.path.realpath(os.path.join(FOLDER, entry["a"][view]["t"]))
    if not path.startswith(os.path.realpath(FOLDER) + os.sep) or not os.path.isfile(path):
        raise HTTPException(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=604800"})


@router.get("/api/binarystar/references/files/{collection}/{kind}/{file}")
async def reference_thumbnail(collection: str, kind: str, file: str, user=Depends(get_verified_user)):
    path = os.path.join(FOLDER, collection, kind, file)
    if (kind not in ("t", "x") or (kind == "x" and not _is_admin(user)) or not NAME.match(collection)
            or not FILE.match(file) or not os.path.isfile(path)):
        raise HTTPException(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=604800"})
