"""Songs on the chat page: ACE Music V1 Flash on ComfyUI (pollux), as a built-in tool, generate_music.

Open WebUI makes pictures and videos but no music. This adds a tool to the chat models that call tools
natively: given a style, the lyrics (none for instrumental music), a title and a length, it runs the
workflow in gateway/comfyui/ace-music.json on the ace-music model (llm/config/pollux.yaml), reached
through llama-swap's /upstream/ace-music, which loads it as for any request. The song is an MP3 saved
as a file of the chat message, like a made video, and shown with the music player
(brand/music-player.js): Open WebUI's reply shows a file of type "video" as a <video>, which plays an
MP3 too, and the player takes those whose name ends in .mp3. patch.py copies this file into Open
WebUI as utils/binarystar_music.py, the workflow beside it, and offers the tool (utils/tools.py) to
admins and to users with the Video permission: a song takes pollux for minutes, as a video does.

The workflow is Comfy-Org's template (audio_ace_music_flash.json): the language model writes a plan
and a score from the style and lyrics, then the music's tokens, which the diffusion model turns into
sound in 15 steps. It takes about 1.25 times the song's length (a 4-minute song about 5 minutes).
The music tokens and the 15 steps are the job's progress (progress.py); the plan and score before
them are the usual wait. Songs are 10 s to 4 min (LONGEST): the decoder's memory grows with the
length (docs/pages/knowledge/ace-music.md).

ACE Music's licence asks for an "ACE Music" link (acemusic.ai) where people make or play music: the
player shows it under each song.
"""
import asyncio
import json
import logging
import os
import random
import re
import uuid
from pathlib import Path
from typing import Optional

import aiohttp

log = logging.getLogger(__name__)

URL = os.environ.get("MUSIC_COMFYUI_URL", "http://host.docker.internal:8080/upstream/ace-music")
WORKFLOW = Path(__file__).with_name("binarystar_music.json")
NAME = "ACE Music"                  # the model's name on status lines and in the player
SHORTEST, LONGEST, USUAL = 10, 240, 120   # seconds
MOST_TEXT = 4096                    # the style and lyrics together, ACE's limit
TIMEOUT = 20 * 60                   # seconds: a 4-minute song takes about 5, a cold load adds one
# The workflow's nodes this fills: the plan and score (6) and the music tokens (7) both read the
# style, lyrics, length and seed; the sampler (10) the seed; the saver (13) the file's name.
PLAN, ENCODE, SAMPLER, SAVE = "6", "7", "10", "13"
PROGRESS_NODES = {ENCODE, SAMPLER}  # the music tokens, then the 15 steps


def offered() -> bool:
    return bool(URL)


def clean_title(title: str) -> str:
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title or "").strip(" .")
    return re.sub(r"\s+", " ", title)[:80] or "Song"


def workflow(style: str, lyrics: str, seconds: int, seed: int) -> dict:
    graph = json.loads(WORKFLOW.read_text())
    for node in (PLAN, ENCODE):
        graph[node]["inputs"].update({"caption": style, "lyrics": lyrics, "duration": seconds, "seed": seed})
    graph[SAMPLER]["inputs"]["seed"] = seed
    graph[SAVE]["inputs"]["filename_prefix"] = f"songs/{uuid.uuid4().hex[:12]}"
    return graph


async def run(graph: dict, progress) -> bytes:
    """Queue *graph* on ComfyUI, follow it on its websocket, and return the MP3 it saved."""
    async with asyncio.timeout(TIMEOUT), aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=None, sock_connect=30)) as session:
        return await _run(session, graph, progress)


async def _run(session, graph, progress):
    client = uuid.uuid4().hex
    ws_url = URL.replace("http://", "ws://").replace("https://", "wss://")
    async with session.ws_connect(f"{ws_url}/ws?clientId={client}") as ws:
        async with session.post(f"{URL}/prompt", json={"prompt": graph, "client_id": client}) as r:
            body = await r.json(content_type=None)
            if r.status >= 400:
                error = (body or {}).get("error") or {}
                raise Exception(f"ComfyUI refused the song: {error.get('message') or r.status}")
        prompt = body["prompt_id"]
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                m = json.loads(msg.data)
                data = m.get("data") or {}
                if data.get("prompt_id") not in (None, prompt):
                    continue
                if m.get("type") == "progress" and str(data.get("node")) in PROGRESS_NODES:
                    progress(data.get("value"), data.get("max"))
                elif m.get("type") == "executing" and data.get("node") is None:
                    break
                elif m.get("type") == "execution_error":
                    raise Exception(f"ACE Music failed in {data.get('node_type')}: "
                                    f"{str(data.get('exception_message', '')).strip()[:300]}")
                elif m.get("type") == "execution_interrupted":
                    raise Exception("The song was stopped on pollux")
            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                raise Exception("ComfyUI closed the connection while making the song")

    async with session.get(f"{URL}/history/{prompt}") as r:
        history = (await r.json(content_type=None)).get(prompt) or {}
    status = history.get("status") or {}
    if status.get("status_str") == "error":
        error = next((d for kind, d in status.get("messages", []) if kind == "execution_error"), {})
        raise Exception(f"ACE Music failed: {str(error.get('exception_message', '')).strip()[:300]}")
    saved = [a for o in (history.get("outputs") or {}).values() for a in o.get("audio") or []]
    if not saved:
        raise Exception("ACE Music saved no song")
    a = saved[0]
    params = {"filename": a["filename"], "subfolder": a.get("subfolder", ""), "type": a.get("type", "output")}
    async with session.get(f"{URL}/view", params=params) as r:
        r.raise_for_status()
        return await r.read()


async def make_song(request, user, form_data: dict):
    """One song as a job of progress.py (timed): the file Open WebUI saved for it."""
    from open_webui.routers.images import upload_image   # the labelled one (progress.py)
    from open_webui.utils import binarystar_progress as progress

    job = progress.JOB.get()
    if job and job.model is None:
        job.model = NAME
    graph = workflow(form_data["style"], form_data["lyrics"], form_data["seconds"], random.randrange(2**31))
    data = await run(graph, progress.sampling_step)
    _, file = await upload_image(
        request, data, "audio/mpeg",
        {"model": "ace-music", "title": form_data["title"], "style": form_data["style"],
         "lyrics": form_data["lyrics"], "seconds": form_data["seconds"]},
        user, name=form_data["title"])
    return file


def song_key(form_data):
    return f"ace-music:{(form_data or {}).get('seconds', USUAL) // 30 * 30}s"


async def generate_music(
    style: str = "",
    lyrics: str = "",
    title: str = "",
    seconds: Optional[int] = None,
    __request__=None,
    __user__: dict = None,
    __event_emitter__: callable = None,
    __chat_id__: str = None,
    __message_id__: str = None,
    __metadata__: dict = None,
) -> str:
    """
    Make a song, or instrumental music, with ACE Music, and show it in the chat with a player. Use it
    only when the user asks for music: a song, a jingle, a melody, a soundtrack. It takes about 1.25
    times the song's length.

    :param style: The sound, in English (always give it): genre, mood, tempo in BPM, key, the singer (male or female voice, its language) or "no vocals", the instruments and the production. For example "Upbeat indie pop, 118 BPM, 4/4, C major, warm female English vocals, jangly guitars, punchy drums, catchy chorus".
    :param lyrics: The words to sing, in any language, each section headed by a tag on its own line: [Verse], [Chorus], [Bridge], [Outro]. Empty for instrumental music.
    :param title: The song's title, a few words.
    :param seconds: The length in seconds, 10 to 240; a full song with verses and choruses is 120 to 240. Default 120.
    :return: Whether the song was made; it is already shown in the chat.
    """
    from open_webui.models.chats import Chats
    from open_webui.models.users import UserModel
    from open_webui.utils import binarystar_progress as progress
    from open_webui.utils.chat_id import is_saved_chat_id

    style, lyrics = (style or "").strip(), (lyrics or "").strip()
    if not style:
        return json.dumps({"error": "Give style: the song's genre, mood, tempo, voice and instruments. "
                                    "Call generate_music again with it."})
    if len(style) + len(lyrics) > MOST_TEXT:
        return json.dumps({"error": f"The style and lyrics are {len(style) + len(lyrics)} characters; "
                                    f"ACE Music takes at most {MOST_TEXT}. Shorten them and call again."})
    try:
        seconds = int(seconds) if seconds else USUAL
    except (TypeError, ValueError):
        seconds = USUAL
    seconds = max(SHORTEST, min(LONGEST, seconds))
    form = {"style": style, "lyrics": lyrics, "title": clean_title(title), "seconds": seconds}

    try:
        user = UserModel(**__user__) if __user__ else None
        progress.watch(__event_emitter__, __user__, __message_id__)
        file = await progress.timed("song", song_key)(make_song)(__request__, user, form_data=form)
        files = [{"type": "video", **file}]
        if is_saved_chat_id(__chat_id__) and __message_id__:
            saved = await Chats.add_message_files_by_id_and_message_id(__chat_id__, __message_id__, files)
            if saved is not None:
                files = saved
        if __event_emitter__:
            await __event_emitter__({"type": "chat:message:files", "data": {"files": files}})
        return json.dumps({
            "status": "success",
            "message": "The song is already in the chat with a player above your reply. Do not link or "
                       "repeat it: say in a sentence or two what was made, and give the lyrics if it has any.",
            "title": form["title"], "seconds": seconds,
        }, ensure_ascii=False)
    except Exception as e:
        log.exception(f"generate_music: {e}")
        return json.dumps({"error": str(getattr(e, "detail", None) or e)}, ensure_ascii=False)
