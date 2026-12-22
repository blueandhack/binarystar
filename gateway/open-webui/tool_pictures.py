"""Pictures from the assistant's tools that are for the person, not only the model (patch.py).

Open WebUI gives a picture in an MCP tool's result to the model alone: it stores it and adds it to the
model's next turn, and the page doesn't show it. A map from show_map (gateway/assistant/maps.py) is made to be
seen, so it is also put with the message's files, like a screenshot (screenshot.py), and the page is told.
"""
SHOWN = ("show_map",)       # the tools whose pictures the person sees; the rest stay the model's


async def show_tool_picture(calls, result, url, metadata, emit):
    from open_webui.models.chats import Chats
    from open_webui.utils.chat_id import is_saved_chat_id

    name = next((c.get("name", "") for c in calls if c.get("call_id") == result.get("tool_call_id")), "")
    if not url or not any(name == n or name.endswith("_" + n) for n in SHOWN):
        return
    files = [{"type": "image", "url": url}]
    chat_id, message_id = metadata.get("chat_id"), metadata.get("message_id")
    if is_saved_chat_id(chat_id) and message_id:
        saved = await Chats.add_message_files_by_id_and_message_id(chat_id, message_id, files)
        if saved is not None:
            files = saved
    if emit:
        await emit({"type": "chat:message:files", "data": {"files": files}})
