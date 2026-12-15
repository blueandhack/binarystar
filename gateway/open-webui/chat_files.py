"""Binary Star: deleting a chat deletes the files only it used.

Copied into Open WebUI as open_webui/utils/binarystar_chat_files.py by patch.py, which also turns
on SQLite's foreign keys (internal/db.py) so the ON DELETE CASCADE that Open WebUI's schema declares
works (it did only on Postgres): a deleted chat's chat_file rows, which linked it to its files, used
to stay behind.

Open WebUI keeps a chat's files when the chat is deleted: its generated pictures, videos and audio
and its attachments stayed in data/uploads, in the file library, until deleted by hand. Here each
way Open WebUI deletes chats (one, one of a person's, all of a person's, a folder's) is wrapped:

- Before the delete: the files each of those chats names, by a chat_file row or by its id anywhere
  in the chat or its messages, that belong to the chat's owner.
- After: for the chats now gone, each such file whose id appears nowhere else in the database (no
  other chat, message, note, memory, knowledge base, channel, model, feedback...; a chat_file row
  counts only while its chat exists) is deleted the way Open WebUI's own delete does: the row, the
  file in storage, and its vector collection. A file anything else still names is kept.

It runs in the background after the delete returns, and only on SQLite (this lab's webui.db).
"""
import asyncio
import logging
import re

log = logging.getLogger(__name__)

UUID_RE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
SKIP_TABLES = {'file', 'chat_file', 'alembic_version'}   # chat_file: only rows of chats that exist count
_tasks = set()


def _ids(value):
    if isinstance(value, (bytes, bytearray)):
        value = value.decode('utf-8', 'ignore')
    return set(UUID_RE.findall(value)) if isinstance(value, str) and '-' in value else set()


def _sqlite(session):
    return getattr(getattr(session.bind, 'dialect', None), 'name', None) == 'sqlite'


async def _files_named(chat_ids):
    """{chat id: the owner's files it names}, for the chats of chat_ids that exist."""
    from sqlalchemy import bindparam, text

    from open_webui.internal.db import get_async_db_context

    if not chat_ids:
        return {}
    named = {}
    async with get_async_db_context() as db:
        if not _sqlite(db):
            return {}
        p = bindparam('ids', expanding=True)
        owners = dict((await db.execute(text('SELECT id, user_id FROM chat WHERE id IN :ids').bindparams(p),
                                        {'ids': list(chat_ids)})).all())
        if not owners:
            return {}
        for chat_id, chat in (await db.execute(text('SELECT id, chat FROM chat WHERE id IN :ids').bindparams(p),
                                               {'ids': list(owners)})).all():
            named.setdefault(chat_id, set()).update(_ids(chat))
        rows = await db.execute(text('SELECT * FROM chat_message WHERE chat_id IN :ids').bindparams(p),
                                {'ids': list(owners)})
        keys = list(rows.keys())
        for row in rows.all():
            chat_id = row[keys.index('chat_id')]
            for value in row:
                named.setdefault(chat_id, set()).update(_ids(value))
        for chat_id, file_id in (await db.execute(
                text('SELECT chat_id, file_id FROM chat_file WHERE chat_id IN :ids').bindparams(p),
                {'ids': list(owners)})).all():
            named.setdefault(chat_id, set()).add(file_id)
        every = set().union(*named.values()) if named else set()
        if not every:
            return {}
        owned = {}
        for file_id, user_id in (await db.execute(
                text('SELECT id, user_id FROM file WHERE id IN :ids').bindparams(p), {'ids': list(every)})).all():
            owned[file_id] = user_id
    return {c: {f for f in files if owned.get(f) == owners[c]} for c, files in named.items()}


async def _still_named(candidates):
    """The candidates whose id appears anywhere else in the database."""
    from sqlalchemy import text

    from open_webui.internal.db import get_async_db_context

    found = set()
    async with get_async_db_context() as db:
        tables = [t for (t,) in (await db.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))).all()]
        for table in tables:
            if table in SKIP_TABLES:
                continue
            for row in (await db.execute(text(f'SELECT * FROM "{table}"'))).all():
                for value in row:
                    found |= _ids(value) & candidates
        found |= {f for (f,) in (await db.execute(text(
            'SELECT file_id FROM chat_file WHERE chat_id IN (SELECT id FROM chat)'))).all()} & candidates
    return found


async def _delete_file(file_id):
    from open_webui.models.files import Files
    from open_webui.retrieval.vector.async_client import ASYNC_VECTOR_DB_CLIENT
    from open_webui.storage.provider import Storage

    item = await Files.get_file_by_id(file_id)
    if not item or not await Files.delete_file_by_id(file_id):
        return False
    try:
        if item.path:
            await asyncio.to_thread(Storage.delete_file, item.path)
    except Exception:
        log.exception('chat_files: could not delete the stored file of %s', file_id)
    try:
        await ASYNC_VECTOR_DB_CLIENT.delete(collection_name=f'file-{file_id}')
    except Exception:
        pass        # most files (pictures) were never indexed
    return True


async def _clean(named):
    """After a delete: the files of the chats now gone that nothing else names."""
    from sqlalchemy import bindparam, text

    from open_webui.internal.db import get_async_db_context

    try:
        async with get_async_db_context() as db:
            p = bindparam('ids', expanding=True)
            alive = {c for (c,) in (await db.execute(text('SELECT id FROM chat WHERE id IN :ids').bindparams(p),
                                                     {'ids': list(named)})).all()}
        candidates = set().union(*(files for c, files in named.items() if c not in alive))
        if not candidates:
            return
        unused = candidates - await _still_named(candidates)
        deleted = [f for f in sorted(unused) if await _delete_file(f)]
        log.info('chat_files: %d deleted chat(s): deleted %d unused file(s), kept %d still in use',
                 len(set(named) - alive), len(deleted), len(candidates) - len(unused))
    except Exception:
        log.exception('chat_files: cleaning up after a chat delete failed')


def _wrap(table, name, affected):
    original = getattr(table, name)

    async def wrapper(self, *args, **kwargs):
        try:
            named = await _files_named(await affected(*args, **kwargs))
        except Exception:
            log.exception('chat_files: could not list the files of chats being deleted')
            named = {}
        result = await original(self, *args, **kwargs)
        if result and any(named.values()):
            task = asyncio.create_task(_clean(named))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)
        return result

    setattr(table, name, wrapper)


async def _users_chats(user_id, *args, **kwargs):
    from sqlalchemy import text

    from open_webui.internal.db import get_async_db_context

    async with get_async_db_context() as db:
        return [c for (c,) in (await db.execute(text('SELECT id FROM chat WHERE user_id = :u'),
                                                {'u': user_id})).all()]


async def _one_chat(id, *args, **kwargs):
    return [id]


def install(chat_table):
    """Wrap ChatTable's deletes. Called at the end of open_webui/models/chats.py."""
    _wrap(chat_table, 'delete_chat_by_id', _one_chat)
    _wrap(chat_table, 'delete_chat_by_id_and_user_id', _one_chat)
    _wrap(chat_table, 'delete_chats_by_user_id', _users_chats)
    _wrap(chat_table, 'delete_chats_by_user_id_and_folder_id', _users_chats)   # its chats and their children
