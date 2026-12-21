/* Binary Star on the chat page: the video player. Open WebUI shows a made video as the browser's bare
   <video controls>: on an iPhone, Play throws it full-screen; before it loads it is a blank 300 x 150
   box that jumps to the video's shape (the page moves under the reader); on iOS it shows no frame at
   all until played; and there is no loop, slow motion or frame step to look at what a model made.
   This puts a player in the hub's style beside each video in the chat (Open WebUI's own element
   stays where Svelte put it, hidden, so a re-render never loses its place):

   - the model that made it, its size and length in the corner while paused (progress.py keeps the
     model on the file);
   - the video's shape reserved before it loads (the last shape seen for that address, else 640 x 352,
     what both video models make by default), its first frame shown as the poster, played inline;
   - tap or click the picture to play and pause; a large Play square while paused; drag sideways
     across the picture with a finger to scrub, as in Photos;
   - a ruler under it, one tick a second: drag or tap it to seek; the time to a tenth of a second;
   - Loop (on by default: the clips are a few seconds long), speed (1x, 0.5x, 0.25x, 2x), sound, full
     screen with these controls (an iPhone, which has no full screen for a page, uses its own player),
     and Save: on a phone the share sheet ("Save Video" puts it in Photos), elsewhere a download
     named after the chat;
   - keys while the player has focus: Space or K play, left and right a second, comma and period a
     frame, Home and End, M sound, F full screen, L loop;
   - one video or song plays at a time (the bstar-media-play event, shared with music-player.js), and
     a video scrolled out of view pauses.

   Loop, sound and speed are remembered (localStorage bstar-video). Loaded from index.html after the
   other brand scripts (the image build in gateway/compose.yaml). */
(() => {
  const TOUCH = matchMedia('(pointer: coarse)').matches;
  const B = TOUCH ? 44 : 30;                        // button height
  const FPS = 24;                                   // LTX-2.5 and H3 both make 24 frames a second
  const RATES = [1, 0.5, 0.25, 2];
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const SHAPES = 'bstar-video-shapes';
  const PREFS = 'bstar-video';
  const SRC = '#messages-container video:not(.bvp-video):not([aria-label$=".mp3" i])';   // songs: music-player.js

  const css = document.createElement('style');
  css.textContent = `
video.bvp-src{display:none!important}
div:has(>video.bvp-src){flex:1 1 100%;min-width:0}
.bvp{--ar:640/352;--h:${TOUCH ? 'min(62vh,520px)' : '384px'};position:relative;display:flex;flex-direction:column;
 width:min(100%,calc(var(--h) * (var(--ar))));margin:6px 0;border:1px solid var(--app-fg,#111);
 background:var(--app-bg,#F2F1EC);color:var(--app-fg,#111);outline-offset:2px;-webkit-user-select:none;user-select:none;
 -webkit-touch-callout:none}
.bvp:focus-visible{outline:2px solid var(--app-fg,#111)}
.bvp .bvp-tag{font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
.bvp-stage{position:relative;aspect-ratio:var(--ar);background:#0B0B0A;overflow:hidden;cursor:pointer;touch-action:pan-y}
.bvp-video{display:block;width:100%;height:100%;object-fit:contain;pointer-events:none}
.bvp-big{position:absolute;left:50%;top:50%;display:flex;align-items:center;justify-content:center;width:64px;height:64px;
 margin:-32px 0 0 -32px;border:1px solid #F2F1EC;background:rgba(17,17,16,.72);color:#F2F1EC;pointer-events:none;
 transition:opacity .15s}
.bvp-big svg{width:22px;height:22px}
.bvp[data-state=playing] .bvp-big,.bvp[data-state=error] .bvp-big{opacity:0}
.bvp-info{position:absolute;left:8px;top:8px;max-width:calc(100% - 16px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:5px 7px;background:rgba(17,17,16,.72);color:#F2F1EC;pointer-events:none;transition:opacity .15s}
.bvp[data-state=playing] .bvp-info{opacity:0}
.bvp-info:empty{display:none}
.bvp-note{position:absolute;inset:auto 8px 8px auto;padding:5px 7px;background:#F2F1EC;color:#111110;pointer-events:none}
.bvp-note:empty{display:none}
.bvp[data-state=error] .bvp-note{inset:50% auto auto 50%;transform:translate(-50%,-50%);white-space:nowrap}
.bvp-scrub{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);padding:8px 10px;font-size:13px!important;
 background:rgba(17,17,16,.8);color:#F2F1EC;pointer-events:none}
.bvp-scrub:empty{display:none}
.bvp-bar{display:flex;flex-wrap:wrap;align-items:center;gap:${TOUCH ? '2px 4px' : '4px'};padding:${TOUCH ? '4px 6px 6px' : '5px 6px'};
 border-top:1px solid var(--app-fg,#111)}
.bvp-bar button{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-width:${B}px;height:${B}px;padding:0 ${TOUCH ? 8 : 6}px;
 border:1px solid transparent;background:transparent;color:inherit;font:inherit;cursor:pointer;-webkit-tap-highlight-color:transparent}
.bvp-bar button:hover{border-color:var(--bstar-hair,#ccc)}
.bvp-bar button[aria-pressed=true]{background:var(--app-fg,#111);color:var(--app-bg,#fff)}
.bvp-bar button:active{opacity:.55}
.bvp-bar button[hidden]{display:none}
.bvp-bar svg{width:15px;height:15px;flex:none}
.bvp-time{flex:none;min-width:${TOUCH ? 0 : 92}px;font-variant-numeric:tabular-nums;white-space:nowrap}
.bvp-time b{font-weight:500}
.bvp-time span{color:var(--bstar-mute,#777)}
.bvp-rail{position:relative;flex:1 1 120px;height:${B}px;cursor:pointer;touch-action:none;outline-offset:-2px}
.bvp-rail:focus-visible{outline:2px solid var(--app-fg,#111)}
.bvp-track{position:absolute;left:0;right:0;top:50%;height:12px;margin-top:-6px;border:1px solid var(--app-fg,#111);
 background:repeating-linear-gradient(90deg,transparent 0 calc(var(--sec,20%) - 1px),var(--bstar-hair,#ccc) calc(var(--sec,20%) - 1px) var(--sec,20%))}
.bvp-buf{position:absolute;left:0;top:0;bottom:0;background:var(--bstar-hair,#ccc)}
.bvp-fill{position:absolute;left:0;top:0;bottom:0;background:var(--app-fg,#111)}
.bvp-knob{position:absolute;top:50%;width:4px;height:22px;margin:-11px 0 0 -2px;background:var(--app-fg,#111);
 box-shadow:0 0 0 2px var(--app-bg,#fff)}
.bvp-sep{flex:none;width:1px;height:${TOUCH ? 22 : 16}px;margin:0 2px;background:var(--bstar-hair,#ccc)}
.bvp-toast{position:absolute;left:50%;bottom:10px;transform:translateX(-50%);padding:7px 10px;z-index:2;
 background:var(--app-fg,#111);color:var(--app-bg,#fff);pointer-events:none;white-space:nowrap}
.bvp-toast:empty{display:none}
.bvp[data-ended] .bvp-big .bvp-i-play{display:none}
.bvp:not([data-ended]) .bvp-big .bvp-i-again{display:none}
@media (max-width:640px){.bvp [data-wide]{display:none}
 .bvp-rail{order:-1;flex-basis:100%}
 .bvp-time{margin-right:auto}}
.bvp:fullscreen,.bvp:-webkit-full-screen{width:100%;height:100%;margin:0;border:0;background:#0B0B0A;color:#F2F1EC;
 --app-fg:#F2F1EC;--app-bg:#0B0B0A;--bstar-hair:rgba(242,241,236,.22);--bstar-mute:rgba(242,241,236,.6)}
.bvp:fullscreen .bvp-stage,.bvp:-webkit-full-screen .bvp-stage{flex:1;aspect-ratio:auto}
.bvp:fullscreen .bvp-bar,.bvp:-webkit-full-screen .bvp-bar{padding-bottom:max(6px,env(safe-area-inset-bottom));
 padding-left:max(6px,env(safe-area-inset-left));padding-right:max(6px,env(safe-area-inset-right))}
@media (prefers-reduced-motion:reduce){.bvp-big,.bvp-info{transition:none}}
`;
  document.head.append(css);

  const icon = d => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">${d}</svg>`;
  const ICONS = {
    play: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5v11L13 8z" fill="currentColor"/></svg>',
    pause: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5h3v11H4zM9 2.5h3v11H9z" fill="currentColor"/></svg>',
    again: icon('<path d="M3.2 8a4.8 4.8 0 1 0 1.4-3.4M3 2.5v2.8h2.8"/>'),
    loop: icon('<path d="M2.5 7V5.5h9.5M10 3.5l2 2-2 2M13.5 9v1.5H4M6 12.5l-2-2 2-2"/>'),
    sound: icon('<path d="M2.5 6h2.5l3.5-3v10L5 10H2.5z"/><path d="M11 5.5a3.5 3.5 0 0 1 0 5M12.8 3.8a6 6 0 0 1 0 8.4"/>'),
    muted: icon('<path d="M2.5 6h2.5l3.5-3v10L5 10H2.5z"/><path d="m11 6 3.5 4M14.5 6 11 10"/>'),
    full: icon('<path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10"/>'),
    shrink: icon('<path d="M6 2.5V6H2.5M13.5 6H10V2.5M10 13.5V10h3.5M2.5 10H6v3.5"/>'),
    save: icon('<path d="M8 2v8M4.5 6.5 8 10l3.5-3.5M2.5 11v2.5h11V11"/>'),
    back: icon('<path d="M10.5 3.5 6 8l4.5 4.5M4 3.5v9"/>'),
    fwd: icon('<path d="M5.5 3.5 10 8l-4.5 4.5M12 3.5v9"/>'),
  };

  const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } };
  const prefs = Object.assign({ loop: true, muted: false, rate: 1 }, read(PREFS, {}));
  const keep = () => { try { localStorage.setItem(PREFS, JSON.stringify(prefs)); } catch (e) {} };
  // Each address's shape, so a chat opened again reserves the right box before the video loads.
  const shapeKey = src => { try { return new URL(src, location.href).pathname; } catch (e) { return src; } };
  const shapes = read(SHAPES, {});
  function remember(src, w, h) {
    const k = shapeKey(src);
    if (shapes[k] === `${w}/${h}`) return;
    delete shapes[k];
    shapes[k] = `${w}/${h}`;
    const ks = Object.keys(shapes);
    for (const old of ks.slice(0, Math.max(0, ks.length - 200))) delete shapes[old];
    try { localStorage.setItem(SHAPES, JSON.stringify(shapes)); } catch (e) {}
  }

  const clock = t => {
    if (!Number.isFinite(t) || t < 0) t = 0;
    const m = Math.floor(t / 60), s = t - m * 60;
    return `${m}:${s < 10 ? '0' : ''}${s.toFixed(1)}`;
  };

  // The model that made a file, as Open WebUI's file record keeps it (progress.py, labelled): only
  // for its own files, and asked once per file.
  const MADE = new Map();
  function madeBy(src) {
    let id;
    try { id = (/^\/api\/v1\/files\/([^/]+)\/content/.exec(new URL(src, location.href).pathname) || [])[1]; } catch (e) {}
    if (!id) return Promise.resolve('');
    if (!MADE.has(id)) MADE.set(id, fetch(`/api/v1/files/${id}`, { credentials: 'same-origin' })
      .then(r => (r.ok ? r.json() : null))
      .then(f => String((f && f.meta && f.meta.data && f.meta.data.binarystar_model) || ''))
      .catch(() => ''));
    return MADE.get(id);
  }

  // The video's bytes: Open WebUI's own files answer to the sign-in cookie.
  async function blobOf(src) {
    const own = new URL(src, location.href).origin === location.origin;
    const r = await fetch(src, own ? { credentials: 'same-origin' } : {});
    if (!r.ok) throw new Error(String(r.status));
    return r.blob();
  }
  function fileName(n, type) {
    const ext = ((type || '').split('/')[1] || 'mp4').split(/[+;]/)[0].replace('quicktime', 'mov');
    const chat = document.title.replace(/\s*[/·|•-]\s*Binary Star.*$/i, '').trim();
    const slug = chat.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
    return `${slug || 'video'}-video-${String(n).padStart(2, '0')}.${ext}`;
  }

  const players = new Set();
  const seen = new IntersectionObserver(es => {
    for (const e of es) if (!e.isIntersecting) e.target.__bvp?.pauseOut();
  }, { threshold: 0 });

  function build(orig) {
    orig.classList.add('bvp-src');
    try { orig.pause(); } catch (e) {}
    const root = document.createElement('div');
    root.className = 'bvp';
    root.tabIndex = 0;
    root.setAttribute('role', 'group');
    root.setAttribute('aria-label', T('Video player', '视频播放器', '影片播放器'));
    root.dataset.state = 'paused';
    root.innerHTML =
      '<div class="bvp-stage"><video class="bvp-video" playsinline webkit-playsinline preload="metadata" disablepictureinpicture></video>' +
      `<span class="bvp-big" aria-hidden="true"><span class="bvp-i-play">${ICONS.play}</span><span class="bvp-i-again">${ICONS.again}</span></span>` +
      '<span class="bvp-info bvp-tag"></span><span class="bvp-note bvp-tag" role="status"></span>' +
      '<span class="bvp-scrub bvp-tag" aria-hidden="true"></span><span class="bvp-toast bvp-tag" role="status"></span></div>' +
      `<div class="bvp-bar" role="toolbar" aria-label="${T('Video', '视频', '影片')}">` +
      `<button type="button" data-act="play" aria-label="${T('Play', '播放', '播放')}" title="${T('Play (Space)', '播放（空格）', '播放（空白鍵）')}">${ICONS.play}</button>` +
      `<button type="button" data-act="back" data-wide aria-label="${T('Previous frame', '上一帧', '上一格')}" title="${T('Previous frame', '上一帧', '上一格')} (,)">${ICONS.back}</button>` +
      `<button type="button" data-act="fwd" data-wide aria-label="${T('Next frame', '下一帧', '下一格')}" title="${T('Next frame', '下一帧', '下一格')} (.)">${ICONS.fwd}</button>` +
      '<span class="bvp-time bvp-tag"><b>0:00.0</b> <span>/ 0:00.0</span></span>' +
      `<div class="bvp-rail" role="slider" tabindex="0" aria-label="${T('Seek', '进度', '進度')}" aria-valuemin="0" aria-valuemax="0" aria-valuenow="0">` +
      '<div class="bvp-track"><i class="bvp-buf"></i><i class="bvp-fill"></i></div><i class="bvp-knob"></i></div>' +
      '<i class="bvp-sep" data-wide></i>' +
      `<button type="button" data-act="loop" class="bvp-tag" aria-label="${T('Loop', '循环', '循環')}" title="${T('Loop', '循环', '循環')} (L)">${ICONS.loop}</button>` +
      `<button type="button" data-act="rate" class="bvp-tag" aria-label="${T('Speed', '速度', '速度')}" title="${T('Speed', '速度', '速度')}">1×</button>` +
      `<button type="button" data-act="mute" aria-label="${T('Mute', '静音', '靜音')}" title="${T('Sound', '声音', '聲音')} (M)">${ICONS.sound}</button>` +
      `<button type="button" data-act="save" class="bvp-tag" aria-label="${T('Save the video', '保存视频', '儲存影片')}" title="${T('Save', '保存', '儲存')}">${ICONS.save}<span data-wide>${T('Save', '保存', '儲存')}</span></button>` +
      `<button type="button" data-act="full" aria-label="${T('Full screen', '全屏', '全螢幕')}" title="${T('Full screen', '全屏', '全螢幕')} (F)">${ICONS.full}</button>` +
      '</div>';
    const q = s => root.querySelector(s);
    const v = q('video'), stage = q('.bvp-stage'), rail = q('.bvp-rail'), fill = q('.bvp-fill'), buf = q('.bvp-buf');
    const knob = q('.bvp-knob'), time = q('.bvp-time b'), total = q('.bvp-time span'), note = q('.bvp-note');
    const info = q('.bvp-info'), scrubTag = q('.bvp-scrub'), toast = q('.bvp-toast');
    const btn = a => q(`[data-act=${a}]`);

    let src = '', raf = 0, toastTimer = 0, cached = null, dragging = false, made = '', facts = '';
    const label = () => {
      info.textContent = [made, facts].filter(Boolean).join(' · ');
      info.title = made ? T(`Made by ${made}`, `由 ${made} 生成`, `由 ${made} 產生`) : '';
      root.setAttribute('aria-label', made ? T(`Video by ${made}`, `${made} 生成的视频`, `${made} 產生的影片`) : T('Video player', '视频播放器', '影片播放器'));
    };
    const shape = s => { const k = shapes[shapeKey(s)]; if (k) root.style.setProperty('--ar', k); };
    function load() {
      const want = orig.currentSrc || orig.getAttribute('src') || '';
      if (!want || want === src) return;
      src = want;
      cached = null;
      shape(src);
      root.dataset.state = 'paused';
      delete root.dataset.ended;
      note.textContent = '';
      made = facts = '';
      label();
      const mine = src;
      madeBy(src).then(m => { if (mine === src && m) { made = m; label(); } });
      v.src = src;
      v.load();
      paint();
    }

    v.loop = prefs.loop;
    v.muted = prefs.muted;
    v.defaultPlaybackRate = v.playbackRate = RATES.includes(prefs.rate) ? prefs.rate : 1;

    /* ---- drawing ---- */
    function paint() {
      const d = Number.isFinite(v.duration) ? v.duration : 0, t = v.currentTime || 0;
      const p = d ? Math.min(1, t / d) * 100 : 0;
      fill.style.width = p + '%';
      knob.style.left = p + '%';
      time.textContent = clock(t);
      total.textContent = '/ ' + clock(d);
      rail.setAttribute('aria-valuemax', d.toFixed(1));
      rail.setAttribute('aria-valuenow', t.toFixed(1));
      rail.setAttribute('aria-valuetext', `${clock(t)} of ${clock(d)}`);
      if (d && v.buffered.length) buf.style.width = Math.min(100, v.buffered.end(v.buffered.length - 1) / d * 100) + '%';
    }
    function loop() { paint(); raf = v.paused ? 0 : requestAnimationFrame(loop); }
    const set = (el, k, val) => { if (el[k] !== val) el[k] = val; };
    const attr = (el, k, val) => { if (el.getAttribute(k) !== val) el.setAttribute(k, val); };
    function state() {
      const playing = !v.paused && !v.ended, full = isFull();
      if (root.dataset.state !== 'error') set(root.dataset, 'state', playing ? 'playing' : 'paused');
      const b = btn('play'), m = btn('mute'), f = btn('full'), r = btn('rate');
      if (b.dataset.on !== String(playing)) {
        b.dataset.on = String(playing);
        b.innerHTML = playing ? ICONS.pause : ICONS.play;
        attr(b, 'aria-label', playing ? T('Pause', '暂停', '暫停') : T('Play', '播放', '播放'));
        b.title = playing ? T('Pause (Space)', '暂停（空格）', '暫停（空白鍵）') : T('Play (Space)', '播放（空格）', '播放（空白鍵）');
      }
      attr(btn('loop'), 'aria-pressed', String(v.loop));
      set(r, 'textContent', `${v.playbackRate}×`);
      attr(r, 'aria-label', T(`Speed ${v.playbackRate} times`, `${v.playbackRate} 倍速`, `${v.playbackRate} 倍速`));
      if (m.dataset.on !== String(v.muted)) {
        m.dataset.on = String(v.muted);
        m.innerHTML = v.muted ? ICONS.muted : ICONS.sound;
        attr(m, 'aria-label', v.muted ? T('Sound on', '打开声音', '開啟聲音') : T('Mute', '静音', '靜音'));
        attr(m, 'aria-pressed', String(v.muted));
      }
      if (f.dataset.on !== String(full)) {
        f.dataset.on = String(full);
        f.innerHTML = full ? ICONS.shrink : ICONS.full;
        attr(f, 'aria-label', full ? T('Leave full screen', '退出全屏', '結束全螢幕') : T('Full screen', '全屏', '全螢幕'));
      }
      if (playing && !raf) raf = requestAnimationFrame(loop);
      paint();
    }
    function say(text) {
      toast.textContent = text;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => { toast.textContent = ''; }, 1800);
    }

    /* ---- the video's events ---- */
    v.addEventListener('loadedmetadata', () => {
      const w = v.videoWidth, h = v.videoHeight;
      if (w && h) {
        root.style.setProperty('--ar', `${w}/${h}`);
        remember(src, w, h);
        facts = `${w} × ${h} · ${v.duration.toFixed(1)} ${T('s', '秒', '秒')}`;
        label();
      }
      if (v.duration > 0) root.style.setProperty('--sec', `${Math.min(100, 100 / v.duration)}%`);
      // iOS paints no frame before playing; a seek just past the start makes it draw the first one.
      if (!v.currentTime) v.currentTime = 0.001;
      state();
    });
    v.addEventListener('play', () => {
      for (const p of players) if (p !== api) p.pause();
      document.dispatchEvent(new CustomEvent('bstar-media-play', { detail: v }));
      delete root.dataset.ended;
      state();
    });
    for (const ev of ['pause', 'ratechange', 'volumechange', 'seeked', 'timeupdate', 'progress']) v.addEventListener(ev, state);
    v.addEventListener('ended', () => { root.dataset.ended = ''; state(); });
    v.addEventListener('waiting', () => { note.textContent = T('Loading', '加载中', '載入中'); });
    for (const ev of ['playing', 'canplay', 'seeked']) v.addEventListener(ev, () => { if (root.dataset.state !== 'error') note.textContent = ''; });
    v.addEventListener('error', () => {
      if (!v.getAttribute('src')) return;
      root.dataset.state = 'error';
      note.textContent = T('This video could not be loaded', '这个视频无法加载', '這部影片無法載入');
      facts = '';
      label();
    });

    /* ---- actions ---- */
    function toggle() {
      if (root.dataset.state === 'error') { src = ''; load(); return; }
      if (v.paused || v.ended) v.play().catch(() => {}); else v.pause();
    }
    const seek = t => {
      const d = v.duration || 0;
      t = Math.max(0, Math.min(d, t));
      if (dragging && v.fastSeek) v.fastSeek(t); else v.currentTime = t;
      paint();
    };
    const frame = n => { v.pause(); seek((v.currentTime || 0) + n / FPS); };
    const isFull = () => (document.fullscreenElement || document.webkitFullscreenElement) === root;
    function full() {
      if (isFull()) { (document.exitFullscreen || document.webkitExitFullscreen).call(document); return; }
      const go = root.requestFullscreen || root.webkitRequestFullscreen;
      if (go) {
        Promise.resolve(go.call(root)).then(() => {
          // a wide video on a phone held upright turns sideways, as in a video app
          if (TOUCH && v.videoWidth > v.videoHeight) screen.orientation?.lock?.('landscape').catch(() => {});
        }).catch(() => v.webkitEnterFullscreen?.());
      } else if (v.webkitEnterFullscreen) v.webkitEnterFullscreen();     // iPhone: its own player
    }
    async function save() {
      const n = [...document.querySelectorAll('#messages-container .bvp')].indexOf(root) + 1 || 1;
      try {
        if (!cached) { say(T('Preparing', '准备中', '準備中')); cached = await blobOf(src); }
        const name = fileName(n, cached.type);
        const file = new File([cached], name, { type: cached.type || 'video/mp4' });
        if (TOUCH && navigator.canShare && navigator.canShare({ files: [file] })) {
          try { await navigator.share({ files: [file] }); toast.textContent = ''; return; }
          catch (e) {
            if (e.name === 'AbortError') { toast.textContent = ''; return; }
            if (e.name === 'NotAllowedError') { say(T('Ready: tap Save again', '好了：再点一次保存', '好了：再點一次儲存')); return; }   // the fetch outlasted the tap
          }
        }
        const url = URL.createObjectURL(cached);
        const a = document.createElement('a');
        a.href = url; a.download = name;
        document.body.append(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
        say(T('Downloaded', '已下载', '已下載'));
      } catch (e) { say(T('Could not save it', '保存失败', '儲存失敗')); }
    }
    const acts = {
      play: toggle,
      back: () => frame(-1),
      fwd: () => frame(1),
      loop: () => { v.loop = prefs.loop = !v.loop; keep(); state(); say(v.loop ? T('Loop on', '循环已开', '循環已開') : T('Loop off', '循环已关', '循環已關')); },
      rate: () => {
        const r = RATES[(RATES.indexOf(v.playbackRate) + 1) % RATES.length] || 1;
        v.playbackRate = v.defaultPlaybackRate = prefs.rate = r; keep();
      },
      mute: () => { v.muted = prefs.muted = !v.muted; keep(); },
      save,
      full,
    };
    root.querySelectorAll('[data-act]').forEach(b => {
      b.addEventListener('click', e => { e.stopPropagation(); acts[b.dataset.act](); });
    });
    for (const ev of ['fullscreenchange', 'webkitfullscreenchange']) document.addEventListener(ev, () => {
      if (!isFull()) screen.orientation?.unlock?.();
      state();
    });

    /* ---- the ruler ---- */
    const at = e => { const r = rail.getBoundingClientRect(); return (e.clientX - r.left) / r.width * (v.duration || 0); };
    let resume = false;
    rail.addEventListener('pointerdown', e => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      if (!v.duration) return;
      e.preventDefault();
      try { rail.setPointerCapture(e.pointerId); } catch (err) {}
      dragging = true;
      resume = !v.paused;
      v.pause();
      seek(at(e));
    });
    rail.addEventListener('pointermove', e => { if (dragging) seek(at(e)); });
    const letGo = () => {
      if (!dragging) return;
      dragging = false;
      v.currentTime = v.currentTime;              // fastSeek lands on a key frame: settle on the exact one
      if (resume) v.play().catch(() => {});
    };
    rail.addEventListener('pointerup', letGo);
    rail.addEventListener('pointercancel', letGo);

    /* ---- the picture: tap to play, a finger dragged sideways scrubs ---- */
    let g = null;
    stage.addEventListener('pointerdown', e => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      g = { x: e.clientX, y: e.clientY, t0: v.currentTime || 0, id: e.pointerId, scrub: false, was: !v.paused, touch: e.pointerType !== 'mouse' };
    });
    stage.addEventListener('pointermove', e => {
      if (!g || e.pointerId !== g.id || !g.touch || !v.duration) return;
      const dx = e.clientX - g.x, dy = e.clientY - g.y;
      if (!g.scrub) {
        if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx)) { g = null; return; }   // scrolling the chat
        if (Math.abs(dx) < 12) return;
        g.scrub = true;
        dragging = true;
        try { stage.setPointerCapture(e.pointerId); } catch (err) {}
        v.pause();
      }
      // the whole width is the whole clip, at most 10 s of it on a long video
      const span = Math.min(v.duration, 10);
      seek(g.t0 + dx / stage.clientWidth * span);
      scrubTag.textContent = `${clock(v.currentTime)} / ${clock(v.duration)}`;
    });
    function stageUp(e) {
      if (!g || e.pointerId !== g.id) return;
      const was = g; g = null;
      if (was.scrub) {
        dragging = false;
        scrubTag.textContent = '';
        v.currentTime = v.currentTime;
        if (was.was) v.play().catch(() => {});
        return;
      }
      if (e.type === 'pointerup' && Math.hypot(e.clientX - was.x, e.clientY - was.y) < 12) toggle();
    }
    stage.addEventListener('pointerup', stageUp);
    stage.addEventListener('pointercancel', stageUp);
    stage.addEventListener('dblclick', e => { if (!TOUCH) { e.preventDefault(); full(); } });

    /* ---- keys ---- */
    root.addEventListener('keydown', e => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.target.closest('button') && (e.key === ' ' || e.key === 'Enter')) { e.stopPropagation(); return; }
      const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      const map = {
        ' ': toggle, k: toggle, ArrowLeft: () => seek(v.currentTime - 1), ArrowRight: () => seek(v.currentTime + 1),
        ',': () => frame(-1), '.': () => frame(1), Home: () => seek(0), End: () => seek(v.duration || 0),
        m: acts.mute, f: full, l: acts.loop,
      };
      if (!map[k]) return;
      e.preventDefault();
      e.stopPropagation();                        // Open WebUI's type-to-focus and its shortcuts
      map[k]();
    });

    const api = {
      root, orig,
      pause: () => v.pause(),
      pauseOut: () => { if (!isFull()) v.pause(); },
      sync: load,
      drop: () => { v.pause(); v.removeAttribute('src'); v.load(); seen.unobserve(root); root.remove(); players.delete(api); },
    };
    root.__bvp = api;
    orig.__bvp = api;
    players.add(api);
    seen.observe(root);
    orig.after(root);
    load();
    state();
    return api;
  }

  document.addEventListener('bstar-media-play', e => {   // a song started (music-player.js)
    for (const p of players) if (p.root.querySelector('video') !== e.detail) p.pause();
  });

  function scan() {
    for (const p of [...players]) {
      if (!p.orig.isConnected) p.drop();
      else if (p.root.previousElementSibling !== p.orig) p.orig.after(p.root);
      else p.sync();
    }
    for (const v of document.querySelectorAll(SRC)) if (!v.__bvp) build(v);
  }
  // Run in the mutation's own microtask, before the page paints, so the bare video never shows.
  new MutationObserver(scan).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['src'] });
  scan();
})();
