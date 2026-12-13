/* Binary Star on the chat page: the References sheet (models/references/README.md). The message box's
   + menu gets a References row under Image (and its Size and Pose rows). It opens a sheet of PoseWear's
   catalogs: outfits, anime outfits, historical dress, portraits, hair & eyes, expressions, scenes,
   lighting, props, furniture and poses, each with its categories and a search. Picking one shows it larger,
   with its views and description; "Use in next picture" adds it (at most 3: the edit takes four
   pictures, one is yours). The chosen ones show as tags above the message box (× takes one off).

   They go with the next message sent while Image is on, as features.image_generation.references,
   beside the model pick, the size and the pose, with a note on that message telling the chat model
   what each one is; then they are cleared. The server adds their full pictures after the pictures the
   image tool is given (gateway/open-webui/references.py), so "dress the fox in this outfit" is one
   edit. Loaded after image-pose.js (the image build in gateway/compose.yaml).

   NSFW: for admins the sheet has an NSFW switch, off in every new tab (sessionStorage bstar-nsfw,
   shared with the Pose sheet). On, it adds the outfits and poses the build calls NSFW; they make new
   pictures only (the server refuses them on a picture given to the image tool), and turning it off
   takes them off the next picture. */
(() => {
  const KEY = 'bstar-references';          // this tab only: the references for the next picture
  const MAX = 3;
  const TOUCH = matchMedia('(pointer: coarse)').matches;
  const API = '/api/binarystar/references';
  const send = window.fetch;
  const NSFW = 'bstar-nsfw';                // this tab only: "1" while an admin has NSFW on
  let collections = null, canNsfw = false;
  const lists = {};
  const nsfwOn = () => canNsfw && sessionStorage.getItem(NSFW) === '1';

  const pending = () => {
    try { return JSON.parse(sessionStorage.getItem(KEY)) || []; } catch (e) { return []; }
  };
  const setPending = list => {
    if (list.length) sessionStorage.setItem(KEY, JSON.stringify(list));
    else sessionStorage.removeItem(KEY);
    tags();
  };
  const thumb = rel => `${API}/files/${rel.split('/').map(encodeURIComponent).join('/')}`;

  // The note on the next message: the chat model can't see the + menu or the references.
  function tell(messages, refs) {
    const last = Array.isArray(messages) && messages[messages.length - 1];
    if (!last || last.role !== 'user') return;
    const lines = refs.map((r, k) => `- reference ${k + 1}: ${r.kind}, ${r.d.slice(0, 300)}`).join('\n');
    const note = `\n\n(References chosen in the + menu, which the image tool adds by itself after the pictures ` +
      `you pass it:\n${lines}\nCall the image tool now. Pass it the picture to change if there is one: then ` +
      'it is picture 1 and the references are pictures 2, 3 and 4. With no picture to change, the references ' +
      'are pictures 1, 2 and 3. In the prompt, say what to take from each picture by its number, for example ' +
      '"dress the character from picture 1 in the outfit from picture 2". The references are only sources: ' +
      'do not draw the people in them.' + (refs.some(r => r.x) ? ' Some are NSFW, which only make a new picture: ' +
      'do not pass the image tool any picture, describe the new one instead.' : '') + ')';
    if (typeof last.content === 'string') last.content += note;
    else if (Array.isArray(last.content)) last.content.push({ type: 'text', text: note.trim() });
  }

  window.fetch = function (input, init) {
    try {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : '';
      const refs = pending();
      if (refs.length && init && typeof init.body === 'string' && /\/api\/(v1\/)?chat\/completions(\?|$)/.test(url)) {
        const body = JSON.parse(init.body);
        const image = body && body.features && body.features.image_generation;
        if (image && Array.isArray(body.messages)) {
          body.features.image_generation = { ...(typeof image === 'object' ? image : {}),
                                             references: refs.map(r => ({ c: r.c, id: r.id, v: r.v })) };
          tell(body.messages, refs);
          init = { ...init, body: JSON.stringify(body) };
          setPending([]);
        }
      }
    } catch (e) {
      // not JSON, or not ours: send it as it was
    }
    return send.call(this, input, init);
  };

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
    const key = refs.map(r => `${r.c}/${r.id}/${r.v}`).join(',');
    if (t && t.parentElement === box && t.dataset.key === key) return;
    if (t) t.remove();
    t = document.createElement('div');
    t.id = 'bstar-ref-tags';
    t.dataset.key = key;
    refs.forEach((r, k) => {
      const d = document.createElement('div');
      d.innerHTML = '<img alt=""><span style="font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;' +
        'text-transform:uppercase"></span><b></b><button type="button">×</button>';
      d.querySelector('img').src = thumb(r.t);
      d.querySelector('span').textContent = r.kind;
      d.querySelector('b').textContent = r.n;
      d.querySelector('b').title = r.d;
      d.querySelector('button').setAttribute('aria-label', `Take off the reference ${r.n}`);
      d.querySelector('button').onclick = () => setPending(pending().filter((_, j) => j !== k));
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
      '<header><h2 id="bstar-ref-title">References</h2><span class="br-note">Choose up to 3 (an outfit, face, ' +
      'hairstyle, expression, scene, light, prop, piece of furniture or pose) for your next picture, then say ' +
      'what to do with them: "dress the fox in this outfit", "draw the fox in this pose". Image must be on.</span>' +
      '<button type="button" data-nsfw class="br-tag" hidden aria-pressed="false" title="Admins: also show NSFW outfits and ' +
      'poses, for new pictures only">NSFW</button><button type="button" data-close>Close</button></header>' +
      '<div class="br-row" role="toolbar" aria-label="Collections" data-colls></div>' +
      '<div class="br-row" role="toolbar" aria-label="Categories" data-cats></div>' +
      '<div class="br-body"><div class="br-grid" role="list"></div><aside hidden aria-live="polite"></aside></div>' +
      '<footer><span class="br-tag" data-count></span><span class="br-tag" data-attached></span></footer></section>';
    document.body.append(sheet);
    const q = s => sheet.querySelector(s);
    const grid = q('.br-grid'), aside = q('aside'), collsRow = q('[data-colls]'), catsRow = q('[data-cats]');
    let coll = null, cat = 'All', query = '', items = [], chosen = null;

    const close = () => {
      sheet.remove();
      document.removeEventListener('keydown', onKey, true);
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
      q('[data-attached]').textContent = n ? `${n} of ${MAX} chosen for the next picture` : '';
    };

    function show(entry) {
      chosen = entry;
      let view = 0;
      aside.hidden = false;
      // The button before the description, which can be long: it stays in sight without scrolling.
      aside.innerHTML = '<img alt=""><h3></h3><div class="br-views"></div>' +
        '<button type="button" data-attach>Use in next picture</button><p data-status></p><p data-desc></p>';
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
          b.textContent = a.l || `View ${k + 1}`;
          b.onclick = () => { view = k; paintView(); };
          views.append(b);
        });
      }
      paintView();
      for (const b of grid.querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.id === entry.id);
      attach.onclick = () => {
        const list = pending();
        if (list.some(r => r.c === coll.id && r.id === entry.id && r.v === view)) {
          status.textContent = 'Already chosen.'; return;
        }
        if (list.length >= MAX) { status.textContent = `${MAX} at most: take one off above the message box first.`; return; }
        setPending([...list, { c: coll.id, id: entry.id, v: view, kind: coll.kind, n: entry.n, t: entry.a[view].t,
                               d: `${entry.n}. ${entry.d}`.trim(), ...(entry.x ? { x: 1 } : {}) }]);
        status.textContent = entry.x ? 'Chosen for your next picture: a new one, as NSFW never changes a picture ' +
          'you give. Turn on Image, then describe it.' : 'Chosen for your next picture. Turn on Image, then say what to do with it.';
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
        d.textContent = items.length ? 'Nothing by that name.' : 'No references on this box yet (models/pull.sh references).';
        grid.append(d);
      }
      q('[data-count]').textContent = list.length > shown.length
        ? `${shown.length} of ${list.length} shown · search to narrow` : `${list.length} of ${items.length}`;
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
        b.type = 'button'; b.dataset.cat = name; b.className = 'br-tag'; b.textContent = name;
        b.onclick = () => { cat = name; draw(); };
        return b;
      }));
      const search = document.createElement('input');
      search.type = 'search'; search.placeholder = `Search ${c.name.toLowerCase()}`;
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
        b.firstChild.textContent = c.name;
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
        setPending(pending().filter(r => !r.x));   // off: nothing NSFW goes with the next picture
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
      '<path d="M5.5 1.5h7v9"/></svg></div><div class="truncate">References</div></div>';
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
    const pick = [...document.querySelectorAll('button[role="menuitem"][aria-label]')]
      .find(b => /image/i.test(b.getAttribute('aria-label')));
    const imageRow = pick && pick.closest('[role="presentation"]');
    const item = imageRow && imageRow.parentElement;
    const ours = document.getElementById('bstar-image-refs');
    tags();
    if (!item) { if (ours) ours.remove(); return; }
    // after the last of Image, Size and Pose that directly follow one another
    let after = item;
    for (const id of ['bstar-image-size', 'bstar-image-pose']) {
      const el = document.getElementById(id);
      if (el && el.previousElementSibling === after) after = el;
    }
    if (!ours || ours.previousElementSibling !== after) {
      if (ours) ours.remove();
      after.after(build(imageRow));
    }
  }

  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; place(); });
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
