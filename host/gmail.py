#!/usr/bin/env python3
"""Binary Star Gmail: the assistant's access to each account's Gmail, to read it and save drafts (pollux; docs, "Assistant").

The assistant (gateway/assistant.py) reads Gmail through Google's Gmail API with the gmail.readonly
permission: list, search and read. Connect also asks for gmail.compose, for drafts: Google has no
permission for drafts alone, so it could also send, but the assistant's code only ever saves a
draft, and the user sends it from Gmail. Someone who unticks that box at Google stays read-only
(gmail.json's drafts: false). It asks for the calendar too, on the same sign-in: calendar.readonly to
read every calendar the person shows, and calendar.events to add, move or delete their own events
(each waits for their Allow in the chat; the assistant never adds guests, so Google invites nobody),
and drive.readonly, to find and read their Google Drive files (it can change, share or delete none).
Each may be unticked. No other permission is taken: a token with any other is refused. Nothing can
delete or label mail or change settings.

Every account on the chat page connects its own Gmail: Settings, Preferences, Gmail, Connect. That
sends the person to Google's sign-in, Google sends them back to https://<pollux's Tailscale
name>/gmail-callback (the chat page, gateway/open-webui/webpush.py), and the chat page hands the one-time
code to this script as a file in gateway/state/gmail-asks/, which a path unit carries out as root: it
trades the code for a refresh token and keeps it encrypted with this box's TPM and host key in
/etc/credstore.encrypted/bstar-gmail-u-<account> (root only), never in .env, a file in the repo, a
command line or a log. Disconnect revokes it at Google and deletes it. gateway/state/gmail/users.json
says how each went (no secret, token or code); gateway/state/gmail.json is the hub's count.

That needs a Google OAuth client of type Web application, once, from your own Google Cloud project
(docs, "Assistant"); `client` keeps its ID and secret encrypted the same way, in bstar-gmail-client.

The refresh tokens never reach a container. A timer runs `refresh` every 30 minutes: for each account it
asks Google for an access token (valid for an hour) and writes only that to
/run/binarystar/gmail/<account>/token.json (RAM, root only), which the assistant container reads. A
copy taken from the container stops working within the hour; after a reboot there is none until the
timer runs. Before accounts there was one, bstar-gmail: refresh gives it to the chat page's owner
(gateway/state/gmail-asks/owner.json, which the chat page writes).

  sudo ./host/gmail.py client    once (make gmail-client): the OAuth client's ID and secret, from
                                 Google's JSON file on stdin or asked for; prints the address to give
                                 Google as its redirect URI, and installs the rest
  sudo ./host/gmail.py install   the units (client runs it; again after UNITS change)
  sudo ./host/gmail.py logout    revoke every account's access at Google and delete it (make gmail-logout)
  sudo ./host/gmail.py status    each account: connected or not, and until when its access token is good
  sudo ./host/gmail.py refresh   what the timer runs
  sudo ./host/gmail.py request   what the path unit runs: carry out the chat page's asks

Revoking also works from Google: Google Account -> Security -> Your connections to third-party apps.
Standard library only.
"""
import getpass, json, os, pathlib, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

LEGACY = "bstar-gmail"                  # the one refresh token from before accounts
PREFIX = "bstar-gmail-u-"               # + the account: one refresh token each
CLIENT = "bstar-gmail-client"           # the OAuth client: id, secret, redirect URI
CREDSTORE = pathlib.Path("/etc/credstore.encrypted")
LEGACY_FILE, CLIENT_FILE = CREDSTORE / LEGACY, CREDSTORE / CLIENT
TOKEN_DIR = pathlib.Path("/run/binarystar/gmail")      # gateway/compose.yaml mounts it into the assistant
REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"      # the hub's /vpn-state
ASKS = STATE / "gmail-asks"             # the chat page writes <nonce>.ask (Connect, Disconnect) and owner.json
USERS = STATE / "gmail" / "users.json"  # how each account is, for the chat page (read-only there)
PUBLIC = STATE / "gmail.json"           # what the hub shows: the client, and how many accounts
CALLBACK = "/gmail-callback"
ACCOUNT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"          # must be given
DRAFTS = "https://www.googleapis.com/auth/gmail.compose"         # may be: the assistant's drafts
CAL_READ = "https://www.googleapis.com/auth/calendar.readonly"     # may be: reading the calendars
CAL_WRITE = "https://www.googleapis.com/auth/calendar.events"      # may be: changing its own events
DRIVE = "https://www.googleapis.com/auth/drive.readonly"            # may be: finding and reading Drive files
ALLOWED = {SCOPE, DRAFTS, CAL_READ, CAL_WRITE, DRIVE}
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"

UNITS = {
    "bstar-gmail.service": """[Unit]
Description=Binary Star: a fresh Gmail access token for the assistant (host/gmail.py refresh)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=2min
ExecStart=/usr/bin/python3 {script} refresh
""",
    "bstar-gmail.timer": """[Unit]
Description=Binary Star: refresh the assistant's Gmail access token every 30 minutes

[Timer]
OnBootSec=30s
OnUnitActiveSec=30min

[Install]
WantedBy=timers.target
""",
    "bstar-gmail-ask.service": """[Unit]
Description=Binary Star: Connect or Disconnect an account's Gmail from the chat page (host/gmail.py request)
After=network-online.target
StartLimitIntervalSec=0

[Service]
Type=oneshot
TimeoutStartSec=2min
ExecStart=/usr/bin/python3 {script} request
""",
    "bstar-gmail-ask.path": """[Unit]
Description=Binary Star: watch for the chat page's Gmail Connect and Disconnect (gateway/state/gmail-asks)

[Path]
PathExistsGlob={state}/gmail-asks/*.ask
Unit=bstar-gmail-ask.service

[Install]
WantedBy=paths.target
""",
}


def log(msg):
    print(f"gmail: {msg}", flush=True)


def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")


def post(url, fields):
    req = urllib.request.Request(url, urllib.parse.urlencode(fields).encode(),
                                 {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e)
            detail = err.get("error_description") or err.get("error") or e.reason
        except Exception:
            detail = e.reason
        raise ValueError(f"Google refused it ({e.code}: {detail})") from None


def profile(access):
    req = urllib.request.Request(PROFILE_URL, headers={"Authorization": f"Bearer {access}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def load(name):
    r = subprocess.run(["systemd-creds", "decrypt", f"--name={name}", str(CREDSTORE / name), "-"], capture_output=True)
    if r.returncode != 0:
        raise ValueError(f"can't decrypt {CREDSTORE / name}: " + r.stderr.decode()[-200:])
    return json.loads(r.stdout)


def save(cred, name):
    CREDSTORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = CREDSTORE / name
    r = subprocess.run(["systemd-creds", "encrypt", f"--name={name}", "--with-key=auto", "-", str(path)],
                       input=json.dumps(cred).encode(), capture_output=True)
    if r.returncode != 0:
        raise ValueError("systemd-creds encrypt failed: " + r.stderr.decode()[-200:])
    path.chmod(0o600)


def client():
    """The OAuth client. An older bstar-gmail kept it beside the refresh token."""
    if CLIENT_FILE.is_file():
        return load(CLIENT)
    if LEGACY_FILE.is_file():
        c = load(LEGACY)
        if c.get("client_id"):
            return c
    raise ValueError("no Google OAuth client yet: make gmail-client")


def cred_file(user):
    return CREDSTORE / (PREFIX + user)


def connected():
    return sorted(p.name[len(PREFIX):] for p in CREDSTORE.glob(PREFIX + "*") if ACCOUNT_ID.fullmatch(p.name[len(PREFIX):]))


def write_json(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(data) + "\n")
    tmp.chmod(mode)
    os.replace(tmp, path)


def users():
    try:
        return json.loads(USERS.read_text())
    except (OSError, ValueError):
        return {}


def publish(user=None, **fields):
    """users.json for the chat page (each account's own line), and gmail.json for the hub (only counts):
    never a secret, a token or a code."""
    u = users()
    try:
        c = client()
        u["client"] = {"client_id": c["client_id"], "redirect_uri": c.get("redirect_uri")}
    except ValueError:
        u["client"] = {}
    per = u.setdefault("users", {})
    if user:
        per.setdefault(user, {}).update(fields, t=int(time.time()))
    live = set(connected())
    for k in list(per):
        if k not in live and not per[k].get("done") and not per[k].get("error"):
            del per[k]
    write_json(USERS, u)
    on = [v for k, v in per.items() if k in live and v.get("connected")]
    write_json(PUBLIC, {"client_id": u["client"].get("client_id"), "redirect_uri": u["client"].get("redirect_uri"),
                        "accounts": len(on), "drafts": sum(bool(v.get("drafts")) for v in on),
                        "calendar": sum(bool(v.get("calendar")) for v in on),
                        "drive": sum(bool(v.get("drive")) for v in on),
                        "errors": sum(bool(v.get("error")) for k, v in per.items() if k in live),
                        "connected": bool(on), "t": int(time.time())})


def write_token(user, tok):
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_DIR.chmod(0o700)
    d = TOKEN_DIR / user
    d.mkdir(mode=0o700, exist_ok=True)
    tmp = d / ".token.json"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"access_token": tok["access_token"], "expires_at": int(time.time()) + int(tok.get("expires_in", 3600)),
                   "scope": tok.get("scope", SCOPE)}, f)
    os.replace(tmp, d / "token.json")   # a new file each time: the container mounts the folder, not the file


def drop_token(user):
    d = TOKEN_DIR / user
    (d / "token.json").unlink(missing_ok=True)
    try:
        d.rmdir()
    except OSError:
        pass


def scopes(tok, default=""):
    """The permissions Google gave: Gmail reading, and maybe drafts, the calendar and Drive; anything else is
    refused. {"drafts": bool, "calendar": "" | "read" | "write", "drive": bool}"""
    got = set(str(tok.get("scope", default)).split())
    if SCOPE not in got:
        raise ValueError("Google didn't give read access to Gmail (was the box ticked?)")
    if got - ALLOWED:
        raise ValueError(f"Google gave more than mail, drafts, the calendar and Drive ({' '.join(sorted(got - ALLOWED))})")
    return {"drafts": DRAFTS in got, "calendar": "write" if CAL_WRITE in got else "read" if CAL_READ in got else "",
            "drive": DRIVE in got}


def what(given):
    return "read" + (", drafts" if given["drafts"] else "") + (f", calendar ({given['calendar']})" if given["calendar"] else "") \
        + (", drive (read)" if given.get("drive") else "")


def adopt_legacy():
    """The one access from before accounts belongs to the chat page's owner (owner.json, from the chat page)."""
    if not LEGACY_FILE.is_file():
        return
    try:
        owner = str(json.loads((ASKS / "owner.json").read_text()).get("user") or "")
    except (OSError, ValueError):
        return log("an access from before accounts waits for the chat page to name its owner")
    if not ACCOUNT_ID.fullmatch(owner):
        return
    old = load(LEGACY)
    if old.get("refresh_token") and not cred_file(owner).is_file():
        save({"refresh_token": old["refresh_token"], "account": old.get("account", "")}, PREFIX + owner)
    LEGACY_FILE.unlink()
    (TOKEN_DIR / "token.json").unlink(missing_ok=True)
    log(f"the access from before accounts is now the owner's ({owner[:8]})")


def refresh_one(user, c):
    try:
        cred = load(PREFIX + user)
        tok = post(TOKEN_URL, {"client_id": c["client_id"], "client_secret": c["client_secret"],
                               "refresh_token": cred["refresh_token"], "grant_type": "refresh_token"})
    except ValueError as e:
        # invalid_grant: revoked at Google, the password changed, or the client is still in Testing (7 days)
        publish(user, error=f"{e}; Connect again")
        return log(f"{user[:8]}: {e}; its mail stops when the current token runs out: Connect again")
    try:
        given = scopes(tok, SCOPE)
    except ValueError as e:
        publish(user, error=f"{e}: nothing written")
        return log(f"{user[:8]}: {e}: nothing written")
    write_token(user, tok)
    publish(user, connected=True, account=cred.get("account", ""), **given, error=None)


def refresh():
    need_root()
    try:
        adopt_legacy()
    except ValueError as e:
        log(f"the access from before accounts: {e}")
    live = connected()
    for d in TOKEN_DIR.glob("*") if TOKEN_DIR.is_dir() else []:
        if d.is_dir() and d.name not in live:
            drop_token(d.name)
    if not live:
        publish()
        return log("no account has connected Gmail (the chat page's Settings, Preferences: Connect)")
    try:
        c = client()
    except ValueError as e:
        return log(str(e))
    for user in live:
        refresh_one(user, c)
    log(f"access tokens renewed for {len(live)} account(s), good for an hour")


def connect(ask):
    """An account's Connect, after Google sent the browser back to the chat page with a code."""
    user = ask["user"]
    c = client()
    if ask.get("redirect_uri") != c.get("redirect_uri"):
        raise ValueError("the chat page used another redirect address than the client's: make gmail-client again")
    tok = post(TOKEN_URL, {"client_id": c["client_id"], "client_secret": c["client_secret"], "code": ask["code"],
                           "redirect_uri": c["redirect_uri"], "grant_type": "authorization_code",
                           "code_verifier": ask["verifier"]})
    given = scopes(tok)         # Google lets the person untick a box: drafts and the calendar may be off, reading may not
    if not tok.get("refresh_token"):
        raise ValueError("Google sent no refresh token: remove the app in your Google Account, then Connect again")
    try:
        who = profile(tok["access_token"]).get("emailAddress", "")
    except urllib.error.HTTPError as e:
        raise ValueError(f"Gmail refused the new access ({e.code}): is the Gmail API on in the project?") from None
    old = {}
    if cred_file(user).is_file():
        try:
            old = load(PREFIX + user)
        except ValueError:
            pass
    save({"refresh_token": tok["refresh_token"], "account": who}, PREFIX + user)
    # Revoke the old access only when it was for another account. Google revokes a client's whole grant
    # for an account at once, so revoking the same account's old token also kills the one just made
    # (Add drafts, or a second Connect). An old token without an account is from before this: keep it.
    if old.get("refresh_token") and old.get("account") and old["account"].lower() != who.lower():
        try:
            post(REVOKE_URL, {"token": old["refresh_token"]})
        except ValueError:
            pass
    write_token(user, tok)
    publish(user, connected=True, account=who, **given, error=None)
    log(f"{user[:8]} connected: {what(given)}")


def disconnect(user):
    if cred_file(user).is_file():
        try:
            post(REVOKE_URL, {"token": load(PREFIX + user)["refresh_token"]})
            log(f"{user[:8]}: access revoked at Google")
        except ValueError as e:
            log(f"{user[:8]}: Google didn't take the revocation ({e}); remove it in the Google Account too")
        cred_file(user).unlink()
    drop_token(user)
    publish(user, connected=False, account=None, drafts=False, calendar="", drive=False, error=None)
    log(f"{user[:8]} disconnected: its assistant has no mail tools")


def request():
    """What the path unit runs: each Connect or Disconnect the chat page asked for, for its own account."""
    need_root()
    for f in sorted(ASKS.glob("*.ask")):
        try:
            ask = json.loads(f.read_text())
        except (OSError, ValueError):
            ask = {}
        f.unlink(missing_ok=True)      # the code is single-use either way
        user, nonce = str(ask.get("user") or ""), str(ask.get("nonce", ""))[:64]
        if not ACCOUNT_ID.fullmatch(user):
            log("an ask without an account: skipped")
            continue
        try:
            if ask.get("action") == "connect":
                connect(ask)
            elif ask.get("action") == "disconnect":
                disconnect(user)
            else:
                continue
            publish(user, done=nonce)
        except (ValueError, KeyError) as e:
            log(f"{user[:8]} {ask.get('action')}: {e}")
            publish(user, done=nonce, error=str(e))


def tailnet_name():
    st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, check=True).stdout)
    name = (st.get("Self") or {}).get("DNSName", "").rstrip(".")
    if not name.endswith(".ts.net"):
        sys.exit("this box has no Tailscale name: is Tailscale up, with MagicDNS and HTTPS on?")
    return name


def serve_path():
    """https://<name>/gmail-callback is the chat page's now, like the rest of the site: take away the path
    that once sent it to the hub (port 80), if it is there."""
    st = subprocess.run(["tailscale", "serve", "status", "--json"], capture_output=True, text=True)
    if CALLBACK in st.stdout:
        r = subprocess.run(["tailscale", "serve", "--bg", f"--set-path={CALLBACK}", "off"], capture_output=True, text=True)
        if r.returncode != 0:
            log("tailscale serve kept the hub's callback path: " + (r.stderr or r.stdout).strip()[-300:])


def install():
    need_root()
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve(),
                                                                         state=STATE))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    for unit in ("bstar-gmail.timer", "bstar-gmail-ask.path"):
        subprocess.run(["systemctl", "enable", "--now", unit], check=True, capture_output=True)
    ASKS.mkdir(parents=True, exist_ok=True)
    (STATE / "gmail").mkdir(parents=True, exist_ok=True)
    serve_path()
    publish()


def ask(prompt, secret=False):
    if sys.stdin.isatty():
        return (getpass.getpass(prompt) if secret else input(prompt)).strip()
    return sys.stdin.readline().strip()


def set_client():
    """make gmail-client: the OAuth client, once. Give it Google's JSON file on stdin, or type the two."""
    need_root()
    redirect = f"https://{tailnet_name()}{CALLBACK}"
    if sys.stdin.isatty():
        print("Make an OAuth client of type Web application in your Google Cloud project (docs, \"Assistant\"),")
        print(f"with this as its Authorized redirect URI:\n\n  {redirect}\n")
        client_id = ask("OAuth client ID: ")
        secret = ask("OAuth client secret (it isn't shown): ", secret=True)
    else:
        data = json.loads(sys.stdin.read() or "{}")
        data = data.get("web") or data
        client_id, secret = data.get("client_id", ""), data.get("client_secret", "")
        if data.get("redirect_uris") and redirect not in data["redirect_uris"]:
            sys.exit(f"that client doesn't list {redirect} as a redirect URI: add it in Google Cloud first")
    if not client_id.endswith(".apps.googleusercontent.com") or not secret:
        sys.exit("that isn't an OAuth client ID (…apps.googleusercontent.com) and secret: nothing saved")
    try:
        save({"client_id": client_id, "client_secret": secret, "redirect_uri": redirect}, CLIENT)
    except ValueError as e:
        sys.exit(str(e))
    install()
    log(f"client kept encrypted in {CLIENT_FILE}. Now each person presses Connect in the chat page's Settings, "
        "Preferences, Gmail.")


def status():
    need_root()
    if not CLIENT_FILE.is_file() and not LEGACY_FILE.is_file():
        return log("no Google OAuth client yet (make gmail-client)")
    live = connected()
    if LEGACY_FILE.is_file():
        log("an access from before accounts waits to become the owner's (the next refresh)")
    if not live:
        return log("no account has connected Gmail (the chat page's Settings, Preferences: Connect)")
    for user in live:
        try:
            t = json.loads((TOKEN_DIR / user / "token.json").read_text())
            left = t["expires_at"] - time.time()
            log(f"{user[:8]}: connected ({what(scopes(t, SCOPE))}); the access token is good for {int(left // 60)} more minutes"
                if left > 0 else f"{user[:8]}: connected, but the access token has run out: journalctl -u bstar-gmail")
        except FileNotFoundError:
            log(f"{user[:8]}: connected, but no access token yet: sudo ./host/gmail.py refresh")


def logout():
    """make gmail-logout: every account's access, revoked and deleted."""
    need_root()
    for user in connected():
        disconnect(user)
    if LEGACY_FILE.is_file():
        try:
            post(REVOKE_URL, {"token": load(LEGACY)["refresh_token"]})
        except (ValueError, KeyError):
            pass
        LEGACY_FILE.unlink()


if __name__ == "__main__":
    cmds = {"client": set_client, "install": install, "logout": logout, "status": status, "refresh": refresh,
            "request": request}
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd not in cmds:
        sys.exit(__doc__)
    cmds[cmd]()
