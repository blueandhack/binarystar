/* Binary Star on the chat page: the VPN badge. Open WebUI loads this file on every page
   (/static/loader.js; the image build puts it there). Bottom right, it says whether web search, page
   reading and code go out through NordVPN right now (gateway/compose.vpn.yaml), from the status
   route gateway/open-webui/vpn_status.py adds:

     ■ VPN · 3 EXITS · US    on: each tool leaves through its own tunnel (hover: which city each)
     ■ VPN OFF               red: the switch is off, the tools use the home connection
     ■ VPN DOWN              red: the switch is on but a tunnel isn't up; its tool is stopped
     ■ VPN · SWITCHING ON…   after an admin pressed the button, until the change has taken

   An admin also gets a button on the badge: TURN OFF (pressed twice: the first press asks CONFIRM
   OFF), or TURN ON. Switching restarts the tools (not this page) for 10-30 s; the badge says
   SWITCHING until the new state shows, and for at least 15 s, across a reload too: switching off is
   done in a second, and a TURN ON button in the same spot at once would catch a second press.

   Hidden when the box has no VPN or no one is signed in. Asks every 15 s while the tab is open,
   every 3 s while switching.

   On a phone (narrower than 768 px) it says less (■ VPN, ■ VPN OFF), and when the message box is
   at the bottom of the screen it sits on the box's top edge instead of over its send button; with
   no message box on screen (while dictating, or on a page without one) it hides.

   On a touch screen, where nothing hovers, the badge is one tag that opens a sheet (styled with
   More's, in custom.css): the state, the city each tool leaves from, what it means and, for an
   admin, the switch, so TURN OFF no longer sits on every chat screen beside the message box. */
(() => {
  const RED = '#D3241A';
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
    el.addEventListener('click', e => { if (TOUCH.matches && !btn.contains(e.target)) open(); });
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
      close();
      return;
    }
    const b = badge(), p = pending(), on = s.state === 'on', exits = s.exits || [];
    const lands = [...new Set(exits.map(e => e.country === 'United States' ? 'US' : e.country).filter(Boolean))];
    const where = exits.map(e => `${TOOL[e.tool] || e.tool}: ${place(e) || 'connected'}`).join('\n');
    if (p) {
      label.textContent = PHONE.matches ? 'VPN …' : 'VPN · switching ' + p.want + '…';
      b.title = `Turning the VPN ${p.want}. Web search, page reading and code are back in 10-30 seconds; the chat keeps working.`;
      b.style.color = 'var(--app-fg,#111110)';
    } else {
      label.textContent = on ? (PHONE.matches ? 'VPN' : `VPN · ${exits.length} exits` + (lands.length === 1 ? ' · ' + lands[0] : ''))
                             : TEXT[s.state][0];
      b.title = on ? `Each tool goes out through its own NordVPN server, and moves to a new one every 1-3 hours.\n\n${where}`
              : s.state === 'down' ? `The VPN is on, but ${(s.stopped || []).map(t => (TOOL[t] || t).toLowerCase()).join(', ') || 'a tunnel'} `
                  + `isn't connected: it is stopped until it is, and nothing goes out the home connection.`
                  + (where ? `\n\n${where}` : '')
              : TEXT[s.state][1];
      b.style.color = on ? 'var(--app-fg,#111110)' : RED;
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
    const s = last, p = pending(), on = s.state === 'on', exits = s.exits || [];
    const add = (tag, cls, text) => {
      const n = document.createElement(tag);
      if (cls) n.className = cls;
      if (text !== undefined) n.textContent = text;
      sheet.append(n);
      return n;
    };
    sheet.replaceChildren();
    add('h2', '', 'VPN');
    const state = add('p', 'bv-state' + (on || p ? '' : ' bv-red'));
    state.append(document.createElement('i'), p ? `Switching ${p.want}…` : on ? `On · ${exits.length} exits` : s.state === 'down' ? 'Down' : 'Off');
    add('p', 'bv-note', p ? 'Web search, page reading and code are back in 10-30 seconds; the chat keeps working.'
      : on ? 'Web search, page reading and code each leave through their own NordVPN server, which changes every 1-3 hours.'
      : s.state === 'down' ? `${(s.stopped || []).map(t => TOOL[t] || t).join(', ') || 'A tunnel'} isn't connected: it is stopped until it is, and nothing goes out the home connection.`
      : TEXT.off[1]);
    if (exits.length) {
      const dl = add('dl');
      for (const e of exits) {
        const d = document.createElement('div');
        d.append(Object.assign(document.createElement('dt'), { textContent: TOOL[e.tool] || e.tool }),
                 Object.assign(document.createElement('dd'), { textContent: place(e) || 'connected' }));
        dl.append(d);
      }
    }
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

  // On a phone, keep clear of the message box: if it reaches the bottom corner, sit on its top edge.
  // With no message box on screen (Dictate hides it for its recording bar, whose OK button is in
  // that corner; a page without one) the badge hides instead of covering whatever is there.
  function dock() {
    if (!el || el.style.display === 'none') return;
    let bottom = 10, right = 12;
    const box = PHONE.matches && document.getElementById('message-input-container');
    el.style.visibility = PHONE.matches && !(box && box.offsetHeight) ? 'hidden' : '';
    if (box) {
      const r = box.getBoundingClientRect(), top = innerHeight - 10 - el.offsetHeight;
      if (r.height && r.bottom > top && r.top < innerHeight - 10) {
        bottom = Math.round(innerHeight - r.top) - 1;
        right = Math.max(0, Math.round(innerWidth - r.right));
      }
    }
    el.style.bottom = bottom + 'px';
    el.style.right = right + 'px';
  }
  setInterval(dock, 400);
  addEventListener('resize', dock);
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
        method: 'POST', cache: 'no-store',
        headers: { Authorization: 'Bearer ' + localStorage.getItem('token'), 'Content-Type': 'application/json' },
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
    const token = localStorage.getItem('token');
    if (!token) show(null);
    if (!token || document.hidden) return schedule();
    try {
      const r = await fetch('/api/binarystar/vpn', { headers: { Authorization: 'Bearer ' + token }, cache: 'no-store' });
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
