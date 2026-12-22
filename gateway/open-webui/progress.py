"""How far along a picture, a video or a song is, and when it will be done (brand/progress.js draws it).

A picture takes 20 s to a minute on pollux, a video minutes; Open WebUI shows only "Creating image",
or nothing at all for the image tool, until it is done. This follows each job while it runs:

- ComfyUI's websocket sends each sampling step (utils/images/comfyui.py).
- gateway/videos.py passes on sd-server's stage and step, read where Open WebUI checks a video job
  (routers/videos.py).
- sd-server's pictures say nothing until they are done: only the time so far, and the estimate.
- A song (music.py) has two passes: its music tokens, then the diffusion model's 15 steps. The first
  ends the sampling; the second is part of the rest.

Time left. While it samples: the time per step so far, times the steps left, plus how long the rest
(decoding, saving) took the last few times for the same model and size (never under a second: the
first picture after Open WebUI starts got its last step message late, only once the picture was
saved). Before the first step (the model loading, the prompt being read): the usual total for the
same model and size, less the time so far; past the usual wait before the first step (a model that
had to load first), no number until the steps start, so the percent stops at that wait's share. Both
come from the last five jobs of that kind, kept in DATA_DIR/binarystar-timings.json; with none yet,
the time left shows once the steps start. The percent is the time so far over the time so far plus
the time left, so it never goes back.

The chat gets two status lines per job, at its start ("Making the video") and its end ("Video made by
LTX-2.5 in 2 min 3 s"). Open WebUI keeps every status line in the chat, so the running numbers are not
status lines: GET /api/binarystar/progress gives them, and brand/progress.js asks for them each second while
a job's line is on the page. Copied into Open WebUI as utils/binarystar_progress.py by patch.py.

Which model made it. The model Open WebUI picks for a job (the one asked for in the + menu, else the
admin's default) is read as it resolves it (named), by its name in the + menu (the connection's
model_names, gateway/webui-models.py). The end line names it, and the file the job saves keeps it
in its metadata, as data.binarystar_model (labelled), for the picture viewer and the video player
to show. A temporary chat's files keep no metadata (private_chats.py), so there only the line has it.
"""
import contextvars
import functools
import json
import logging
import statistics
import time
import uuid

from open_webui.env import DATA_DIR

log = logging.getLogger(__name__)

# The chat a picture or video is for: (event emitter, user id, message id). Set by the image and video
# tools and the older image path (watch); read when a job starts (timed).
CHAT = contextvars.ContextVar("binarystar_progress_chat", default=None)
JOB = contextvars.ContextVar("binarystar_progress_job", default=None)
JOBS = {}               # the running jobs: id -> Job
FILE = DATA_DIR / "binarystar-timings.json"
KEEP = 5                # earlier jobs remembered per kind
REST = {"picture": 4, "edit": 4, "video": 15, "song": 40}   # what follows sampling, until a job of that kind has run
SHORTEST = 1.0          # a shorter rest is a late step message (a busy event loop), not a real one
# The start lines are matched word for word by brand/progress.js. {by} is " by <model>", or nothing.
WORDS = {"picture": ("Making the picture", "Picture made{by} in {t}", "The picture stopped after {t}{on}"),
         "edit": ("Changing the picture", "Picture changed{by} in {t}", "The change stopped after {t}{on}"),
         "video": ("Making the video", "Video made{by} in {t}", "The video stopped after {t}{on}"),
         "song": ("Making the song", "Song made{by} in {t}", "The song stopped after {t}{on}")}
# The end line of the second and later job of a kind in one reply counts them all, timed from the first's
# start: "4 pictures made by Qwen-Image 2.1 in 1 min 20 s", not only the last picture's 18 s.
SEVERAL = {"picture": "{n} pictures made{by} in {t}", "edit": "{n} pictures changed{by} in {t}",
           "video": "{n} videos made{by} in {t}", "song": "{n} songs made{by} in {t}"}
DONE = {}               # (message id, kind) -> (jobs done, the first one's start), the newest few replies

try:
    TIMINGS = json.loads(FILE.read_text())
except (OSError, ValueError):
    TIMINGS = {}


def watch(emitter, user, message_id):
    """Report the pictures and videos made from here on to this chat message."""
    uid = user.get("id") if isinstance(user, dict) else getattr(user, "id", None)
    if emitter and uid:
        CHAT.set((emitter, uid, message_id))


def duration(s):
    s = round(s)
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60} s" if s % 60 else f"{s // 60} min"


class Job:
    def __init__(self, kind, key, chat):
        self.id, self.kind, self.key = uuid.uuid4().hex[:12], kind, key
        self.emit, self.user, self.message = chat
        self.start = time.monotonic()
        self.stage = "starting"           # starting, sampling, animating, finishing
        self.step = self.steps = 0
        self.first = None                 # (time, step) when the first step of this pass was seen
        self.seen = None                  # when the latest step was seen
        self.sampled = None               # when the first pass of sampling ended
        self.stepped = None               # when the first step of all was seen
        self.shown = 0                    # the highest percent given, so it never goes back
        self.model = None                 # the model's name, once Open WebUI has picked it (named)

    def update(self, stage, done=None, total=None):
        now = time.monotonic()
        if stage == "sampling" and total:
            if total != self.steps or (done or 0) < self.step:     # a new pass
                self.first, self.step = None, 0
            self.steps = total
            if done and done > self.step:
                self.step, self.seen = done, now
                if self.first is None:
                    self.first = (now, done)
                    self.stepped = self.stepped or now
            if done and done >= total:
                self.stage, self.sampled = "finishing", self.sampled or now
            else:
                self.stage = "sampling"
        elif stage == "finishing" and self.stage != "finishing":
            self.stage, self.sampled = "finishing", self.sampled or now

    def usual(self, part):
        seen = [s for s in (TIMINGS.get(self.key) or {}).get(part) or [] if part != "rest" or s >= SHORTEST]
        return statistics.median(seen) if seen else None

    def view(self):
        now = time.monotonic()
        elapsed = now - self.start
        total, rest, before = self.usual("total"), self.usual("rest"), self.usual("before")
        left = None
        if self.stage == "sampling" and self.sampled is not None and rest is not None:
            left = rest - (now - self.sampled)            # a later pass: part of the rest
        elif self.stage == "sampling" and self.first and self.step > self.first[1]:
            per = (self.seen - self.first[0]) / (self.step - self.first[1])
            sampling = per * (self.steps - self.step) - (now - self.seen)
            if sampling > 0:        # past it, the steps are slower than so far: no number to give
                left = sampling + (REST[self.kind] if rest is None else rest)
        elif self.stage == "finishing":
            left = (REST[self.kind] if rest is None else rest) - (now - self.sampled)
        elif total is not None and before is not None:
            if elapsed < before:            # past the usual wait (a model loading): no number to give
                left = before - elapsed + max(0.0, total - before)
        elif total is not None:
            left = total - elapsed
        if left is not None and left < 1:
            left = None                                   # past the estimate: no number to give
        if left is not None:
            self.shown = max(self.shown, min(99, int(100 * elapsed / (elapsed + left))))
        return {"id": self.id, "kind": self.kind, "message": self.message, "stage": self.stage,
                "step": self.step, "steps": self.steps, "elapsed": round(elapsed),
                "left": None if left is None else round(left),
                "percent": self.shown if left is not None or self.shown else None}

    def words(self, which, elapsed, n=1):
        m = self.model
        text = SEVERAL[self.kind] if which == 1 and n > 1 else WORDS[self.kind][which]
        return text.format(t=duration(elapsed), n=n, by=f" by {m}" if m else "", on=f" ({m})" if m else "")

    def done(self):
        """How many jobs of this kind this reply has finished, this one included, and since when."""
        if not self.message:
            return 1, self.start
        n, first = DONE.pop((self.message, self.kind), (0, self.start))
        DONE[(self.message, self.kind)] = (n + 1, first)
        while len(DONE) > 64:
            DONE.pop(next(iter(DONE)))
        return n + 1, first

    async def say(self, description, done):
        try:
            await self.emit({"type": "status", "data": {"action": "binarystar_progress",
                                                        "description": description, "done": done}})
        except Exception as e:
            log.debug(f"progress status: {e}")

    def remember(self):
        end = time.monotonic()
        entry = TIMINGS.setdefault(self.key, {})
        entry["total"] = (entry.get("total") or [])[-(KEEP - 1):] + [round(end - self.start, 1)]
        if self.stepped is not None:
            entry["before"] = (entry.get("before") or [])[-(KEEP - 1):] + [round(self.stepped - self.start, 1)]
        if self.sampled is not None and end - self.sampled >= SHORTEST:
            entry["rest"] = (entry.get("rest") or [])[-(KEEP - 1):] + [round(end - self.sampled, 1)]
        try:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(TIMINGS, indent=1, sort_keys=True))
            tmp.replace(FILE)
        except OSError as e:
            log.warning(f"progress: could not keep the timings: {e}")


def timed(kind, key_of):
    """Wrap Open WebUI's image_generations, image_edits or video_generations: a call made for a chat
    (watch) becomes a job, with a status line at its start and its end."""
    def wrap(fn):
        @functools.wraps(fn)
        async def run(*args, **kwargs):
            chat = CHAT.get()
            if chat is None or JOB.get() is not None:
                return await fn(*args, **kwargs)
            job = Job(kind, f"{kind}:{key_of(kwargs.get('form_data'))}", chat)
            JOBS[job.id] = job
            token = JOB.set(job)
            await job.say(WORDS[kind][0], False)
            try:
                out = await fn(*args, **kwargs)
            except BaseException:
                await job.say(job.words(2, time.monotonic() - job.start), True)
                raise
            else:
                job.remember()
                n, first = job.done()
                await job.say(job.words(1, time.monotonic() - (first if n > 1 else job.start), n), True)
                return out
            finally:
                JOB.reset(token)
                JOBS.pop(job.id, None)
        return run
    return wrap


def named(resolve):
    """Wrap Open WebUI's resolve_image_model or resolve_video_model: the running job learns the name
    of the model it runs on. The first pick of a job stands (an edit inside it doesn't rename it)."""
    @functools.wraps(resolve)
    async def run(*args, **kwargs):
        connection, model = await resolve(*args, **kwargs)
        job = JOB.get()
        if job and job.model is None:
            connection = connection or {}
            names = (connection.get("config") or {}).get("model_names") or {}
            job.model = names.get(model) or model or connection.get("name") or connection.get("id")
        return connection, model
    return run


def labelled(upload):
    """Wrap Open WebUI's upload_image (pictures and videos both go through it): a file saved during a
    job keeps the model's name in its metadata."""
    if getattr(upload, "binarystar_labelled", False):
        return upload

    @functools.wraps(upload)
    async def run(request, image_data, content_type, metadata, *args, **kwargs):
        job = JOB.get()
        if job and job.model and isinstance(metadata, dict):
            metadata = {**metadata, "binarystar_model": job.model}
        return await upload(request, image_data, content_type, metadata, *args, **kwargs)
    run.binarystar_labelled = True
    return run


def picture_key(form):
    return f"{getattr(form, 'model', None) or 'default'}:{getattr(form, 'size', None) or 'default'}"


def edit_key(form):
    return f"{getattr(form, 'model', None) or 'default'}"


def video_key(form):
    return f"{picture_key(form)}:{getattr(form, 'seconds', None) or 'default'}s"


def sampling_step(done, total):
    """ComfyUI's sampler finished step *done* of *total*."""
    job = JOB.get()
    if job:
        job.update("sampling", done, total)


def video_job(job_json):
    """A video job as gateway/videos.py describes it: its stage, and the step while it samples."""
    job = JOB.get()
    if job and isinstance(job_json, dict):
        stage = job_json.get("stage")
        if stage == "sampling":
            job.update("sampling", job_json.get("step"), job_json.get("steps"))
        elif stage == "animating":
            # ComfyUI's history reports completion without intermediate steps.
            job.stage = "animating"
        elif stage in ("vae_decode", "audio_decode", "encoding"):
            job.update("finishing")


def router():
    from fastapi import APIRouter, Depends

    from open_webui.utils.auth import get_verified_user

    r = APIRouter()

    @r.get("/api/binarystar/progress")
    async def progress(user=Depends(get_verified_user)):
        return {"jobs": [j.view() for j in list(JOBS.values()) if j.user == user.id]}

    return r
