/* Binary Star on the chat page: the parts that make it behave like an app on a phone or tablet.
   The image build loads this from index.html (gateway/compose.yaml), after loader.js.

   - Pull to refresh. Open WebUI's page never scrolls itself (each pane scrolls inside it), so the
     browser's own pull-to-refresh never fires, and an app opened from the home screen has no reload
     button at all. Pull down where the pane under your finger is already at its top: a strip in
     the hub's style follows the finger, its meter fills, and letting go past the mark reloads.
   - The status bar and browser chrome in the page's own paper or carbon. Open WebUI writes
     #ffffff / #121212 into <meta name=theme-color> whenever it applies a theme; this puts back the
     colour the page is really drawn in (custom.css, or the user's own under Settings > Colors).
   - Taps that answer at once: iOS only shows :active (custom.css) once a page listens for touches.
   - Menus as bottom sheets on a phone (custom.css places them): a dimmed scrim behind an open
     sheet, which closes it when tapped, and a sheet follows a finger dragging it down and closes
     when let go far enough down (or flicked). */
(() => {
  const PAPER = { light: '#F2F1EC', dark: '#151513' };    // custom.css --app-bg
  const root = document.documentElement;

  /* ---- theme colour ---- */
  const meta = () => document.querySelector('meta[name="theme-color"]');
  function tint() {
    const m = meta();
    if (!m) return;
    const want = root.style.getPropertyValue('--app-bg').trim()      // the user's own colours win
      || PAPER[root.classList.contains('dark') ? 'dark' : 'light'];
    if (m.getAttribute('content') !== want) m.setAttribute('content', want);
  }
  tint();
  new MutationObserver(tint).observe(root, { attributes: true, attributeFilter: ['class', 'style'] });
  if (meta()) new MutationObserver(tint).observe(meta(), { attributes: true, attributeFilter: ['content'] });

  if (!matchMedia('(pointer: coarse)').matches) return;
  document.addEventListener('touchstart', () => {}, { passive: true });

  /* ---- pull to refresh ---- */
  const MARK = 72;          // px of (damped) pull that arms the reload
  const MAX = 110;
  const SHEET = 'body>[data-dropdown],body>div:has(>* #model-selector-list)';    // custom.css
  const SKIP = 'input,textarea,select,[contenteditable="true"],.ProseMirror,[role=dialog],[role=menu],[role=listbox],canvas,video,.cm-editor,#bstar-vpn,#bstar-scrim,' + SHEET;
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
    draw(pull, armed ? 'Release to refresh' : 'Pull to refresh', armed);
  }, { passive: false });

  function end() {
    if (state !== 'pulling') { if (state === 'maybe') state = 'idle'; return; }
    if (pull >= MARK) {
      state = 'done';
      draw(MARK, 'Refreshing', true);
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
})();
