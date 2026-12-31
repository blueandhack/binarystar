"""The base every part uses: configuration, accounts and their folders, the JSON stores, times, the
model, the account's settings (watcher.json), and what the chat page tells (its owner, its accounts,
each account's memories).
"""
import contextvars, copy, json, os, pathlib, re, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta


KEY = os.environ.get("ASSISTANT_KEY", "")


GMAIL_DIR = pathlib.Path(os.environ.get("GMAIL_DIR", "/gmail"))   # host/gmail.py: <account>/token.json


CHAT_URL = os.environ.get("CHAT_URL", "http://pollux:3000/")   # the chat page: a push's link must be on it


LITELLM = os.environ.get("LITELLM_URL", "http://litellm:4000/v1").rstrip("/")


LITELLM_KEY = os.environ.get("LITELLM_KEY", "")


OPENWEBUI = os.environ.get("OPENWEBUI_URL", "http://open-webui:8080").rstrip("/")


DATA = pathlib.Path(os.environ.get("ASSISTANT_DATA", "/data"))


USERS = DATA / "users"                     # one folder per account: its watcher, reminders and devices


ACCOUNT = contextvars.ContextVar("account", default="")   # whose request or watcher pass this is


ACCOUNT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def account():
    """The account this request is for: Open WebUI names it on every call; there is no shared default."""
    a = ACCOUNT.get()
    if not ACCOUNT_ID.fullmatch(a):
        raise ValueError("no account named (Open WebUI sends X-Binarystar-User)")
    return a


def home():
    d = USERS / account()
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def write_private(path, data):
    """Write a file only this container's user can read, whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


class Store:
    """One JSON file in the account's folder (home()), with what it holds until something is written.

    load() gives a fresh copy each time: the file's values over the defaults (a key added later starts at
    its default), or only the defaults when the file is missing or can't be read. Take .lock around a
    load and its save, so two threads (a request and the watcher) don't each write over the other."""

    def __init__(self, name, defaults=None):
        self.name, self.defaults, self.lock = name, defaults or {}, threading.RLock()

    def load(self):
        try:
            got = json.loads((home() / self.name).read_text())
        except (OSError, ValueError):
            got = {}
        return {**copy.deepcopy(self.defaults), **(got if isinstance(got, dict) else {})}

    def save(self, data):
        write_private(home() / self.name, json.dumps(data, indent=1).encode())


def accounts():
    """Every account with a folder here or a Gmail token: the watcher looks after each."""
    found = {p.name for p in USERS.glob("*") if p.is_dir() and ACCOUNT_ID.fullmatch(p.name)}
    try:
        found |= {p.name for p in GMAIL_DIR.glob("*") if p.is_dir() and ACCOUNT_ID.fullmatch(p.name)}
    except OSError:
        pass
    return sorted(found)


def local_day(s=None):
    """Midnight, local time, of a day the model names (2026-12-20, today, tomorrow); today without one."""
    s = str(s or "today").strip().lower()
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    if s in ("today", "now"):
        return today
    if s == "tomorrow":
        return today + timedelta(days=1)
    if s == "yesterday":
        return today - timedelta(days=1)
    return datetime.fromisoformat(s[:10]).astimezone().replace(hour=0, minute=0, second=0, microsecond=0)


def local_time(s):
    """A time the model names (2026-12-20 15:30, 2026-12-20T15:30:00-08:00): local unless it says otherwise."""
    t = datetime.fromisoformat(str(s).strip().replace(" ", "T", 1))
    return t if t.tzinfo else t.astimezone()


def is_day(s):
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s or "").strip()))


def hm(t):
    return t.strftime("%H:%M")


ATTACH_MAX = 25 * 1024 * 1024


WEB_AGENT = "binarystar-assistant/1 (+https://github.com/blueandhack/binarystar)"


def web_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": WEB_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def hhmm(s, default):
    s = str(s or default).strip()
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", s):
        raise ValueError(f"{s!r} isn't a time of day (HH:MM)")
    return s


def scrub(text, n=300):
    """Text from a letter, without full account, card or ID numbers: 8+ digits in a row, a social security number's
    3-2-4, or a card's groups of four keep their last 4. Dates and phone numbers stay."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    last4 = lambda m: "…" + re.sub(r"\D", "", m.group())[-4:]
    # a full stop or comma may end the number (the end of a sentence), but not go on with digits (1,234.56)
    text = re.sub(r"(?<![\w.,-])\d{4}(?:[ -]\d{4}){2,}(?:[ -]\d{1,4})?(?![\w-]|[.,]\d)", last4, text)
    text = re.sub(r"(?<![\w.,-])\d{3}-\d{2}-\d{4}(?![\w-]|[.,]\d)", last4, text)
    text = re.sub(r"(?<![\d.,])\d{8,}(?!\d|[.,]\d)", last4, text)
    return text[:n]


DEFAULT_RULES = (
    "Notify me now about: mail from a real person that asks me something or needs an answer soon; money "
    "leaving my accounts, a sign-in or security alert I might not expect; a delivery arriving today; anything "
    "with a deadline today or tomorrow.\n"
    "Everything else that is worth knowing can wait for the morning brief.\n"
    "Skip: newsletters, promotions, receipts, social media and other automated mail, unless a rule above names it.")


DEFAULTS = {"on": True, "paused_until": 0, "interval": 10, "quiet": "22:00-07:00", "daily_limit": 8,
            "remind": 15, "mail": True, "meetings": True, "trips": True, "money": True, "packages": True, "returns": True, "returns_min": 50, "prices": True, "recaps": True, "flights": True, "cases": True, "leave": True, "leave_buffer": 0, "model": "qwen4-35b-a3b", "rules": DEFAULT_RULES}


ABOUT = """

What they told the chat page to remember about themselves (who people are, what they work on). It helps
you see who and what matters to them; their rules above still decide:
{facts}"""


WATCHER = Store("watcher.json", {**DEFAULTS, "seen": {}, "reminded": {}, "held": [], "day": "", "sent_today": 0,
                                 "last_check": 0, "last_calendar": 0, "log": []})


def watch_log(w, what):
    w["log"] = (w["log"] + [[int(time.time()), what]])[-30:]
    print(f"watcher: {what}", flush=True)


def clock(t):
    return datetime.fromtimestamp(t).astimezone().strftime("%a %H:%M")


def quiet_now(w, now=None):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})", str(w.get("quiet") or ""))
    if not m:
        return False
    a, b = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
    t = datetime.fromtimestamp(now or time.time()).astimezone()
    x = t.hour * 60 + t.minute
    return a <= x < b if a <= b else (x >= a or x < b)


def chat_link(prompt):
    """A tap opens the chat page with the Assistant, asked this at once."""
    return CHAT_URL + "?" + urllib.parse.urlencode({"models": "assistant", "q": prompt})


class ModelOff(OSError):
    """No model is answering now (the boxes' model servers are stopped, or loading). The mail being read isn't
    at fault, so its reader keeps it for a later pass, however many times this happens."""


ANSWERED_BY = {}     # the watcher's model -> the one that last answered for it: cluster's DeepSeek while they are off


def litellm_chat(body, timeout):
    req = urllib.request.Request(f"{LITELLM}/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {LITELLM_KEY}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def model_answers(model):
    """Does it answer the smallest question? Tells a stopped model from a mail it can't take."""
    try:
        litellm_chat({"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "Hi"}]}, 120)
        return True
    except (OSError, ValueError):
        return False


def ask_model(model, system, user):
    body = {"model": model, "temperature": 0, "max_tokens": 1500, "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    try:
        got = litellm_chat(body, 300)
    except urllib.error.HTTPError as e:
        if (e.code == 429 or e.code >= 500) and not model_answers(model):
            raise ModelOff(f"{model} is off (HTTP {e.code})") from e
        raise
    except urllib.error.URLError as e:
        raise ModelOff(f"the gateway isn't answering ({e.reason})") from e
    ANSWERED_BY[model] = got.get("model") or model
    text = got["choices"][0]["message"].get("content") or ""
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("the model's answer had no JSON")
    return json.loads(text[start:end + 1])


MEMORY = {}     # account -> {"t", "facts", "count", "about_you", "changed"}


def from_chat_page(path, **params):
    """A key-only route of open-webui/webpush.py, for this account."""
    return from_chat_page_plain(path, **params, user=account())


def from_chat_page_plain(path, **params):
    """A key-only route of open-webui/webpush.py that is about no one account (the owner, the account list)."""
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{OPENWEBUI}/api/binarystar/assistant/{path}" + (f"?{q}" if q else ""),
                                 headers={"Authorization": f"Bearer {KEY}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def memory_state():
    """The account's memories on the chat page (Settings > Personalization > Memory): fetched at most every
    10 minutes. The hub gets only how many and when, never what they say."""
    now = time.time()
    m = MEMORY.setdefault(account(), {"t": 0, "facts": [], "count": 0, "about_you": 0, "changed": 0})
    if now - m["t"] < 600:
        return m
    m["t"] = now
    try:
        got = from_chat_page("memories")
    except (OSError, ValueError) as e:
        print(f"memory: the chat page didn't answer ({e}); keeping what I had, asking again in a minute", flush=True)
        m["t"] = now - 540
        return m
    m.update(facts=[str(f)[:300] for f in got.get("user") or []][:40], count=int(got.get("count") or 0),
             about_you=int(got.get("about_you") or 0), changed=int(got.get("updated") or 0))
    return m


def about_user():
    return memory_state()["facts"]


OWNER = {}      # "id": the chat page's first admin, whose reminders the hub may show


def owner():
    """The chat page's owner (its first admin), or "" while the chat page can't say (it is starting)."""
    if not OWNER.get("id"):
        req = urllib.request.Request(f"{OPENWEBUI}/api/binarystar/assistant/owner", headers={"Authorization": f"Bearer {KEY}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                got = str(json.load(r).get("user") or "")
        except (OSError, ValueError):
            return ""
        if ACCOUNT_ID.fullmatch(got):
            OWNER["id"] = got
    return OWNER.get("id", "")


def adopt_single_account():
    """Before accounts, everything was in /data itself, and it was the owner's: move it to their folder."""
    old = [DATA / n for n in ("watcher.json", "reminders.json", "push-devices.json") if (DATA / n).is_file()]
    if not old or not owner():      # nothing to move, or the chat page is starting: the next pass tries again
        return
    dest = USERS / OWNER["id"]
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    for f in old:     # one the owner's folder has already wins; the old one is kept aside, not lost
        os.replace(f, dest / f.name if not (dest / f.name).exists() else DATA / (f.name + ".before-accounts"))
    print(f"accounts: moved the single-account watcher, reminders and devices to the owner's folder", flush=True)


CHAT_ACCOUNTS = {"t": 0, "list": []}    # the chat page's accounts (names, briefs), asked for every 5 minutes


def chat_page_accounts():
    if time.time() - CHAT_ACCOUNTS["t"] > 300:
        try:
            CHAT_ACCOUNTS["list"] = from_chat_page_plain("accounts").get("people") or []
            CHAT_ACCOUNTS["t"] = time.time()
        except Exception as e:
            print(f"accounts: the chat page's list failed: {e!r}", flush=True)
            CHAT_ACCOUNTS["t"] = time.time() - 240      # try again in a minute
    return CHAT_ACCOUNTS["list"]


PUBLIC = pathlib.Path(os.environ.get("ASSISTANT_PUBLIC", "/public"))
