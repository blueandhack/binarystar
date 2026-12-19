/* Binary Star on the chat page: a temporary chat keeps its pictures, videos and audio while it is
   open, and they go when it ends (gateway/open-webui/private_chats.py, docs "Temporary chats").

   The server keeps a temporary chat's files in RAM but can't see the chat itself, which lives only
   in this tab. So this tab tells it, at POST /api/binarystar/temporary-chats:

     alive   every two minutes while the chat is open, hidden tab included: the server keeps its
             files thirty minutes past each word (TEMPORARY_CHAT_IDLE)
     ended   when the chat is left: New Chat, another chat, a new temporary chat, the tab closed or
             reloaded. Its files are deleted at once.

   A lost "ended" (a crash, a phone that put the tab to sleep) only means the files go thirty minutes
   after the last "alive".

   The chat's id ("temporary:<socket>:<uuid>") is never in the address bar: it is read from the
   page's own requests, a message sent (/api/chat/completions) or a chat picked up again after the
   connection dropped (/api/v1/chats/<id>/runs/resume). The chat is open while the page shows its
   Save Chat button (#save-temporary-chat-button) or its messages away from a saved chat's address
   (/c/<id>, where Save Chat goes): Open WebUI hides Save Chat while a reply runs, and never shows it
   where temporary chats are enforced for this user. New Chat clears the messages, so it ends the
   chat too.

   While the chat is open the page carries html.bstar-temporary, which custom.css's hatched look
   keys on, so the look stays while a reply runs. */
(() => {
  const ROUTE = '/api/binarystar/temporary-chats';
  const BEAT = 2 * 60 * 1000;       // alive this often
  const LOOK = 2 * 1000;            // look for the chat this often
  const TEMPORARY = /^(temporary|local):/;
  const root = document.documentElement;
  let current = '', misses = 0, beatTimer = null, queued = false;

  // Open WebUI gives each message id="message-<id>" in #messages-container.
  function open() {
    if (document.getElementById('save-temporary-chat-button')) return true;
    if (location.pathname.startsWith('/c/')) return false;
    return !!document.querySelector('#messages-container [id^="message-"]');
  }

  function mark() {
    queued = false;
    root.classList.toggle('bstar-temporary', !!current && open());
  }

  const send = window.fetch;

  function tell(body, keepalive) {
    send.call(window, ROUTE, {        // signed in by the page's cookie
      method: 'POST', keepalive: !!keepalive, cache: 'no-store', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).catch(() => {});             // the next beat tries again
  }

  function beat() {
    clearTimeout(beatTimer);
    if (!current) return;
    tell({ alive: [current] });
    beatTimer = setTimeout(beat, BEAT);
  }

  function end(keepalive) {
    if (!current) return;
    tell({ ended: [current] }, keepalive);
    current = '';
    clearTimeout(beatTimer);
    mark();
  }

  function learn(id) {
    if (!id || !TEMPORARY.test(id) || id === current) return;
    end();                          // a new temporary chat: the last one is over
    current = id; misses = 0;
    beat();
    mark();
  }

  // Every request passes here (brand/fetch-hooks.js): this only reads it.
  window.bstarFetch.use((url, init) => {
    try {
      const resumed = url.match(/\/api\/v1\/chats\/([^/?]+)\/runs\/resume(\?|$)/);
      if (resumed) learn(decodeURIComponent(resumed[1]));
      else if (init && typeof init.body === 'string' && /\/api\/(v1\/)?chat\/completions(\?|$)/.test(url)
               && init.body.includes('"chat_id"')) {
        learn(JSON.parse(init.body).chat_id);
      }
    } catch (e) {
      // not JSON, or not ours: nothing to learn
    }
  });

  setInterval(() => {
    if (!current) return;
    if (open()) { misses = 0; return; }
    // Gone twice in a row (a re-render can drop it for a moment, and the first message takes a
    // moment to show): the chat was left.
    if (++misses >= 2) end();
  }, LOOK);

  // The look follows at once, not at the next look: New Chat or a saved chat drops it as it opens.
  new MutationObserver(() => { if (current && !queued) { queued = true; requestAnimationFrame(mark); } })
    .observe(root, { childList: true, subtree: true });

  // A closed or reloaded tab loses the chat; one kept in the back-forward cache may come back, and
  // its files then wait out the thirty minutes instead.
  addEventListener('pagehide', e => { if (!e.persisted) end(true); });
  addEventListener('pageshow', e => { if (e.persisted && current) beat(); });
  // A tab that slept (a phone, a laptop) says alive as soon as it wakes.
  document.addEventListener('visibilitychange', () => { if (!document.hidden && current) beat(); });
})();
