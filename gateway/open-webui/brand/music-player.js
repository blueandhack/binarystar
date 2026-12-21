/* Binary Star on the chat page: the music player. A song the chat model made (generate_music,
   gateway/open-webui/music.py) is saved as a file of the reply with type "video", which Open WebUI
   shows as a bare <video>: it plays an MP3, but as an empty black box. This puts a player in the
   hub's style beside each one whose name ends in .mp3 (video-player.js leaves those alone; Open
   WebUI's own element stays where Svelte put it, hidden, so a re-render never loses its place):

   - the title, and the style the song was made in (from its file record), on fixed lines, so the
     player has its full height before anything loads and the page never moves;
   - a large Play square; the song's waveform, read once the player is in view (a 4-minute song
     decodes in under a second) and kept for the next time (localStorage bstar-song-peaks): tap or
     drag it to seek, the played part dark;
   - the time, Loop (off by default: these are whole songs), and Save: on a phone the share sheet,
     elsewhere a download named after the song;
   - the "ACE Music" link (acemusic.ai) that ACE Music's licence asks for where its music is played;
   - keys while the player has focus: Space or K play, left and right 5 s, Home and End, L loop;
   - one song or video plays at a time (the bstar-media-play event, which video-player.js shares).
     A song keeps playing when it is scrolled out of view, unlike a video: you can read its lyrics.

   Loaded from index.html after video-player.js (the image build in gateway/compose.yaml). */
(() => {
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const TOUCH = matchMedia('(pointer: coarse)').matches;
  const B = TOUCH ? 44 : 30;                        // button height
  const BARS = 240;                                 // waveform columns kept per song
  const PEAKS = 'bstar-song-peaks';
  const PREFS = 'bstar-song';
  const SRC = '#messages-container video[aria-label$=".mp3" i]:not(.bmp-src)';
  const LINK = 'https://acemusic.ai';

  const css = document.createElement('style');
  css.textContent = `
video.bmp-src{display:none!important}
div:has(>video.bmp-src){flex:1 1 100%;min-width:0}
.bmp{display:grid;grid-template-columns:${TOUCH ? 64 : 56}px minmax(0,1fr);width:min(100%,600px);margin:6px 0;
 border:1px solid var(--app-fg,#111);background:var(--app-bg,#F2F1EC);color:var(--app-fg,#111);outline-offset:2px;
 -webkit-user-select:none;user-select:none;-webkit-touch-callout:none}
.bmp:focus-visible{outline:2px solid var(--app-fg,#111)}
.bmp .bmp-tag{font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
.bmp-play{display:flex;align-items:center;justify-content:center;border:0;border-right:1px solid var(--app-fg,#111);
 background:var(--app-fg,#111);color:var(--app-bg,#F2F1EC);cursor:pointer;padding:0;-webkit-tap-highlight-color:transparent}
.bmp-play:active{opacity:.75}
.bmp-play svg{width:22px;height:22px}
.bmp-main{display:flex;flex-direction:column;min-width:0}
.bmp-head{display:flex;align-items:baseline;gap:10px;padding:9px 10px 0}
.bmp-title{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600;line-height:20px}
.bmp-ace{flex:none;color:inherit;text-decoration:none;border-bottom:1px solid var(--bstar-hair,#ccc);padding-bottom:2px}
.bmp-ace:hover{border-bottom-color:currentColor}
.bmp-style{height:18px;padding:2px 10px 0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12.5px;
 line-height:16px;color:var(--bstar-mute,#777)}
.bmp-wave{position:relative;height:52px;margin:6px 10px 0;cursor:pointer;touch-action:none;outline-offset:2px}
.bmp-wave:focus-visible{outline:2px solid var(--app-fg,#111)}
.bmp-wave canvas{position:absolute;inset:0;width:100%;height:100%}
.bmp-bar{display:flex;align-items:center;gap:4px;padding:${TOUCH ? '2px 6px 4px 10px' : '3px 6px 5px 10px'}}
.bmp-time{flex:1;font-variant-numeric:tabular-nums;white-space:nowrap}
.bmp-time b{font-weight:500}
.bmp-time span{color:var(--bstar-mute,#777)}
.bmp-bar button{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-width:${B}px;height:${B}px;
 padding:0 ${TOUCH ? 8 : 6}px;border:1px solid transparent;background:transparent;color:inherit;font:inherit;cursor:pointer;
 -webkit-tap-highlight-color:transparent}
.bmp-bar button:hover{border-color:var(--bstar-hair,#ccc)}
.bmp-bar button[aria-pressed=true]{background:var(--app-fg,#111);color:var(--app-bg,#fff)}
.bmp-bar button:active{opacity:.55}
.bmp-bar svg{width:15px;height:15px;flex:none}
.bmp-note{color:var(--bstar-mute,#777);white-space:nowrap}
.bmp-note:empty{display:none}
`;
  document.head.append(css);

  const icon = d => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">${d}</svg>`;
  const ICONS = {
    play: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5v11L13 8z" fill="currentColor"/></svg>',
    pause: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5h3v11H4zM9 2.5h3v11H9z" fill="currentColor"/></svg>',
    loop: icon('<path d="M2.5 7V5.5h9.5M10 3.5l2 2-2 2M13.5 9v1.5H4M6 12.5l-2-2 2-2"/>'),
    save: icon('<path d="M8 2v8M4.5 6.5 8 10l3.5-3.5M2.5 11v2.5h11V11"/>'),
  };

  const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } };
  const prefs = Object.assign({ loop: false }, read(PREFS, {}));
  const keep = () => { try { localStorage.setItem(PREFS, JSON.stringify(prefs)); } catch (e) {} };
  const pathOf = src => { try { return new URL(src, location.href).pathname; } catch (e) { return src; } };
  const clock = t => {
    if (!Number.isFinite(t) || t < 0) t = 0;
    const m = Math.floor(t / 60), s = Math.floor(t - m * 60);
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  };

  // Each song's waveform, BARS columns of 0-255, kept for the last 100 songs.
  const stored = read(PEAKS, {});
  function rememberPeaks(src, peaks) {
    stored[pathOf(src)] = btoa(String.fromCharCode(...peaks));
    const ks = Object.keys(stored);
    for (const old of ks.slice(0, Math.max(0, ks.length - 100))) delete stored[old];
    try { localStorage.setItem(PEAKS, JSON.stringify(stored)); } catch (e) {}
  }
  function storedPeaks(src) {
    const s = stored[pathOf(src)];
    if (!s) return null;
    try { return Uint8Array.from(atob(s), c => c.charCodeAt(0)); } catch (e) { return null; }
  }

  // The song's file record (Open WebUI keeps what music.py gave it: the title, style and length).
  const RECORDS = new Map();
  function record(src) {
    const id = (/^\/api\/v1\/files\/([^/]+)\/content/.exec(pathOf(src)) || [])[1];
    if (!id) return Promise.resolve({});
    if (!RECORDS.has(id)) RECORDS.set(id, fetch(`/api/v1/files/${id}`, { credentials: 'same-origin' })
      .then(r => (r.ok ? r.json() : null))
      .then(f => (f && f.meta && f.meta.data) || {})
      .catch(() => ({})));
    return RECORDS.get(id);
  }
  async function blobOf(src) {
    const own = new URL(src, location.href).origin === location.origin;
    const r = await fetch(src, own ? { credentials: 'same-origin' } : {});
    if (!r.ok) throw new Error(String(r.status));
    return r.blob();
  }
  // Decoded at 8 kHz, which is plenty for a picture of the loudness and a tenth of the memory.
  async function peaksOf(blob) {
    const Ctx = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    const ctx = new Ctx(1, 1, 8000);
    const buf = await blob.arrayBuffer();
    const audio = await new Promise((ok, no) => {
      const p = ctx.decodeAudioData(buf, ok, no);     // older Safari answers only through the callbacks
      if (p && p.then) p.then(ok, no);
    });
    const chans = [...Array(audio.numberOfChannels)].map((_, i) => audio.getChannelData(i));
    const n = chans[0].length, per = Math.max(1, Math.floor(n / BARS)), out = new Float32Array(BARS);
    let top = 0;
    for (let b = 0; b < BARS; b++) {
      let sum = 0, count = 0;
      for (const c of chans) for (let i = b * per, end = Math.min(n, i + per); i < end; i += 4) { sum += c[i] * c[i]; count++; }
      out[b] = Math.sqrt(sum / Math.max(1, count));
      top = Math.max(top, out[b]);
    }
    return Uint8Array.from(out, v => Math.round(255 * (top ? v / top : 0)));
  }

  const players = new Set();
  const inView = new IntersectionObserver(es => {
    for (const e of es) if (e.isIntersecting) e.target.__bmp?.wave();
  }, { rootMargin: '300px 0px' });
  document.addEventListener('bstar-media-play', e => {
    for (const p of players) if (p.audio !== e.detail) p.audio.pause();
  });

  function build(orig) {
    orig.classList.add('bmp-src');
    try { orig.pause(); } catch (e) {}
    const root = document.createElement('div');
    root.className = 'bmp';
    root.tabIndex = 0;
    root.setAttribute('role', 'group');
    root.innerHTML =
      `<button type="button" class="bmp-play" data-act="play" aria-label="${T('Play', '播放', '播放')}" title="${T('Play (Space)', '播放（空格）', '播放（空白鍵）')}">${ICONS.play}</button>` +
      '<div class="bmp-main"><div class="bmp-head"><span class="bmp-title"></span>' +
      `<a class="bmp-ace bmp-tag" href="${LINK}" target="_blank" rel="noopener" title="${T('Made with ACE Music', '由 ACE Music 生成', '由 ACE Music 產生')}">ACE Music ↗</a></div>` +
      '<div class="bmp-style"></div>' +
      `<div class="bmp-wave" role="slider" tabindex="0" aria-label="${T('Seek', '进度', '進度')}" aria-valuemin="0" aria-valuemax="0" aria-valuenow="0"><canvas></canvas></div>` +
      '<div class="bmp-bar"><span class="bmp-time bmp-tag"><b>0:00</b> <span>/ 0:00</span></span>' +
      '<span class="bmp-note bmp-tag" role="status"></span>' +
      `<button type="button" data-act="loop" class="bmp-tag" aria-label="${T('Loop', '循环', '循環')}" title="${T('Loop', '循环', '循環')} (L)">${ICONS.loop}</button>` +
      `<button type="button" data-act="save" class="bmp-tag" aria-label="${T('Save the song', '保存歌曲', '儲存歌曲')}" title="${T('Save', '保存', '儲存')}">${ICONS.save}<span>${T('Save', '保存', '儲存')}</span></button>` +
      '</div></div><audio preload="metadata"></audio>';
    const q = s => root.querySelector(s);
    const a = q('audio'), wave = q('.bmp-wave'), canvas = q('canvas'), playBtn = q('.bmp-play');
    const time = q('.bmp-time b'), total = q('.bmp-time span'), note = q('.bmp-note');
    const titleEl = q('.bmp-title'), styleEl = q('.bmp-style');

    let src = '', peaks = null, reading = false, cached = null, raf = 0, dragging = false, noteTimer = 0, seconds = 0;
    const title = () => (orig.getAttribute('aria-label') || 'Song').replace(/\.mp3$/i, '');
    function load() {
      const want = orig.getAttribute('src') || '';
      if (!want || want === src) return;
      src = want;
      cached = null;
      reading = false;
      peaks = storedPeaks(src);
      seconds = 0;
      titleEl.textContent = titleEl.title = title();
      root.setAttribute('aria-label', T(`Song: ${title()}`, `歌曲：${title()}`, `歌曲：${title()}`));
      styleEl.textContent = styleEl.title = '';
      const mine = src;
      record(src).then(d => {
        if (mine !== src) return;
        if (d.style) styleEl.textContent = styleEl.title = d.style;
        if (d.seconds && !a.duration) { seconds = Number(d.seconds) || 0; paint(); }
      });
      a.src = src;
      a.loop = prefs.loop;
      paint();
    }

    function say(text) {
      note.textContent = text;
      clearTimeout(noteTimer);
      noteTimer = setTimeout(() => { note.textContent = ''; }, 1800);
    }

    /* ---- the waveform ---- */
    function draw() {
      const dpr = window.devicePixelRatio || 1, w = wave.clientWidth, h = wave.clientHeight;
      if (!w || !h) return;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      }
      // The player's text colour as the browser resolved it: a palette's variables can be color-mix(),
      // which a canvas doesn't take. Unplayed bars are the same ink, faint.
      const g = canvas.getContext('2d'), ink = getComputedStyle(root).color || '#111';
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      g.fillStyle = ink;
      const d = duration(), played = d ? Math.min(1, (a.currentTime || 0) / d) : 0;
      const pitch = TOUCH ? 4 : 3, bar = pitch - 1, cols = Math.max(1, Math.floor(w / pitch));
      for (let i = 0; i < cols; i++) {
        const v = peaks ? peaks[Math.min(BARS - 1, Math.floor(i / cols * BARS))] / 255 : 0;
        const bh = Math.max(1, Math.round(v * (h - 2)));
        g.globalAlpha = (i + 0.5) / cols <= played ? 1 : 0.28;
        g.fillRect(i * pitch, Math.round((h - bh) / 2), bar, bh);
      }
      g.globalAlpha = 1;
      if (d) g.fillRect(Math.min(w - 2, Math.round(played * w)), 0, 2, h);
    }
    async function readWave() {
      if (peaks || reading || !src) return;
      reading = true;
      const mine = src;
      try {
        if (!cached) cached = await blobOf(src);
        const p = await peaksOf(cached);
        if (mine !== src) return;
        peaks = p;
        rememberPeaks(src, p);
        draw();
      } catch (e) { /* no waveform: the baseline stays */ }
    }

    const duration = () => (Number.isFinite(a.duration) && a.duration > 0 ? a.duration : seconds);
    function paint() {
      const d = duration(), t = a.currentTime || 0;
      time.textContent = clock(t);
      total.textContent = '/ ' + clock(d);
      wave.setAttribute('aria-valuemax', d.toFixed(0));
      wave.setAttribute('aria-valuenow', t.toFixed(0));
      wave.setAttribute('aria-valuetext', `${clock(t)} of ${clock(d)}`);
      draw();
    }
    function tick() { paint(); raf = a.paused ? 0 : requestAnimationFrame(tick); }
    function state() {
      const playing = !a.paused && !a.ended;
      if (playBtn.dataset.on !== String(playing)) {
        playBtn.dataset.on = String(playing);
        playBtn.innerHTML = playing ? ICONS.pause : ICONS.play;
        playBtn.setAttribute('aria-label', playing ? T('Pause', '暂停', '暫停') : T('Play', '播放', '播放'));
        playBtn.title = playing ? T('Pause (Space)', '暂停（空格）', '暫停（空白鍵）') : T('Play (Space)', '播放（空格）', '播放（空白鍵）');
      }
      q('[data-act=loop]').setAttribute('aria-pressed', String(a.loop));
      if (playing && !raf) raf = requestAnimationFrame(tick);
      paint();
    }

    /* ---- the song's events ---- */
    a.addEventListener('play', () => { document.dispatchEvent(new CustomEvent('bstar-media-play', { detail: a })); state(); });
    for (const ev of ['pause', 'ended', 'seeked', 'timeupdate', 'loadedmetadata', 'durationchange']) a.addEventListener(ev, state);
    a.addEventListener('waiting', () => { note.textContent = T('Loading', '加载中', '載入中'); });
    a.addEventListener('playing', () => { note.textContent = ''; });
    a.addEventListener('error', () => { if (a.getAttribute('src')) note.textContent = T('Could not load it', '无法加载', '無法載入'); });

    /* ---- actions ---- */
    function toggle() {
      if (a.error) { const s = src; src = ''; orig.setAttribute('src', s); load(); }
      if (a.paused || a.ended) a.play().catch(() => {}); else a.pause();
    }
    const seek = t => { const d = duration(); if (!d) return; a.currentTime = Math.max(0, Math.min(d, t)); paint(); };
    async function save() {
      try {
        if (!cached) { say(T('Preparing', '准备中', '準備中')); cached = await blobOf(src); }
        const name = `${title().replace(/[\\/:*?"<>|]+/g, ' ').trim() || 'song'}.mp3`;
        const file = new File([cached], name, { type: cached.type || 'audio/mpeg' });
        if (TOUCH && navigator.canShare && navigator.canShare({ files: [file] })) {
          try { await navigator.share({ files: [file] }); note.textContent = ''; return; }
          catch (e) {
            if (e.name === 'AbortError') { note.textContent = ''; return; }
            if (e.name === 'NotAllowedError') { say(T('Ready: tap Save again', '好了：再点一次保存', '好了：再點一次儲存')); return; }
          }
        }
        const url = URL.createObjectURL(cached);
        const link = document.createElement('a');
        link.href = url; link.download = name;
        document.body.append(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
        say(T('Downloaded', '已下载', '已下載'));
      } catch (e) { say(T('Could not save it', '保存失败', '儲存失敗')); }
    }
    const acts = {
      play: toggle,
      loop: () => { a.loop = prefs.loop = !a.loop; keep(); state(); say(a.loop ? T('Loop on', '循环已开', '循環已開') : T('Loop off', '循环已关', '循環已關')); },
      save,
    };
    root.querySelectorAll('[data-act]').forEach(b => {
      b.addEventListener('click', e => { e.stopPropagation(); acts[b.dataset.act](); });
    });

    /* ---- the waveform as a seek bar ---- */
    const at = e => { const r = wave.getBoundingClientRect(); return (e.clientX - r.left) / r.width * duration(); };
    wave.addEventListener('pointerdown', e => {
      if ((e.pointerType === 'mouse' && e.button !== 0) || !duration()) return;
      e.preventDefault();
      try { wave.setPointerCapture(e.pointerId); } catch (err) {}
      dragging = true;
      seek(at(e));
    });
    wave.addEventListener('pointermove', e => { if (dragging) seek(at(e)); });
    const letGo = () => { dragging = false; };
    wave.addEventListener('pointerup', letGo);
    wave.addEventListener('pointercancel', letGo);

    /* ---- keys ---- */
    root.addEventListener('keydown', e => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.target.closest('button, a') && (e.key === ' ' || e.key === 'Enter')) { e.stopPropagation(); return; }
      const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      const map = {
        ' ': toggle, k: toggle, ArrowLeft: () => seek(a.currentTime - 5), ArrowRight: () => seek(a.currentTime + 5),
        Home: () => seek(0), End: () => seek(duration()), l: acts.loop,
      };
      if (!map[k]) return;
      e.preventDefault();
      e.stopPropagation();                        // Open WebUI's type-to-focus and its shortcuts
      map[k]();
    });

    const api = {
      root, orig, audio: a,
      wave: readWave,
      sync: load,
      redraw: draw,
      drop: () => { a.pause(); a.removeAttribute('src'); a.load(); inView.unobserve(root); root.remove(); players.delete(api); },
    };
    root.__bmp = api;
    orig.__bmp = api;
    players.add(api);
    orig.after(root);
    inView.observe(root);
    load();
    state();
    return api;
  }

  function scan() {
    for (const p of [...players]) {
      if (!p.orig.isConnected) p.drop();
      else if (p.root.previousElementSibling !== p.orig) p.orig.after(p.root);
      else p.sync();
    }
    for (const v of document.querySelectorAll(SRC)) if (!v.__bmp) build(v);
  }
  // Run in the mutation's own microtask, before the page paints, so the bare video never shows.
  new MutationObserver(scan).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['src'] });
  // A new width (a phone turned, the sidebar opened) or palette: draw the waveforms again.
  let queued = false;
  const redraw = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; for (const p of players) p.redraw(); });
  };
  addEventListener('resize', redraw);
  new MutationObserver(redraw).observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-bstar-theme'] });
  scan();
})();
