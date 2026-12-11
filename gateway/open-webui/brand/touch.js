/* Binary Star on the chat page: the parts that make it behave like an app on a phone or tablet.
   The image build loads this from index.html (gateway/compose.yaml), after loader.js.

   - Pull to refresh. Open WebUI's page never scrolls itself (each pane scrolls inside it), so the
     browser's own pull-to-refresh never fires, and an app opened from the home screen has no reload
     button at all. Pull down where the pane under your finger is already at its top: a strip in
     the hub's style follows the finger, its meter fills, and letting go past the mark reloads.
   - The status bar and browser chrome in the page's own paper or carbon. Open WebUI writes
     #ffffff / #121212 into <meta name=theme-color> whenever it applies a theme; this puts back the
     colour the page is really drawn in (custom.css, or the user's own under Settings > Colors).
   - Taps that answer at once: iOS only shows :active (custom.css) once a page listens for touches. */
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
  const SKIP = 'input,textarea,select,[contenteditable="true"],.ProseMirror,[role=dialog],[role=menu],[role=listbox],canvas,video,.cm-editor,#bstar-vpn';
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
})();
