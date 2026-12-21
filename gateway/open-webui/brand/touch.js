/* Binary Star on the chat page: the parts that make it behave like an app on a phone or tablet.
   The image build loads this from index.html (gateway/compose.yaml), after loader.js.

   - Pull to refresh. Open WebUI's page never scrolls itself (each pane scrolls inside it), so the
     browser's own pull-to-refresh never fires, and an app opened from the home screen has no reload
     button at all. Pull down where the pane under your finger is already at its top: a strip in
     the hub's style follows the finger, its meter fills, and letting go past the mark reloads.
   - The status bar and browser chrome in the page's own paper or carbon. Open WebUI writes
     #ffffff / #121212 into <meta name=theme-color> whenever it applies a theme; this puts back the
     colour the page is really drawn in (custom.css, a palette from look.js, or the user's own under
     Settings > Colors).
   - Taps that answer at once: iOS only shows :active (custom.css) once a page listens for touches.
   - Menus as bottom sheets on a phone (custom.css places them): a dimmed scrim behind an open
     sheet, which closes it when tapped, and a sheet follows a finger dragging it down and closes
     when let go far enough down (or flicked).
   - A message's buttons on every message, not only under the pointer (custom.css draws them); a
     reply keeps Edit, Copy, Read Aloud and Regenerate, and More opens the rest as a sheet of named
     rows, with the reply's token counts.
   - Settings on a phone as a list of its sections; one opens as a page, and Back returns to the
     list. Opened on a later group's section (Admin Panel opens on Users), the list starts at that
     group.
   - The height the keyboard leaves (--bstar-vh on <html>, and --bstar-vt, how far iOS has
     scrolled the page to show the field): a phone's keyboard covers the page without shrinking
     100dvh, so custom.css caps the message box by this, and ends the split panel above it.
   - A row of the keys a phone's keyboard lacks under the Browser tab and the Desktop tab (and a
     terminal, where Open WebUI has no row of its own): Esc, Tab, Ctrl, the arrows and | ~ / -.
     Ctrl holds for the next key, from the row or the keyboard (Ctrl, then c, is ^C). The Browser
     and Desktop rows open the keyboard (Type); the Desktop's zooms the desktop (Fit, Fill, 1:1)
     and pans it (Move).
   - A quick drag on the Browser tab scrolls its page, and a flick carries on; a tap still clicks,
     and a hold then a drag selects. Its page comes over VNC, which took every drag for a mouse's
     and selected text, so scrolling took two fingers.
   - Voice mode's centre as an instrument: the model's picture in a ring that follows the
     microphone, and a dial a square orbits (listening, thinking, speaking, muted).
   - The + menu's Image and Video rows name their model on the button that opens the list of
     models ("Default >"), which on a phone is otherwise a bare chevron beside the switch.
   - Back (Android's gesture, Safari's edge swipe) closes the sheet, dialog, picture, split panel
     or side panel that is open, topmost first, before it leaves the page. */
(() => {
  const root = document.documentElement;
  // Binary Star's words in the page's language (lang.js). Key caps (Esc, Tab, Ctrl) stay as on a keyboard.
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);
  // Our own actions' names under a reply (clear_button.py, response_export.py), shown in the sheet
  const ACTION = { 'Clear temporary files': ['清除临时文件', '清除臨時檔案'], 'E-Mail': ['邮件', '郵件'] };
  const actionName = n => (ACTION[n] ? T(n, ...ACTION[n]) : n);

  /* ---- theme colour ---- */
  const meta = () => document.querySelector('meta[name="theme-color"]');
  function tint() {
    const m = meta();
    if (!m) return;
    // the paper in use: someone's own Colors, else the palette (look.js), else custom.css's
    const want = getComputedStyle(root).getPropertyValue('--app-bg').trim();
    if (!want) return;
    if (m.getAttribute('content') !== want) m.setAttribute('content', want);
  }
  tint();
  new MutationObserver(tint).observe(root, { attributes: true, attributeFilter: ['class', 'style', 'data-bstar-theme'] });
  if (meta()) new MutationObserver(tint).observe(meta(), { attributes: true, attributeFilter: ['content'] });

  /* ---- the offline page ---- */
  // sw.js answers a page load that pollux doesn't with a page that says why and retries by itself,
  // instead of a standalone app's blank screen. Browsers allow a worker only over HTTPS (or on
  // localhost), so over plain http://pollux:3000 this does nothing.
  if ('serviceWorker' in navigator && isSecureContext)
    addEventListener('load', () => navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {}), { once: true });

  if (!matchMedia('(pointer: coarse)').matches) return;
  document.addEventListener('touchstart', () => {}, { passive: true });

  /* ---- the height the keyboard leaves ---- */
  const vv = window.visualViewport;
  if (vv) {
    const fit = () => {
      root.style.setProperty('--bstar-vh', Math.round(vv.height) + 'px');
      root.style.setProperty('--bstar-vt', Math.round(vv.offsetTop) + 'px');
    };
    fit();
    vv.addEventListener('resize', fit);
    vv.addEventListener('scroll', fit);
  }

  /* ---- pull to refresh ---- */
  const MARK = 72;          // px of (damped) pull that arms the reload
  const MAX = 110;
  const SHEET = 'body>[data-dropdown],body>div:has(>.app-dropdown-menu),body>div:has(>* #model-selector-list)';    // custom.css
  const SKIP = 'input,textarea,select,[contenteditable="true"],.ProseMirror,[role=dialog],[role=menu],[role=listbox],canvas,video,.bvp,#bstar-voices,.cm-editor,#bstar-vpn,#bstar-scrim,#bstar-actions,.bstar-keys,' + SHEET;
  let strip = null, text = null, bar = null;
  let y0 = 0, x0 = 0, pull = 0, state = 'idle';   // idle | maybe | pulling | done

  function build() {
    if (strip) return;
    strip = document.createElement('div');
    strip.id = 'bstar-pull';
    strip.setAttribute('aria-hidden', 'true');
    strip.innerHTML = '<span></span><i><b></b></i>';
    text = strip.firstChild;
    bar = strip.querySelector('b');
    document.body.appendChild(strip);
  }

  function draw(d, label, armed) {
    build();
    strip.style.transform = `translate(-50%, ${Math.round(d - 44)}px)`;
    strip.style.opacity = Math.min(1, d / 24);
    strip.classList.toggle('armed', !!armed);
    text.textContent = label;
    bar.style.width = Math.min(100, (d / MARK) * 100) + '%';
  }

  function settle() {
    if (!strip) return;
    strip.classList.add('back');
    strip.style.transform = 'translate(-50%, -44px)';
    strip.style.opacity = '0';
    setTimeout(() => strip && strip.classList.remove('back'), 260);
  }

  // The element that would scroll under the finger, or null if nothing does.
  function scroller(el) {
    for (; el && el !== document.body && el !== root; el = el.parentElement) {
      const o = getComputedStyle(el).overflowY;
      if ((o === 'auto' || o === 'scroll') && el.scrollHeight > el.clientHeight + 1) return el;
    }
    return null;
  }

  document.addEventListener('touchstart', e => {
    if (state === 'done' || e.touches.length !== 1) return;
    const t = e.target;
    if (t.closest && t.closest(SKIP)) return;
    const s = scroller(t);
    if (s && s.scrollTop > 0) return;
    y0 = e.touches[0].clientY; x0 = e.touches[0].clientX; pull = 0;
    state = 'maybe';
  }, { passive: true });

  document.addEventListener('touchmove', e => {
    if (state !== 'maybe' && state !== 'pulling') return;
    const dy = e.touches[0].clientY - y0, dx = e.touches[0].clientX - x0;
    if (state === 'maybe') {
      if (Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy)) { state = 'idle'; return; }   // a side swipe
      if (dy < -4) { state = 'idle'; return; }                                           // scrolling down
      if (dy < 10) return;
      state = 'pulling';
    }
    if (e.cancelable) e.preventDefault();       // no rubber band under the strip
    const was = pull >= MARK;
    pull = Math.min(MAX, (dy - 10) * 0.55);
    const armed = pull >= MARK;
    if (armed && !was && navigator.vibrate) navigator.vibrate(8);
    draw(pull, armed ? T('Release to refresh', '松开刷新', '放開重新整理') : T('Pull to refresh', '下拉刷新', '下拉重新整理'), armed);
  }, { passive: false });

  function end() {
    if (state !== 'pulling') { if (state === 'maybe') state = 'idle'; return; }
    if (pull >= MARK) {
      state = 'done';
      draw(MARK, T('Refreshing', '刷新中', '重新整理中'), true);
      bar.parentElement.classList.add('busy');
      setTimeout(() => location.reload(), 120);
    } else {
      state = 'idle';
      settle();
    }
  }
  document.addEventListener('touchend', end, { passive: true });
  document.addEventListener('touchcancel', () => { if (state !== 'done') { state = 'idle'; settle(); } }, { passive: true });

  /* ---- bottom sheets (phones) ---- */
  const PHONE = matchMedia('(max-width: 767px)');
  const open = () => PHONE.matches ? [...document.querySelectorAll(SHEET)] : [];
  let scrim = null;

  // Open WebUI's menus close on Escape, or on a press outside them.
  function shut(sheet) {
    const t = sheet.contains(document.activeElement) ? document.activeElement : sheet;
    t.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }));
    setTimeout(() => {
      if (!sheet.isConnected) return;
      for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'])
        document.body.dispatchEvent(new (type.startsWith('pointer') ? PointerEvent : MouseEvent)(type, { bubbles: true, cancelable: true, clientX: 1, clientY: 1 }));
    }, 80);
  }

  function sync() {
    const any = open().length > 0;
    if (any && !scrim) {
      scrim = document.createElement('div');
      scrim.id = 'bstar-scrim';
      scrim.setAttribute('aria-hidden', 'true');
      // Only a press that began on the scrim closes the sheet: a tap that swaps a sheet's page (a
      // submenu) shrinks it, and that tap's click then lands on the scrim.
      let pressed = false;
      scrim.addEventListener('pointerdown', () => { pressed = true; });
      scrim.addEventListener('click', e => {
        e.preventDefault(); e.stopPropagation();
        if (!pressed) return;
        pressed = false;
        const s = open(); if (s.length) shut(s[s.length - 1]);
      });
      document.body.appendChild(scrim);
    } else if (!any && scrim) {
      scrim.remove();
      scrim = null;
    }
  }
  new MutationObserver(sync).observe(document.body, { childList: true });

  // Drag a sheet down to close it.
  let drag = null;    // {sheet, y0, t0, dy, on}
  document.addEventListener('touchstart', e => {
    if (e.touches.length !== 1 || !PHONE.matches) return;
    const sheet = e.target.closest && e.target.closest(SHEET);
    if (!sheet) return;
    let s = e.target;
    for (; s && s !== sheet; s = s.parentElement) {
      const o = getComputedStyle(s).overflowY;
      if ((o === 'auto' || o === 'scroll') && s.scrollHeight > s.clientHeight + 1 && s.scrollTop > 0) return;
    }
    drag = { sheet, x0: e.touches[0].clientX, y0: e.touches[0].clientY, t0: Date.now(), dy: 0, on: false };
  }, { passive: true });
  document.addEventListener('touchmove', e => {
    if (!drag) return;
    const dy = e.touches[0].clientY - drag.y0;
    if (!drag.on) {
      const dx = Math.abs(e.touches[0].clientX - drag.x0);
      if (dy < -4 || dx > 12) { drag = null; return; }   // scrolling the list up, or sideways
      if (dy < 14 || dy < dx * 2) return;                // a shaky tap is still a tap
      drag.on = true;
      drag.sheet.style.transition = 'none';
    }
    if (e.cancelable) e.preventDefault();
    drag.dy = Math.max(0, dy - 14);
    drag.sheet.style.translate = `0 ${drag.dy}px`;
  }, { passive: false });
  function letGo() {
    if (!drag) return;
    const { sheet, dy, t0, on } = drag;
    drag = null;
    if (!on) return;
    const fast = dy > 40 && dy / Math.max(1, Date.now() - t0) > 0.6;
    sheet.style.transition = 'translate .2s cubic-bezier(.2,.8,.2,1)';
    if (dy > 110 || fast) {
      sheet.style.translate = '0 100%';
      setTimeout(() => shut(sheet), 180);
    } else {
      sheet.style.translate = '';
    }
  }
  document.addEventListener('touchend', letGo, { passive: true });
  document.addEventListener('touchcancel', letGo, { passive: true });

  /* ---- a message's buttons ---- */
  // Open WebUI shows a message's buttons only under the pointer (all but the newest reply's), and a
  // reply has fifteen. On a touch screen custom.css shows them on every message, in a ruled strip;
  // here a reply keeps its everyday ones (PRIMARY) and the rest go into a sheet behind More, as
  // rows with their names, Info's token counts written out (it was a hover tooltip).
  const PRIMARY = /^(edit|copy|read aloud|stop|pause|regenerate|previous|next)\b/i;
  const EXPORT = /\((\.\w+)\)$|^(pdf|e-?mail|print)$/i;
  const DOTS = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg>';
  const label = b => (b.getAttribute('aria-label') || '').trim();

  function tidy(bar) {
    if (bar.closest('.user-message') || bar.querySelector('[aria-label="Edit"]')?.closest('.user-message')) return;
    let extra = 0;
    for (const w of bar.children) {
      if (w.id === 'bstar-more' || w.classList.contains('bstar-more')) continue;
      const b = w.matches('button') ? w : w.querySelector('button');
      if (!b || b.classList.contains('hidden') || !label(b)) continue;
      const more = !PRIMARY.test(label(b));
      if (more) extra++;
      if (w.hasAttribute('data-bstar-more') !== more) w.toggleAttribute('data-bstar-more', more);
    }
    let m = bar.querySelector(':scope > .bstar-more');
    if (!extra) { if (m) m.remove(); return; }
    if (!m) {
      m = document.createElement('button');
      m.type = 'button';
      m.className = 'bstar-more size-7';
      m.setAttribute('aria-label', T('More actions', '更多操作', '更多動作'));
      m.setAttribute('aria-haspopup', 'dialog');
      m.innerHTML = DOTS;
      m.addEventListener('click', e => { e.stopPropagation(); sheetFor(bar); });
    }
    if (m !== bar.lastElementChild) bar.append(m);
  }

  // Info's token counts (llama.cpp's timings, or OpenAI's usage): the few that matter as figures,
  // every one under "All figures".
  function figures(text) {
    const v = {};
    for (const line of text.split('\n')) {
      const m = line.match(/^(\w+): ([\d.,]+)$/);
      if (m) v[m[1]] = Number(m[2].replace(/,/g, ''));
    }
    const n = x => Math.round(x).toLocaleString();
    const has = (...k) => k.every(x => Number.isFinite(v[x]));
    const tokIn = v.prompt_n ?? v.prompt_tokens, tokOut = v.predicted_n ?? v.completion_tokens;
    const cells = [
      has('predicted_per_second') && [T('Speed', '速度', '速度'), `${v.predicted_per_second.toFixed(1)} tok/s`],
      has('prompt_per_second') && [T('Reading', '读入', '讀入'), `${n(v.prompt_per_second)} tok/s`],
      Number.isFinite(tokIn) && Number.isFinite(tokOut) && [T('Tokens', '词元', '詞元'),
        T(`${n(tokIn)} in · ${n(tokOut)} out`, `输入 ${n(tokIn)} · 输出 ${n(tokOut)}`, `輸入 ${n(tokIn)} · 輸出 ${n(tokOut)}`)],
      has('prompt_ms', 'predicted_ms') && [T('Time', '用时', '耗時'), `${((v.prompt_ms + v.predicted_ms) / 1000).toFixed(1)} ${T('s', '秒', '秒')}`],
      v.cache_n > 0 && [T('Cached', '缓存', '快取'), `${n(v.cache_n)} tok`],
      v.draft_n > 0 && Number.isFinite(v.draft_n_accepted) && [T('Draft', '草稿模型', '草稿模型'),
        T(`${n(v.draft_n_accepted)} of ${n(v.draft_n)} kept`, `保留 ${n(v.draft_n_accepted)}/${n(v.draft_n)}`, `保留 ${n(v.draft_n_accepted)}/${n(v.draft_n)}`)],
    ].filter(Boolean);
    const box = document.createElement('div');
    box.className = 'ba-figures';
    if (cells.length) {
      const dl = document.createElement('dl');
      for (const [k, val] of cells) {
        const c = document.createElement('div');
        c.innerHTML = '<dt></dt><dd></dd>';
        c.firstChild.textContent = k;
        c.lastChild.textContent = val;
        dl.append(c);
      }
      box.append(dl);
    }
    const all = document.createElement('details');
    all.innerHTML = `<summary>${T('All figures', '全部数据', '全部數據')}</summary><pre></pre>`;
    all.querySelector('pre').textContent = text;
    if (!cells.length) all.open = true;
    box.append(all);
    return box;
  }

  function sheetFor(bar) {
    document.getElementById('bstar-actions')?.remove();
    const items = [...bar.querySelectorAll(':scope > [data-bstar-more]')]
      .map(w => w.matches('button') ? w : w.querySelector('button')).filter(Boolean);
    const usage = items.find(b => b.matches('[aria-label="Info"]'));   // a selector, so the build adds its Chinese name (locale_labels.py)
    const usageText = usage && document.getElementById(usage.getAttribute('aria-describedby') || '')?.textContent.trim();
    const root = document.createElement('div');
    root.id = 'bstar-actions';
    root.innerHTML = `<div class="ba-scrim"></div><section role="dialog" aria-modal="true" aria-label="${T('Reply actions', '回复操作', '回覆動作')}">` +
      `<h2>${T('This reply', '这条回复', '這則回覆')}</h2></section>`;
    const sheet = root.querySelector('section');
    if (usageText) sheet.append(figures(usageText));
    const back = document.activeElement;
    const close = () => {
      root.remove();
      document.removeEventListener('keydown', onKey, true);
      if (back && back.isConnected) back.focus({ preventScroll: true });
    };
    const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
    document.addEventListener('keydown', onKey, true);
    const group = name => { const h = document.createElement('h3'); h.textContent = name; sheet.append(h); };
    const rows = items.filter(b => b !== usage);
    const plain = rows.filter(b => !EXPORT.test(label(b))), exports = rows.filter(b => EXPORT.test(label(b)));
    const row = b => {
      const r = document.createElement('button');
      r.type = 'button';
      r.className = 'ba-row';
      const icon = b.querySelector('svg,img');      // an action plugin's icon is an <img>
      if (icon) r.append(icon.cloneNode(true));
      const t = document.createElement('span');
      t.textContent = actionName(label(b));
      r.append(t);
      if (b.getAttribute('aria-pressed') === 'true') {
        const on = document.createElement('i');
        on.textContent = T('Chosen', '已选', '已選');
        r.append(on);
      }
      r.addEventListener('click', () => { close(); b.click(); });
      sheet.append(r);
    };
    plain.forEach(row);
    if (exports.length) { group(T('Export', '导出', '匯出')); exports.forEach(row); }
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'ba-cancel';
    cancel.textContent = T('Cancel', '取消', '取消');
    cancel.onclick = close;
    sheet.append(cancel);
    root.querySelector('.ba-scrim').addEventListener('click', close);
    // drag the sheet down to close it, as Open WebUI's menus above
    let y0 = null, dy = 0;
    sheet.addEventListener('touchstart', e => { y0 = sheet.scrollTop > 0 ? null : e.touches[0].clientY; dy = 0; }, { passive: true });
    sheet.addEventListener('touchmove', e => {
      if (y0 === null) return;
      dy = Math.max(0, e.touches[0].clientY - y0 - 14);
      if (dy > 0 && e.cancelable) e.preventDefault();
      sheet.style.transition = 'none';
      sheet.style.translate = `0 ${dy}px`;
    }, { passive: false });
    sheet.addEventListener('touchend', () => {
      if (y0 === null) return;
      y0 = null;
      sheet.style.transition = 'translate .2s cubic-bezier(.2,.8,.2,1)';
      if (dy > 110) { sheet.style.translate = '0 100%'; setTimeout(close, 180); } else sheet.style.translate = '';
    }, { passive: true });
    document.body.append(root);
  }

  /* ---- Settings: a list of its sections, then a section as a page (phones) ---- */
  // Open WebUI strings all its sections (29 for an admin) along one row that scrolls sideways.
  // custom.css lists them down the screen under their group names while the panel is marked
  // "list", and gives a section the whole screen while it is marked "page"; Back then returns to
  // the list instead of closing Settings.
  const NAV = 'settings-tabs-container';
  function settings() {
    const nav = document.getElementById(NAV);
    if (!nav || nav.parentElement.dataset.bstarSettings) return;
    nav.parentElement.dataset.bstarSettings = 'list';
    // the list starts at the group of the section Settings opened on, so the user menu's Admin
    // Panel (which opens on Users) lands on the admin's groups rather than on Personal
    const cur = nav.querySelector('[role=tab][aria-selected=true]');
    const head = cur && [...nav.querySelectorAll('.tabs span.hidden')]
      .filter(h => h.compareDocumentPosition(cur) & Node.DOCUMENT_POSITION_FOLLOWING).pop();
    if (PHONE.matches && head) requestAnimationFrame(() => head.scrollIntoView({ block: 'start' }));
  }
  document.addEventListener('click', e => {
    const nav = document.getElementById(NAV);
    if (!PHONE.matches || !nav || !nav.contains(e.target)) return;
    const box = nav.parentElement;
    if (e.target.closest('[role=tab]')) { box.dataset.bstarSettings = 'page'; return; }
    if (e.target.closest('[aria-label=Search]')) { box.dataset.bstarSettings = 'list'; return; }
    const back = nav.firstElementChild?.querySelector('button');      // Back: first in the top row
    if (box.dataset.bstarSettings === 'page' && back && back.contains(e.target)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      box.dataset.bstarSettings = 'list';
    }
  }, true);

  /* ---- the keys a phone's keyboard lacks: terminal, Browser and Desktop tabs ---- */
  // A row of keys under each. A key goes as a keyboard event to what reads keys there: xterm.js's
  // hidden textarea (it then writes the right bytes for its mode, so the arrows work inside vim or
  // less), the Browser tab's own text box (Open WebUI passes its keys on to the remote Chrome), or
  // the desktop's canvas (noVNC turns them into the desktop's keys). keyCode as well as key,
  // because xterm.js decides by it. Ctrl holds for the next key, from the row or the keyboard.
  // The Browser and Desktop tabs keep the phone's keyboard shut, as their page is no text field,
  // so their row starts with Type, which opens it and sends what you type. The Desktop's also has
  // a zoom (Fit, the desktop shrunk to the tab, as Open WebUI draws it; Fill, filling the tab's
  // height or width, whichever is larger, so the other way scrolls; 1:1, its own size), and Move,
  // which pans it with a finger instead of moving the desktop's pointer.
  const KEYS = [['Esc', 'Escape', 27], ['Tab', 'Tab', 9], ['Ctrl'], ['↑', 'ArrowUp', 38], ['↓', 'ArrowDown', 40],
    ['←', 'ArrowLeft', 37], ['→', 'ArrowRight', 39], ['|', '|', 220], ['~', '~', 192], ['/', '/', 191], ['-', '-', 189]];
  const NAMED = { Backspace: 8, Tab: 9, Enter: 13, Escape: 27, ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40 };
  const ev = (type, key, keyCode, ctrlKey, code = '') => new KeyboardEvent(type,
    { key, code, keyCode, which: keyCode, ctrlKey, bubbles: true, cancelable: true });
  const KINDS = {
    terminal: {
      input: v => v.querySelector('.xterm-helper-textarea'),
      send: (v, key, code, c) => KINDS.terminal.input(v)?.dispatchEvent(ev('keydown', key, code, c))
    },
    browser: {
      input: v => v.querySelector('[role=application] textarea'),
      send: (v, key, code, c) => {
        const t = KINDS.browser.input(v);
        t?.dispatchEvent(ev('keydown', key, code, c));
        t?.dispatchEvent(ev('keyup', key, code, c));
      }
    },
    desktop: {
      input: v => v.querySelector(':scope>.bstar-type'),
      send: (v, key, code, c) => {
        const cv = v.querySelector('[aria-label=Desktop] canvas');
        if (!cv) return;
        if (c) cv.dispatchEvent(ev('keydown', 'Control', 17, true, 'ControlLeft'));
        cv.dispatchEvent(ev('keydown', key, code, c));
        cv.dispatchEvent(ev('keyup', key, code, c));
        if (c) cv.dispatchEvent(ev('keyup', 'Control', 17, false, 'ControlLeft'));
      }
    }
  };
  let ctrl = null;                                   // the Ctrl key while it holds for the next key
  const disarm = () => { ctrl?.setAttribute('aria-pressed', 'false'); ctrl = null; };
  // The arrows drawn, not typed: as text they sat low in their keys and small (a font puts ↑ on
  // its baseline, and the fallback fonts each differently).
  const ARROWS = { '↑': 'M12 19V5M6 11l6-6 6 6', '↓': 'M12 5v14M6 13l6 6 6-6', '←': 'M19 12H5M11 6l-6 6 6 6', '→': 'M5 12h14M13 6l6 6-6 6' };
  const button = (label, name, pressed) => {
    const b = document.createElement('button');
    b.type = 'button';
    if (ARROWS[label]) b.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" ' +
      `stroke-linejoin="round" aria-hidden="true"><path d="${ARROWS[label]}"/></svg>`;
    else b.textContent = label;
    b.setAttribute('aria-label', name);
    if (pressed !== undefined) b.setAttribute('aria-pressed', String(pressed));
    b.addEventListener('mousedown', e => e.preventDefault());       // keep the keyboard up
    return b;
  };
  function keys(view, kind) {
    if (view.querySelector(':scope>.bstar-keys')) return;
    const K = KINDS[kind];
    view.dataset.bstarKeys = kind;
    const bar = document.createElement('div');
    bar.className = 'bstar-keys';
    bar.setAttribute('role', 'toolbar');
    bar.setAttribute('aria-label', T('Keys', '按键', '按鍵'));
    if (kind !== 'terminal') {
      if (kind === 'desktop') typing(view);
      const type = button(T('Type', '打字', '打字'), T('Keyboard', '键盘', '鍵盤'), false);
      let want = false;                              // the keyboard asked for, kept through taps
      type.addEventListener('click', () => {
        const t = K.input(view);
        want = !want;
        if (want) t?.focus({ preventScroll: true }); else t?.blur();
      });
      view.addEventListener('focusin', () => type.setAttribute('aria-pressed', String(want && document.activeElement === K.input(view))));
      view.addEventListener('focusout', () => setTimeout(() => type.setAttribute('aria-pressed', String(want && document.activeElement === K.input(view)))));
      // a tap on the page moves the focus to it and shuts the keyboard: give it back
      view.addEventListener('touchend', e => {
        if (!want || bar.contains(e.target)) return;
        const t = K.input(view);
        t?.focus({ preventScroll: true });
        setTimeout(() => want && t?.focus({ preventScroll: true }), 60);
      }, true);
      bar.append(type);
    }
    if (kind === 'desktop') {
      const ZOOMS = [T('Fit', '适应', '符合'), T('Fill', '填满', '填滿'), '1:1'];
      const zoom = button(ZOOMS[0], T('Zoom', '缩放', '縮放'), false), move = button(T('Move', '移动', '移動'), T('Move', '移动', '移動'), false);
      let mode = 0;                                  // 0 Fit, 1 Fill, 2 1:1
      move.disabled = true;
      zoom.style.minWidth = '64px';                  // the same width for each of its words
      zoom.addEventListener('click', () => {
        const box = view.querySelector('[aria-label=Desktop]'), cv = box?.querySelector('canvas');
        if (!cv) return;
        mode = (mode + 1) % 3;
        // fill: the larger of the two fits; a desktop that already fills the tab at 1:1 skips it
        let s = mode === 2 ? 1 : Math.max(box.clientWidth / cv.width, box.clientHeight / cv.height);
        if (mode === 1 && s >= 0.98) { mode = 2; s = 1; }
        zoom.textContent = ZOOMS[mode];
        zoom.setAttribute('aria-pressed', String(mode > 0));
        if (mode) {
          view.style.setProperty('--bstar-dw', Math.round(cv.width * s) + 'px');
          view.style.setProperty('--bstar-dh', Math.round(cv.height * s) + 'px');
          view.dataset.bstarZoom = '';
        } else delete view.dataset.bstarZoom;
        move.disabled = !mode;
        if (!mode) pan(view, move, false);
      });
      move.addEventListener('click', () => pan(view, move, move.getAttribute('aria-pressed') !== 'true'));
      bar.append(zoom, move);
    }
    for (const [label, key, code] of KEYS) {
      const b = button(label, key || 'Control', key ? undefined : false);
      b.addEventListener('click', () => {
        if (!key) {
          if (ctrl === b) disarm(); else { disarm(); ctrl = b; b.setAttribute('aria-pressed', 'true'); }
          return;
        }
        K.send(view, key, code, !!ctrl);
        disarm();
        if (kind === 'terminal') K.input(view)?.focus({ preventScroll: true });
      });
      bar.append(b);
    }
    view.append(bar);
  }
  // Move: a clear sheet over the desktop at 1:1 that takes the finger, so it scrolls the view
  function pan(view, move, on) {
    move.setAttribute('aria-pressed', String(on));
    const box = view.querySelector('[aria-label=Desktop]');
    box?.querySelector(':scope>.bstar-pan')?.remove();
    if (on && box) box.append(Object.assign(document.createElement('div'), { className: 'bstar-pan' }));
  }
  // The desktop's text box: noVNC reads keys only from its canvas, which no phone keyboard opens
  // for. This one keeps a run of filler so Backspace always has something to delete, and sends
  // the difference after each change as keys (Android's keyboards send whole words as they change).
  function typing(view) {
    const t = Object.assign(document.createElement('textarea'), { className: 'bstar-type' });
    t.setAttribute('aria-label', T('Type on the desktop', '在桌面上打字', '在桌面上打字'));
    t.autocapitalize = 'off';
    t.setAttribute('autocorrect', 'off');
    t.spellcheck = false;
    const FILL = '_'.repeat(64);
    let last = FILL;
    const reset = () => { t.value = last = FILL; };
    reset();
    t.addEventListener('input', () => {
      const now = t.value;
      let i = 0;
      while (i < last.length && i < now.length && last[i] === now[i]) i++;
      for (let k = last.length; k > i; k--) KINDS.desktop.send(view, 'Backspace', 8, false);
      for (const ch of now.slice(i)) {
        if (ch === '\n') KINDS.desktop.send(view, 'Enter', 13, false);
        else KINDS.desktop.send(view, ch, 0, false);
      }
      last = now;
      if (!t.composing && (now.length < 16 || now.length > 128)) reset();
    });
    t.addEventListener('focus', () => t.setSelectionRange(t.value.length, t.value.length));
    t.addEventListener('compositionstart', () => { t.composing = true; });
    t.addEventListener('compositionend', () => { t.composing = false; });
    t.addEventListener('keydown', e => {                // keys that change no text
      if (!e.isTrusted || !(e.key in NAMED) || e.key === 'Backspace' || e.key === 'Enter') return;
      e.preventDefault();
      KINDS.desktop.send(view, e.key, NAMED[e.key], e.ctrlKey);
    });
    view.append(t);
  }
  // with Ctrl held, the keyboard's next letter goes as Ctrl and that letter: iOS sends it as a
  // keydown, Android as text (beforeinput)
  function ctrlNext(e, ch) {
    const view = e.target.closest?.('[data-bstar-keys]');
    if (!ctrl || !view || !ch || ch.length !== 1 || e.target !== KINDS[view.dataset.bstarKeys].input(view)) return;
    const code = ch.toUpperCase().charCodeAt(0);
    if (code < 64 || code > 95) return;               // @ A-Z [ \ ] ^ _
    e.preventDefault();
    e.stopImmediatePropagation();
    KINDS[view.dataset.bstarKeys].send(view, ch, code, true);
    disarm();
  }
  document.addEventListener('keydown', e => { if (e.isTrusted) ctrlNext(e, e.key); }, true);
  document.addEventListener('beforeinput', e => ctrlNext(e, e.data), true);
  // Open WebUI's own row of keys under a terminal (custom.css draws it as ours); ours only without it
  const OWN_ROW = ':scope>div>button[aria-label="Interrupt"]';   // a selector: locale_labels.py
  function rows() {
    document.querySelectorAll('#controls-container .terminal-view').forEach(v => {
      if (v.querySelector(OWN_ROW)) v.querySelector(':scope>.bstar-keys')?.remove();
      else keys(v, 'terminal');
    });
    document.querySelectorAll('#controls-container [role=application][aria-label="Browser page"]')
      .forEach(s => { const v = s.closest('.flex-col'); if (v) keys(v, 'browser'); swipe(s); });
    document.querySelectorAll('#controls-container [aria-label=Desktop]')
      .forEach(d => keys(d.parentElement, 'desktop'));
  }

  // The Browser tab: its page comes over VNC, and noVNC reads one finger as a mouse (a drag
  // selects text, scrolling takes two fingers). Here a quick drag scrolls instead: wheel turns
  // where it started, one per frame, and a flick carries on and slows. A new touch is kept from
  // noVNC until it is known: a drag stays here; a tap, a hold (still about half a second: then a
  // drag selects, as before) or a second finger is handed on, starting with the touch it held
  // back. Its listeners capture, so they run before noVNC's on the canvas.
  function swipe(app) {
    if (app.dataset.bstarSwipe !== undefined) return;
    app.dataset.bstarSwipe = '';
    let held = null, tgt = null, mode = '', at = null, last = null, v = { x: 0, y: 0 };
    let owed = { x: 0, y: 0 }, frame = 0, glide = 0, wait = 0, handing = false;
    const send = () => {
      frame = 0;
      if (!tgt || (!owed.x && !owed.y)) return;
      tgt.dispatchEvent(new WheelEvent('wheel', { deltaX: owed.x, deltaY: owed.y, deltaMode: 0,
        clientX: at.x, clientY: at.y, bubbles: true, cancelable: true }));
      owed = { x: 0, y: 0 };
    };
    const scroll = (dx, dy) => { owed.x += dx; owed.y += dy; frame ||= requestAnimationFrame(send); };
    const handOn = () => {                           // noVNC gets the touch it was kept from
      clearTimeout(wait);
      mode = 'pass';
      if (!held) return;
      const e = held;
      held = null;
      handing = true;
      try { tgt.dispatchEvent(e); } finally { handing = false; }
    };
    const stop = e => { e.stopPropagation(); if (e.cancelable) e.preventDefault(); };
    app.addEventListener('touchstart', e => {
      if (handing) return;
      if (mode === 'pass') return;                   // noVNC's until every finger is up
      if (mode === 'drag') return stop(e);
      if (held) return handOn();                     // a second finger: noVNC's pinch and scroll
      if (e.touches.length !== 1) return;
      cancelAnimationFrame(glide);
      glide = 0;
      const t = e.touches[0];
      held = e;
      tgt = e.target;
      mode = 'wait';
      at = { x: t.clientX, y: t.clientY };
      last = { x: t.clientX, y: t.clientY, t: e.timeStamp };
      v = { x: 0, y: 0 };
      e.stopPropagation();
      wait = setTimeout(handOn, 450);
    }, { capture: true, passive: false });
    app.addEventListener('touchmove', e => {
      if (mode === 'pass' || !mode) return;
      const t = e.touches[0];
      if (mode === 'wait') {
        if (Math.hypot(t.clientX - at.x, t.clientY - at.y) < 8) return e.stopPropagation();
        clearTimeout(wait);
        held = null;
        mode = 'drag';
      }
      stop(e);
      const dx = last.x - t.clientX, dy = last.y - t.clientY, dt = Math.max(1, e.timeStamp - last.t);
      v = { x: 0.8 * dx / dt + 0.2 * v.x, y: 0.8 * dy / dt + 0.2 * v.y };    // px a ms
      last = { x: t.clientX, y: t.clientY, t: e.timeStamp };
      scroll(dx, dy);
    }, { capture: true, passive: false });
    const end = e => {
      if (mode === 'wait') {
        if (e.type === 'touchend') handOn();         // a tap: noVNC gets both ends of it
        else { clearTimeout(wait); held = null; mode = ''; e.stopPropagation(); }
      } else if (mode === 'drag') {
        stop(e);                                     // a drag is no click
        if (e.touches.length) return;
        mode = '';
        if (e.type !== 'touchend' || e.timeStamp - last.t > 80 || Math.hypot(v.x, v.y) < 0.3) return;
        let { x, y } = v, prev = performance.now();
        const step = now => {
          const dt = Math.min(64, now - prev);
          prev = now;
          const k = Math.pow(0.95, dt / 16);
          x *= k; y *= k;
          if (Math.hypot(x, y) < 0.03) { glide = 0; return; }
          scroll(x * dt, y * dt);
          glide = requestAnimationFrame(step);
        };
        glide = requestAnimationFrame(step);
      }
      if (mode === 'pass' && !e.touches.length) setTimeout(() => { if (!held) mode = ''; });
    };
    app.addEventListener('touchend', end, { capture: true, passive: false });
    app.addEventListener('touchcancel', end, { capture: true, passive: false });
  }

  /* ---- voice mode's centre ---- */
  // Open WebUI shows the model's picture there, a size larger at each of four microphone levels,
  // and three dots in its place while it thinks or speaks. Instead, an instrument (custom.css): the
  // picture as a disc, a ring that follows the microphone's level, and a dial a small square orbits,
  // the binary star: slowly while listening, fast while thinking, sending out rings while the model
  // speaks, still and red while muted. A model with an animated avatar of its own keeps it.
  const ORB = '<i class="bo-dial"></i><i class="bo-wave"></i><i class="bo-wave"></i><i class="bo-ring"></i>' +
    '<i class="bo-orbit"><b></b></i><i class="bo-pic"></i><span class="bo-name"></span>';
  let orbWatch = null;
  function orb() {
    const view = document.getElementById('chat-panel-voice-view');
    if (!view) { orbWatch?.disconnect(); orbWatch = null; return; }
    if (orbWatch?.view !== view) {
      orbWatch?.disconnect();
      orbWatch = new MutationObserver(() => drawOrb(view));
      orbWatch.view = view;
      orbWatch.observe(view, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'aria-label'] });
    }
    drawOrb(view);
  }
  function drawOrb(view) {
    const stage = view.querySelector('button[aria-label="Voice call"],button[aria-label="Stop speaking"]');
    if (!stage || stage.classList.contains('min-h-64')) return;      // the camera, or the model's own avatar
    let o = stage.querySelector(':scope>.bstar-orb');
    if (!o) {
      o = document.createElement('span');
      o.className = 'bstar-orb';
      o.setAttribute('aria-hidden', 'true');
      o.innerHTML = ORB;
      stage.append(o);
    }
    const pic = stage.querySelector(':scope>div[style*="background-image"]');
    const url = pic && pic.style.backgroundImage;
    if (url && o.dataset.pic !== url) { o.dataset.pic = url; o.querySelector('.bo-pic').style.backgroundImage = url; }
    const name = (document.getElementById('model-selector-model-button')?.textContent || '').trim();
    const tag = o.querySelector('.bo-name');
    if (tag.textContent !== name) tag.textContent = name;
    const size = pic ? pic.className : '';
    const lvl = /\bsize-52\b/.test(size) ? '3' : /\bsize-48\b/.test(size) ? '2' : /\bsize-44\b/.test(size) ? '1' : '0';
    const state = view.querySelector('button[aria-label=Unmute]') ? 'muted'
      : stage.matches('[aria-label="Stop speaking"]') ? 'speaking'
      : stage.querySelector(':scope>svg') ? 'thinking' : 'listening';
    if (o.dataset.state !== state) o.dataset.state = state;
    if (o.dataset.lvl !== lvl) o.dataset.lvl = lvl;
  }

  /* ---- Back closes what is open ---- */
  // Open WebUI opens the side panel, the split panel, its menus, dialogs and the picture viewer
  // without a step in the page's history, so Android's back gesture (or Safari's edge swipe) left
  // the chat instead of closing them. Each one open gets a step here: the same address and a copy
  // of the router's state, so SvelteKit sees no navigation. Back closes the topmost; closing one
  // by hand takes its step away again. Settings has a step of its own already (Open WebUI), so it
  // is left out. A step left behind by a page opened from a panel is skipped on the way back.
  const SIDE = () => {
    const s = PHONE.matches && document.getElementById('sidebar');
    return s && s.getBoundingClientRect().left > -1 ? s : null;
  };
  const PANEL = () => PHONE.matches ? document.querySelector('body>.modal[data-swipe-panel]') : null;
  const DIALOGS = () => [...document.querySelectorAll('body>.modal:not([data-swipe-panel])')]
    .filter(m => !m.querySelector('#' + NAV));
  const ACTIONS = () => document.querySelector('#bstar-actions,#bstar-voices');   // More's sheet, the voice sheet
  const layers = () => (ACTIONS() ? 1 : 0) + open().length + DIALOGS().length + (PANEL() ? 1 : 0) + (SIDE() ? 1 : 0);
  function closeTop() {
    const esc = () => document.body.dispatchEvent(new KeyboardEvent('keydown',
      { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true, cancelable: true }));
    const sheets = open();
    if (ACTIONS()) esc();                                        // More's sheet, the VPN sheet, the voice sheet
    else if (sheets.length) shut(sheets[sheets.length - 1]);
    else if (DIALOGS().length) esc();                            // Open WebUI closes its top dialog
    else if (PANEL()) PANEL().querySelector('button[aria-label="Hide tabs"]')?.click();
    else if (SIDE()) SIDE().querySelector('button[aria-label="Close Sidebar"]')?.click();
  }
  const INDEX = 'sveltekit:history';
  let pushed = 0, at = null, skip = 0, later = 0;
  function step() {
    later = 0;
    if (skip) return;                                  // a step back of ours is still on its way
    const s = history.state || {};
    if (pushed && s.bstar !== pushed) {
      if (s[INDEX] === at) history.replaceState({ ...s, bstar: pushed }, '');   // the router replaced our step
      else pushed = 0;                                 // a navigation went on top: those steps are stale
    }
    const n = layers();
    while (pushed < n) {
      at = (history.state || {})[INDEX];
      history.pushState({ ...history.state, bstar: ++pushed }, '');
    }
    if (n < pushed) { skip++; history.go(n - pushed); pushed = n; }
  }
  const schedule = () => { clearTimeout(later); later = setTimeout(step, 120); };
  addEventListener('popstate', e => {
    if (skip) { skip--; schedule(); return; }
    const to = (e.state && e.state.bstar) || 0;
    if (to < pushed) { pushed = to; closeTop(); }
    else if (to > pushed) {
      if (layers() >= to) pushed = to;                 // forward onto a step whose layer is open
      else { skip++; history.go(pushed - to); }        // a stale step: go on past it
    }
    schedule();
  });
  for (const type of ['click', 'touchend', 'keyup']) document.addEventListener(type, () => setTimeout(schedule, 300), { passive: true });

  /* ---- the + menu's Image and Video model ---- */
  // On a phone the chevron that opens a row's list of models is a framed button that names the
  // model (custom.css draws data-model there); the row's name, which turns the feature on and off,
  // drops it.
  function choosers() {
    for (const b of document.querySelectorAll('[aria-label="Choose image model"],[aria-label="Choose video model"]')) {
      const name = b.parentElement?.previousElementSibling?.querySelector('.truncate>span')?.textContent.trim();
      if (name && b.dataset.model !== name) b.dataset.model = name;
      else if (!name && b.dataset.model) delete b.dataset.model;
    }
  }

  let queued = false;
  const tidyAll = () => {
    queued = false;
    document.querySelectorAll('#messages-container .buttons').forEach(tidy);
    rows();
    settings();
    orb();
    choosers();
    schedule();
  };
  new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(tidyAll); } })
    .observe(document.documentElement, { childList: true, subtree: true });
})();
