"""The Assistant's tools for the chat page (docs: guides/assistant.md), as an MCP server.

Open WebUI connects to it as the tool server "Assistant", for every account, and names the signed-in account
in X-Binarystar-User on each call (only Open WebUI has ASSISTANT_KEY, so nobody else can name one). Each
account's Google access, settings, reminders, devices and everything the features keep stay in its own
folder, /data/users/<account>/ (core.home()), and /gmail/<account>/ for its access token. A thread, the
watcher, looks after every account in turn: new mail, the calendar, reminders, and each feature's reading
of mail.

Google access is only what the person allowed at Connect (host/gmail.py keeps the refresh token encrypted
with the TPM and renews an hour-long access token here): Gmail read-only, and drafts that are never sent;
Calendar read, and changes to the person's own events; Drive read-only. Mail, events, files and web pages
are written by other people: each answer that carries them says so to the model. Every call that changes
something, or reaches someone, waits for the person's Allow first (gateway/approvals.py).

Banks, once connected (host/plaid.py keeps Plaid's keys and tokens on the host and writes only what it read,
/bank/<account>/bank.json): balances and transactions, read-only.

The modules, by layer (each imports from the layers above it, and a few from its own):

  core          configuration, accounts, the JSON stores, times, the model, the account's settings
                (watcher.json), the chat page's facts
  google        the access token, what was allowed, the Gmail, Calendar and Drive clients
  push          web push to the chat page's app
  mail          reading mail, and MailReader for the features that read one kind of it
  attachments, calendar, drive, drafts, dates, reminders
                the tools over Google, and the dates and reminders other features lean on
  weather, leave, maps, people, packages, purchases, money, bank, flights, meetings, plan, prices,
  letters, cases
                one feature each: its tools, what it keeps, and its pass in the watch loop
  watcher, check, public
                the watch loop, the daily check, what the hub may see
  tools         every tool, the order the model gets them in, and what each needs
  server, overview
                MCP and the chat page's routes; python3 -m assistant runs it (__main__)

Standard library, and cryptography for web push and pillow for maps (the image in gateway/compose.yaml).
gateway/test_assistant.py tests it offline: python3 -m unittest test_assistant, from gateway/.
"""
