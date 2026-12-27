/* Binary Star on the chat page: the assistant's notifications on this device, and this account's Gmail,
   under Settings > Preferences. Every account has its own assistant: its own Gmail, notifications and
   brief, which no other account sees.

   On an iPhone, a link in another app's notification opens Safari, never the app on the Home
   Screen. A notification the chat page's own app takes opens the app. So this switch subscribes the
   device to web push: the browser asks its push service (Apple's, Google's, Mozilla's) for an
   address, Open WebUI passes it to the assistant (gateway/open-webui/webpush.py, then
   gateway/assistant/push.py), and the assistant's pushes go there encrypted for this device; sw.js shows
   them and opens the app on a tap. An iPhone or iPad offers it only in the app added to the Home
   Screen, and asks for permission only after a tap, here.

   Gmail: Connect sends this account to Google's sign-in (gateway/open-webui/webpush.py), which comes back
   to the chat page's /gmail-callback; Disconnect revokes it at Google. Add drafts is Connect again, when
   an older Connect (or an unticked box at Google) left it read-only.

   Loaded from index.html after the other brand scripts (the image build in gateway/compose.yaml). */
(() => {
  const IOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const STANDALONE = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
  const CAN = isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  // Binary Star's words in the page's language (lang.js). An error's own text (from the browser, the
  // assistant or Google) stays as it came, after a translated start.
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);
  const COULD_NOT = () => T('Could not: ', '没能完成：', '沒能完成：');

  const style = document.createElement('style');
  style.textContent = `
#bstar-push{display:grid;gap:6px;margin:14px 0 12px}
#bstar-push .bp-row{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:28px}
#bstar-push .bp-label{font-size:12px}
#bstar-push p{margin:-2px 0 0;font-size:11px;color:var(--bstar-mute)}
#bstar-push p.bp-said{color:inherit}
#bstar-push p.bp-said.bp-bad{color:var(--bstar-red)}
#bstar-push .bp-switch{position:relative;flex:none;width:28px;height:16px;padding:0;border:1px solid var(--app-fg);background:transparent;cursor:pointer}
#bstar-push .bp-switch>span{position:absolute;top:2px;left:2px;width:10px;height:10px;background:var(--app-fg)}
#bstar-push .bp-switch[aria-checked=true]{background:var(--app-fg)}
#bstar-push .bp-switch[aria-checked=true]>span{left:14px;background:var(--app-bg)}
#bstar-push button:disabled{opacity:.4;cursor:default}
#bstar-push .bp-test{justify-self:start;padding:4px 10px;border:1px solid var(--app-fg);background:transparent;color:inherit;cursor:pointer;
 font:600 10.5px/1.4 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-push .bp-test:hover:not(:disabled){background:var(--app-fg);color:var(--app-bg)}
#bstar-push .bp-gm{display:grid;gap:6px;margin-top:10px}
#bstar-push .bp-bk-list{display:grid;gap:4px}
#bstar-push .bp-bk{flex-wrap:wrap}
#bstar-push .bp-bk .bp-label{flex:1 1 170px;min-width:0;overflow-wrap:anywhere}
#bstar-push .bp-bk-bad,#bstar-push p.bp-bk-why.bp-bad{color:var(--bstar-red)}
#bstar-push p.bp-gm-why.bp-bad,#bstar-push p.bp-home-why.bp-bad{color:var(--bstar-red)}
#bstar-push .bp-home-in{flex:1;min-width:0;padding:4px 8px;border:1px solid var(--app-fg);background:transparent;color:inherit;font:12px/1.4 inherit}
#bstar-push .bp-home-list{display:grid;border:1px solid var(--app-fg);margin-top:-2px}
#bstar-push .bp-home-list[hidden]{display:none}
#bstar-push .bp-home-list button{text-align:left;padding:6px 8px;border:0;border-top:1px solid color-mix(in srgb,var(--app-fg) 25%,transparent);
 background:transparent;color:inherit;font:12px/1.4 inherit;white-space:normal;overflow-wrap:anywhere;cursor:pointer}
#bstar-push .bp-home-list button:first-child{border-top:0}
#bstar-push .bp-home-list button[aria-selected=true],#bstar-push .bp-home-list button:hover{background:var(--app-fg);color:var(--app-bg)}
@media (pointer:coarse){#bstar-push .bp-home-in{font-size:16px;min-height:44px}#bstar-push .bp-home-list button{min-height:44px}}
@media (pointer:coarse){#bstar-push .bp-test{min-height:44px}}`;
  document.head.append(style);

  let state = null;     // the server's answer: {admin, key, devices} or {error}
  let sub = null;       // this device's subscription, when it has one for the assistant's current key
  let old = null;       // one for an earlier key (the assistant volume was made anew): cleared first
  let reg = null, appKey = null;   // ready before a tap, so the tap goes straight to subscribe()
  let on = false, busy = false, said = '', bad = false, loading = false, switchLook = null;
  let seen = null;      // the Preferences tab this has looked at: asked once each time it opens
  let gm = null;        // this account's Gmail: {client, connected, account, drafts, error, busy} or {failed}
  let home = null;      // this account's home: {home, units, said} or {failed}
  let homeBusy = false, homeSaid = '', homeBad = false;
  let picks = [], pickAt = -1, pickTimer = 0, pickAsked = '';   // address suggestions under the Home field
  let bk = null, bkBusy = false, bkSaid = '', bkSure = '', bkSureAt = 0;   // this account's banks; the one Remove was tapped for once
  let gmBusy = false, gmSure = 0;   // gmSure: when Disconnect was tapped once (a second tap within 6 s does it)

  async function api(path, body) {
    const r = await fetch('/api/binarystar/push' + path, body
      ? { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : { credentials: 'same-origin', cache: 'no-store' });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status);
    return j;
  }
  const bytes = k => Uint8Array.from(atob(k.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - k.length % 4) % 4)), c => c.charCodeAt(0));
  const same = (a, b) => !!a && !!b && a.byteLength === b.byteLength && new Uint8Array(a).every((v, i) => v === b[i]);
  async function id(endpoint) {
    const h = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(endpoint)));
    return [...h].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 16);
  }
  function label() {
    const ua = navigator.userAgent;
    const kind = /iPad/.test(ua) || (IOS && !/iPhone/.test(ua)) ? 'iPad' : /iPhone/.test(ua) ? 'iPhone' : /Android/.test(ua) ? 'Android'
      : /Mac/.test(ua) ? 'Mac' : /Windows/.test(ua) ? 'Windows' : 'Linux';
    return kind + (STANDALONE ? ' app' : ' browser');
  }
  async function loadBanks() {
    try {
      const r = await fetch('/api/binarystar/banks', { credentials: 'same-origin', cache: 'no-store' });
      bk = r.ok ? await r.json() : { failed: 'HTTP ' + r.status };
    } catch (e) { bk = { failed: e.message }; }
  }
  // Connect, Sign in and Change accounts open Plaid's page (gateway/open-webui/banks.py), which comes back to /bank-callback;
  // Remove (tap twice) deletes the bank at Plaid and on pollux.
  async function bank(want, id = '') {
    if (bkBusy) return;
    if (want === 'disconnect' && !(bkSure === id && Date.now() - bkSureAt < 6000)) { bkSure = id; bkSureAt = Date.now(); drawBanks(); setTimeout(drawBanks, 6100); return; }
    bkBusy = true; bkSaid = ''; bkSure = ''; drawBanks();
    try {
      const r = await fetch('/api/binarystar/banks/' + want, { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bank: id }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'HTTP ' + r.status);
      if (j.url) { location.assign(j.url); return; }
      await loadBanks();
    } catch (e) { bkSaid = COULD_NOT() + e.message; }
    bkBusy = false; drawBanks();
  }
  function banksText() {
    if (!bk) return '';
    if (bk.failed) return T('Can\'t reach the chat page\'s bank settings: ', '连不上聊天页的银行设置：', '連不上聊天頁的銀行設定：') + bk.failed;
    if (!bk.client) return T('Not set up on pollux yet: an admin runs make plaid-client once.', 'pollux 上还没设置：需要管理员运行一次 make plaid-client。', 'pollux 上還沒設定：需要管理員執行一次 make plaid-client。');
    const what = T('Your Assistant sees balances and transactions, and can\'t move money. You sign in on Plaid\'s or the bank\'s page.',
      '你的助理能看到余额和交易，但不能动用资金。登录在 Plaid 或银行的页面上进行。', '你的助理能看到餘額和交易，但不能動用資金。登入在 Plaid 或銀行的頁面上進行。');
    if (bk.test) return T('Test mode: only Plaid\'s made-up banks (user_good, pass_good). Never type a real bank password now. ',
      '测试模式：只有 Plaid 的虚拟银行（user_good、pass_good）。现在不要输入真实的银行密码。', '測試模式：只有 Plaid 的虛擬銀行（user_good、pass_good）。現在不要輸入真實的銀行密碼。') + what;
    return what + ' ' + T(`${bk.made} of ${bk.limit} connections used by everyone here; removing a bank doesn't give one back.`,
      `这里所有人共用 ${bk.limit} 个连接，已用 ${bk.made} 个；移除银行不会退还。`, `這裡所有人共用 ${bk.limit} 個連結，已用 ${bk.made} 個；移除銀行不會退還。`);
  }
  function drawBanks() {
    const box = document.getElementById('bstar-push');
    if (!box) return;
    const why = box.querySelector('.bp-bk-why');
    why.textContent = banksText();
    why.classList.toggle('bp-bad', !!(bk && bk.failed));
    const list = box.querySelector('.bp-bk-list');
    list.replaceChildren(...((bk && bk.banks) || []).map(b => {
      const row = document.createElement('div'), name = document.createElement('span');
      row.className = 'bp-row bp-bk';
      name.className = 'bp-label' + (b.error ? ' bp-bk-bad' : '');
      name.textContent = b.name + ' · ' + (b.repair ? T('sign in again', '需要重新登录', '需要重新登入') : b.error || T(`${b.accounts} account${b.accounts === 1 ? '' : 's'}`, `${b.accounts} 个账户`, `${b.accounts} 個帳戶`));
      row.append(name);
      const button = (text, want) => {
        const x = document.createElement('button');
        x.type = 'button'; x.className = 'bp-test'; x.textContent = text; x.disabled = bkBusy;
        x.addEventListener('click', () => bank(want, b.id));
        row.append(x);
      };
      if (b.repair) button(T('Sign in', '登录', '登入'), 'repair');
      else button(T('Change accounts', '更改账户', '變更帳戶'), 'accounts');
      button(bkSure === b.id && Date.now() - bkSureAt < 6000 ? T('Tap again to remove', '再点一次移除', '再點一次移除') : T('Remove', '移除', '移除'), 'disconnect');
      return row;
    }));
    const add = box.querySelector('.bp-bk-btn');
    add.hidden = !(bk && bk.client);
    add.disabled = bkBusy || !!(bk && bk.limit && bk.made >= bk.limit);
    const s = box.querySelector('.bp-bk-said');
    s.textContent = bkBusy ? T('Working…', '处理中…', '處理中…') : bkSaid;
    s.hidden = !s.textContent;
    s.classList.toggle('bp-bad', !bkBusy);
  }
  async function loadGmail() {
    try {
      const r = await fetch('/api/binarystar/gmail', { credentials: 'same-origin', cache: 'no-store' });
      gm = r.ok ? await r.json() : { failed: 'HTTP ' + r.status };
    } catch (e) { gm = { failed: e.message }; }
  }
  // The card's first button connects (Connect, Add drafts, Add calendar, Add Drive: each is Google's sign-in again);
  // the second, while connected, disconnects (tap twice).
  async function gmail(want) {
    if (gmBusy || !gm || gm.failed) return;
    if (want === 'disconnect' && Date.now() - gmSure > 6000) { gmSure = Date.now(); draw(); setTimeout(draw, 6100); return; }
    gmBusy = true; gmSure = 0; draw();
    try {
      const r = await fetch('/api/binarystar/gmail/' + want, { method: 'POST', credentials: 'same-origin', cache: 'no-store' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status);
      if (want === 'connect') { location.assign(j.url); return; }
      for (let i = 0; i < 20; i++) { await new Promise(ok => setTimeout(ok, 1000)); await loadGmail(); if (!gm.busy) break; }
    } catch (e) { gm = { ...gm, error: COULD_NOT() + e.message }; }
    gmBusy = false; draw();
  }
  function gmailText() {
    if (!gm) return ['', '', false];
    const CONNECT = T('Connect', '连接', '連結');
    if (gm.failed) return [T('Can\'t reach the chat page\'s Gmail settings: ', '连不上聊天页的 Gmail 设置：', '連不上聊天頁的 Gmail 設定：') + gm.failed, '', true];
    if (!gm.client) return [T('Not set up on pollux yet: an admin runs make gmail-client once.',
      'pollux 上还没设置：需要管理员运行一次 make gmail-client。', 'pollux 上還沒設定：需要管理員執行一次 make gmail-client。'), '', false];
    if (gmBusy || gm.busy) return [T('Working…', '处理中…', '處理中…'), '…', false];
    const who = gm.account || T('your Gmail', '你的 Gmail', '你的 Gmail');
    if (gm.connected && gm.error) return [T(`Google refused the access to ${who} (${gm.error}). Connect again.`,
      `Google 拒绝了对 ${who} 的访问（${gm.error}）。请重新连接。`, `Google 拒絕了對 ${who} 的存取（${gm.error}）。請重新連結。`), CONNECT, true];
    const has = [T('read', '读信', '讀信'), gm.drafts ? T('drafts', '草稿', '草稿') : '',
      gm.calendar === 'write' ? T('calendar', '日历', '日曆') : gm.calendar ? T('calendar (view only)', '日历（只读）', '日曆（唯讀）') : '',
      gm.drive ? T('Drive (read only)', '云端硬盘（只读）', '雲端硬碟（唯讀）') : '']
      .filter(Boolean).join(T(', ', '、', '、'));
    if (gm.connected && !gm.calendar) return [T(`Connected: ${who}, ${has}. Add calendar lets your Assistant see your Google Calendar and, with your Allow, add or move your events.`,
      `已连接：${who}，${has}。“添加日历”让你的助理能看到你的 Google 日历，并在你允许后添加或移动日程。`,
      `已連結：${who}，${has}。「加入日曆」讓你的助理能看到你的 Google 日曆，並在你允許後新增或移動行程。`),
      T('Add calendar', '添加日历', '加入日曆'), false];
    if (gm.connected && !gm.drafts) return [T(`Connected: ${who}, ${has}. Add drafts lets your Assistant save replies in your Drafts for you to send.`,
      `已连接：${who}，${has}。“添加草稿”让你的助理能把回复存进你的草稿箱，由你自己发送。`,
      `已連結：${who}，${has}。「加入草稿」讓你的助理能把回覆存進你的草稿匣，由你自己傳送。`),
      T('Add drafts', '添加草稿', '加入草稿'), false];
    if (gm.connected && !gm.drive) return [T(`Connected: ${who}, ${has}. Add Drive lets your Assistant find and read your Google Drive files (Docs, Sheets, PDFs). It can't change, share or delete any.`,
      `已连接：${who}，${has}。“添加云端硬盘”让你的助理能查找和阅读你的 Google 云端硬盘文件（文档、表格、PDF），但不能修改、共享或删除。`,
      `已連結：${who}，${has}。「加入雲端硬碟」讓你的助理能尋找和閱讀你的 Google 雲端硬碟檔案（文件、試算表、PDF），但不能修改、共用或刪除。`),
      T('Add Drive', '添加云端硬盘', '加入雲端硬碟'), false];
    if (gm.connected) return [T(`Connected: ${who}: ${has}. Only your Assistant uses it; it never sends mail or invites anyone.`,
      `已连接：${who}：${has}。只有你的助理会用它；它从不发邮件，也不邀请任何人。`,
      `已連結：${who}：${has}。只有你的助理會用它；它從不寄信，也不邀請任何人。`), '', false];
    if (gm.error) return [gm.error, CONNECT, true];
    return [T('Not connected. Connect lets your Assistant read your mail, save drafts that you send yourself, see your Google Calendar and read your Drive files. No other account\'s Assistant can see it.',
      '未连接。连接后，你的助理能读你的邮件、存好由你自己发送的草稿、查看你的 Google 日历，并阅读你的云端硬盘文件。其他账号的助理看不到。',
      '未連結。連結後，你的助理能讀你的郵件、存好由你自己傳送的草稿、查看你的 Google 日曆，並閱讀你的雲端硬碟檔案。其他帳號的助理看不到。'), CONNECT, false];
  }

  async function loadHome() {
    try {
      const r = await fetch('/api/binarystar/home', { credentials: 'same-origin', cache: 'no-store' });
      const j = await r.json().catch(() => ({}));
      home = r.ok ? j : { failed: j.detail || 'HTTP ' + r.status };
    } catch (e) { home = { failed: e.message }; }
  }
  // Saving what the person typed (a town, a ZIP code or an address); Forget sends nothing, which forgets it.
  // Suggestions: asked 350 ms after the typing stops, from 3 letters on (the assistant asks Photon from pollux).
  function suggestSoon() {
    clearTimeout(pickTimer);
    pickTimer = setTimeout(async () => {
      const input = document.querySelector('#bstar-push .bp-home-in');
      const q = input ? input.value.trim() : '';
      if (q.length < 3) { picks = []; pickAt = -1; drawPicks(); return; }
      pickAsked = q;
      try {
        const r = await fetch('/api/binarystar/home/suggest?q=' + encodeURIComponent(q), { credentials: 'same-origin', cache: 'no-store' });
        const j = r.ok ? await r.json() : {};
        if (pickAsked !== q) return;       // an older answer, after newer typing
        picks = j.places || []; pickAt = -1;
      } catch (e) { picks = []; }
      drawPicks();
    }, 350);
  }
  function drawPicks() {
    const list = document.querySelector('#bstar-push .bp-home-list');
    if (!list) return;
    list.replaceChildren(...picks.map((p, i) => {
      const b = document.createElement('button');
      b.type = 'button'; b.setAttribute('role', 'option'); b.setAttribute('aria-selected', String(i === pickAt));
      b.textContent = p.label;
      b.addEventListener('mousedown', e => e.preventDefault());       // the field keeps the focus
      b.addEventListener('click', () => saveHome(false, p));
      return b;
    }));
    list.hidden = !picks.length;
  }
  function pickKey(e) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!picks.length) return;
      e.preventDefault();
      pickAt = (pickAt + (e.key === 'ArrowDown' ? 1 : picks.length - 1 + (pickAt < 0 ? 1 : 0))) % picks.length;
      drawPicks();
    } else if (e.key === 'Escape') { picks = []; pickAt = -1; drawPicks(); }
    else if (e.key === 'Enter') { e.preventDefault(); saveHome(false, pickAt >= 0 ? picks[pickAt] : null); }
  }
  async function saveHome(forget, pick) {
    const box = document.getElementById('bstar-push');
    const input = box && box.querySelector('.bp-home-in');
    const place = forget ? '' : (input ? input.value.trim() : '');
    if (homeBusy || (!forget && !place && !pick)) return;
    clearTimeout(pickTimer); pickAsked = ''; picks = []; pickAt = -1; drawPicks();
    homeBusy = true; homeSaid = ''; homeBad = false; draw();
    try {
      const r = await fetch('/api/binarystar/home', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(pick ? { pick } : { place }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status);
      home = j;
      homeSaid = forget ? T('Forgotten.', '已忘记。', '已忘記。') : T(`Saved: ${j.home}.`, `已保存：${j.home}。`, `已儲存：${j.home}。`);
      if (input) input.value = '';
    } catch (e) { homeSaid = COULD_NOT() + e.message; homeBad = true; }
    homeBusy = false; draw();
  }
  function homeText() {
    if (!home) return '';
    if (home.failed) return T('Can\'t reach the assistant: ', '连不上助理：', '連不上助理：') + home.failed;
    return home.home
      ? T(`Home: ${home.home}. Your Assistant uses it for the weather, the drive to trips and when to leave for events. Type a new one to move it.`,
        `住址：${home.home}。助理用它查天气、算去旅行地点的车程和出发时间。输入新的即可更改。`,
        `住址：${home.home}。助理用它查天氣、算去旅行地點的車程和出發時間。輸入新的即可更改。`)
      : T('Not set. Type your town, ZIP code or address: your Assistant uses it for the weather, the drive to trips and when to leave for events. Only your Assistant sees it.',
        '未设置。输入你的城市、邮编或地址：助理会用它查天气、算去旅行地点的车程和出发时间。只有你的助理看得到。',
        '未設定。輸入你的城市、郵遞區號或地址：助理會用它查天氣、算去旅行地點的車程和出發時間。只有你的助理看得到。');
  }

  async function load() {
    const hm = loadHome();
    const g = Promise.all([loadGmail(), loadBanks()]);
    try { state = await api(''); } catch (e) { state = { error: e.message }; }
    sub = null; old = null; on = false;
    if (CAN && state.key) {
      appKey = bytes(state.key);
      try {
        // touch.js registers the worker once the page has loaded; this waits for it, a few seconds at most
        if (!await navigator.serviceWorker.getRegistration('/')) await navigator.serviceWorker.register('/sw.js', { scope: '/' });
        reg = await Promise.race([navigator.serviceWorker.ready, new Promise(ok => setTimeout(() => ok(null), 5000))]);
      } catch (e) { reg = null; }
      const s = reg && await reg.pushManager.getSubscription();
      if (s && same(s.options && s.options.applicationServerKey, appKey)) {
        sub = s;
        const mine = await id(s.endpoint);
        on = (state.devices || []).some(d => d.id === mine);
      } else if (s) old = s;
    }
    await g;
    await hm;
  }

  async function turnOn() {
    if (!reg) throw new Error('this app\'s service worker isn\'t running: close the app and open it again');
    if (old) {
      const o = old;
      old = null;
      await o.unsubscribe().catch(() => {});
      throw new Error('an old subscription was cleared: tap the switch again');
    }
    // Straight from the tap, with nothing awaited before it: Safari asks for permission inside
    // subscribe(), and only while the tap still counts (asking first and then subscribing failed there).
    const asked = reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: appKey });
    report(`tap: permission ${Notification.permission}, worker ${reg.active ? reg.active.state : 'none'}`);
    let s;
    try {
      s = await Promise.race([asked, new Promise((ok, no) => setTimeout(() => no(new Error('no answer from the push service in 20 s')), 20000))]);
    } catch (e) {
      throw new Error(e && e.name === 'NotAllowedError' ? 'notifications weren\'t allowed' : (e && ((e.name && e.name !== 'Error' ? e.name + ': ' : '') + (e.message || ''))) || 'no subscription');
    }
    state = { ...state, ...await api('/add', { subscription: s.toJSON(), device: label() }) };
    sub = s; on = true;
    say(T('On. Send a test to see one arrive.', '已打开。发一条测试，看看能不能收到。', '已開啟。傳一則測試，看看能不能收到。'));
  }
  async function turnOff() {
    if (sub) {
      state = { ...state, ...await api('/remove', { subscription: { endpoint: sub.endpoint } }) };
      await sub.unsubscribe().catch(() => {});
    }
    sub = null; on = false;
    say(T('Off. Nothing more comes to this device.', '已关闭。这台设备不会再收到通知。', '已關閉。這台裝置不會再收到通知。'));
  }
  async function test() {
    const r = await api('/test', { subscription: { endpoint: sub.endpoint } });
    // The assistant's answer is written for its model ("Sent to the user's phone…"): in Chinese, our own words
    say(T((r.result || 'Sent.') + ' It may take a few seconds.', '已发送，可能要几秒钟才到。', '已傳送，可能要幾秒鐘才到。'));
  }
  function say(text, isBad) { said = text; bad = !!isBad; }
  // What went wrong on this device, for the chat page's log (docker logs open-webui): no keys, no address
  function report(what) {
    api('/report', { subscription: {}, device: label(), note: String(what).slice(0, 300) }).catch(() => {});
  }

  async function run(fn) {
    if (busy) return;
    busy = true; draw();
    try { await fn(); } catch (e) { say(COULD_NOT() + e.message, true); report('failed: ' + e.message); }
    busy = false; draw();
  }

  function why() {
    if (state.error) return T('Can\'t reach the assistant: ', '连不上助理：', '連不上助理：') + state.error;
    if (!CAN && IOS && !STANDALONE) return T('On iPhone and iPad, notifications come to the chat page on the Home Screen: Share > Add to Home Screen, open Binary Star from there, and turn this on in its Settings.',
      '在 iPhone 和 iPad 上，通知只会发到主屏幕上的聊天页：分享 > 添加到主屏幕，从那里打开 Binary Star，再在它的设置里打开这个开关。',
      '在 iPhone 和 iPad 上，通知只會傳到主畫面上的聊天頁：分享 > 加入主畫面，從那裡開啟 Binary Star，再在它的設定裡開啟這個開關。');
    if (!CAN) return T('This browser can\'t take notifications.', '这个浏览器不支持通知。', '這個瀏覽器不支援通知。');
    if (Notification.permission === 'denied') return T('Notifications are blocked for this app. Allow them in the phone\'s Settings > Notifications > Binary Star (or this site\'s settings in the browser), then turn this on.',
      '这个应用的通知被阻止了。请在手机的设置 > 通知 > Binary Star（或浏览器里这个网站的设置）中允许，再打开这个开关。',
      '這個 App 的通知被封鎖了。請在手機的設定 > 通知 > Binary Star（或瀏覽器裡這個網站的設定）中允許，再開啟這個開關。');
    const n = (state.devices || []).length;
    const others = on ? n - 1 : n;
    const more = others > 0 ? T(` ${others} other device${others > 1 ? 's' : ''} ${others > 1 ? 'have' : 'has'} them on.`,
      `另有 ${others} 台设备开着通知。`, `另有 ${others} 台裝置開著通知。`) : '';
    return (on
      ? T('On for this device: the 07:00 brief and anything the assistant sends arrive here, and tapping one opens this app.',
        '这台设备已打开：07:00 简报和助理发来的通知都会到这里，点一下就会打开这个应用。',
        '這台裝置已開啟：07:00 簡報和助理傳來的通知都會到這裡，點一下就會開啟這個 App。')
      : T('Off for this device. Turn on to get the 07:00 brief and the assistant\'s notifications here; tapping one opens this app.',
        '这台设备已关闭。打开后，07:00 简报和助理的通知会发到这里，点一下就会打开这个应用。',
        '這台裝置已關閉。開啟後，07:00 簡報和助理的通知會傳到這裡，點一下就會開啟這個 App。')) + more;
  }

  function build() {
    const box = document.createElement('div');
    box.id = 'bstar-push';
    box.innerHTML = `<div class="bp-row"><span class="bp-label" id="bp-l">${T('Assistant\'s notifications', '助理的通知', '助理的通知')}</span>` +
      '<button type="button" role="switch" id="bp-sw" aria-labelledby="bp-l"><span></span></button></div>' +
      '<p class="bp-why"></p><p class="bp-said" role="status"></p>' +
      `<button type="button" class="bp-test">${T('Send a test', '发送测试', '傳送測試')}</button>` +
      `<div class="bp-gm"><div class="bp-row"><span class="bp-label">${T('Gmail, Calendar and Drive for your Assistant', '给助理用的 Gmail、日历和云端硬盘', '給助理用的 Gmail、日曆和雲端硬碟')}</span></div>` +
      '<p class="bp-gm-why"></p><div class="bp-row" style="justify-content:flex-start"><button type="button" class="bp-test bp-gm-btn"></button>' +
      '<button type="button" class="bp-test bp-gm-off"></button></div></div>' +
      `<div class="bp-gm"><div class="bp-row"><span class="bp-label">${T('Banks for your Assistant', '给助理用的银行', '給助理用的銀行')}</span></div>` +
      `<p class="bp-bk-why"></p><div class="bp-bk-list"></div><button type="button" class="bp-test bp-bk-btn">${T('Connect a bank', '连接银行', '連結銀行')}</button>` +
      '<p class="bp-said bp-bk-said" role="status"></p></div>' +
      `<div class="bp-gm"><div class="bp-row"><span class="bp-label" id="bp-home-l">${T('Home, for weather, trips and time to leave', '住址（天气、旅行和出发提醒用）', '住址（天氣、旅行和出發提醒用）')}</span></div>` +
      '<p class="bp-home-why"></p><div class="bp-row" style="justify-content:flex-start">' +
      `<input class="bp-home-in" type="text" autocomplete="off" role="combobox" aria-autocomplete="list" aria-controls="bp-home-list" aria-labelledby="bp-home-l" maxlength="200" placeholder="${T('Town, ZIP code or address', '城市、邮编或地址', '城市、郵遞區號或地址')}">` +
      `<button type="button" class="bp-test bp-home-save">${T('Save', '保存', '儲存')}</button>` +
      `<button type="button" class="bp-test bp-home-off">${T('Forget', '忘记', '忘記')}</button></div>` +
      '<div class="bp-home-list" id="bp-home-list" role="listbox" hidden></div><p class="bp-home-said" role="status"></p></div>';
    box.querySelector('#bp-sw').addEventListener('click', () => run(on ? turnOff : turnOn));
    box.querySelector('.bp-gm-btn').addEventListener('click', () => gmail('connect'));
    box.querySelector('.bp-bk-btn').addEventListener('click', () => bank('connect'));
    box.querySelector('.bp-gm-off').addEventListener('click', () => gmail('disconnect'));
    box.querySelector('.bp-test').addEventListener('click', () => run(test));
    box.querySelector('.bp-home-save').addEventListener('click', () => saveHome(false));
    box.querySelector('.bp-home-off').addEventListener('click', () => saveHome(true));
    box.querySelector('.bp-home-in').addEventListener('keydown', pickKey);
    box.querySelector('.bp-home-in').addEventListener('input', suggestSoon);
    box.querySelector('.bp-home-in').addEventListener('blur', () => setTimeout(() => { picks = []; drawPicks(); }, 200));
    return box;
  }

  function draw() {
    const box = document.getElementById('bstar-push');
    if (!box || !state) return;
    drawBanks();
    const sw = box.querySelector('#bp-sw');
    const usable = !state.error && CAN && Notification.permission !== 'denied' && !!state.key;
    sw.disabled = busy || !usable;
    sw.setAttribute('aria-checked', String(on));
    sw.dataset.state = on ? 'checked' : 'unchecked';
    // Open WebUI's own switch where the page has one to copy, else one in the same spirit
    sw.className = switchLook ? switchLook[on ? 'on' : 'off'][0] : 'bp-switch';
    sw.firstElementChild.className = switchLook ? switchLook[on ? 'on' : 'off'][1] : '';
    sw.firstElementChild.dataset.state = sw.dataset.state;
    box.querySelector('.bp-why').textContent = why();
    const s = box.querySelector('.bp-said');
    s.textContent = busy ? T('Working…', '处理中…', '處理中…') : said;
    s.hidden = !busy && !said;
    s.classList.toggle('bp-bad', bad && !busy);
    const t = box.querySelector('.bp-test');
    t.hidden = !on;
    t.disabled = busy;
    const [text, button, isBad] = gmailText();
    const gw = box.querySelector('.bp-gm-why');
    gw.textContent = text;
    gw.classList.toggle('bp-bad', isBad);
    const gb = box.querySelector('.bp-gm-btn');
    gb.textContent = button;
    gb.hidden = !button;
    gb.disabled = gmBusy || button === '…';
    const off = box.querySelector('.bp-gm-off');
    off.textContent = Date.now() - gmSure < 6000 ? T('Tap again to disconnect', '再点一次断开', '再點一次中斷連結') : T('Disconnect', '断开', '中斷連結');
    off.hidden = !(gm && gm.connected && !gm.busy && !gmBusy);
    const hw = box.querySelector('.bp-home-why');
    hw.textContent = homeText();
    hw.classList.toggle('bp-bad', !!(home && home.failed));
    const hs = box.querySelector('.bp-home-said');
    hs.textContent = homeBusy ? T('Looking it up…', '查找中…', '查找中…') : homeSaid;
    hs.hidden = !homeBusy && !homeSaid;
    hs.classList.toggle('bp-bad', homeBad && !homeBusy);
    box.querySelector('.bp-home-save').disabled = homeBusy || !!(home && home.failed);
    box.querySelector('.bp-home-off').hidden = !(home && home.home) || homeBusy;
  }

  async function check() {
    const color = document.querySelector('#tab-general input[type=color]');
    if (!color) { said = ''; return; }
    if (!switchLook) {
      const a = document.querySelector('#tab-general button[role=switch][data-state=checked]:not(#bp-sw)');
      const b = document.querySelector('#tab-general button[role=switch][data-state=unchecked]:not(#bp-sw)');
      if (a && b) switchLook = { on: [a.className, a.querySelector('span')?.className || ''], off: [b.className, b.querySelector('span')?.className || ''] };
    }
    if (document.getElementById('bstar-push') || loading || seen === color) return;
    seen = color;
    loading = true;
    await load();
    loading = false;
    if (!state.admin && !state.error) return;
    if (state.error && /^HTTP 40[13]$/.test(state.error)) return;
    const look = document.getElementById('bstar-look');
    const row = color.closest('.group\\/setting-row');
    const after = look || (row && row.nextElementSibling && row.nextElementSibling.tagName === 'P' ? row.nextElementSibling : row);
    if (!after || document.getElementById('bstar-push')) return;
    after.after(build());
    draw();
    if (state.admin) report(`open: push ${CAN ? 'yes' : 'no'}, home screen ${STANDALONE ? 'yes' : 'no'}, permission ${CAN ? Notification.permission : '-'}, ` +
      `worker ${reg ? (reg.active ? reg.active.state : 'not active') : 'none'}, subscription ${sub ? (on ? 'known' : 'not on pollux') : old ? 'old key' : 'none'}`);
  }

  // A tap on one of the watcher's notifications opens a new chat with its question (?models=assistant&q=...).
  // Open WebUI only fills the box from q, so this sends it, but only when sw.js says a notification was
  // tapped for this very address in the last minute: a link from anywhere else just fills the box.
  function askWorker(take) {
    return new Promise(async ok => {
      try {
        const reg = await Promise.race([navigator.serviceWorker.ready, new Promise(r => setTimeout(() => r(null), 3000))]);
        const to = navigator.serviceWorker.controller || (reg && reg.active);
        if (!to) return ok(null);
        const ch = new MessageChannel();
        ch.port1.onmessage = e => ok(e.data);
        to.postMessage({ type: 'bstar-tap', take }, [ch.port2]);
        setTimeout(() => ok(null), 3000);
      } catch (e) { ok(null); }
    });
  }
  async function sendFromTap() {
    if (!CAN) return;
    const tap = await askWorker(false);
    if (!tap) return;
    const want = new URL(tap, location.origin);
    if (want.origin !== location.origin) return;
    const here = location.pathname + location.search;
    if (want.pathname + want.search !== here) {
      // iOS may open the app on its start page instead of the tapped address: go there
      if (here === '/' || here === '') location.replace(want.href);
      return;
    }
    if (await askWorker(true) !== tap) return;
    const q = (new URLSearchParams(location.search).get('q') || '').trim();
    for (let i = 0; i < 80 && q; i++) {         // up to 20 s for the chat box to hold the question
      const box = document.getElementById('chat-input');
      const btn = document.getElementById('send-message-button');
      const text = box ? (box.value !== undefined ? box.value : box.innerText) || '' : '';
      if (btn && !btn.disabled && text.trim() === q) { btn.click(); return; }
      await new Promise(r => setTimeout(r, 250));
    }
  }

  const start = () => {
    sendFromTap();
    let queued = false;
    new MutationObserver(() => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; check(); });
    }).observe(document.body, { childList: true, subtree: true });
    check();
  };
  // The service worker (sw.js) shows the notifications but can't read the page's language: it finds it
  // in its cache, written again at each load (the assistant's test notification then reads in Chinese).
  if (window.caches) caches.open('bstar-offline').then(c => c.put('/__bstar-lang',
    new Response(window.bstarLang ? window.bstarLang() : 'en'))).catch(() => {});
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
