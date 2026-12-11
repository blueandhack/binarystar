"""Wire private_chats.py and vpn_status.py into Open WebUI (run by the image build in gateway/compose.yaml).

Each change finds its place by an exact piece of Open WebUI's code that must occur once. When a new
Open WebUI moves one, the build stops here with the file and the text it looked for, and the
running image stays as it is: read the new code, fix the anchor, and rerun the check in README,
"Temporary chats".
"""
import pathlib, shutil, sys

APP = pathlib.Path("/app/backend/open_webui")
HERE = pathlib.Path(__file__).parent
IMPORT = "from open_webui.utils.private_chats import "


def edit(rel, old, new):
    p = APP / rel
    text = p.read_text()
    if text.count(old) != 1:
        sys.exit(f"patch.py: {rel}: expected this once, found it {text.count(old)} times:\n{old}")
    p.write_text(text.replace(old, new))


shutil.copy(HERE / "private_chats.py", APP / "utils" / "private_chats.py")

# The Files table looks in RAM first (appended after the module makes its Files singleton).
edit("models/files.py", "\nFiles = FilesTable()", "\nFiles = FilesTable()")
with open(APP / "models/files.py", "a") as f:
    f.write("\n\n" + IMPORT + "install as _private_chats_install\n\n"
            "_private_chats_install(FilesTable, FileModel, FileMetadataResponse)\n")

# Mark the request (and the tasks it starts) of a temporary chat.
edit("main.py",
     "                create=True,\n"
     "            ):\n"
     "                raise HTTPException(status_code=404, detail='Temporary chat expired or unavailable')\n",
     "                create=True,\n"
     "            ):\n"
     "                raise HTTPException(status_code=404, detail='Temporary chat expired or unavailable')\n"
     "            " + IMPORT + "TEMPORARY_CHAT_REQUEST\n\n"
     "            TEMPORARY_CHAT_REQUEST.set(True)\n")

# Generated files of a temporary chat go to RAM, with no database row.
edit("routers/files.py",
     "    file_metadata = metadata if metadata else {}\n",
     "    file_metadata = metadata if metadata else {}\n"
     "    " + IMPORT + "is_temporary_request, save as _save_in_ram\n\n"
     "    if process is False and is_temporary_request():\n"
     "        return await _save_in_ram(file, file_metadata, user)\n")

# No chat-file link for them either; and no prompt inside any generated PNG.
edit("routers/images.py",
     "        raise ValueError('Failed to retrieve image data from the generation backend')\n",
     "        raise ValueError('Failed to retrieve image data from the generation backend')\n"
     "    " + IMPORT + "is_temporary_request, strip_png_text\n\n"
     "    image_data = strip_png_text(image_data)\n")
edit("routers/images.py",
     "        if chat_id and message_id:\n",
     "        if chat_id and message_id and not is_temporary_request():\n")

# A temporary chat gets only the built-in tools that save nothing (TEMPORARY_CHAT_TOOLS).
edit("utils/tools.py",
     "    for func in builtin_functions:\n"
     "        callable = await get_async_tool_function_and_apply_extra_params(\n",
     "    " + IMPORT + "TEMPORARY_CHAT_TOOLS\n\n"
     "    if is_temporary_chat_id(metadata.get('chat_id')):\n"
     "        builtin_functions = [func for func in builtin_functions if func.__name__ in TEMPORARY_CHAT_TOOLS]\n\n"
     "    for func in builtin_functions:\n"
     "        callable = await get_async_tool_function_and_apply_extra_params(\n")

# A temporary chat never uses a machine (the open-terminal container): its tools write files that
# stay, and the image handler copies the chat's pictures onto it. Dropped before anything reads it.
edit("utils/middleware.py",
     "    if not isinstance(metadata.get('chat_id'), str):\n"
     "        metadata['chat_id'] = ''\n",
     "    if not isinstance(metadata.get('chat_id'), str):\n"
     "        metadata['chat_id'] = ''\n"
     "    if is_temporary_chat_id(metadata['chat_id']):\n"
     "        form_data.pop('machine_id', None)\n"
     "        form_data.pop('terminal_id', None)\n")

# Web search in a temporary chat hands the pages to the model without storing them in the vector DB.
edit("routers/retrieval.py",
     "        if config['web.search.bypass_embedding_and_retrieval']:\n",
     "        " + IMPORT + "is_temporary_request\n\n"
     "        if config['web.search.bypass_embedding_and_retrieval'] or is_temporary_request():\n")

# The VPN badge's status route (vpn_status.py), registered before the page's catch-all mount.
shutil.copy(HERE / "vpn_status.py", APP / "utils" / "binarystar_vpn.py")
edit("main.py",
     "\n@app.get('/health')\n",
     "\nfrom open_webui.utils.binarystar_vpn import router as _binarystar_vpn_router\n\n"
     "app.include_router(_binarystar_vpn_router)\n\n\n"
     "@app.get('/health')\n")

print("patch.py: temporary chats (and their machine) and the VPN badge's route patched")
