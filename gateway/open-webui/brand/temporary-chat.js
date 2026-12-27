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
   keys on, so the look stays while a reply runs.

   Clear temporary files (clear_button.py) says what it deleted in a toast the server writes in
   English; with the page in Chinese (lang.js) this puts that toast in Chinese. */
(() => {
  const ROUTE = '/api/binarystar/temporary-chats';
  const BEAT = 2 * 60 * 1000;       // alive this often
  const LOOK = 2 * 1000;            // look for the chat this often
  const TEMPORARY = /^(temporary|local):/;
  const root = document.documentElement;
  let current = '', misses = 0, beatTimer = null, queued = false;

  // For temporary attachments Open WebUI's document extractor falls back to
  // readAsText even on video and audio files. Feeding the decoded bytes to inline_attachments
  // costs millions of tokens and destroys the clip. Give the composer a short
  // handle instead (it also copies attachment text to its session draft).
  const clips = new Map();
  const formats = { mp4: 'mp4', m4v: 'mp4', mov: 'quicktime', webm: 'webm', avi: 'x-msvideo' };
  const mediaType = name => {
    const sound = /\.(wav|mp3|flac|ogg|m4a)$/i.exec(name || '');
    if (sound) {
      const ext = sound[1].toLowerCase();
      return 'audio/' + ({ mp3: 'mpeg', m4a: 'mp4' }[ext] || ext);
    }
    const ext = /\.(mp4|m4v|mov|webm|avi)$/i.exec(name || '');
    return ext && 'video/' + formats[ext[1].toLowerCase()];
  };
  const readText = FileReader.prototype.readAsText;
  FileReader.prototype.readAsText = function (file, ...args) {
    const type = file instanceof File && mediaType(file.name);
    if (!type) return readText.call(this, file, ...args);
    if (file.size > 50 * 1024 * 1024) throw new Error('Attach a clip or audio file up to 50 MiB.');
    const reader = new FileReader();
    reader.onerror = () => this.dispatchEvent(new Event('error'));
    reader.onload = () => {
      const key = 'bstar-video-' + crypto.getRandomValues(new Uint32Array(4)).join('-');
      clips.set(key, reader.result);
      setTimeout(() => clips.delete(key), 30 * 60 * 1000);
      readText.call(this, new Blob([key]));
    };
    reader.readAsDataURL(file.slice(0, file.size, type));
  };

  function videoAttachments(body) {
    // files includes earlier turns and feeds document retrieval. Only the
    // current message's attachments belong to the video tool (patch.py).
    const inline = f => f?.type === 'text' && !f.file && !f.url && mediaType(f.name);
    const message = body.user_message || body.parent_message;
    if (!body.files?.some(inline) && !message?.files?.some(inline)) return false;
    if (body.files) body.files = body.files.filter(f => !inline(f));
    if (message?.files) message.files = message.files.flatMap(f => {
      if (!inline(f)) return [f];
      const url = clips.get(f.content);
      // A temporary attachment ID is local to the browser. A server file ID
      // here would take precedence over the inline URL in generate_video.
      const type = mediaType(f.name);
      return body.features?.video_generation && url
        ? [{ type: type.split('/')[0], name: f.name, content_type: type, url }] : [];
    });
    return true;
  }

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
    clips.clear();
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

  // Every request passes here (brand/fetch-hooks.js).
  window.bstarFetch.use((url, init) => {
    try {
      const resumed = url.match(/\/api\/v1\/chats\/([^/?]+)\/runs\/resume(\?|$)/);
      if (resumed) learn(decodeURIComponent(resumed[1]));
      else if (init && typeof init.body === 'string' && /\/api\/(v1\/)?chat\/completions(\?|$)/.test(url)
               && init.body.includes('"chat_id"')) {
        const body = JSON.parse(init.body);
        if (TEMPORARY.test(body.chat_id) && videoAttachments(body)) {
          learn(body.chat_id);
          return { ...init, body: JSON.stringify(body) };
        }
        learn(body.chat_id);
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

  // Clear temporary files' toast (Open WebUI's svelte-sonner toasts, [data-sonner-toast]), in Chinese.
  // The words are clear_button.py's: change both together. The text node is Svelte's: only its data.
  const CLEARED = /^Cleared (\d+) temporary chat files? and (\d+) read-aloud or voice files?\. Pictures already shown in an open temporary chat no longer load\.$/;
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);
  let toastQueued = false;
  function toasts() {
    toastQueued = false;
    for (const t of document.querySelectorAll('[data-sonner-toast]')) {
      const walk = document.createTreeWalker(t, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) {
        const m = CLEARED.exec(n.data.trim());
        if (!m) continue;
        const [, f, a] = m;
        const out = T(n.data, `已清除 ${f} 个临时对话文件和 ${a} 个朗读或语音文件。已在打开的临时对话里显示的图片将不再加载。`,
          `已清除 ${f} 個臨時對話檔案和 ${a} 個朗讀或語音檔案。已在開啟的臨時對話裡顯示的圖片將不再載入。`);
        if (out !== n.data) n.data = out;
      }
    }
  }
  new MutationObserver(() => { if (!toastQueued && document.querySelector('[data-sonner-toast]')) { toastQueued = true; requestAnimationFrame(toasts); } })
    .observe(document.body || root, { childList: true, subtree: true, characterData: true });
})();
