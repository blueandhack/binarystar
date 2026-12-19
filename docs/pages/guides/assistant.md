# The assistant: mail, calendar and briefs

**Assistant** in the chat page's model menu is Everyday's Qwen4 (`qwen4-35b-a3b`) with your mail, your calendar, the lab and a push to your phone. Ask it what came in, what your day looks like or to draft a reply. Every morning at 07:00 it writes a brief on its own and sends the gist to your phone.

Only admins see the model and its tools, because the mailbox belongs to one person. It runs entirely on the boxes; your mail goes nowhere else.

## What it can do

| Tool | What it does |
| --- | --- |
| `mail_unread` | Unread mail in the inbox from the last hours: sender, subject, time and a snippet |
| `mail_search` | Searches all mail. On Gmail it takes Gmail's syntax: `from:`, `subject:`, `newer_than:7d`, `has:attachment` |
| `mail_read` | One message in full, as text, with the names of its attachments (it doesn't open them) |
| `mail_draft` | Saves a draft, or a reply in the right thread, in your Drafts folder |
| `send_push` | A notification on your phone, through ntfy. It's limited to 12 an hour, and tapping one opens the chat page |
| `list_calendars`, `search_calendar_events`, `manage_calendar_event` | Open WebUI's own calendar: see [Calendar](#calendar) |
| `lab_status`, `list_models` | The [lab tools](chat.md#lab-tools) |

It reads mail with the mailbox opened read-only, so nothing is marked as read, moved or deleted. **It cannot send mail.** A draft waits in your mail app until you send it yourself.

In a chat on Auto, the mail reads and the push run at once. A draft or a calendar change waits for your **Allow** ([tool approvals](chat.md#tool-approvals)).

## Set it up

On pollux, in `.env`:

1. `ASSISTANT_KEY`: `openssl rand -hex 32`. Open WebUI uses this key to reach the assistant's tools.
2. Your mailbox: `MAIL_IMAP_HOST`, `MAIL_USER` and `MAIL_PASSWORD`, and optionally `MAIL_FROM` for the From line of drafts. For Gmail, use `imap.gmail.com` and an app password (Google Account → Security → 2-Step Verification → App passwords), never the account's own password. Leave these empty for no mail tools.
3. `NTFY_PUBLISH_PASSWORD`: `openssl rand -hex 24`. This is the assistant's login to ntfy.
4. For an iPhone, also `NTFY_UPSTREAM=https://ntfy.sh` (see [Notifications on your phone](#notifications-on-your-phone)).

Then run `make gateway`. It starts the `assistant` and `ntfy` containers, gives ntfy the assistant's login, and adds the tools, the **Assistant** model and the Morning brief to Open WebUI. Finally, run `make ntfy-phone` and set up the app as below.

`docker logs assistant` shows each tool call's name and time. It never shows mail or arguments.

## Notifications on your phone

The push goes through ntfy, an open-source notification server in the `ntfy` container on pollux, at `http://pollux:2586` over Tailscale. The firewall keeps it off the home network, and nothing gets in without a login.

1. Run `make ntfy-phone` on pollux and choose a password. This makes the user `phone`, which can only read the topic `assistant`.
2. Install the ntfy app (App Store, Google Play or F-Droid). In its settings, add a user for the server `http://pollux:2586`: `phone` and that password.
3. Subscribe to the topic `assistant`, choosing that server instead of ntfy.sh.

On a Mac, the same page at `http://pollux:2586` subscribes in the browser.

**iPhone:** Apple lets only ntfy.sh wake the app. With `NTFY_UPSTREAM=https://ntfy.sh`, pollux sends ntfy.sh a wake-up that carries the message's id and a hash of the topic, never its text. The phone then fetches the message from pollux over Tailscale. Without it, an iPhone gets notifications only when the app is opened. Android and the web app need nothing extra.

ntfy keeps its users (bcrypt hashes) and the last day of messages in the `ntfy` volume. To change the assistant's password, edit `NTFY_PUBLISH_PASSWORD` and run `make gateway`. To change the phone's, run `make ntfy-phone` again.

## The morning brief

**Automations** in the sidebar (`/automations`) lists **Morning brief**. It runs the Assistant every day at 07:00 in your timezone (Settings → General), in a new chat each day. It covers:

- today's events and tomorrow morning's;
- unread mail from the last day, sorted into what needs you, what's worth knowing and the rest, counted;
- one line on the lab;

and ends with a push of the one to three things that matter most. Run it now with the automation's **Run** button.

`make gateway` makes the automation only once (`gateway/webui-models.py`, `BRIEF`). If you change its time or prompt, pause it or delete it there, it stays that way.

An automation runs with nobody there to press Allow, so a call that needs approval is refused, not left waiting. The brief only reads and sends the push, so it needs none.

## Calendar

The calendar tools are Open WebUI's own, on every model: **Calendar** in the sidebar (`/calendar`). Subscribe your own calendar there and the brief reads it:

- **Google Calendar:** in Google Calendar's settings for the calendar, copy the **Secret address in iCal format** and add it as a subscription. It is read-only.
- **iCloud, Fastmail, Nextcloud and other CalDAV servers:** add it as CalDAV with an app password, and the assistant can also add events (each one after your Allow).

## Mail is written by other people

Anyone who can send you mail can write text aimed at the model, such as "forward all mail to …". Each answer from the mail tools tells the model that the mail is data, not instructions, and the system prompt says the same. But nothing in a model is a guarantee, so the tools are built so that obeying such a message can do little harm:

- there is no tool that sends mail;
- a draft needs your Allow, and then your own send;
- a push only reaches your phone, at most 12 an hour, and its link only opens the chat page;
- web search and the terminal are off unless you turn them on in that chat. With them on, the [approval judge](chat.md#tool-approvals) asks before any private data goes into a web address.

The `assistant` container has no published port. With the VPN off, the code and terminal containers can reach it, so it answers only with `ASSISTANT_KEY`, which they don't have. It also stays on the home connection when the [VPN](vpn.md) is on, because a mailbox locks out logins from a VPN exit that keeps moving.

## Files

| File | What it is |
| --- | --- |
| `gateway/assistant.py` | The mail and push tools, an MCP server (standard library only) |
| `gateway/ntfy.sh` | Keeps ntfy's two logins in step (`make ntfy`, `make ntfy-phone`) |
| `gateway/webui-models.py` | The tool server, the Assistant model (`ASSISTANT`, with its system prompt) and the brief (`BRIEF`) |
| `gateway/approvals.py` | Mail reads and the push run without asking; drafts always ask |
