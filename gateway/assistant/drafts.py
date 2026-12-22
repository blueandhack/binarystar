"""Gmail drafts.

The one write to Gmail: save_draft. Nothing here sends; the user does, from Gmail's Drafts.
"""
import base64, json, re, urllib.error, urllib.request

from .google import GMAIL, access_token, gmail
from .mail import body_text, headers, my_address


DRAFT_MAX = 20000


def save_draft(msg, thread=None):
    body = {"message": {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode(), **({"threadId": thread} if thread else {})}}
    req = urllib.request.Request(GMAIL + "/drafts", json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {access_token()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            detail = json.load(e)["error"]["message"]
        except Exception:
            detail = e.reason
        raise ValueError(f"Gmail refused the draft ({e.code}: {detail})") from None


def addresses(value, name):
    """'Sam <sam@example.com>, b@example.com' as a clean list; refuses anything that isn't an address.
    "me" is the user's own address, which the model doesn't know."""
    import email.utils
    out = []
    for nm, addr in email.utils.getaddresses([str(value or "")]):
        if addr.strip().lower() in ("me", "myself"):
            addr = my_address()
        if not re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+", addr):
            raise ValueError(f"{name}: {addr or value!r} is not an email address")
        out.append(email.utils.formataddr((nm, addr)) if nm else addr)
    if len(out) > 20:
        raise ValueError(f"{name}: at most 20 addresses")
    return out


def draft_message(to, cc, subject, text):
    from email.message import EmailMessage
    msg = EmailMessage()
    try:
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
        msg["Subject"] = subject
    except ValueError:
        raise ValueError("an address or the subject has a line break in it") from None
    msg.set_content(text)
    return msg


def draft_done(d, what):
    mid = (d.get("message") or {}).get("id", "")
    return (f"Saved {what} as a draft in Gmail; it is not sent. The user checks it in Gmail's Drafts and presses "
            f"Send: https://mail.google.com/mail/#drafts?compose={mid}")


def draft_reply(message_id, body, reply_all=False):
    msg_id = str(message_id or "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{6,32}", msg_id):
        raise ValueError("message_id is the id mail_unread, mail_search or mail_read gave")
    text = str(body or "").strip()
    if not text:
        raise ValueError("give the reply's text")
    m = gmail(f"/messages/{msg_id}", format="full")
    payload = m.get("payload") or {}
    h = headers(payload)
    me = my_address()
    mine = bool(me) and me in h.get("from", "").lower()
    to = addresses(h.get("to") if mine else h.get("reply-to") or h.get("from"), "to")
    cc = []
    if reply_all:
        taken = {re.sub(r".*<|>.*", "", a).lower() for a in to} | {me}
        for a in addresses(", ".join(x for x in (h.get("to"), h.get("cc")) if x), "cc"):
            bare = re.sub(r".*<|>.*", "", a).lower()
            if bare not in taken:
                cc.append(a)
                taken.add(bare)
    subject = h.get("subject") or ""
    if not re.match(r"(?i)re:", subject):
        subject = "Re: " + subject
    original, _ = body_text(msg_id, payload)
    quoted = "\n".join("> " + line for line in original[:4000].splitlines())
    msg = draft_message(to, cc, subject, f"{text[:DRAFT_MAX]}\n\nOn {h.get('date', 'an earlier date')}, "
                                         f"{h.get('from', 'they')} wrote:\n{quoted}\n")
    if h.get("message-id"):
        msg["In-Reply-To"] = h["message-id"]
        msg["References"] = (h.get("references", "") + " " + h["message-id"]).strip()
    d = save_draft(msg, m.get("threadId"))
    return draft_done(d, f"a reply to \"{h.get('subject', '')}\" to {', '.join(to)}" + (f", cc {', '.join(cc)}" if cc else ""))


def draft_mail(to, subject, body, cc=None):
    to_ = addresses(to, "to")
    if not to_:
        raise ValueError("give to: one or more email addresses")
    text = str(body or "").strip()
    if not text:
        raise ValueError("give the mail's text")
    msg = draft_message(to_, addresses(cc, "cc") if cc else [], str(subject or "").strip()[:300], text[:DRAFT_MAX])
    return draft_done(save_draft(msg), f"a mail to {', '.join(to_)}")


DRAFT_TOOLS = [
    {"name": "draft_reply",
     "description": "Save a reply to one message as a draft in the user's Gmail, in its thread, to its sender (or to "
                    "everyone with reply_all; a reply to the user's own mail goes to whom they wrote). It is never "
                    "sent: the user checks it in Gmail and presses Send. Write the body in the user's voice, plain "
                    "text, without a subject or quote: those are added. Only when the user asks for a draft or a reply.",
     "inputSchema": {"type": "object", "required": ["message_id", "body"], "properties": {
         "message_id": {"type": "string", "description": "From mail_unread, mail_search or mail_read"},
         "body": {"type": "string"},
         "reply_all": {"type": "boolean", "description": "Only when the user asks to reply to everyone"}}}},
    {"name": "draft_mail",
     "description": "Save a new mail as a draft in the user's Gmail. It is never sent: the user checks it in Gmail "
                    "and presses Send. Only when the user asks.",
     "inputSchema": {"type": "object", "required": ["to", "subject", "body"], "properties": {
         "to": {"type": "string", "description": "Email addresses, comma-separated; me is the user's own"},
         "subject": {"type": "string"}, "body": {"type": "string"},
         "cc": {"type": "string"}}}},
]
