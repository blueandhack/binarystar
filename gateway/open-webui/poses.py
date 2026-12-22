"""The chat page's Pose picker (models/poses/README.md), on the server side. Copied into Open WebUI as
utils/binarystar_poses.py by patch.py, which also wires it in.

GET /api/binarystar/poses, for a signed-in user: the poses there are, {"groups": [...], "poses":
[{"id", "name", "group"}, ...], "nsfw": whether this user may turn NSFW on (admins)} (empty when the
box has none drawn); with ?nsfw=1, for an admin, also the NSFW poses ("nsfw": true).
GET /api/binarystar/poses/<id>.webp: a pose's small picture, for the picker (brand/image-pose.js);
an NSFW pose's only for an admin.

references.adult_refusal checks admin access to NSFW poses for both new pictures and edits.

The pose chosen in the + menu rides on the Image feature of each message, features.image_generation
= {..., "pose": "<id>"}, beside the model pick and the size. The image tool then turns the picture
into one in that pose (pose_form): an edit of a picture given to it, or, for a new picture, the
picture it has just made. Qwen-Image 2.1 has a dedicated pose workflow. Other models get an
ordinary edit with the character first and the mannequin as a pose reference.

The pictures are drawn by models/pull.sh poses into $MODELS_DIR/binarystar/poses, mounted read-only
at /binarystar-models (its parent, so a fresh drawing shows without a restart).

Making a pose: GET /api/binarystar/pose-studio is the pose editor (pose-editor.html, copied beside
this file as binarystar_pose_editor.html), VNCCS Pose Studio's 3D viewer with its posing on, whose
files GET /api/binarystar/pose-studio/files/<path> serves from the poses folder's studio/ (put there by
pull.sh); GET /api/binarystar/poses/<id>.json is a library pose to start from. A pose made there
comes as "pose": "made" with "pose_image": its picture as a PNG data URL, drawn like the library's,
and is used like one: for everyone, on a given picture or a new one.
"""
import base64
import binascii
import io
import json
import os
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from open_webui.utils.auth import get_verified_user

router = APIRouter()
FOLDER = "/binarystar-models/poses"
CONNECTION_ID = "binarystar-qwen-image-21-pose"
MODEL_ID = "qwen-image-2.1"
POSE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
STUDIO = os.path.join(FOLDER, "studio")
EDITOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "binarystar_pose_editor.html")
MADE = "made"
PNG = "data:image/png;base64,"
STUDIO_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
                ".png": "image/png", ".gz": "application/octet-stream", ".css": "text/css"}


_cache: dict = {}


def _index() -> dict:
    """The poses drawn, read again only when index.json changes."""
    path = os.path.join(FOLDER, "index.json")
    try:
        stamp = os.stat(path).st_mtime_ns
        if _cache.get("stamp") != stamp:
            with open(path) as f:
                index = json.load(f)
            _cache.update(stamp=stamp, index={"groups": list(index.get("groups") or []),
                                              "poses": list(index.get("poses") or [])})
        return _cache["index"]
    except (OSError, ValueError, AttributeError):
        return {"groups": [], "poses": []}


def is_nsfw_pose(pose: str) -> bool:
    return any(p.get("id") == pose and p.get("nsfw") for p in _index()["poses"])


def _is_admin(user) -> bool:
    return getattr(user, "role", None) == "admin"


def _picture(pose: str) -> str:
    return os.path.join(FOLDER, f"{pose}.png")


def _made_picture(data) -> str | None:
    """A made pose's picture, if it is a PNG of a sensible size (the editor sends 1024x1024)."""
    if not isinstance(data, str) or not data.startswith(PNG) or len(data) > 8_000_000:
        return None
    try:
        raw = base64.b64decode(data[len(PNG):], validate=True)
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as image:
            if image.format != "PNG" or not (256 <= image.width <= 2048 and 256 <= image.height <= 2048):
                return None
            image.verify()
    except (binascii.Error, ValueError, OSError):
        return None
    return data


def requested_pose(metadata: dict | None) -> str | None:
    """The pose this message asks for, if it is one the box has (its id), or a made one (its picture)."""
    requested = ((metadata or {}).get("features") or {}).get("image_generation")
    pose = requested.get("pose") if isinstance(requested, dict) else None
    if pose == MADE:
        return _made_picture(requested.get("pose_image"))
    if isinstance(pose, str) and POSE_ID.match(pose) and os.path.isfile(_picture(pose)):
        return pose
    return None


def pose_form(pose: str, image: str, model: str | None):
    """A library pose, a made pose or a pose reference. None selects the dedicated 2.1 workflow."""
    from open_webui.routers.images import EditImageForm
    from open_webui.utils.images.connections import get_image_model_ref

    if pose.startswith("data:image/"):
        mannequin = pose
    else:
        with open(_picture(pose), "rb") as f:
            mannequin = PNG + base64.b64encode(f.read()).decode()
    if model:
        # General editors use the first picture as their canvas. Only the pose LoRA expects it second.
        return EditImageForm(model=model, image=[image, mannequin], prompt=(
            "Change the pose of the character in picture 1 to match the body position in picture 2. "
            "Keep the character's identity, exact outfit, art style and background from picture 1. "
            "Use picture 2 only for the pose. Do not draw the mannequin or remove any clothing."
        ))
    return EditImageForm(prompt="pose", image=[mannequin, image],
                         model=get_image_model_ref(CONNECTION_ID, MODEL_ID))


def is_pose_connection(model: dict) -> bool:
    return model.get("connection_id") == CONNECTION_ID


@router.get("/api/binarystar/poses")
async def poses(nsfw: int = 0, user=Depends(get_verified_user)):
    index, admin = _index(), _is_admin(user)
    shown = [p for p in index["poses"] if not p.get("nsfw") or (nsfw and admin)]
    return {"groups": [g for g in index["groups"] if any(p.get("group") == g for p in shown)],
            "poses": shown, "nsfw": admin}


@router.get("/api/binarystar/poses/{pose}.webp")
async def pose_thumbnail(pose: str, user=Depends(get_verified_user)):
    path = os.path.join(FOLDER, f"{pose}.webp")
    if not POSE_ID.match(pose) or not os.path.isfile(path) or (is_nsfw_pose(pose) and not _is_admin(user)):
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/binarystar/poses/{pose}.json")
async def pose_file(pose: str, user=Depends(get_verified_user)):
    """A library pose, for the editor to start from."""
    path = os.path.join(FOLDER, "json", f"{pose}.json")
    if not POSE_ID.match(pose) or not os.path.isfile(path) or (is_nsfw_pose(pose) and not _is_admin(user)):
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="application/json", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/binarystar/pose-studio")
async def pose_editor(user=Depends(get_verified_user)):
    if not os.path.isdir(STUDIO):
        raise HTTPException(status_code=404, detail="No pose editor on this box yet (models/pull.sh poses).")
    return FileResponse(EDITOR, media_type="text/html", headers={"Cache-Control": "no-cache"})


@router.get("/api/binarystar/pose-studio/files/{rel:path}")
async def pose_studio_file(rel: str, user=Depends(get_verified_user)):
    """VNCCS Pose Studio's viewer, body and three.js, as pull.sh keeps them (a pinned version)."""
    root = os.path.realpath(STUDIO)
    path = os.path.realpath(os.path.join(root, rel))
    kind = STUDIO_TYPES.get(os.path.splitext(path)[1])
    if not kind or not path.startswith(root + os.sep) or not os.path.isfile(path):
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "private, max-age=86400"})
