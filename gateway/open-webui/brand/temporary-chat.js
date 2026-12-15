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
   Save Chat button (#save-temporary-chat-button, which custom.css's hatched look also keys on).
   Where that button never shows (temporary chats enforced for this user), the chat ends when the
   next one starts or the tab goes. */
(() => {
  const ROUTE = '/api/binarystar/temporary-chats';
  const BEAT = 2 * 60 * 1000;       // alive this often
  const LOOK = 2 * 1000;            // look for the Save Chat button this often
  const TEMPORARY = /^(temporary|local):/;
  let current = '', seen = false, misses = 0, beatTimer = null;

  const send = window.fetch;

  function tell(body, keepalive) {
    const token = localStorage.getItem('token');
    if (!token) return;
    send.call(window, ROUTE, {
      method: 'POST', keepalive: !!keepalive, cache: 'no-store',
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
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
  }

  function learn(id) {
    if (!id || !TEMPORARY.test(id) || id === current) return;
    end();                          // a new temporary chat: the last one is over
    current = id; seen = false; misses = 0;
    beat();
  }

  window.fetch = function (input, init) {
    try {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : '';
      const resumed = url.match(/\/api\/v1\/chats\/([^/?]+)\/runs\/resume(\?|$)/);
      if (resumed) learn(decodeURIComponent(resumed[1]));
      else if (init && typeof init.body === 'string' && /\/api\/(v1\/)?chat\/completions(\?|$)/.test(url)
               && init.body.includes('"chat_id"')) {
        learn(JSON.parse(init.body).chat_id);
      }
    } catch (e) {
      // not JSON, or not ours: nothing to learn
    }
    return send.apply(this, arguments);
  };

  setInterval(() => {
    if (!current) return;
    if (document.getElementById('save-temporary-chat-button')) { seen = true; misses = 0; return; }
    // Gone twice in a row (a re-render can drop it for a moment): the chat was left. Before it has
    // shown, only opening a saved chat counts.
    if (seen ? ++misses >= 2 : location.pathname.startsWith('/c/')) end();
  }, LOOK);

  // A closed or reloaded tab loses the chat; one kept in the back-forward cache may come back, and
  // its files then wait out the thirty minutes instead.
  addEventListener('pagehide', e => { if (!e.persisted) end(true); });
  addEventListener('pageshow', e => { if (e.persisted && current) beat(); });
  // A tab that slept (a phone, a laptop) says alive as soon as it wakes.
  document.addEventListener('visibilitychange', () => { if (!document.hidden && current) beat(); });
})();
