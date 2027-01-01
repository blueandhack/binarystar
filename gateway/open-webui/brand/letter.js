/* Binary Star on the chat page: Snap a letter. The image build loads this from index.html (gateway/compose.yaml).

   A row under Overview in the sidebar (and /#letter, the app's Snap a letter shortcut) opens the camera
   (on a computer, the file picker). The photo, made smaller here (a letter reads well at 2000 px), opens a
   new chat with the Assistant, attached the way Open WebUI's own Camera item attaches one (#camera-input's
   change event), with a request already in the message box: read it, say what to do by when, file it.
   The person sends it, and may add a word first ("it's for my immigration case").

   A new chat loads the page again, so the photo waits in sessionStorage for the few seconds that takes
   (this tab only, gone once used, or after five minutes). Nothing is sent anywhere until the person
   presses Send. */
(() => {
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const KEY = 'bstar-letter';
  const ICON = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" ' +
    'aria-hidden="true"><path d="M3.5 6.5h17v12h-17z"/><path d="M3.5 6.5l8.5 6.5 8.5-6.5"/></svg>';
  const ask = () => T(
    'Read this letter: who it is from, what it says, and what I must do by when. Then file it.',
    '读一下这封信：谁寄来的、说了什么、我要在什么时候之前做什么。然后归档。',
    '讀一下這封信：誰寄來的、說了什麼、我要在什麼時候之前做什麼。然後歸檔。');

  // ---- taking the photo: an input of our own, clicked in the tap, so the camera may open ----------------
  const input = document.createElement('input');
  input.type = 'file';
  input.accept = 'image/*';
  input.setAttribute('capture', 'environment');
  input.hidden = true;
  input.id = 'bstar-letter-input';
  input.addEventListener('change', async () => {
    const f = input.files && input.files[0];
    input.value = '';
    if (!f) return;
    try {
      sessionStorage.setItem(KEY, JSON.stringify({ t: Date.now(), name: 'letter.jpg', data: await shrink(f) }));
    } catch (e) {
      console.warn('letter: could not keep the photo', e);
      alertSoft(T("That photo couldn't be read. Try again, or attach it with + in a chat.",
        '这张照片读不了。请再试一次，或在对话里用 + 附上。', '這張照片讀不了。請再試一次，或在對話裡用 + 附上。'));
      return;
    }
    location.assign('/?models=assistant');
  });
  document.body.append(input);
  const snap = () => input.click();
  window.bstarLetter = { snap };

  // Long side at most 2000 px, JPEG: small enough for sessionStorage, sharp enough for small print.
  async function shrink(file) {
    let img;
    try {
      img = await createImageBitmap(file, { imageOrientation: 'from-image' });
    } catch {
      img = await new Promise((ok, no) => {
        const i = new Image();
        i.onload = () => ok(i);
        i.onerror = no;
        i.src = URL.createObjectURL(file);
      });
    }
    const w0 = img.width, h0 = img.height, k = Math.min(1, 2000 / Math.max(w0, h0));
    const c = document.createElement('canvas');
    c.width = Math.round(w0 * k);
    c.height = Math.round(h0 * k);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    for (const q of [0.86, 0.75, 0.6]) {
      const url = c.toDataURL('image/jpeg', q);
      if (url.length < 3.2e6) return url;
    }
    throw new Error('photo too large');
  }

  // A short note at the bottom of the page, never a browser dialog.
  function alertSoft(text) {
    const n = document.createElement('div');
    n.setAttribute('role', 'status');
    n.textContent = text;
    n.style.cssText = 'position:fixed;left:50%;bottom:calc(env(safe-area-inset-bottom) + 24px);transform:translateX(-50%);' +
      'z-index:9995;max-width:min(92vw,420px);padding:10px 14px;background:var(--app-fg,#111);color:var(--app-bg,#fff);' +
      'font:500 13px/1.4 var(--app-font-family,system-ui)';
    document.body.append(n);
    setTimeout(() => n.remove(), 6000);
  }

  // ---- on the new chat: attach it, and put the request in the box -------------------------------------
  function put(text) {      // as follow-ups.js: into the message box, the cursor at its end
    const box = document.getElementById('chat-input');
    if (!box) return;
    const ed = box.editor;
    if (ed && !ed.isDestroyed) {
      if (ed.isEmpty) ed.commands.setContent(`<p>${text.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</p>`);
      ed.commands.focus('end');
    } else if (box instanceof HTMLTextAreaElement && !box.value.trim()) {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, text);
      box.dispatchEvent(new Event('input', { bubbles: true }));
      box.focus();
    }
  }
  async function deliver() {
    let got;
    try {
      got = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    } catch { got = null; }
    if (!got) return;
    if (Date.now() - got.t > 5 * 60e3) { sessionStorage.removeItem(KEY); return; }
    let cam = null, box = null;
    for (let i = 0; i < 100 && !(cam && box); i++) {     // up to 20 s for the chat page to draw its box
      await new Promise(r => setTimeout(r, 200));
      cam = document.getElementById('camera-input');
      box = document.getElementById('chat-input');
    }
    if (!(cam && box)) return;                               // signed out, or not a chat page: it waits
    sessionStorage.removeItem(KEY);
    const blob = await (await fetch(got.data)).blob();
    const dt = new DataTransfer();
    dt.items.add(new File([blob], got.name, { type: 'image/jpeg', lastModified: got.t }));
    cam.files = dt.files;
    cam.dispatchEvent(new Event('change', { bubbles: true }));
    setTimeout(() => put(ask()), 300);
  }
  if (location.pathname === '/') deliver();

  // ---- /#letter (the app's shortcut): a camera can open only from a tap, so ask for one ---------------
  if (location.hash === '#letter') {
    history.replaceState(history.state, '', location.pathname + location.search);
    const sheet = document.createElement('div');
    sheet.id = 'bstar-letter-sheet';
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-label', T('Snap a letter', '拍一封信', '拍一封信'));
    sheet.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:9994;display:flex;gap:10px;justify-content:center;' +
      'padding:16px 16px calc(env(safe-area-inset-bottom) + 16px);background:var(--app-bg,#fff);border-top:2px solid var(--app-fg,#111)';
    const btn = (label, primary) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = label;
      b.style.cssText = 'min-height:44px;padding:0 18px;border:1px solid var(--app-fg,#111);cursor:pointer;' +
        'font:600 12px/1 var(--font-mono,monospace);letter-spacing:.08em;text-transform:uppercase;' +
        (primary ? 'background:var(--app-fg,#111);color:var(--app-bg,#fff)' : 'background:transparent;color:inherit');
      sheet.append(b);
      return b;
    };
    btn(T('Take a photo of the letter', '给信拍照', '給信拍照'), true).addEventListener('click', () => { sheet.remove(); snap(); });
    btn(T('Cancel', '取消', '取消'), false).addEventListener('click', () => sheet.remove());
    document.body.append(sheet);
  }

  // ---- the sidebar row, under Journal (or Overview, or Search); Open WebUI draws the sidebar again now and then -----
  function place() {
    if (document.getElementById('bstar-letter-button')) return;
    const after = document.getElementById('bstar-journal-button') || document.getElementById('bstar-overview-button') || document.getElementById('sidebar-search-button');
    if (!after) return;
    const wrap = after.parentElement;
    const mine = document.createElement('div');
    mine.className = wrap.className;
    const b = document.createElement('button');
    b.type = 'button';
    b.id = 'bstar-letter-button';
    b.className = after.className;
    b.setAttribute('draggable', 'false');
    b.innerHTML = `<div class="self-center flex size-4 shrink-0 items-center justify-center">${ICON}</div>` +
      `<div class="flex flex-1 self-center translate-y-[0.5px]"><div class=" self-center text-[0.8125rem] leading-5"></div></div>`;
    b.querySelector('.leading-5').textContent = T('Snap a letter', '拍一封信', '拍一封信');
    b.addEventListener('click', snap);
    mine.append(b);
    wrap.after(mine);
  }
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; place(); });
  }).observe(document.body, { childList: true, subtree: true });
  place();
})();
