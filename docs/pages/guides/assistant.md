---
title: "Local Qwen4 assistant for Gmail and calendar"
description: "Connect Gmail to Open WebUI with read-only access. Use Qwen4 to review messages and calendar events and send a daily briefing to your phone with ntfy."
---

# The assistant: mail, calendar and briefs

**Assistant** in the chat page's model menu is Everyday's Qwen4 (`qwen4-35b-a3b`) with your Gmail, your calendar, the lab and a push to your phone. Ask it what came in or what your day looks like. Every morning at 07:00 it writes a brief on its own and sends the gist to your phone.

Only admins see the model and its tools, because the mailbox belongs to one person. It runs entirely on the boxes; your mail goes nowhere else.

## What it can do

| Tool | What it does |
| --- | --- |
| `mail_unread` | Unread mail in the inbox from the last hours: sender, subject, time and a snippet |
| `mail_search` | Searches all mail with Gmail's syntax: `from:`, `subject:`, `newer_than:7d`, `has:attachment`, `label:` |
| `mail_read` | One message in full, as text, with the names of its attachments (it doesn't open them) |
| `send_push` | A notification on your phone, through ntfy. It's limited to 12 an hour, and tapping one opens the chat page |
| `list_calendars`, `search_calendar_events`, `manage_calendar_event` | Open WebUI's own calendar: see [Calendar](#calendar) |
| `lab_status`, `list_models` | The [lab tools](chat.md#lab-tools) |

**Its Gmail access is read-only.** It can't send, draft, delete, label or mark anything as read. To answer a message, it writes the reply in the chat for you to copy.

In a chat on Auto, the mail reads and the push run at once. A calendar change waits for your **Allow** ([tool approvals](chat.md#tool-approvals)).

## Set it up

1. On pollux, in `.env`, set `ASSISTANT_KEY` to the output of `openssl rand -hex 32` (Open WebUI's key to the assistant's tools). Set `NTFY_PUBLISH_PASSWORD` to the output of `openssl rand -hex 24` (the assistant's login to ntfy). For an iPhone, also set `NTFY_UPSTREAM=https://ntfy.sh` (see [Notifications on your phone](#notifications-on-your-phone)).
2. Run `make gateway`. It starts the `assistant` and `ntfy` containers, gives ntfy the assistant's login, and adds the tools, the **Assistant** model and the Morning brief to Open WebUI.
3. Connect Gmail (below), then run `make ntfy-phone` and set up the app.

`docker logs assistant` shows each tool call's name and time. It never shows mail or arguments.

## Connect Gmail

The assistant uses Google's Gmail API with one permission, `gmail.readonly` ("View your email messages and settings"). You give it with your own OAuth client, once.

**Make the OAuth client** in the [Google Cloud console](https://console.cloud.google.com/), signed in with any Google account:

1. Create a project, for example `binarystar`.
2. **APIs & Services → Library → Gmail API → Enable**.
3. **Google Auth Platform**: under **Branding**, give the app a name and your support address. Under **Audience**, choose **External**, then **Publish app** so that its status is **In production**. While it is in **Testing**, Google ends the access after 7 days and you would have to sign in again every week. You don't need Google's verification: it's your own app, and only you will use it.
4. **Clients → Create client → Desktop app**. Keep the window with its client ID and secret open.

**Sign in** on pollux:

```sh
make gmail-login
```

It asks for the client ID and secret and prints Google's sign-in address. Open the address in a browser and sign in to the Gmail account the assistant should read. Google warns that it hasn't verified the app: choose **Advanced → Go to … (unsafe)**, because the app is your own. Then allow the one permission. Google then sends the browser to `http://127.0.0.1:8765/…`, which won't open. That is expected: copy the whole address from the address bar and paste it into `make gmail-login`.

It refuses any answer that grants more than read-only Gmail, checks the access, and prints which address it reads. A chat started before that needs a new one to see the mail tools.

### How the access is kept

- **The secret lives only on pollux, encrypted.** `make gmail-login` keeps the client and the refresh token (what lets it get new access) in `/etc/credstore.encrypted/bstar-gmail`, encrypted with pollux's TPM and host key with `systemd-creds`, readable only by root. It isn't in `.env`, the repo, a command line, a log or the nightly backup. A copy of the file is useless on any other machine.
- **The container gets an access token that expires within the hour, not the secret.** The `bstar-gmail.timer` (`host/gmail.py refresh`) decrypts the credential every 30 minutes and asks Google for an access token that lasts an hour. It writes only that token to `/run/binarystar/gmail/token.json`, which is in RAM, root only, and mounted read-only into the container. A token copied out of the container works for less than an hour and only for reading.
- **You can take it back at any time.** `make gmail-logout` revokes the access at Google and deletes it. Google Account → Security → **Your connections to third-party apps** does the same from anywhere. Changing your Google password ends it too.

`sudo ./host/gmail.py status` says whether it's connected and how long the current token has left. If the access ends (revoked, a new password, or a client still in Testing), the timer logs why (`journalctl -u bstar-gmail`) and the mail tools say so. Then run `make gmail-login` again.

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

- its Gmail permission is read-only, so no answer it gives can send, delete or change mail;
- a push only reaches your phone, at most 12 an hour, and its link only opens the chat page;
- web search and the terminal are off unless you turn them on in that chat. With them on, the [approval judge](chat.md#tool-approvals) asks before any private data goes into a web address.

The `assistant` container has no published port. With the VPN off, the code and terminal containers can reach it, so it answers only with `ASSISTANT_KEY`, which they don't have. It also stays on the home connection when the [VPN](vpn.md) is on, so Google sees your own address.

## Files

| File | What it is |
| --- | --- |
| `gateway/assistant.py` | The mail and push tools, an MCP server (standard library only) |
| `host/gmail.py` | Gmail sign-in, the encrypted credential and the access-token timer (`make gmail-login`, `make gmail-logout`) |
| `gateway/ntfy.sh` | Keeps ntfy's two logins in step (`make ntfy`, `make ntfy-phone`) |
| `gateway/webui-models.py` | The tool server, the Assistant model (`ASSISTANT`, with its system prompt) and the brief (`BRIEF`) |
| `gateway/approvals.py` | Mail reads and the push run without asking |
