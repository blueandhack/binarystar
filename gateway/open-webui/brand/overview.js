/* Binary Star on the chat page: the Overview, one page with what the Assistant knows about your day.
   The image build loads this from index.html (gateway/compose.yaml).

   A row under Search in the sidebar (and /#overview, the app's Overview shortcut) opens it over the
   page: today (the weather at home, the events with when to leave, reminders), mail waiting on you
   and on others, the cases you follow, packages, money coming up, trips, and what the watcher did today. It comes from
   the signed-in person's own assistant (webpush.py's /api/binarystar/overview), with no model asked,
   so it opens in a moment; Refresh asks Google again. Each part has Ask, which opens a chat with the
   Assistant about it. Close, Escape or the Back gesture's Escape leave it. */
(() => {
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const lang = () => document.documentElement.lang || undefined;
  const ICON = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" ' +
    'aria-hidden="true"><rect x="3.5" y="3.5" width="7" height="7"/><rect x="13.5" y="3.5" width="7" height="7"/>' +
    '<rect x="3.5" y="13.5" width="7" height="7"/><path d="M13.5 15.5h7M13.5 19h4.5"/></svg>';

  const style = document.createElement('style');
  style.textContent = `
#bstar-ov{position:fixed;inset:0;z-index:9990;overflow:auto;overscroll-behavior:contain;background:var(--app-bg);color:var(--app-fg);
 -webkit-overflow-scrolling:touch}
#bstar-ov[hidden]{display:none}
#bstar-ov .bov-in{display:block;max-width:1180px;margin:0 auto;padding:calc(env(safe-area-inset-top) + 28px) max(20px,env(safe-area-inset-right)) calc(env(safe-area-inset-bottom) + 48px) max(20px,env(safe-area-inset-left))}
#bstar-ov .bov-top{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;padding-bottom:14px;border-bottom:3px solid var(--app-fg)}
#bstar-ov h1{margin:0;font:800 44px/.9 var(--app-font-family);letter-spacing:-.04em;text-transform:uppercase;outline:none}
#bstar-ov .bov-date{margin:10px 0 0;font:600 10.5px/1.4 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase;color:var(--bstar-mute)}
#bstar-ov .bov-acts{display:flex;gap:8px;flex:none}
#bstar-ov .bov-btn{padding:5px 11px;border:1px solid var(--app-fg);background:transparent;color:inherit;cursor:pointer;
 font:600 10.5px/1.4 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-ov .bov-btn:hover:not(:disabled){background:var(--app-fg);color:var(--app-bg)}
#bstar-ov .bov-btn:disabled{opacity:.4;cursor:default}
#bstar-ov .bov-grid{columns:3 300px;column-gap:36px;margin-top:6px}
#bstar-ov section{break-inside:avoid;padding:18px 0 22px;min-width:0}
#bstar-ov h2{display:flex;justify-content:space-between;gap:10px;margin:0 0 12px;padding-top:8px;border-top:2px solid var(--app-fg);
 font:700 11px/1.4 var(--font-mono,monospace);letter-spacing:.1em;text-transform:uppercase}
#bstar-ov h2 small{font:inherit;color:var(--bstar-mute)}
#bstar-ov h3{margin:14px 0 6px;font:600 10px/1.4 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase;color:var(--bstar-mute)}
#bstar-ov ul{list-style:none;margin:0;padding:0}
#bstar-ov li{display:grid;grid-template-columns:74px 1fr;gap:10px;padding:7px 0;border-top:1px solid var(--bstar-hair);font-size:13.5px;line-height:1.4}
#bstar-ov li:first-child{border-top:0}
#bstar-ov .bov-k{font:500 11.5px/1.55 var(--font-mono,monospace);color:var(--bstar-mute);font-variant-numeric:tabular-nums}
#bstar-ov .bov-v{min-width:0;overflow-wrap:anywhere}
#bstar-ov .bov-v b{font-weight:600}
#bstar-ov .bov-sub{display:block;margin-top:2px;font-size:12px;color:var(--bstar-mute)}
#bstar-ov .bov-red,#bstar-ov .bov-red .bov-k{color:var(--bstar-red)}
#bstar-ov .bov-good .bov-k{color:var(--app-fg);font-weight:700}
#bstar-ov a{color:inherit;text-decoration:underline;text-underline-offset:2px;text-decoration-thickness:1px}
#bstar-ov .bov-empty{margin:0;font-size:13px;color:var(--bstar-mute)}
#bstar-ov .bov-err{margin:8px 0 0;font:500 11.5px/1.5 var(--font-mono,monospace);color:var(--bstar-red);overflow-wrap:anywhere}
#bstar-ov .bov-big{display:flex;align-items:baseline;gap:12px;margin:0 0 10px}
#bstar-ov .bov-big strong{font:800 40px/1 var(--app-font-family);letter-spacing:-.03em;font-variant-numeric:tabular-nums}
#bstar-ov .bov-big span{font-size:13px;color:var(--bstar-mute)}
#bstar-ov .bov-ask{display:inline-block;margin-top:12px;padding:0;border:0;background:none;color:inherit;cursor:pointer;
 font:600 10.5px/1.4 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase;border-bottom:1px solid currentColor}
#bstar-ov .bov-ask:hover{color:var(--bstar-red)}
#bstar-ov li.bov-go{cursor:pointer}
#bstar-ov li.bov-go:hover .bov-v b{text-decoration:underline;text-underline-offset:2px}
#bstar-ov .bov-load{color:var(--bstar-mute);font-size:13px}
@media (max-width:640px){#bstar-ov h1{font-size:34px}#bstar-ov .bov-grid{columns:1}
 #bstar-ov li{grid-template-columns:62px 1fr}#bstar-ov .bov-top{align-items:flex-start;flex-direction:column}}
@media (pointer:coarse){#bstar-ov .bov-btn{min-height:44px;padding:8px 14px}#bstar-ov .bov-ask{padding:12px 0 2px}}`;
  document.head.append(style);

  // ---- words ------------------------------------------------------------------------------------------
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const day0 = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
  const ymd = s => { const [y, m, d] = String(s).split('-').map(Number); return new Date(y, m - 1, d); };
  const clock = t => new Date(t * 1000).toLocaleTimeString(lang(), { hour: 'numeric', minute: '2-digit' });
  function dayName(d) {
    const n = Math.round((day0(d) - day0(new Date())) / 864e5);
    if (n === 0) return T('Today', '今天', '今天');
    if (n === 1) return T('Tomorrow', '明天', '明天');
    if (n === -1) return T('Yesterday', '昨天', '昨天');
    return d.toLocaleDateString(lang(), Math.abs(n) < 7 ? { weekday: 'short' } : { month: 'short', day: 'numeric' });
  }
  const dateLine = d => d.toLocaleDateString(lang(), { weekday: 'long', month: 'long', day: 'numeric' });
  const ago = t => {
    const n = Math.max(0, Math.floor((day0(new Date()) - day0(new Date(t))) / 864e5));
    return n === 0 ? T('today', '今天', '今天') : n === 1 ? T('yesterday', '昨天', '昨天') : T(`${n} days ago`, `${n} 天前`, `${n} 天前`);
  };
  const mins = m => m >= 60 ? `${Math.floor(m / 60)} h ${m % 60 ? (m % 60) + ' min' : ''}`.trim() : `${m} min`;
  const money = (v, c, whole) => {
    try { return new Intl.NumberFormat(lang(), { style: 'currency', currency: c || 'USD', ...(whole ? { maximumFractionDigits: 0 } : {}) }).format(v); }
    catch (e) { return `${v} ${c}`; }
  };
  const row = (k, v, cls = '', attrs = '') => `<li class="${cls}"${attrs}><span class="bov-k">${k}</span><span class="bov-v">${v}</span></li>`;
  const ask = (q, label) => `<button type="button" class="bov-ask" data-q="${esc(q)}">${esc(label || T('Ask the Assistant', '问助手', '問助理'))} →</button>`;
  const err = name => data.errors && data.errors[name]
    ? `<p class="bov-err">${esc(T("Couldn't load this: ", '无法载入：', '無法載入：'))}${esc(data.errors[name])}</p>` : '';
  const noMail = `<p class="bov-empty">${esc(T('Connect Gmail in Settings → Preferences to see this.', '在 设置 → 偏好 中连接 Gmail 后可见。', '在 設定 → 偏好 中連接 Gmail 後可見。'))}</p>`;

  // ---- the parts --------------------------------------------------------------------------------------
  function today() {
    let h = '';
    const w = data.weather;
    if (w && w.now) {
      const d = w.days[0] || {};
      h += `<div class="bov-big"><strong>${w.now.temp}${esc(w.unit)}</strong><span>${esc(T('Now', '现在', '現在'))} ${esc(w.now.what)}, ${esc(T('feels', '体感', '體感'))} ${w.now.feels}°` +
        `<br>${esc(T('Today', '今天', '今天'))} ${esc(d.what)}, ${d.hi}°/${d.lo}°${d.rain >= 20 ? `, ${d.rain}%` : ''}</span></div>`;
      const next = w.days[1];
      if (next) h += `<p class="bov-empty" style="margin:-4px 0 10px">${esc(T('Tomorrow', '明天', '明天'))} ${esc(next.what)}, ${next.hi}°/${next.lo}°${next.rain >= 20 ? `, ${next.rain}%` : ''}</p>`;
    } else if (!data.home)
      h += `<p class="bov-empty">${esc(T('Set your home in Settings → Preferences for the weather and when to leave.', '在 设置 → 偏好 中设定住址，可看天气和出发时间。', '在 設定 → 偏好 中設定住址，可看天氣和出發時間。'))}</p>`;
    h += err('weather');
    const ev = data.events || [];
    if (!data.calendar) h += noMail;
    else if (!ev.length) h += `<p class="bov-empty">${esc(T('Nothing on your calendar until tomorrow noon.', '到明天中午前没有日程。', '到明天中午前沒有行程。'))}</p>`;
    else h += '<ul>' + ev.map(e => {
      const when = e.all_day ? (day0(new Date(e.start * 1000)) <= day0(new Date()) ? T('All day', '全天', '全天') : dayName(new Date(e.start * 1000)))
        : (day0(new Date(e.start * 1000)) > day0(new Date()) ? dayName(new Date(e.start * 1000)) + ' ' : '') + clock(e.start);
      const leave = e.leave ? `<span class="bov-sub${e.leave * 1000 < Date.now() + 15 * 6e4 ? ' bov-red' : ''}">${esc(T('Leave by', '出发', '出發'))} ${clock(e.leave)} · ${esc(T('drive', '车程', '車程'))} ${mins(e.drive_min)}</span>` : '';
      const prep = !e.all_day && e.guests ? ` data-q="${esc(T(`Prep me for "${e.title}" at ${clock(e.start)} (meeting_prep).`, `帮我准备 ${clock(e.start)} 的会议“${e.title}”（meeting_prep）。`, `幫我準備 ${clock(e.start)} 的會議「${e.title}」（meeting_prep）。`))}" role="button" tabindex="0"` : '';
      return row(esc(when), `<b>${esc(e.title)}</b>${e.where ? `<span class="bov-sub">${esc(e.where)}</span>` : ''}${leave}` +
        (prep ? `<span class="bov-sub">${esc(T('Tap to prep', '点按准备', '點按準備'))} →</span>` : ''), prep ? 'bov-go' : '', prep);
    }).join('') + '</ul>';
    h += err('events');
    const r = data.reminders || [];
    if (r.length) h += `<h3>${esc(T('Reminders', '提醒', '提醒'))}</h3><ul>` + r.map(x => {
      const d = new Date(x.at * 1000);
      return row(esc((day0(d) > day0(new Date()) ? dayName(d) + ' ' : '') + clock(x.at)),
        esc(x.text) + (x.kind === 'follow' ? `<span class="bov-sub">${esc(T('follow-up', '跟进', '追蹤'))}</span>` : ''));
    }).join('') + '</ul>';
    return part(T('Today', '今天', '今天'), new Date().toLocaleDateString(lang(), { month: 'short', day: 'numeric' }), h,
      T('What does my day look like, and when should I leave for anything with an address?', '我今天有什么安排？有地址的活动什么时候出发？', '我今天有什麼安排？有地址的活動什麼時候出發？'));
  }

  function waiting() {
    if (!data.mail) return part(T('Waiting', '待回复', '待回覆'), '', noMail);
    const you = data.waiting || [], them = data.unanswered || [];
    let h = `<h3 style="margin-top:0">${esc(T('On you', '等你回复', '等你回覆'))}</h3>`;
    h += you.length ? '<ul>' + you.map(x => row(esc(ago(x.t)),
      `<b>${esc(x.name)}</b> ${esc(x.subject)}${x.unread ? `<span class="bov-sub">${esc(T('unread', '未读', '未讀'))}</span>` : ''}`,
      'bov-go', ` data-q="${esc(T(`Help me answer ${x.name}'s mail "${x.subject}" (mail id ${x.id}).`, `帮我回复 ${x.name} 的邮件“${x.subject}”（mail id ${x.id}）。`, `幫我回覆 ${x.name} 的郵件「${x.subject}」（mail id ${x.id}）。`))}" role="button" tabindex="0"`)).join('') + '</ul>'
      : `<p class="bov-empty">${esc(T('Nothing in the last two weeks.', '最近两周没有。', '最近兩週沒有。'))}</p>`;
    h += err('waiting');
    h += `<h3>${esc(T('On others', '等别人回复', '等別人回覆'))}</h3>`;
    h += them.length ? '<ul>' + them.map(x => row(esc(ago(x.t)), `<b>${esc(x.to.join(', '))}</b> ${esc(x.subject)}`)).join('') + '</ul>'
      : `<p class="bov-empty">${esc(T('Everyone has answered.', '都已回复。', '都已回覆。'))}</p>`;
    h += err('unanswered');
    return part(T('Waiting', '待回复', '待回覆'), String(you.length + them.length), h,
      T('What mail is waiting on my answer, and who hasn\'t answered me?', '有哪些邮件等我回复？谁还没回复我？', '有哪些郵件等我回覆？誰還沒回覆我？'));
  }

  function casesPart() {
    if (!data.mail) return '';
    const c = data.cases || [];
    if (!c.length && !(data.errors && data.errors.cases))
      return part(T('Cases', '事务', '事務'), '0', `<p class="bov-empty">${esc(T('No cases followed. Ask the Assistant to find ongoing matters in your mail.', '没有在跟进的事务。可以让助手从邮件里找出进行中的事务。', '沒有在追蹤的事務。可以讓助理從郵件裡找出進行中的事務。'))}</p>`,
        T('Which ongoing matters in my mail should I follow as cases?', '我邮件里有哪些进行中的事务值得跟进？', '我郵件裡有哪些進行中的事務值得追蹤？'));
    const whose = { you: T('On you', '轮到你', '輪到你'), them: T('On them', '等对方', '等對方'), none: T('Nothing pending', '无待办', '無待辦') };
    const h = '<ul>' + c.map(x => {
      const nx = x.next || {}, mine = nx.who === 'you';
      const due = nx.due ? dayName(ymd(nx.due)) : (x.last ? dayName(ymd(x.last.date)) : '—');
      return row(esc(due), `<b>${esc(x.title)}</b><span class="bov-sub">${esc(whose[nx.who] || '')}${nx.what ? ': ' + esc(nx.what) : ''}</span>` +
        (x.status ? `<span class="bov-sub">${esc(x.status)}</span>` : '') +
        (x.reading ? `<span class="bov-sub">${esc(T(`reading ${x.reading} email(s)…`, `正在读 ${x.reading} 封邮件…`, `正在讀 ${x.reading} 封郵件…`))}</span>` : ''),
        'bov-go' + (mine ? ' bov-red' : ''), ` data-q="${esc(T(`Where does my case "${x.title}" stand? (case_read ${x.id})`, `我的事务“${x.title}”进展如何？（case_read ${x.id}）`, `我的事務「${x.title}」進展如何？（case_read ${x.id}）`))}" role="button" tabindex="0"`);
    }).join('') + '</ul>' + err('cases');
    return part(T('Cases', '事务', '事務'), String(c.length), h, T('Where do my cases stand?', '我的事务进展如何？', '我的事務進展如何？'));
  }

  function packages() {
    if (!data.mail) return part(T('Packages', '包裹', '包裹'), '', noMail);
    const p = data.packages || { coming: [], delivered: [] };
    const one = k => {
      const late = k.late || ['exception', 'delayed'].includes(k.state);
      const when = k.expected ? dayName(ymd(k.expected)) : '—';
      const track = k.link ? ` · <a href="${esc(k.link)}" target="_blank" rel="noopener noreferrer">${esc(k.carrier || T('Track', '追踪', '追蹤'))}</a>`
        : k.carrier ? ` · ${esc(k.carrier)}` : '';
      return row(esc(when), `<b>${esc(k.what || k.shop)}</b>${k.what ? ` · ${esc(k.shop)}` : ''}<span class="bov-sub">${esc(k.status)}${k.late ? ', ' + esc(T('late', '已延误', '已延誤')) : ''}${track}</span>`,
        late ? 'bov-red' : '');
    };
    let h = p.reading ? `<p class="bov-empty">${esc(T(`Still reading your shipping mail (${p.reading} left).`, `仍在读取物流邮件（剩 ${p.reading} 封）。`, `仍在讀取物流郵件（剩 ${p.reading} 封）。`))}</p>` : '';
    h += p.coming.length ? '<ul>' + p.coming.map(one).join('') + '</ul>' : `<p class="bov-empty">${esc(T('Nothing on the way.', '没有在途包裹。', '沒有在途包裹。'))}</p>`;
    const rets = p.returns || [];
    if (rets.length) h += `<h3>${esc(T('Return by', '退货截止', '退貨截止'))}</h3><ul>` + rets.map(r =>
      row(esc(dayName(ymd(r.until))), `<b>${esc(r.what)}</b> · ${esc(r.shop)}${r.price ? ' · ' + esc(money(r.price, r.currency)) : ''}` +
        (r.usual ? `<span class="bov-sub">${esc(T("the shop's usual policy: check", '按商家通常政策估算，请核对', '按商家通常政策估算，請核對'))}</span>` : ''),
        r.left <= 2 ? 'bov-red' : '')).join('') + '</ul>';
    if (p.delivered.length) h += `<h3>${esc(T('Delivered lately', '最近已送达', '最近已送達'))}</h3><ul>` + p.delivered.map(k =>
      row(esc(ago(k.last * 1000)), `<b>${esc(k.what || k.shop)}</b>${k.what ? ` · ${esc(k.shop)}` : ''}`)).join('') + '</ul>';
    h += err('packages');
    return part(T('Packages', '包裹', '包裹'), String(p.coming.length), h, T('Where are my packages, and what can I still return?', '我的包裹到哪了？还有哪些能退货？', '我的包裹到哪了？還有哪些能退貨？'));
  }

  function pricesPart() {
    const w = data.prices || [];
    if (!w.length && !(data.errors || {}).prices) return '';      // nothing watched: no part
    const stock = x => x.in_stock === false ? T('out of stock', '缺货', '缺貨') : '';
    let h = '<ul>' + w.map(x => {
      const d = x.price && x.first ? Math.round((x.price - x.first) / x.first * 100) : 0;
      const hit = x.below && x.price && x.price <= x.below;
      return row(esc(x.price ? money(x.price, x.currency) : '—'), `<b>${esc(x.title)}</b> · ${esc(x.shop)}<span class="bov-sub">` +
        [d ? `${d < 0 ? '↓' : '↑'}${Math.abs(d)}% ${esc(T('since added', '自加入以来', '自加入以來'))}` : '', x.below ? esc(T(`waiting for ${money(x.below, x.currency)}`, `等到 ${money(x.below, x.currency)}`, `等到 ${money(x.below, x.currency)}`)) : '',
         esc(stock(x)), x.failed ? esc(T("couldn't read the page lately", '最近读不到页面', '最近讀不到頁面')) : ''].filter(Boolean).join(' · ') + '</span>',
        hit || d <= -5 ? 'bov-good' : x.in_stock === false ? 'bov-red' : '');
    }).join('') + '</ul>';
    h += err('prices');
    return part(T('Price watch', '价格关注', '價格關注'), String(w.length), h,
      T('How are the prices I watch?', '我关注的价格怎么样了？', '我關注的價格怎麼樣了？'));
  }

  // What the connected banks say was spent this month (host/plaid.py), beside last month's to the same day
  function bankLines() {
    const b = data.bank;
    if (!b) return err('bank');
    const sum = xs => xs.length ? xs.map(x => esc(money(x.amount, x.currency, true))).join(' + ') : esc(money(0, 'USD', true));
    let h = b.test ? `<p class="bov-err">${esc(T('Test data: Plaid\'s made-up banks, not your money.', '测试数据：Plaid 的虚拟银行，不是你的钱。', '測試資料：Plaid 的虛擬銀行，不是你的錢。'))}</p>` : '';
    h += `<div class="bov-big"><strong>${sum(b.month)}</strong><span>${esc(T('spent this month', '本月支出', '本月支出'))}<br>` +
      `${sum(b.before)} ${esc(T('by this day last month', '上月同期', '上月同期'))}</span></div>`;
    if (b.problems.length) h += `<p class="bov-err">${esc(T('Not up to date: ', '未能更新：', '未能更新：') + b.problems.join(', ') + T('. See Settings → Preferences.', '。请看 设置 → 偏好。', '。請看 設定 → 偏好。'))}</p>`;
    else if (b.reading) h += `<p class="bov-empty">${esc(T('Older transactions are still arriving.', '较早的交易仍在读取。', '較早的交易仍在讀取。'))}</p>`;
    return h;
  }

  function moneyPart() {
    if (!data.mail) return part(T('Money', '钱', '錢'), '', bankLines() + noMail);
    const m = data.money || { rows: [], month: [] };
    let h = bankLines();
    if (m.month.length) h += `<div class="bov-big"><strong>${m.month.map(x => esc(money(x.amount, x.currency, true))).join(' + ')}</strong>` +
      `<span>${esc(T(`a month on average, ${m.running} subscriptions found in your mail`, `月均，邮件中找到的 ${m.running} 个订阅`, `月均，郵件中找到的 ${m.running} 個訂閱`))}</span></div>`;
    const label = { trial: T('Trial ends', '试用到期', '試用到期'), renewal: T('Renews', '续费', '續費'), price: T('Price up', '涨价', '漲價'),
      bill: T('Bill due', '账单到期', '帳單到期'), ends: T('Ends', '结束', '結束') };
    h += `<h3${m.month.length ? '' : ' style="margin-top:0"'}>${esc(T('Next 14 days', '未来 14 天', '未來 14 天'))}</h3>`;
    h += m.rows.length ? '<ul>' + m.rows.map(r => row(esc(dayName(ymd(r.date))),
      `<b>${esc(label[r.kind] || r.kind)}</b><span class="bov-sub">${esc(r.text)}</span>`, ['trial', 'price'].includes(r.kind) ? 'bov-red' : '')).join('') + '</ul>'
      : `<p class="bov-empty">${esc(T('Nothing comes due.', '没有到期的。', '沒有到期的。'))}</p>`;
    if (m.reading) h += `<p class="bov-empty">${esc(T('Still reading your money mail.', '仍在读取账单邮件。', '仍在讀取帳單郵件。'))}</p>`;
    h += err('money');
    return part(T('Money', '钱', '錢'), String(m.rows.length), h,
      T('What money is coming up, and which subscriptions do I have?', '最近有哪些要付的钱？我有哪些订阅？', '最近有哪些要付的錢？我有哪些訂閱？'));
  }

  function tripsPart() {
    const t = data.trips || [];
    let h = t.length ? '<ul>' + t.map(x => {
      const a = ymd(x.first), b = ymd(x.last);
      const span = x.first === x.last ? dayName(a) : `${dayName(a)}–${b.toLocaleDateString(lang(), { month: 'short', day: 'numeric' })}`;
      return row(esc(dayName(a)), `<b>${esc(x.title)}</b><span class="bov-sub">${esc(span)}${x.drive_min ? ` · ${esc(T('drive', '车程', '車程'))} ${mins(x.drive_min)}` : ''}${x.where ? ' · ' + esc(x.where) : ''}</span>`);
    }).join('') + '</ul>' : `<p class="bov-empty">${esc(T('No trips in the next three weeks.', '未来三周没有出行。', '未來三週沒有出行。'))}</p>`;
    h += err('trips');
    return part(T('Trips', '出行', '出行'), String(t.length), h, T('Help me get ready for my next trip.', '帮我准备下一次出行。', '幫我準備下一次出行。'));
  }

  function watcherPart() {
    const w = data.watcher;
    if (!w) return part(T('Watcher', '值守', '值守'), '', err('watcher'));
    const state = !w.on ? T('Off', '已关闭', '已關閉') : w.paused_until ? T(`Paused until ${clock(w.paused_until)}`, `暂停至 ${clock(w.paused_until)}`, `暫停至 ${clock(w.paused_until)}`) : T('On', '开启', '開啟');
    let h = `<ul>${row(esc(T('State', '状态', '狀態')), `<b${!w.on || w.paused_until ? ' class="bov-red"' : ''}>${esc(state)}</b><span class="bov-sub">${esc(T('Quiet hours', '免打扰', '勿擾'))} ${esc(w.quiet || T('off', '关', '關'))}` +
      `${w.last_check ? ' · ' + esc(T('mail checked', '查信', '查信')) + ' ' + clock(w.last_check) : ''}${w.push ? '' : ' · ' + esc(T('no phone set for notifications', '未设定通知设备', '未設定通知裝置'))}</span>`)}</ul>`;
    h += `<h3>${esc(T('Today', '今天', '今天'))}</h3>`;
    h += w.today.length ? '<ul>' + w.today.slice().reverse().map(x => row(esc(clock(x.t)), esc(x.what))).join('') + '</ul>'
      : `<p class="bov-empty">${esc(T('Nothing to note yet.', '还没有记录。', '還沒有記錄。'))}</p>`;
    return part(T('Watcher', '值守', '值守'), '', h, T('How is the watcher set up, and what did it do today?', '值守怎么设定的？今天做了什么？', '值守怎麼設定的？今天做了什麼？'));
  }

  const part = (title, count, body, q) =>
    `<section><h2><span>${esc(title)}</span><small>${esc(count)}</small></h2>${body}${q ? ask(q) : ''}</section>`;

  // ---- the page ---------------------------------------------------------------------------------------
  let root = null, data = null, busy = false, back = null, timer = 0;
  function build() {
    root = document.createElement('div');
    root.id = 'bstar-ov';
    root.hidden = true;
    root.setAttribute('role', 'dialog');
    root.setAttribute('aria-modal', 'true');
    root.setAttribute('aria-labelledby', 'bov-h');
    // an article, not a div: custom.css frames each [role=dialog]>div (a pop-up's panel), and this is a page
    root.innerHTML = `<article class="bov-in"><header class="bov-top"><div><h1 id="bov-h" tabindex="-1"></h1><p class="bov-date"></p></div>` +
      `<div class="bov-acts"><button type="button" class="bov-btn bov-refresh"></button><button type="button" class="bov-btn bov-close"></button></div></header>` +
      `<div class="bov-grid" aria-live="polite"></div></article>`;
    root.querySelector('.bov-refresh').addEventListener('click', () => load(true));
    root.querySelector('.bov-close').addEventListener('click', close);
    root.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); close(); }
      const go = e.target.closest && e.target.closest('li.bov-go');
      if (go && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); chat(go.dataset.q); }
    });
    root.addEventListener('click', e => {
      const b = e.target.closest('[data-q]');
      if (b && !e.target.closest('a')) chat(b.dataset.q);
    });
    document.body.append(root);
  }
  function chat(q) {
    if (!q) return;
    close();
    location.assign('/?' + new URLSearchParams({ models: 'assistant', q }).toString());
  }
  function draw() {
    root.querySelector('h1').textContent = T('Overview', '概览', '概覽');
    root.querySelector('.bov-date').textContent = dateLine(new Date()) + (data && data.home ? ' · ' + data.home : '');
    const r = root.querySelector('.bov-refresh');
    r.textContent = busy ? T('Loading…', '载入中…', '載入中…') : T('Refresh', '刷新', '重新整理');
    r.disabled = busy;
    root.querySelector('.bov-close').textContent = T('Close', '关闭', '關閉');
    const grid = root.querySelector('.bov-grid');
    if (!data) { grid.innerHTML = `<section><p class="bov-load">${esc(T('Asking your Assistant…', '正在询问助手…', '正在詢問助理…'))}</p></section>`; return; }
    if (data.failed) { grid.innerHTML = `<section><p class="bov-err">${esc(data.failed)}</p></section>`; return; }
    grid.innerHTML = [today(), waiting(), casesPart(), packages(), pricesPart(), moneyPart(), tripsPart(), watcherPart()].join('');
  }
  async function load(fresh) {
    if (busy) return;
    busy = true; draw();
    try {
      const r = await fetch('/api/binarystar/overview' + (fresh ? '?fresh=true' : ''), { credentials: 'same-origin', cache: 'no-store' });
      const j = await r.json().catch(() => ({}));
      data = r.ok ? j : { failed: j.detail || T(`Your Assistant didn't answer (${r.status}).`, `助手没有回应（${r.status}）。`, `助理沒有回應（${r.status}）。`) };
    } catch (e) {
      data = data && !data.failed ? data : { failed: T("Your Assistant didn't answer: are you online?", '助手没有回应：网络连上了吗？', '助理沒有回應：網路連上了嗎？') };
    }
    busy = false; draw();
  }
  function open() {
    if (!root) build();
    if (!root.hidden) return;
    back = document.activeElement;
    root.hidden = false;
    document.documentElement.style.overflow = 'hidden';
    draw();
    root.querySelector('h1').focus();
    load(false);
    timer = setInterval(() => document.visibilityState === 'visible' && load(false), 5 * 60e3);
  }
  function close() {
    if (!root || root.hidden) return;
    root.hidden = true;
    document.documentElement.style.overflow = '';
    clearInterval(timer);
    if (back && back.isConnected) back.focus();
  }
  window.bstarOverview = { open, close };

  // ---- the sidebar row, under Search; Open WebUI draws the sidebar again now and then ----------------
  function place() {
    const search = document.getElementById('sidebar-search-button');
    if (!search || document.getElementById('bstar-overview-button')) return;
    const wrap = search.parentElement;
    const mine = document.createElement('div');
    mine.className = wrap.className;
    const b = document.createElement('button');
    b.type = 'button';
    b.id = 'bstar-overview-button';
    b.className = search.className;
    b.setAttribute('draggable', 'false');
    b.innerHTML = `<div class="self-center flex size-4 shrink-0 items-center justify-center">${ICON}</div>` +
      `<div class="flex flex-1 self-center translate-y-[0.5px]"><div class=" self-center text-[0.8125rem] leading-5"></div></div>`;
    b.querySelector('.leading-5').textContent = T('Overview', '概览', '概覽');
    b.addEventListener('click', open);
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

  // /#overview (the app's shortcut) opens it, and the address goes back to what it was
  if (location.hash === '#overview') {
    history.replaceState(history.state, '', location.pathname + location.search);
    open();
  }
})();
