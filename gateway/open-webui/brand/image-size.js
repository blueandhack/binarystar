/* Binary Star on the chat page: the picture and video size. The message box's + menu gets a Size row
   under Image, and one under Video, with one button per shape:

     Image  Square 1:1  1024x1024   (what every image model makes when nothing is chosen)
            Landscape 3:2  1216x832   Portrait 2:3  832x1216
            Wide 16:9      1344x768   Tall 9:16     768x1344
     Video  Square 1:1  480x480    Landscape 3:2  576x384    Portrait 2:3  384x576
            Wide 16:9   640x352    (what both video models make when nothing is chosen)
            Tall 9:16   352x640

   Each choice is kept in this browser (localStorage) and goes with each message sent while its
   feature is on: the page's request carries features.image_generation and features.video_generation,
   and this adds size to them, beside the model pick. The server takes only these sizes
   (gateway/open-webui/patch.py): for new pictures (an edit keeps the shape of the picture it starts
   from), and for every video, also one from a starting picture. The video sizes are all about the
   same area, which LTX-2.5 decodes without hanging pollux's GPU (gateway/videos.py). custom.css
   groups the menu around these rows: each is set in under its feature and shown only while that
   feature is on. Loaded after loader.js (the image build in gateway/compose.yaml). */
(() => {
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const SHAPE = { Square: ['方形', '方形'], Landscape: ['横向', '橫向'], Portrait: ['纵向', '直向'],
    Wide: ['宽幅', '寬幅'], Tall: ['长幅', '長幅'] };
  const shape = n => T(n, ...(SHAPE[n] || [n, n]));
  const MENUS = [
    {
      feature: 'image_generation', id: 'bstar-image-size', key: 'bstar-image-size', what: 'Picture',
      pick: '[aria-label="Choose image model"]',   // the Image row's model button (a selector: locale_labels.py)
      sizes: [
        ['1024x1024', 'Square', '1:1', 1, 1],
        ['1216x832', 'Landscape', '3:2', 3, 2],
        ['832x1216', 'Portrait', '2:3', 2, 3],
        ['1344x768', 'Wide', '16:9', 16, 9],
        ['768x1344', 'Tall', '9:16', 9, 16],
      ],
      standard: '1024x1024',
    },
    {
      feature: 'video_generation', id: 'bstar-video-size', key: 'bstar-video-size', what: 'Video',
      pick: '[aria-label="Choose video model"]',
      sizes: [
        ['480x480', 'Square', '1:1', 1, 1],
        ['576x384', 'Landscape', '3:2', 3, 2],
        ['384x576', 'Portrait', '2:3', 2, 3],
        ['640x352', 'Wide', '16:9', 16, 9],
        ['352x640', 'Tall', '9:16', 9, 16],
      ],
      standard: '640x352',
    },
  ];
  const TOUCH = matchMedia('(pointer: coarse)').matches;    // finger-sized buttons, as custom.css does
  const chosen = m => {
    const v = localStorage.getItem(m.key) || m.standard;
    return m.sizes.find(s => s[0] === v) || m.sizes.find(s => s[0] === m.standard);
  };

  // The request: add each size to its feature (the standard size is what the models make anyway).
  // (brand/fetch-hooks.js keeps this on every request, whatever Open WebUI does to window.fetch.)
  window.bstarFetch.use((url, init) => {
    if (!init || typeof init.body !== 'string' || !/\/api\/(v1\/)?chat\/completions(\?|$)/.test(url)) return;
    const body = JSON.parse(init.body);
    let changed = false;
    for (const m of MENUS) {
      const size = chosen(m)[0];
      const on = body && body.features && body.features[m.feature];
      if (on && size !== m.standard) {
        body.features[m.feature] = { ...(typeof on === 'object' ? on : {}), size };
        changed = true;
      }
    }
    return changed ? { ...init, body: JSON.stringify(body) } : undefined;
  });

  // A shape drawn to its ratio, in a 14x14 box.
  function glyph(w, h) {
    const k = 12 / Math.max(w, h), gw = w * k, gh = h * k;
    return `<svg viewBox="0 0 14 14" width="14" height="14" aria-hidden="true"><rect x="${(14 - gw) / 2 + .5}" ` +
      `y="${(14 - gh) / 2 + .5}" width="${gw - 1}" height="${gh - 1}" fill="none" stroke="currentColor" ` +
      `stroke-width="1.2"/></svg>`;
  }

  function paint(m, row) {
    const c = chosen(m);
    row.querySelector('[data-bstar-name]').textContent = `${shape(c[1])} ${c[2]}`;
    for (const b of row.querySelectorAll('button[data-size]')) {
      const on = b.dataset.size === c[0];
      b.setAttribute('aria-checked', on);
      b.style.background = on ? 'currentColor' : 'transparent';
      b.firstChild.style.color = on ? 'var(--app-bg,#F2F1EC)' : '';
    }
  }

  function build(m, like) {
    const row = document.createElement('div');
    row.id = m.id;
    row.className = like.className.replace(/\bcursor-pointer\b/, '');
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', m.what === 'Video' ? T('Video size', '视频尺寸', '影片尺寸') : T('Picture size', '图片尺寸', '圖片尺寸'));
    row.innerHTML =
      '<div class="flex flex-1 gap-2 items-center truncate">' +
      `<div class="shrink-0" style="display:flex">${glyph(3, 2)}</div>` +
      `<div class="truncate">${T('Size', '尺寸', '尺寸')} <span data-bstar-name` + ' class="ms-0.5 text-xs text-base-500"></span></div></div>' +
      '<div class="flex shrink-0 items-center" style="gap:2px"></div>';
    const buttons = row.lastChild;
    for (const [size, name, ratio, w, h] of m.sizes) {
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.size = size;
      b.setAttribute('role', 'menuitemradio');
      b.title = `${shape(name)} ${ratio}, ${size.replace('x', '×')}`;
      b.setAttribute('aria-label', b.title);
      b.style.cssText = `display:flex;align-items:center;justify-content:center;width:${TOUCH ? 40 : 22}px;` +
        `height:${TOUCH ? 40 : 20}px;` +
        'border:0;border-radius:4px;color:inherit;cursor:pointer;padding:0';
      b.innerHTML = glyph(w, h);
      b.addEventListener('click', e => {
        e.preventDefault();
        e.stopPropagation();       // keep the menu open
        localStorage.setItem(m.key, size);
        paint(m, row);
      });
      buttons.append(b);
    }
    // a press anywhere else on the row does nothing (and doesn't close the menu)
    row.addEventListener('pointerdown', e => e.stopPropagation());
    paint(m, row);
    return row;
  }

  // The + menu's Image (or Video) row: the one whose model button is labelled for it.
  function place(m) {
    const pick = document.querySelector('button[role="menuitem"]' + m.pick);
    const row = pick && pick.closest('[role="presentation"]');
    const item = row && row.parentElement;          // the feature's own wrapper, a sibling of the other rows
    const ours = document.getElementById(m.id);
    if (!item) { if (ours) ours.remove(); return; }
    if (ours && ours.previousElementSibling === item) return;
    if (ours) ours.remove();
    item.after(build(m, row));
  }

  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; MENUS.forEach(place); });
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
