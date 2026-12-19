#!/usr/bin/env python3
"""Binary Star Gmail: the assistant's access to your Gmail, to read it and save drafts (pollux; docs, "Assistant").

The assistant (gateway/assistant.py) reads Gmail through Google's Gmail API with the gmail.readonly
permission: list, search and read. Connect also asks for gmail.compose, for drafts: Google has no
permission for drafts alone, so it could also send, but the assistant's code only ever saves a
draft, and the user sends it from Gmail. Someone who unticks that box at Google stays read-only
(gmail.json's drafts: false). No other permission is taken: a token with any other is refused.
Nothing can delete, label or change settings.

Connecting is a button: the Gmail row of pollux's card on the hub. Connect sends you to Google's
sign-in, Google sends you back to https://<pollux's Tailscale name>/gmail-callback (tailscale serve
passes that one path to the hub), and the hub hands the one-time code to this script, which runs as
root from a path unit: it trades the code for a refresh token and keeps it encrypted with this box's
TPM and host key in /etc/credstore.encrypted/bstar-gmail (root only), never in .env, a file in the
repo, a command line or a log. Disconnect revokes it at Google and deletes it.

That needs a Google OAuth client of type Web application, once, from your own Google Cloud project
(docs, "Assistant"); `client` keeps its ID and secret encrypted the same way, in bstar-gmail-client.

The refresh token never reaches a container. A timer runs `refresh` every 30 minutes: it asks Google
for an access token (valid for an hour) and writes only that to /run/binarystar/gmail/token.json
(RAM, root only), which the assistant container reads. A copy taken from the container stops working
within the hour; after a reboot there is none until the timer runs.

  sudo ./host/gmail.py client    once (make gmail-client): the OAuth client's ID and secret, from
                                 Google's JSON file on stdin or asked for; prints the address to give
                                 Google as its redirect URI, and installs the rest
  sudo ./host/gmail.py install   the units and the tailscale serve path (client runs it; again after UNITS change)
  sudo ./host/gmail.py logout    revoke the access at Google and delete it (make gmail-logout; the hub's Disconnect)
  sudo ./host/gmail.py status    connected or not, and until when the access token is good
  sudo ./host/gmail.py refresh   what the timer runs
  sudo ./host/gmail.py request   what the path unit runs: carry out the hub's gateway/state/gmail-ask.json

Revoking also works from Google: Google Account -> Security -> Your connections to third-party apps.
Standard library only.
"""
import getpass, json, os, pathlib, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

CRED = "bstar-gmail"                    # the refresh token
CLIENT = "bstar-gmail-client"           # the OAuth client: id, secret, redirect URI
CREDSTORE = pathlib.Path("/etc/credstore.encrypted")
CRED_FILE, CLIENT_FILE = CREDSTORE / CRED, CREDSTORE / CLIENT
TOKEN_DIR = pathlib.Path("/run/binarystar/gmail")      # gateway/compose.yaml mounts it into the assistant
TOKEN_FILE = TOKEN_DIR / "token.json"
REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"      # the hub's /vpn-state
ASK = STATE / "gmail-ask.json"          # the hub writes it (Connect, Disconnect), request carries it out
PUBLIC = STATE / "gmail.json"           # what the hub shows: client ID, redirect URI, connected, account
CALLBACK = "/gmail-callback"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"          # must be given
DRAFTS = "https://www.googleapis.com/auth/gmail.compose"         # may be: the assistant's drafts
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
Description=Binary Star: Connect or Disconnect Gmail from the hub (host/gmail.py request)
After=network-online.target
StartLimitIntervalSec=0

[Service]
Type=oneshot
TimeoutStartSec=2min
ExecStart=/usr/bin/python3 {script} request
""",
    "bstar-gmail-ask.path": """[Unit]
Description=Binary Star: watch for the hub's Gmail Connect and Disconnect (gateway/state/gmail-ask.json)

[Path]
PathExists={state}/gmail-ask.json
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


def load(name=CRED):
    r = subprocess.run(["systemd-creds", "decrypt", f"--name={name}", str(CREDSTORE / name), "-"], capture_output=True)
    if r.returncode != 0:
        raise ValueError(f"can't decrypt {CREDSTORE / name}: " + r.stderr.decode()[-200:])
    return json.loads(r.stdout)


def save(cred, name=CRED):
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
    if CRED_FILE.is_file():
        c = load()
        if c.get("client_id"):
            return c
    raise ValueError("no Google OAuth client yet: make gmail-client")


def publish(**fields):
    """gateway/state/gmail.json, for the hub: never a secret, a token or a code."""
    try:
        cur = json.loads(PUBLIC.read_text())
    except (OSError, ValueError):
        cur = {}
    cur.update(fields, t=int(time.time()))
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = PUBLIC.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur) + "\n")
    os.replace(tmp, PUBLIC)


def publish_client():
    try:
        c = client()
        publish(client_id=c["client_id"], redirect_uri=c.get("redirect_uri"))
    except ValueError:
        publish(client_id=None, redirect_uri=None)


def write_token(tok):
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_DIR.chmod(0o700)
    tmp = TOKEN_DIR / ".token.json"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"access_token": tok["access_token"], "expires_at": int(time.time()) + int(tok.get("expires_in", 3600)),
                   "scope": tok.get("scope", SCOPE)}, f)
    os.replace(tmp, TOKEN_FILE)     # a new file each time: the container mounts the folder, not the file


def scopes(tok, default=""):
    """The permissions Google gave: read-only, or read and drafts; anything else is refused."""
    got = set(str(tok.get("scope", default)).split())
    if SCOPE not in got:
        raise ValueError("Google didn't give read access to Gmail (was the box ticked?)")
    if got - {SCOPE, DRAFTS}:
        raise ValueError(f"Google gave more than reading and drafts ({' '.join(sorted(got - {SCOPE, DRAFTS}))})")
    return DRAFTS in got


def refresh():
    need_root()
    if not CRED_FILE.is_file():
        TOKEN_FILE.unlink(missing_ok=True)
        publish(connected=False, account=None)
        return log("not connected (the Gmail row on pollux's hub: Connect)")
    try:
        cred, c = load(), client()
        tok = post(TOKEN_URL, {"client_id": c["client_id"], "client_secret": c["client_secret"],
                               "refresh_token": cred["refresh_token"], "grant_type": "refresh_token"})
    except ValueError as e:
        # invalid_grant: revoked at Google, the password changed, or the client is still in Testing (7 days)
        publish(error=f"{e}; Connect again")
        sys.exit(f"gmail: {e}; the assistant's mail stops when the current token runs out: Connect again on the hub")
    try:
        drafts = scopes(tok, SCOPE)
    except ValueError as e:
        publish(error=f"{e}: nothing written")
        sys.exit(f"gmail: {e}: nothing written")
    write_token(tok)
    publish(connected=True, drafts=drafts, error=None)
    log("access token renewed, good for an hour")


def connect(ask):
    """The hub's Connect, after Google sent the browser back with a code."""
    c = client()
    if ask.get("redirect_uri") != c.get("redirect_uri"):
        raise ValueError("the hub used another redirect address than the client's: make gmail-client again")
    tok = post(TOKEN_URL, {"client_id": c["client_id"], "client_secret": c["client_secret"], "code": ask["code"],
                           "redirect_uri": c["redirect_uri"], "grant_type": "authorization_code",
                           "code_verifier": ask["verifier"]})
    drafts = scopes(tok)        # Google lets the person untick a box: drafts may be off, reading may not
    if not tok.get("refresh_token"):
        raise ValueError("Google sent no refresh token: remove the app in your Google Account, then Connect again")
    try:
        who = profile(tok["access_token"]).get("emailAddress", "")
    except urllib.error.HTTPError as e:
        raise ValueError(f"Gmail refused the new access ({e.code}): is the Gmail API on in the project?") from None
    old = {}
    if CRED_FILE.is_file():
        try:
            old = load()
        except ValueError:
            pass
    save({"refresh_token": tok["refresh_token"], "account": who})
    # Revoke the old access only when it was for another account. Google revokes a client's whole grant
    # for an account at once, so revoking the same account's old token also kills the one just made
    # (Add drafts, or a second Connect). An old token without an account is from before this: keep it.
    if old.get("refresh_token") and old.get("account") and old["account"].lower() != who.lower():
        try:
            post(REVOKE_URL, {"token": old["refresh_token"]})
        except ValueError:
            pass
    write_token(tok)
    publish(connected=True, account=who, drafts=drafts, error=None)
    log("connected: read" + (" and drafts" if drafts else " only"))


def disconnect():
    if CRED_FILE.is_file():
        try:
            post(REVOKE_URL, {"token": load()["refresh_token"]})
            log("access revoked at Google")
        except ValueError as e:
            log(f"Google didn't take the revocation ({e}); remove it in your Google Account too")
        CRED_FILE.unlink()
    TOKEN_FILE.unlink(missing_ok=True)
    publish(connected=False, account=None, drafts=False, error=None)
    log("disconnected: the assistant has no mail tools")


def request():
    """What the path unit runs: one Connect or Disconnect the hub asked for."""
    need_root()
    try:
        ask = json.loads(ASK.read_text())
    except (OSError, ValueError):
        ask = {}
    ASK.unlink(missing_ok=True)       # the code is single-use either way
    nonce = str(ask.get("nonce", ""))[:64]
    try:
        if ask.get("action") == "connect":
            connect(ask)
        elif ask.get("action") == "disconnect":
            disconnect()
        else:
            return
        publish(done=nonce)
    except (ValueError, KeyError) as e:
        log(f"{ask.get('action')}: {e}")
        publish(done=nonce, error=str(e))


def tailnet_name():
    st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, check=True).stdout)
    name = (st.get("Self") or {}).get("DNSName", "").rstrip(".")
    if not name.endswith(".ts.net"):
        sys.exit("this box has no Tailscale name: is Tailscale up, with MagicDNS and HTTPS on?")
    return name


def serve_path():
    """tailscale serve passes https://<name>/gmail-callback, and nothing else, to the hub (port 80)."""
    r = subprocess.run(["tailscale", "serve", "--bg", f"--set-path={CALLBACK}", f"http://127.0.0.1:80{CALLBACK}"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        log("tailscale serve refused the callback path: " + (r.stderr or r.stdout).strip()[-300:])


def install():
    need_root()
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve(),
                                                                         state=STATE))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    for unit in ("bstar-gmail.timer", "bstar-gmail-ask.path"):
        subprocess.run(["systemctl", "enable", "--now", unit], check=True, capture_output=True)
    serve_path()
    publish_client()
    publish(connected=CRED_FILE.is_file())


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
    log(f"client kept encrypted in {CLIENT_FILE}. Now press Connect in the Gmail row of pollux's card on the hub.")


def status():
    need_root()
    if not CLIENT_FILE.is_file() and not CRED_FILE.is_file():
        return log("no Google OAuth client yet (make gmail-client)")
    if not CRED_FILE.is_file():
        return log("not connected (the Gmail row on pollux's hub: Connect)")
    try:
        t = json.loads(TOKEN_FILE.read_text())
        left = t["expires_at"] - time.time()
        what = "read and drafts" if DRAFTS in str(t.get("scope", "")).split() else "read only"
        log(f"connected ({what}); the access token is good for {int(left // 60)} more minutes" if left > 0
            else "connected, but the access token has run out: journalctl -u bstar-gmail")
    except FileNotFoundError:
        log("connected, but no access token yet: sudo ./host/gmail.py refresh")


def logout():
    need_root()
    disconnect()


if __name__ == "__main__":
    cmds = {"client": set_client, "install": install, "logout": logout, "status": status, "refresh": refresh,
            "request": request}
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd not in cmds:
        sys.exit(__doc__)
    cmds[cmd]()
