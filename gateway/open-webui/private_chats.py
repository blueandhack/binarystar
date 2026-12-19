"""Binary Star: a temporary chat leaves nothing on disk.

Copied into Open WebUI as open_webui/utils/private_chats.py by gateway/open-webui/patch.py, which
also wires it in. Open WebUI already keeps a temporary chat's messages only in the browser, but the
pictures, videos and audio made in one are saved like any other file: a row in webui.db with the
prompt, and the file in data/uploads, kept for good. Here:

- main.py sets TEMPORARY_CHAT_REQUEST to the chat's id for the request of a temporary chat (and
  every task it starts).
- Files made during such a request (upload_file_handler with process=False: generated pictures,
  videos and audio, code-interpreter plots) go to RAM_DIR, a tmpfs, and to the in-memory table
  below instead of webui.db, each under the chat that made it. If RAM_DIR is not a tmpfs, saving
  fails instead of writing to disk.
- They stay while their chat is open: the tab showing it checks in every two minutes
  (brand/temporary-chat.js, POST /api/binarystar/temporary-chats), and each check-in keeps the
  chat's files IDLE seconds more. Leaving the chat (New Chat, another chat, closing the tab) tells
  the route at once, and the files go; if that word is lost (a crash, a phone asleep), they go
  IDLE after the last check-in. Until a chat's first check-in, TTL applies instead, so a page
  without the script still loses them only an hour on. None outlives MAX_AGE from when it was made.
  A sweep every minute deletes what is due; a restart of the container deletes everything; the
  "Clear temporary files" button under each reply (clear_button.py calls clear()) deletes a
  person's files at once. Open WebUI runs one worker process here; with more, each would keep its
  own table.
- Save Chat keeps them: it sends the whole chat to POST /api/v1/chats/new, and keep_saved() (patched
  in there) moves each of the person's files the chat names from RAM to Open WebUI's storage and
  database under the same id, so the saved chat's links still work, and links it to the chat like a
  picture made in a saved chat. Only that row holds no prompt (meta is name, type and size).
- Open WebUI's table of who owns which temporary chat is written to disk (Owners, by a hash of the
  chat's id, with no content), so an open chat goes on after a restart instead of answering
  "Temporary chat expired or unavailable". Its pictures don't: they were in RAM.
- The read-aloud and voice-input caches (also tmpfs, gateway/compose.yaml) belong to no one chat:
  each file goes TTL after it last changed, at a restart, or with the same button.
- The Files table looks here first, so showing, downloading and editing those files still work.
- A temporary chat gets only the built-in tools in TEMPORARY_CHAT_TOOLS, which read or make things
  without saving them. The others write something that lasts (a note, a memory, a calendar event,
  an automation, a skill...), and a tool a new Open WebUI adds stays out until it is listed here.
- A temporary chat's follow-ups, title and tags are written from what was said (task_messages), as for
  a saved chat: not from the request as the chat model got it, with its hidden memory recall, tool
  calls and the + menu's notes, which led the suggestions away to other chats' topics.
- A temporary chat's attachments never reach the server as files: the page reads a document's text
  in the browser and sends it with each message (a files item of type "text"), and a picture inline
  in the message. But a model with native tool calling gets no attached text in its prompt (Open
  WebUI's is_file_context_enabled): it is to read attachments with its file tools, which look them
  up in the database, where these never are. So the model never saw a temporary chat's documents.
  patch.py now puts them in the prompt whole (inline_attachments), as Open WebUI does for a model
  without native tools; nothing is stored or indexed.
- A temporary chat never uses a machine (the open-terminal container), even one picked in the chat
  box: patch.py drops it from the request, so the model gets no terminal tools and the chat's
  pictures are not copied there.
"""
import contextvars
import hashlib
import json
import logging
import mimetypes
import os
import re
import threading
import time
import uuid

log = logging.getLogger(__name__)

TEMPORARY_CHAT_REQUEST = contextvars.ContextVar('binarystar_temporary_chat_request', default='')  # the chat's id
RAM_DIR = os.environ.get('TEMPORARY_CHAT_FILES_DIR', '/app/backend/data/temporary-chats')
TTL = int(os.environ.get('TEMPORARY_CHAT_TTL', 60 * 60))            # seconds, until the first check-in
IDLE = int(os.environ.get('TEMPORARY_CHAT_IDLE', 30 * 60))          # seconds after the last check-in
MAX_AGE = int(os.environ.get('TEMPORARY_CHAT_MAX_AGE', 12 * 60 * 60))  # seconds after a file was made
SWEEP_EVERY = 60
OWNERS_FILE = os.path.join(os.environ.get('DATA_DIR', '/app/backend/data'), 'binarystar-temporary-chat-owners.json')
OWNER_TTL = 24 * 60 * 60 + 60                                      # utils/chat.py's TEMPORARY_CHAT_TTL, and a minute
CHAT_ID_PREFIXES = ('temporary:', 'local:')                         # open_webui/utils/chat_id.py
AUDIO_CACHES = ('/app/backend/data/cache/audio/speech', '/app/backend/data/cache/audio/transcriptions')

# Built-in tools (open_webui/tools/builtin.py) that save nothing. Left out on purpose: update_memory,
# manage_note, manage_calendar_event, manage_automation, manage_task, write_todos, notify,
# send_message, delegate_task, timer, kb_exec, run_program, create_skill, update_skill_files,
# create_tool, manage_model.
TEMPORARY_CHAT_TOOLS = {
    'get_current_timestamp', 'render_visualization', 'ask_user',
    'list_chat_files', 'query_chat_files', 'grep_chat_files', 'view_file', 'display_file',
    'list_knowledge', 'query_knowledge_files', 'grep_knowledge_files', 'search_knowledge_files',
    'query_knowledge_bases', 'search_knowledge_bases',
    'search_chats', 'view_chat', 'search_users',
    'search_memories', 'list_memory_paths', 'read_memory_path', 'list_memories',
    'search_notes', 'view_note',
    'search_web', 'fetch_url',
    'generate_image', 'generate_video', 'generate_music', 'execute_code',
    'view_skill', 'read_skill_file', 'grep_skill_files',
    'list_automations', 'search_tasks',
    'search_channels', 'search_channel_messages', 'view_channel_message',
    'list_calendars', 'search_calendar_events',
}

_files = {}   # file id -> (made at, chat id, FileModel)
_chats = {}   # chat id -> (user id, kept until)
_lock = threading.Lock()
_FileModel = None
_FileMetadataResponse = None


def is_temporary_request() -> bool:
    return bool(TEMPORARY_CHAT_REQUEST.get())


def _ram_dir_is_tmpfs() -> bool:
    try:
        with open('/proc/self/mounts') as f:
            return any(line.split()[1] == RAM_DIR and line.split()[2] == 'tmpfs' for line in f)
    except OSError:
        return False


def _drop(file_id):
    with _lock:
        hit = _files.pop(file_id, None)
    if hit and hit[2].path:
        try:
            os.unlink(hit[2].path)
        except OSError:
            pass


def _expires(made, chat_id):
    """When a file goes: when its chat stops being kept, and never later than MAX_AGE."""
    chat = _chats.get(chat_id)
    return min(made + MAX_AGE, chat[1] if chat else made + TTL)


def _purge():
    now = time.time()
    with _lock:
        old = [i for i, (made, chat_id, _) in _files.items() if _expires(made, chat_id) < now]
        held = {chat_id for _, chat_id, _ in _files.values()}
        for chat_id in [c for c, (_, until) in _chats.items() if until < now and c not in held]:
            del _chats[chat_id]
    for file_id in old:
        _drop(file_id)


def _chat_id(value):
    return value if isinstance(value, str) and value.startswith(CHAT_ID_PREFIXES) and len(value) <= 200 else None


def check_in(user_id, alive=(), ended=()):
    """A tab's word on its temporary chats: alive ones are kept IDLE seconds more, ended ones'
    files are deleted now. Only this person's chats count. Returns how many files are kept and gone."""
    now, gone, kept = time.time(), [], 0
    with _lock:
        for chat_id in filter(None, map(_chat_id, ended)):
            if _chats.get(chat_id, (user_id,))[0] == user_id:
                _chats.pop(chat_id, None)
                gone += [i for i, (_, c, item) in _files.items() if c == chat_id and item.user_id == user_id]
        for chat_id in filter(None, map(_chat_id, alive)):
            if _chats.get(chat_id, (user_id,))[0] == user_id:
                _chats[chat_id] = (user_id, now + IDLE)
                kept += sum(1 for _, c, item in _files.values() if c == chat_id and item.user_id == user_id)
    for file_id in gone:
        _drop(file_id)
    return kept, len(gone)


def _clear_audio_caches(older_than):
    """Delete read-aloud and voice-input files last changed more than older_than seconds ago."""
    count, cutoff = 0, time.time() - older_than
    for top in AUDIO_CACHES:
        for folder, _, names in os.walk(top):
            for name in names:
                path = os.path.join(folder, name)
                try:
                    if os.path.getmtime(path) < cutoff:
                        os.unlink(path)
                        count += 1
                except OSError:
                    pass
    return count


def _sweep():
    while True:
        time.sleep(SWEEP_EVERY)
        try:
            _purge()
            _clear_audio_caches(TTL)
        except Exception:
            log.exception('private_chats: sweep failed')


def clear(user_id):
    """Delete this person's temporary-chat files now, and the read-aloud and voice-input caches
    (shared by everyone, and only a cache; files younger than a minute may still be in use)."""
    with _lock:
        mine = [i for i, (_, _, item) in _files.items() if item.user_id == user_id]
    for file_id in mine:
        _drop(file_id)
    return len(mine), _clear_audio_caches(60)


def get(file_id):
    _purge()
    with _lock:
        hit = _files.get(file_id)
    return hit[2] if hit else None


async def save(file, metadata, user):
    """upload_file_handler's stand-in for a temporary chat: the file in RAM, no database row."""
    if not _ram_dir_is_tmpfs():
        raise RuntimeError(f'{RAM_DIR} is not a tmpfs; refusing to save a temporary chat file to disk')
    _purge()
    file_id = str(uuid.uuid4())
    name = os.path.basename(file.filename or 'file')
    content_type = file.content_type or mimetypes.guess_type(name)[0] or 'application/octet-stream'
    data = file.file.read()
    path = os.path.join(RAM_DIR, f'{file_id}_{name}')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    now = int(time.time())
    item = _FileModel(
        id=file_id,
        user_id=user.id,
        filename=name,
        path=path,
        data={},
        meta={'name': name, 'content_type': content_type, 'size': len(data)},
        created_at=now,
        updated_at=now,
    )
    chat_id = _chat_id(TEMPORARY_CHAT_REQUEST.get()) or f'temporary:none:{file_id}'
    made = time.time()
    with _lock:
        owner, until = _chats.get(chat_id, (user.id, made + TTL))
        _chats[chat_id] = (owner, max(until, made + IDLE))   # a new file outlasts the next check-in
        _files[file_id] = (made, chat_id, item)
    return item


UUID_RE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


async def keep_saved(chat, chat_id, user):
    """Save Chat: the files of this person's that the saved chat names leave RAM for good storage,
    keeping their ids. Returns how many moved. A file that fails stays in RAM (and goes as before)."""
    import asyncio
    import json

    from open_webui.models.chats import Chats
    from open_webui.models.files import FileForm, Files
    from open_webui.storage.provider import Storage

    text = json.dumps(chat, default=str)
    with _lock:
        wanted = [i for i in set(UUID_RE.findall(text))
                  if i in _files and _files[i][2].user_id == user.id]
        held = {i: _files.pop(i) for i in wanted}       # out of the sweep's and "ended"'s reach
    moved = []
    for file_id, entry in held.items():
        item = entry[2]
        try:
            with open(item.path, 'rb') as f:
                _, path = await asyncio.to_thread(Storage.upload_file, f, f'{file_id}_{item.filename}', {
                    'OpenWebUI-User-Id': user.id, 'OpenWebUI-File-Id': file_id})
            if not await Files.insert_new_file(user.id, FileForm(
                    id=file_id, filename=item.filename, path=path, data={}, meta=item.meta)):
                await asyncio.to_thread(Storage.delete_file, path)
                raise RuntimeError('no database row')
        except Exception:
            log.exception('private_chats: could not keep %s for a saved chat', file_id)
            with _lock:
                _files[file_id] = entry                 # back in RAM, kept as before
            continue
        try:
            os.unlink(item.path)
        except OSError:
            pass
        moved.append(file_id)
    # Link each file to the message that shows it, as a picture made in a saved chat is.
    messages = ((chat or {}).get('history') or {}).get('messages') or {}
    for message_id, message in messages.items():
        ids = [i for i in moved if i in json.dumps(message, default=str)]
        if ids:
            try:
                await Chats.insert_chat_files(chat_id=chat_id, message_id=message_id, file_ids=ids, user_id=user.id)
            except Exception:
                log.exception('private_chats: could not link kept files to chat %s', chat_id)
    return len(moved)


def inline_attachments(metadata):
    """A temporary chat's documents as sent with the message (type "text", their text inline), set to
    go into the prompt whole. Empty for any other chat, or a temporary one with none."""
    if not _chat_id((metadata or {}).get('chat_id')):
        return []
    return [{**item, 'context': 'full'} for item in (metadata.get('files') or [])
            if isinstance(item, dict) and item.get('type') == 'text' and item.get('content')
            and not item.get('file') and not item.get('collection_name')]


class Owners(dict):
    """Open WebUI's table of who owns which temporary chat (utils/chat.py's _temporary_chat_owners: chat
    id -> (time.monotonic() it expires, {'user_id', 'session_id'})), kept across a restart.

    Without Redis it lived only in memory. After a restart (each `make gateway`) the page reconnects
    with a new socket id, which no longer matches the one in the chat's id, and with no record left
    Open WebUI refused the chat's next message: "Temporary chat expired or unavailable". So each
    change is also written to OWNERS_FILE, by a hash of the chat's id: the file says which user had
    a temporary chat until when, never its id or anything said in it. A record read back is matched
    by that hash and moved to memory on its chat's next message. Expiry times are CLOCK_MONOTONIC,
    which counts from the host's boot, so they hold across a container restart; one further off than
    Open WebUI's 24 hours is from before a reboot and is dropped. The chat's pictures don't come
    back: they were in RAM (above)."""

    def __init__(self, path):
        super().__init__()
        self._path, self._saved = path, {}
        try:
            with open(path) as f:
                saved = json.load(f)
            now = time.monotonic()
            self._saved = {k: (float(v[0]), v[1]) for k, v in saved.items()
                           if 0 < float(v[0]) - now <= OWNER_TTL and isinstance(v[1], dict)}
        except (OSError, ValueError, TypeError, IndexError, AttributeError):
            pass

    @staticmethod
    def _hash(chat_id):
        return hashlib.sha256(chat_id.encode()).hexdigest()

    def get(self, chat_id, default=None):
        if chat_id not in self and isinstance(chat_id, str) and self._saved:
            hit = self._saved.pop(self._hash(chat_id), None)
            if hit:
                super().__setitem__(chat_id, hit)
        return super().get(chat_id, default)

    def __setitem__(self, chat_id, value):
        super().__setitem__(chat_id, value)
        self._save()

    def pop(self, chat_id, *default):
        out = super().pop(chat_id, *default)
        self._saved.pop(self._hash(chat_id), None)
        self._save()
        return out

    def _save(self):
        now = time.monotonic()
        rows = {k: v for k, v in self._saved.items() if v[0] > now}
        rows.update({self._hash(k): v for k, v in self.items() if v[0] > now})
        self._saved = {k: v for k, v in self._saved.items() if v[0] > now}
        try:
            tmp = f'{self._path}.tmp'
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
                json.dump(rows, f)
            os.replace(tmp, self._path)
        except OSError as e:
            log.warning('temporary chat owners not saved: %s', e)


def router():
    """POST /api/binarystar/temporary-chats {"alive": [chat id...], "ended": [chat id...]}, for a
    signed-in user: brand/temporary-chat.js's check-in. main.py includes it beside the VPN's route."""
    from fastapi import APIRouter, Depends
    from open_webui.utils.auth import get_verified_user

    routes = APIRouter()

    @routes.post('/api/binarystar/temporary-chats')
    async def temporary_chats(form: dict, user=Depends(get_verified_user)):
        alive, ended = form.get('alive') or [], form.get('ended') or []
        if not isinstance(alive, list) or not isinstance(ended, list):
            alive, ended = [], []
        kept, gone = check_in(user.id, alive[:20], ended[:20])
        return {'kept': kept, 'deleted': gone, 'idle': IDLE}

    return routes


def strip_png_text(data):
    """A PNG without its text chunks: stable-diffusion.cpp writes the prompt and settings there."""
    if not isinstance(data, (bytes, bytearray)) or data[:8] != b'\x89PNG\r\n\x1a\n':
        return data
    out, i = [data[:8]], 8
    while i + 12 <= len(data):
        n = int.from_bytes(data[i : i + 4], 'big')
        end = i + 12 + n
        if end > len(data):
            return data  # not a PNG we understand; leave it as it is
        if data[i + 4 : i + 8] not in (b'tEXt', b'iTXt', b'zTXt'):
            out.append(data[i:end])
        i = end
    return b''.join(out)


def install(files_table, file_model, file_metadata_response):
    """Make the Files table look in RAM first. Called at the end of open_webui/models/files.py."""
    global _FileModel, _FileMetadataResponse
    _FileModel, _FileMetadataResponse = file_model, file_metadata_response
    by_id = files_table.get_file_by_id
    by_id_and_user = files_table.get_file_by_id_and_user_id
    by_ids = files_table.get_files_by_ids
    metadata_by_id = files_table.get_file_metadata_by_id
    delete_by_id = files_table.delete_file_by_id

    # Each wrapper passes on whatever else Open WebUI gives (db=, content=False, which skips a file's
    # text): a new keyword in its own method must not break every file it reads. A file in RAM is
    # small and always comes whole.
    async def get_file_by_id(self, id, *args, **kwargs):
        return get(id) or await by_id(self, id, *args, **kwargs)

    async def get_file_by_id_and_user_id(self, id, user_id, *args, **kwargs):
        item = get(id)
        if item:
            return item if item.user_id == user_id else None
        return await by_id_and_user(self, id, user_id, *args, **kwargs)

    async def get_files_by_ids(self, ids, *args, **kwargs):
        mine = [f for f in (get(i) for i in ids) if f]
        rest = [i for i in ids if not get(i)]
        return mine + (await by_ids(self, rest, *args, **kwargs) if rest else [])

    async def get_file_metadata_by_id(self, id, *args, **kwargs):
        item = get(id)
        if item:
            return _FileMetadataResponse(id=item.id, hash=None, meta=item.meta,
                                         created_at=item.created_at, updated_at=item.updated_at)
        return await metadata_by_id(self, id, *args, **kwargs)

    async def delete_file_by_id(self, id, *args, **kwargs):
        if id in _files:
            _drop(id)
            return True
        return await delete_by_id(self, id, *args, **kwargs)

    threading.Thread(target=_sweep, name='private-chats-sweep', daemon=True).start()
    files_table.get_file_by_id = get_file_by_id
    files_table.get_file_by_id_and_user_id = get_file_by_id_and_user_id
    files_table.get_files_by_ids = get_files_by_ids
    files_table.get_file_metadata_by_id = get_file_metadata_by_id
    files_table.delete_file_by_id = delete_file_by_id


TASK_TEXT_RE = re.compile(r'<details\b[^<>]*>(?:(?!<details\b).)*?</details>|!\[[^\[\]]*\]\([^()]*\)', re.S | re.I)


def task_messages(messages: list, get_content, strip_notes) -> list:
    """The user and assistant turns of a temporary chat as plain text, like Open WebUI builds them
    for a saved chat's background tasks (utils/middleware.py)."""
    out = []
    for m in messages or []:
        if not isinstance(m, dict) or m.get('role') not in ('user', 'assistant'):
            continue
        text = TASK_TEXT_RE.sub('', strip_notes(get_content(m) or '')).strip()
        if text:
            out.append({**({'id': m['id']} if m.get('id') else {}), 'role': m['role'], 'content': text})
    return out
