"""Google: the account's access token (host/gmail.py renews it), what the person allowed at Connect,
and the Gmail, Calendar and Drive API clients.
"""
import json, time, urllib.error, urllib.parse, urllib.request

from .core import ATTACH_MAX, GMAIL_DIR, account


GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"


DRAFTS_SCOPE = "https://www.googleapis.com/auth/gmail.compose"


def gmail_token():
    return GMAIL_DIR / account() / "token.json"


def mail_on():
    return gmail_token().is_file()


def drafts_on():
    """Whether the user allowed drafts (gmail.compose) when they connected Gmail."""
    try:
        return DRAFTS_SCOPE in str(json.loads(gmail_token().read_text()).get("scope", "")).split()
    except (OSError, ValueError):
        return False


def access_token():
    try:
        t = json.loads(gmail_token().read_text())
    except FileNotFoundError:
        raise ValueError("Gmail isn't connected: Connect in the chat page's Settings (Gmail)") from None
    if t.get("expires_at", 0) < time.time() + 30:
        raise ValueError("the Gmail access token has run out: on pollux, journalctl -u bstar-gmail says why "
                         "(sudo ./host/gmail.py status)")
    return t["access_token"]


def gmail(path, **params):
    url = GMAIL + path + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token()}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            detail = json.load(e)["error"]["message"]
        except Exception:
            detail = e.reason
        raise ValueError(f"Gmail refused it ({e.code}: {detail})") from None


CALENDAR = "https://www.googleapis.com/calendar/v3"


CAL_READ_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"


CAL_WRITE_SCOPE = "https://www.googleapis.com/auth/calendar.events"


CALS = {}       # account -> (when, its calendars): asked again every 5 minutes


def token_scopes():
    try:
        return set(str(json.loads(gmail_token().read_text()).get("scope", "")).split())
    except (OSError, ValueError):
        return set()


def calendar_on():
    return bool(token_scopes() & {CAL_READ_SCOPE, CAL_WRITE_SCOPE})


def calendar_write_on():
    return CAL_WRITE_SCOPE in token_scopes()


def gcal(path, method="GET", body=None, **params):
    url = CALENDAR + path + ("?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
                             if params else "")
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {access_token()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        try:
            detail = json.load(e)["error"]["message"]
        except Exception:
            detail = e.reason
        raise ValueError(f"Google Calendar refused it ({e.code}: {detail})") from None


def calendars():
    """The calendars the person shows in Google Calendar: id, name, primary, whether events can be added."""
    got = CALS.get(account())
    if got and time.time() - got[0] < 300:
        return got[1]
    out = []
    if CAL_READ_SCOPE in token_scopes():
        for c in gcal("/users/me/calendarList", maxResults=100).get("items", []):
            if c.get("deleted") or c.get("hidden") or not (c.get("selected") or c.get("primary")):
                continue
            out.append({"id": c["id"], "name": c.get("summaryOverride") or c.get("summary") or c["id"],
                        "primary": bool(c.get("primary")), "writable": c.get("accessRole") in ("owner", "writer")})
    if not out:     # changing events only: its own calendar is all it may see
        out = [{"id": "primary", "name": "your calendar", "primary": True, "writable": True}]
    CALS[account()] = (time.time(), out)
    return out


DRIVE = "https://www.googleapis.com/drive/v3"


DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"


def drive_on():
    return DRIVE_SCOPE in token_scopes()


def gdrive(path, raw=False, **params):
    url = DRIVE + path + ("?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
                          if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token()}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read(ATTACH_MAX + 1) if raw else json.load(r)
    except urllib.error.HTTPError as e:
        try:
            detail = json.load(e)["error"]["message"]
        except Exception:
            detail = e.reason
        raise ValueError(f"Google Drive refused it ({e.code}: {detail})") from None
