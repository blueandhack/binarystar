/* Binary Star on the chat page: the Pose picker (models/poses/README.md). The message box's + menu
   gets a Pose row under Image (and its Size row). It opens a sheet of grey mannequins, grouped
   Standing, Action, Sitting, Kneeling, Crouching and Lying, with a search; the poses and their small
   pictures come from /api/binarystar/poses (gateway/open-webui/poses.py).

   A chosen pose goes into the message as a chip where the cursor is (image-chips.js), with a tag above
   the message box that can be dragged into the text to move the chip there (× takes it off). The
   message sent while Image is on carries it as features.image_generation.pose, and the chat shows the
   chip in the history. The server then puts the character in the picture given to the image tool, or
   in the one it has just made, into that pose. One pose a message: choosing another replaces it.
   Loaded after image-chips.js and image-size.js (the image build in gateway/compose.yaml).

   Make a pose: the sheet's button opens the pose editor (gateway/open-webui/pose-editor.html, VNCCS Pose
   Studio's 3D mannequin, posed by dragging) in a frame over the page, starting from the pose chosen;
   "Use this pose" there puts the pose made into the message as a chip (image-chips.js keeps its
   picture), used like any other.

   NSFW: for admins the sheet has an NSFW switch, off in every new tab (sessionStorage bstar-nsfw,
   shared with the References sheet). On, it adds the poses poses.json calls NSFW; they make new
   pictures only, and turning it off takes such a pose off the next picture. */
(() => {
  const chips = window.bstarChips;
  const NSFW = 'bstar-nsfw';                 // this tab only: "1" while an admin has NSFW on
  const TOUCH = matchMedia('(pointer: coarse)').matches;
  const indexes = {};                        // {groups, poses, nsfw} without and with NSFW, fetched when needed
  let index = null;

  // The pose chip in the message box: {id, name, nsfw, chip}.
  const chosen = () => {
    const c = chips && chips.poses()[0];
    if (!c) return null;
    const i = chips.info(c.id);
    return { id: i.pose, name: chips.nameOf(c.label), ...(i.x ? { nsfw: true } : {}), chip: c.id };
  };
  function choose(pose) {
    if (!chips) return;
    chips.remove(c => c.id.startsWith('pose:'));
    if (pose) chips.insert(`pose:${pose.id}${pose.nsfw ? '!' : ''}`, `Pose · ${pose.name}`);
    refresh();
  }
  const thumb = id => `/api/binarystar/poses/${encodeURIComponent(id)}.webp`;


  const css = document.createElement('style');
  css.textContent = `
#bstar-pose-sheet{position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;
 background:color-mix(in oklab,var(--app-fg,#111) 28%,transparent)}
#bstar-pose-sheet>section{display:flex;flex-direction:column;width:min(920px,100vw - 24px);height:min(760px,100dvh - 24px);
 background:var(--app-bg,#F2F1EC);color:var(--app-fg,#111);border:1px solid var(--app-fg,#111)}
#bstar-pose-sheet header{display:flex;align-items:baseline;gap:12px;padding:14px 16px 10px;border-bottom:1px solid var(--app-fg,#111)}
#bstar-pose-sheet h2{margin:0;font-size:18px;font-weight:600;letter-spacing:-.01em}
#bstar-pose-sheet .bp-note{flex:1;font-size:12.5px;color:var(--bstar-mute,#777)}
#bstar-pose-sheet .bp-tag{font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-pose-sheet .bp-bar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:10px 16px;border-bottom:1px solid var(--bstar-hair,#ccc)}
#bstar-pose-sheet .bp-bar button,#bstar-pose-sheet header button{border:1px solid var(--bstar-hair,#ccc);background:transparent;
 color:inherit;padding:0 9px;height:${TOUCH ? 36 : 26}px;cursor:pointer}
#bstar-pose-sheet header [data-nsfw][hidden]{display:none}
#bstar-pose-sheet .bp-bar button[aria-pressed=true],#bstar-pose-sheet header button[aria-pressed=true]{background:var(--app-fg,#111);color:var(--app-bg,#fff);border-color:var(--app-fg,#111)}
#bstar-pose-sheet input{flex:1 1 160px;min-width:120px;height:${TOUCH ? 36 : 26}px;padding:0 9px;border:1px solid var(--bstar-hair,#ccc);
 background:transparent;color:inherit;font:inherit;font-size:${TOUCH ? 16 : 13}px;outline-offset:-1px}
#bstar-pose-sheet .bp-grid{flex:1;overflow:auto;display:grid;grid-template-columns:repeat(auto-fill,minmax(${TOUCH ? 104 : 116}px,1fr));
 align-content:start;gap:1px;background:var(--bstar-hair,#ccc);border-bottom:1px solid var(--bstar-hair,#ccc)}
#bstar-pose-sheet .bp-grid button{display:flex;flex-direction:column;align-items:stretch;gap:4px;padding:6px 6px 8px;border:0;
 background:var(--app-bg,#fff);color:inherit;cursor:pointer;text-align:left}
#bstar-pose-sheet .bp-grid button:hover,#bstar-pose-sheet .bp-grid button:focus-visible{outline:1px solid var(--app-fg,#111);outline-offset:-1px}
#bstar-pose-sheet .bp-grid button[aria-pressed=true]{outline:2px solid var(--app-fg,#111);outline-offset:-2px}
#bstar-pose-sheet .bp-grid img{width:100%;aspect-ratio:1;object-fit:contain;background:#fff;display:block}
#bstar-pose-sheet .bp-grid span{font-size:12px;line-height:1.25;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;min-height:2.5em}
#bstar-pose-sheet .bp-empty{grid-column:1/-1;padding:40px 16px;background:var(--app-bg,#fff);color:var(--bstar-mute,#777);font-size:13px}
#bstar-pose-sheet footer{display:flex;justify-content:space-between;align-items:center;padding:8px 16px;color:var(--bstar-mute,#777)}
#bstar-pose-editor{position:fixed;inset:0;z-index:10000;display:flex;align-items:center;justify-content:center;
 background:color-mix(in oklab,var(--app-fg,#111) 28%,transparent)}
#bstar-pose-editor iframe{width:min(1100px,100vw - 24px);height:min(860px,100dvh - 24px);border:1px solid var(--app-fg,#111);background:var(--app-bg,#F2F1EC)}
@media (max-width:760px){#bstar-pose-editor iframe{width:100vw;height:100dvh;border:0}}
#bstar-pose-sheet header [data-make]{background:var(--app-fg,#111);color:var(--app-bg,#fff);border-color:var(--app-fg,#111)}
#bstar-pose-tag{display:flex;align-items:center;gap:8px;margin:8px 12px 0;padding:4px 4px 4px 6px;width:max-content;max-width:calc(100% - 24px);
 border:1px solid var(--app-fg,#111);color:var(--app-fg,#111)}
#bstar-pose-tag img{width:28px;height:28px;object-fit:contain;background:#fff}
#bstar-pose-tag b{font-weight:500;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#bstar-pose-tag button{border:0;background:transparent;color:inherit;cursor:pointer;width:${TOUCH ? 36 : 24}px;height:${TOUCH ? 36 : 24}px;font-size:16px;line-height:1}
`;
  document.head.append(css);

  const nsfwOn = () => !!(indexes.plain && indexes.plain.nsfw) && sessionStorage.getItem(NSFW) === '1';
  async function load() {
    if (!indexes.plain || !indexes.plain.poses.length) indexes.plain = await fetchIndex('');
    const key = nsfwOn() ? 'nsfw' : 'plain';
    if (!indexes[key] || !indexes[key].poses.length) indexes[key] = await fetchIndex('?nsfw=1');
    index = indexes[key];
    return index;
  }
  async function fetchIndex(query) {
    const r = await fetch(`/api/binarystar/poses${query}`, { credentials: 'same-origin' });
    return r.ok ? await r.json() : { groups: [], poses: [] };
  }

  // The sheet of poses.
  function openSheet() {
    if (document.getElementById('bstar-pose-sheet')) return;
    const back = document.activeElement;
    const sheet = document.createElement('div');
    sheet.id = 'bstar-pose-sheet';
    sheet.innerHTML =
      '<section role="dialog" aria-modal="true" aria-labelledby="bstar-pose-title">' +
      '<header><h2 id="bstar-pose-title">Pose</h2><span class="bp-note">Puts the character in your picture, ' +
      'or in the new one, into this pose. For the next picture only.</span>' +
      '<button type="button" data-make title="Pose a 3D mannequin yourself, starting from the pose chosen">Make a pose</button>' +
      '<button type="button" data-nsfw class="bp-tag" hidden aria-pressed="false" title="Admins: also show NSFW ' +
      'poses, for new pictures only">NSFW</button>' +
      '<button type="button" data-close aria-label="Close">Close</button></header>' +
      '<div class="bp-bar" role="toolbar" aria-label="Groups"></div>' +
      '<div class="bp-grid" role="list"></div>' +
      '<footer><span class="bp-tag" data-count></span><button type="button" data-none class="bp-tag" ' +
      'style="border:0;background:none;color:inherit;cursor:pointer;padding:6px 0">No pose</button></footer></section>';
    document.body.append(sheet);
    const bar = sheet.querySelector('.bp-bar'), grid = sheet.querySelector('.bp-grid');
    const count = sheet.querySelector('[data-count]');
    let group = 'All', query = '';

    const close = () => {
      sheet.remove();
      document.removeEventListener('keydown', onKey, true);
      // back to the message, where the chip went, so typing goes on there (not into the + button)
      if (window.bstarChips && window.bstarChips.focus()) return;
      if (back && back.isConnected) back.focus();
    };
    const onKey = e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    };
    document.addEventListener('keydown', onKey, true);
    sheet.addEventListener('pointerdown', e => { if (e.target === sheet) close(); });
    sheet.querySelector('[data-close]').onclick = close;
    sheet.querySelector('[data-make]').onclick = () => {
      const c = chosen();
      close();
      openEditor(c && !c.id.startsWith('made-') ? c.id : '');
    };
    sheet.querySelector('[data-none]').onclick = () => { choose(null); close(); };

    function draw() {
      const q = query.trim().toLowerCase();
      const now = chosen();
      const list = index.poses.filter(p => (group === 'All' || p.group === group) && (!q || p.name.toLowerCase().includes(q)));
      grid.replaceChildren(...list.map(p => {
        const b = document.createElement('button');
        b.type = 'button';
        b.setAttribute('role', 'listitem');
        b.setAttribute('aria-pressed', !!now && now.id === p.id);
        b.title = `${p.name} (${p.group})`;
        b.innerHTML = `<img loading="lazy" decoding="async" alt="" width="192" height="192"><span></span>`;
        b.firstChild.src = thumb(p.id);
        b.lastChild.textContent = p.name;
        b.onclick = () => { choose(p); close(); };
        return b;
      }));
      if (!list.length) {
        const e = document.createElement('div');
        e.className = 'bp-empty';
        e.textContent = index.poses.length ? 'No pose by that name.' : 'No poses on this box yet (models/pull.sh poses).';
        grid.append(e);
      }
      count.textContent = `${list.length} of ${index.poses.length}`;
      for (const b of bar.querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.group === group);
    }

    const nsfw = sheet.querySelector('[data-nsfw]');
    nsfw.onclick = () => {
      if (nsfwOn()) {
        sessionStorage.removeItem(NSFW);
        const c = chosen();
        if (c && c.nsfw) choose(null);         // off: no NSFW pose goes with the next picture
      } else sessionStorage.setItem(NSFW, '1');
      fill();
    };

    const fill = () => load().then(() => {
      nsfw.hidden = !(indexes.plain && indexes.plain.nsfw);
      nsfw.setAttribute('aria-pressed', nsfwOn());
      if (group !== 'All' && !index.groups.includes(group)) group = 'All';
      bar.replaceChildren();
      for (const g of ['All', ...index.groups]) {
        const b = document.createElement('button');
        b.type = 'button';
        b.dataset.group = g;
        b.className = 'bp-tag';
        b.textContent = g;
        b.onclick = () => { group = g; draw(); };
        bar.append(b);
      }
      const search = document.createElement('input');
      search.type = 'search';
      search.placeholder = 'Search poses';
      search.setAttribute('aria-label', 'Search poses');
      search.value = query;
      search.oninput = () => { query = search.value; draw(); };
      bar.append(search);
      draw();
      if (!TOUCH) search.focus();
    });
    fill();
  }

  // The pose editor, in a frame over the page (its own page: the 3D viewer keeps its own styles and
  // events). It says what was made by postMessage, from this origin only.
  function openEditor(from) {
    if (document.getElementById('bstar-pose-editor') || !chips) return;
    const back = document.activeElement;
    const wrap = document.createElement('div');
    wrap.id = 'bstar-pose-editor';
    const frame = document.createElement('iframe');
    const q = new URLSearchParams({ theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
                                    ...(nsfwOn() ? { nsfw: '1' } : {}), ...(from ? { from } : {}) });
    frame.src = `/api/binarystar/pose-studio?${q}`;
    frame.title = 'Make a pose';
    wrap.append(frame);
    document.body.append(wrap);
    const close = () => {
      wrap.remove();
      window.removeEventListener('message', onMessage);
      document.removeEventListener('keydown', onKey, true);
      if (!chips.focus() && back && back.isConnected) back.focus();
    };
    const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
    const onMessage = e => {
      if (e.origin !== location.origin || e.source !== frame.contentWindow || !e.data) return;
      if (e.data.type === 'bstar-pose-cancel') close();
      if (e.data.type === 'bstar-pose-made' && typeof e.data.png === 'string' && e.data.png.startsWith('data:image/png;base64,')) {
        const id = chips.made.put(e.data.png, typeof e.data.thumb === 'string' ? e.data.thumb : '');
        close();
        if (id) choose({ id, name: 'My pose' });
      }
    };
    window.addEventListener('message', onMessage);
    document.addEventListener('keydown', onKey, true);
    wrap.addEventListener('pointerdown', e => { if (e.target === wrap) close(); });
    frame.addEventListener('load', () => frame.focus());
  }

  // The + menu's row, under Image's Size row (or Image itself).
  function build(like) {
    const row = document.createElement('div');
    row.id = 'bstar-image-pose';
    row.className = like.className;
    row.setAttribute('role', 'menuitem');
    row.tabIndex = -1;
    row.innerHTML =
      '<div class="flex flex-1 gap-2 items-center truncate">' +
      '<div class="shrink-0" style="display:flex"><svg viewBox="0 0 14 14" width="14" height="14" aria-hidden="true" ' +
      'fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"><circle cx="7" cy="2.4" r="1.6"/>' +
      '<path d="M7 4.6v4.2M7 8.8 4.4 13M7 8.8l2.6 4.2M2.6 5.2 7 6.2l4.4-1"/></svg></div>' +
      '<div class="truncate">Pose <span data-bstar-name class="ms-0.5 text-xs text-base-500"></span></div></div>';
    const open = e => {
      e.preventDefault();
      e.stopPropagation();
      // close the + menu the way it closes itself, then open the sheet over the page
      (document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      requestAnimationFrame(openSheet);
    };
    row.addEventListener('click', open);
    row.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') open(e); });
    paint(row);
    return row;
  }

  function paint(row) {
    const c = chosen();
    row.querySelector('[data-bstar-name]').textContent = c ? c.name : 'None';
  }

  // The tag above the message box while a pose waits for the next picture.
  function tag() {
    const box = document.getElementById('message-input-container');
    const c = chosen();
    let t = document.getElementById('bstar-pose-tag');
    if (!box || !c) { if (t) t.remove(); return; }
    if (!t || t.parentElement !== box || t.dataset.id !== c.id) {
      if (t) t.remove();
      t = document.createElement('div');
      t.id = 'bstar-pose-tag';
      t.dataset.id = c.id;
      t.innerHTML = '<img alt=""><span class="bp-tag" style="font:500 10.5px/1 var(--font-mono,monospace);' +
        'letter-spacing:.09em;text-transform:uppercase">Pose</span><b></b><button type="button">×</button>';
      t.querySelector('img').src = chips.thumb(c.chip);
      t.querySelector('b').textContent = c.name;
      t.querySelector('button').setAttribute('aria-label', `Take off the pose ${c.name}`);
      t.querySelector('button').onclick = () => choose(null);
      t.querySelector('b').onclick = openSheet;
      t.querySelector('b').style.cursor = 'pointer';
      t.title = 'Drag into the message to place the pose there';
      chips.dragSource(t, c.chip, `Pose · ${c.name}`);
      box.prepend(t);
    }
  }

  function place() {
    const pick = [...document.querySelectorAll('button[role="menuitem"][aria-label]')]
      .find(b => /image/i.test(b.getAttribute('aria-label')));
    const imageRow = pick && pick.closest('[role="presentation"]');
    const item = imageRow && imageRow.parentElement;
    const ours = document.getElementById('bstar-image-pose');
    if (!item) { if (ours) ours.remove(); }
    else {
      const size = document.getElementById('bstar-image-size');
      const after = size && size.previousElementSibling === item ? size : item;
      if (!ours || ours.previousElementSibling !== after) {
        if (ours) ours.remove();
        after.after(build(imageRow));
      }
    }
    tag();
  }

  function refresh() {
    const row = document.getElementById('bstar-image-pose');
    if (row) paint(row);
    tag();
  }

  if (chips) chips.onChange(refresh);
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; place(); });
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
