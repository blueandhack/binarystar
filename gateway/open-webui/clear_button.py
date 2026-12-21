"""
title: Clear temporary files
description: Deletes now the pictures, videos and audio your temporary chats made, and the read-aloud and voice-input caches. Otherwise they go when the chat ends.
"""
# Binary Star (gateway/open-webui): an Action, so Open WebUI shows it as a button under each reply.
# gateway/webui-models.py installs it, on for every model. The files are only ever in RAM
# (private_chats.py, README "Temporary chats"); this deletes them sooner.


class Action:
    icon_url = (
        "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAy"
        "NCIgZmlsbD0ibm9uZSIgc3Ryb2tlPSIjODg4IiBzdHJva2Utd2lkdGg9IjEuOCIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJv"
        "a2UtbGluZWpvaW49InJvdW5kIj48cGF0aCBkPSJNNCA3aDE2TTEwIDExdjZNMTQgMTF2Nk02IDdsMSAxMmEyIDIgMCAwIDAgMiAy"
        "aDZhMiAyIDAgMCAwIDItMmwxLTEyTTkgN1Y0aDZ2MyIvPjwvc3ZnPg=="
    )

    async def action(self, body: dict, __user__: dict = None, __event_emitter__=None):
        from open_webui.utils.private_chats import clear

        files, audio = clear((__user__ or {}).get("id"))
        if __event_emitter__:
            # brand/temporary-chat.js (CLEARED) shows these words in Chinese: change both together
            await __event_emitter__({"type": "notification", "data": {
                "type": "success",
                "content": f"Cleared {files} temporary chat file{'s' * (files != 1)} and "
                           f"{audio} read-aloud or voice file{'s' * (audio != 1)}. Pictures already "
                           "shown in an open temporary chat no longer load."}})
