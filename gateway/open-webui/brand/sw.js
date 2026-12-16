/* Binary Star on the chat page: the service worker. Opened from the home screen the page has no
   browser around it, so when pollux doesn't answer (the phone is off Tailscale, or Open WebUI is
   restarting after a deploy) a standalone app showed a blank white screen with no way to reload.
   This answers a page load that fails, or that Tailscale's proxy answers with 502, 503 or 504, with
   offline.html, which says why and tries again by itself. It touches nothing but page loads, and
   caches nothing but that page: Open WebUI's scripts, the API and the files always come from the
   network, so a deploy can never leave a phone on an old version.

   The image build (gateway/compose.yaml) serves this file at /sw.js, so its scope is the whole
   site, and writes offline.html's hash into OFFLINE: a new offline page is a new worker, which
   fetches it again. touch.js registers it. */
const OFFLINE = '/static/offline.html?v=__OFFLINE_V__';
const CACHE = 'bstar-offline';

self.addEventListener('install', e => {
  e.waitUntil((async () => {
    const c = await caches.open(CACHE);
    await c.add(new Request(OFFLINE, { cache: 'reload' }));
    for (const r of await c.keys()) if (!r.url.endsWith(OFFLINE)) await c.delete(r);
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
