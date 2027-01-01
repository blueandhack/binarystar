/* Binary Star on the chat page: the Journal, the Assistant's scheduled reports with a page for each day.
   The image build loads this from index.html (gateway/compose.yaml).

   A row under Overview in the sidebar (and /#journal) opens it over the page: a month to pick a day in,
   with a mark for each report (unread, read, or one that didn't finish), and that day's Morning brief,
   Weekly review and Evening wrap-up. The large sentence is the notification the run sent; the parts under
   it come from the report's own headings. Opening a day marks its reports read. Continue in chat opens the
   chat the report is. On a phone the calendar shows the day's week, and a swipe changes the day. It comes
   from open-webui/journal.py, for the signed-in account only, with no model asked. */
(() => {
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const lang = () => document.documentElement.lang || undefined;
  const ICON = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" ' +
    'aria-hidden="true"><path d="M4.5 3.5h15v17h-15zM4.5 8.5h15M8 12.5h8M8 16h5"/></svg>';
  const API = '/api/binarystar/journal';

  const style = document.createElement('style');
  style.textContent = `
#bstar-jr{position:fixed;inset:0;z-index:9990;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;background:var(--app-bg);color:var(--app-fg);
 font:16px/1.5 var(--app-font-family);-webkit-overflow-scrolling:touch}
#bstar-jr[hidden],#bstar-jr [hidden]{display:none!important}
#bstar-jr *{box-sizing:border-box;min-width:0}
#bstar-jr .j-in{display:block;max-width:1180px;margin:0 auto;padding:calc(env(safe-area-inset-top) + 28px) max(20px,env(safe-area-inset-right)) calc(env(safe-area-inset-bottom) + 72px) max(20px,env(safe-area-inset-left))}
#bstar-jr button{font:inherit;color:inherit;background:none;border:0;border-radius:0;padding:0;cursor:pointer;text-align:inherit}
#bstar-jr :focus-visible{outline:2px solid var(--bstar-red);outline-offset:2px}
#bstar-jr h1:focus{outline:none}
#bstar-jr .j-m,#bstar-jr .j-btn,#bstar-jr h3{font:600 12px/1.4 var(--font-mono,monospace);letter-spacing:.06em;text-transform:uppercase}
#bstar-jr .j-mute{color:var(--bstar-mute)}
#bstar-jr .j-btn{min-height:44px;padding:8px 14px;border:1px solid var(--app-fg)}
#bstar-jr .j-btn:hover:not(:disabled){background:var(--app-fg);color:var(--app-bg)}
#bstar-jr .j-btn:disabled{opacity:.35;cursor:default}
#bstar-jr .j-top{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;flex-wrap:wrap;padding-bottom:14px;border-bottom:3px solid var(--app-fg)}
#bstar-jr h1{margin:0;font:800 44px/.9 var(--app-font-family);letter-spacing:-.04em;text-transform:uppercase}
#bstar-jr .j-acts{display:flex;gap:8px;flex-wrap:wrap}
#bstar-jr .j-next{min-width:132px;text-align:center}
#bstar-jr .j-cols{display:grid;grid-template-columns:292px minmax(0,1fr);gap:48px;padding-top:22px}
#bstar-jr aside{align-self:start;position:sticky;top:20px}
#bstar-jr .j-mon{display:flex;align-items:center;justify-content:space-between}
#bstar-jr .j-mon button{width:44px;height:44px;text-align:center;font-size:20px}
#bstar-jr .j-mon button:hover:not(:disabled),#bstar-jr button.j-d:hover{background:var(--bstar-hair)}
#bstar-jr .j-mon button:disabled{opacity:.25;cursor:default}
#bstar-jr .j-wk{display:grid;grid-template-columns:repeat(7,1fr)}
#bstar-jr .j-wk.j-h{padding:6px 0;border-bottom:1px solid var(--app-fg);color:var(--bstar-mute);text-align:center}
#bstar-jr .j-d{height:46px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:5px;border-bottom:1px solid var(--bstar-hair);font-size:15px;line-height:1.3;font-variant-numeric:tabular-nums}
#bstar-jr .j-d.j-off{color:color-mix(in oklab,var(--app-fg) 42%,var(--app-bg))}
#bstar-jr .j-d.j-now{font-weight:800;text-decoration:underline;text-underline-offset:3px}
#bstar-jr .j-d.j-sel,#bstar-jr button.j-d.j-sel:hover{background:var(--app-fg);color:var(--app-bg)}
#bstar-jr .j-d i{display:flex;gap:3px;height:6px}
#bstar-jr .j-d b,#bstar-jr .j-key b{display:inline-block;width:6px;height:6px;border:1px solid currentColor;opacity:.55}
#bstar-jr b.j-un{background:currentColor;opacity:1}
#bstar-jr b.j-bad{border-color:var(--bstar-red);background:var(--bstar-red);opacity:1}
#bstar-jr .j-key{display:flex;gap:6px 16px;flex-wrap:wrap;padding:12px 0;font-size:13px;color:var(--bstar-mute)}
#bstar-jr .j-key b{margin-right:6px;vertical-align:1px}
#bstar-jr .j-find{width:100%;height:44px;border:1px solid var(--app-fg);border-radius:0;padding:0 12px;background:transparent;color:inherit;font:16px/1.3 var(--app-font-family)}
#bstar-jr .j-find::placeholder{color:var(--bstar-mute);opacity:1}
#bstar-jr .j-more{display:none}
#bstar-jr .j-day{display:flex;align-items:flex-end;gap:18px;padding-bottom:16px}
#bstar-jr .j-day strong{font-weight:800;font-size:104px;line-height:.78;letter-spacing:-.06em;font-variant-numeric:tabular-nums;min-width:118px}
#bstar-jr h2{margin:0;font-weight:700;font-size:24px;line-height:1.15;letter-spacing:-.01em}
#bstar-jr .j-day p{margin:0;color:var(--bstar-mute)}
#bstar-jr .j-day nav{margin-left:auto;display:flex;gap:8px}
#bstar-jr .j-r{display:block;border-top:2px solid var(--app-fg);padding:12px 0 36px}
#bstar-jr .j-eh{display:flex;gap:6px 16px;flex-wrap:wrap}
#bstar-jr .j-eh :last-child{margin-left:auto}
#bstar-jr .j-gist{margin:16px 0 20px;font-weight:700;font-size:27px;line-height:1.2;letter-spacing:-.018em;max-width:27em;text-wrap:pretty;overflow-wrap:anywhere}
#bstar-jr .j-lead{margin:-8px 0 20px;font-size:18px;line-height:1.4;max-width:42em;text-wrap:pretty;overflow-wrap:anywhere}#bstar-jr .j-alone{margin-top:16px;font-weight:600}
#bstar-jr .j-sec{display:grid;grid-template-columns:136px minmax(0,1fr);gap:16px;border-top:1px solid var(--bstar-hair);padding:12px 0}
#bstar-jr h3{margin:3px 0 0;overflow-wrap:break-word}
#bstar-jr .j-txt{max-width:66ch;overflow-wrap:anywhere}
#bstar-jr .j-txt p{margin:0;padding:2px 0 6px}
#bstar-jr .j-txt .j-l1{padding-left:18px}#bstar-jr .j-txt .j-l2{padding-left:36px}
#bstar-jr .j-txt b{font-weight:700}#bstar-jr .j-txt code{font:.9em var(--font-mono,monospace)}
#bstar-jr .j-txt a{color:inherit;text-decoration:underline;text-underline-offset:2px}
#bstar-jr .j-go{margin-top:12px}
#bstar-jr .j-note{margin:14px 0 0;color:var(--bstar-mute)}#bstar-jr .j-red{color:var(--bstar-red)}
#bstar-jr .j-hit{display:grid;grid-template-columns:136px minmax(0,1fr);gap:16px;width:100%;padding:14px 0;border-top:1px solid var(--bstar-hair);overflow-wrap:anywhere}
#bstar-jr .j-hit:hover>:last-child{text-decoration:underline;text-underline-offset:3px}
#bstar-jr mark{background:var(--app-fg);color:var(--app-bg)}
#bstar-journal-button .j-n{margin-left:auto;align-self:center;padding:3px 5px;background:var(--app-fg);color:var(--app-bg);font:600 11px/1 var(--font-mono,monospace)}
@media (max-width:860px){#bstar-jr .j-cols{grid-template-columns:240px minmax(0,1fr);gap:28px}
 #bstar-jr .j-sec,#bstar-jr .j-hit{grid-template-columns:minmax(0,1fr);gap:4px}
 #bstar-jr .j-day{flex-wrap:wrap}#bstar-jr .j-day nav{margin-left:0;width:100%}}
@media (max-width:660px){#bstar-jr h1{font-size:34px}#bstar-jr .j-in{padding-bottom:calc(env(safe-area-inset-bottom) + 96px)}
 #bstar-jr .j-cols{grid-template-columns:minmax(0,1fr);gap:22px;padding-top:12px}#bstar-jr aside{position:static}
 #bstar-jr .j-more{display:block;width:100%;text-align:center;min-height:44px}#bstar-jr .j-d{height:52px}
 #bstar-jr aside:not(.j-open) :is(.j-wk:not(.j-h):not(.j-cur),.j-key,.j-find){display:none}
 #bstar-jr .j-day strong{font-size:84px;min-width:96px}#bstar-jr .j-gist{font-size:23px}
 #bstar-jr .j-day nav{position:fixed;z-index:2;inset:auto 0 0;padding:8px 16px calc(8px + env(safe-area-inset-bottom));background:var(--app-bg);border-top:1px solid var(--app-fg)}
 #bstar-jr .j-day nav .j-btn{flex:1;text-align:center}}`;
  document.head.append(style);

  // ---- words ------------------------------------------------------------------------------------------
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const NAME = { 'morning-brief': () => T('Morning brief', '晨间简报', '晨間簡報'), 'weekly-review': () => T('Weekly review', '每周回顾', '每週回顧'),
    'evening-wrapup': () => T('Evening wrap-up', '晚间小结', '晚間小結') };
  const date = t => new Date(t * 1000);
  const key = d => d.getFullYear() * 1e4 + (d.getMonth() + 1) * 100 + d.getDate();
  const add = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  const say = (d, o) => d.toLocaleDateString(lang(), o);
  const clock = t => date(t).toLocaleTimeString(lang(), { hour: 'numeric', minute: '2-digit' });

  // ---- a report's Markdown. Its words can come from other people's mail: everything is escaped, a link
  // must be http(s), and a picture is only its description (loading it would tell its sender) ------------
  function inline(s) {
    const keep = [], put = h => `\u0000${keep.push(h) - 1}\u0000`;
    s = String(s).replace(/\u0000/g, '')
      .replace(/`([^`]+)`/g, (m, c) => put(`<code>${esc(c)}</code>`))
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)[^)]*\)/g, (m, t, u) => put(`<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(t.replace(/\*\*|`/g, ''))}</a>`))
      .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1');
    s = esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/(^|[\s(])[*_]([^*_\s][^*_]*)[*_](?=[\s).,;:!?]|$)/g, '$1$2');
    return s.replace(/\u0000(\d+)\u0000/g, (m, i) => keep[i]);
  }
  // -> [{h: heading or '', rows: [{l: depth, html}]}]. A heading is "## Mail", a line that is only
  // "**Mail**", or the start of "**Mail:** two need an answer" (how briefs were written before the prompts asked for ##)
  function parts(md) {
    const out = [{ h: '', rows: [] }];
    const open = h => out.push({ h: h.replace(/\*\*|[:：]\s*$/g, '').trim(), rows: [] });
    for (const raw of String(md || '').split('\n')) {
      const line = raw.trim();
      let m;
      if (!line || /^([-*_])(\s*\1){2,}$/.test(line) || /^\|?[\s:|-]+\|[\s:|-]*$/.test(line)) continue;
      if ((m = /^#{1,6}\s+(.+?)\s*#*$/.exec(line))) { open(m[1]); continue; }
      if ((m = /^\*\*([^*]+)\*\*[^\p{L}\p{N}]*$/u.exec(line))) { open(m[1]); continue; }
      if ((m = /^\*\*([^*]{1,40}?)(?:[:：]\*\*|\*\*[:：])\s*(.+)$/.exec(line))) { open(m[1]); out.at(-1).rows.push({ l: 0, html: inline(m[2]) }); continue; }
      const deep = Math.min(2, Math.floor(raw.replace(/\t/g, '  ').match(/^ */)[0].length / 2));
      const item = /^(?:[-*+•]|(\d+[.)]))\s+(.+)$/.exec(line);
      const text = item ? (item[1] ? item[1] + ' ' : '') + item[2] : line.startsWith('|') ? line.replace(/^\||\|$/g, '').split('|').map(c => c.trim()).filter(Boolean).join(' · ') : line.replace(/^>\s*/, '');
      out.at(-1).rows.push({ l: item ? deep : 0, html: inline(text) });
    }
    // the report's own title ("Morning brief, Thursday") says what the page already does
    const full = out.filter(p => p.h || p.rows.length);
    if (full.length > 1 && full[0].h && !full[0].rows.length) full.shift();
    return full.filter(p => p.rows.length || p.h);
  }
  const body = md => parts(md).map(p => `<div class="j-sec"><h3>${esc(p.h)}</h3><div class="j-txt">${p.rows.map(r => `<p${r.l ? ` class="j-l${r.l}"` : ''}>${r.html}</p>`).join('')}</div></div>`).join('');

  // ---- what is there ----------------------------------------------------------------------------------
  let root = null, list = [], next = [], days = new Map(), texts = {}, failed = '', loaded = false;
  let sel = new Date(), month = null, back = null, timer = 0, query = '', asking = 0;
  const $ = q => root.querySelector(q);
  const first = () => list.length ? date(list[0].t) : new Date();
  const unread = () => list.filter(r => r.unread);
  const of = d => days.get(key(d)) || [];
  async function api(path, form) {
    const r = await fetch(API + path, { credentials: 'same-origin', cache: 'no-store',
      ...(form ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(form) } : {}) });
    if (!r.ok) throw new Error(T(`The chat page said ${r.status}.`, `聊天页面返回 ${r.status}。`, `聊天頁面傳回 ${r.status}。`));
    return r.json();
  }
  async function refresh() {
    try {
      const j = await api('');
      for (const r of j.reports) { const old = list.find(o => o.id && o.id === r.id); if (old && (old.state !== r.state || old.replies !== r.replies)) delete texts[r.id]; }
      list = j.reports; next = j.next; loaded = true; failed = '';
      days = new Map();
      for (const r of list) { const k = key(date(r.t)); days.set(k, [...(days.get(k) || []), r]); }
    } catch (e) { failed = e.message; }
    badge();
  }

  // ---- the page ---------------------------------------------------------------------------------------
  function build() {
    root = document.createElement('div');
    root.id = 'bstar-jr';
    root.hidden = true;
    root.setAttribute('role', 'dialog');
    root.setAttribute('aria-modal', 'true');
    root.setAttribute('aria-labelledby', 'j-h');
    // an article, not a div: custom.css frames each [role=dialog]>div (a pop-up's panel), and this is a page
    root.innerHTML = `<article class="j-in"><header class="j-top"><h1 id="j-h" tabindex="-1">${esc(T('Journal', '日志', '日誌'))}</h1><div class="j-acts">` +
      `<button type="button" class="j-btn j-next"></button><button type="button" class="j-btn j-today">${esc(T('Today', '今天', '今天'))}</button>` +
      `<button type="button" class="j-btn j-close">${esc(T('Close', '关闭', '關閉'))}</button></div></header><div class="j-cols">` +
      `<aside><div class="j-cal"></div><button type="button" class="j-m j-more"></button><div class="j-key"><span><b class="j-un"></b>${esc(T('Unread', '未读', '未讀'))}</span>` +
      `<span><b></b>${esc(T('Read', '已读', '已讀'))}</span><span><b class="j-bad"></b>${esc(T('Didn’t finish', '未完成', '未完成'))}</span></div>` +
      `<input class="j-find" type="search" placeholder="${esc(T('Search the journal', '搜索日志', '搜尋日誌'))}" aria-label="${esc(T('Search the journal', '搜索日志', '搜尋日誌'))}"></aside>` +
      `<section class="j-page" aria-live="polite"></section></div></article>`;
    more();
    root.addEventListener('click', click);
    root.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
      const n = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (n && e.target.tagName !== 'INPUT' && !e.metaKey && !e.ctrlKey && !e.altKey && !query) { e.preventDefault(); step(n); }
    });
    $('.j-find').addEventListener('input', e => search(e.target.value.trim()));
    let x = 0, y = 0;
    const page = $('.j-page');
    page.addEventListener('touchstart', e => { x = e.touches.length === 1 ? e.touches[0].clientX : NaN; y = e.touches[0].clientY; }, { passive: true });
    page.addEventListener('touchend', e => {
      const dx = e.changedTouches[0].clientX - x, dy = e.changedTouches[0].clientY - y;
      // not from the very edge: that is the phone's own Back
      if (!query && x > 24 && Math.abs(dx) > 70 && Math.abs(dx) > 2 * Math.abs(dy)) step(dx < 0 ? 1 : -1);
    }, { passive: true });
    document.body.append(root);
  }
  const more = () => { $('.j-more').textContent = $('aside').classList.contains('j-open') ? T('Show week only', '只看本周', '只看本週') : T('Month and search', '月历与搜索', '月曆與搜尋'); };
  function click(e) {
    const b = e.target.closest('button');
    if (!b) return;
    const s = b.dataset;
    if (s.day) { show(new Date(+s.day)); if (b.classList.contains('j-hit')) root.scrollTo(0, 0); }
    else if (s.month) { month = new Date(month.getFullYear(), month.getMonth() + +s.month, 1); calendar(); }
    else if (s.step) step(+s.step);
    else if (s.chat) location.assign('/c/' + encodeURIComponent(s.chat));
    else if (b.classList.contains('j-close')) close();
    else if (b.classList.contains('j-today')) show(new Date());
    else if (b.classList.contains('j-next') && unread().length) { show(date(unread()[0].t)); root.scrollTo(0, 0); }
    else if (b.classList.contains('j-more')) { $('aside').classList.toggle('j-open'); more(); }
    else if (b.classList.contains('j-again')) { failed = ''; draw(); open2(); }
  }
  // the day before or after, skipping days with no report (today always counts)
  function near(n) {
    const today = key(new Date()), all = [...new Set([...days.keys(), today])].sort((a, b) => a - b), k = key(sel);
    const got = n < 0 ? all.filter(x => x < k).pop() : all.find(x => x > k);
    return got && new Date(Math.floor(got / 1e4), Math.floor(got / 100) % 100 - 1, got % 100);
  }
  function step(n) { const d = near(n); if (d) { show(d); root.scrollTo(0, 0); } }

  function calendar() {
    const now = new Date(), a = first(), had = root.contains(document.activeElement) && document.activeElement.dataset;
    const same = had && (had.day ? `[data-day="${had.day}"]` : had.month ? `[data-month="${had.month}"]` : '');
    const start = add(month, -((month.getDay() + 6) % 7));
    const months = d => d.getFullYear() * 12 + d.getMonth();
    let h = `<div class="j-mon"><button type="button" data-month="-1" aria-label="${esc(T('Previous month', '上个月', '上個月'))}"${months(month) <= months(a) ? ' disabled' : ''}>←</button>` +
      `<span class="j-m">${esc(say(month, { month: 'long', year: 'numeric' }))}</span>` +
      `<button type="button" data-month="1" aria-label="${esc(T('Next month', '下个月', '下個月'))}"${months(month) >= months(now) ? ' disabled' : ''}>→</button></div>` +
      `<div class="j-wk j-h j-m">${Array.from({ length: 7 }, (_, i) => `<span>${esc(say(add(start, i), { weekday: 'narrow' }))}</span>`).join('')}</div>`;
    const week = key(sel);
    for (let w = 0; w < 6; w++) {
      const ds = Array.from({ length: 7 }, (_, i) => add(start, w * 7 + i)), rs = ds.map(of);
      h += `<div class="j-wk${ds.some(d => key(d) === week) ? ' j-cur' : ''}">` + ds.map((d, i) => {
        const k = key(d), today = k === key(now), on = k === week, live = rs[i].length || today;
        const cls = 'j-d' + (!live || d.getMonth() !== month.getMonth() ? ' j-off' : '') + (on ? ' j-sel' : '') + (today ? ' j-now' : '');
        const marks = rs[i].map(r => `<b${r.state === 'failed' ? ' class="j-bad"' : r.unread ? ' class="j-un"' : ''}></b>`).join('');
        const label = say(d, { weekday: 'long', month: 'long', day: 'numeric' }) + (rs[i].some(r => r.unread) ? ', ' + T('unread', '未读', '未讀') : '');
        return live ? `<button type="button" class="${cls}" data-day="${+d}" aria-label="${esc(label)}"${on ? ' aria-current="date"' : ''}>${d.getDate()}<i>${marks}</i></button>`
          : `<span class="${cls}">${d.getDate()}<i></i></span>`;
      }).join('') + '</div>';
    }
    // on a phone only the day's week shows; paging to another month opens the whole calendar
    $('.j-cal').innerHTML = h;
    if (same && $(same)) $(same).focus({ preventScroll: true });
    const n = unread().length;
    $('.j-next').textContent = n ? T(`${n} unread →`, `${n} 篇未读 →`, `${n} 篇未讀 →`) : T('All read', '全部已读', '全部已讀');
    $('.j-next').disabled = !n;
    $('.j-today').disabled = week === key(now) && !query;
  }
  // a short notification is the headline whole; of a long one, its first sentence, with the rest under it
  function headline(gist) {
    const s = gist.replace(/\s*\n\s*/g, ' ').trim();
    if (!s) return '<div style="height:12px"></div>';
    const m = s.length > 130 && /^(.{12,130}?(?:[.!?;](?=\s)|[。！？；]))\s*(.+)$/u.exec(s);
    if (m) return `<p class="j-gist">${inline(m[1].replace(/[;；]$/, ''))}</p><p class="j-lead">${inline(m[2])}</p>`;
    return `<p class="${s.length > 130 ? 'j-lead j-alone' : 'j-gist'}">${inline(s)}</p>`;
  }
  function report(r) {
    const t = texts[r.id];
    let h = `<div class="j-r"><div class="j-eh j-m"><span>${esc(clock(r.t))}</span><span>${esc(NAME[r.kind]())}</span>` +
      (r.replies ? `<span class="j-mute">${esc(r.replies === 1 ? T('1 reply', '1 条回复', '1 則回覆') : T(`${r.replies} replies`, `${r.replies} 条回复`, `${r.replies} 則回覆`))}</span>` : '') + '</div>';
    if (r.soon) return h + `<p class="j-note">${esc(T('Not written yet.', '还没有写。', '還沒有寫。'))}</p></div>`;
    if (r.state === 'writing') h += `<p class="j-note">${esc(T('The Assistant is writing this now.', '助手正在写。', '助理正在寫。'))}</p>`;
    if (r.state === 'failed') h += `<p class="j-note j-red">${esc(T('This one didn’t finish.', '这一篇没有完成。', '這一篇沒有完成。'))}</p>`;
    if (r.id && r.state !== 'writing') {
      if (!t) h += `<p class="j-note">${esc(T('Loading…', '载入中…', '載入中…'))}</p>`;
      else if (t.error) h += `<p class="j-note j-red">${esc(t.error)}</p>`;
      else h += headline(t.gist) + body(t.text);
    }
    return h + (r.id ? `<button type="button" class="j-btn j-go" data-chat="${esc(r.id)}">${esc(T('Continue in chat', '在聊天中继续', '在聊天中繼續'))} →</button>` : '') + '</div>';
  }
  function draw() {
    const page = $('.j-page'), focus = document.activeElement && page.contains(document.activeElement) && document.activeElement.dataset.step;
    calendar();
    if (query) return;
    const soon = next.filter(n => key(date(n.t)) === key(sel) && n.t * 1000 > Date.now()).map(n => ({ ...n, id: null, soon: true }));
    const all = [...of(sel), ...soon].sort((a, b) => a.t - b.t);
    page.innerHTML = `<div class="j-day"><strong>${sel.getDate()}</strong><div><h2>${esc(say(sel, { weekday: 'long' }))}</h2><p>${esc(say(sel, { month: 'long', year: 'numeric' }))}</p></div>` +
      `<nav><button type="button" class="j-btn" data-step="-1"${near(-1) ? '' : ' disabled'}>← ${esc(T('Earlier', '更早', '更早'))}</button>` +
      `<button type="button" class="j-btn" data-step="1"${near(1) ? '' : ' disabled'}>${esc(T('Later', '更晚', '更晚'))} →</button></nav></div>` +
      (failed ? `<div class="j-r"><p class="j-note j-red">${esc(T('The Journal didn’t load. ', '日志无法载入。', '日誌無法載入。') + failed)}</p><button type="button" class="j-btn j-go j-again">${esc(T('Try again', '重试', '重試'))}</button></div>` : '') +
      (all.length ? all.map(report).join('') : failed ? '' : `<div class="j-r"><p class="j-note">${esc(!loaded ? T('Loading…', '载入中…', '載入中…')
        : list.length ? T('No reports on this day.', '这一天没有报告。', '這一天沒有報告。')
          : T('Your Assistant’s briefs will show here. Connect Gmail in Settings → Preferences to get a Morning brief.', '助手的简报会显示在这里。在 设置 → 偏好 中连接 Gmail，即可收到晨间简报。', '助理的簡報會顯示在這裡。在 設定 → 偏好 中連接 Gmail，即可收到晨間簡報。'))}</p></div>`);
    if (focus) { const b = page.querySelector(`[data-step="${focus}"]`); (b.disabled ? $('h1') : b).focus({ preventScroll: true }); }
  }
  async function show(d) {
    sel = add(d, 0);
    month = new Date(sel.getFullYear(), sel.getMonth(), 1);
    query = ''; asking++; $('.j-find').value = '';
    draw();
    const mine = of(sel).filter(r => r.id && r.state !== 'writing'), want = mine.filter(r => !texts[r.id] || texts[r.id].error).map(r => r.id);
    if (want.length) {
      try {
        const got = (await api('/reports?ids=' + want.map(encodeURIComponent).join(','))).reports;
        for (const id of want) texts[id] = got[id] || { error: T('This report is gone: its chat was deleted.', '这篇报告已不在：对话已删除。', '這篇報告已不在：對話已刪除。') };
      } catch (e) { for (const id of want) texts[id] = { error: e.message }; }
      if (key(sel) === key(d)) draw();
    }
    // read once its words are on the page, not when they failed to load or the person has moved on
    const fresh = mine.filter(r => r.unread && texts[r.id] && !texts[r.id].error);
    if (fresh.length && !root.hidden && key(sel) === key(d)) {
      try { await api('/read', { ids: fresh.map(r => r.id) }); for (const r of fresh) r.unread = false; } catch (e) { return; }
      calendar(); badge();
    }
  }
  function search(q) {
    query = q;
    const turn = ++asking;
    if (!q) { draw(); return; }
    setTimeout(async () => {
      if (turn !== asking) return;
      let found = [], bad = '';
      try { found = (await api('/search?q=' + encodeURIComponent(q))).found; } catch (e) { bad = e.message; }
      if (turn !== asking) return;
      const hit = s => { const i = s.toLowerCase().indexOf(q.toLowerCase()); return i < 0 ? esc(s) : esc(s.slice(0, i)) + '<mark>' + esc(s.slice(i, i + q.length)) + '</mark>' + esc(s.slice(i + q.length)); };
      $('.j-today').disabled = false;
      $('.j-page').innerHTML = `<p class="j-m ${bad ? 'j-red' : 'j-mute'}" style="margin:0 0 14px">${esc(bad || (found.length === 1 ? T('1 report found', '找到 1 篇', '找到 1 篇') : T(`${found.length} reports found`, `找到 ${found.length} 篇`, `找到 ${found.length} 篇`)))}</p>` +
        found.map(f => `<button type="button" class="j-hit" data-day="${f.t * 1000}"><span class="j-m">${esc(say(date(f.t), { month: 'short', day: 'numeric' }))}<br><span class="j-mute">${esc(NAME[f.kind]())}</span></span><span>${hit(f.line)}</span></button>`).join('');
    }, 250);
  }
  async function open2() { await refresh(); if (!root.hidden && !query) show(sel); }
  function open() {
    if (!root) build();
    if (!root.hidden) return;
    back = document.activeElement;
    root.hidden = false;
    document.documentElement.style.overflow = 'hidden';
    show(new Date());
    $('h1').focus();
    open2();
  }
  function close() {
    if (!root || root.hidden) return;
    root.hidden = true;
    asking++;
    document.documentElement.style.overflow = '';
    if (back && back.isConnected) back.focus();
  }
  window.bstarJournal = { open, close, parts, inline };

  // ---- the sidebar row, under Overview; Open WebUI draws the sidebar again now and then ---------------
  function badge() {
    const b = document.getElementById('bstar-journal-button');
    if (!b) return;
    const n = unread().length, el = b.querySelector('.j-n');
    el.hidden = !n;
    if (el.textContent !== String(n)) el.textContent = n;
    b.setAttribute('aria-label', T('Journal', '日志', '日誌') + (n ? `, ${n} ${T('unread', '未读', '未讀')}` : ''));
  }
  function place() {
    const after = document.getElementById('bstar-overview-button');
    if (!after || document.getElementById('bstar-journal-button')) return;
    const mine = document.createElement('div');
    mine.className = after.parentElement.className;
    const b = document.createElement('button');
    b.type = 'button';
    b.id = 'bstar-journal-button';
    b.className = after.className;
    b.setAttribute('draggable', 'false');
    b.innerHTML = `<div class="self-center flex size-4 shrink-0 items-center justify-center">${ICON}</div>` +
      `<div class="flex flex-1 self-center translate-y-[0.5px]"><div class=" self-center text-[0.8125rem] leading-5"></div></div><span class="j-n" hidden></span>`;
    b.querySelector('.leading-5').textContent = T('Journal', '日志', '日誌');
    b.addEventListener('click', open);
    mine.append(b);
    after.parentElement.after(mine);
    badge();
    if (!timer) {      // signed in: count the unread ones now, and while the page is in view
      timer = setInterval(tick, 5 * 60e3);
      document.addEventListener('visibilitychange', tick);
      refresh();
    }
  }
  let last = Date.now();
  async function tick() {
    if (document.visibilityState !== 'visible' || Date.now() - last < 60e3) return;
    last = Date.now();
    await refresh();
    if (root && !root.hidden && !query) show(sel);
  }
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; place(); });
  }).observe(document.body, { childList: true, subtree: true });
  place();

  // /#journal opens it, and the address goes back to what it was
  if (location.hash === '#journal') {
    history.replaceState(history.state, '', location.pathname + location.search);
    open();
  }
})();
