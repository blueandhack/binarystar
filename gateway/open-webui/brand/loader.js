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
   admin, the switch, so TURN OFF no longer sits on every chat screen beside the message box.

   It holds still. It shows the last state this browser saw (localStorage, up to 30 minutes old)
   as the page opens, and the status route then confirms it, so it doesn't pop in seconds later
   and push the model's name aside. On a phone it is part of the message box's top line, after the
   model's chevron, so it moves with the box instead of chasing it. TURN OFF and CONFIRM OFF take
   the same width.

   It speaks the page's language: Simplified Chinese when Open WebUI is set to zh-CN, Traditional
   for zh-TW or zh-HK (Open WebUI's language: <html lang>), English otherwise; country names come
   from the browser's own (Intl.DisplayNames). */
(() => {
  const RED = 'var(--bstar-red,#BC2408)';   // custom.css: the fault colour of the palette in use
  const KEY = 'bstar-vpn-switching';       // sessionStorage: {want, at, until}, so a reload keeps it
  const LAST = 'bstar-vpn-last';           // localStorage: {s, at}, the last state, shown as the page opens
  const LAST_MAX = 30 * 60 * 1000;
  const SWITCH_MIN = 15 * 1000;            // say SWITCHING at least this long, so a quick second press can't switch back
  const SWITCH_MAX = 5 * 60 * 1000;        // stop saying SWITCHING after this; the state shows as it is
  const PHONE = matchMedia('(max-width: 767px)');
  const TOUCH = matchMedia('(pointer: coarse)');

  // The words, in the page's language. Each tool, state and sentence once per language; the
  // Traditional text uses the words Taiwan uses (網路, 伺服器, 連線).
  // Until Open WebUI has loaded its language the page says lang="en" (index.html), so the badge
  // reads the choice where Open WebUI keeps it (localStorage "locale", else the browser's), and
  // its first frame is already in the right language.
  const lang = () => {
    const set = document.documentElement.lang;
    let l = set && set !== 'en' ? set : null;
    try { l ||= localStorage.getItem('locale'); } catch (e) {}
    l = (l || navigator.language || '').toLowerCase();
    return l.startsWith('zh') ? (/(tw|hk|mo|hant)/.test(l) ? 'hant' : 'hans') : 'en';
  };
  const WORDS = {
    en: {
      tool: { search: 'Web search', 'page reading': 'Page reading', code: 'Code' },
      tools: 'web search, page reading and code', Tools: 'Web search, page reading and code',
      connected: 'connected', down: 'down', us: 'US',
      exits: n => `${n} exits`, plusPrivate: ' + private', privateDown: 'private down', privateExit: 'Private exit',
      off: 'VPN off', downLabel: 'VPN down', switching: w => `switching ${w}…`,
      sites: (n, names) => `${n} site${n === 1 ? '' : 's'}` + (names.length ? ': ' + names.join(', ') : ''),
      pxUp: x => `Listed sites go out through your own server instead (${x}); the models add one when it walls them off.`,
      pxDown: x => `The private exit is down: its sites (${x}) can't be reached until it is back; they never fall back to NordVPN or the home connection.`,
      offNote: 'The VPN is off: web search, page reading and code use the home connection.',
      onNote: 'Each tool goes out through its own NordVPN server, and moves to a new one every 1-3 hours.',
      onSheet: 'Web search, page reading and code each leave through their own NordVPN server, which changes every 1-3 hours.',
      downNote: list => `The VPN is on, but ${list || 'a tunnel'} isn't connected: it is stopped until it is, and nothing goes out the home connection.`,
      downSheet: list => `${list || 'A tunnel'} isn't connected: it is stopped until it is, and nothing goes out the home connection.`,
      listCase: t => t.toLowerCase(), join: a => a.join(', '),
      turning: w => `Turning the VPN ${w}. Web search, page reading and code are back in 10-30 seconds; the chat keeps working.`,
      back: 'Web search, page reading and code are back in 10-30 seconds; the chat keeps working.',
      turnOn: 'Turn on', turnOff: 'Turn off', confirmOff: 'Confirm off',
      onTip: 'Send web search, page reading and code through NordVPN again. They pause for 10-30 seconds; the chat keeps working.',
      offTip: 'Let web search, page reading and code use the home connection. They pause for a few seconds; the chat keeps working.',
      failed: m => 'Could not switch: ' + m, details: l => l + ': details',
      state: { on: 'On', down: 'Down', off: 'Off', switching: w => `Switching ${w}…` },
      sheetOn: 'Turn the VPN on', sheetOff: 'Turn the VPN off', sheetArmed: 'Tap again to turn it off', close: 'Close',
      want: w => w, sep: ' · ', place: (city, land) => [city, land].filter(Boolean).join(', '),
    },
    hans: {
      tool: { search: '网页搜索', 'page reading': '网页读取', code: '代码执行' },
      tools: '网页搜索、网页读取和代码执行', Tools: '网页搜索、网页读取和代码执行',
      connected: '已连接', down: '已断开', us: null,
      exits: n => `${n} 个出口`, plusPrivate: ' + 专属出口', privateDown: '专属出口已断开', privateExit: '专属出口',
      off: 'VPN 已关闭', downLabel: 'VPN 未连接', switching: w => `正在${w}…`,
      sites: (n, names) => `${n} 个网站` + (names.length ? '：' + names.join('、') : ''),
      pxUp: x => `列表中的网站改走你自己的服务器（${x}）；某个网站拦截 NordVPN 时，模型会把它加进列表。`,
      pxDown: x => `专属出口已断开：恢复之前无法访问它的网站（${x}）；这些网站不会改走 NordVPN 或家庭网络。`,
      offNote: 'VPN 已关闭：网页搜索、网页读取和代码执行使用家庭网络。',
      onNote: '每个工具各走一台 NordVPN 服务器，每 1–3 小时更换一次。',
      onSheet: '网页搜索、网页读取和代码执行各走一台 NordVPN 服务器，每 1–3 小时更换一次。',
      downNote: list => `VPN 已开启，但${list || '一条隧道'}未连接：连上之前会暂停，不会改走家庭网络。`,
      downSheet: list => `${list || '一条隧道'}未连接：连上之前会暂停，不会改走家庭网络。`,
      listCase: t => t, join: a => a.join('、'),
      turning: w => `正在${w} VPN。网页搜索、网页读取和代码执行将在 10–30 秒后恢复，聊天不受影响。`,
      back: '网页搜索、网页读取和代码执行将在 10–30 秒后恢复，聊天不受影响。',
      turnOn: '开启', turnOff: '关闭', confirmOff: '确认关闭',
      onTip: '让网页搜索、网页读取和代码执行重新走 NordVPN。它们会暂停 10–30 秒，聊天不受影响。',
      offTip: '让网页搜索、网页读取和代码执行改用家庭网络。它们会暂停几秒，聊天不受影响。',
      failed: m => '切换失败：' + m, details: l => l + '：详情',
      state: { on: '已开启', down: '未连接', off: '已关闭', switching: w => `正在${w}…` },
      sheetOn: '开启 VPN', sheetOff: '关闭 VPN', sheetArmed: '再点一次即关闭', close: '完成',
      want: w => w === 'on' ? '开启' : '关闭', sep: ' · ', place: (city, land) => [land, city].filter(Boolean).join(' '),
    },
    hant: {
      tool: { search: '網頁搜尋', 'page reading': '網頁讀取', code: '程式碼執行' },
      tools: '網頁搜尋、網頁讀取和程式碼執行', Tools: '網頁搜尋、網頁讀取和程式碼執行',
      connected: '已連線', down: '已中斷', us: null,
      exits: n => `${n} 個出口`, plusPrivate: ' + 專屬出口', privateDown: '專屬出口已中斷', privateExit: '專屬出口',
      off: 'VPN 已關閉', downLabel: 'VPN 未連線', switching: w => `正在${w}…`,
      sites: (n, names) => `${n} 個網站` + (names.length ? '：' + names.join('、') : ''),
      pxUp: x => `清單中的網站改走你自己的伺服器（${x}）；某個網站封鎖 NordVPN 時，模型會把它加進清單。`,
      pxDown: x => `專屬出口已中斷：恢復之前無法連上它的網站（${x}）；這些網站不會改走 NordVPN 或家用網路。`,
      offNote: 'VPN 已關閉：網頁搜尋、網頁讀取和程式碼執行使用家用網路。',
      onNote: '每個工具各走一台 NordVPN 伺服器，每 1–3 小時更換一次。',
      onSheet: '網頁搜尋、網頁讀取和程式碼執行各走一台 NordVPN 伺服器，每 1–3 小時更換一次。',
      downNote: list => `VPN 已開啟，但${list || '一條通道'}未連線：連上之前會暫停，不會改走家用網路。`,
      downSheet: list => `${list || '一條通道'}未連線：連上之前會暫停，不會改走家用網路。`,
      listCase: t => t, join: a => a.join('、'),
      turning: w => `正在${w} VPN。網頁搜尋、網頁讀取和程式碼執行將在 10–30 秒後恢復，聊天不受影響。`,
      back: '網頁搜尋、網頁讀取和程式碼執行將在 10–30 秒後恢復，聊天不受影響。',
      turnOn: '開啟', turnOff: '關閉', confirmOff: '確認關閉',
      onTip: '讓網頁搜尋、網頁讀取和程式碼執行重新走 NordVPN。它們會暫停 10–30 秒，聊天不受影響。',
      offTip: '讓網頁搜尋、網頁讀取和程式碼執行改用家用網路。它們會暫停幾秒，聊天不受影響。',
      failed: m => '切換失敗：' + m, details: l => l + '：詳情',
      state: { on: '已開啟', down: '未連線', off: '已關閉', switching: w => `正在${w}…` },
      sheetOn: '開啟 VPN', sheetOff: '關閉 VPN', sheetArmed: '再點一次即關閉', close: '完成',
      want: w => w === 'on' ? '開啟' : '關閉', sep: ' · ', place: (city, land) => [land, city].filter(Boolean).join(' '),
    },
  };
  const W = () => WORDS[lang()];

  // A country's name in the page's language: the status route gives English names, which the
  // browser's region names turn back into codes (once), and then into Chinese.
  let codes = null;
  function land(name) {
    if (!name) return '';
    const w = W(), l = lang();
    if (l === 'en') return name === 'United States' ? w.us : name;
    try {
      if (!codes) {
        codes = { 'Czech Republic': 'CZ', 'Bosnia and Herzegovina': 'BA', 'Hong Kong': 'HK', 'Taiwan': 'TW' };
        const en = new Intl.DisplayNames(['en'], { type: 'region' }), A = 65;
        for (let i = 0; i < 26; i++) for (let j = 0; j < 26; j++) {
          const c = String.fromCharCode(A + i, A + j);
          try { const n = en.of(c); if (n && n !== c) codes[n] ??= c; } catch (e) {}
        }
      }
      const code = codes[name];
      return code ? new Intl.DisplayNames([l === 'hant' ? 'zh-TW' : 'zh-CN'], { type: 'region' }).of(code) : name;
    } catch (e) { return name; }
  }
  const place = e => W().place(e.city, land(e.country));
  const tool = t => W().tool[t] || t;
  // The private exit, for the tooltip and the sheet: where it leaves, and the sites it carries.
  const pxWhere = x => x.up ? place(x) || W().connected : W().down;
  const pxSites = x => W().sites(x.sites, x.names || []);
  const pxNote = x => x.up ? W().pxUp(pxSites(x)) : W().pxDown(pxSites(x));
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
    // The button holds both of its words in one cell, the one not in use hidden, so it keeps the
    // wider one's width: TURN OFF becoming CONFIRM OFF doesn't move the badge's left edge.
    btn = document.createElement('button');
    btn.type = 'button';
    btn.style.cssText = [
      'display:none', 'align-self:stretch', 'margin:0 -8px 0 4px', 'padding:0 8px', 'border:0',
      'border-left:1px solid currentColor', 'background:transparent', 'font:inherit',
      'letter-spacing:inherit', 'text-transform:inherit', 'cursor:pointer',
    ].join(';');
    btn.innerHTML = '<span style="grid-area:1/1"></span><span style="grid-area:1/1"></span>';
    btn.addEventListener('click', press);
    el.appendChild(btn);
    el.addEventListener('click', e => {
      e.stopPropagation();                        // in the message box, a tap would also focus it (the keyboard)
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
    if (!s || s.state === 'none' || !['on', 'off', 'down'].includes(s.state)) {
      if (el) el.style.display = 'none';
      close();
      return;
    }
    const w = W(), zh = lang() !== 'en';
    const b = badge(), p = pending(), on = s.state === 'on', exits = s.exits || [], px = s.private, pxBad = !!px && !px.up;
    // Chinese reads at 12 px without the Latin capitals' wide tracking
    b.style.fontSize = zh ? '12px' : '10.5px';
    b.style.letterSpacing = zh ? '.02em' : '.09em';
    const lands = [...new Set(exits.map(e => land(e.country)).filter(Boolean))];
    const where = exits.map(e => `${tool(e.tool)}: ${place(e) || w.connected}`).join('\n').replace(/: /g, zh ? '：' : ': ');
    if (p) {
      label.textContent = PHONE.matches ? 'VPN …' : 'VPN · ' + w.switching(w.want(p.want));
      b.title = w.turning(w.want(p.want));
      b.style.color = 'var(--app-fg,#111110)';
    } else {
      label.textContent = on ? (PHONE.matches ? 'VPN' : 'VPN · ' + w.exits(exits.length) + (px && px.up ? w.plusPrivate : '')
                                 + (lands.length === 1 ? ' · ' + lands[0] : '') + (pxBad ? ' · ' + w.privateDown : ''))
                             : s.state === 'off' ? w.off : w.downLabel;
      const pxLines = px ? `\n${w.privateExit}${zh ? '：' : ': '}${pxWhere(px)}\n\n${pxNote(px)}` : '';
      const stopped = w.join((s.stopped || []).map(t => w.listCase(tool(t))));
      b.title = on ? `${w.onNote}\n\n${where}${pxLines}`
              : s.state === 'down' ? w.downNote(stopped) + (where ? `\n\n${where}` : '') + pxLines
              : w.offNote;
      const ok = on && !pxBad;
      b.style.color = ok ? 'var(--app-fg,#111110)' : RED;
      b.toggleAttribute('data-bstar-signal', !ok);   // the colour-blind aids underline it (custom.css)
    }
    // the button: admins only, and not while a switch is under way
    const want = s.state === 'off' ? 'on' : 'off', armed = want === 'off' && arm > Date.now();
    btn.style.display = s.admin && !p && !TOUCH.matches ? 'grid' : 'none';
    btn.style.alignItems = 'center';
    btn.dataset.want = want;
    const [first, second] = btn.children;
    first.textContent = want === 'on' ? w.turnOn : w.turnOff;
    second.textContent = want === 'on' ? '' : w.confirmOff;
    first.style.visibility = armed ? 'hidden' : '';
    second.style.visibility = armed ? '' : 'hidden';
    btn.style.color = armed ? RED : 'inherit';
    btn.title = want === 'on' ? w.onTip : w.offTip;
    b.style.display = 'flex';
    // on a touch screen the tag is a button that opens the sheet
    b.setAttribute('role', TOUCH.matches ? 'button' : 'status');
    b.style.cursor = TOUCH.matches ? 'pointer' : 'default';
    if (TOUCH.matches) { b.tabIndex = 0; b.setAttribute('aria-haspopup', 'dialog'); b.setAttribute('aria-label', w.details(label.textContent)); }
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
    const w = W();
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
    state.append(document.createElement('i'), p ? w.state.switching(w.want(p.want))
      : on ? `${w.state.on} · ${w.exits(exits.length)}` + (px ? px.up ? w.plusPrivate : ' · ' + w.privateDown : '')
      : s.state === 'down' ? w.state.down : w.state.off);
    add('p', 'bv-note', p ? w.back
      : on ? w.onSheet
      : s.state === 'down' ? w.downSheet(w.join((s.stopped || []).map(tool)))
      : w.offNote);
    const rows = exits.map(e => [tool(e.tool), place(e) || w.connected]);
    if (px && !p) rows.push([w.privateExit, pxWhere(px)]);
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
        textContent: want === 'on' ? w.sheetOn : armed ? w.sheetArmed : w.sheetOff }));
      row.addEventListener('click', press);
      add('p', 'bv-note', btn.title);
    }
    const done = add('button', 'ba-cancel', w.close);
    done.type = 'button';
    done.addEventListener('click', close);
  }

  // Where the badge sits. On a desktop: the bottom right corner. On a phone: in the message box's
  // top line, after the model's chevron, as part of that line (the model's name gives way to it),
  // so it moves with the box as the keyboard opens and the text grows; or where a finger last left
  // it (SPOT: the side of the screen, and the height as a share of the screen's), kept between the
  // top bar and the message box. With no message box on screen (Dictate hides it for its recording
  // bar, whose OK button is in the bottom corner; a page without one) the badge hides instead of
  // covering whatever is there.
  const SPOT = 'bstar-vpn-spot';
  let held = null, dropped = 0;           // the finger dragging the badge; when the last drag ended
  const spot = () => { try { return JSON.parse(localStorage.getItem(SPOT)); } catch (e) { return null; } };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const boxOf = () => document.getElementById('message-input-container');
  const lineOf = box => box && box.querySelector('#model-selector-model-button');
  // the line's own box (custom.css makes it the box's 44 px top line); the badge goes at its end
  const holderOf = box => box && box.querySelector('.max-w-\\[10rem\\]:has(#model-selector-model-button)');
  function float(on) {
    // out of the line, a tag over the page: in <body>, so no parent's layout holds it
    if (on && el.parentElement !== document.body) document.body.appendChild(el);
    el.classList.toggle('docked', !on);
    el.style.position = on ? 'fixed' : 'relative';
    el.style.flex = on ? '' : 'none';
    if (!on) Object.assign(el.style, { top: 'auto', left: 'auto', bottom: 'auto', right: 'auto' });
  }
  function dock() {
    if (!el || el.style.display === 'none' || held) return;
    if (!PHONE.matches) {
      float(true);
      el.style.visibility = '';
      Object.assign(el.style, { top: 'auto', left: 'auto', bottom: '10px', right: '12px' });
      return;
    }
    const box = boxOf(), shown = !!(box && box.offsetHeight);
    if (!shown) {
      if (el.parentElement !== document.body) float(true);
      el.style.visibility = 'hidden';
      return;
    }
    el.style.visibility = '';
    const s = spot(), holder = !s && holderOf(box);
    if (holder) {
      if (el.parentElement !== holder) { holder.appendChild(el); float(false); }
      return;
    }
    float(true);
    const bar = document.querySelector('[data-main-chat-pane]>nav'), w = el.offsetWidth, h = el.offsetHeight;
    const b = box.getBoundingClientRect();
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
      const r = el.getBoundingClientRect();
      float(true);
      Object.assign(el.style, { left: r.left + 'px', top: r.top + 'px' });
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
  // Docked, the line carries it; the page is watched only to put it back if Open WebUI redraws
  // the line, and to follow the box while it floats.
  let queued = false;
  const soon = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; dock(); }); } };
  new MutationObserver(soon).observe(document.body, { childList: true, subtree: true });
  new MutationObserver(() => show()).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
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
      btn.title = W().failed(e.message);
    } finally {
      btn.disabled = false;
    }
  }

  async function poll() {
    // Signed in by the page's cookie (Open WebUI keeps no token in localStorage); a 401 hides the badge.
    if (location.pathname.startsWith('/auth')) { localStorage.removeItem(LAST); show(null); }
    if (location.pathname.startsWith('/auth') || document.hidden) return schedule();
    try {
      const r = await fetch('/api/binarystar/vpn', { credentials: 'same-origin', cache: 'no-store' });
      if (r.ok) {
        const s = await r.json(), p = pending();
        if (p && s.state === p.want && Date.now() - (p.at || 0) > SWITCH_MIN) sessionStorage.removeItem(KEY);    // the switch has taken
        try { localStorage.setItem(LAST, JSON.stringify({ s, at: Date.now() })); } catch (e) {}
        show(s);
      } else if (r.status === 401 || r.status === 403) {
        localStorage.removeItem(LAST);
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
  // As the page opens: the state this browser last saw, until the route answers (a server checks
  // any switch an admin presses, so a stale admin flag can't do anything).
  try {
    const c = JSON.parse(localStorage.getItem(LAST));
    if (c && c.s && Date.now() - c.at < LAST_MAX && !location.pathname.startsWith('/auth')) show(c.s);
  } catch (e) {}
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', poll);
  else poll();
})();
