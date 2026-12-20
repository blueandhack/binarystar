/* Binary Star on the chat page: the VPN badge. Open WebUI loads this file on every page
   (/static/loader.js; the image build puts it there). Bottom right, it says whether web search, page
   reading and code go out through NordVPN right now (gateway/compose.vpn.yaml), from the status
   route gateway/open-webui/vpn_status.py adds:

     ■ VPN · 3 EXITS · US    on: each tool leaves through its own tunnel (hover: which city each)
     ■ VPN OFF               red: the switch is off, the tools use the home connection
     ■ VPN DOWN              red: the switch is on but a tunnel isn't up; its tool is stopped
     ■ VPN · SWITCHING ON…   after an admin pressed the button, until the change has taken

   With the private exit (the owner's own WireGuard server, gateway/compose.private.yaml) it adds
   "+ PRIVATE" (■ VPN · 3 EXITS + PRIVATE · US), or turns red with "PRIVATE DOWN" while that tunnel
   is down: the sites on its list can't be reached then. The tooltip and the sheet say how many sites
   it carries, and an admin sees which.

   An admin also gets a button on the badge: TURN OFF (pressed twice: the first press asks CONFIRM
   OFF), or TURN ON. Switching restarts the tools (not this page) for 10-30 s; the badge says
   SWITCHING until the new state shows, and for at least 15 s, across a reload too: switching off is
   done in a second, and a TURN ON button in the same spot at once would catch a second press.

   Hidden when the box has no VPN or no one is signed in. Asks every 15 s while the tab is open,
   every 3 s while switching.

   On a phone (narrower than 768 px) it says less (■ VPN, ■ VPN OFF) and sits in the message box's
   top line, between the model's name and its chevron, so it covers nothing of the chat (the name
   gives way: custom.css). A finger can drag it anywhere: let go, and it moves to the nearer side
   of the screen at that height and stays there (localStorage); let go over the box's top line
   (marked while the badge is over it), and it docks there again. A tap still opens the sheet.
   With no message box on screen (while dictating, or on a page without one) it hides.

   On a touch screen, where nothing hovers, the badge is one tag that opens a sheet (styled with
   More's, in custom.css): the state, the city each tool leaves from, what it means and, for an
   admin, the switch, so TURN OFF no longer sits on every chat screen beside the message box. */
(() => {
  const RED = 'var(--bstar-red,#BC2408)';   // custom.css: the fault colour of the palette in use
  const TEXT = {
    off: ['VPN OFF', 'The VPN is off: web search, page reading and code use the home connection.'],
    down: ['VPN DOWN', 'The VPN is on but not connected'],
  };
  const TOOL = { search: 'Web search', 'page reading': 'Page reading', code: 'Code' };
  const place = e => [e.city, e.country === 'United States' ? 'US' : e.country].filter(Boolean).join(', ');
  const KEY = 'bstar-vpn-switching';       // sessionStorage: {want, at, until}, so a reload keeps it
  const SWITCH_MIN = 15 * 1000;            // say SWITCHING at least this long, so a quick second press can't switch back
  const SWITCH_MAX = 5 * 60 * 1000;        // stop saying SWITCHING after this; the state shows as it is
  const PHONE = matchMedia('(max-width: 767px)');
  const TOUCH = matchMedia('(pointer: coarse)');
  // The private exit, for the tooltip and the sheet: where it leaves, and the sites it carries.
  const pxWhere = x => x.up ? place(x) || 'connected' : 'down';
  const pxSites = x => `${x.sites} site${x.sites === 1 ? '' : 's'}` + (x.names && x.names.length ? ': ' + x.names.join(', ') : '');
  const pxNote = x => x.up
    ? `Listed sites go out through your own server instead (${pxSites(x)}); the models add one when it walls them off.`
    : `The private exit is down: its sites (${pxSites(x)}) can't be reached until it is back; they never fall back to NordVPN or the home connection.`;
  let el = null, label = null, btn = null, last = null, arm = 0, timer = null, sheet = null;

  function pending() {
    try {
      const p = JSON.parse(sessionStorage.getItem(KEY));
      if (p && p.until > Date.now()) return p;
    } catch (e) {}
    sessionStorage.removeItem(KEY);
    return null;
  }

  function badge() {
    if (el) return el;
    el = document.createElement('div');
    el.id = 'bstar-vpn';
    el.setAttribute('role', 'status');
    el.style.cssText = [
      'position:fixed', 'right:12px', 'bottom:10px', 'z-index:9999', 'display:none',
      'align-items:center', 'gap:6px', 'height:22px', 'padding:0 8px',
      'font:600 10.5px/1 var(--font-mono,ui-monospace,monospace)', 'letter-spacing:.09em',
      'text-transform:uppercase', 'white-space:nowrap', 'cursor:default',
      'background:var(--app-bg,#F2F1EC)', 'color:var(--app-fg,#111110)',
      'border:1px solid currentColor',
    ].join(';');
    el.innerHTML = '<span style="width:7px;height:7px;background:currentColor;flex:none"></span><span></span>';
    label = el.lastChild;
    btn = document.createElement('button');
    btn.type = 'button';
    btn.style.cssText = [
      'display:none', 'align-self:stretch', 'margin:0 -8px 0 4px', 'padding:0 8px', 'border:0',
      'border-left:1px solid currentColor', 'background:transparent', 'font:inherit',
      'letter-spacing:inherit', 'text-transform:inherit', 'cursor:pointer',
    ].join(';');
    btn.addEventListener('click', press);
    el.appendChild(btn);
    el.addEventListener('click', e => {
      if (Date.now() - dropped < 400) return;     // the end of a drag, not a tap
      if (TOUCH.matches && !btn.contains(e.target)) open();
    });
    el.addEventListener('touchstart', grab, { passive: true });
    el.addEventListener('touchmove', drag, { passive: false });
    el.addEventListener('touchend', drop);
    el.addEventListener('touchcancel', drop);
    el.addEventListener('keydown', e => {
      if (TOUCH.matches && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); open(); }
    });
    document.body.appendChild(el);
    return el;
  }

  function show(s) {
    if (s !== undefined) last = s;
    s = last;
    if (!s || s.state === 'none' || !TEXT[s.state] && s.state !== 'on') {
      if (el) el.style.display = 'none';
      document.documentElement.classList.remove('bstar-vpn-docked');
      close();
      return;
    }
    const b = badge(), p = pending(), on = s.state === 'on', exits = s.exits || [], px = s.private, pxBad = !!px && !px.up;
    const lands = [...new Set(exits.map(e => e.country === 'United States' ? 'US' : e.country).filter(Boolean))];
    const where = exits.map(e => `${TOOL[e.tool] || e.tool}: ${place(e) || 'connected'}`).join('\n');
    if (p) {
      label.textContent = PHONE.matches ? 'VPN …' : 'VPN · switching ' + p.want + '…';
      b.title = `Turning the VPN ${p.want}. Web search, page reading and code are back in 10-30 seconds; the chat keeps working.`;
      b.style.color = 'var(--app-fg,#111110)';
    } else {
      label.textContent = on ? (PHONE.matches ? 'VPN' : `VPN · ${exits.length} exits` + (px ? px.up ? ' + private' : '' : '')
                                 + (lands.length === 1 ? ' · ' + lands[0] : '') + (pxBad ? ' · private down' : ''))
                             : TEXT[s.state][0];
      const pxLines = px ? `\nPrivate exit: ${pxWhere(px)}\n\n${pxNote(px)}` : '';
      b.title = on ? `Each tool goes out through its own NordVPN server, and moves to a new one every 1-3 hours.\n\n${where}${pxLines}`
              : s.state === 'down' ? `The VPN is on, but ${(s.stopped || []).map(t => (TOOL[t] || t).toLowerCase()).join(', ') || 'a tunnel'} `
                  + `isn't connected: it is stopped until it is, and nothing goes out the home connection.`
                  + (where ? `\n\n${where}` : '') + pxLines
              : TEXT[s.state][1];
      const ok = on && !pxBad;
      b.style.color = ok ? 'var(--app-fg,#111110)' : RED;
      b.toggleAttribute('data-bstar-signal', !ok);   // the colour-blind aids underline it (custom.css)
    }
    // the button: admins only, and not while a switch is under way
    const want = s.state === 'off' ? 'on' : 'off', armed = want === 'off' && arm > Date.now();
    btn.style.display = s.admin && !p && !TOUCH.matches ? 'flex' : 'none';
    btn.style.alignItems = 'center';
    btn.dataset.want = want;
    btn.textContent = want === 'on' ? 'Turn on' : armed ? 'Confirm off' : 'Turn off';
    btn.style.color = armed ? RED : 'inherit';
    btn.title = want === 'on'
      ? 'Send web search, page reading and code through NordVPN again. They pause for 10-30 seconds; the chat keeps working.'
      : 'Let web search, page reading and code use the home connection. They pause for a few seconds; the chat keeps working.';
    b.style.display = 'flex';
    // on a touch screen the tag is a button that opens the sheet
    b.setAttribute('role', TOUCH.matches ? 'button' : 'status');
    b.style.cursor = TOUCH.matches ? 'pointer' : 'default';
    if (TOUCH.matches) { b.tabIndex = 0; b.setAttribute('aria-haspopup', 'dialog'); b.setAttribute('aria-label', label.textContent + ': details'); }
    else { b.removeAttribute('tabindex'); b.removeAttribute('aria-haspopup'); b.removeAttribute('aria-label'); }
    dock();
    fill();
  }

  // The sheet: what the badge's tooltips say, for a finger. It reads the same state, and redraws
  // when the state changes while it is open (a switch under way).
  function open() {
    if (sheet && sheet.isConnected) return;
    if (sheet) close();                 // touch.js took the frame for another sheet
    if (!last) return;
    document.getElementById('bstar-actions')?.remove();
    const root = document.createElement('div');
    root.id = 'bstar-actions';
    root.className = 'bstar-vpn-sheet';
    root.innerHTML = '<div class="ba-scrim"></div><section role="dialog" aria-modal="true" aria-label="VPN"></section>';
    sheet = root.querySelector('section');
    root.querySelector('.ba-scrim').addEventListener('click', close);
    document.addEventListener('keydown', onKey, true);
    // drag the sheet down to close it, as the page's other sheets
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
    fill();
  }
  function close() {
    if (!sheet) return;
    sheet.parentElement.remove();
    sheet = null;
    document.removeEventListener('keydown', onKey, true);
  }
  function onKey(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } }

  function fill() {
    if (sheet && !sheet.isConnected) close();
    if (!sheet) return;
    const s = last, p = pending(), on = s.state === 'on', exits = s.exits || [], px = s.private, pxBad = !!px && !px.up;
    const add = (tag, cls, text) => {
      const n = document.createElement(tag);
      if (cls) n.className = cls;
      if (text !== undefined) n.textContent = text;
      sheet.append(n);
      return n;
    };
    sheet.replaceChildren();
    add('h2', '', 'VPN');
    const state = add('p', 'bv-state' + ((on && !pxBad) || p ? '' : ' bv-red'));
    state.append(document.createElement('i'), p ? `Switching ${p.want}…`
      : on ? `On · ${exits.length} exits` + (px ? px.up ? ' + private' : ' · private down' : '') : s.state === 'down' ? 'Down' : 'Off');
    add('p', 'bv-note', p ? 'Web search, page reading and code are back in 10-30 seconds; the chat keeps working.'
      : on ? 'Web search, page reading and code each leave through their own NordVPN server, which changes every 1-3 hours.'
      : s.state === 'down' ? `${(s.stopped || []).map(t => TOOL[t] || t).join(', ') || 'A tunnel'} isn't connected: it is stopped until it is, and nothing goes out the home connection.`
      : TEXT.off[1]);
    const rows = exits.map(e => [TOOL[e.tool] || e.tool, place(e) || 'connected']);
    if (px && !p) rows.push(['Private exit', pxWhere(px)]);
    if (rows.length) {
      const dl = add('dl');
      for (const [k, v] of rows) {
        const d = document.createElement('div');
        d.append(Object.assign(document.createElement('dt'), { textContent: k }),
                 Object.assign(document.createElement('dd'), { textContent: v }));
        dl.append(d);
      }
    }
    if (px && !p) add('p', 'bv-note', pxNote(px));
    if (s.admin && !p) {
      const want = s.state === 'off' ? 'on' : 'off', armed = want === 'off' && arm > Date.now();
      const row = add('button', 'ba-row' + (armed ? ' bv-red' : ''));
      row.type = 'button';
      row.append(Object.assign(document.createElement('span'), {
        textContent: want === 'on' ? 'Turn the VPN on' : armed ? 'Tap again to turn it off' : 'Turn the VPN off' }));
      row.addEventListener('click', press);
      add('p', 'bv-note', btn.title);
    }
    const done = add('button', 'ba-cancel', 'Close');
    done.type = 'button';
    done.addEventListener('click', close);
  }

  // Where the badge sits. On a desktop: the bottom right corner. On a phone: in the message box's
  // top line, just before the model's chevron (html.bstar-vpn-docked and --bstar-vpn-w make the
  // model's name end before it), or where a finger last left it (SPOT: the side of the screen, and
  // the height as a share of the screen's), kept between the top bar and the message box. With no
  // message box on screen (Dictate hides it for its recording bar, whose OK button is in the bottom
  // corner; a page without one) the badge hides instead of covering whatever is there.
  const SPOT = 'bstar-vpn-spot';
  let held = null, dropped = 0;           // the finger dragging the badge; when the last drag ended
  const spot = () => { try { return JSON.parse(localStorage.getItem(SPOT)); } catch (e) { return null; } };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const boxOf = () => document.getElementById('message-input-container');
  const lineOf = box => box && box.querySelector('#model-selector-model-button');
  function docked(on, w) {
    el.classList.toggle('docked', on);
    document.documentElement.classList.toggle('bstar-vpn-docked', on);
    if (on) document.documentElement.style.setProperty('--bstar-vpn-w', w + 'px');
  }
  function dock() {
    if (!el || el.style.display === 'none' || held) return;
    const root = document.documentElement;
    if (!PHONE.matches) {
      docked(false);
      el.style.visibility = '';
      Object.assign(el.style, { top: 'auto', left: 'auto', bottom: '10px', right: '12px' });
      return;
    }
    const box = boxOf(), shown = !!(box && box.offsetHeight);
    el.style.visibility = shown ? '' : 'hidden';
    if (!shown) return;
    const s = spot(), line = !s && lineOf(box), b = box.getBoundingClientRect();
    if (line) {
      const r = line.getBoundingClientRect(), chev = line.querySelector('svg');
      const end = chev && chev.getBoundingClientRect().width ? chev.getBoundingClientRect().left - 6 : r.right - 28;
      docked(true, el.offsetWidth + 8);
      Object.assign(el.style, { bottom: 'auto', right: 'auto', top: Math.round(r.top) + 'px', left: Math.round(end - el.offsetWidth) + 'px' });
      return;
    }
    docked(false);
    const bar = document.querySelector('[data-main-chat-pane]>nav'), w = el.offsetWidth, h = el.offsetHeight;
    const lo = (bar ? bar.getBoundingClientRect().bottom : 0) + 8, hi = Math.max(lo, b.top - h - 8);
    const top = clamp(Math.round((s ? s.y : 1) * innerHeight), lo, hi);
    const left = s && s.side === 'left' ? 8 : innerWidth - w - 8;
    Object.assign(el.style, { bottom: 'auto', right: 'auto', top: top + 'px', left: left + 'px' });
  }

  // Dragging it (a phone). A finger that moves 8 px is a drag, not a tap; the page under it doesn't
  // scroll, and Open WebUI's swipes (the side panel) don't see it.
  const overLine = (x, y) => {
    const line = lineOf(boxOf());
    if (!line) return false;
    const r = line.getBoundingClientRect();
    return r.height > 0 && x >= r.left && x <= r.right && y >= r.top - 24 && y <= r.bottom + 12;
  };
  function grab(e) {
    if (!PHONE.matches || e.touches.length !== 1) return;
    e.stopPropagation();
    const t = e.touches[0], r = el.getBoundingClientRect();
    held = { x0: t.clientX, y0: t.clientY, dx: t.clientX - r.left, dy: t.clientY - r.top, on: false };
  }
  function drag(e) {
    if (!held) return;
    e.stopPropagation();
    const t = e.touches[0];
    if (!held.on) {
      if (Math.hypot(t.clientX - held.x0, t.clientY - held.y0) < 8) return;
      held.on = true;
      docked(false);
      el.classList.add('dragging');
      el.style.transition = 'none';
    }
    if (e.cancelable) e.preventDefault();
    Object.assign(el.style, { bottom: 'auto', right: 'auto',
      left: clamp(t.clientX - held.dx, 0, innerWidth - el.offsetWidth) + 'px',
      top: clamp(t.clientY - held.dy, 0, innerHeight - el.offsetHeight) + 'px' });
    document.documentElement.classList.toggle('bstar-vpn-drop', overLine(t.clientX, t.clientY));
  }
  function drop(e) {
    if (!held) return;
    const h = held;
    held = null;
    el.classList.remove('dragging');
    document.documentElement.classList.remove('bstar-vpn-drop');
    if (!h.on) return;                        // a tap: the click opens the sheet
    e.stopPropagation();
    dropped = Date.now();
    const t = e.changedTouches[0], r = el.getBoundingClientRect();
    if (overLine(t.clientX, t.clientY)) localStorage.removeItem(SPOT);
    else localStorage.setItem(SPOT, JSON.stringify({ side: r.left + r.width / 2 < innerWidth / 2 ? 'left' : 'right', y: +(r.top / innerHeight).toFixed(3) }));
    el.style.transition = 'left .18s cubic-bezier(.2,.8,.2,1),top .18s cubic-bezier(.2,.8,.2,1)';
    dock();
    setTimeout(() => { if (!held) el.style.transition = ''; }, 220);
  }
  setInterval(dock, 400);
  addEventListener('resize', dock);
  if (window.visualViewport) visualViewport.addEventListener('resize', dock);   // the keyboard
  PHONE.addEventListener('change', () => show());

  async function press() {
    const want = btn.dataset.want;      // the badge's button holds the state, also when the sheet asks
    if (want === 'off' && arm <= Date.now()) {    // turning off takes a second press within 4 s
      arm = Date.now() + 4000;
      setTimeout(() => show(), 4050);
      return show();
    }
    arm = 0;
    btn.disabled = true;
    try {
      const r = await fetch('/api/binarystar/vpn', {
        method: 'POST', cache: 'no-store', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ want }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'HTTP ' + r.status);
      sessionStorage.setItem(KEY, JSON.stringify({ want, at: Date.now(), until: Date.now() + SWITCH_MAX }));
      show();
      schedule();
    } catch (e) {
      show();
      btn.title = 'Could not switch: ' + e.message;
    } finally {
      btn.disabled = false;
    }
  }

  async function poll() {
    // Signed in by the page's cookie (Open WebUI keeps no token in localStorage); a 401 hides the badge.
    if (location.pathname.startsWith('/auth')) show(null);
    if (location.pathname.startsWith('/auth') || document.hidden) return schedule();
    try {
      const r = await fetch('/api/binarystar/vpn', { credentials: 'same-origin', cache: 'no-store' });
      if (r.ok) {
        const s = await r.json(), p = pending();
        if (p && s.state === p.want && Date.now() - (p.at || 0) > SWITCH_MIN) sessionStorage.removeItem(KEY);    // the switch has taken
        show(s);
      } else if (r.status === 401 || r.status === 403) {
        show(null);
      }
      // any other answer (a 502 while the page's server restarts): keep what the badge last said
    } catch (e) {
      // the chat page itself didn't answer (restarting): keep what the badge last said
    }
    schedule();
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(poll, pending() ? 3000 : 15000);
  }

  document.addEventListener('visibilitychange', () => document.hidden || poll());
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', poll);
  else poll();
})();
