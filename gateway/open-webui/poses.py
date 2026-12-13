"""The chat page's Pose picker (models/poses/README.md), on the server side. Copied into Open WebUI as
utils/binarystar_poses.py by patch.py, which also wires it in.

GET /api/binarystar/poses, for a signed-in user: the poses there are, {"groups": [...], "poses":
[{"id", "name", "group"}, ...], "nsfw": whether this user may turn NSFW on (admins)} (empty when the
box has none drawn); with ?nsfw=1, for an admin, also the NSFW poses ("nsfw": true).
GET /api/binarystar/poses/<id>.webp: a pose's small picture, for the picker (brand/image-pose.js);
an NSFW pose's only for an admin.

An NSFW pose is only for admins and only for a new picture: references.adult_refusal, which the image
tool asks first, refuses it for a picture given to the tool.

The pose chosen in the + menu rides on the Image feature of each message, features.image_generation
= {..., "pose": "<id>"}, beside the model pick and the size. The image tool then turns the picture
into one in that pose (pose_form): an edit of a picture given to it, or, for a new picture, the
picture it has just made. The transfer is the binarystar-qwen-image-21-pose connection
(gateway/webui-models.py): picture 1 is the pose's grey mannequin, picture 2 the character.

The pictures are drawn by models/pull.sh poses into $MODELS_DIR/binarystar/poses, mounted read-only
at /binarystar-models (its parent, so a fresh drawing shows without a restart).
"""
import base64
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


def requested_pose(metadata: dict | None) -> str | None:
    """The pose this message asks for, if it is one the box has."""
    requested = ((metadata or {}).get("features") or {}).get("image_generation")
    pose = requested.get("pose") if isinstance(requested, dict) else None
    if isinstance(pose, str) and POSE_ID.match(pose) and os.path.isfile(_picture(pose)):
        return pose
    return None


def pose_form(pose: str, image: str):
    """The edit that puts the character in <image> into the pose: the pose's mannequin first."""
    from open_webui.routers.images import EditImageForm
    from open_webui.utils.images.connections import get_image_model_ref

    with open(_picture(pose), "rb") as f:
        mannequin = "data:image/png;base64," + base64.b64encode(f.read()).decode()
    # The workflow carries its own prompt (the transfer's), so this one is not used.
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
