/* Binary Star on the chat page: the picture size. The message box's + menu gets a Size row under
   Image, with one button per shape:

     Square 1:1    1024x1024   (what every image model makes when nothing is chosen)
     Landscape 3:2 1216x832    Portrait 2:3  832x1216
     Wide 16:9     1344x768    Tall 9:16     768x1344

   The choice is kept in this browser (localStorage) and goes with each message sent while Image is
   on: the page's request carries features.image_generation, and this adds size to it, beside the
   model pick. The server takes only these five sizes (gateway/open-webui/patch.py), for new
   pictures; an edit keeps the shape of the picture it starts from. Loaded after loader.js (the image
   build in gateway/compose.yaml). */
(() => {
  const KEY = 'bstar-image-size';
  const SIZES = [
    ['1024x1024', 'Square', '1:1', 1, 1],
    ['1216x832', 'Landscape', '3:2', 3, 2],
    ['832x1216', 'Portrait', '2:3', 2, 3],
    ['1344x768', 'Wide', '16:9', 16, 9],
    ['768x1344', 'Tall', '9:16', 9, 16],
  ];
  const TOUCH = matchMedia('(pointer: coarse)').matches;    // finger-sized buttons, as custom.css does
  const chosen = () => {
    const v = localStorage.getItem(KEY);
    return SIZES.find(s => s[0] === v) || SIZES[0];
  };

  // The request: add the size to the Image feature (square is what the models make anyway).
  const send = window.fetch;
  window.fetch = function (input, init) {
    try {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : '';
      if (init && typeof init.body === 'string' && /\/api\/(v1\/)?chat\/completions(\?|$)/.test(url)) {
        const size = chosen()[0];
        const body = JSON.parse(init.body);
        const image = body && body.features && body.features.image_generation;
        if (image && size !== SIZES[0][0]) {
          body.features.image_generation = { ...(typeof image === 'object' ? image : {}), size };
          init = { ...init, body: JSON.stringify(body) };
        }
      }
    } catch (e) {
      // not JSON, or not ours: send it as it was
    }
    return send.call(this, input, init);
  };

  // A shape drawn to its ratio, in a 14x14 box.
  function glyph(w, h) {
    const k = 12 / Math.max(w, h), gw = w * k, gh = h * k;
    return `<svg viewBox="0 0 14 14" width="14" height="14" aria-hidden="true"><rect x="${(14 - gw) / 2 + .5}" ` +
      `y="${(14 - gh) / 2 + .5}" width="${gw - 1}" height="${gh - 1}" fill="none" stroke="currentColor" ` +
      `stroke-width="1.2"/></svg>`;
  }

  function paint(row) {
    const c = chosen();
    row.querySelector('[data-bstar-name]').textContent = `${c[1]} ${c[2]}`;
    for (const b of row.querySelectorAll('button[data-size]')) {
      const on = b.dataset.size === c[0];
      b.setAttribute('aria-checked', on);
      b.style.background = on ? 'currentColor' : 'transparent';
      b.firstChild.style.color = on ? 'var(--app-bg,#F2F1EC)' : '';
    }
  }

  function build(like) {
    const row = document.createElement('div');
    row.id = 'bstar-image-size';
    row.className = like.className.replace(/\bcursor-pointer\b/, '');
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', 'Picture size');
    row.innerHTML =
      '<div class="flex flex-1 gap-2 items-center truncate">' +
      `<div class="shrink-0" style="display:flex">${glyph(3, 2)}</div>` +
      '<div class="truncate">Size <span data-bstar-name class="ms-0.5 text-xs text-base-500"></span></div></div>' +
      '<div class="flex shrink-0 items-center" style="gap:2px"></div>';
    const buttons = row.lastChild;
    for (const [size, name, ratio, w, h] of SIZES) {
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.size = size;
      b.setAttribute('role', 'menuitemradio');
      b.title = `${name} ${ratio}, ${size.replace('x', '×')}`;
      b.setAttribute('aria-label', b.title);
      b.style.cssText = `display:flex;align-items:center;justify-content:center;width:${TOUCH ? 40 : 22}px;` +
        `height:${TOUCH ? 40 : 20}px;` +
        'border:0;border-radius:4px;color:inherit;cursor:pointer;padding:0';
      b.innerHTML = glyph(w, h);
      b.addEventListener('click', e => {
        e.preventDefault();
        e.stopPropagation();       // keep the menu open
        localStorage.setItem(KEY, size);
        paint(row);
      });
      buttons.append(b);
    }
    // a press anywhere else on the row does nothing (and doesn't close the menu)
    row.addEventListener('pointerdown', e => e.stopPropagation());
    paint(row);
    return row;
  }

  // The + menu's Image row: the one whose model button is labelled for images.
  function place() {
    const pick = [...document.querySelectorAll('button[role="menuitem"][aria-label]')]
      .find(b => /image/i.test(b.getAttribute('aria-label')));
    const row = pick && pick.closest('[role="presentation"]');
    const item = row && row.parentElement;          // Image's own wrapper, a sibling of the other rows
    const ours = document.getElementById('bstar-image-size');
    if (!item) { if (ours) ours.remove(); return; }
    if (ours && ours.previousElementSibling === item) return;
    if (ours) ours.remove();
    item.after(build(row));
  }

  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; place(); });
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
