/* Binary Star on the chat page: how far along a picture or video is, and when it will be done.

   While one is being made, its message shows the status line the server sends at the start
   ("Making the picture", "Changing the picture", "Making the video", "Making the song";
   gateway/open-webui/progress.py).
   Under that line this draws a bar and the numbers, asked each second from
   GET /api/binarystar/progress: the percent, the time left, the sampling step, the time so far.
   With no estimate yet (the first job of its model and size, or past the usual time) the bar runs
   without a percent and only the time so far shows.

   It asks only while such a line is on the page, and the bar goes when the line does: the server
   ends each job with a done line ("Video made in 2 min 3 s"). Styles are in custom.css.

   In Chinese (lang.js) the numbers are in Chinese, and so are the server's lines: it writes them in
   English, and Open WebUI shows a tool's status line as it came, so this rewrites each one on the
   page ("Making the picture" → "正在生成图片"). It changes the text node itself, which Open WebUI
   keeps writing to, and remembers the English, by which it finds a running job. */
(() => {
  const ROUTE = '/api/binarystar/progress';
  const EVERY = 1000;
  const WORDS = { 'Making the picture': 'picture', 'Changing the picture': 'edit', 'Making the video': 'video',
    'Making the song': 'song' };
  const send = window.fetch;
  let asking = false;
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const LANG = () => (window.bstarLang ? window.bstarLang() : 'en');

  const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

  function timeLeft(s) {
    if (s < 5) return T('a few seconds left', '还剩几秒', '還剩幾秒');
    if (s < 60) { const n = Math.ceil(s / 5) * 5; return T(`about ${n} s left`, `约剩 ${n} 秒`, `約剩 ${n} 秒`); }
    let m = Math.floor(s / 60), r = Math.round((s % 60) / 10) * 10;
    if (r === 60) { m += 1; r = 0; }
    return T(`about ${m} min${r ? ` ${r} s` : ''} left`, `约剩 ${m} 分${r ? ` ${r} 秒` : '钟'}`, `約剩 ${m} 分${r ? ` ${r} 秒` : '鐘'}`);
  }

  function words(job) {
    const out = [];
    if (job.percent != null) out.push(`${job.percent}%`);
    if (job.left != null) out.push(timeLeft(job.left));
    // a song's first pass is its music tokens (thousands), the second its 15 steps (music.py)
    if (job.stage === 'sampling' && job.steps > 100) out.push(T(`token ${job.step} of ${job.steps}`, `词元 ${job.step}/${job.steps}`, `詞元 ${job.step}/${job.steps}`));
    else if (job.stage === 'sampling' && job.steps) out.push(T(`step ${job.step} of ${job.steps}`, `第 ${job.step}/${job.steps} 步`, `第 ${job.step}/${job.steps} 步`));
    else if (job.stage === 'animating') out.push(T('animating', '制作动画中', '製作動畫中'));
    else if (job.stage === 'finishing') out.push(T('finishing', '收尾中', '收尾中'));
    else if (job.stage === 'starting') out.push(T('loading', '加载中', '載入中'));
    out.push(T(`${clock(job.elapsed)} so far`, `已用 ${clock(job.elapsed)}`, `已用 ${clock(job.elapsed)}`));
    return out;
  }

  // The server's status lines in Chinese. progress.py writes them (WORDS, SEVERAL): a start line, a
  // done line with the model and the time, and a line for a job that stopped.
  const THING = { picture: ['图片', '圖片'], change: ['图片', '圖片'], video: ['视频', '影片'], song: ['歌曲', '歌曲'] };
  const COUNT = { picture: ['张', '張'], change: ['张', '張'], video: ['个', '個'], song: ['首', '首'] };
  const START = { 'Making the picture': ['正在生成图片', '正在產生圖片'], 'Changing the picture': ['正在修改图片', '正在修改圖片'],
    'Making the video': ['正在生成视频', '正在產生影片'], 'Making the song': ['正在生成歌曲', '正在產生歌曲'] };
  function took(t, h) {             // "1 min 3 s" → "1 分 3 秒"
    return t.replace(/(\d+) min(?= \d)/, '$1 分').replace(/(\d+) min$/, h ? '$1 分鐘' : '$1 分钟').replace(/(\d+) s$/, '$1 秒');
  }
  function chinese(en, h) {
    const i = h ? 1 : 0, make = (k) => (k === 'change' ? '修改' : h ? '產生' : '生成'), spent = h ? '耗時' : '用时';
    if (START[en]) return START[en][i];
    let m = /^(Picture|Video|Song) (made|changed)(?: by (.+?))? in (\d+ s|\d+ min(?: \d+ s)?)$/.exec(en);
    if (m) {
      const k = m[2] === 'changed' ? 'change' : m[1].toLowerCase(), thing = THING[k][i];
      return (m[3] ? `${thing}由 ${m[3]} ${make(k)}` : `${thing}已${make(k)}`) + `，${spent} ${took(m[4], h)}`;
    }
    m = /^(\d+) (pictures|videos|songs) (made|changed)(?: by (.+?))? in (\d+ s|\d+ min(?: \d+ s)?)$/.exec(en);
    if (m) {
      const k = m[3] === 'changed' ? 'change' : m[2].slice(0, -1), n = `${m[1]} ${COUNT[k][i]}${THING[k][i]}`;
      return (m[4] ? `${n}由 ${m[4]} ${make(k)}` : `已${make(k)} ${n}`) + `，${spent} ${took(m[5], h)}`;
    }
    m = /^The (picture|change|video|song) stopped after (\d+ s|\d+ min(?: \d+ s)?)(?: \((.+)\))?$/.exec(en);
    if (m) {
      const k = m[1];
      return `${THING[k][i]}${make(k)} ${took(m[2], h)}${h ? '後' : '后'}中止` + (m[3] ? `（${m[3]}）` : '');
    }
    return null;
  }
  const SAID = new WeakMap();       // text node -> {en, out}: the server's English, and what this put there
  const english = (el) => {
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let s = '', n;
    while ((n = w.nextNode())) { const r = SAID.get(n); s += r && r.out === n.data ? r.en : n.data; }
    return s.trim();
  };
  function translate() {
    const l = LANG();
    if (l === 'en') return;
    for (const el of document.querySelectorAll('.status-description')) {
      const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let n;
      while ((n = w.nextNode())) {
        const r = SAID.get(n);
        if (r && r.out === n.data) continue;
        const en = n.data.trim(), out = en && chinese(en, l === 'hant');
        if (!out) continue;
        SAID.set(n, { en, out });
        n.data = out;
      }
    }
  }
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; translate(); });
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });

  // The status lines of jobs still running, each with the message it belongs to.
  function lines() {
    const found = [];
    document.querySelectorAll('.status-description .shimmer').forEach((el) => {
      const kind = WORDS[english(el)];
      const row = el.closest('.relative.w-full');
      const message = el.closest('[id^="message-"]');
      if (kind && row && message) found.push({ kind, row, message: message.id.slice('message-'.length) });
    });
    return found;
  }

  function draw(row, job) {
    let box = row.nextElementSibling;
    if (!box || !box.classList.contains('bstar-progress')) {
      box = document.createElement('div');
      box.className = 'bstar-progress';
      box.innerHTML = '<div class="bstar-progress-bar"><span></span></div><div class="bstar-progress-text"></div>';
      row.after(box);
    }
    const known = job && job.percent != null;
    box.classList.toggle('bstar-progress-running', !known);
    box.querySelector('.bstar-progress-bar span').style.width = known ? `${job.percent}%` : '';
    // Each part in its own span that never breaks, so a narrow phone wraps only between parts.
    const text = box.querySelector('.bstar-progress-text');
    text.replaceChildren(...(job ? words(job) : []).flatMap((w, i) => {
      const part = document.createElement('span');
      part.textContent = w;
      return i ? [' · ', part] : [part];
    }));
  }

  async function tick() {
    const shown = lines();
    document.querySelectorAll('.bstar-progress').forEach((box) => {
      if (!shown.some((l) => l.row.nextElementSibling === box)) box.remove();
    });
    if (!shown.length || asking) return;
    asking = true;
    try {
      // signed in by the page's cookie: Open WebUI keeps no token in localStorage
      const r = await send.call(window, ROUTE, { cache: 'no-store', credentials: 'same-origin' });
      if (!r.ok) return;
      const { jobs = [] } = await r.json();
      for (const l of shown) {
        const mine = jobs.filter((j) => j.kind === l.kind && j.message === l.message);
        const job = mine[0] || (jobs.filter((j) => j.kind === l.kind).length === 1 ? jobs.find((j) => j.kind === l.kind) : null);
        if (l.row.isConnected) draw(l.row, job);
      }
    } catch (e) {
      /* the next second asks again */
    } finally {
      asking = false;
    }
  }

  setInterval(tick, EVERY);
})();
