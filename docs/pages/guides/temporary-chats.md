---
title: "Open WebUI temporary chats and file retention"
description: "See where temporary chat files and generated media live, what Save Chat keeps and which files the nightly NAS backup excludes."
---

# Temporary chats

Turn on **Temporary Chat** before sending the first message. Look for the hatched band, dashed message box and **Temporary · not saved** label. Open WebUI keeps the conversation in the browser tab. Choose **Save Chat** to keep it in your history before leaving the page.

Open WebUI stores generated files in RAM. The [NAS backup](../operations/backups.md#what-the-backup-includes) skips this temporary storage. **Save Chat** moves the files you keep into regular uploads, which are backed up. Older archives made before this exclusion may still contain temporary media.

## Keep or clear files

| Action | What happens |
| --- | --- |
| **Save Chat** | Saves the conversation and moves the generated files it references into `data/uploads`. Each file gets a database record with its name, type and size. |
| Leave the chat, close the tab or reload | The browser tells the server to delete that chat’s temporary files. If the message never arrives, the expiry rules below apply. |
| **Clear temporary files** under a reply | Deletes **your temporary files across all chats**, including other open tabs. It also clears entries older than a minute from the shared voice-input and read-aloud caches. |
| Restart Open WebUI (`make gateway`) | Clears the temporary files and audio caches for everyone. An open temporary chat goes on: its next message works, but pictures made before the restart no longer open, and an edit has to start from a new upload. |

The tab checks in every two minutes, even in the background. After 30 minutes without a check-in the server expires the files. A sleeping phone can wake up with the text still visible and the pictures gone. Before the first check-in, the fallback lifetime is one hour. Each file has a maximum lifetime of 12 hours. The shared RAM folder holds up to 4 GB.

Which user owns which open temporary chat is the one thing written to disk: `data/binarystar-temporary-chat-owners.json`, keyed by a hash of the chat's id, with no content, for up to 24 hours. Open WebUI kept it only in memory, so after a restart the next message in an open temporary chat failed with "Temporary chat expired or unavailable".

`gateway/open-webui/private_chats.py` checks that the folder is a tmpfs before writing. It uses `TEMPORARY_CHAT_IDLE`, `TEMPORARY_CHAT_TTL` and `TEMPORARY_CHAT_MAX_AGE` for those limits and sweeps expired files every minute. The browser sends check-ins from `brand/temporary-chat.js`.

## Attachments and tools

- With the default upload setting, the browser sends document text in full and pictures inline with the message. Open WebUI skips the file library and search index for those attachments. A machine configured with `chat_uploads: filesystem` can still receive uploads on its disk.
- For [Wan 2.2 video to video](video.md#wan-22) or [either Animate model](video.md#wan-animate), attach the source clip to the message that requests the edit. The browser holds the clip in memory for up to 30 minutes and sends it directly to the video tool on that turn. Its bytes stay out of the chat model’s text and later turns. Attach the original again for another edit.
- The model can read memories, notes and chats. It cannot save a memory or note, schedule a task, or change a skill, tool or model. New built-in tools stay unavailable until added to `TEMPORARY_CHAT_TOOLS`.
- The [models’ terminal](terminal.md) stays disconnected even if selected. Code run in Jupyter can still write files in its container.
- [Web search](chat.md#web-search-in-the-chat-page) sends queries to external engines. Retrieved pages go to the model without being stored in the vector database.

## What remains

LiteLLM records usage metadata including the time, model, token counts, key identifier and caller address. The lab keeps swap in [compressed RAM](../start/hardware.md#swap-and-recovery). In all chats, the voice caches expire after an hour, generated PNGs have the prompt metadata removed, and the video bridge drops its copy once Open WebUI fetches it.

After **Save Chat**, the usual [file deletion rules](chat.md#media-and-code) apply. A file shared with another chat or a knowledge base stays available there.

## Check a WebUI upgrade

The build stops if `gateway/open-webui/patch.py` cannot find the code it expects. After a successful upgrade, test a temporary chat with a unique, non-sensitive word. Try an attachment, a picture, a video, a search and a request to save a memory. Check that no memory or new file under `data/uploads` appears.

On pollux, replace `test-marker` with that word. Expect no matching files and a count of zero. These checks cover local Docker storage and LiteLLM’s database. Check [backup archives](../operations/backups.md#what-the-backup-includes) separately.

```sh
sudo grep -rl -- 'test-marker' /var/lib/docker/volumes /var/lib/docker/containers
docker exec litellm-db pg_dump -U litellm litellm | grep -c -- 'test-marker'
```
