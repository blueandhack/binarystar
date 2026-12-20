/* Binary Star on the chat page: the assistant's notifications on this device, and this account's Gmail,
   under Settings > Preferences. Every account has its own assistant: its own Gmail, notifications and
   brief, which no other account sees.

   On an iPhone, a link in another app's notification opens Safari, never the app on the Home
   Screen. A notification the chat page's own app takes opens the app. So this switch subscribes the
   device to web push: the browser asks its push service (Apple's, Google's, Mozilla's) for an
   address, Open WebUI passes it to the assistant (gateway/open-webui/webpush.py, then
   gateway/assistant.py), and the assistant's pushes go there encrypted for this device; sw.js shows
   them and opens the app on a tap. An iPhone or iPad offers it only in the app added to the Home
   Screen, and asks for permission only after a tap, here.

   Gmail: Connect sends this account to Google's sign-in (gateway/open-webui/webpush.py), which comes back
   to the chat page's /gmail-callback; Disconnect revokes it at Google. Add drafts is Connect again, when
   an older Connect (or an unticked box at Google) left it read-only.

   Loaded from index.html after the other brand scripts (the image build in gateway/compose.yaml). */
(() => {
  const IOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const STANDALONE = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
  const CAN = isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

  const style = document.createElement('style');
  style.textContent = `
#bstar-push{display:grid;gap:6px;margin:14px 0 12px}
#bstar-push .bp-row{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:28px}
#bstar-push .bp-label{font-size:12px}
#bstar-push p{margin:-2px 0 0;font-size:11px;color:var(--bstar-mute)}
#bstar-push p.bp-said{color:inherit}
#bstar-push p.bp-said.bp-bad{color:var(--bstar-red)}
#bstar-push .bp-switch{position:relative;flex:none;width:28px;height:16px;padding:0;border:1px solid var(--app-fg);background:transparent;cursor:pointer}
#bstar-push .bp-switch>span{position:absolute;top:2px;left:2px;width:10px;height:10px;background:var(--app-fg)}
#bstar-push .bp-switch[aria-checked=true]{background:var(--app-fg)}
#bstar-push .bp-switch[aria-checked=true]>span{left:14px;background:var(--app-bg)}
#bstar-push button:disabled{opacity:.4;cursor:default}
#bstar-push .bp-test{justify-self:start;padding:4px 10px;border:1px solid var(--app-fg);background:transparent;color:inherit;cursor:pointer;
 font:600 10.5px/1.4 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-push .bp-test:hover:not(:disabled){background:var(--app-fg);color:var(--app-bg)}
#bstar-push .bp-gm{display:grid;gap:6px;margin-top:10px}
#bstar-push p.bp-gm-why.bp-bad{color:var(--bstar-red)}
@media (pointer:coarse){#bstar-push .bp-test{min-height:44px}}`;
  document.head.append(style);

  let state = null;     // the server's answer: {admin, key, devices} or {error}
  let sub = null;       // this device's subscription, when it has one for the assistant's current key
  let old = null;       // one for an earlier key (the assistant volume was made anew): cleared first
  let reg = null, appKey = null;   // ready before a tap, so the tap goes straight to subscribe()
  let on = false, busy = false, said = '', bad = false, loading = false, switchLook = null;
  let seen = null;      // the Preferences tab this has looked at: asked once each time it opens
  let gm = null;        // this account's Gmail: {client, connected, account, drafts, error, busy} or {failed}
  let gmBusy = false, gmSure = 0;   // gmSure: when Disconnect was tapped once (a second tap within 6 s does it)

  async function api(path, body) {
    const r = await fetch('/api/binarystar/push' + path, body
      ? { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : { credentials: 'same-origin', cache: 'no-store' });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status);
    return j;
  }
  const bytes = k => Uint8Array.from(atob(k.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - k.length % 4) % 4)), c => c.charCodeAt(0));
  const same = (a, b) => !!a && !!b && a.byteLength === b.byteLength && new Uint8Array(a).every((v, i) => v === b[i]);
  async function id(endpoint) {
    const h = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(endpoint)));
    return [...h].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 16);
  }
  function label() {
    const ua = navigator.userAgent;
    const kind = /iPad/.test(ua) || (IOS && !/iPhone/.test(ua)) ? 'iPad' : /iPhone/.test(ua) ? 'iPhone' : /Android/.test(ua) ? 'Android'
      : /Mac/.test(ua) ? 'Mac' : /Windows/.test(ua) ? 'Windows' : 'Linux';
    return kind + (STANDALONE ? ' app' : ' browser');
  }
  async function loadGmail() {
    try {
      const r = await fetch('/api/binarystar/gmail', { credentials: 'same-origin', cache: 'no-store' });
      gm = r.ok ? await r.json() : { failed: 'HTTP ' + r.status };
    } catch (e) { gm = { failed: e.message }; }
  }
  // The card's first button connects (Connect, Add drafts, Add calendar: each is Google's sign-in again);
  // the second, while connected, disconnects (tap twice).
  async function gmail(want) {
    if (gmBusy || !gm || gm.failed) return;
    if (want === 'disconnect' && Date.now() - gmSure > 6000) { gmSure = Date.now(); draw(); setTimeout(draw, 6100); return; }
    gmBusy = true; gmSure = 0; draw();
    try {
      const r = await fetch('/api/binarystar/gmail/' + want, { method: 'POST', credentials: 'same-origin', cache: 'no-store' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status);
      if (want === 'connect') { location.assign(j.url); return; }
      for (let i = 0; i < 20; i++) { await new Promise(ok => setTimeout(ok, 1000)); await loadGmail(); if (!gm.busy) break; }
    } catch (e) { gm = { ...gm, error: 'Could not: ' + e.message }; }
    gmBusy = false; draw();
  }
  function gmailText() {
    if (!gm) return ['', '', false];
    if (gm.failed) return ['Can\'t reach the chat page\'s Gmail settings: ' + gm.failed, '', true];
    if (!gm.client) return ['Not set up on pollux yet: an admin runs make gmail-client once.', '', false];
    if (gmBusy || gm.busy) return ['Working…', '…', false];
    const who = gm.account || 'your Gmail';
    if (gm.connected && gm.error) return ['Google refused the access to ' + who + ' (' + gm.error + '). Connect again.', 'Connect', true];
    const has = ['read', gm.drafts ? 'drafts' : '', gm.calendar === 'write' ? 'calendar' : gm.calendar ? 'calendar (view only)' : ''].filter(Boolean).join(', ');
    if (gm.connected && !gm.calendar) return ['Connected: ' + who + ', ' + has + '. Add calendar lets your Assistant see your Google Calendar and, with your Allow, add or move your events.', 'Add calendar', false];
    if (gm.connected && !gm.drafts) return ['Connected: ' + who + ', ' + has + '. Add drafts lets your Assistant save replies in your Drafts for you to send.', 'Add drafts', false];
    if (gm.connected) return ['Connected: ' + who + ': ' + has + '. Only your Assistant uses it; it never sends mail or invites anyone.', '', false];
    if (gm.error) return [gm.error, 'Connect', true];
    return ['Not connected. Connect lets your Assistant read your mail, save drafts that you send yourself, and see your Google Calendar. No other account\'s Assistant can see it.', 'Connect', false];
  }

  async function load() {
    const g = loadGmail();
    try { state = await api(''); } catch (e) { state = { error: e.message }; }
    sub = null; old = null; on = false;
    if (CAN && state.key) {
      appKey = bytes(state.key);
      try {
        // touch.js registers the worker once the page has loaded; this waits for it, a few seconds at most
        if (!await navigator.serviceWorker.getRegistration('/')) await navigator.serviceWorker.register('/sw.js', { scope: '/' });
        reg = await Promise.race([navigator.serviceWorker.ready, new Promise(ok => setTimeout(() => ok(null), 5000))]);
      } catch (e) { reg = null; }
      const s = reg && await reg.pushManager.getSubscription();
      if (s && same(s.options && s.options.applicationServerKey, appKey)) {
        sub = s;
        const mine = await id(s.endpoint);
        on = (state.devices || []).some(d => d.id === mine);
      } else if (s) old = s;
    }
    await g;
  }

  async function turnOn() {
    if (!reg) throw new Error('this app\'s service worker isn\'t running: close the app and open it again');
    if (old) {
      const o = old;
      old = null;
      await o.unsubscribe().catch(() => {});
      throw new Error('an old subscription was cleared: tap the switch again');
    }
    // Straight from the tap, with nothing awaited before it: Safari asks for permission inside
    // subscribe(), and only while the tap still counts (asking first and then subscribing failed there).
    const asked = reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: appKey });
    report(`tap: permission ${Notification.permission}, worker ${reg.active ? reg.active.state : 'none'}`);
    let s;
    try {
      s = await Promise.race([asked, new Promise((ok, no) => setTimeout(() => no(new Error('no answer from the push service in 20 s')), 20000))]);
    } catch (e) {
      throw new Error(e && e.name === 'NotAllowedError' ? 'notifications weren\'t allowed' : (e && ((e.name && e.name !== 'Error' ? e.name + ': ' : '') + (e.message || ''))) || 'no subscription');
    }
    state = { ...state, ...await api('/add', { subscription: s.toJSON(), device: label() }) };
    sub = s; on = true;
    say('On. Send a test to see one arrive.');
  }
  async function turnOff() {
    if (sub) {
      state = { ...state, ...await api('/remove', { subscription: { endpoint: sub.endpoint } }) };
      await sub.unsubscribe().catch(() => {});
    }
    sub = null; on = false;
    say('Off. Nothing more comes to this device.');
  }
  async function test() {
    const r = await api('/test', { subscription: { endpoint: sub.endpoint } });
    say((r.result || 'Sent.') + ' It may take a few seconds.');
  }
  function say(text, isBad) { said = text; bad = !!isBad; }
  // What went wrong on this device, for the chat page's log (docker logs open-webui): no keys, no address
  function report(what) {
    api('/report', { subscription: {}, device: label(), note: String(what).slice(0, 300) }).catch(() => {});
  }

  async function run(fn) {
    if (busy) return;
    busy = true; draw();
    try { await fn(); } catch (e) { say('Could not: ' + e.message, true); report('failed: ' + e.message); }
    busy = false; draw();
  }

  function why() {
    if (state.error) return 'Can\'t reach the assistant: ' + state.error;
    if (!CAN && IOS && !STANDALONE) return 'On iPhone and iPad, notifications come to the chat page on the Home Screen: Share > Add to Home Screen, open Binary Star from there, and turn this on in its Settings.';
    if (!CAN) return 'This browser can\'t take notifications.';
    if (Notification.permission === 'denied') return 'Notifications are blocked for this app. Allow them in the phone\'s Settings > Notifications > Binary Star (or this site\'s settings in the browser), then turn this on.';
    const n = (state.devices || []).length;
    const others = on ? n - 1 : n;
    const more = others > 0 ? ` ${others} other device${others > 1 ? 's' : ''} ${others > 1 ? 'have' : 'has'} them on.` : '';
    return (on
      ? 'On for this device: the 07:00 brief and anything the assistant sends arrive here, and tapping one opens this app.'
      : 'Off for this device. Turn on to get the 07:00 brief and the assistant\'s notifications here; tapping one opens this app.') + more;
  }

  function build() {
    const box = document.createElement('div');
    box.id = 'bstar-push';
    box.innerHTML = '<div class="bp-row"><span class="bp-label" id="bp-l">Assistant\'s notifications</span>' +
      '<button type="button" role="switch" id="bp-sw" aria-labelledby="bp-l"><span></span></button></div>' +
      '<p class="bp-why"></p><p class="bp-said" role="status"></p>' +
      '<button type="button" class="bp-test">Send a test</button>' +
      '<div class="bp-gm"><div class="bp-row"><span class="bp-label">Gmail and Calendar for your Assistant</span></div>' +
      '<p class="bp-gm-why"></p><div class="bp-row" style="justify-content:flex-start"><button type="button" class="bp-test bp-gm-btn"></button>' +
      '<button type="button" class="bp-test bp-gm-off"></button></div></div>';
    box.querySelector('#bp-sw').addEventListener('click', () => run(on ? turnOff : turnOn));
    box.querySelector('.bp-gm-btn').addEventListener('click', () => gmail('connect'));
    box.querySelector('.bp-gm-off').addEventListener('click', () => gmail('disconnect'));
    box.querySelector('.bp-test').addEventListener('click', () => run(test));
    return box;
  }

  function draw() {
    const box = document.getElementById('bstar-push');
    if (!box || !state) return;
    const sw = box.querySelector('#bp-sw');
    const usable = !state.error && CAN && Notification.permission !== 'denied' && !!state.key;
    sw.disabled = busy || !usable;
    sw.setAttribute('aria-checked', String(on));
    sw.dataset.state = on ? 'checked' : 'unchecked';
    // Open WebUI's own switch where the page has one to copy, else one in the same spirit
    sw.className = switchLook ? switchLook[on ? 'on' : 'off'][0] : 'bp-switch';
    sw.firstElementChild.className = switchLook ? switchLook[on ? 'on' : 'off'][1] : '';
    sw.firstElementChild.dataset.state = sw.dataset.state;
    box.querySelector('.bp-why').textContent = why();
    const s = box.querySelector('.bp-said');
    s.textContent = busy ? 'Working…' : said;
    s.hidden = !busy && !said;
    s.classList.toggle('bp-bad', bad && !busy);
    const t = box.querySelector('.bp-test');
    t.hidden = !on;
    t.disabled = busy;
    const [text, button, isBad] = gmailText();
    const gw = box.querySelector('.bp-gm-why');
    gw.textContent = text;
    gw.classList.toggle('bp-bad', isBad);
    const gb = box.querySelector('.bp-gm-btn');
    gb.textContent = button;
    gb.hidden = !button;
    gb.disabled = gmBusy || button === '…';
    const off = box.querySelector('.bp-gm-off');
    off.textContent = Date.now() - gmSure < 6000 ? 'Tap again to disconnect' : 'Disconnect';
    off.hidden = !(gm && gm.connected && !gm.busy && !gmBusy);
  }

  async function check() {
    const color = document.querySelector('#tab-general input[type=color]');
    if (!color) { said = ''; return; }
    if (!switchLook) {
      const a = document.querySelector('#tab-general button[role=switch][data-state=checked]:not(#bp-sw)');
      const b = document.querySelector('#tab-general button[role=switch][data-state=unchecked]:not(#bp-sw)');
      if (a && b) switchLook = { on: [a.className, a.querySelector('span')?.className || ''], off: [b.className, b.querySelector('span')?.className || ''] };
    }
    if (document.getElementById('bstar-push') || loading || seen === color) return;
    seen = color;
    loading = true;
    await load();
    loading = false;
    if (!state.admin && !state.error) return;
    if (state.error && /^HTTP 40[13]$/.test(state.error)) return;
    const look = document.getElementById('bstar-look');
    const row = color.closest('.group\\/setting-row');
    const after = look || (row && row.nextElementSibling && row.nextElementSibling.tagName === 'P' ? row.nextElementSibling : row);
    if (!after || document.getElementById('bstar-push')) return;
    after.after(build());
    draw();
    if (state.admin) report(`open: push ${CAN ? 'yes' : 'no'}, home screen ${STANDALONE ? 'yes' : 'no'}, permission ${CAN ? Notification.permission : '-'}, ` +
      `worker ${reg ? (reg.active ? reg.active.state : 'not active') : 'none'}, subscription ${sub ? (on ? 'known' : 'not on pollux') : old ? 'old key' : 'none'}`);
  }

  // A tap on one of the watcher's notifications opens a new chat with its question (?models=assistant&q=...).
  // Open WebUI only fills the box from q, so this sends it, but only when sw.js says a notification was
  // tapped for this very address in the last minute: a link from anywhere else just fills the box.
  function askWorker(take) {
    return new Promise(async ok => {
      try {
        const reg = await Promise.race([navigator.serviceWorker.ready, new Promise(r => setTimeout(() => r(null), 3000))]);
        const to = navigator.serviceWorker.controller || (reg && reg.active);
        if (!to) return ok(null);
        const ch = new MessageChannel();
        ch.port1.onmessage = e => ok(e.data);
        to.postMessage({ type: 'bstar-tap', take }, [ch.port2]);
        setTimeout(() => ok(null), 3000);
      } catch (e) { ok(null); }
    });
  }
  async function sendFromTap() {
    if (!CAN) return;
    const tap = await askWorker(false);
    if (!tap) return;
    const want = new URL(tap, location.origin);
    if (want.origin !== location.origin) return;
    const here = location.pathname + location.search;
    if (want.pathname + want.search !== here) {
      // iOS may open the app on its start page instead of the tapped address: go there
      if (here === '/' || here === '') location.replace(want.href);
      return;
    }
    if (await askWorker(true) !== tap) return;
    const q = (new URLSearchParams(location.search).get('q') || '').trim();
    for (let i = 0; i < 80 && q; i++) {         // up to 20 s for the chat box to hold the question
      const box = document.getElementById('chat-input');
      const btn = document.getElementById('send-message-button');
      const text = box ? (box.value !== undefined ? box.value : box.innerText) || '' : '';
      if (btn && !btn.disabled && text.trim() === q) { btn.click(); return; }
      await new Promise(r => setTimeout(r, 250));
    }
  }

  const start = () => {
    sendFromTap();
    let queued = false;
    new MutationObserver(() => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; check(); });
    }).observe(document.body, { childList: true, subtree: true });
    check();
  };
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
