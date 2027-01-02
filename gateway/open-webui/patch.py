"""Wire private_chats.py, the live connection to the page's own host, the date in prompts in the account's timezone, the approval judge's chat and user ids, no background memory review for the Assistant, chat_files.py, vpn_status.py, webpush.py, banks.py, poses.py, references.py, progress.py, engine_reset.py, screenshot.py, web_route.py, tool_pictures.py, stuck_tools.py and the picture and video size menus into Open WebUI (run by the image build in gateway/compose.yaml).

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
     "            TEMPORARY_CHAT_REQUEST.set(metadata['chat_id'])\n")

# Who owns which temporary chat survives a restart (private_chats.Owners); it lived only in memory, so
# after each `make gateway` an open temporary chat's next message got "Temporary chat expired or unavailable".
edit("utils/chat.py",
     "_temporary_chat_owners: dict[str, tuple[float, dict]] = {}\n",
     "_temporary_chat_owners: dict[str, tuple[float, dict]] = {}\n"
     + IMPORT + "OWNERS_FILE as _OWNERS_FILE, Owners as _Owners\n\n"
     "_temporary_chat_owners = _Owners(_OWNERS_FILE)\n")

# SQLite's foreign keys on, so the schema's ON DELETE CASCADE works as it does on Postgres (a deleted
# chat left its chat_file rows behind). Migrations use their own engine (migrations/env.py), so a
# table rebuilt by one doesn't cascade.
edit("internal/db.py",
     "        # Each PRAGMA is skipped when its env var is empty, allowing opt-out.\n",
     "        cursor.execute('PRAGMA foreign_keys=ON')\n\n"
     "        # Each PRAGMA is skipped when its env var is empty, allowing opt-out.\n")

# Deleting a chat deletes the files only it used (chat_files.py).
shutil.copy(HERE / "chat_files.py", APP / "utils" / "binarystar_chat_files.py")
edit("models/chats.py",
     "\nChats = ChatTable()  # singleton chats repository\n",
     "\nfrom open_webui.utils.binarystar_chat_files import install as _binarystar_chat_files_install\n\n"
     "_binarystar_chat_files_install(ChatTable)\n"
     "Chats = ChatTable()  # singleton chats repository\n")

# A temporary chat's documents reach the model: with native tool calling Open WebUI leaves attached
# text out of the prompt for the file tools to read, but these are never in the database for those
# tools to find. They go into the prompt whole instead (private_chats.inline_attachments).
edit("utils/middleware.py",
     "    file_context_enabled = is_file_context_enabled(model, metadata)\n\n",
     "    file_context_enabled = is_file_context_enabled(model, metadata)\n"
     "    " + IMPORT + "inline_attachments\n\n"
     "    _bstar_texts = [] if file_context_enabled else inline_attachments(metadata)\n"
     "    if _bstar_texts:\n"
     "        _bstar_files = metadata.get('files')\n"
     "        metadata['files'] = _bstar_texts\n"
     "        try:\n"
     "            form_data, flags = await chat_completion_files_handler(request, form_data, extra_params, user)\n"
     "            sources.extend(flags.get('sources', []))\n"
     "        except Exception as e:\n"
     "            log.exception(e)\n"
     "        finally:\n"
     "            metadata['files'] = _bstar_files\n\n")

# Save Chat keeps a temporary chat's files: they move from RAM to storage as the chat is saved.
edit("routers/chats.py",
     "        chat = await Chats.insert_new_chat(str(uuid4()), user.id, form_data, db=db)\n",
     "        chat = await Chats.insert_new_chat(str(uuid4()), user.id, form_data, db=db)\n"
     "        " + IMPORT + "keep_saved\n\n"
     "        await keep_saved(form_data.chat, chat.id, user)\n")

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

# A temporary chat gets only the built-in tools that save nothing (TEMPORARY_CHAT_TOOLS). Every list
# of built-in tools becomes callables in _build_builtin_tools (a note chat's too), so it is filtered there.
edit("utils/tools.py",
     "    tools_dict = {}\n"
     "    user = extra_params.get('__user__', {})\n"
     "    for func in dict.fromkeys(builtin_functions):\n",
     "    tools_dict = {}\n"
     "    user = extra_params.get('__user__', {})\n"
     "    " + IMPORT + "TEMPORARY_CHAT_TOOLS\n\n"
     "    if is_temporary_chat_id((extra_params.get('__metadata__') or {}).get('chat_id')):\n"
     "        builtin_functions = [func for func in builtin_functions if func.__name__ in TEMPORARY_CHAT_TOOLS]\n"
     "    for func in dict.fromkeys(builtin_functions):\n")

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

# Which models can't answer right now (models_status.py; brand/model-status.js grays them in the menu).
shutil.copy(HERE / "models_status.py", APP / "utils" / "binarystar_models.py")
edit("main.py",
     "app.include_router(_binarystar_vpn_router)\n",
     "app.include_router(_binarystar_vpn_router)\n"
     "from open_webui.utils.binarystar_models import router as _binarystar_models_router\n\n"
     "app.include_router(_binarystar_models_router)\n")

# The assistant's notifications in the chat page's app (webpush.py; brand/push.js is its switch).
shutil.copy(HERE / "webpush.py", APP / "utils" / "binarystar_push.py")
edit("main.py",
     "app.include_router(_binarystar_vpn_router)\n",
     "app.include_router(_binarystar_vpn_router)\n"
     "from open_webui.utils.binarystar_push import router as _binarystar_push_router\n\n"
     "app.include_router(_binarystar_push_router)\n")

# The Journal: the Assistant's scheduled reports by day (journal.py; brand/journal.js is its page).
shutil.copy(HERE / "journal.py", APP / "utils" / "binarystar_journal.py")
edit("main.py",
     "app.include_router(_binarystar_vpn_router)\n",
     "app.include_router(_binarystar_vpn_router)\n"
     "from open_webui.utils.binarystar_journal import router as _binarystar_journal_router\n\n"
     "app.include_router(_binarystar_journal_router)\n")

# Each account's banks (banks.py; brand/push.js shows them in Settings).
shutil.copy(HERE / "banks.py", APP / "utils" / "binarystar_banks.py")
edit("main.py",
     "app.include_router(_binarystar_vpn_router)\n",
     "app.include_router(_binarystar_vpn_router)\n"
     "from open_webui.utils.binarystar_banks import router as _binarystar_banks_router\n\n"
     "app.include_router(_binarystar_banks_router)\n")

# The temporary chats' check-in route (private_chats.router; brand/temporary-chat.js calls it).
edit("main.py",
     "app.include_router(_binarystar_vpn_router)\n",
     "app.include_router(_binarystar_vpn_router)\n"
     "from open_webui.utils.private_chats import router as _binarystar_temporary_chats_router\n\n"
     "app.include_router(_binarystar_temporary_chats_router())\n")

# The picture size chosen in the chat page's + menu (brand/image-size.js) rides on the Image feature,
# features.image_generation = {..., 'size': 'WxH'}, beside the model pick. Only these sizes are taken
# (about a megapixel each, multiples of 64, which every image model here draws); anything else is
# ignored. It applies to new pictures only: an edit keeps the shape of the picture it starts from.
edit("utils/images/connections.py",
     "def get_requested_image_model(metadata: dict | None) -> str | None:\n",
     "BINARYSTAR_IMAGE_SIZES = {'1024x1024', '1216x832', '832x1216', '1344x768', '768x1344'}\n\n\n"
     "def get_requested_image_size(metadata: dict | None) -> str | None:\n"
     "    requested = ((metadata or {}).get('features') or {}).get('image_generation')\n"
     "    size = requested.get('size') if isinstance(requested, dict) else None\n"
     "    return size if size in BINARYSTAR_IMAGE_SIZES else None\n\n\n"
     "def get_requested_image_model(metadata: dict | None) -> str | None:\n")
# Friendly names in the + menu's Image and Video lists: a connection's config may carry model_names
# ({model id: name}, gateway/webui-models.py), shown in place of the bare model id. The id, and so a
# chat's saved pick, stays the same.
for rel in ("utils/images/connections.py", "utils/videos/connections.py"):
    edit(rel,
         "                    'name': model_id or connection.get('name') or connection['id'],\n",
         "                    'name': (config.get('model_names') or {}).get(model_id) or model_id\n"
         "                    or connection.get('name') or connection['id'],\n")

# The video size chosen in the same menu rides on the Video feature the same way,
# features.video_generation = {..., 'size': 'WxH'}, and wins over a size the chat model asks for. Only
# these shapes are taken, all about the area of the standard 640x352 (multiples of 32), which LTX-2.5
# decodes without hanging pollux's GPU (gateway/videos.py); anything else is ignored.
edit("utils/videos/connections.py",
     "def get_requested_video_model(metadata: dict | None) -> str | None:\n",
     "BINARYSTAR_VIDEO_SIZES = {'640x352', '352x640', '480x480', '576x384', '384x576'}\n\n\n"
     "def get_requested_video_size(metadata: dict | None) -> str | None:\n"
     "    requested = ((metadata or {}).get('features') or {}).get('video_generation')\n"
     "    size = requested.get('size') if isinstance(requested, dict) else None\n"
     "    return size if size in BINARYSTAR_VIDEO_SIZES else None\n\n\n"
     "def get_requested_video_model(metadata: dict | None) -> str | None:\n")
edit("tools/builtin.py",
     "                seconds=seconds,\n"
     "                size=size,\n"
     "                image=await resolve(image_urls, image=True),\n",
     "                seconds=seconds,\n"
     "                size=get_requested_video_size(__metadata__) or size,\n"
     "                image=await resolve(image_urls, image=True),\n")
edit("tools/builtin.py",
     "from open_webui.utils.videos.connections import get_requested_video_model\n",
     "from open_webui.utils.videos.connections import get_requested_video_model, get_requested_video_size\n")

# The chat picker groups results by connection_name. Give it task headings
# after access checks, keeping IDs, saved connections and the admin page intact.
edit("routers/videos.py",
     "    return [public_video_model(model) for model in await get_video_models(request, user)]\n",
     """    choices = [public_video_model(model) for model in await get_video_models(request, user)]
    if len(choices) <= 6:
        return choices
    for choice in choices:
        if choice['connection_id'] in ('binarystar-video', 'binarystar-video-nsfw'):
            choice['connection_name'] = 'Video with sound'
        elif choice['connection_id'] in ('binarystar-wan', 'binarystar-wan-loras'):
            model = choice['model']
            if model.startswith('wan-2.2-v2v-animate'):
                choice['connection_name'] = 'Image + motion video'
            elif model.startswith('wan-2.2-v2v'):
                choice['connection_name'] = 'Video to video'
            elif model.startswith('wan-2.2-i2v'):
                choice['connection_name'] = 'Image to video'
            elif model.startswith('wan-2.2-t2v'):
                choice['connection_name'] = 'Text to video'
            else:
                choice['connection_name'] = 'Text or image (5B)'
    return choices
""")

# A chat's explicit pick must pass the same access check as the direct API. A
# missing model must not spend minutes generating a clip with the default.
edit("routers/videos.py",
     "    connection, model = await resolve_video_model(request, user, form_data.model, strict=strict)\n",
     "    connection, model = await resolve_video_model(request, user, form_data.model, strict=strict or bool(form_data.model))\n")

edit("tools/builtin.py",
     "        a background), as URLs from the conversation or terminal paths. Most models use only the first.\n",
     "        a background), as URLs from the conversation or terminal paths. Current uploads and catalog references\n"
     "        are added automatically. For a transition use the starting picture first and the end picture second.\n")
# Collect the current turn's uploads even when the tool call omits some addresses.
edit("tools/builtin.py",
     "        videos = await video_generations(\n",
     """        selected = get_requested_video_model(__metadata__)
        if not selected or selected.startswith(('binarystar-video', 'binarystar-wan', 'minimax-h3', 'wan-2.2', 'ltx-2.5')):
            image_urls, video_urls, audio_urls = await video_inputs(
                __metadata__, user, image_urls, video_urls, audio_urls)

        videos = await video_generations(
""")
edit("tools/builtin.py",
     "                model=get_requested_video_model(__metadata__),\n",
     "                model=selected,\n")
# WebUI sends the first picture itself. Preserve the rest in multipart order.
edit("routers/videos.py",
     "            for key, value in params.items():\n",
     """            if connection['id'] in ('binarystar-wan', 'binarystar-wan-loras', 'binarystar-video', 'binarystar-video-nsfw'):
                for field, sources in (('input_reference', images[1:]), ('input_video', form_data.video),
                                       ('input_audio', form_data.audio)):
                    urls = [sources] if isinstance(sources, str) else sources or []
                    if len(urls) > (3 if field == 'input_reference' else 1):
                        raise HTTPException(status_code=400, detail='Use up to four pictures, one video and one audio file.')
                    for url in urls:
                        data = await load_url_image(url, user)
                        name, (filename, file, content_type) = get_image_file_item(data, field)
                        form.add_field(name, file, filename=filename, content_type=content_type)
            for key, value in params.items():
""")

# Use sd-server mask semantics only on local connections.
edit("routers/images.py",
     """            if masked_image:
                files.append(get_image_file_item(masked_image, 'mask'))
""",
     """            redraw = connection['id'] in ('binarystar-z-image', 'binarystar-chroma')
            qwen = connection['id'] in ('binarystar-qwen-image', 'binarystar-qwen-rapid-sfw', 'binarystar-qwen-rapid-nsfw')
            if redraw or (qwen and masked_image):
                from open_webui.utils.binarystar_references import sd_edit_mask
                await asyncio.to_thread(sd_edit_mask, data, files, masked_image, redraw)
            elif masked_image:
                files.append(get_image_file_item(masked_image, 'mask'))
""")

# The Pose picker (poses.py; its + menu row is brand/image-pose.js): its routes, beside the VPN's.
shutil.copy(HERE / "poses.py", APP / "utils" / "binarystar_poses.py")
shutil.copy(HERE / "pose-editor.html", APP / "utils" / "binarystar_pose_editor.html")   # its pose editor
edit("main.py",
     "app.include_router(_binarystar_vpn_router)\n",
     "app.include_router(_binarystar_vpn_router)\n"
     "from open_webui.utils.binarystar_poses import router as _binarystar_poses_router\n\n"
     "app.include_router(_binarystar_poses_router)\n")
# The References sheet (references.py; its + menu row is brand/image-references.js): its routes too.
shutil.copy(HERE / "references.py", APP / "utils" / "binarystar_references.py")
edit("main.py",
     "app.include_router(_binarystar_poses_router)\n",
     "app.include_router(_binarystar_poses_router)\n"
     "from open_webui.utils.binarystar_references import router as _binarystar_references_router\n\n"
     "app.include_router(_binarystar_references_router)\n")
# Only the initial native chat request needs a named tool choice. The response
# handler reuses form_data for later rounds, so give the first call a copy.
edit("main.py",
     "                response = await chat_completion_handler(request, form_data, user)\n",
     "                from open_webui.utils.binarystar_references import picture_request\n\n"
     "                response = await chat_completion_handler(request, picture_request(form_data, metadata), user)\n")

# Both chat paths send every pass to make_picture. Keep Open WebUI's file resolution, status,
# persistence and tool permissions around the call.
for rel in ("tools/builtin.py", "utils/middleware.py"):
    edit(rel, "from open_webui.utils.images.connections import get_requested_image_model\n",
         "from open_webui.utils.images.connections import get_requested_image_model, get_requested_image_size\n"
         "from open_webui.utils.binarystar_poses import requested_pose\n"
         "from open_webui.utils.binarystar_references import adult_refusal, make_picture, reference_images, separate_edits\n")
edit("tools/builtin.py",
     "from open_webui.routers.images import (\n    CreateImageForm,\n    EditImageForm,\n"
     "    get_image_data_url,\n    image_edits,\n    image_generations,\n)\n",
     "from open_webui.routers.images import get_image_data_url\n"
     "from open_webui.utils.binarystar_references import given_images, video_inputs\n")
edit("utils/middleware.py",
     "from open_webui.routers.images import (\n    CreateImageForm,\n    EditImageForm,\n"
     "    image_edits,\n    image_generations,\n)\n",
     "from open_webui.utils.binarystar_references import strip_message_notes, strip_notes\n")

# Check the catalog permissions before fetching references. The tool also takes uploads when the
# chat model omitted their addresses. Keep its existing loop for pictures on the chat's machine.
edit("tools/builtin.py",
     "        if image_urls:\n            resolved_images = []\n            for url in image_urls:\n",
     "        refusal = adult_refusal(__metadata__, user)\n"
     "        if refusal:\n            return JSONCodec.dumps({'error': refusal})\n"
     "        image_urls = await given_images(image_urls, __metadata__)\n"
     "        resolved_images = []\n"
     "        if image_urls:\n            for url in image_urls:\n")
edit("tools/builtin.py",
     """            images = await image_edits(
                request=__request__,
                form_data=EditImageForm(prompt=prompt, image=resolved_images, size=size, model=model),
                metadata=metadata,
                user=user,
            )
        else:
            images = await image_generations(
                request=__request__,
                form_data=CreateImageForm(prompt=prompt, size=size, model=model),
                metadata=metadata,
                user=user,
            )
""",
     """        images = await make_picture(
            __request__, user, metadata, model=model, prompt=prompt, images=resolved_images,
            refs=await reference_images(__metadata__), pose=requested_pose(__metadata__),
            size=get_requested_image_size(__metadata__) or size, edit_size=size,
            separate=separate_edits(__metadata__),
        )
""")

# Legacy function calling uses the message as its prompt. Remove the + menu's notes from it.
# WebUI returns newest first. Don't fold an earlier turn into the new uploads.
edit("utils/middleware.py",
     """    # Limit to first 2 sets of images
    # We may want to change this in the future to allow more images
    input_images = []
    for idx, images in enumerate(message_images):
        if idx >= 2:
            break
        for image in images:
            input_images.append(image)
""",
     "    input_images = message_images[0] if message_images else []\n")
edit("utils/middleware.py",
     "\n    prompt = user_message\n",
     "\n    prompt = strip_notes(user_message)\n    strip_message_notes(form_data.get('messages'))\n")
edit("utils/middleware.py",
     "    editing = len(input_images) > 0 and await Config.get('images.edit.enable')\n",
     "    refusal = adult_refusal(metadata, user)\n"
     "    can_edit = await Config.get('images.edit.enable')\n"
     "    refs = await reference_images(metadata) if can_edit and not refusal else []\n"
     "    pose = requested_pose(metadata) if can_edit and not refusal else None\n"
     "    editing = (bool(input_images) or bool(refs)) and can_edit\n")
edit("utils/middleware.py",
     "    if editing:\n        # Edit image(s)\n        try:\n",
     "    if refusal or editing:\n        # Edit image(s)\n        try:\n"
     "            if refusal:\n                raise HTTPException(status_code=403, detail=refusal)\n")
for call, form, inputs in (("image_edits", "EditImageForm(prompt=prompt, image=input_images", "input_images"),
                           ("image_generations", "CreateImageForm(prompt=prompt", "[]")):
    edit("utils/middleware.py",
         f"            images = await {call}(\n                request=request,\n"
         f"                form_data={form}, model=get_requested_image_model(metadata)),\n"
         "                metadata=image_metadata,\n                user=user,\n            )\n",
         "            images = await make_picture(\n"
         "                request, user, image_metadata, model=get_requested_image_model(metadata),\n"
         f"                prompt=prompt, images={inputs}, refs=refs, pose=pose, size=get_requested_image_size(metadata),\n"
         "                separate=separate_edits(user_message),\n"
         "            )\n")
edit("tools/builtin.py",
     "    :param image_urls: Source image URLs or absolute file paths to modify or use as composition inputs (optional)\n",
     "    :param image_urls: Source image URLs or absolute file paths to modify or use as composition inputs (optional;\n"
     "        a picture in the chat has its address written beside it as [picture address: ...], and a picture a tool\n"
     "        made has its url in the tool's result: copy one of those exactly. Leave it out for a picture the user\n"
     "        attached to this message. For a batch of uploads, call once with the common edit and omit image_urls.\n"
     "        The tool edits them in order when the user asks for separate results. Never invent an address)\n")
# The prompt is not marked required. llama.cpp's tool-call grammar makes a model write the required
# parameters first, and Qwen3.8 Flash-Next starts with image_urls: forced into <parameter=prompt>, it
# closed it empty, then repeated image_urls and size (half the calls, an edit with no instruction; once
# a reply that ran on for 97,000 tokens). Every model still writes it; an empty one gets an error back.
edit("tools/builtin.py",
     "async def generate_image(\n    prompt: str,\n",
     "async def generate_image(\n    prompt: str = '',\n")
edit("tools/builtin.py",
     "    :param prompt: A detailed description of the image to generate, or of the change to make to the given images\n",
     "    :param prompt: A detailed description of the image to generate, or of the change to make to the given images\n"
     "        (always give it)\n")
edit("tools/builtin.py",
     "    :return: Image URLs and, when a terminal is selected, machine_path for display_file or further processing.\n"
     "    \"\"\"\n"
     "    if __request__ is None:\n"
     "        return JSONCodec.dumps({'error': 'Request context not available'})\n",
     "    :return: Image URLs and, when a terminal is selected, machine_path for display_file or further processing.\n"
     "    \"\"\"\n"
     "    if __request__ is None:\n"
     "        return JSONCodec.dumps({'error': 'Request context not available'})\n"
     "    if not str(prompt or '').strip():\n"
     "        return JSONCodec.dumps({'error': 'The prompt was empty, so nothing was made. Call generate_image again '\n"
     "                                         'with prompt: the picture to make, or the change to make to the given one.'})\n")
# The chat model gets each picture in the conversation with its address beside it (references.label_pictures),
# so it can name the one to change instead of making an address up.
edit("utils/middleware.py",
     "async def convert_url_images_to_base64(form_data, user=None):\n    messages = form_data.get('messages', [])\n",
     "async def convert_url_images_to_base64(form_data, user=None):\n    messages = form_data.get('messages', [])\n"
     "    from open_webui.utils.binarystar_references import label_pictures\n\n"
     "    label_pictures(messages)\n")
# The chat model also sees each picture a tool made (references.made_picture_parts): Open WebUI moves
# a tool result's pictures into a message after it, where label_pictures gives each its address.
for indent, text in (("                        ", "result.get('content', '')"), ("            ", "content")):
    edit("utils/middleware.py",
         f"{indent}output_parts = [{{'type': 'input_text', 'text': {text}}}]\n",
         f"{indent}output_parts = [{{'type': 'input_text', 'text': {text}}}]\n"
         f"{indent}from open_webui.utils.binarystar_references import made_picture_parts\n\n"
         f"{indent}output_parts += made_picture_parts({text})\n")
# Open WebUI's line above those pictures asked the model to analyze them, and it went on to describe
# them; asked for an earlier picture, it still passed an upload in 6 of 24 replays. With a plain
# line, 2 of 24 (the same request, 2026-12-15).
for rel in ("utils/misc.py", "utils/middleware.py"):
    edit(rel, "'text': 'Here are the images from the tool results above. Please analyze them.',\n",
         "'text': 'The pictures from the tool results above, each followed by its address.',\n")
# A text-only model gets a note in place of each picture (references.hide_pictures): after a chat
# switched to it, the pictures sent earlier made its engine turn the whole request down.
edit("routers/openai.py",
     "    # Check model info and override the payload\n",
     "    from open_webui.utils.binarystar_references import hide_pictures, reads_pictures\n\n"
     "    if model_info and not reads_pictures(model_info) and isinstance(payload.get('messages'), list):\n"
     "        payload['messages'] = hide_pictures(payload['messages'])\n\n"
     "    # Check model info and override the payload\n")
# The + menu's chips in the conversation the chat model gets (references.chips_for_model): Open WebUI
# rebuilds it from the stored chat, where they stay as typed, so the page can no longer rewrite them.
edit("utils/middleware.py",
     "    if regeneration_prompt:\n"
     "        form_data['messages'].append({'role': 'user', 'content': regeneration_prompt})\n",
     "    from open_webui.utils.binarystar_references import chips_for_model as _bstar_chips_for_model\n\n"
     "    _bstar_chips_for_model(form_data.get('messages'), metadata)\n\n"
     "    if regeneration_prompt:\n"
     "        form_data['messages'].append({'role': 'user', 'content': regeneration_prompt})\n")
# A temporary chat's follow-ups, title and tags come from what was said (private_chats.task_messages).
edit("utils/middleware.py",
     "        message = get_last_user_message_item(form_data.get('messages', []))\n"
     "        messages = form_data.get('messages', [])\n",
     "        message = get_last_user_message_item(form_data.get('messages', []))\n"
     "        messages = _bstar_task_messages(form_data.get('messages', []), get_content_from_message, strip_notes)\n")
edit("utils/middleware.py",
     "from open_webui.utils.binarystar_poses import requested_pose\n",
     "from open_webui.utils.binarystar_poses import requested_pose\n"
     "from open_webui.utils.private_chats import task_messages as _bstar_task_messages\n")
# On the older image path the picture is made before the chat model answers, and it has no tools
# there: Open WebUI's note to use machine tools or display_file made it answer that it couldn't.
for made in ("edited", "generated"):
    edit("utils/middleware.py",
         f"                '<context>The {made} images are shown in chat. Use machine_path with machine tools or '\n"
         "                f'display_file when available. Images: {JSONCodec.dumps(images)}</context>'\n",
         "                '<context>The picture the user asked for is already made and shown in the chat above "
         "your reply. You do not need a tool for it and cannot open it: answer in a sentence or two, "
         "saying what was made from the request.</context>'\n")

# The transfer, and the references drawn at a chosen size, are no models to pick: kept out of the Image
# menu, and the admin's list says what they are.
edit("routers/images.py",
     "        for model in await get_image_models(request, user)\n    ]",
     "        for model in await get_image_models(request, user)\n        if not is_hidden_connection(model)\n    ]")
edit("routers/images.py",
     "\n@router.get('/models')\n",
     "\nfrom open_webui.utils.binarystar_references import is_hidden_connection\n\n\n@router.get('/models')\n")


# A llama-swap picture model whose engine broke while loaded (every job a 500 at once) is unloaded and
# the job runs once more on a fresh copy (engine_reset.py). Wrapped first, so progress.py's job wraps both tries.
shutil.copy(HERE / "engine_reset.py", APP / "utils" / "binarystar_engine_reset.py")
with open(APP / "routers/images.py", "a") as f:
    f.write("\n\nfrom open_webui.utils import binarystar_engine_reset as _binarystar_engine_reset\n"
            "image_generations = _binarystar_engine_reset.resetting(image_generations)\n"
            "image_edits = _binarystar_engine_reset.resetting(image_edits)\n"
            "resolve_image_model = _binarystar_engine_reset.resolving(resolve_image_model)\n")

# How far along a picture or video is, and the time left (progress.py; brand/progress.js draws it).
# Open WebUI's calls that make them become jobs while a chat is watching: the image and video tools,
# and the older image path, say which chat; each job gets a status line at its start and its end.
# The model a job runs on is learnt as Open WebUI resolves it; the end line names it, and the file
# saved keeps it (videos.py saves through images.py's upload_image, so both bind the labelled one).
shutil.copy(HERE / "progress.py", APP / "utils" / "binarystar_progress.py")
PROGRESS = "from open_webui.utils import binarystar_progress as _binarystar_progress\n"
with open(APP / "routers/images.py", "a") as f:
    f.write("\n\n" + PROGRESS +
            "image_generations = _binarystar_progress.timed('picture', _binarystar_progress.picture_key)(image_generations)\n"
            "image_edits = _binarystar_progress.timed('edit', _binarystar_progress.edit_key)(image_edits)\n"
            "resolve_image_model = _binarystar_progress.named(resolve_image_model)\n"
            "upload_image = _binarystar_progress.labelled(upload_image)\n")
with open(APP / "routers/videos.py", "a") as f:
    f.write("\n\n" + PROGRESS +
            "video_generations = _binarystar_progress.timed('video', _binarystar_progress.video_key)(video_generations)\n"
            "resolve_video_model = _binarystar_progress.named(resolve_video_model)\n"
            "upload_image = _binarystar_progress.labelled(upload_image)\n")
edit("main.py",
     "app.include_router(_binarystar_temporary_chats_router())\n",
     "app.include_router(_binarystar_temporary_chats_router())\n"
     "from open_webui.utils.binarystar_progress import router as _binarystar_progress_router\n\n"
     "app.include_router(_binarystar_progress_router())\n")
edit("tools/builtin.py",
     "from open_webui.routers.videos import CreateVideoForm, video_generations\n",
     "from open_webui.routers.videos import CreateVideoForm, video_generations\n" + PROGRESS)
edit("tools/builtin.py",
     "        user = UserModel(**__user__) if __user__ else None\n        model = get_requested_image_model(__metadata__)\n",
     "        user = UserModel(**__user__) if __user__ else None\n"
     "        _binarystar_progress.watch(__event_emitter__, __user__, __message_id__)\n"
     "        model = get_requested_image_model(__metadata__)\n")
edit("tools/builtin.py",
     "        user = UserModel(**__user__) if __user__ else None\n\n        async def resolve(",
     "        user = UserModel(**__user__) if __user__ else None\n"
     "        _binarystar_progress.watch(__event_emitter__, __user__, __message_id__)\n\n"
     "        async def resolve(")
edit("utils/middleware.py",
     "    if is_saved_chat_id(chat_id):\n        await __event_emitter__(\n            {\n                'type': 'status',\n"
     "                'data': {'description': 'Creating image', 'done': False},\n",
     "    from open_webui.utils import binarystar_progress as _binarystar_progress\n\n"
     "    _binarystar_progress.watch(__event_emitter__, user, metadata.get('message_id'))\n"
     "    if is_saved_chat_id(chat_id):\n        await __event_emitter__(\n            {\n                'type': 'status',\n"
     "                'data': {'description': 'Creating image', 'done': False},\n")
# ComfyUI's sampler steps (one sampler in each workflow in gateway/comfyui), and a video job's stage
# and step (gateway/videos.py), each time Open WebUI checks it.
edit("utils/images/comfyui.py",
     "            message = JSONCodec.loads(msg.data)\n            if message['type'] == 'executing':\n",
     "            message = JSONCodec.loads(msg.data)\n"
     "            data = message.get('data') or {}\n"
     "            if message['type'] == 'progress' and data.get('prompt_id') in (None, prompt_id) and str(\n"
     "                (workflow.get(str(data.get('node'))) or {}).get('class_type', '')\n"
     "            ).startswith(('KSampler', 'SamplerCustom')):\n"
     "                _binarystar_progress.sampling_step(data.get('value'), data.get('max'))\n"
     "            if message['type'] == 'executing':\n")
with open(APP / "utils/images/comfyui.py", "a") as f:
    f.write("\n\n" + PROGRESS)
edit("routers/videos.py",
     "                job = await r.json(content_type=None)\n\n        if job.get('status') not in ('completed', 'succeeded'):\n",
     "                job = await r.json(content_type=None)\n"
     "            _binarystar_progress.video_job(job)\n\n"
     "        if job.get('status') not in ('completed', 'succeeded'):\n")


# Songs (music.py, with gateway/comfyui/ace-music.json beside it): the generate_music tool, for admins
# and users with the Video permission (a song takes pollux for minutes, as a video does). Unlike the
# picture and video tools it needs no + menu toggle: the model makes a song when asked for one.
shutil.copy(HERE / "music.py", APP / "utils" / "binarystar_music.py")
shutil.copy(HERE / "ace-music.json", APP / "utils" / "binarystar_music.json")
edit("utils/tools.py",
     "        builtin_functions.append(generate_video)\n",
     "        builtin_functions.append(generate_video)\n\n"
     "    from open_webui.utils.binarystar_music import generate_music, offered as music_offered\n\n"
     "    if (\n"
     "        is_builtin_tool_enabled('music_generation')\n"
     "        and music_offered()\n"
     "        and get_model_capability('music_generation')\n"
     "        and await has_user_permission('video_generation')\n"
     "    ):\n"
     "        builtin_functions.append(generate_music)\n")


# Page reading through the VPN (web_route.py). Open WebUI's reader fetches each of the browser's
# requests itself, from its own (home) connection, so the pages web search read saw the home address
# even with the VPN on. While the browser is in vpn-read's network (the VPN on), which reaches neither
# the lab nor home, the browser fetches instead, each redirect hop checked; with the VPN off, as before.
shutil.copy(HERE / "web_route.py", APP / "utils" / "binarystar_web_route.py")
edit("retrieval/web/utils.py",
     "    async def _intercept_navigation(self, route, session):\n"
     "        req = route.request\n"
     "        if req.resource_type in _DROPPED_RESOURCE_TYPES:\n"
     "            await route.abort()\n"
     "            return\n",
     "    async def _intercept_navigation(self, route, session):\n"
     "        req = route.request\n"
     "        if req.resource_type in _DROPPED_RESOURCE_TYPES:\n"
     "            await route.abort()\n"
     "            return\n\n"
     "        from open_webui.utils import binarystar_web_route\n\n"
     "        if binarystar_web_route.browser_walled():\n"
     "            try:\n"
     "                if await binarystar_web_route.public(req.url):\n"
     "                    await binarystar_web_route.through_browser(route, timeout=self._request_timeout())\n"
     "                else:\n"
     "                    await route.abort()\n"
     "            except Exception as e:\n"
     "                log.debug('Playwright loader could not fetch %s: %s', req.url, e)\n"
     "                try:\n"
     "                    await route.abort()\n"
     "                except Exception:\n"
     "                    pass\n"
     "            return\n")


# Screenshots of web pages (screenshot.py): the screenshot_page tool, for the models and people that
# have web search. Unlike search_web and fetch_url it needs no Web Search switch in the chat: a
# screenshot is asked for by name. It uses the playwright browser that reads pages.
shutil.copy(HERE / "screenshot.py", APP / "utils" / "binarystar_screenshot.py")
edit("utils/tools.py",
     "        builtin_functions.extend([search_web, fetch_url])\n",
     "        builtin_functions.extend([search_web, fetch_url])\n\n"
     "    from open_webui.utils.binarystar_screenshot import screenshot_page, offered as screenshot_offered\n\n"
     "    if (\n"
     "        is_builtin_tool_enabled('web_search')\n"
     "        and get_model_capability('web_search')\n"
     "        and await has_user_permission('web_search')\n"
     "        and await screenshot_offered()\n"
     "    ):\n"
     "        builtin_functions.append(screenshot_page)\n")


# The approval judge (gateway/approvals.py) gets a browser click as a bare element ref (@e12), not
# the button it is. With the chat and the user beside the call, it looks the ref up in that chat's
# Browser tab, so "Place order" waits for Allow and a plain link doesn't. It drops both before its
# model reads the call.
edit("utils/tool_permissions.py",
     "            'execution_context': {'tool_type': tool.get('type'), 'machine_id': metadata.get('machine_id')},\n",
     "            'execution_context': {'tool_type': tool.get('type'), 'machine_id': metadata.get('machine_id'),\n"
     "                                  'chat_id': metadata.get('chat_id'), 'user_id': metadata.get('user_id')},\n")

# The Assistant (webui-models.py) reads mail that strangers write, so its memories change only through
# update_memory, which waits for the user's Allow (approvals.py): no background review of its chats,
# which would save what it read there with nobody asked. Recall stays, and other models keep the review.
edit("utils/memory.py",
     "    if not model_allows_memory(model):\n"
     "        return\n"
     "\n"
     "    features = metadata.get('features') or {}\n"
     "    if not features.get('memory'):\n"
     "        return\n",
     "    if not model_allows_memory(model) or (model or {}).get('id') == 'assistant':\n"
     "        return\n"
     "\n"
     "    features = metadata.get('features') or {}\n"
     "    if not features.get('memory'):\n"
     "        return\n")

print("patch.py: the Assistant's memories only with Allow, the approval judge's browser lookups, temporary chats (and their machine), the VPN badge's route, the assistant's notifications, the picture size, poses, references, progress and songs patched")


# A reply stuck on a tool that refuses it goes on without that tool (stuck_tools.py).
shutil.copy(HERE / "stuck_tools.py", APP / "utils" / "binarystar_stuck_tools.py")
edit("utils/middleware.py",
     "                        final_answer_requested = bool(stop_reason) or (\n",
     "                        from open_webui.utils.binarystar_stuck_tools import without_stuck_tools\n\n"
     "                        new_form_data = without_stuck_tools(new_form_data, full_output(), metadata.get('tools', {}))\n"
     "                        final_answer_requested = bool(stop_reason) or (\n")

# Pictures from the assistant's tools that are for the person (tool_pictures.py): a map from show_map is
# put with the message's files and shown, where Open WebUI would give it to the model alone.
shutil.copy(HERE / "tool_pictures.py", APP / "utils" / "binarystar_tool_pictures.py")
edit("utils/middleware.py",
     "                                # LLM-only: add as input_image part, not frontend display output.\n"
     "                                image_url = await store_tool_result_image(request, file_item['url'], metadata, user)\n"
     "                                output_parts.append({'type': 'input_image', 'image_url': image_url})\n",
     "                                # LLM-only: add as input_image part, not frontend display output.\n"
     "                                image_url = await store_tool_result_image(request, file_item['url'], metadata, user)\n"
     "                                output_parts.append({'type': 'input_image', 'image_url': image_url})\n"
     "                                from open_webui.utils.binarystar_tool_pictures import show_tool_picture\n\n"
     "                                await show_tool_picture(response_tool_calls, result, image_url, metadata, event_emitter)\n")
# A picture the tool result already stored as a file (an MCP image is, before this point) takes this way.
edit("utils/middleware.py",
     "                                display_files.append(file_item)\n"
     "                                if file_item.get('type') == 'image' and file_item.get('url'):\n"
     "                                    output_parts.append({'type': 'input_image', 'image_url': file_item['url']})\n",
     "                                display_files.append(file_item)\n"
     "                                if file_item.get('type') == 'image' and file_item.get('url'):\n"
     "                                    output_parts.append({'type': 'input_image', 'image_url': file_item['url']})\n"
     "                                    from open_webui.utils.binarystar_tool_pictures import show_tool_picture\n\n"
     "                                    await show_tool_picture(response_tool_calls, result, file_item['url'], metadata, event_emitter)\n")

# {{CURRENT_DATE}}, {{CURRENT_DATETIME}} and {{CURRENT_WEEKDAY}} in the account's own timezone (Settings >
# General, the one its automations are scheduled in), not the server's (UTC). A chat in the browser sends
# its local time anyway; an automation has no browser, so the Evening wrap-up at 21:00 Pacific, already the
# next day in UTC, wrote about the wrong "today" and "tomorrow".
edit("utils/task.py",
     "    # Get the current date\n"
     "    current_date = datetime.now()\n",
     "    # Get the current date\n"
     "    current_date = datetime.now()\n"
     "    try:\n"
     "        from zoneinfo import ZoneInfo\n\n"
     "        _bstar_tz = user.get('timezone') if isinstance(user, dict) else None\n"
     "        if _bstar_tz:\n"
     "            current_date = datetime.now(ZoneInfo(_bstar_tz)).replace(tzinfo=None)\n"
     "    except Exception:\n"
     "        pass\n")

# The live connection (Socket.IO) takes the page's own host, whatever address it was opened at (the HTTPS
# Tailscale name, pollux:3000, pollux.local:3000), and refuses other sites. Open WebUI would take only the
# CORS_ALLOW_ORIGIN list, which then had to name every address; with '*' it took any site.
edit("socket/main.py",
     "SOCKETIO_CORS_ORIGINS = '*' if CORS_ALLOW_ORIGIN == ['*'] else CORS_ALLOW_ORIGIN\n",
     "SOCKETIO_CORS_ORIGINS = '*' if CORS_ALLOW_ORIGIN == ['*'] else CORS_ALLOW_ORIGIN\n\n\n"
     "def _bstar_same_host(origin, environ=None):\n"
     "    from urllib.parse import urlsplit\n\n"
     "    if not origin:\n"
     "        return False\n"
     "    if origin in CORS_ALLOW_ORIGIN:\n"
     "        return True\n"
     "    env = environ or {}\n"
     "    hosts = {env.get('HTTP_HOST', ''), env.get('HTTP_X_FORWARDED_HOST', '').split(',')[0].strip()} - {''}\n"
     "    return urlsplit(origin).netloc.lower() in {h.lower() for h in hosts}\n\n\n"
     "if SOCKETIO_CORS_ORIGINS != '*':\n"
     "    SOCKETIO_CORS_ORIGINS = _bstar_same_host\n")
