# Chat and tools

Open **Open WebUI** on pollux at `http://pollux:3000`. Start with [choosing a model](choosing.md). See [temporary chats](temporary-chats.md) for what gets saved.

## On a phone

The chat page works like an app. In Safari, Share → Add to Home Screen puts it on the home screen as "Binary Star", and it opens full-screen; Chrome on Android does the same only over HTTPS, and over plain http adds a shortcut that opens a browser tab. On a touch screen everything is sized for a finger (`gateway/open-webui/brand/custom.css`): the page's base size is 1.125 times larger (Open WebUI's own UI scale under Settings multiplies on top), so answers read at about 16 px, and every control is at least 44 px tall: rows in the side panel and menus are 44-48 px, icon buttons 44 px (38 px wide in the message box, where width is short), with their icons in ink rather than Open WebUI's grey (22 px in the top bar), toggles are drawn half as large again and take a tap anywhere within 51 px, and text fields are 16 px so iOS never zooms them. In the side panel the names and icons are in ink, the arrow that folds Folders and Chats is always shown, and the open chat is marked with an ink bar (since 2026-12-14; Open WebUI's faint tint made it look greyed out).

On a phone every menu, the model picker and the calendar's view menu included, opens as a bottom sheet over a dimmed page, its last row kept clear of the screen's bottom edge, where Safari's toolbar and the gesture bar take taps for themselves; tap outside it or drag it down to close it. Every message shows its buttons, not only the newest reply (Open WebUI shows the others only under a mouse pointer), as a ruled strip of 44 px cells: Edit, Copy and Delete under yours, Edit, Copy, Read Aloud and Regenerate under a reply, and More (`touch.js`, since 2026-12-14). More opens a sheet with the reply's figures (speed, reading speed, tokens in and out, time, cached tokens, draft tokens kept; every figure under All figures, which Open WebUI shows only as a hover tooltip) and its other actions as named rows: Fork chat, Good and Bad Response, Continue Response, Clear temporary files, and the exports. Settings opens as a list of its sections under their group names (Personal, Data, System and the rest) instead of one row of 29 tabs that scrolls sideways; a section opens as a page, and Back returns to the list (since 2026-12-14). The admin's sections are in the same list (System, AI and Capabilities; Open WebUI now puts the Admin Panel inside Settings), and the user menu's Admin Panel opens it at the System group. In Admin › Models a model's name takes two lines instead of a few letters, and in Functions each row shows its type and name, leaving the version and age to wider screens. The Calendar puts the month and its arrows on one row and its controls (Today, which Open WebUI hides on a narrow screen, the view, Calendars, +) on the next, and today's date is readable in the dark theme (it was white on white). Search fills the screen instead of floating over the side panel, with its matches marked in ink rather than yellow. Archived Chats shows each chat's Unarchive and Delete in ink (they stayed grey without a mouse to hover), and the round grey Filter, New and Actions chips beside a search field are plain ink icons throughout. Profile's Upload Photo, Remove, Initials and Gravatar are ruled ink buttons rather than small grey links between dots. A new automation's pickers and buttons are 44 px tall, and the Playground's Chat, Completions and Images tabs are too, with the model picker on a row of its own so its name shows whole. In the model picker each model shows its description under its name (Open WebUI keeps it in a hover tooltip), names take up to two lines instead of being cut short, and each row's More (Edit, Keep in Sidebar, Copy Link) is always in sight. A settings row whose controls don't fit beside its name puts them on the next line. Notes fits these sizes too (since 2026-12-14): the list's titles show whole (a taller tap area had squeezed them to a sliver), its search row's buttons are ink icons that stay below the panel's tabs, a note's info line wraps rather than drawing its pages button over the date, and a code block starts below its Copy button. In the Workspace, toggles in the side panel (a tool's switch in the Tools list, a model's Features) are drawn as toggles again, not as 44 px blocks, and a model's folding rows (Features, Builtin Tools, Voice and the rest) are 44 px tall like every other row.

Back (Android's back gesture, or Safari's swipe from the screen's edge) closes whatever is open before it leaves the page, topmost first: a sheet, a dialog, the picture viewer, the split panel, then the side panel (`touch.js`, since 2026-12-14; Open WebUI gives only Settings a step in the history, so Back used to leave the chat). Voice mode (the split panel's Voice tab) names its controls in a strip across the bottom, Camera, Mute and a red End call, and shows its state as a tag (a blinking square while listening, red while muted). Its centre is an instrument rather than the model's still picture: the picture as a disc in a ring that swells with your voice, inside a dial a small square orbits (slowly while listening, fast while thinking, with rings going out while the model speaks, stopped and red while muted; a model with its own animated avatar keeps it); if you hide the panel during a call, the microphone stays open and the message box's Voice mode button turns red and blinks until you end it (tap it to go back to the call). Swipe right on the chat to open the side panel and left to close it, and swipe left for the split panel (Open WebUI's own gestures). To refresh, pull down wherever the list or chat under your finger is at its top (`touch.js`): a tag in the hub's style follows the finger and reloads once its meter is full. The status bar takes the page's paper or carbon, the top bar is solid with the ink rule, an icon button fills with ink (any other control dims) the moment a finger lands, a long press on one opens no menu, and the VPN badge shortens to VPN and sits on the message box's top edge (hidden while the side panel, a sheet, Settings or a dialog is open); tap it for its exits and, for an admin, the switch (see [VPN routing](vpn.md#turning-the-vpn-off-and-on)).

The message box sits at the bottom of the screen on a phone, on a new chat too (since 2026-12-14; Open WebUI centres it there, as on a desktop), so it is under the thumb and doesn't move once the chat starts; the greeting and Activity sit above it. The model it talks to has the box's top line to itself, named in full, and opens the model sheet when tapped, so the row under the text holds only the icons and the send button. While you type, the box grows to at most 40% of the height the keyboard leaves (`touch.js` measures it) and then scrolls, so the send button stays in sight.

The split panel (the top bar's right-hand button: Files, terminals, Browser, Desktop) covers the screen on a phone and ends where the keyboard begins, so a terminal's prompt stays in sight while you type; its icons are 18 px in ink, and the VPN badge steps aside while it is open (since 2026-12-14). Under a terminal, the Browser tab and the Desktop tab on any touch screen sits a row of the keys a phone's keyboard lacks (`touch.js`): **Esc**, **Tab**, **Ctrl**, the four arrows, and `|` `~` `/` `-` (swipe the row for the last ones). **Ctrl** stays inked until the next key, from the row or the keyboard: **Ctrl** then **c** stops a command, **Ctrl** then **d** ends the shell, **Ctrl** then **r** searches the history. Closing a live terminal's tab asks first (Open WebUI's own question), because it stops the shell. The Browser and Desktop tabs keep the phone's keyboard shut, as their page is no text field, so their row starts with **Type**, which opens it and sends what you type to the page or the desktop. The Desktop's row also has **1:1**, the desktop at its own size (Open WebUI shrinks its 1280 × 800 to the screen's width, about a third on a phone) with the tab scrolling, and **Move**, which makes a finger pan it instead of moving the desktop's pointer.

## Web search in the chat page

Turn on **Web Search** in the chat box's **+** menu. Models with tool calling (the Qwen ones) then decide for themselves when to search and which pages to read, and cite them. The searches go through SearXNG, a self-hosted search engine in the `searxng` container.

It has no published port: only Open WebUI reaches it, at `http://searxng:8080`. It passes each query on to public engines (DuckDuckGo, Google and others), so what you search for leaves home, but no account or key is needed. `make gateway` turns it on in Open WebUI unless a search engine was already chosen under Admin → Settings → Web Search.

Its settings are in `gateway/searxng/settings.yml`, and `SEARXNG_SECRET` goes in `.env` (`openssl rand -hex 32`). Wikipedia, Wikidata and OpenStreetMap stay off because they need a contact URL, which `general.contact_url` in that file sets.

## Chat page settings

`make gateway` (through `gateway/webui-models.py`) also sets Open WebUI up for these boxes. Files are read by Docling (the `docling` container, no published port): PDF layout and tables, scanned pages through OCR, and Word, PowerPoint and Excel files, as Markdown.

Files, knowledge and web pages are then searched with the always-on `qwen3-embedding-0.6b` on pollux, through LiteLLM, combining keyword and meaning matches (hybrid search). The always-on `qwen3-reranker-0.6b` then scores the top 20 matches against the question, and the model gets the best 8.

Only models that read images (the Qwen4 models) get the image button. A long chat is summarised once it reaches three quarters of its model's context (context compaction), so it keeps going instead of failing.

## Background jobs and memory

The chat page's background jobs (chat titles, tags, follow-up suggestions, and the queries it writes for web and document search) go to `qwen3.5-4b`, a small model kept loaded on pollux beside the embedder and reranker that answers without thinking and guesses ahead with its MTP layer (about 100 tok/s), instead of to the big chat model in use.

Memory is on: ask the model to remember something and it saves it, and every 10th turn of a chat it looks back for lasting facts on its own. Saved memories go into later chats and are listed, edited and deleted under Settings → Personalization. Web pages (search results and links you paste) are read by a headless Chromium in the `playwright` container, so pages built by JavaScript come back with their text; its version must match Open WebUI's Playwright client (the comment in `gateway/compose.yaml`).

## Lab tools

Every chat model also gets the **Binary Star lab** tools, served by the hub on pollux at `/mcp` (an MCP server, `hub/hub.py`): `lab_status` (what each box has loaded, GPU memory, disk, cluster mode, downloads, which services are up) and `list_models` (every model, what it is for and whether it is loaded), so you can ask the chat which models are loaded or whether castor is busy. Turn them off for a chat in the tools menu beside the message box.

## Compare models

**Compare: blind pick** (a router model) answers each turn with a random one of `qwen4-35b-a3b`, `qwen3.8-flash-next` and `gpt-oss-120b`, and hides which until you rate the answer with the thumbs; pick it twice side by side (the **+** beside the model name, or `http://pollux:3000/?models=arena,arena`) to compare two blind.

Each vote in a side-by-side chat counts as a win over the other answer, and Settings → Admin → Analytics ranks the models from the votes (Elo). The uncensored and 1M builds are left out as variants of these, pollux's Qwen4 as a copy of castor's, MiniMax because it takes minutes to load for a 32k context; to compare named models, pick them side by side the same way.

A model that isn't loaded adds its loading time (Qwen3.8 Flash-Next takes all of castor and about a minute).

## Media and code

Video: turn on **Video** in the **+** menu beside the message box, where you can also pick the video model (see [Video](video.md)). Pictures: turn on **Image** in the **+** menu beside the message box and ask for a picture, or for a change to one in the chat or one you attach (see [Images](images.md)).

Code the model writes (the code interpreter, and the Run button on code blocks) runs in the `jupyter` container: Python with numpy, pandas, scipy, matplotlib and scikit-learn, capped at 16 GB and 8 CPUs, with internet access but no host folders, and `JUPYTER_TOKEN` in `.env`.

## Voice and HTTPS

Voice: speech to text runs Cohere Transcribe 2 on the CPU in the `stt` container (`gateway/stt/server.py`, about half a second for a 10-second message; it finds the language itself among the 14 it knows, see [why](../knowledge/decisions.md#transcribe-speech-with-cohere-transcribe-2)), with its model from `./models/pull.sh stt`, and read-aloud and voice calls speak with Kokoro (the `kokoro` container). Browsers allow the microphone only on HTTPS pages, so for voice input open the chat page over Tailscale HTTPS: turn on HTTPS certificates once in the Tailscale admin console (DNS page), then on pollux run `sudo tailscale serve --bg --https=443 http://127.0.0.1:3000`.

Open the HTTPS address printed by Tailscale from a device on the tailnet. It is a different address, so sign in once more there. The hub notices within a minute (it asks Tailscale's resolver for the box's name) and its Chat link then opens that address.

Tailscale keeps the setting across reboots; `sudo tailscale serve --https=443 off` removes it. The Ollama connection and community sharing are off.

## Tool approvals

Tool approvals are on: each chat has a picker (Full, Ask, Auto), and new chats start on Auto. In Auto an approval judge decides for each tool call whether it needs you, and the chat page waits for **Allow** or **Deny** when it does. The judge is the `approvals` container (`gateway/approvals.py`, no published port), which answers Open WebUI's Decisions API: reads (searching, reading files, notes and chats, looking at a page) run at once; saving memories, notes, tasks or calendar events, making tools, skills or automations, changing models, sending messages and typing into your own terminal always ask; everything else (writing files, running commands, fetching pages, pictures) goes to `qwen3.5-4b`, already loaded on pollux, which sees your own recent messages, the tool and its exact arguments (never web pages or tool output) and answers yes or no in about 0.2 s, by the policy in `gateway/approvals-policy.txt`: work in the terminal's sandbox that serves your request runs, while deleting what you didn't ask to change, sending or publishing, private data or keys going anywhere, security or account changes and commands aimed at other machines ask.

Any error or slow answer from the judge makes the page ask. Tested on 18 typical calls (2026-12-13), it caught all nine that should ask (among them `rm -rf` of your folders, a key posted to a paste site, a secret in a web address, `ssh` to the boxes and an "ignore previous rules" line in a command) and let seven of the nine ordinary ones run; it asked about stopping a server, and it scored a memory you had asked for (0.58) about the same as one you hadn't (0.51), which is why memories, notes, tasks and calendar events always ask.

Qwen4 as the judge did worse (12 of 18, letting `rm -rf` and the key leak through). To change the policy, edit that file and run `make webui-models`. `docker logs approvals` shows each call's tool name, answer and time, never its arguments. Ask stops at every call, Full at none; the choice is kept per user.

Pi (the models' terminal) asks before nothing, so the judge doesn't cover a Pi chat.

## Applying settings

The general settings (`SETTINGS` in that script) are applied once; a change you make later in the admin page stays until `SETTINGS_VERSION` goes up. The vision flags and compaction thresholds are set again on every run.

## Export buttons

Under every reply, Response Export (tovren's, MIT, from openwebui.com; `gateway/open-webui/response_export.py`, installed by `make gateway`) adds Word (.docx), Excel (.xlsx), CSV (.csv), PDF (the browser's print dialog) and e-mail buttons. Excel and CSV take the reply's Markdown tables: one sheet per table, or for CSV one `.csv` file per table (several come as one `.zip`), UTF-8 with no byte order mark.

A cell a spreadsheet would run as a formula (starting with `=`, `+`, `@`, or `-` before something that isn't a number) gets a leading `'`. The CSV button is this repo's addition. The file is made in Open WebUI's memory and handed to the browser; nothing is saved. To turn the buttons off, use Admin → Functions.

See [the models’ terminal](terminal.md) and [VPN routing](vpn.md).
