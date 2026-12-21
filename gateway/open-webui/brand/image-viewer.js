/* Binary Star on the chat page: the picture viewer. Open WebUI's own preview is a bare black panel with
   a close and a download button, one picture at a time, and a zoom you only find by accident. This
   takes the click on a picture in the chat (Open WebUI's Image button: button > img[data-cy=image])
   before Open WebUI sees it, and opens a sheet in the hub's style instead:

   - every picture in the chat, in order (yours and the replies'), as a strip along the bottom, with
     previous and next beside the picture and "3 / 12" in the head; a picture shown twice (made, then
     sent back for an edit) is listed once. A picture in the message box shows the message box's.
   - zoom: the buttons in the head (out, the readout, which fits the picture again, in, 1:1), the
     wheel or a trackpad pinch at the pointer, two fingers on a phone, a double click or double tap
     (fit and actual size, or 2x for a picture smaller than the screen). Drag moves a zoomed picture;
     from 400% the pixels are drawn square, to look at what a model made.
   - the model that made a picture (progress.py keeps it on the file) in the head, where it otherwise
     names the chat model that replied; on a phone, whose head has no room, on the picture.
   - Copy (as PNG, to paste elsewhere), Download (named after the chat), Open (in a new tab).
   - keys: left and right, Home and End, + - 0 1, Ctrl/Cmd+C and Ctrl/Cmd+S, Esc. On a phone, swipe
     sideways for the next picture and down to close.

   Loaded from index.html after the other brand scripts (the image build in gateway/compose.yaml). */
(() => {
  const TOUCH = matchMedia('(pointer: coarse)').matches;
  const B = TOUCH ? 44 : 30;                   // button height
  const MAX_ZOOM = 8;
  const STEP = 1.25;
  // what Open WebUI calls every picture a model made: not worth showing, nor a file name
  const GENERIC = /^(generated[ _-]image|image)(\.\w+)?$/i;

  const css = document.createElement('style');
  css.textContent = `
#bstar-viewer{position:fixed;inset:0;z-index:9999;display:grid;grid-template-rows:auto minmax(0,1fr) auto;
 background:var(--app-bg,#F2F1EC);color:var(--app-fg,#111);-webkit-user-select:none;user-select:none;overscroll-behavior:contain}
#bstar-viewer:focus{outline:0}
#bstar-viewer .bv-tag{font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-viewer header{display:flex;align-items:center;gap:14px;padding:6px 8px 6px 16px;
 padding-top:max(6px,env(safe-area-inset-top));border-bottom:1px solid var(--app-fg,#111)}
#bstar-viewer .bv-count{flex:none;font-size:12px}
#bstar-viewer .bv-meta{flex:1;min-width:0;display:flex;align-items:baseline;gap:12px;overflow:hidden;color:var(--bstar-mute,#777)}
#bstar-viewer .bv-meta>*{flex:none;white-space:nowrap}
#bstar-viewer .bv-meta .bv-name{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;
 font-size:13px;color:var(--app-fg,#111)}
#bstar-viewer .bv-said{color:var(--app-fg,#111)}
#bstar-viewer .bv-tools{flex:none;display:flex;align-items:center;gap:4px}
#bstar-viewer .bv-tools i{width:1px;height:${TOUCH ? 24 : 18}px;margin:0 6px;background:var(--bstar-hair,#ccc)}
#bstar-viewer button{font:inherit;color:inherit;cursor:pointer}
#bstar-viewer .bv-tools button{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-width:${B}px;
 height:${B}px;padding:0 ${TOUCH ? 10 : 8}px;border:1px solid var(--bstar-hair,#ccc);background:transparent}
#bstar-viewer .bv-tools button:hover{border-color:var(--app-fg,#111)}
#bstar-viewer .bv-tools button:disabled{opacity:.35;cursor:default;border-color:var(--bstar-hair,#ccc)}
#bstar-viewer .bv-tools [data-act=fit]{min-width:${TOUCH ? 64 : 58}px}
#bstar-viewer .bv-tools [data-act=close]{background:var(--app-fg,#111);color:var(--app-bg,#fff);border-color:var(--app-fg,#111)}
#bstar-viewer .bv-tools svg{width:14px;height:14px;flex:none}
#bstar-viewer .bv-stage{position:relative;overflow:hidden;touch-action:none;background:var(--bstar-paper2,#E9E8E2)}
#bstar-viewer .bv-stage.bv-can-pan{cursor:grab}
#bstar-viewer .bv-stage.bv-panning{cursor:grabbing}
#bstar-viewer .bv-img{position:absolute;left:0;top:0;max-width:none;max-height:none;transform-origin:0 0;
 outline:1px solid var(--bstar-hair,#ccc);-webkit-user-drag:none}
#bstar-viewer .bv-img.bv-px{image-rendering:pixelated}
#bstar-viewer.bv-anim .bv-img{transition:transform .2s cubic-bezier(.2,.7,.2,1),opacity .2s}
#bstar-viewer .bv-nav{position:absolute;top:50%;z-index:2;display:flex;align-items:center;justify-content:center;
 width:${TOUCH ? 40 : 44}px;height:${TOUCH ? 56 : 72}px;margin-top:-${TOUCH ? 28 : 36}px;padding:0;
 border:1px solid var(--app-fg,#111);background:var(--app-bg,#fff)}
#bstar-viewer .bv-nav:hover{background:var(--app-fg,#111);color:var(--app-bg,#fff)}
#bstar-viewer .bv-nav svg{width:16px;height:16px}
#bstar-viewer .bv-prev{left:${TOUCH ? 8 : 16}px}
#bstar-viewer .bv-next{right:${TOUCH ? 8 : 16}px}
#bstar-viewer .bv-nav:disabled,#bstar-viewer .bv-nav[hidden]{display:none}
#bstar-viewer .bv-note{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);padding:8px 12px;
 border:1px solid var(--app-fg,#111);background:var(--app-bg,#fff)}
#bstar-viewer .bv-note:empty{display:none}
#bstar-viewer .bv-toast{position:absolute;left:50%;bottom:16px;transform:translateX(-50%);padding:8px 12px;z-index:3;
 background:var(--app-fg,#111);color:var(--app-bg,#fff);pointer-events:none}
#bstar-viewer .bv-toast:empty{display:none}
#bstar-viewer .bv-made{position:absolute;left:8px;top:8px;z-index:2;display:none;max-width:calc(100% - 16px);overflow:hidden;
 text-overflow:ellipsis;white-space:nowrap;padding:5px 7px;background:var(--app-fg,#111);color:var(--app-bg,#fff);pointer-events:none}
#bstar-viewer footer{display:flex;align-items:center;gap:16px;padding:8px 16px;
 padding-bottom:max(8px,env(safe-area-inset-bottom));border-top:1px solid var(--app-fg,#111)}
#bstar-viewer footer[hidden]{display:none}
#bstar-viewer .bv-strip{flex:1;min-width:0;display:flex;gap:6px;overflow-x:auto;padding:3px;scrollbar-width:thin}
#bstar-viewer .bv-strip button{flex:none;height:${TOUCH ? 52 : 60}px;padding:0;border:1px solid var(--bstar-hair,#ccc);
 background:var(--app-bg,#fff);opacity:.55}
#bstar-viewer .bv-strip button:hover{opacity:1}
#bstar-viewer .bv-strip button[aria-current=true]{opacity:1;outline:2px solid var(--app-fg,#111);outline-offset:1px}
#bstar-viewer .bv-strip img{display:block;height:100%;width:auto;min-width:32px;max-width:${TOUCH ? 90 : 110}px;object-fit:cover}
#bstar-viewer .bv-keys{flex:none;color:var(--bstar-mute,#777);line-height:1.5;text-align:right}
#bstar-viewer .bv-keys b{font-weight:500;color:var(--app-fg,#111)}
@media (max-width:900px){#bstar-viewer .bv-keys{display:none}}
@media (max-width:640px){#bstar-viewer .bv-tools [data-wide]{display:none}
 #bstar-viewer header{gap:8px;padding-left:12px}
 #bstar-viewer .bv-meta .bv-name,#bstar-viewer .bv-meta .bv-said{display:none}
 #bstar-viewer .bv-made:not(:empty){display:block}
 #bstar-viewer .bv-tools button>span{display:none}}
@media (prefers-reduced-motion:reduce){#bstar-viewer.bv-anim .bv-img{transition:none}}
`;
  document.head.append(css);

  const icon = d => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">${d}</svg>`;
  const ICONS = {
    out: icon('<path d="M3 8h10"/>'),
    in: icon('<path d="M3 8h10M8 3v10"/>'),
    copy: icon('<rect x="5.5" y="5.5" width="8" height="8"/><path d="M3.5 10.5h-1v-8h8v1"/>'),
    save: icon('<path d="M8 2v8M4.5 6.5 8 10l3.5-3.5M2.5 11v2.5h11V11"/>'),
    open: icon('<path d="M9 2.5h4.5V7M13.5 2.5 7.5 8.5M11.5 9.5v4h-9v-9h4"/>'),
    close: icon('<path d="m3.5 3.5 9 9M12.5 3.5l-9 9"/>'),
    prev: icon('<path d="M10.5 2.5 5 8l5.5 5.5"/>'),
    next: icon('<path d="M5.5 2.5 11 8l-5.5 5.5"/>'),
  };

  // The pictures a click opens among: the chat's, or the message box's.
  function collect(img) {
    const scope = img.closest('#messages-container') || img.closest('#message-input-container');
    const imgs = scope ? [...scope.querySelectorAll('button > img[data-cy="image"]')] : [img];
    const seen = new Map(), items = [];
    for (const el of imgs) {
      const src = el.currentSrc || el.src;
      if (!src) continue;
      if (seen.has(src)) { if (el === img) seen.get(src).el = el; continue; }
      const it = { src, el, alt: (el.getAttribute('alt') || '').trim(), who: whoSaid(el) };
      seen.set(src, it);
      items.push(it);
    }
    const at = Math.max(0, items.findIndex(it => it.el === img));
    return { items, at };
  }

  // Binary Star's words in the page's language (lang.js). whoSaid keeps the English 'You' and
  // 'Not sent yet' as markers, and they show translated (said).
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);
  const said = who => who === 'You' ? T('You', '你', '你') : who === 'Not sent yet' ? T('Not sent yet', '尚未发送', '尚未傳送') : who;

  function whoSaid(el) {
    if (el.closest('.user-message')) return 'You';
    if (el.closest('#message-input-container')) return 'Not sent yet';
    const msg = el.closest('[id^="message-"]');
    const name = msg && msg.querySelector('#response-message-model-name');
    return name ? name.textContent.trim() : '';
  }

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

  // A picture's bytes: Open WebUI's own files answer to the sign-in cookie (the page keeps no token
  // in localStorage since Open WebUI moved sign-ins to server sessions).
  async function blobOf(src) {
    if (src.startsWith('data:')) {
      const [head, body] = src.split(',', 2);
      const type = (head.match(/^data:([^;,]+)/) || [])[1] || 'image/png';
      const raw = /;base64/.test(head) ? atob(body) : decodeURIComponent(body);
      return new Blob([Uint8Array.from(raw, c => c.charCodeAt(0))], { type });
    }
    const own = new URL(src, location.href).origin === location.origin;
    const r = await fetch(src, own ? { credentials: 'same-origin' } : {});
    if (!r.ok) throw new Error(String(r.status));
    return r.blob();
  }

  function fileName(it, n, type) {
    const ext = ((type || '').split('/')[1] || 'png').split(/[+;]/)[0].replace('jpeg', 'jpg');
    if (/\.(png|jpe?g|webp|gif|avif)$/i.test(it.alt) && !GENERIC.test(it.alt)) return it.alt;
    const chat = document.title.replace(/\s*[/·|•-]\s*Binary Star.*$/i, '').trim();
    const slug = chat.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
    return `${slug || 'picture'}-${String(n).padStart(2, '0')}.${ext}`;
  }

  let open = null;                             // the viewer while it is open

  function show(items, at, back) {
    if (open) open.close();
    const root = document.createElement('div');
    root.id = 'bstar-viewer';
    root.setAttribute('role', 'dialog');
    root.setAttribute('aria-modal', 'true');
    root.setAttribute('aria-label', T('Pictures', '图片', '圖片'));
    root.tabIndex = -1;
    const many = items.length > 1;
    root.innerHTML =
      '<header><span class="bv-count bv-tag" aria-live="polite"></span>' +
      '<div class="bv-meta"><span class="bv-said bv-tag"></span><span class="bv-name"></span><span class="bv-dim bv-tag"></span></div>' +
      `<div class="bv-tools" role="toolbar" aria-label="${T('Picture', '图片', '圖片')}">` +
      `<button type="button" data-act="out" aria-label="${T('Zoom out', '缩小', '縮小')}" title="${T('Zoom out', '缩小', '縮小')} (−)">${ICONS.out}</button>` +
      `<button type="button" data-act="fit" class="bv-tag" aria-label="${T('Fit to the screen', '适应屏幕', '符合螢幕')}" title="${T('Fit to the screen', '适应屏幕', '符合螢幕')} (0)"></button>` +
      `<button type="button" data-act="in" aria-label="${T('Zoom in', '放大', '放大')}" title="${T('Zoom in', '放大', '放大')} (+)">${ICONS.in}</button>` +
      `<button type="button" data-act="one" data-wide class="bv-tag" aria-label="${T('Actual size', '实际大小', '實際大小')}" title="${T('Actual size', '实际大小', '實際大小')} (1)">1:1</button>` +
      '<i data-wide></i>' +
      `<button type="button" data-act="copy" data-wide class="bv-tag" title="${T('Copy the picture', '复制图片', '複製圖片')} (Ctrl/⌘ C)">${ICONS.copy}<span>${T('Copy', '复制', '複製')}</span></button>` +
      `<button type="button" data-act="save" class="bv-tag" aria-label="${T('Download', '下载', '下載')}" title="${T('Download', '下载', '下載')} (Ctrl/⌘ S)">${ICONS.save}<span>${T('Download', '下载', '下載')}</span></button>` +
      `<button type="button" data-act="open" data-wide class="bv-tag" aria-label="${T('Open in a new tab', '在新标签页中打开', '在新分頁中開啟')}" title="${T('Open in a new tab', '在新标签页中打开', '在新分頁中開啟')}">${ICONS.open}<span>${T('Open', '打开', '開啟')}</span></button>` +
      `<button type="button" data-act="close" class="bv-tag" aria-label="${T('Close', '关闭', '關閉')}" title="${T('Close', '关闭', '關閉')} (Esc)">${ICONS.close}<span>${T('Close', '关闭', '關閉')}</span></button>` +
      '</div></header>' +
      '<div class="bv-stage">' +
      `<button type="button" class="bv-nav bv-prev" aria-label="${T('Previous picture', '上一张', '上一張')}" title="${T('Previous', '上一张', '上一張')} (←)">${ICONS.prev}</button>` +
      '<img class="bv-img" alt="" draggable="false">' +
      `<button type="button" class="bv-nav bv-next" aria-label="${T('Next picture', '下一张', '下一張')}" title="${T('Next', '下一张', '下一張')} (→)">${ICONS.next}</button>` +
      '<div class="bv-note bv-tag" role="status"></div><div class="bv-toast bv-tag" role="status"></div><div class="bv-made bv-tag"></div></div>' +
      `<footer><div class="bv-strip" role="list" aria-label="${T('Pictures in this chat', '这个对话里的图片', '這個對話裡的圖片')}"></div>` +
      T('<div class="bv-keys bv-tag"><b>← →</b> picture · <b>scroll</b> zoom · <b>drag</b> move<br>' +
        '<b>0</b> fit · <b>1</b> actual size · <b>esc</b> close</div></footer>',
        '<div class="bv-keys bv-tag"><b>← →</b> 切换 · <b>滚轮</b> 缩放 · <b>拖动</b> 移动<br>' +
        '<b>0</b> 适应 · <b>1</b> 实际大小 · <b>esc</b> 关闭</div></footer>',
        '<div class="bv-keys bv-tag"><b>← →</b> 切換 · <b>滾輪</b> 縮放 · <b>拖曳</b> 移動<br>' +
        '<b>0</b> 符合 · <b>1</b> 實際大小 · <b>esc</b> 關閉</div></footer>');
    const q = s => root.querySelector(s);
    const stage = q('.bv-stage'), img = q('.bv-img'), strip = q('.bv-strip'), note = q('.bv-note'), toast = q('.bv-toast');
    const prev = q('.bv-prev'), next = q('.bv-next'), zoomLabel = q('[data-act=fit]');
    if (!window.ClipboardItem || !navigator.clipboard || !navigator.clipboard.write) q('[data-act=copy]').remove();
    prev.hidden = next.hidden = !many;
    q('footer').hidden = !many && TOUCH;
    if (!many) strip.remove();

    let idx = at, nat = { w: 0, h: 0 }, s = 1, x = 0, y = 0, off = { x: 0, y: 0 }, seq = 0, toastTimer = 0;

    /* ---- zoom and position ---- */
    const box = () => ({ W: stage.clientWidth, H: stage.clientHeight });
    const fitScale = () => { const { W, H } = box(); return nat.w ? Math.min(1, W / nat.w, H / nat.h) : 1; };
    const minScale = () => Math.min(fitScale(), 1) / 2;
    const atFit = () => Math.abs(s - fitScale()) < 1e-3;
    const bigger = () => { const { W, H } = box(); return nat.w * s > W + 1 || nat.h * s > H + 1; };
    function clamp() {
      const { W, H } = box(), w = nat.w * s, h = nat.h * s;
      x = w <= W ? (W - w) / 2 : Math.min(0, Math.max(W - w, x));
      y = h <= H ? (H - h) / 2 : Math.min(0, Math.max(H - h, y));
    }
    function paint() {
      img.style.transform = `translate(${x + off.x}px,${y + off.y}px) scale(${s})`;
      img.classList.toggle('bv-px', s >= 4);
      zoomLabel.textContent = `${Math.round(s * 100)}%`;
      q('[data-act=out]').disabled = s <= minScale() + 1e-3;
      q('[data-act=in]').disabled = s >= MAX_ZOOM - 1e-3;
      stage.classList.toggle('bv-can-pan', bigger());
    }
    let animTimer = 0;
    function animate() {
      root.classList.add('bv-anim');
      clearTimeout(animTimer);
      animTimer = setTimeout(() => root.classList.remove('bv-anim'), 230);
    }
    function zoomTo(ns, px, py, smooth) {
      const { W, H } = box();
      if (px === undefined) { px = W / 2; py = H / 2; }
      ns = Math.min(MAX_ZOOM, Math.max(minScale(), ns));
      x = px - (px - x) * (ns / s);
      y = py - (py - y) * (ns / s);
      s = ns;
      clamp();
      if (smooth) animate();
      paint();
    }
    function fit(smooth) { s = fitScale(); off = { x: 0, y: 0 }; clamp(); if (smooth) animate(); paint(); }
    function toggleZoom(px, py) {
      if (!atFit()) { fit(true); return; }
      const f = fitScale();
      zoomTo(f < 0.99 ? 1 : 2 * f, px, py, true);
      if (s / f < 1.5) zoomTo(f * 2.5, px, py, true);
    }

    /* ---- which picture ---- */
    const thumbs = items.map((it, k) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'listitem');
      b.setAttribute('aria-label', T(`Picture ${k + 1}`, `图片 ${k + 1}`, `圖片 ${k + 1}`) + (it.who ? `, ${said(it.who)}` : ''));
      b.title = `${k + 1}${it.who ? ` · ${said(it.who)}` : ''}`;
      const t = document.createElement('img');
      t.alt = ''; t.decoding = 'async'; t.loading = 'lazy'; t.draggable = false;
      t.src = it.src;
      b.append(t);
      b.onclick = () => go(k);
      return b;
    });
    if (many) strip.append(...thumbs);

    function go(k) {
      if (k < 0 || k >= items.length) return;
      idx = k;
      const it = items[k], mine = ++seq;
      q('.bv-count').textContent = many ? `${String(k + 1).padStart(2, '0')} / ${String(items.length).padStart(2, '0')}` : T('Picture', '图片', '圖片');
      q('.bv-said').textContent = said(it.who);
      q('.bv-said').title = '';
      q('.bv-made').textContent = '';
      if (it.who !== 'You' && it.who !== 'Not sent yet') madeBy(it.src).then(m => {
        if (mine !== seq || !m) return;
        q('.bv-said').textContent = m;
        q('.bv-said').title = it.who ? T(`Made by ${m}, in a reply from ${it.who}`, `由 ${m} 生成，出自 ${it.who} 的回复`, `由 ${m} 產生，出自 ${it.who} 的回覆`)
          : T(`Made by ${m}`, `由 ${m} 生成`, `由 ${m} 產生`);
        q('.bv-made').textContent = m;
      });
      const named = it.alt && !GENERIC.test(it.alt);
      q('.bv-name').textContent = named ? it.alt : '';
      q('.bv-name').title = named ? it.alt : '';
      q('.bv-dim').textContent = '';
      img.alt = it.alt || `Picture ${k + 1}`;
      prev.disabled = k === 0;
      next.disabled = k === items.length - 1;
      thumbs.forEach((b, j) => b.setAttribute('aria-current', j === k));
      if (many) thumbs[k].scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' });
      note.textContent = '';
      const pre = new Image();
      pre.decoding = 'async';
      pre.src = it.src;
      const ready = () => {
        if (mine !== seq) return;
        if (!pre.naturalWidth) { failed(); return; }
        nat = { w: pre.naturalWidth, h: pre.naturalHeight };
        img.style.width = `${nat.w}px`;
        img.style.height = `${nat.h}px`;
        img.src = it.src;
        img.style.opacity = '';
        q('.bv-dim').textContent = `${nat.w} × ${nat.h} px`;
        note.textContent = '';
        fit(false);
      };
      const failed = () => { if (mine === seq) { img.style.opacity = '0'; note.textContent = T('This picture could not be loaded', '这张图片无法加载', '這張圖片無法載入'); } };
      if (pre.complete && pre.naturalWidth) ready();
      else {
        img.style.opacity = '0';
        note.textContent = T('Loading', '加载中', '載入中');
        pre.decode().then(ready, () => (pre.complete && pre.naturalWidth ? ready() : failed()));
      }
      for (const j of [k - 1, k + 1]) if (items[j]) { const p = new Image(); p.src = items[j].src; }
    }

    /* ---- actions ---- */
    function say(text) {
      toast.textContent = text;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => { toast.textContent = ''; }, 1800);
    }
    async function save() {
      const it = items[idx];
      try {
        const blob = await blobOf(it.src);
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = fileName(it, idx + 1, blob.type);
        document.body.append(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
        say(T('Downloaded', '已下载', '已下載'));
      } catch (e) { say(T('Could not download it', '下载失败', '下載失敗')); }
    }
    async function asPng(blob) {
      if (blob.type === 'image/png') return blob;
      const bmp = await createImageBitmap(blob);
      const c = document.createElement('canvas');
      c.width = bmp.width; c.height = bmp.height;
      c.getContext('2d').drawImage(bmp, 0, 0);
      return new Promise((ok, no) => c.toBlob(b => (b ? ok(b) : no(new Error('png'))), 'image/png'));
    }
    function copy() {
      if (!window.ClipboardItem || !navigator.clipboard || !navigator.clipboard.write) return;
      // Safari wants the ClipboardItem made in the click itself, with the bytes still to come.
      navigator.clipboard.write([new ClipboardItem({ 'image/png': blobOf(items[idx].src).then(asPng) })])
        .then(() => say(T('Copied', '已复制', '已複製')), () => say(T('Could not copy it', '复制失败', '複製失敗')));
    }
    function openTab() {
      const src = items[idx].src;
      if (!src.startsWith('data:')) { window.open(src, '_blank', 'noopener'); return; }
      blobOf(src).then(b => {
        const url = URL.createObjectURL(b);
        window.open(url, '_blank', 'noopener');
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      });
    }
    const acts = {
      out: () => zoomTo(s / STEP, undefined, undefined, true),
      in: () => zoomTo(s * STEP, undefined, undefined, true),
      fit: () => fit(true),
      one: () => zoomTo(1, undefined, undefined, true),
      copy, save, open: openTab, close: () => close(),
    };
    root.querySelectorAll('[data-act]').forEach(b => { b.onclick = () => acts[b.dataset.act](); });
    prev.onclick = () => go(idx - 1);
    next.onclick = () => go(idx + 1);

    /* ---- wheel, mouse, touch ---- */
    const local = e => { const r = stage.getBoundingClientRect(); return { px: e.clientX - r.left, py: e.clientY - r.top }; };
    stage.addEventListener('wheel', e => {
      e.preventDefault();
      if (!nat.w) return;
      const d = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
      const { px, py } = local(e);
      zoomTo(s * Math.exp(-d * (e.ctrlKey ? 0.01 : 0.0015)), px, py);
    }, { passive: false });

    const pts = new Map();
    let g = null;                                  // the gesture under way
    let lastTap = { t: 0, x: 0, y: 0 };
    const two = () => { const [a, b] = [...pts.values()]; return { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 }; };
    function begin() {
      const r = stage.getBoundingClientRect();
      if (pts.size >= 2) {
        const t = two();
        g = { kind: 'pinch', d0: t.d, mx: t.mx - r.left, my: t.my - r.top, s0: s, x0: x, y0: y, moved: true };
      } else {
        const p = [...pts.values()][0];
        g = { kind: bigger() ? 'pan' : 'idle', sx: p.x, sy: p.y, x0: x, y0: y, t0: performance.now(), moved: false, touch: p.touch };
      }
    }
    stage.addEventListener('pointerdown', e => {
      if (e.target.closest('button') || !nat.w || (e.pointerType === 'mouse' && e.button !== 0)) return;
      stage.setPointerCapture(e.pointerId);
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY, touch: e.pointerType !== 'mouse', target: e.target });
      begin();
      if (g.kind === 'pan') stage.classList.add('bv-panning');
    });
    stage.addEventListener('pointermove', e => {
      if (!g || !pts.has(e.pointerId)) return;
      pts.set(e.pointerId, { ...pts.get(e.pointerId), x: e.clientX, y: e.clientY });
      if (g.kind === 'pinch' && pts.size >= 2) {
        const r = stage.getBoundingClientRect(), t = two();
        const ns = Math.min(MAX_ZOOM, Math.max(minScale(), g.s0 * (t.d / g.d0)));
        x = (t.mx - r.left) - (g.mx - g.x0) * (ns / g.s0);
        y = (t.my - r.top) - (g.my - g.y0) * (ns / g.s0);
        s = ns;
        clamp();
        paint();
        return;
      }
      const dx = e.clientX - g.sx, dy = e.clientY - g.sy;
      if (!g.moved && Math.hypot(dx, dy) > 6) g.moved = true;
      if (!g.moved) return;
      if (g.kind === 'pan') { x = g.x0 + dx; y = g.y0 + dy; clamp(); paint(); return; }
      if (g.kind === 'idle' && g.touch) g.kind = Math.abs(dx) > Math.abs(dy) ? 'swipe' : (dy > 0 ? 'drop' : 'none');
      if (g.kind === 'swipe') {
        const edge = (dx > 0 && idx === 0) || (dx < 0 && idx === items.length - 1);
        off = { x: edge ? dx / 3 : dx, y: 0 };
        paint();
      } else if (g.kind === 'drop') {
        off = { x: 0, y: Math.max(0, dy) };
        img.style.opacity = String(Math.max(0.3, 1 - dy / 400));
        paint();
      }
    });
    function end(e) {
      if (!pts.has(e.pointerId)) return;
      const p = pts.get(e.pointerId);
      pts.delete(e.pointerId);
      stage.classList.remove('bv-panning');
      if (!g) return;
      if (pts.size) { begin(); return; }       // a pinch down to one finger goes on as a pan
      const was = g; g = null;
      const dx = e.clientX - was.sx, dy = e.clientY - was.sy;
      const fast = was.t0 && performance.now() - was.t0 < 250;
      if (was.kind === 'pinch') { if (s < fitScale()) fit(true); return; }
      if (was.kind === 'swipe') {
        off = { x: 0, y: 0 };
        const k = dx < 0 ? idx + 1 : idx - 1;
        if ((Math.abs(dx) > 70 || (fast && Math.abs(dx) > 30)) && items[k]) { go(k); return; }
        animate(); paint(); return;
      }
      if (was.kind === 'drop') {
        if (dy > 110 || (fast && dy > 40)) { close(); return; }
        off = { x: 0, y: 0 }; img.style.opacity = ''; animate(); paint(); return;
      }
      if (was.moved || e.type === 'pointercancel') return;
      // a tap or a click
      const { px, py } = local(e);
      if (p.touch) {
        const now = performance.now();
        if (now - lastTap.t < 300 && Math.hypot(px - lastTap.x, py - lastTap.y) < 30) {
          lastTap.t = 0; toggleZoom(px, py);
        } else lastTap = { t: now, x: px, y: py };
      } else if (p.target !== img) close();           // a click beside the picture
    }
    stage.addEventListener('pointerup', end);
    stage.addEventListener('pointercancel', end);
    stage.addEventListener('dblclick', e => {
      if (e.target.closest('button') || TOUCH) return;
      const { px, py } = local(e);
      toggleZoom(px, py);
    });

    /* ---- keys, focus, the page behind ---- */
    const onKey = e => {
      if (!root.isConnected) return;
      const k = e.key, mod = e.ctrlKey || e.metaKey;
      if (k === 'Tab') {                         // keep focus in the viewer
        const f = [...root.querySelectorAll('button:not([disabled]):not([hidden])')].filter(b => b.offsetParent);
        if (!f.length) return;
        const i = f.indexOf(document.activeElement);
        e.preventDefault();
        f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
        e.stopImmediatePropagation();
        return;
      }
      let done = true;
      if (k === 'Escape') close();
      else if (k === 'ArrowLeft' || k === 'PageUp') go(idx - 1);
      else if (k === 'ArrowRight' || k === 'PageDown') go(idx + 1);
      else if (k === 'Home') go(0);
      else if (k === 'End') go(items.length - 1);
      else if (!mod && (k === '+' || k === '=')) acts.in();
      else if (!mod && (k === '-' || k === '_')) acts.out();
      else if (!mod && k === '0') acts.fit();
      else if (!mod && k === '1') acts.one();
      else if (mod && k.toLowerCase() === 'c' && !String(getSelection())) copy();
      else if (mod && k.toLowerCase() === 's') save();
      else if ((k === 'Enter' || k === ' ') && document.activeElement && document.activeElement.tagName === 'BUTTON') done = false;
      else if (mod || e.altKey) done = false;    // the browser's own shortcuts
      if (done) e.preventDefault();
      e.stopImmediatePropagation();              // Open WebUI's shortcuts and its type-to-focus
    };
    window.addEventListener('keydown', onKey, true);
    const onResize = () => { if (!nat.w) return; if (atFit()) fit(false); else { clamp(); paint(); } };
    window.addEventListener('resize', onResize);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    function close() {
      if (!root.isConnected) return;
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('resize', onResize);
      document.body.style.overflow = overflow;
      root.remove();
      open = null;
      const el = items[idx] && items[idx].el;
      const to = el && el.isConnected ? el.closest('button') : back;
      if (to && to.isConnected) to.focus({ preventScroll: true });
    }

    document.body.append(root);
    open = { close };
    root.focus();
    go(at);
  }

  // Take the click on a picture before Open WebUI's own preview opens.
  window.addEventListener('click', e => {
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    const btn = e.target instanceof Element && e.target.closest('button');
    const img = btn && btn.querySelector(':scope > img[data-cy="image"]');
    if (!img || btn.closest('#bstar-viewer')) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const { items, at } = collect(img);
    if (items.length) show(items, at, btn);
  }, true);
})();
