#!/usr/bin/env python3
"""Binary Star Gmail: the assistant's read-only access to your Gmail (pollux; docs, "Assistant").

The assistant (gateway/assistant.py) reads Gmail through Google's Gmail API with the gmail.readonly
permission: it can list, search and read mail, and nothing else, not send, delete, label or change
settings. You sign in once with your own Google Cloud OAuth client, and this keeps what that sign-in
gives (the refresh token, with the client's ID and secret) encrypted with this box's TPM and host key
in /etc/credstore.encrypted/bstar-gmail (root only), never in .env, a file in the repo, a command line
or a log.

The refresh token never reaches a container. A timer runs `refresh` every 30 minutes: it decrypts the
credential, asks Google for an access token (valid for an hour), and writes only that to
/run/binarystar/gmail/token.json (RAM, root only), which the assistant container reads. A copy taken
from the container stops working within the hour; after a reboot there is none until the timer runs.

  sudo ./host/gmail.py login     sign in (make gmail-login): asks for the OAuth client's ID and secret,
                                 prints Google's sign-in address and takes the address it sends you on to;
                                 then installs the timer. Again to change account or client.
  sudo ./host/gmail.py logout    revoke the access at Google and delete it (make gmail-logout)
  sudo ./host/gmail.py status    connected or not, and until when the access token is good
  sudo ./host/gmail.py refresh   what the timer runs

Revoking also works from Google: Google Account -> Security -> Your connections to third-party apps.
Standard library only.
"""
import base64, getpass, hashlib, json, os, pathlib, secrets, subprocess, sys, time, urllib.error, \
    urllib.parse, urllib.request

CRED = "bstar-gmail"
CRED_FILE = pathlib.Path("/etc/credstore.encrypted") / CRED
TOKEN_DIR = pathlib.Path("/run/binarystar/gmail")      # gateway/compose.yaml mounts it into the assistant
TOKEN_FILE = TOKEN_DIR / "token.json"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
# A Desktop app client may send you back to any port on 127.0.0.1. Nothing listens there: the browser
# shows that it can't connect, and its address bar holds the code, which you paste into login.
REDIRECT = "http://127.0.0.1:8765/"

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


def load():
    r = subprocess.run(["systemd-creds", "decrypt", f"--name={CRED}", str(CRED_FILE), "-"], capture_output=True)
    if r.returncode != 0:
        raise ValueError("can't decrypt " + str(CRED_FILE) + ": " + r.stderr.decode()[-200:])
    return json.loads(r.stdout)


def save(cred):
    CRED_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    r = subprocess.run(["systemd-creds", "encrypt", f"--name={CRED}", "--with-key=auto", "-", str(CRED_FILE)],
                       input=json.dumps(cred).encode(), capture_output=True)
    if r.returncode != 0:
        sys.exit("systemd-creds encrypt failed: " + r.stderr.decode()[-200:])
    CRED_FILE.chmod(0o600)


def write_token(tok):
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_DIR.chmod(0o700)
    tmp = TOKEN_DIR / ".token.json"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"access_token": tok["access_token"], "expires_at": int(time.time()) + int(tok.get("expires_in", 3600)),
                   "scope": tok.get("scope", SCOPE)}, f)
    os.replace(tmp, TOKEN_FILE)     # a new file each time: the container mounts the folder, not the file


def refresh():
    need_root()
    if not CRED_FILE.is_file():
        TOKEN_FILE.unlink(missing_ok=True)
        return log("not connected (make gmail-login)")
    cred = load()
    try:
        tok = post(TOKEN_URL, {"client_id": cred["client_id"], "client_secret": cred["client_secret"],
                               "refresh_token": cred["refresh_token"], "grant_type": "refresh_token"})
    except ValueError as e:
        # invalid_grant: revoked at Google, the password changed, or the client is still in Testing (7 days)
        sys.exit(f"gmail: {e}; the assistant's mail stops when the current token runs out: make gmail-login again")
    if set(tok.get("scope", SCOPE).split()) != {SCOPE}:
        sys.exit(f"gmail: Google gave a different permission ({tok.get('scope')}), not only read-only: nothing written")
    write_token(tok)
    log("access token renewed, good for an hour")


def ask(prompt, secret=False):
    if sys.stdin.isatty():
        return (getpass.getpass(prompt) if secret else input(prompt)).strip()
    return sys.stdin.readline().strip()


def login():
    need_root()
    print("You need an OAuth client of type Desktop app from your own Google Cloud project, with the Gmail API "
          "on and its consent screen published (In production); docs, \"Assistant\".\n")
    client_id = ask("OAuth client ID: ")
    client_secret = ask("OAuth client secret (it isn't shown): ", secret=True)
    if not client_id.endswith(".apps.googleusercontent.com") or not client_secret:
        sys.exit("that isn't an OAuth client ID (…apps.googleusercontent.com) and secret: nothing saved")
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(16)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPE,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    print(f"\n1. Open this address in a browser and sign in to the Gmail account the assistant reads:\n\n{url}\n")
    print("2. Google warns that it hasn't verified the app (it is your own): Advanced -> Go to ... -> Continue.")
    print("   It asks only to \"View your email messages and settings\".")
    print("3. The browser then can't open a page on 127.0.0.1. That is expected: copy the whole address from")
    print("   its address bar and paste it here.\n")
    back = urllib.parse.urlparse(ask("Address: "))
    got = urllib.parse.parse_qs(back.query)
    if got.get("error"):
        sys.exit(f"Google says {got['error'][0]}: nothing saved")
    if got.get("state", [""])[0] != state or not got.get("code"):
        sys.exit("that isn't the address Google sent back for this sign-in: nothing saved")
    try:
        tok = post(TOKEN_URL, {"client_id": client_id, "client_secret": client_secret, "code": got["code"][0],
                               "redirect_uri": REDIRECT, "grant_type": "authorization_code", "code_verifier": verifier})
    except ValueError as e:
        sys.exit(f"{e}: nothing saved")
    if set(tok.get("scope", "").split()) != {SCOPE}:
        sys.exit(f"Google gave {tok.get('scope')!r}, not only read-only Gmail: nothing saved")
    if not tok.get("refresh_token"):
        sys.exit("Google sent no refresh token: remove the app's access in your Google Account, then try again")
    try:
        who = profile(tok["access_token"]).get("emailAddress", "?")
    except urllib.error.HTTPError as e:
        sys.exit(f"Gmail refused the new access ({e.code} {e.reason}): is the Gmail API on in the project? Nothing saved")
    old = None
    if CRED_FILE.is_file():
        try:
            old = load().get("refresh_token")
        except ValueError:
            pass
    save({"client_id": client_id, "client_secret": client_secret, "refresh_token": tok["refresh_token"]})
    if old and old != tok["refresh_token"]:
        try:
            post(REVOKE_URL, {"token": old})
        except ValueError:
            pass
    write_token(tok)
    install()
    sealed = "this box's TPM and host key" if subprocess.run(["systemd-analyze", "has-tpm2"],
                                                             capture_output=True).returncode == 0 else "this box's host key"
    log(f"connected to {who}, read-only. Kept encrypted with {sealed} in {CRED_FILE}; the assistant's mail tools "
        "work now (a chat started before this needs a new one).")


def install():
    need_root()
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve()))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "bstar-gmail.timer"], check=True, capture_output=True)


def logout():
    need_root()
    if CRED_FILE.is_file():
        try:
            post(REVOKE_URL, {"token": load()["refresh_token"]})
            log("access revoked at Google")
        except ValueError as e:
            log(f"Google didn't take the revocation ({e}); remove it in your Google Account too")
        CRED_FILE.unlink()
    TOKEN_FILE.unlink(missing_ok=True)
    subprocess.run(["systemctl", "disable", "--now", "bstar-gmail.timer"], capture_output=True)
    for name in UNITS:
        pathlib.Path("/etc/systemd/system", name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"])
    log("disconnected: the assistant has no mail tools")


def status():
    need_root()
    if not CRED_FILE.is_file():
        return log("not connected (make gmail-login)")
    try:
        t = json.loads(TOKEN_FILE.read_text())
        left = t["expires_at"] - time.time()
        log(f"connected; the access token is good for {int(left // 60)} more minutes" if left > 0
            else "connected, but the access token has run out: journalctl -u bstar-gmail")
    except FileNotFoundError:
        log("connected, but no access token yet: sudo ./host/gmail.py refresh")


if __name__ == "__main__":
    cmds = {"login": login, "logout": logout, "status": status, "refresh": refresh}
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd not in cmds:
        sys.exit(__doc__)
    cmds[cmd]()
