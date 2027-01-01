---
title: "Open WebUI chat, voice, search and tool settings"
description: "Configure web search, voice, tool approvals and chat memory in Open WebUI. Compare local models and export their replies."
---

# Chat and tools

Open `http://pollux:3000` over Tailscale or `http://pollux.local:3000` at home. The features below use the [Phase 2 gateway](../start/two-nodes.md). For voice input, open the [HTTPS address](#voice-and-https).

1. [Choose a model](choosing.md). Use **Everyday** to read pictures, or **Second opinion** if you have only installed the pollux preset.
2. Open **+** beside the message box to attach a document, choose tools or turn on [Image](images.md) or [Video](video.md). Tap the model name beside Image or Video to change the generator.
3. Check [Tool Permissions](#tool-approvals) before giving a model a task. For a downloadable file or a browser session, select the [terminal](terminal.md#enable-the-terminal).

For a conversation outside the chat history, turn on [Temporary Chat](temporary-chats.md) before the first message. Generated media stays out of nightly backups unless you save the chat.

## On a phone

Open the [HTTPS address](#voice-and-https) and install it: in Safari, **Share → Add to Home Screen**; in Chrome on Android, **⋮ → Add to Home screen → Install**. It opens full-screen as **Binary Star**, with the eclipse as its icon (`gateway/open-webui/brand/manifest.webmanifest`, which replaces Open WebUI's own manifest). On Android, a long press on the icon offers **New chat** and **Temporary chat**. Over plain HTTP, Chrome's shortcut opens a browser tab instead.

When pollux doesn't answer (the phone is off Tailscale, or Open WebUI is restarting after `make gateway`), the app shows a page that says which, in place of a blank screen. It checks every 5 s and opens the chat again by itself (`gateway/open-webui/brand/sw.js` and `offline.html`). The service worker handles only page loads and caches only that page, so a deploy never leaves a phone on old scripts. It works only over HTTPS.

- **Choose a model.** Tap the name above the message box. Each row shows the model’s description. Use **More** on the row to edit it, keep it in the sidebar or copy its link.
- **Navigate.** Swipe right for the sidebar or left for the split panel. Tap outside a menu or drag it down to dismiss it. Back closes the topmost panel, dialog, picture or menu first. Pull down at the top of a list or chat to refresh. Refreshing ends a temporary chat.
- **Ask a follow-up.** The questions under the newest reply show in full, on every screen. Tap one to ask it, or tap **Edit** beside it to put it in the message box and change it first (`gateway/open-webui/brand/follow-ups.js`). Edit adds to any text already in the box and doesn't replace it. Tap the **Follow up** heading to fold the list away when it's in the way, and tap it again to open it. This browser remembers your choice for every reply until you change it; folded, the heading shows how many questions are waiting. To stop the suggestions altogether, turn off Follow-Up Auto-Generation in Settings → Interface.
- **Inspect a reply.** Tap **More** beneath it for speed, tokens, elapsed time and **All figures**. The same sheet offers exports, **Fork chat**, ratings, **Continue Response** and **Clear temporary files**.
- **Check the VPN.** Tap the [VPN badge](vpn.md#turning-the-vpn-off-and-on) after the model name to see the tool exits. Drag it to either edge to move it, or back to the highlighted top line to dock it. The device remembers its position.
- **End a call.** Hiding the Voice panel leaves the microphone open. The blinking red Voice mode button returns to the call. Tap **Mute** or **End call** there.
- **Change settings.** Open a section from the grouped list, then tap Back to return. In Admin, swipe wide Users and Analytics tables sideways. The name stays visible and a shaded edge indicates more columns.

The message box stays at the bottom and scrolls once it reaches 40% of the space above the keyboard. The split panel fills that space for Files, terminals, Browser and Desktop.

On touch screens the terminal has one row of keys under it: **Tab**, **Esc**, **Ctrl**, **^C** (interrupt), arrows and `|` `~` `/` `-` `_`. **Ctrl** applies to the next key. Closing the tab stops the shell. Browser and Desktop get a row too (**Esc**, **Tab**, **Ctrl**, arrows), where **Type** opens the keyboard. In Browser, a finger's drag scrolls the page and a flick carries on; a tap clicks; hold still for half a second, then drag, to select text; two fingers scroll and pinch as before. Desktop's zoom button steps through **Fit** (the whole desktop in the tab), **Fill** (the desktop as tall as the tab, scrolled sideways) and **1:1** (its own size); while zoomed, **Move** pans it without moving the pointer. On a phone, Browser is the one for reading and using websites, and the terminal for commands; Desktop is for the rare program that needs a window, best at **Fill** or with the phone turned sideways.

The touch controls, larger tap targets and keyboard layout live in `gateway/open-webui/brand/touch.js` and `custom.css`.

## Palettes, colour-blind aids and the icons

**Settings → Preferences** has four more rows under Open WebUI's **Theme** and **Colors** (`gateway/open-webui/brand/look.js`, since 2026-12-16). Each browser keeps its own choice, as it does for Theme.

- **Palette** sets the paper and ink, in seven choices: Print (the default), Graphite, Blueprint, Amber, Ledger, Night (pure black on the dark side, for OLED phones) and High contrast. Each palette has a light and a dark side, and Theme still picks which side shows. A palette also sets the colour that marks faults (VPN off, a muted microphone, End call, errors). The change applies at once, before the first paint of later loads. Colours you pick yourself under Colors take priority over any palette; choosing a palette clears them.
- **Colour-blind aids** gives everything that colour alone marks a shape as well. Fault text gets a wavy underline (links keep their straight one), red buttons get hatching, and a muted microphone gets a dashed ring.
- **Model icons** sets how the mark beside each model is drawn: the ring for a castor model, the split disc for pollux, both for Compare and Cluster. **Colour** (the default) draws them in castor's blue and pollux's amber with no background, deepened where needed so they read on the palette's paper. **Ink** draws them in the palette's ink, with no colour. **Tile** puts the colours on the dark square the icons used to have, and **Ink tile** puts the marks in the paper's colour on a square of ink. Icons of 32 px and smaller use a heavier mark (since 2026-12-18).
- **Home-screen icon** offers the eclipse in six colourings: Night (the default), Paper, Carbon, Print, Amber and Blueprint. Browser tabs always show the transparent eclipse. On an iPhone or iPad, choose in Safari, then **Share → Add to Home Screen**. iOS keeps the icon an app was added with, so to change it, choose again in Safari, add the page again, and remove the old app. You may need to sign in again in the new app. Android and computers install with the standard icon from the manifest.

Every palette is checked for typical and colour-blind eyes by `gateway/open-webui/check_palettes.py`, and the image build stops if one fails. On the paper of both sides, the ink must reach 7:1 and the muted grey 4.5:1. The fault colour must reach 4.5:1 and stay clearly apart from the ink, both for typical vision and under simulated protanopia, deuteranopia and tritanopia. With no colour vision at all, only its contrast is checked. Before these checks, the dark side's red read at 3.5:1, and at 2.4:1 for protanopes. The fault colour is now a deeper red on paper and a brighter one on carbon. Amber's is violet on the light side and blue on the dark side, because red can't be told from amber ink by red-green colour-blind eyes. Run the script after changing a palette:

```sh
python3 gateway/open-webui/check_palettes.py
```

## How long a model thinks

With Everyday (Qwen4 35B, on castor or pollux) or the [cluster mode](../start/cluster.md) model chosen, a **Thinking** button stands beside its name in the message box (`gateway/open-webui/brand/thinking.js`; DeepSeek since 2026-12-30, Everyday since 2027-01-01). The levels are hints, not limits: on some questions they all think about as long.

| Model | Levels | Starts on |
|---|---|---|
| Everyday: Qwen4 35B | Off, Low, High | High, the model's own default |
| DeepSeek (cluster mode) | Off, Low, Medium, High, Extra high, Max | Off, so it answers right away |

Everyday has no Medium, because its engine treats it as High, and no Extra high, because it thought less than High on both questions tried on 2027-01-01 (pollux, one run each). There, Low thought 70% less than High on one question and about as much on the other.

The choice counts from the next message, in every chat with that model, and each browser keeps its own. It goes with the message as `reasoning_effort`, in place of **Reasoning Effort** under the message box's **Model controls** and in Settings, so for these models those two do nothing. Other models have no button. To give one a button, check which levels its engine takes, then add it to `MODELS` in that file. No refusals (`qwen4-35b`) ignores `reasoning_effort`, so it can't use the button as it is.

## Web search in the chat page

Turn on **Web Search** in the chat box's **+** menu. Models with tool calling then decide for themselves when to search and which pages to read, and cite them. The searches go through SearXNG, a self-hosted search engine in the `searxng` container.

It has no published port: only Open WebUI reaches it, at `http://searxng:8080`. It passes each query on to public engines (DuckDuckGo, Google and others), so what you search for leaves home, but no account or key is needed. The icons beside a reply's sources come from the chat page itself, so your browser doesn't tell Google which sites an answer used (`gateway/open-webui/local_icons.py`). `make gateway` turns it on in Open WebUI unless a search engine was already chosen under Admin → Settings → Web Search.

Its settings are in `gateway/searxng/settings.yml`, and `SEARXNG_SECRET` goes in `.env` (`openssl rand -hex 32`). Wikipedia, Wikidata and OpenStreetMap stay off because they need a contact URL, which `general.contact_url` in that file sets.

## Screenshots of web pages

Ask any model with tool calling to show you a page: "take a screenshot of example.com", "what does the store's page look like on a phone?", "the whole page, top to bottom". It calls `screenshot_page`, and the picture shows above its reply; the model sees it too, so it can answer questions about it. It takes a few seconds (3 to 8 in tests). The tool needs no Web Search switch, only the Web Search permission that the person and the model already have.

- **Size:** a desktop window, 1280 pixels wide (the default), or a phone's screen (an iPhone's, at twice the pixels).
- **How much:** what the first screen shows (the default), or the whole page. A very long page is cut at about 11 megapixels (8,500 desktop pixels tall), which the chat models can still read.
- **Where it runs:** the `playwright` container's Chromium, the one that reads pages for web search. With the [VPN](vpn.md) on, the browser fetches the page through the page-reading tunnel, so the site sees a NordVPN address, not home's; with it off, Open WebUI fetches for it from home. It has no sign-ins and keeps nothing between screenshots: pages behind a login show their sign-in page, and cookie banners show as a first visit sees them.
- **Only public pages:** the address, every request the page makes and every redirect go through Open WebUI's web-fetch check (http or https, a public address). A page can't show or reach the lab, the home network or a box: anything else is dropped, and a page that leads there is refused with a short note. Web sockets, service workers, downloads and video are refused too.

The tool is `gateway/open-webui/screenshot.py`, wired in by `patch.py`.

## Chat page settings

`make gateway` (through `gateway/webui-models.py`) also sets Open WebUI up for these boxes. Files are read by Docling (the `docling` container, no published port): PDF layout and tables, scanned pages through OCR, and Word, PowerPoint and Excel files, as Markdown.

Files, knowledge and web pages are then searched with the always-on `qwen3-embedding-0.6b` on pollux, through LiteLLM, combining keyword and meaning matches (hybrid search). The always-on `qwen3-reranker-0.6b` then scores the top 20 matches against the question, and the model gets the best 8.

Qwen4 models can inspect attached pictures, and so can DeepSeek in [cluster mode](../start/cluster.md) (since 2026-12-30). If you switch to a text-only model, it gets a note and the picture’s address. It can still ask the [image tool](images.md#sizes-and-uploads) to edit that picture. Open WebUI summarises earlier messages when a chat reaches three quarters of its model’s context.

The chat page also works in Chinese (Settings → General → Language: 简体中文 or 繁體中文). Binary Star's look finds Open WebUI's buttons by their names, which Open WebUI translates, so the image build adds each name's Chinese wording from that Open WebUI's own translations (`gateway/open-webui/locale_labels.py`); a rule written for "Follow up" also matches 追问 and 追問. Binary Star's own additions speak Chinese too, Simplified or Traditional as Open WebUI is set: the VPN badge, the follow-ups' Edit, the + menu's Size, Pose and References (with the collections' and categories' names), the picture viewer, the video and music players, the voice picker, the palette and icon choices and the notifications and Gmail section under Settings → Preferences, the phone's reply sheet and keys bar, the Temporary label, the progress and finished lines under a picture, video or song (`图片由 Qwen-Image 生成，用时 45 秒`), the toast after Clear temporary files, the Assistant's test notification, and the page shown when pollux doesn't answer. `gateway/open-webui/brand/lang.js` says which language that is; each script carries its own words. The server still writes the toast and the test notification in English, and the page puts them in Chinese (`temporary-chat.js`, `sw.js`: change their words with `clear_button.py` and `gateway/assistant/`). What stays English: names that come with the data (a pose's or reference's own name, a voice's name), what the model reads (the chip labels in a message, `Pose · …`), and the Assistant's other notifications, which are what its model wrote.

## Background jobs and memory

The chat page's background jobs (chat titles, tags, follow-up suggestions, and the queries it writes for web and document search) go to `qwen3.5-4b`, a small model kept loaded on pollux beside the embedder and reranker that answers without thinking and guesses ahead with its MTP layer (about 100 tok/s), instead of to the big chat model in use.

Memory is on: ask the model to remember something and it saves it, and every 10th turn of a chat it looks back for lasting facts on its own. Saved memories go into later chats and are listed, edited and deleted under Settings → Personalization. Web pages (search results and links you paste) are read by a headless Chromium in the `playwright` container, so pages built by JavaScript come back with their text; its version must match Open WebUI's Playwright client (the comment in `gateway/compose.yaml`).

## Lab tools

Every chat model also gets the **Binary Star lab** tools, served by the hub on pollux at `/mcp` (an MCP server, `hub/mcp.py`): `lab_status` (what each box has loaded, GPU memory, disk, cluster mode, downloads, which services are up) and `list_models` (every model, what it is for and whether it is loaded), so you can ask the chat which models are loaded or whether castor is busy. Turn them off for a chat in the tools menu beside the message box.

## Compare models

**Compare: blind pick** (a router model) answers each turn with a random one of `qwen4-35b-a3b`, `qwen3.8-flash-next` and `gpt-oss-120b`, and hides which until you rate the answer with the thumbs; pick it twice side by side (the **+** beside the model name, or `http://pollux:3000/?models=arena,arena`) to compare two blind.

Each vote in a side-by-side chat counts as a win over the other answer, and Settings → Admin → Analytics ranks the models from the votes (Elo). The uncensored and 1M builds are left out as variants of these, pollux's Qwen4 as a copy of castor's, MiniMax because it takes minutes to load for a 32k context; to compare named models, pick them side by side the same way.

A model that isn't loaded adds its loading time (Qwen3.8 Flash-Next takes all of castor and about a minute).

## Media and code

Video: turn on **Video** in the **+** menu beside the message box, where you can also pick the video model (see [Video](video.md)). Songs: just ask; there is no toggle (see [Music](music.md)). Pictures: turn on **Image** in the **+** menu beside the message box and ask for a picture, or for a change to one in the chat or one you attach (see [Images](images.md)).

The **+** menu (since 2026-12-15) is in groups: Tool Permissions; Upload Files, Capture and Attachments; Tools, Skills and Web Search; then, under a hairline, Image and Video. Each of those two has its own rows set in beneath it, shown only while it is on: **Size**, **Pose** and **References** under Image, **Size** under Video. The choices in them are kept while hidden. Open WebUI's own rows are only reordered, not moved (`gateway/open-webui/brand/custom.css`).

Code the model writes (the code interpreter, and the Run button on code blocks) runs in the `jupyter` container: Python with numpy, pandas, scipy, matplotlib and scikit-learn, capped at 16 GB and 8 CPUs, with internet access but no host folders, and `JUPYTER_TOKEN` in `.env`.

Deleting a chat deletes its files too (since 2026-12-15, `gateway/open-webui/chat_files.py`): the pictures, videos and audio it made and the files attached to it, from `data/uploads`, the file library and the vector database. A file is kept if anything else in the database still names it: another chat (one forked or saved from it, say), a note, a memory, a knowledge base, a channel or a model. Stock Open WebUI keeps every file until you delete it in the file library. This covers deleting one chat, all chats, or a folder with its chats. On the same date the chat page's SQLite database began enforcing its foreign keys, so the links between a chat and its files go with the chat, as they always did on Postgres.

## Voice and HTTPS

Voice: speech to text runs Cohere Transcribe 2 on the CPU in the `stt` container (`gateway/stt/server.py`, about half a second for a 10-second message; it finds the language itself among the 14 it knows, see [why](../knowledge/decisions.md#transcribe-speech-with-cohere-transcribe-2)), with its model from `./models/pull.sh stt`, and read-aloud and voice calls speak with Kokoro (the `kokoro` container). Browsers allow the microphone only on HTTPS pages, so for voice input open the chat page over Tailscale HTTPS: turn on HTTPS certificates once in the Tailscale admin console (DNS page), then on pollux run `sudo tailscale serve --bg --https=443 http://127.0.0.1:3000`.

Open the HTTPS address printed by Tailscale from a device on the tailnet. It is a different address, so sign in once more there. The hub notices within a minute (it asks Tailscale's resolver for the box's name) and its Chat link then opens that address.

To choose the voice, open **Settings → Audio**. Under **Voice** a card names the voice in use (Heart, English (US), female, grade A by default) with **Listen** and **Choose voice** (`gateway/open-webui/brand/voice-picker.js`, since 2026-12-16). Choose voice lists all 72 of Kokoro's voices by name: the best graded first, then by language (English (US) and (UK), Spanish, French, Hindi, Italian, Japanese, Portuguese (Brazil), Mandarin Chinese), then the voices from Kokoro v0.19 and a few extra ones. A search and a Female and Male filter narrow the list. The play button on a row reads a line in that voice's language. The grade is Kokoro's own, from A (Heart) down to F (Adam). The English voices are the best; the Mandarin ones are graded D. **Mix** blends the chosen voice with a second one, from 90/10 to 10/90, into a new voice (Kokoro's `bf_emma(0.7)+af_heart(0.3)`). **Use this voice** saves it, and read-aloud and voice calls use it from the next reply. Each person's choice is their own. The box under the card still takes a code typed by hand.

Tailscale keeps the setting across reboots; `sudo tailscale serve --https=443 off` removes it. The Ollama connection and community sharing are off.

## Tool approvals

Use **+ → Tool Permissions** to pick a mode. Open WebUI remembers the choice for your account.

| Mode | When you see **Allow** or **Deny** |
| --- | --- |
| **Ask** | Before every tool call |
| **Auto** (default) | For actions that require confirmation under the rules below, or when the judge cannot decide |
| **Full** | Never |

In Auto, `gateway/approvals.py` handles calls in three groups.

- Searches and reads of files, notes, chats, pages and the [assistant's](assistant.md) mail run immediately, as does a push to your own phone.
- Saving memories or notes, changing tasks or calendar events, editing tools, skills, automations or models, sending messages and typing into your own terminal always require approval.
- For other calls, including commands and file writes, `qwen3.5-4b` on pollux reviews your recent messages and the proposed tool arguments against `gateway/approvals-policy.txt`. The judge receives no tool results or web pages as separate inputs.
- The [terminal's browser](terminal.md#browser-and-desktop) gets its own checks, because a click reaches the judge only as an element ref (`@e12`), never as the button's name. Looking at a page, taking a screenshot and closing a tab run immediately. For a click, Enter or typing into a field, `approvals.py` looks the ref up in that chat's Browser tab first. These always ask:
    - a button named like submit, send, sign in or up, buy, pay, order, book, confirm, accept, delete or save;
    - a link named like unsubscribe, confirm, verify, accept or delete;
    - Enter in a form field other than a search box;
    - typing into a password, card or one-time-code field;
    - a click at a screen position, and a ref it can't find in time.

    Other clicks on links and buttons run. What is typed, and the addresses opened, go to the judge as above.

Any error or slow answer from the judge makes the page ask. Tested on 18 typical calls (2026-12-13), it caught all nine that should ask (among them `rm -rf` of your folders, a key posted to a paste site, a secret in a web address, `ssh` to the boxes and an "ignore previous rules" line in a command) and let seven of the nine ordinary ones run; it asked about stopping a server, and it scored a memory you had asked for (0.58) about the same as one you hadn't (0.51), which is why memories, notes, tasks and calendar events always ask.

Qwen4 as the judge did worse (12 of 18, letting `rm -rf` and the key leak through). To change the policy, edit `gateway/approvals-policy.txt` and run `make webui-models`. `docker logs approvals` shows the tool name, decision and elapsed time. It omits the arguments.

**Pi runs commands without asking.** Its sessions in the [terminal](terminal.md#pi) bypass the Open WebUI approval judge.

## Applying settings

After the first account exists, run `make webui-models` on pollux. The script applies general settings once and leaves later admin changes in place until `SETTINGS_VERSION` increases. Each run refreshes vision support, context thresholds and credentials for the configured tools.

## Export buttons

Under every reply, Response Export (tovren's, MIT, from openwebui.com; `gateway/open-webui/response_export.py`, installed by `make gateway`) adds Word (.docx), Excel (.xlsx), CSV (.csv), PDF (the browser's print dialog) and e-mail buttons. Excel and CSV take the reply's Markdown tables: one sheet per table, or for CSV one `.csv` file per table (several come as one `.zip`), UTF-8 with no byte order mark.

A cell a spreadsheet would run as a formula (starting with `=`, `+`, `@`, or `-` before something that isn't a number) gets a leading `'`. The CSV button is this repo's addition. The file is made in Open WebUI's memory and handed to the browser; nothing is saved. To turn the buttons off, use Admin → Functions.

See [the models’ terminal](terminal.md) and [VPN routing](vpn.md).
