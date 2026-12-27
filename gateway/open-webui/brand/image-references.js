/* Binary Star on the chat page: the References sheet (models/references/README.md). The message box's
   + menu gets a References row under Image or Video. It opens a sheet of PoseWear's
   catalogs: outfits, anime outfits, historical dress, portraits, hair & eyes, expressions, scenes,
   lighting, props, furniture and poses, each with its categories and a search. Picking one shows it larger,
   with its views and description; "Put in message" puts it into the message as a chip where the cursor
   was (image-chips.js; at most 3: the edit takes four pictures, one is yours), so a message reads
   "the fox in [pose] wearing [outfit]". Each also shows as a tag above the message box: drag it into
   the text to move its chip there, × takes it off. The chat shows the chips in the history too.

   The message sent while Image is on carries them as features.image_generation.references, beside
   the model pick, the size and the pose, with a note telling the chat model what each one is. The
   server adds their full pictures after the pictures the image tool is given
   (gateway/open-webui/references.py), so "dress the fox in this outfit" is one edit; a pose reference
   with others is applied in a second edit. Loaded after image-chips.js and image-pose.js (the image
   build in gateway/compose.yaml).

   NSFW: for admins the sheet has an NSFW switch, off in every new tab (sessionStorage bstar-nsfw,
   shared with the Pose sheet). It shows the outfits and poses the build marks NSFW.
   Turning it off removes any selected NSFW references. */
(() => {
  const chips = window.bstarChips;          // the references are chips in the message (image-chips.js)
  const MAX = chips ? chips.MAX_REFS : 3;
  const TOUCH = matchMedia('(pointer: coarse)').matches;
  const API = '/api/binarystar/references';
  const send = window.fetch;
  const NSFW = 'bstar-nsfw';                // this tab only: "1" while an admin has NSFW on
  let collections = null, canNsfw = false;
  const lists = {};
  const nsfwOn = () => canNsfw && sessionStorage.getItem(NSFW) === '1';

  // The reference chips in the message box: {c, id, v, kind, n, x, chip}.
  const pending = () => (chips ? chips.refs() : []).map(ch => {
    const i = chips.info(ch.id);
    return { c: i.c, id: i.item, v: i.v, kind: chips.kindOf(ch.label), n: chips.nameOf(ch.label),
             ...(i.x ? { x: 1 } : {}), chip: ch.id, label: ch.label };
  });
  const takeOff = test => { if (chips) chips.remove(ch => ch.id.startsWith('ref:') && test(chips.info(ch.id), ch)); tags(); };
  const thumb = rel => `${API}/files/${rel.split('/').map(encodeURIComponent).join('/')}`;
  // Binary Star's words in the page's language (lang.js), and the server's collection and category
  // names in it (bstarWord). An entry's own name and description stay as the collection has them,
  // and so does a chip's label ("Outfit · …"), which image-chips.js reads and the model gets.
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);
  const word = w => (window.bstarWord ? window.bstarWord(w) : w);


  const css = document.createElement('style');
  css.textContent = `
#bstar-ref-sheet{position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;
 background:color-mix(in oklab,var(--app-fg,#111) 28%,transparent)}
#bstar-ref-sheet>section{display:grid;grid-template-rows:auto auto auto 1fr auto;width:min(1180px,100vw - 24px);
 height:min(820px,100dvh - 24px);background:var(--app-bg,#F2F1EC);color:var(--app-fg,#111);border:1px solid var(--app-fg,#111)}
#bstar-ref-sheet header{display:flex;align-items:baseline;gap:12px;padding:14px 16px 10px;border-bottom:1px solid var(--app-fg,#111)}
#bstar-ref-sheet h2{margin:0;font-size:18px;font-weight:600;letter-spacing:-.01em}
#bstar-ref-sheet .br-note{flex:1;font-size:12.5px;color:var(--bstar-mute,#777)}
#bstar-ref-sheet .br-tag{font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-ref-sheet .br-row{display:flex;gap:6px;align-items:center;padding:8px 16px;border-bottom:1px solid var(--bstar-hair,#ccc);
 overflow-x:auto;scrollbar-width:thin}
#bstar-ref-sheet .br-row button,#bstar-ref-sheet header button{flex:none;border:1px solid var(--bstar-hair,#ccc);background:transparent;
 color:inherit;padding:0 9px;height:${TOUCH ? 36 : 26}px;cursor:pointer;white-space:nowrap}
#bstar-ref-sheet [data-colls]{flex-wrap:wrap}
#bstar-ref-sheet header [data-nsfw][hidden]{display:none}
#bstar-ref-sheet .br-row button[aria-pressed=true],#bstar-ref-sheet header button[aria-pressed=true]{background:var(--app-fg,#111);color:var(--app-bg,#fff);border-color:var(--app-fg,#111)}
#bstar-ref-sheet .br-row button small{opacity:.6;margin-left:6px}
#bstar-ref-sheet input{flex:1 0 180px;height:${TOUCH ? 36 : 26}px;padding:0 9px;border:1px solid var(--bstar-hair,#ccc);
 background:transparent;color:inherit;font:inherit;font-size:${TOUCH ? 16 : 13}px;outline-offset:-1px}
#bstar-ref-sheet .br-body{display:grid;grid-template-columns:1fr 300px;min-height:0}
#bstar-ref-sheet .br-body:has(>aside[hidden]){grid-template-columns:1fr}
#bstar-ref-sheet .br-grid{overflow:auto;display:grid;grid-template-columns:repeat(auto-fill,minmax(${TOUCH ? 104 : 120}px,1fr));
 align-content:start;gap:1px;background:var(--bstar-hair,#ccc)}
#bstar-ref-sheet .br-grid button{display:flex;flex-direction:column;align-items:stretch;gap:4px;padding:6px 6px 8px;border:0;
 background:var(--app-bg,#fff);color:inherit;cursor:pointer;text-align:left}
#bstar-ref-sheet .br-grid button:hover,#bstar-ref-sheet .br-grid button:focus-visible{outline:1px solid var(--app-fg,#111);outline-offset:-1px}
#bstar-ref-sheet .br-grid button[aria-pressed=true]{outline:2px solid var(--app-fg,#111);outline-offset:-2px}
#bstar-ref-sheet .br-grid img{width:100%;aspect-ratio:3/4;object-fit:contain;background:#fff;display:block}
#bstar-ref-sheet .br-grid span{font-size:12px;line-height:1.25;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;min-height:2.5em}
#bstar-ref-sheet .br-empty{grid-column:1/-1;padding:40px 16px;background:var(--app-bg,#fff);color:var(--bstar-mute,#777);font-size:13px}
#bstar-ref-sheet aside{border-left:1px solid var(--app-fg,#111);display:flex;flex-direction:column;gap:10px;padding:12px;overflow:auto}
#bstar-ref-sheet aside img{width:100%;max-height:46vh;object-fit:contain;background:#fff;border:1px solid var(--bstar-hair,#ccc)}
#bstar-ref-sheet aside h3{margin:0;font-size:14px;font-weight:600}
#bstar-ref-sheet aside p{margin:0;font-size:12.5px;line-height:1.4;color:var(--bstar-mute,#777)}
#bstar-ref-sheet aside .br-views{display:flex;flex-wrap:wrap;gap:4px}
#bstar-ref-sheet aside .br-views button{border:1px solid var(--bstar-hair,#ccc);background:transparent;color:inherit;padding:0 7px;
 height:${TOUCH ? 34 : 22}px;cursor:pointer}
#bstar-ref-sheet aside .br-views button[aria-pressed=true]{background:var(--app-fg,#111);color:var(--app-bg,#fff)}
#bstar-ref-sheet aside [data-attach]{height:${TOUCH ? 44 : 34}px;border:1px solid var(--app-fg,#111);background:var(--app-fg,#111);
 color:var(--app-bg,#fff);cursor:pointer;font-weight:500}
#bstar-ref-sheet aside [data-attach]:disabled{opacity:.45;cursor:default}
#bstar-ref-sheet footer{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 16px;
 border-top:1px solid var(--bstar-hair,#ccc);color:var(--bstar-mute,#777)}
#bstar-ref-tags{display:flex;flex-wrap:wrap;gap:6px;margin:8px 12px 0}
#bstar-ref-tags>div{display:flex;align-items:center;gap:8px;padding:4px 4px 4px 6px;max-width:100%;
 border:1px solid var(--app-fg,#111);color:var(--app-fg,#111)}
#bstar-ref-tags img{width:28px;height:28px;flex:none;object-fit:contain;background:#fff}
#bstar-ref-tags span{flex:none;white-space:nowrap}
#bstar-ref-tags b{font-weight:500;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:220px}
#bstar-ref-tags button{border:0;background:transparent;color:inherit;cursor:pointer;width:${TOUCH ? 36 : 24}px;height:${TOUCH ? 36 : 24}px;font-size:16px;line-height:1}
@media (max-width:760px){#bstar-ref-sheet .br-body{grid-template-columns:1fr}
 #bstar-ref-sheet [data-colls]{flex-wrap:nowrap}
 #bstar-ref-sheet .br-note{display:none}
 #bstar-ref-sheet aside{position:absolute;left:12px;right:12px;bottom:12px;max-height:70dvh;background:var(--app-bg,#fff);border:1px solid var(--app-fg,#111)}
 #bstar-ref-sheet aside[hidden]{display:none}}
`;
  document.head.append(css);

  async function load(path) {
    const r = await send.call(window, `${API}${path}`, { credentials: 'same-origin' });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }

  // The tags above the message box while references wait for the next picture.
  function tags() {
    const box = document.getElementById('message-input-container');
    const refs = pending();
    let t = document.getElementById('bstar-ref-tags');
    if (!box || !refs.length) { if (t) t.remove(); return; }
    const key = refs.map(r => r.chip).join(',');
    if (t && t.parentElement === box && t.dataset.key === key) return;
    if (t) t.remove();
    t = document.createElement('div');
    t.id = 'bstar-ref-tags';
    t.dataset.key = key;
    refs.forEach((r, k) => {
      const d = document.createElement('div');
      d.innerHTML = '<img alt=""><span style="font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;' +
        'text-transform:uppercase"></span><b></b><button type="button">×</button>';
      d.querySelector('img').src = chips.thumb(r.chip);
      d.querySelector('span').textContent = word(r.kind);
      d.querySelector('b').textContent = r.n;
      d.title = T('Drag into the message to place it there', '拖进消息里，放在那个位置', '拖進訊息裡，放在那個位置');
      d.querySelector('button').setAttribute('aria-label', T(`Take off the reference ${r.n}`, `移除参考图 ${r.n}`, `移除參考圖 ${r.n}`));
      d.querySelector('button').onclick = () => takeOff((i, ch) => ch.id === r.chip);
      chips.dragSource(d, r.chip, r.label);
      t.append(d);
    });
    const pose = document.getElementById('bstar-pose-tag');
    if (pose && pose.parentElement === box) pose.after(t); else box.prepend(t);
  }

  function openSheet() {
    if (document.getElementById('bstar-ref-sheet')) return;
    const back = document.activeElement;
    const sheet = document.createElement('div');
    sheet.id = 'bstar-ref-sheet';
    sheet.innerHTML =
      '<section role="dialog" aria-modal="true" aria-labelledby="bstar-ref-title">' +
      `<header><h2 id="bstar-ref-title">${T('References', '参考图', '參考圖')}</h2><span class="br-note">` +
      T('Choose up to 3 (an outfit, face, hairstyle, expression, scene, light, prop, piece of furniture or pose) for ' +
        'your next picture, then say what to do with them: "dress the fox in this outfit", "draw the fox in this pose". ' +
        'Image must be on.',
        '为下一张图片选最多 3 个（服装、面孔、发型、表情、场景、光线、道具、家具或姿势），再说要怎么用：' +
        '“给狐狸穿上这套衣服”“把狐狸画成这个姿势”。需要打开“图片”。',
        '為下一張圖片選最多 3 個（服裝、臉孔、髮型、表情、場景、光線、道具、家具或姿勢），再說要怎麼用：' +
        '「給狐狸穿上這套衣服」「把狐狸畫成這個姿勢」。需要開啟「圖片」。') + '</span>' +
      `<button type="button" data-nsfw class="br-tag" hidden aria-pressed="false" title="${T('Admins: also show NSFW outfits and poses', '管理员：同时显示 NSFW 服装和姿势', '管理員：同時顯示 NSFW 服裝和姿勢')}">NSFW</button>` +
      `<button type="button" data-close>${T('Close', '关闭', '關閉')}</button></header>` +
      `<div class="br-row" role="toolbar" aria-label="${T('Collections', '合集', '合集')}" data-colls></div>` +
      `<div class="br-row" role="toolbar" aria-label="${T('Categories', '分类', '分類')}" data-cats></div>` +
      '<div class="br-body"><div class="br-grid" role="list"></div><aside hidden aria-live="polite"></aside></div>' +
      '<footer><span class="br-tag" data-count></span><span class="br-tag" data-attached></span></footer></section>';
    document.body.append(sheet);
    const q = s => sheet.querySelector(s);
    const grid = q('.br-grid'), aside = q('aside'), collsRow = q('[data-colls]'), catsRow = q('[data-cats]');
    let coll = null, cat = 'All', query = '', items = [], chosen = null;

    const close = () => {
      sheet.remove();
      document.removeEventListener('keydown', onKey, true);
      // back to the message, where the chip went, so typing goes on there (not into the + button)
      if (window.bstarChips && window.bstarChips.focus()) return;
      if (back && back.isConnected) back.focus();
    };
    const onKey = e => {
      if (e.key !== 'Escape') return;
      e.preventDefault(); e.stopPropagation();
      if (!aside.hidden && matchMedia('(max-width:760px)').matches) { aside.hidden = true; return; }
      close();
    };
    document.addEventListener('keydown', onKey, true);
    sheet.addEventListener('pointerdown', e => { if (e.target === sheet) close(); });
    q('[data-close]').onclick = close;

    const attachedText = () => {
      const n = pending().length;
      q('[data-attached]').textContent = n ? T(`${n} of ${MAX} in your message`, `消息里已有 ${n}/${MAX}`, `訊息裡已有 ${n}/${MAX}`) : '';
    };

    function show(entry) {
      chosen = entry;
      let view = 0;
      aside.hidden = false;
      // The button before the description, which can be long: it stays in sight without scrolling.
      aside.innerHTML = '<img alt=""><h3></h3><div class="br-views"></div>' +
        `<button type="button" data-attach>${T('Put in message', '放进消息', '放進訊息')}</button><p data-status></p><p data-desc></p>`;
      const img = aside.querySelector('img'), views = aside.querySelector('.br-views');
      const status = aside.querySelector('[data-status]'), attach = aside.querySelector('[data-attach]');
      aside.querySelector('h3').textContent = entry.n;
      aside.querySelector('[data-desc]').textContent = entry.d;
      const paintView = () => {
        img.src = thumb(entry.a[view].t);
        for (const b of views.children) b.setAttribute('aria-pressed', Number(b.dataset.v) === view);
      };
      if (entry.a.length > 1) {
        entry.a.forEach((a, k) => {
          const b = document.createElement('button');
          b.type = 'button'; b.dataset.v = k; b.className = 'br-tag';
          b.textContent = a.l || T(`View ${k + 1}`, `视角 ${k + 1}`, `視角 ${k + 1}`);
          b.onclick = () => { view = k; paintView(); };
          views.append(b);
        });
      }
      paintView();
      for (const b of grid.querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.id === entry.id);
      attach.onclick = () => {
        const list = pending();
        if (list.some(r => r.c === coll.id && r.id === entry.id && r.v === view)) {
          status.textContent = T('Already in the message.', '已经在消息里了。', '已經在訊息裡了。'); return;
        }
        if (list.length >= MAX) {
          status.textContent = T(`${MAX} at most: take one off above the message box first.`,
            `最多 ${MAX} 个：先在输入框上方移除一个。`, `最多 ${MAX} 個：先在輸入框上方移除一個。`);
          return;
        }
        const kind = coll.kind.charAt(0).toUpperCase() + coll.kind.slice(1);
        if (!chips || !chips.insert(`ref:${coll.id}/${entry.id}/${view}${entry.x ? '!' : ''}`, `${kind} · ${entry.n}`)) {
          status.textContent = T('Open a chat first: the reference goes into its message box.',
            '先打开一个对话：参考图会放进它的输入框。', '先開啟一個對話：參考圖會放進它的輸入框。'); return;
        }
        tags();
        status.textContent = T('Put in your message where the cursor was. Drag its tag above the message box to move it. ' +
          'Turn on Image, then say what to do with it.',
          '已放进消息里光标所在的位置。拖动输入框上方的标签可以移动它。打开“图片”，再说要怎么用。',
          '已放進訊息裡游標所在的位置。拖曳輸入框上方的標籤可以移動它。開啟「圖片」，再說要怎麼用。');
        attachedText();
      };
    }

    function draw() {
      const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
      const list = items.filter(e => (cat === 'All' || e.c === cat) && words.every(w => e.s.includes(w) || e.n.toLowerCase().includes(w)));
      const shown = list.slice(0, 600);
      grid.replaceChildren(...shown.map(e => {
        const b = document.createElement('button');
        b.type = 'button';
        b.dataset.id = e.id;
        b.setAttribute('role', 'listitem');
        b.setAttribute('aria-pressed', !!chosen && chosen.id === e.id);
        b.title = e.n;
        b.innerHTML = '<img loading="lazy" decoding="async" alt=""><span></span>';
        b.firstChild.src = thumb(e.a[0].t);
        b.lastChild.textContent = e.n;
        b.onclick = () => show(e);
        return b;
      }));
      if (!list.length) {
        const d = document.createElement('div');
        d.className = 'br-empty';
        d.textContent = items.length ? T('Nothing by that name.', '没有叫这个名字的。', '沒有叫這個名字的。')
          : T('No references on this box yet (models/pull.sh references).', '这台机器上还没有参考图（models/pull.sh references）。',
            '這台機器上還沒有參考圖（models/pull.sh references）。');
        grid.append(d);
      }
      q('[data-count]').textContent = list.length > shown.length
        ? T(`${shown.length} of ${list.length} shown · search to narrow`, `显示 ${shown.length}/${list.length} · 搜索可缩小范围`,
            `顯示 ${shown.length}/${list.length} · 搜尋可縮小範圍`)
        : T(`${list.length} of ${items.length}`, `${list.length}/${items.length}`, `${list.length}/${items.length}`);
      for (const b of catsRow.querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.cat === cat);
    }

    async function pick(c) {
      coll = c; cat = 'All'; chosen = null; query = ''; aside.hidden = true;   // a search is for one collection
      for (const b of collsRow.children) b.setAttribute('aria-pressed', b.dataset.coll === c.id);
      grid.replaceChildren();
      const on = nsfwOn(), key = on ? `${c.id}+nsfw` : c.id;
      try {
        items = lists[key] || (lists[key] = (await load(`/list/${encodeURIComponent(c.id)}${on ? '?nsfw=1' : ''}`)).items || []);
      } catch (e) {
        items = [];
      }
      if (coll !== c) return;
      catsRow.replaceChildren(...['All', ...(c.categories || []), ...(on ? c.nsfw_categories || [] : [])].map(name => {
        const b = document.createElement('button');
        b.type = 'button'; b.dataset.cat = name; b.className = 'br-tag'; b.textContent = name === 'All' ? T('All', '全部', '全部') : word(name);
        b.onclick = () => { cat = name; draw(); };
        return b;
      }));
      const search = document.createElement('input');
      search.type = 'search'; search.placeholder = T(`Search ${c.name.toLowerCase()}`, `搜索${word(c.name)}`, `搜尋${word(c.name)}`);
      search.setAttribute('aria-label', search.placeholder);
      search.value = query;
      search.oninput = () => { query = search.value; draw(); };
      catsRow.prepend(search);
      draw();
      if (!TOUCH) search.focus();
    }

    function colls(keep) {
      const on = nsfwOn();
      const shown = collections.filter(c => c.count || (on && c.nsfw_count));
      collsRow.replaceChildren(...shown.map(c => {
        const b = document.createElement('button');
        b.type = 'button'; b.dataset.coll = c.id; b.className = 'br-tag';
        b.innerHTML = '<span></span><small></small>';
        b.firstChild.textContent = word(c.name);
        b.lastChild.textContent = c.count + (on ? c.nsfw_count || 0 : 0);
        b.onclick = () => pick(c);
        return b;
      }));
      const nsfw = q('[data-nsfw]');
      nsfw.hidden = !canNsfw;
      nsfw.setAttribute('aria-pressed', on);
      attachedText();
      const next = shown.find(c => keep && c.id === keep.id) || shown[0];
      if (next) pick(next);
      else { items = []; draw(); }
    }
    q('[data-nsfw]').onclick = () => {
      if (nsfwOn()) {
        sessionStorage.removeItem(NSFW);
        takeOff(i => i.x);                         // off: nothing NSFW goes with the next picture
      } else sessionStorage.setItem(NSFW, '1');
      colls(coll);
    };

    (async () => {
      try {
        if (!collections) {
          const index = await load('');
          collections = index.collections || [];
          canNsfw = index.nsfw === true;
        }
      } catch (e) {
        collections = [];
      }
      colls(null);
    })();
  }

  // The + menu's row, under Image and its Size and Pose rows.
  function build(like) {
    const row = document.createElement('div');
    row.id = 'bstar-image-refs';
    row.className = like.className;
    row.setAttribute('role', 'menuitem');
    row.tabIndex = -1;
    row.innerHTML =
      '<div class="flex flex-1 gap-2 items-center truncate">' +
      '<div class="shrink-0" style="display:flex"><svg viewBox="0 0 14 14" width="14" height="14" aria-hidden="true" ' +
      'fill="none" stroke="currentColor" stroke-width="1.2"><rect x="1.5" y="3.5" width="7" height="9"/>' +
      `<path d="M5.5 1.5h7v9"/></svg></div><div class="truncate">${T('References', '参考图', '參考圖')}</div></div>`;
    const open = e => {
      e.preventDefault();
      e.stopPropagation();
      (document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      requestAnimationFrame(openSheet);
    };
    row.addEventListener('click', open);
    row.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') open(e); });
    return row;
  }

  function place() {
    // Image's model button, by a selector, so the build adds its Chinese names (locale_labels.py)
    const pick = document.querySelector('button[role="menuitem"][aria-label="Choose image model"]')
      || document.querySelector('button[role="menuitem"][aria-label="Choose video model"]');
    const imageRow = pick && pick.closest('[role="presentation"]');
    const item = imageRow && imageRow.parentElement;
    const ours = document.getElementById('bstar-image-refs');
    tags();
    if (!item) { if (ours) ours.remove(); return; }
    // Follow the selected feature and any adjacent Size and Pose rows.
    let after = item;
    for (const id of ['bstar-image-size', 'bstar-image-pose', 'bstar-video-size']) {
      const el = document.getElementById(id);
      if (el && el.previousElementSibling === after) after = el;
    }
    if (!ours || ours.previousElementSibling !== after) {
      if (ours) ours.remove();
      after.after(build(imageRow));
    }
  }

  if (chips) chips.onChange(tags);
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; place(); });
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
