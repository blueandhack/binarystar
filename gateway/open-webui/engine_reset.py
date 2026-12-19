"""A picture model whose engine broke while loaded: unload it, then make the picture again once.

llama-swap's picture models (sd-server: Qwen Rapid, Z-Image Turbo, UnCanny Chroma) can break while
they stay loaded. On 2026-12-19 Qwen Rapid NSFW, loaded for hours, answered every request within a
second with a 500 ("VAE encode failed" for an edit, "prompt encoding failed" for a new picture),
while a fresh copy of the same model worked. llama-swap checks only that a model answers /v1/models,
which a broken copy still does, so it stayed loaded, and every edit failed, until another model
pushed it out of memory or it sat unused for its ttl.

So when a picture or an edit through a llama-swap /v1 connection (gateway/webui-models.py) fails with
the engine's 500, this unloads that model (POST /api/models/unload/<id>) and runs the job once more,
which loads a fresh copy: about a minute more than a picture usually takes. A model is reset at most
once in RESET_EVERY seconds, so one that is broken on disk fails at the second try instead of loading
over and over. ComfyUI's models and the videos aren't covered: their errors come another way.

Copied into Open WebUI as utils/binarystar_engine_reset.py by patch.py, which wraps image_generations,
image_edits and resolve_image_model in routers/images.py, inside progress.py's job (one job, one end line).
"""
import contextvars
import functools
import logging
import re
import time
from urllib.parse import quote

import aiohttp
from fastapi import HTTPException

log = logging.getLogger(__name__)

RESET_EVERY = 10 * 60
ENGINE_ERROR = re.compile(r"\b500 Internal Server Error\b")
SEEN = contextvars.ContextVar("binarystar_engine_reset_seen", default=None)  # the job's {connection, model}
_reset = {}   # model -> time.monotonic() of its last reset here


def resolving(resolve):
    """Wrap resolve_image_model: the job running learns its connection and model."""
    @functools.wraps(resolve)
    async def run(*args, **kwargs):
        connection, model = await resolve(*args, **kwargs)
        seen = SEEN.get()
        if seen is not None and "model" not in seen:
            seen.update(connection=connection or {}, model=model)
        return connection, model
    return run


def _base(connection):
    """llama-swap's address for a connection to its /v1, else None (ComfyUI, the videos container)."""
    url = (connection.get("url") or "").rstrip("/")
    if connection.get("type") == "openai" and url.endswith(":8080/v1"):
        return url[: -len("/v1")]
    return None


async def _unload(base, connection, model):
    headers = dict((connection.get("config") or {}).get("headers") or {})
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
        async with session.post(f"{base}/api/models/unload/{quote(model, safe='')}", headers=headers) as r:
            return r.status


def resetting(fn):
    """Wrap image_generations or image_edits: an engine's 500 unloads the model, then one more try."""
    @functools.wraps(fn)
    async def run(*args, **kwargs):
        form = kwargs.get("form_data", args[1] if len(args) > 1 else None)
        # image_edits loads the pictures into form_data and may add to the prompt: retry with the original.
        spare = form.model_copy(deep=True) if hasattr(form, "model_copy") else None
        seen = {}
        token = SEEN.set(seen)
        try:
            return await fn(*args, **kwargs)
        except HTTPException as e:
            connection, model = seen.get("connection") or {}, seen.get("model")
            base = _base(connection)
            now = time.monotonic()
            if (spare is None or not model or not base or not ENGINE_ERROR.search(str(e.detail))
                    or now - _reset.get(model, -RESET_EVERY) < RESET_EVERY):
                raise
            _reset[model] = now
            try:
                status = await _unload(base, connection, model)
            except Exception as unload_error:
                log.warning("engine reset: could not unload %s: %s", model, unload_error)
                raise e
            log.warning("engine reset: %s failed (%s); unloaded it (HTTP %s), trying once more", model, e.detail, status)
            if "form_data" in kwargs:
                kwargs["form_data"] = spare
            else:
                args = (args[0], spare, *args[2:])
            return await fn(*args, **kwargs)
        finally:
            SEEN.reset(token)
    return run
