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

Only admins can use NSFW references and poses, for both new pictures and edits. The image tool
checks the server's catalogs (adult_refusal), independent of the switches in the browser.

The references chosen in the sheet (brand/image-references.js, at most 3) ride on the Image feature of
the next message, features.image_generation.references = [{"c": collection, "id": entry, "v": view}],
beside the model pick, the size and the pose. The image tool (patched by patch.py) then adds their full
pictures after the pictures it is given, or uses them alone for a new picture, and runs the edit on
the model picked in the Image menu, including any further pose edits (make_picture).

models/pull.sh references writes the collections and thumbnails to $MODELS_DIR/binarystar/references,
mounted read-only at /binarystar-models. Full pictures are fetched the first time one is used,
only from the catalogs' two image hosts and without following redirects, and kept in Open
WebUI's data volume (cache/binarystar-references).
"""
import base64
import collections
import hashlib
import io
import math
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
# The everyday edit drawn at a chosen size: a new picture from references only (make_picture).
SIZED = "binarystar-qwen-image-21-refs:qwen-image-2.1"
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
    # Top-level files can include uploads from earlier turns. Only use them
    # for clients that did not supply a current message at all.
    message = (metadata or {}).get("user_message")
    files = (message if isinstance(message, dict) else metadata or {}).get("files")
    return [f["url"] for f in files or [] if _is_picture(f)]


def attached_media(message, kind):
    """Only uploads on this turn. Saved files still go through WebUI's authenticated loader."""
    urls = []
    for item in message.get("files") or []:
        if not isinstance(item, dict):
            continue
        upload = item.get("file") if isinstance(item.get("file"), dict) else {}
        meta = item.get("meta") or upload.get("meta") or {}
        mime = item.get("content_type") or meta.get("content_type") or ""
        if item.get("type") != kind and not mime.startswith(kind + "/"):
            continue
        url = item.get("url") or ""
        file_id = item.get("id") or upload.get("id")
        if url.startswith("data:" + kind + "/"):
            urls.append(url)
        elif file_id:
            urls.append(f"/api/v1/files/{file_id}/content")
        elif url.startswith("/api/v1/files/"):
            urls.append(url)
    return urls


async def video_inputs(metadata, user, images, videos, audio):
    """Prefer the ordered attachments over a partial list guessed by the chat model."""
    message = (metadata or {}).get("user_message") or {}
    current = {**(metadata or {}), "files": []}
    pictures = attached_media(message, "image") or await given_images(images, current) or []
    video = ((metadata or {}).get("features") or {}).get("video_generation")
    if isinstance(video, dict) and video.get("references"):
        # Use the same server-side catalog and access checks as the Image tool.
        selection = {"features": {"image_generation": {"references": video["references"]}}}
        refusal = adult_refusal(selection, user)
        if refusal:
            raise ValueError(refusal)
        refs = await reference_images(selection)
        if len(refs) != len(_requested(selection)):
            raise ValueError("Could not load a selected video reference.")
        pictures = [*pictures, *refs]
    return pictures, attached_media(message, "video") or videos, attached_media(message, "audio") or audio


def _message_text(metadata: dict | None) -> str:
    content = ((metadata or {}).get("user_message") or {}).get("content") or ""
    if isinstance(content, list):
        content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else ""


FILE_ADDRESS = re.compile(r"^/api/v1/files/([0-9a-fA-F-]{36})/content$")
FILE_ID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
FILE_TAG = re.compile(r"<file [^>]*/>")


def _file_address(url) -> str | None:
    """A chat file's address, /api/v1/files/<id>/content, from that address (or a full one to it)
    or from the bare file id the chat page gives an upload; else None."""
    if not isinstance(url, str):
        return None
    if FILE_ID.match(url):
        return f"/api/v1/files/{url}/content"
    path = urllib.parse.urlsplit(url).path
    return path if FILE_ADDRESS.match(path) else None


def _address_picture_tag(match) -> str:
    """One <file .../> tag of Open WebUI's <attached_files> list, with a picture's url as its address."""
    tag = match.group(0)
    if 'type="image"' not in tag and 'content_type="image/' not in tag:
        return tag
    return re.sub(r'url="([^"]*)"', lambda m: f'url="{_file_address(m.group(1)) or m.group(1)}"', tag, count=1)


# A temporary chat's pictures reach the chat model as data, with no file id: the browser sends them
# so, and nothing about them is stored. Each gets a short name from its content, kept here in RAM
# (the newest PICTURE_NAMES), which the image tool turns back into the picture (_real_picture).
PICTURE_NAMES: "collections.OrderedDict[str, str]" = collections.OrderedDict()
PICTURE_NAMES_KEPT = 24
PICTURE_NAME = re.compile(r"picture-[0-9a-f]{16}")


def _picture_name(data_url: str) -> str:
    name = "picture-" + hashlib.sha256(data_url.encode()).hexdigest()[:16]
    PICTURE_NAMES[name] = data_url
    PICTURE_NAMES.move_to_end(name)
    while len(PICTURE_NAMES) > PICTURE_NAMES_KEPT:
        PICTURE_NAMES.popitem(last=False)
    return name


def label_pictures(messages) -> None:
    """Give the chat model each picture's address in the user's messages, as it gets them. It sees a
    picture but used to have no usable address for it: a saved chat sends an upload as its bare file
    id (also the url in the <attached_files> list written before the message), and a temporary chat
    sends the picture itself. So the model made one up for the image tool's image_urls (an https://
    address on some other site, a terminal path), or searched the terminal for the file. Each picture
    is now followed by [picture address: /api/v1/files/<id>/content], or [picture address:
    picture-<hash>] for one sent as data, and the list's url says the same. Runs again on a message
    already sent on, so a picture already labelled is left as it is."""
    for message in messages or []:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        if not isinstance(message.get("content"), list):
            continue
        parts, labelled = message["content"], []
        for i, part in enumerate(parts):
            if isinstance(part, dict) and part.get("type") == "text" and "<attached_files>" in str(part.get("text")):
                part = {**part, "text": FILE_TAG.sub(_address_picture_tag, part["text"])}
            labelled.append(part)
            if not isinstance(part, dict) or part.get("type") not in ("image_url", "input_image"):
                continue
            following = parts[i + 1] if i + 1 < len(parts) else None
            if isinstance(following, dict) and str(following.get("text", "")).startswith("[picture address:"):
                continue
            image = part.get("image_url")
            url = image.get("url") if isinstance(image, dict) else image
            address = _file_address(url)
            if not address and isinstance(url, str) and url.startswith("data:image/"):
                address = _picture_name(url)
            if address:
                labelled.append({"type": "text", "text": f"[picture address: {address}]"})
        message["content"] = labelled


def made_picture_parts(content) -> list:
    """The pictures a tool result says it made, as parts for the chat model only (input_image).

    The image tool's result gave each new picture as text, its address in a JSON list beside a
    dozen others, all named generated-image.png, while the user's uploads came as pictures. So
    asked to "go back to the one with the fox on the hill", the model often passed an upload it
    could see instead (3 in 12 replays, 2026-12-15). With these parts Open WebUI shows it each
    picture it made, after the tool results (convert_output_to_messages), and label_pictures
    writes the address beside it: 22 in 24, with the plain line above them that patch.py sets.
    Not shown in the page again."""
    try:
        result = json.loads(content) if isinstance(content, str) else None
    except ValueError:
        return []
    if not isinstance(result, dict) or result.get("status") != "success":
        return []
    parts = []
    for image in result.get("images") or []:
        if not isinstance(image, dict) or not str(image.get("content_type") or "image/").startswith("image/"):
            continue
        address = _file_address(image.get("url"))
        if address:
            parts.append({"type": "input_image", "image_url": address})
    return parts


HIDDEN_PICTURE = ("[A picture is here, but this model reads text only and cannot see it. To change it, pass "
                  "the address written next to it to the image tool.]")


def reads_pictures(model_info) -> bool:
    """False for a model the chat page marks as text only (webui-models.py sets its vision from
    llm/config's `in`); True for any other, and for a model the page knows nothing about."""
    meta = (model_info.model_dump() if hasattr(model_info, "model_dump") else model_info or {}).get("meta") or {}
    return bool((meta.get("capabilities") or {}).get("vision", True))


def hide_pictures(messages):
    """The messages for a text-only model: each picture swapped for a note (HIDDEN_PICTURE), its
    [picture address: ...] label kept. The page will not attach a picture to such a model, but a chat
    can switch to one after pictures were sent, and the engine then turned the whole request down
    (Halogen: "this server does not accept images"). With the note the model still answers, and can
    still pass the address to the image tool, which reads the picture on the server. A copy: the
    messages given stay as they are, for the next model in the chat."""
    messages = [dict(m) if isinstance(m, dict) else m for m in messages or []]
    label_pictures(messages)    # gives each copied message a new content list
    shown = []
    for message in messages or []:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list) or not any(
                isinstance(p, dict) and p.get("type") in ("image_url", "input_image") for p in content):
            shown.append(message)
            continue
        parts = [{"type": "text", "text": HIDDEN_PICTURE}
                 if isinstance(p, dict) and p.get("type") in ("image_url", "input_image") else p
                 for p in content]
        if all(isinstance(p, dict) and set(p) == {"type", "text"} and p["type"] == "text" for p in parts):
            parts = "\n".join(p["text"] for p in parts)    # plain text, which every engine takes
        shown.append({**message, "content": parts})
    return shown


ANY_FILE_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


async def _chat_file(file_id: str) -> str | None:
    """The address of file_id if this chat page holds it (saved, or a temporary chat's in RAM), else
    None. Who may use it is checked by the edit itself (images.load_url_image), as for any address."""
    from open_webui.models.files import Files

    try:
        item = await Files.get_file_by_id(file_id)
    except Exception:
        return None
    return f"/api/v1/files/{item.id}/content" if item else None


async def _real_picture(url, metadata: dict | None):
    """url if it can be a real picture, in the form the image tool takes, else None.

    The chat model gets each picture's file id and address, and mostly passes one of them. Sometimes
    it wraps the right id in something it made up: a site (https://<invented>/proxy-att/..._<id>) or a
    path on the terminal (/home/user/attachments/<id>, /home/user/<id>.jpg). So an address with the id
    of a file this page holds in it is that file, whatever is around the id. Otherwise only a data
    URL, a web address the user wrote in the message, and a path on a terminal the chat uses can be
    real."""
    if not isinstance(url, str):
        return None
    if url.startswith("data:image/"):
        return url
    named = PICTURE_NAME.search(url)
    if named:
        return PICTURE_NAMES.get(named.group(0))       # a temporary chat's picture, by its name
    if url.startswith(("http://", "https://")) and url in _message_text(metadata):
        path = urllib.parse.urlsplit(url).path
        match = ANY_FILE_ID.search(path) if path.startswith("/api/v1/files/") else None
        return (await _chat_file(match.group(0))) if match else url
    match = ANY_FILE_ID.search(url)
    if match:
        return await _chat_file(match.group(0).lower())
    if url.startswith("/") and not url.startswith("/api/"):
        return url if (metadata or {}).get("machine_id") else None
    return None


NO_PICTURE = ("No picture in this chat has that address. Pass the address written beside the picture as "
              "[picture address: ...], or the url a tool gave for one it made; for a picture attached to this "
              "message, leave image_urls out.")


# A chip's words as the chat model reads them (chips_for_model, brand/image-chips.js): the new message's
# "[reference 1: outfit "..."]" and "[the chosen pose "..."]", an earlier one's "[Outfit · ...]", or the
# chip itself. The model sometimes passes one as a picture's address; the tool adds the references itself.
CHIP_WORDS = re.compile(r'^\s*(?:<@(?:ref|pose):|\[?\s*(?:reference \d+\s*:|the chosen pose\b|[^\[\]<>/:]{1,40} · ))', re.I)


def is_chip(url) -> bool:
    return isinstance(url, str) and bool(CHIP_WORDS.match(url))


async def given_images(image_urls, metadata: dict | None) -> list | None:
    """The pictures for the image tool: those the chat model passed that can be real (_real_picture),
    or else the message's uploads. With neither, the tool answers with NO_PICTURE, so the model can
    try again, rather than drawing a new picture or sending the image model a broken address. A chip's
    words passed as an address are left out first, as no picture given: the references they name come
    with the edit anyway (reference_images), so the model needn't try again."""
    image_urls = [u for u in image_urls or [] if not is_chip(u)]
    kept = [u for u in [await _real_picture(x, metadata) for x in image_urls or []] if u]
    if kept or not image_urls:
        return kept or uploaded_images(metadata) or None
    uploads = uploaded_images(metadata)
    if not uploads:
        raise ValueError(NO_PICTURE)
    return uploads


def adult_refusal(metadata: dict | None, user) -> str | None:
    """Refuse NSFW references and poses for non-admins."""
    if _is_admin(user):
        return None

    from open_webui.utils.binarystar_poses import is_nsfw_pose, requested_pose

    nsfw_refs = any((_entry(str(r.get("c", "")), str(r.get("id", ""))) or {}).get("x")
                    for r in _requested(metadata))
    pose = requested_pose(metadata)
    if nsfw_refs or (pose and is_nsfw_pose(pose)):
        return "NSFW references and poses are for admins only."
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
    """The references' full pictures (data URLs), with each one's kind ("outfit", "pose", ...), and the
    size chosen in the + menu (a WxH it allows) or None."""
    kinds: list = []
    size = None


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
    if out:
        from open_webui.utils.images.connections import get_requested_image_size

        out.size = get_requested_image_size(metadata)
    return out


def _split(refs) -> tuple:
    """(the references for the first edit, the pose reference for a second one or None). A pose reference
    with other references is applied on its own after them, like the Pose picker's mannequin: in one edit
    with an outfit it lost the arms and the turn of the head. The second edit is the Pose picker's transfer
    (poses.py): a plain edit with the atlas drawing as picture 2 copied the mannequin's body instead."""
    kinds = list(getattr(refs, "kinds", []) or [])
    pairs = list(zip(refs, kinds + [""] * (len(refs) - len(kinds))))
    others = [u for u, k in pairs if k != "pose"]
    poses = [u for u, k in pairs if k == "pose"]
    return (others, poses[0]) if others and poses else (list(refs), None)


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


CHIP_ID = re.compile(r"<@((?:ref|pose):[^|>]*)(?:\|([^>]*))?>")   # brand/image-chips.js's CHIP


def _words(text) -> str:
    """A chip's label as plain words: brand/image-chips.js's clean()."""
    return re.sub(r"\s+", " ", re.sub(r"[|<>\n]", " ", str(text or ""))).strip()[:90]


def _map_text(content, fn):
    if isinstance(content, str):
        return fn(content)
    if isinstance(content, list):
        return [{**p, "text": fn(p.get("text") or "")} if isinstance(p, dict) and p.get("type") == "text" else p
                for p in content]
    return content


def chips_for_model(messages, metadata: dict | None) -> None:
    """The + menu's chips (<@ref:...|label>, <@pose:...|label>) in the conversation the chat model gets.

    Open WebUI sends only the new message and rebuilds the conversation from the stored chat, where
    each message stays as typed (it is what the chat shows). So brand/image-chips.js sends what each
    chip of the new message stands for, and the note for the chat model, as
    features.image_generation.chips = {labels: {chip id: words}, note}, and this writes them into the
    model's copy only: the new message's chips become those words (a chip without any, nothing) with
    the note after it, and every earlier message's chips their names in brackets, as the page did
    when it still sent the whole conversation."""
    if not isinstance(messages, list):
        return
    features = (metadata or {}).get("features") or {}
    image = features.get("image_generation") or features.get("video_generation")
    chips = image.get("chips") if isinstance(image, dict) else None
    chips = chips if isinstance(chips, dict) else {}
    labels = chips.get("labels") if isinstance(chips.get("labels"), dict) else {}
    note = chips.get("note") if isinstance(chips.get("note"), str) else ""
    last = next((m for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user"), None)
    as_words = lambda t: CHIP_ID.sub(lambda m: f"[{_words(m.group(2) or m.group(1))}]", t)
    as_labels = lambda t: CHIP_ID.sub(lambda m: str(labels.get(m.group(1)) or ""), t)
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        if message is last and (labels or note):
            content = _map_text(message.get("content"), as_labels)
            if isinstance(content, str):
                content += note
            elif isinstance(content, list) and note.strip():
                content = [*content, {"type": "text", "text": note.strip()}]
            message["content"] = content
        else:
            message["content"] = _map_text(message.get("content"), as_words)


STYLE = ("\nKeep the art style of picture 1 (its line work, shading and colours) and draw everything taken "
         "from the other pictures in that same style, not as a photo pasted on.")


# Models whose engine answers a named tool_choice with an error (Mistral 5 Nano on Halogen: its Loom
# program takes only "auto"). They get the one tool and a note instead, which they followed 24 of 24 times.
AUTO_TOOLS_ONLY = {"nemochonk-nano-95b"}


def _asked_for(form_data: dict, name: str) -> dict:
    """form_data with only the tool `name`, and a note to call it at the end of the last user message."""
    button = "Video" if name == "generate_video" else "Image"
    note = (f"[The person pressed the {button} button for this message: call {name} now, with a prompt made "
            "from it. Do not answer in text first.]")
    messages = list(form_data.get("messages") or [])
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            content = messages[i].get("content") or ""
            messages[i] = {**messages[i], "content": [*content, {"type": "text", "text": note}]
                           if isinstance(content, list) else f"{content}\n\n{note}"}
            break
    tools = [spec for spec in form_data["tools"] if (spec.get("function") or {}).get("name") == name]
    return {**form_data, "messages": messages, "tools": tools}


def picture_request(form_data: dict, metadata: dict) -> dict:
    """Request the single selected Image or Video tool on this turn's first model call.

    With automatic tool choice, a chat model can describe an imaginary file and
    stop. Keep the original payload for the answer after the tool runs. Open
    WebUI still handles approvals, tool execution and the selected model.
    """
    features = metadata.get("features") or {}
    if bool(features.get("image_generation")) == bool(features.get("video_generation")):
        return form_data
    name = "generate_video" if features.get("video_generation") else "generate_image"
    if (metadata.get("assistant_message_id") or metadata.get("task")
            or form_data.get("tool_choice") not in (None, "auto")
            or form_data.get("response_format") not in (None, {"type": "text"})):
        return form_data
    # Only request the built-in tool after WebUI's capability and permission
    # checks. An API client or another tool can supply the same function name.
    tool = (metadata.get("tools") or {}).get(name)
    if not tool or tool.get("type") != "builtin":
        return form_data
    if not any((spec.get("function") or {}).get("name") == name
               for spec in form_data.get("tools") or []):
        return form_data
    if form_data.get("model") in AUTO_TOOLS_ONLY:
        return _asked_for(form_data, name)
    return {**form_data, "tool_choice": {"type": "function", "function": {"name": name}}}


def sd_edit_mask(data, files, masked_image, redraw):
    """An sd-server mask is white where WebUI's RGBA picture is transparent.

    For basic img2img the mask also selects the first upload as init_image.
    The prompt extension clears the duplicate reference and sets the strength.
    """
    from PIL import Image, ImageOps
    from open_webui.utils.images.connections import BINARYSTAR_IMAGE_SIZES

    if redraw:
        if len(files) != 1:
            raise HTTPException(status_code=400, detail="Attach exactly one picture for this model.")
        if "<sd_cpp_extra_args>" in data["prompt"]:
            raise HTTPException(status_code=400, detail="Remove custom sampler options from the edit prompt.")
        data["prompt"] += ' <sd_cpp_extra_args>{"ref_images":[],"strength":0.65}</sd_cpp_extra_args>'
        if data.get("size") not in BINARYSTAR_IMAGE_SIZES:
            # Stay inside the measured one-megapixel budget even for a large phone photo.
            with Image.open(io.BytesIO(files[0][1][1].getvalue())) as source:
                ratio = source.width / source.height

            def distance(size):
                w, h = map(int, size.split("x"))
                return abs(math.log(w / h / ratio))

            data["size"] = min(BINARYSTAR_IMAGE_SIZES, key=distance)

    png = io.BytesIO()
    if masked_image:
        with Image.open(io.BytesIO(base64.b64decode(masked_image.split(",", 1)[1]))) as masked:
            ImageOps.invert(masked.getchannel("A")).save(png, format="PNG")
    else:
        Image.new("L", (64, 64), 255).save(png, format="PNG")
    png.seek(0)
    files.append(("mask", ("mask.png", png, "image/png")))


def separate_edits(message):
    """Read the user's instruction before the chat model rewrites it as a drawing prompt."""
    if isinstance(message, dict):
        message = _message_text(message)
    return bool(re.search(r"\bone[ -](?:by[ -]one|at a time)\b|\b(?:separately|individually)\b|逐[张張]|一[张張]一[张張]",
                          strip_notes(message or ""), re.I))


async def make_picture(request, user, metadata, *, model, prompt, images, refs, pose, size=None, edit_size=None,
                       separate=False):
    """Limit inputs per render. Keep small compositions together and run batches in upload order."""
    first, atlas_pose = _split(refs)
    redraw = (model or "").split(":")[-1] in ("z-image-turbo", "chroma-uncanny")
    if redraw and (pose or atlas_pose or len(first) > 1 or (images and first)):
        raise ValueError("This model cannot edit with multiple pictures or transfer a pose. Choose Qwen or Ideogram.")

    # Each batch member gets its own copy of the request and the same references.
    # Complete all its pose passes before starting the next picture on the GPU.
    batch = len(images) > 1 and (separate or redraw or (pose and not first) or len(images) + len(first) > 4)
    groups = ([image] for image in images) if batch else [images]
    results = []
    for sources in groups:
        results.extend(await _make_one(request, user, metadata, model=model, prompt=prompt, images=sources,
                                       first=first, ref_size=getattr(refs, "size", None), atlas_pose=atlas_pose,
                                       pose=pose, size=size, edit_size=edit_size))
    return results


async def _make_one(request, user, metadata, *, model, prompt, images, first, ref_size, atlas_pose, pose, size, edit_size):
    """Keep an explicit pick through every pass, with WebUI's strict access and capability checks."""
    from open_webui.routers.images import CreateImageForm, EditImageForm, image_edits, image_generations
    from open_webui.utils.binarystar_poses import pose_form
    from open_webui.utils.images.connections import resolve_image_model

    editor = None if model in (EVERYDAY, "qwen-image-2.1") else model
    job = dict(request=request, user=user, metadata=metadata, strict=True)
    if first:
        if images:
            ref_size = None
        form = EditImageForm(prompt=prompt + (STYLE if images else ""), image=images + first,
                             model=editor or (SIZED if ref_size else EVERYDAY), size=ref_size)
        result = await image_edits(form_data=form, **job)
    elif images:
        if pose:
            return await image_edits(form_data=pose_form(pose, images[0], editor), **job)
        form = EditImageForm(prompt=prompt, image=images, size=edit_size, model=model)
        return await image_edits(form_data=form, **job)
    else:
        if pose and model:
            # Avoid making a first picture if the chosen model cannot do the second pass.
            await resolve_image_model(request, user, "image_edit", model, strict=True)
        form = CreateImageForm(prompt=prompt, size=size, model=model)
        result = await image_generations(form_data=form, **job)

    for transfer in (atlas_pose, pose):
        if transfer and result:
            form = pose_form(transfer, result[0]["url"], editor)
            result = await image_edits(form_data=form, **job)
    return result


def is_hidden_connection(model: dict) -> bool:
    """A connection no one picks in the Image menu: the pose transfer, and the references at a size."""
    from open_webui.utils.binarystar_poses import is_pose_connection

    return is_pose_connection(model) or model.get("connection_id") == SIZED.split(":")[0]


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
