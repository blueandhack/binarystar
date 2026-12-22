"""Notifications on the person's phone: web push to the chat page's app (RFC 8030, 8291, 8292).

The chat page's home-screen app (and a browser) takes notifications of its own, which open the app when
tapped; an iPhone opens another app's notification links in Safari. Settings > Preferences on the chat page
(brand/push.js) subscribes a device through Open WebUI (open-webui/webpush.py, for its own account), which
passes it here on /push. Each push goes to the device's push service (Apple's, Google's, Mozilla's or
Microsoft's; no other host), encrypted for that device (RFC 8291): the service can't read it. This server's
VAPID key, which signs each push, stays in /data (the assistant volume); each account's devices in its own
folder there. send_push caps them per hour, and links only to the chat page.
"""
import base64, hashlib, hmac, json, os, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request

from .core import CHAT_URL, DATA, account, hm, home, write_private


PUSH_PER_HOUR = int(os.environ.get("PUSH_PER_HOUR", "12"))     # a model stuck in a loop can't flood the phone


VAPID_FILE = DATA / "vapid.pem"            # the key that signs web pushes; made on first use (one for all)


DEVICES_MAX = 10


# Push services a browser may name as its endpoint; a push goes nowhere else.
PUSH_HOSTS = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com", ".notify.windows.com")


# The contact a push service may use about this sender (VAPID's "sub"): the project, not a person
PUSH_CONTACT = os.environ.get("WEBPUSH_CONTACT", "https://github.com/blueandhack/binarystar")


DEVICES_LOCK = threading.Lock()


PUSHES = {}                      # account -> when each recent push was sent


def devices_file():
    return home() / "push-devices.json"


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s):
    s = str(s or "")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def vapid_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    try:
        return serialization.load_pem_private_key(VAPID_FILE.read_bytes(), None)
    except FileNotFoundError:
        pass
    key = ec.generate_private_key(ec.SECP256R1())
    write_private(VAPID_FILE, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
    return key


def raw_public(key):
    from cryptography.hazmat.primitives import serialization
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def vapid_auth(endpoint, key):
    """The Authorization header that tells the push service this server sent it (RFC 8292)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urllib.parse.urlsplit(endpoint)
    part = lambda o: b64u(json.dumps(o, separators=(",", ":")).encode())
    signed = part({"typ": "JWT", "alg": "ES256"}) + "." + part(
        {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": PUSH_CONTACT})
    r, s = decode_dss_signature(key.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={signed}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={b64u(raw_public(key))}"


def encrypt(plain, ua_public, auth_secret, salt=None, as_key=None):
    """The push's body, readable only by the device (RFC 8291, aes128gcm, one record)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    hm = lambda k, m: hmac.new(k, m, hashlib.sha256).digest()
    as_key = as_key or ec.generate_private_key(ec.SECP256R1())
    as_public = as_key.public_key().public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = hm(hm(auth_secret, shared), b"WebPush: info\0" + ua_public + as_public + b"\1")
    salt = salt or secrets.token_bytes(16)
    prk = hm(salt, ikm)
    cek = hm(prk, b"Content-Encoding: aes128gcm\0\1")[:16]
    nonce = hm(prk, b"Content-Encoding: nonce\0\1")[:12]
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_public)]) + as_public + \
        AESGCM(cek).encrypt(nonce, plain + b"\2", None)


def endpoint_ok(url):
    u = urllib.parse.urlsplit(str(url or ""))
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host.endswith(h) if h.startswith(".") else host == h for h in PUSH_HOSTS)


def device_id(endpoint):
    return hashlib.sha256(endpoint.encode()).hexdigest()[:16]


def devices():
    try:
        return json.loads(devices_file().read_text())
    except (FileNotFoundError, ValueError):
        return []


def save_devices(items):
    write_private(devices_file(), json.dumps(items, indent=1).encode())


def web_push(device, data, urgency="normal"):
    """One push to one device: ok, gone (it unsubscribed, or the service forgot it) or what went wrong."""
    key = vapid_key()
    body = encrypt(json.dumps(data).encode(), unb64u(device["p256dh"]), unb64u(device["auth"]))
    req = urllib.request.Request(device["endpoint"], body, method="POST", headers={
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "86400",
        "Urgency": urgency, "Authorization": vapid_auth(device["endpoint"], key)})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return "ok"
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return "gone"
        return f"refused ({e.code} {e.read()[:120].decode(errors='replace')})"
    except OSError as e:
        return f"unreachable ({e})"


def web_push_all(data, urgency="normal", only=None):
    """A push to every device that turned notifications on (or the one named): how many got it, and why
    any didn't. A device its push service no longer knows is dropped."""
    with DEVICES_LOCK:
        items = devices()
    sent, problems, gone = 0, [], set()
    for d in items:
        if only and d["id"] != only:
            continue
        result = web_push(d, data, urgency)
        if result == "ok":
            sent += 1
        elif result == "gone":
            gone.add(d["id"])
        else:
            problems.append(f"{d.get('device') or 'a device'}: {result}")
    if gone:
        with DEVICES_LOCK:
            save_devices([d for d in devices() if d["id"] not in gone])
    return sent, problems


def device_add(sub, device=""):
    endpoint = str((sub or {}).get("endpoint") or "")
    keys = (sub or {}).get("keys") or {}
    if not endpoint_ok(endpoint):
        raise ValueError("that isn't a push service this server sends to")
    try:
        p256dh, auth = unb64u(keys.get("p256dh")), unb64u(keys.get("auth"))
    except ValueError:
        raise ValueError("the subscription's keys don't decode") from None
    if len(p256dh) != 65 or p256dh[0] != 4 or len(auth) != 16:
        raise ValueError("the subscription's keys have the wrong size")
    entry = {"id": device_id(endpoint), "endpoint": endpoint, "p256dh": b64u(p256dh), "auth": b64u(auth),
             "device": re.sub(r"[^\w .,()+-]", "", str(device or ""))[:40], "added": int(time.time())}
    with DEVICES_LOCK:
        items = [d for d in devices() if d["id"] != entry["id"]] + [entry]
        save_devices(items[-DEVICES_MAX:])
    return entry["id"]


def device_remove(endpoint):
    gone = device_id(str(endpoint or ""))
    with DEVICES_LOCK:
        items = devices()
        save_devices([d for d in items if d["id"] != gone])
    return any(d["id"] == gone for d in items)


def push_state():
    with DEVICES_LOCK:
        items = devices()
    return {"key": b64u(raw_public(vapid_key())),
            "devices": [{"id": d["id"], "device": d.get("device", ""), "added": d.get("added", 0)} for d in items]}


def push_on():
    return bool(devices())


def send_push(message, title="", priority="default", link="", only=None):
    message = str(message or "").strip()
    if not message:
        raise ValueError("give the message")
    now = time.time()
    sent = PUSHES.setdefault(account(), [])
    sent[:] = [t for t in sent if now - t < 3600]
    if len(sent) >= PUSH_PER_HOUR:
        raise ValueError(f"{PUSH_PER_HOUR} notifications in the last hour already: wait, or say it in the chat")
    urgency = {"low": "low", "high": "high"}.get(str(priority or "default").lower(), "normal")
    title = str(title or "Binary Star")[:200]
    link = str(link or "").strip()
    click = link if link.startswith(CHAT_URL) else CHAT_URL   # only the chat page, whatever a model asks
    # A web push carries at most about 4 KB; the app opens the link's path on its own address.
    u = urllib.parse.urlsplit(click)
    n, problems = web_push_all({"title": title, "body": message[:2000],
                                "url": (u.path or "/") + ("?" + u.query if u.query else "")}, urgency, only)
    if not n:
        raise ValueError("; ".join(problems) or "no device has notifications on (the chat page's Settings > Preferences)")
    sent.append(now)
    return f"Sent to the user's phone (the chat app on {n} device{'s' if n > 1 else ''})." + \
        (" Not delivered: " + "; ".join(problems) if problems else "")


PUSH_TOOLS = [
    {"name": "send_push",
     "description": "Send a short notification to the user's own phone. Use it when they ask, and to say a "
                    "brief or a long task is ready. Keep it to a few lines; the detail stays in the chat.",
     "inputSchema": {"type": "object", "required": ["message"], "properties": {
         "message": {"type": "string"},
         "title": {"type": "string"},
         "priority": {"type": "string", "enum": ["low", "default", "high"],
                      "description": "high only for something the user must see soon"},
         "link": {"type": "string", "description": "A chat page address to open when tapped"}}}}]
