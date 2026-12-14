# Temporary chats

The chat page's **Temporary Chat** keeps the conversation only in the browser tab. So it is never taken for a chat that is kept, it looks different (`gateway/open-webui/brand/custom.css`): a hatched band runs under the top bar, the message box is dashed with a hatched head and a **Temporary · not saved** tag on its top edge, what you sent sits behind a dashed bar, and the Temporary Chat toggle (Save Chat, once the first message is sent) is filled in.

A kept chat has none of these. Stock Open WebUI still saved a good deal of what a temporary chat made, and here (`gateway/open-webui/`, applied when `make gateway` builds `binarystar/open-webui`) it doesn't:

- Pictures, edits, videos and audio made in a temporary chat go to RAM (a tmpfs in the container) and an in-memory list instead of `data/uploads` and a database row that held the prompt. They still show, play, download and edit as usual. They are deleted an hour after they were made (a timer checks every minute), when the container restarts, or at once with the **Clear temporary files** button (a trash can) under any reply, which also empties the read-aloud and voice-input caches. Deleting them early means pictures already shown in an open temporary chat no longer load. If that folder is ever not RAM, making a picture in a temporary chat fails rather than writing to disk.
- A temporary chat gets only the model tools that save nothing (`TEMPORARY_CHAT_TOOLS` in `private_chats.py`): it can read your memories, notes and chats, search the web and make pictures, but not save a memory or note, add a calendar event, task or automation, or change a skill, tool or model. A tool a new Open WebUI adds stays out until it is listed there.
- A temporary chat never uses the models' terminal (`open-terminal`), even if one is picked in the chat box: the model gets no terminal tools, and the chat's pictures aren't copied there.
- Web search in a temporary chat hands the pages to the model without storing them in the vector database.
- For every chat, the read-aloud cache (each spoken text, as MP3 and JSON) and voice input's recordings are kept in RAM for an hour at most, and generated PNGs no longer carry their prompt (stable-diffusion.cpp writes it into the file). `gateway/videos.py` drops a video as soon as Open WebUI has fetched it.

## What remains

What still remains, on purpose or out of reach:

- LiteLLM's usage rows: one per request, with the time, model, token counts, key and caller address, never the text.
- Files you attach to a temporary chat: the page uploads them without saying the chat is temporary, so they are saved and indexed like any upload. Attach nothing private to a temporary chat.
- Code the model runs in the `jupyter` container can write files to its home folder there.
- Swap is in compressed RAM (`host/zram.sh`), so memory isn't written to disk there either.

## Check a WebUI upgrade

Each change in `patch.py` finds its place by an exact piece of Open WebUI's code, so an Open WebUI update that moves one stops the build with the file and the text it looked for, and the running image stays as it was. After changing either file, check a temporary chat with a word that appears nowhere else (text, a picture, a video, a web search, "save this to memory"), then search pollux for it: `sudo grep -rl <word> /var/lib/docker/volumes /var/lib/docker/containers` and `docker exec litellm-db pg_dump -U litellm litellm | grep -c <word>` should find nothing, and no new file should appear under `data/uploads`.
