#!/usr/bin/env python3
"""Binary Star Plaid: the assistant's read-only view of each account's banks (pollux; docs, "Banks").

Every account on the chat page connects its own banks: Settings, Preferences, Banks, Connect a bank. That
opens a page Plaid hosts (Hosted Link), where the person picks the bank and signs in, at Chase and others
on the bank's own site. No bank password ever comes here. Plaid then sends the browser back to
https://<pollux's Tailscale name>/bank-callback (gateway/open-webui/banks.py), and this script trades the
result for an access token. It asks Plaid for one product, Transactions, which also carries the balances:
nothing here can move money.

The chat page only asks, as files in gateway/state/plaid-asks/, which a path unit carries out as root.
Plaid's client ID and secret (bstar-plaid-client) and each account's access tokens (bstar-plaid-u-<account>)
are encrypted with this box's TPM and host key in /etc/credstore.encrypted, never in .env, a file in the
repo, a command line or a log. They never reach a container. A timer runs `refresh` every 4 hours, and sooner while a new bank's history is still coming: for each
account it writes the balances and up to two years of transactions to
/run/binarystar/plaid/<account>/bank.json (RAM, root only), which the assistant container reads; after a
reboot there are none until the timer runs. gateway/state/plaid/users.json says how each bank is, for the
chat page: names and problems, never a balance, a transaction, a token or a secret.

A link belongs to the account that asked for it: the way back carries a secret only Plaid was told, and the
chat page checks that the browser is signed in to that account. A link finished without coming back is
removed at Plaid, not kept.

Plaid's free Trial allows 10 connections ever: removing one does not give it back. So this counts them,
stops at 10, and repairs a broken one, or changes which of its accounts are shared, in place (update mode)
instead of making a new one. The sandbox, with
its made-up banks, has no such limit.

  sudo ./host/plaid.py client    make plaid-client: sandbox or production, the client ID and the secret
                                 (asked for, or three lines on stdin); installs the rest
  sudo ./host/plaid.py install   the units (client runs it; again after UNITS change)
  sudo ./host/plaid.py logout    remove every account's banks at Plaid and here (make plaid-logout)
  sudo ./host/plaid.py status    each account's banks, and when they were last read
  sudo ./host/plaid.py refresh   what the timer runs
  sudo ./host/plaid.py request   what the path unit runs: carry out the chat page's asks

Standard library only.
"""
import contextlib, fcntl, getpass, hashlib, json, os, pathlib, re, secrets, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request

CLIENT = "bstar-plaid-client"           # client_id, secret, env, redirect_uri, made (connections used up)
PREFIX = "bstar-plaid-u-"               # + the account: its banks' access tokens
CREDSTORE = pathlib.Path("/etc/credstore.encrypted")
DATA_DIR = pathlib.Path("/run/binarystar/plaid")            # gateway/compose.yaml mounts it into the assistant
LINKS = pathlib.Path("/run/binarystar/plaid-links")         # links not finished yet; no container sees it
LOCK = pathlib.Path("/run/binarystar/plaid.lock")
REPO = pathlib.Path(__file__).resolve().parent.parent
STATE = REPO / "gateway" / "state"
ASKS = STATE / "plaid-asks"
USERS = STATE / "plaid" / "users.json"
CALLBACK = "/bank-callback"
ACCOUNT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
HOSTS = {"sandbox": "https://sandbox.plaid.com", "production": "https://production.plaid.com"}
TRIAL_ITEMS = 10
HISTORY_DAYS = 730                      # fixed when a bank is connected: Plaid can't extend it later
LINK_LIFE = 1800                        # seconds a link to Plaid's page works
SETTLE = 600                            # Plaid says a new history is complete seconds before its rows come
READ_AGAIN = 4 * 3600                   # how long a new bank's history is waited for; then the timer is enough
REPAIR = {"ITEM_LOGIN_REQUIRED", "PENDING_EXPIRATION", "PENDING_DISCONNECT", "ACCESS_NOT_GRANTED"}

UNITS = {
    "bstar-plaid.service": """[Unit]
Description=Binary Star: each account's bank balances and transactions for the assistant (host/plaid.py refresh)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=10min
ExecStart=/usr/bin/python3 {script} refresh
""",
    "bstar-plaid.timer": """[Unit]
Description=Binary Star: read the connected banks every 4 hours

[Timer]
OnBootSec=2min
OnUnitActiveSec=4h

[Install]
WantedBy=timers.target
""",
    "bstar-plaid-ask.service": """[Unit]
Description=Binary Star: connect, repair or remove an account's bank from the chat page (host/plaid.py request)
After=network-online.target
StartLimitIntervalSec=0

[Service]
Type=oneshot
TimeoutStartSec=5min
ExecStart=/usr/bin/python3 {script} request
""",
    "bstar-plaid-ask.path": """[Unit]
Description=Binary Star: watch for the chat page's bank asks (gateway/state/plaid-asks)

[Path]
PathExistsGlob={state}/plaid-asks/*.ask
Unit=bstar-plaid-ask.service

[Install]
WantedBy=paths.target
""",
}


class PlaidError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"Plaid refused it ({code}: {message})")
        self.code = code


def log(msg):
    print(f"plaid: {msg}", flush=True)


def need_root():
    if os.geteuid() != 0:
        sys.exit("run with sudo")


@contextlib.contextmanager
def locked():
    """One at a time: the timer and an ask both rewrite the tokens and users.json."""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def load(name):
    r = subprocess.run(["systemd-creds", "decrypt", f"--name={name}", str(CREDSTORE / name), "-"], capture_output=True)
    if r.returncode != 0:
        raise ValueError(f"can't decrypt {CREDSTORE / name}: " + r.stderr.decode()[-200:])
    return json.loads(r.stdout)


def save(cred, name):
    """Encrypted beside the old one, then swapped in: a failure never loses a token."""
    CREDSTORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path, tmp = CREDSTORE / name, CREDSTORE / f".{name}.tmp"
    r = subprocess.run(["systemd-creds", "encrypt", f"--name={name}", "--with-key=auto", "-", str(tmp)],
                       input=json.dumps(cred).encode(), capture_output=True)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise ValueError("systemd-creds encrypt failed: " + r.stderr.decode()[-200:])
    tmp.chmod(0o600)
    os.replace(tmp, path)


def write_json(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    tmp.chmod(mode)
    os.replace(tmp, path)


def read_json(path):
    try:
        got = json.loads(path.read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def client():
    if not (CREDSTORE / CLIENT).is_file():
        raise ValueError("no Plaid keys yet: make plaid-client")
    return load(CLIENT)


def call(c, path, **body):
    req = urllib.request.Request(HOSTS[c["env"]] + path, json.dumps(body).encode(), {
        "Content-Type": "application/json", "PLAID-CLIENT-ID": c["client_id"], "PLAID-SECRET": c["secret"]})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e)
        except Exception:
            err = {}
        raise PlaidError(err.get("error_code") or e.code, err.get("error_message") or e.reason) from None


def accounts():
    return sorted(p.name[len(PREFIX):] for p in CREDSTORE.glob(PREFIX + "*") if ACCOUNT_ID.fullmatch(p.name[len(PREFIX):]))


def banks(user):
    return load(PREFIX + user)["items"] if (CREDSTORE / (PREFIX + user)).is_file() else []


def save_banks(user, items):
    if items:
        save({"items": items}, PREFIX + user)
    else:
        (CREDSTORE / (PREFIX + user)).unlink(missing_ok=True)


def short(item_id):
    """How the chat page names a bank: Plaid's own id stays here."""
    return hashlib.sha256(item_id.encode()).hexdigest()[:16]


def data_file(user):
    return DATA_DIR / user / "bank.json"


def publish(c, user=None, **fields):
    u = read_json(USERS)
    u["client"] = {"env": c["env"], "made": c.get("made", 0), "limit": TRIAL_ITEMS if c["env"] == "production" else 0} if c else {}
    per = u.setdefault("users", {})
    if user:
        got = read_json(data_file(user))
        per.setdefault(user, {}).update(fields, t=int(time.time()), read=got.get("t", 0), banks=[
            {"id": i["id"], "name": i["name"], "error": i.get("error") or "", "repair": bool(i.get("repair")),
             "accounts": len(i.get("accounts") or [])} for i in got.get("items", [])])
    write_json(USERS, u)


# ---- reading the banks ---------------------------------------------------------------------------------

def transactions(c, token):
    """Every transaction Plaid has for a bank: from the start each time, so there is no cursor to lose.
    (rows by id, whether the whole history is in)"""
    for attempt in range(3):
        rows, cursor, status = {}, "", ""
        try:
            while True:
                r = call(c, "/transactions/sync", access_token=token, count=500, **({"cursor": cursor} if cursor else {}))
                for t in r.get("added", []) + r.get("modified", []):
                    rows[t["transaction_id"]] = t
                for t in r.get("removed", []):
                    rows.pop(t["transaction_id"], None)
                status = r.get("transactions_update_status") or status
                if not r.get("has_more"):
                    return rows, status == "HISTORICAL_UPDATE_COMPLETE"
                if r["next_cursor"] == cursor:
                    raise ValueError("Plaid's pages don't move on")
                cursor = r["next_cursor"]
        except PlaidError as e:
            if e.code != "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION" or attempt == 2:
                raise


def account_row(a):
    b = a.get("balances") or {}
    return {"id": a["account_id"], "name": a.get("name") or a.get("official_name") or "?", "mask": a.get("mask") or "",
            "type": a.get("type") or "", "subtype": a.get("subtype") or "", "current": b.get("current"),
            "available": b.get("available"), "limit": b.get("limit"),
            "currency": b.get("iso_currency_code") or b.get("unofficial_currency_code") or "USD"}


def transaction_row(t):
    cat = t.get("personal_finance_category") or {}
    return {"account": t["account_id"], "date": t["date"], "amount": t["amount"],
            "currency": t.get("iso_currency_code") or t.get("unofficial_currency_code") or "USD",
            "name": str(t.get("merchant_name") or t.get("name") or "?")[:120], "pending": bool(t.get("pending")),
            "category": cat.get("primary") or "", "detail": cat.get("detailed") or ""}


def read_banks(c, user):
    """bank.json for one account. A bank that can't be read now keeps what was read before, with the problem."""
    before = {i["id"]: i for i in read_json(data_file(user)).get("items", [])}
    out = []
    for item in banks(user):
        key = short(item["item_id"])
        one = {"id": key, "name": item["name"], "error": None, "repair": False}
        try:
            rows, complete = transactions(c, item["access_token"])
            # sync names only accounts that have transactions; this is every one the person shares now, and
            # what was read from one they no longer share goes
            accts = call(c, "/accounts/get", access_token=item["access_token"])["accounts"]
            shared = {a["account_id"] for a in accts}
            one.update(accounts=[account_row(a) for a in accts], complete=complete and time.time() - since(item) > SETTLE, t=int(time.time()),
                       transactions=sorted((transaction_row(t) for t in rows.values() if t["account_id"] in shared), key=lambda x: x["date"], reverse=True))
        except (ValueError, OSError, KeyError) as e:
            code = getattr(e, "code", "")
            log(f"{user[:8]}: {item['name']}: {e}")
            one = {"accounts": [], "transactions": [], "complete": False, "t": 0, **before.get(key, {}), **one,
                   "error": str(e), "repair": code in REPAIR}
        out.append(one)
    if out:
        DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        data_file(user).parent.mkdir(mode=0o700, exist_ok=True)
        write_json(data_file(user), {"env": c["env"], "t": int(time.time()), "items": out}, 0o600)
    else:
        drop_data(user)


def since(item):
    """When a bank last began sending older transactions: connected, or its accounts changed."""
    return max(item["t"], item.get("changed", 0))


def read_again():
    """A new bank's (or account's) older transactions reach Plaid seconds to hours after it is connected. Until they are in,
    read again soon, each time after a longer wait, and not only at the timer's next turn."""
    ages = []
    for user in accounts():
        waiting = {i["id"] for i in read_json(data_file(user)).get("items", []) if not i.get("complete") and not i.get("error")}
        ages += [time.time() - since(i) for i in banks(user) if short(i["item_id"]) in waiting]
    if ages and min(ages) < READ_AGAIN:
        r = subprocess.run(["systemd-run", "--quiet", "--collect", f"--on-active={max(10, int(min(ages) / 2))}", "--timer-property=AccuracySec=1s",
                            "systemctl", "start", "bstar-plaid.service"], capture_output=True)
        if r.returncode != 0:
            log("can't plan the next read: " + r.stderr.decode()[-200:])


def drop_data(user):
    data_file(user).unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        data_file(user).parent.rmdir()


def remove(c, item):
    try:
        call(c, "/item/remove", access_token=item["access_token"])
    except PlaidError as e:
        if e.code not in ("ITEM_NOT_FOUND", "INVALID_ACCESS_TOKEN"):
            raise


def refresh():
    need_root()
    with locked():
        try:
            c = client()
        except ValueError as e:
            return log(str(e))
        sweep(c)
        live = accounts()
        for d in DATA_DIR.glob("*") if DATA_DIR.is_dir() else []:
            if d.is_dir() and d.name not in live:
                drop_data(d.name)
        for user in live:
            try:
                read_banks(c, user)
                publish(c, user)
            except ValueError as e:
                log(f"{user[:8]}: {e}")
        publish(c)
        read_again()
        log(f"read the banks of {len(live)} account(s)" if live else "no account has connected a bank")


# ---- connecting ----------------------------------------------------------------------------------------

def start(c, user, item=None, choose=False):
    """A link to Plaid's page, to connect a new bank or (item) sign in again to one, or choose its accounts."""
    if not item and c["env"] == "production":
        waiting = sum(not read_json(f).get("item") for f in LINKS.glob("*.json"))
        if c.get("made", 0) + waiting >= TRIAL_ITEMS:
            raise ValueError(f"the free Plaid plan's {TRIAL_ITEMS} connections are used up or being used now")
    state = secrets.token_urlsafe(32)
    body = {"client_name": "Binary Star", "language": "en", "country_codes": ["US"],
            "user": {"client_user_id": hashlib.sha256(user.encode()).hexdigest()[:32]},
            "hosted_link": {"completion_redirect_uri": c["redirect_uri"] + "?" + urllib.parse.urlencode({"state": state}),
                            "url_lifetime_seconds": LINK_LIFE}}
    if item:        # update mode: no products, the same connection
        body["access_token"] = item["access_token"]
        if choose:
            body["update"] = {"account_selection_enabled": True}
    else:
        body.update(products=["transactions"], transactions={"days_requested": HISTORY_DAYS})
    r = call(c, "/link/token/create", **body)
    LINKS.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_json(LINKS / f"{state}.json", {"user": user, "link_token": r["link_token"], "item": item["item_id"] if item else None,
                                         "t": int(time.time())}, 0o600)
    return r["hosted_link_url"]


def results(c, link):
    """The new banks a link ended with: [(public token, bank's name)]."""
    r = call(c, "/link/token/get", link_token=link["link_token"])
    return [(x["public_token"], str((x.get("institution") or {}).get("name") or "Bank")[:60])
            for s in r.get("link_sessions") or [] for x in ((s.get("results") or {}).get("item_add_results") or [])]


def exchange(c, public):
    got = call(c, "/item/public_token/exchange", public_token=public)
    if c["env"] == "production":
        c["made"] = c.get("made", 0) + 1
        save(c, CLIENT)
    return got


def finish(c, user, state):
    f = LINKS / f"{state}.json"
    link = read_json(f) if re.fullmatch(r"[\w-]{20,64}", state) else {}
    if not link or link.get("user") != user:
        raise ValueError("this link has run out, or was another account's: nothing changed")
    if link.get("item"):
        f.unlink(missing_ok=True)
        # either way the person may have shared more accounts: many banks always ask
        save_banks(user, [{**i, "changed": int(time.time())} if i["item_id"] == link["item"] else i for i in banks(user)])
        read_banks(c, user)
        return log(f"{user[:8]}: signed in to a bank again, or changed its accounts")
    new = []
    for _ in range(5):          # Plaid may need a moment after sending the browser back
        new = results(c, link)
        if new:
            break
        time.sleep(1)
    f.unlink(missing_ok=True)
    if not new:
        raise ValueError("no bank was connected: Plaid's page was closed before the end")
    items = banks(user)
    for public, name in new:
        got = exchange(c, public)
        items.append({"item_id": got["item_id"], "access_token": got["access_token"], "name": name, "t": int(time.time())})
        save_banks(user, items)     # each at once: a token lost is a connection lost
    read_banks(c, user)
    log(f"{user[:8]}: connected {len(new)} bank(s)")


def sweep(c):
    """Links nobody came back from. One finished at Plaid all the same is removed there: who finished it was
    never checked, so it is not this account's to keep."""
    for f in LINKS.glob("*.json") if LINKS.is_dir() else []:
        link = read_json(f)
        if time.time() - link.get("t", 0) < LINK_LIFE * 2:
            continue
        try:
            for public, _ in [] if link.get("item") else results(c, link):
                remove(c, exchange(c, public))
                log("a bank connected on a link nobody came back from: removed at Plaid")
        except (ValueError, OSError, KeyError) as e:
            log(f"an unfinished link: {e}")
            if time.time() - link.get("t", 0) < 6 * 3600:       # Plaid keeps the result 6 hours: try again
                continue
        f.unlink(missing_ok=True)


def find_bank(user, key):
    got = next((i for i in banks(user) if short(i["item_id"]) == key), None)
    if not got:
        raise ValueError("that bank isn't connected")
    return got


def disconnect(c, user, key):
    gone = find_bank(user, key)
    remove(c, gone)         # a failure keeps it here too, to try again: Plaid must not go on reading it
    save_banks(user, [i for i in banks(user) if i["item_id"] != gone["item_id"]])
    old = read_json(data_file(user))
    left = [i for i in old.get("items", []) if i["id"] != key]
    if left:
        write_json(data_file(user), {**old, "items": left}, 0o600)
    else:
        drop_data(user)
    log(f"{user[:8]}: a bank removed at Plaid and here")


def request():
    """What the path unit runs: each thing the chat page asked for, for its own account."""
    need_root()
    with locked():
        for f in sorted(ASKS.glob("*.ask")):
            ask = read_json(f)
            f.unlink(missing_ok=True)
            user, nonce, action = str(ask.get("user") or ""), str(ask.get("nonce") or "")[:64], ask.get("action")
            if not ACCOUNT_ID.fullmatch(user):
                log("an ask without an account: skipped")
                continue
            c, url, error = None, "", None
            try:
                c = client()
                if action == "connect":
                    url = start(c, user)
                elif action == "repair":
                    url = start(c, user, find_bank(user, str(ask.get("bank") or "")))
                elif action == "accounts":
                    url = start(c, user, find_bank(user, str(ask.get("bank") or "")), choose=True)
                elif action == "finish":
                    finish(c, user, str(ask.get("state") or ""))
                elif action == "disconnect":
                    disconnect(c, user, str(ask.get("bank") or ""))
                else:
                    error = "no such action"
            except (ValueError, OSError, KeyError) as e:
                error = str(e)
                log(f"{user[:8]} {action}: {e}")
            publish(c, user, done=nonce, url=url, error=error)
            if action == "finish" and c:
                read_again()


# ---- setting up ----------------------------------------------------------------------------------------

def tailnet_name():
    st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, check=True).stdout)
    name = (st.get("Self") or {}).get("DNSName", "").rstrip(".")
    if not name.endswith(".ts.net"):
        sys.exit("this box has no Tailscale name: is Tailscale up, with MagicDNS and HTTPS on?")
    return name


def install():
    need_root()
    for name, text in UNITS.items():
        pathlib.Path("/etc/systemd/system", name).write_text(text.format(script=pathlib.Path(__file__).resolve(), state=STATE))
    ASKS.mkdir(parents=True, exist_ok=True)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    for unit in ("bstar-plaid.timer", "bstar-plaid-ask.path"):
        subprocess.run(["systemctl", "enable", "--now", unit], check=True, capture_output=True)


def ask(prompt, secret=False):
    if sys.stdin.isatty():
        return (getpass.getpass(prompt) if secret else input(prompt)).strip()
    return sys.stdin.readline().strip()


def set_client():
    need_root()
    env = ask("Which Plaid environment, sandbox (made-up banks) or production [sandbox]: ").lower() or "sandbox"
    if env not in HOSTS:
        sys.exit("sandbox or production: nothing saved")
    c = {"client_id": ask("Plaid client ID: "), "secret": ask(f"Plaid {env} secret (it isn't shown): ", secret=True),
         "env": env, "redirect_uri": f"https://{tailnet_name()}{CALLBACK}", "made": 0}
    try:
        call(c, "/institutions/get", count=1, offset=0, country_codes=["US"])
    except (ValueError, OSError) as e:
        sys.exit(f"{e}: nothing saved")
    with locked():
        old = client() if (CREDSTORE / CLIENT).is_file() else None
        if old and old["client_id"] == c["client_id"]:
            c["made"] = old.get("made", 0)
        if old and (old["env"], old["client_id"]) != (c["env"], c["client_id"]) and accounts():
            if old["env"] == "production":
                sys.exit("real banks are connected with the old keys: make plaid-logout first (it uses up their connections)")
            forget_all(old)         # the made-up banks mean nothing outside the sandbox
        save(c, CLIENT)
        publish(c)
    install()
    log(f"keys kept encrypted ({env}). Now each person presses Connect a bank in the chat page's Settings, Preferences.")


def forget_all(c):
    left = 0
    for user in accounts():
        keep = []
        for item in banks(user):
            try:
                remove(c, item)
            except (ValueError, OSError) as e:
                log(f"{user[:8]}: {item['name']} stays, Plaid didn't remove it: {e}")
                keep.append(item)
        save_banks(user, keep)
        left += len(keep)
        read_banks(c, user) if keep else drop_data(user)
        publish(c, user, url="", error=None)
    return left


def logout():
    need_root()
    with locked():
        left = forget_all(client())
    log(f"{left} bank(s) could not be removed: run it again" if left else "every bank is removed at Plaid and here")


def status():
    need_root()
    try:
        c = client()
    except ValueError as e:
        return log(str(e))
    log(f"{c['env']}" + (f": {c.get('made', 0)} of {TRIAL_ITEMS} connections used" if c["env"] == "production" else " (made-up banks)"))
    for user in accounts():
        for i in read_json(data_file(user)).get("items", []):
            log(f"{user[:8]}: {i['name']}: " + (i["error"] or f"{len(i['accounts'])} account(s), {len(i['transactions'])} transactions, "
                                               f"read {int((time.time() - i['t']) // 60)} minutes ago"))


if __name__ == "__main__":
    cmds = {"client": set_client, "install": install, "logout": logout, "status": status, "refresh": refresh, "request": request}
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd not in cmds:
        sys.exit(__doc__)
    cmds[cmd]()
