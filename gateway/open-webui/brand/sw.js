/* Binary Star on the chat page: the service worker. Opened from the home screen the page has no
   browser around it, so when pollux doesn't answer (the phone is off Tailscale, or Open WebUI is
   restarting after a deploy) a standalone app showed a blank white screen with no way to reload.
   This answers a page load that fails, or that Tailscale's proxy answers with 502, 503 or 504, with
   offline.html, which says why and tries again by itself. It touches nothing but page loads, and
   caches nothing but that page: Open WebUI's scripts, the API and the files always come from the
   network, so a deploy can never leave a phone on an old version.

   The image build (gateway/compose.yaml) serves this file at /sw.js, so its scope is the whole
   site, and writes offline.html's hash into OFFLINE: a new offline page is a new worker, which
   fetches it again. touch.js registers it.

   It also shows the assistant's notifications (web push: gateway/assistant/push.py sends them, push.js turns
   them on under Settings > Preferences). Tapping one opens this app, on the page the push names, never
   another site's. A push from the watcher names a new chat with a question (?models=assistant&q=...):
   this worker remembers the tap for a minute, and push.js sends the question only when the page asks
   and gets the same address back, so a link from anywhere else only fills the box. */
const TAP = '/__bstar-tap';      // the last tap, in the cache: a stopped worker would forget a variable
const LANG = '/__bstar-lang';    // the page's language (lang.js), put in the cache by push.js at each load
const OFFLINE = '/static/offline.html?v=__OFFLINE_V__';
const CACHE = 'bstar-offline';

self.addEventListener('install', e => {
  e.waitUntil((async () => {
    const c = await caches.open(CACHE);
    await c.add(new Request(OFFLINE, { cache: 'reload' }));
    for (const r of await c.keys()) if (!r.url.endsWith(OFFLINE) && !r.url.endsWith(LANG)) await c.delete(r);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', e => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k !== CACHE) await caches.delete(k);
    if (self.registration.navigationPreload) await self.registration.navigationPreload.enable();
    await self.clients.claim();
  })());
});

async function offline(why) {
  const r = await caches.match(OFFLINE);
  if (!r) return null;
  const html = (await r.text()).replace(/<html([^>]*) data-why=""/, `<html$1 data-why="${why}"`);
  return new Response(html, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}

self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate' || e.request.method !== 'GET') return;
  e.respondWith((async () => {
    let r;
    try {
      r = (await e.preloadResponse) || await fetch(e.request);
    } catch (err) {
      return (await offline('network')) || Response.error();
    }
    if (r.status === 502 || r.status === 503 || r.status === 504) return (await offline(String(r.status))) || r;
    return r;
  })());
});


// The assistant's notifications: {title, body, url}, encrypted for this device by gateway/assistant/push.py.
// The assistant's own fixed words (the test from Settings > Preferences) come in English: with the page
// in Chinese they show in Chinese. A model's words are shown as written. Change both with gateway/assistant/.
const SAID = {
  'Notifications from the assistant arrive here. Tap one to open the chat.':
    ['助理的通知会发到这里。点一下就会打开聊天页。', '助理的通知會傳到這裡。點一下就會開啟聊天頁。'],
};
self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { body: e.data ? e.data.text() : '' }; }
  e.waitUntil((async () => {
    let body = d.body || '';
    if (SAID[body]) {
      const r = await caches.open(CACHE).then(c => c.match(LANG)).catch(() => null);
      const lang = r ? await r.text() : 'en';
      if (lang === 'hans' || lang === 'hant') body = SAID[body][lang === 'hant' ? 1 : 0];
    }
    await self.registration.showNotification(d.title || 'Binary Star', {
      body, icon: '/static/icon-192.png', badge: '/static/icon-192.png',
      data: { url: d.url || '/' },
    });
  })());
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  let url = new URL('/', self.location.origin);
  try {
    const u = new URL(e.notification.data && e.notification.data.url || '/', self.location.origin);
    if (u.origin === self.location.origin) url = u;   // this app's own pages only
  } catch (err) {}
  e.waitUntil((async () => {
    const c = await caches.open(CACHE);
    await c.put(TAP, new Response(JSON.stringify({ url: url.href, at: Date.now() }), { headers: { 'Content-Type': 'application/json' } }));
    const open = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const here = open.find(c => new URL(c.url).origin === url.origin);
    if (here) {
      await here.focus();
      if ((url.pathname !== '/' || url.search) && here.url !== url.href) await here.navigate(url.href).catch(() => {});
      return;
    }
    await self.clients.openWindow(url.href);
  })());
});

// push.js asks for a tap on a notification in the last minute: {take: false} only looks (to go to its
// address when iOS opened the app on its start page instead), {take: true} uses it up.
self.addEventListener('message', e => {
  if (!e.data || e.data.type !== 'bstar-tap' || !e.ports[0]) return;
  e.waitUntil((async () => {
    const c = await caches.open(CACHE);
    const r = await c.match(TAP);
    const tap = r ? await r.json().catch(() => null) : null;
    const fresh = tap && Date.now() - tap.at < 60000;
    if (r && (e.data.take || !fresh)) await c.delete(TAP);
    e.ports[0].postMessage(fresh ? tap.url : null);
  })());
});
