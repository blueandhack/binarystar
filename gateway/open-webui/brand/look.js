/* Binary Star on the chat page: palettes, colour-blind aids, the models' icons and the home-screen
   icon, chosen under Settings > Preferences, below Open WebUI's Theme and Colors.

   - Palette: seven pairs of paper and ink, each with a light and a dark side (Open WebUI's Theme still
     picks the side), and the colour that marks faults (custom.css's --bstar-red: VPN off, a muted
     microphone, End call, errors). Every pair is checked by gateway/open-webui/check_palettes.py: the
     ink, the muted grey and the fault colour must read on the paper, and the fault colour must stay
     apart from the ink, for typical eyes and under simulated protanopia, deuteranopia, tritanopia
     and achromatopsia. Colours someone picks under Colors stay in front of any palette.
   - Colour-blind aids: what is marked by colour alone also gets a shape (custom.css,
     html[data-bstar-aids]): a wavy underline on fault text, hatching on fault fills, a dashed ring
     on a muted microphone.
   - Model icons: the box mark beside each model (model-icons/) with no background, in the boxes'
     colours or the palette's ink, or on a tile, redrawn in the palette in use (below).
   - Home-screen icon: the eclipse in six colourings (home-icons/). iPhone and iPad take the icon from
     <link rel=apple-touch-icon> when Safari adds the page to the Home Screen, and keep it, so a new
     icon needs the page added again; the browser tab's icon follows at once. Android and computers
     install from manifest.webmanifest, which keeps the standard icon.

   The choices live in this browser (localStorage "bstar-look"), as Open WebUI's own Theme does. This
   file loads in <head> without defer (the image build in gateway/compose.yaml), so the palette is
   in place before the first paint. */
(() => {
  const PALETTES = {   // name: muted-grey share of ink, light and dark: [paper, ink, fault]
    print: { label: 'Print', mute: 0.58, light: ['#F2F1EC', '#111110', '#BC2408'], dark: ['#151513', '#F2F1EC', '#FA653D'] },
    graphite: { label: 'Graphite', mute: 0.58, light: ['#E9EAEC', '#16181B', '#B32700'], dark: ['#1B1D20', '#E4E6E9', '#FB6F49'] },
    blueprint: { label: 'Blueprint', mute: 0.61, light: ['#E7EEF5', '#0B2340', '#B42902'], dark: ['#0B1A2C', '#D4E3F1', '#F96D47'] },
    amber: { label: 'Amber', mute: 0.66, light: ['#F6EEDF', '#2A1C0B', '#A600D9'], dark: ['#120E08', '#F2B45C', '#6B6CFD'] },
    ledger: { label: 'Ledger', mute: 0.59, light: ['#E8EEE5', '#12201A', '#AD3713'], dark: ['#0F1812', '#D6E5D4', '#FB673F'] },
    night: { label: 'Night', mute: 0.69, light: ['#DCDBD6', '#141413', '#A5220B'], dark: ['#000000', '#C8C6BF', '#D56446'] },
    contrast: { label: 'High contrast', mute: 0.75, light: ['#FFFFFF', '#000000', '#D0020F'], dark: ['#000000', '#FFFFFF', '#FB5524'] },
  };
  const ICONS = { night: 'Night', paper: 'Paper', carbon: 'Carbon', print: 'Print', amber: 'Amber', blueprint: 'Blueprint' };
  const KEY = 'bstar-look';
  const root = document.documentElement;
  const read = () => { try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { return {}; } };
  let look = read();

  /* ---- before the first paint ---- */
  // Print is custom.css's own; the others are drawn here, one rule per side. The selectors outrank
  // custom.css's html:not(.dark) and :root; Open WebUI's Colors write inline styles, which outrank both.
  const css = document.createElement('style');
  css.id = 'bstar-palettes';
  css.textContent = Object.entries(PALETTES).filter(([n]) => n !== 'print').map(([n, p]) =>
    `html[data-bstar-theme=${n}]:not(.dark){--app-bg:${p.light[0]};--app-fg:${p.light[1]};--bstar-red:${p.light[2]}}` +
    `html[data-bstar-theme=${n}].dark{--app-bg:${p.dark[0]};--app-fg:${p.dark[1]};--bstar-red:${p.dark[2]}}` +
    `html[data-bstar-theme=${n}]{--bstar-mute:color-mix(in oklab,var(--app-fg) ${Math.round(p.mute * 100)}%,var(--app-bg))}`).join('\n') +
    // High contrast: rules as strong as the text needs, and no paper grain
    '\nhtml[data-bstar-theme=contrast]{--bstar-hair:color-mix(in oklab,var(--app-fg) 45%,transparent)}' +
    '\nhtml[data-bstar-theme=contrast] body::after{display:none}';
  (document.head || root).append(css);

  const iconLinks = () => [...document.querySelectorAll('link[rel~=icon],link[rel=apple-touch-icon]')];
  for (const l of iconLinks()) { l.dataset.bstarHref = l.getAttribute('href'); if (l.type) l.dataset.bstarType = l.type; }
  function apply() {
    if (look.theme && look.theme !== 'print' && PALETTES[look.theme]) root.dataset.bstarTheme = look.theme;
    else delete root.dataset.bstarTheme;
    root.toggleAttribute('data-bstar-aids', !!look.aids);
    const icon = ICONS[look.icon] && look.icon !== 'night' ? look.icon : '';
    for (const l of iconLinks()) {
      if (!l.dataset.bstarHref) { l.dataset.bstarHref = l.getAttribute('href'); if (l.type) l.dataset.bstarType = l.type; }
      const apple = l.rel === 'apple-touch-icon';
      const href = !icon ? l.dataset.bstarHref : `/static/home-icons/${icon}.${apple ? 'png' : 'svg'}`;
      if (l.getAttribute('href') !== href) l.setAttribute('href', href);
      if (!apple) {
        const type = !icon ? l.dataset.bstarType : 'image/svg+xml';
        if (type) l.type = type; else l.removeAttribute('type');
      }
    }
  }
  apply();
  function save(change) {
    look = { ...read(), ...change };
    const p = PALETTES[look.theme] || PALETTES.print;   // for offline.html, which has no palette table
    look.colors = { light: p.light, dark: p.dark };
    try { localStorage.setItem(KEY, JSON.stringify(look)); } catch (e) {}
    apply();
  }
  // another tab changed it
  addEventListener('storage', e => { if (e.key === KEY) { look = read(); apply(); draw(); palette = null; paintAll(); } });

  /* ---- the models' icons ---- */
  // Open WebUI shows a model's picture from /api/v1/models/model/profile/image?id=..., and
  // webui-models.py gives each model its box's mark from model-icons/: no background, in a blue and an
  // amber that read on light and dark paper alike. The image build serves the same files at
  // /static/model-icons/, so a picture whose bytes match one of them tells which box the model runs
  // on (Open WebUI keeps the picture itself, as a data URL), and each is redrawn here as Model icons
  // asks, in the palette in use: Colour (castor's blue, pollux's amber, each moved toward
  // the ink until it reads on the paper at 3:1), Ink (no colour), Tile (the colours on the dark
  // square the icons once had) or Ink tile (the paper's colour on a square of ink). At 32 px and
  // below the marks are drawn heavier, as assets/logo's *-small-*. Pictures of other models stay.
  const MODES = { colour: 'Colour', ink: 'Ink', tile: 'Tile', 'ink-tile': 'Ink tile' };
  const MARKS = {   // box: [viewBox x, y, size], path; then the same for 32 px and below
    castor: [[72, 11, 100], 'M73 60a49 49 0 1 0 98 0a49 49 0 1 0 -98 0ZM83 60a39 39 0 1 0 78 0a39 39 0 1 0 -78 0ZM110.91 27.86A46 46 0 0 1 110.91 92.14A34 34 0 0 1 110.91 27.86Z',
      [70, 9, 104], 'M71 60a51 51 0 1 0 102 0a51 51 0 1 0 -102 0ZM85 60a37 37 0 1 0 74 0a37 37 0 1 0 -74 0ZM113.12 30.3A46 46 0 0 1 113.12 89.7A31 31 0 0 1 113.12 30.3Z'],
    pollux: [[30, 12, 96], 'M94.49 17.06A46 46 0 1 0 94.49 102.94A51 51 0 0 1 94.49 17.06ZM108.49 25.56A46 46 0 0 1 108.49 94.44A37 37 0 0 1 108.49 25.56Z',
      [30, 12, 96], 'M92.12 16.22A46 46 0 1 0 92.12 103.78A53 53 0 0 1 92.12 16.22ZM110.12 27.08A46 46 0 0 1 110.12 92.92A35 35 0 0 1 110.12 27.08Z'],
  };
  const BOX = { light: { castor: '#2B7BD0', pollux: '#E08A1E' }, dark: { castor: '#8CCBFF', pollux: '#F5A742' } };
  const TILE = '#0B0D12';
  let paint2d = null;
  const rgb = v => {   // any CSS colour as [r, g, b], or null
    paint2d ||= document.createElement('canvas').getContext('2d');
    paint2d.fillStyle = '#010203';
    paint2d.fillStyle = v;
    const s = paint2d.fillStyle;
    if (s === '#010203' && v.toLowerCase() !== '#010203') return null;
    if (s[0] === '#') return [1, 3, 5].map(i => parseInt(s.slice(i, i + 2), 16));
    const n = s.match(/[\d.]+/g);
    return n ? n.slice(0, 3).map(Number) : null;
  };
  const lum = c => c.map(v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; })
    .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const contrast = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const hex = c => '#' + c.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
  let palette = null;   // the colours in use, worked out again when the palette or the side changes
  function colours() {
    const cs = getComputedStyle(root), dark = root.classList.contains('dark');
    const paper = rgb(cs.getPropertyValue('--app-bg').trim() || (dark ? '#151513' : '#F2F1EC')) || (dark ? [21, 21, 19] : [242, 241, 236]);
    const ink = rgb(cs.getPropertyValue('--app-fg').trim() || (dark ? '#F2F1EC' : '#111110')) || (dark ? [242, 241, 236] : [17, 17, 16]);
    const out = { paper: hex(paper), ink: hex(ink) };
    for (const [box, c] of Object.entries(BOX[dark ? 'dark' : 'light'])) {
      const base = rgb(c);
      let v = base;
      for (let t = 0.05; contrast(v, paper) < 3 && t <= 1; t += 0.05) v = base.map((x, i) => x + (ink[i] - x) * t);
      out[box] = hex(v);
    }
    return out;
  }
  function markUrl(box, small, mode, c) {
    const [cast, poll, bg] = mode === 'ink' ? [c.ink, c.ink] : mode === 'ink-tile' ? [c.paper, c.paper, c.ink]
      : mode === 'tile' ? [BOX.dark.castor, BOX.dark.pollux, TILE] : [c.castor, c.pollux];
    let [x, y, w] = box === 'cluster' ? [26, -15, 150] : MARKS[box][small ? 2 : 0];
    const body = box === 'cluster'
      ? '<mask id="m" maskUnits="userSpaceOnUse" x="26" y="4" width="150" height="112"><rect x="26" y="4" width="150" height="112" fill="#fff"/>' +
        `<circle cx="122" cy="60" r="44" fill="none" stroke="#000" stroke-width="${small ? 22 : 16}"/></mask>` +
        `<circle cx="78" cy="60" r="46" fill="${poll}" mask="url(#m)"/><circle cx="122" cy="60" r="44" fill="none" stroke="${cast}" stroke-width="${small ? 12 : 8}"/>`
      : `<path fill="${box === 'castor' ? cast : poll}" fill-rule="evenodd" d="${MARKS[box][small ? 3 : 1]}"/>`;
    const pad = bg ? (w / 0.5625 - w) / 2 : w * 0.04;   // on a tile the mark takes 56 %, as the old icons
    x -= pad; y -= pad; w += 2 * pad;
    return 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${x} ${y} ${w} ${w}">` +
      (bg ? `<rect x="${x}" y="${y}" width="${w}" height="${w}" fill="${bg}"/>` : '') + body + '</svg>');
  }
  const PIC = '/models/model/profile/image';
  const boxes = new Map();   // a picture's address: its box, or '' for a model with a picture of its own
  let marks = null;          // the three marks' bytes, from static/model-icons
  const bytes = (url, cache = 'default') => fetch(url, { credentials: 'same-origin', cache })
    .then(r => r.ok ? r.arrayBuffer() : Promise.reject(new Error(r.status)));
  const same = (a, b) => {
    if (a.byteLength !== b.byteLength) return false;
    const x = new Uint8Array(a), y = new Uint8Array(b);
    for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return false;
    return true;
  };
  function boxOf(src) {
    if (!boxes.has(src)) {
      let kept = null;
      try { kept = sessionStorage.getItem('bstar-mark:' + src); } catch (e) {}
      boxes.set(src, kept !== null ? Promise.resolve(kept) : (async () => {
        marks ||= Promise.all(['castor', 'pollux', 'cluster'].map(async b => [b, await bytes(`/static/model-icons/${b}.png`, 'no-cache')]));
        const [known, pic] = await Promise.all([marks, bytes(src)]);
        const box = (known.find(([, m]) => same(m, pic)) || [''])[0];
        try { sessionStorage.setItem('bstar-mark:' + src, box); } catch (e) {}
        return box;
      })().catch(() => { boxes.delete(src); marks = null; return ''; }));
    }
    return boxes.get(src);
  }
  async function paint(img) {
    const src = img.getAttribute('src') || '';
    if (src.includes(PIC)) img.dataset.bstarPic = src;   // Open WebUI's own address, new or changed
    const pic = img.dataset.bstarPic;
    if (!pic) return;
    const box = await boxOf(pic);
    if (!box || img.dataset.bstarPic !== pic) return;
    const w = img.getBoundingClientRect().width;
    const url = markUrl(box, w > 0 && w <= 32, MODES[look.marks] ? look.marks : 'colour', palette ||= colours());
    if (img.getAttribute('src') !== url) img.setAttribute('src', url);
  }
  function paintAll() { document.querySelectorAll(`img[src*="${PIC}"],img[data-bstar-pic]`).forEach(paint); }

  /* ---- Settings > Preferences ---- */
  const style = document.createElement('style');
  style.textContent = `
#bstar-look{display:grid;gap:6px;margin-top:10px}
#bstar-look .bl-row{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:28px}
#bstar-look .bl-label{font-size:12px}
#bstar-look p{margin:-2px 0 0;font-size:11px;color:var(--bstar-mute)}
#bstar-look .bl-grid{display:grid;gap:6px;margin:4px 0 8px}
#bstar-look .bl-pal{grid-template-columns:repeat(auto-fill,minmax(96px,1fr))}
#bstar-look .bl-ico{grid-template-columns:repeat(auto-fill,minmax(76px,1fr))}
#bstar-look [role=radio]{display:grid;gap:5px;padding:5px;border:1px solid var(--bstar-hair);background:transparent;color:inherit;
 cursor:pointer;text-align:start;-webkit-tap-highlight-color:transparent}
#bstar-look [role=radio]:hover{border-color:var(--app-fg)}
#bstar-look [role=radio][aria-checked=true]{border-color:var(--app-fg);box-shadow:inset 0 0 0 1px var(--app-fg)}
#bstar-look [role=radio]:active{opacity:.6}
#bstar-look .bl-name{display:flex;justify-content:space-between;gap:4px;overflow-wrap:normal;word-break:keep-all;font:500 10px/1.2 var(--font-mono,monospace);letter-spacing:.08em;text-transform:uppercase}
#bstar-look [aria-checked=true] .bl-name::after{content:"\\2713"}
#bstar-look .bl-sw{display:grid;grid-template-columns:1fr 1fr;height:44px;border:1px solid var(--bstar-hair)}
#bstar-look .bl-sw>span{position:relative;display:flex;align-items:flex-end;padding:4px 5px;font:700 15px/1 var(--app-font-family,sans-serif)}
#bstar-look .bl-sw i{position:absolute;top:5px;right:5px;width:8px;height:8px}
#bstar-look .bl-ico img{display:block;width:100%;aspect-ratio:1;border:1px solid var(--bstar-hair)}
#bstar-look .bl-mk{grid-template-columns:repeat(auto-fill,minmax(96px,1fr))}
#bstar-look .bl-mks{display:flex;align-items:center;justify-content:center;gap:10px;height:44px;border:1px solid var(--bstar-hair)}
#bstar-look .bl-mks img{display:block;width:28px;height:28px}
#bstar-look .bl-note{font-size:11px;color:var(--bstar-mute)}
#bstar-look .bl-sample{color:var(--bstar-red);font:600 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-look .bl-switch{position:relative;flex:none;width:28px;height:16px;padding:0;border:1px solid var(--app-fg);background:transparent;cursor:pointer}
#bstar-look .bl-switch>span{position:absolute;top:2px;left:2px;width:10px;height:10px;background:var(--app-fg)}
#bstar-look .bl-switch[aria-checked=true]{background:var(--app-fg)}
#bstar-look .bl-switch[aria-checked=true]>span{left:14px;background:var(--app-bg)}
@media (pointer:coarse){#bstar-look [role=radio]{min-height:44px}}`;
  document.head.append(style);

  const IOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const STANDALONE = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  let switchLook = null;   // Open WebUI's own switch classes, on and off, read from the page

  function radios(cls, label, items, current, onPick) {
    const g = document.createElement('div');
    g.className = 'bl-grid ' + cls;
    g.setAttribute('role', 'radiogroup');
    g.setAttribute('aria-label', label);
    for (const [value, html] of items) {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'radio');
      b.dataset.value = value;
      b.innerHTML = html;
      b.addEventListener('click', () => onPick(value));
      g.append(b);
    }
    g.addEventListener('keydown', e => {   // arrows move the choice, as in any radio group
      const all = [...g.children], i = all.indexOf(document.activeElement);
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (i < 0 || !step) return;
      e.preventDefault();
      const next = all[(i + step + all.length) % all.length];
      next.focus();
      next.click();
    });
    return g;
  }
  function mark(g, value) {
    for (const b of g.children) {
      const on = b.dataset.value === value;
      b.setAttribute('aria-checked', String(on));
      b.tabIndex = on ? 0 : -1;
    }
  }

  function build() {
    const box = document.createElement('div');
    box.id = 'bstar-look';
    // Palette
    box.insertAdjacentHTML('beforeend', '<div class="bl-row"><span class="bl-label" id="bl-pal-l">Palette</span></div>' +
      '<p>Paper and ink for both sides of Theme, and the colour that marks faults. Each one is checked to read for colour-blind eyes too.</p>');
    const pal = radios('bl-pal', 'Palette', Object.entries(PALETTES).map(([n, p]) => [n,
      `<span class="bl-sw" aria-hidden="true">${[p.light, p.dark].map(([bg, fg, sig]) =>
        `<span style="background:${bg};color:${fg}">Aa<i style="background:${sig}"></i></span>`).join('')}</span>` +
      `<span class="bl-name">${esc(p.label)}</span>`]), look.theme || 'print', pickPalette);
    pal.id = 'bl-pal';
    box.append(pal);
    // Colour-blind aids
    const row = document.createElement('div');
    row.className = 'bl-row';
    row.innerHTML = '<span class="bl-label" id="bl-aids-l">Colour-blind aids</span>';
    const sw = document.createElement('button');
    sw.type = 'button';
    sw.id = 'bl-aids';
    sw.setAttribute('role', 'switch');
    sw.setAttribute('aria-labelledby', 'bl-aids-l');
    sw.innerHTML = '<span></span>';
    sw.addEventListener('click', () => { save({ aids: !look.aids }); draw(); });
    row.append(sw);
    box.append(row);
    box.insertAdjacentHTML('beforeend', '<p>What colour alone marks also gets a shape: a wavy underline on faults (<span class="bl-sample">VPN off</span>), hatching on red buttons, a dashed ring on a muted microphone.</p>');
    // Model icons
    box.insertAdjacentHTML('beforeend', '<div class="bl-row" style="margin-top:6px"><span class="bl-label">Model icons</span></div>' +
      '<p>Beside each model, the mark of the box it runs on: castor\'s ring, pollux\'s split disc, both for the two together. In the boxes\' colours or the palette\'s ink, with no background, or on a square.</p>');
    const mk = radios('bl-mk', 'Model icons', Object.entries(MODES).map(([n, label]) => [n,
      '<span class="bl-mks" aria-hidden="true">' + ['castor', 'pollux'].map(b => `<img data-box="${b}" alt="" width="28" height="28">`).join('') + '</span>' +
      `<span class="bl-name">${esc(label)}</span>`]), look.marks || 'colour', n => { save({ marks: n }); draw(); paintAll(); });
    mk.id = 'bl-mk';
    box.append(mk);
    // Home-screen icon
    box.insertAdjacentHTML('beforeend', '<div class="bl-row" style="margin-top:6px"><span class="bl-label">Home-screen icon</span></div><p class="bl-icon-note"></p>');
    const ico = radios('bl-ico', 'Home-screen icon', Object.entries(ICONS).map(([n, label]) => [n,
      `<img src="/static/home-icons/${n}.png" alt="" width="64" height="64" loading="lazy"><span class="bl-name">${esc(label)}</span>`]),
      look.icon || 'night', n => { save({ icon: n }); draw(); });
    ico.id = 'bl-ico';
    box.append(ico);
    return box;
  }

  function pickPalette(n) {
    // Colours of one's own (Colors, above) sit in front of a palette: choosing a palette clears them.
    if (localStorage.getItem('themeColors')) {
      const reset = [...document.querySelectorAll('#tab-general button[type=button]')].find(b => b.textContent.trim() === 'Reset'
        && b.closest('[role=group]')?.querySelector('input[type=color]'));
      reset?.click();
      localStorage.removeItem('themeColors');
      root.style.removeProperty('--app-bg');
      root.style.removeProperty('--app-fg');
    }
    save({ theme: n });
    draw();
  }

  function draw() {
    const box = document.getElementById('bstar-look');
    if (!box) return;
    mark(box.querySelector('#bl-pal'), PALETTES[look.theme] ? look.theme : 'print');
    mark(box.querySelector('#bl-ico'), ICONS[look.icon] ? look.icon : 'night');
    mark(box.querySelector('#bl-mk'), MODES[look.marks] ? look.marks : 'colour');
    const c = palette ||= colours();
    for (const img of box.querySelectorAll('#bl-mk img[data-box]')) {
      const url = markUrl(img.dataset.box, true, img.closest('[role=radio]').dataset.value, c);
      if (img.getAttribute('src') !== url) img.setAttribute('src', url);
    }
    const sw = box.querySelector('#bl-aids'), on = !!look.aids;
    sw.setAttribute('aria-checked', String(on));
    sw.dataset.state = on ? 'checked' : 'unchecked';
    // Open WebUI's own switch where the page has one to copy, else one in the same spirit
    sw.className = switchLook ? switchLook[on ? 'on' : 'off'][0] : 'bl-switch';
    sw.firstElementChild.className = switchLook ? switchLook[on ? 'on' : 'off'][1] : '';
    sw.firstElementChild.dataset.state = sw.dataset.state;
    const own = (() => { try { return JSON.parse(localStorage.themeColors || '{}'); } catch (e) { return {}; } })();
    const note = box.querySelector('.bl-icon-note');
    note.textContent = !IOS
      ? 'iPhone and iPad take this icon when Safari adds the chat page to the Home Screen. The browser tab shows it now; Android and computers install with the standard icon.'
      : STANDALONE
        ? 'An app on the Home Screen keeps the icon it was added with, and this choice is kept only inside it. To change the icon: open the chat page in Safari, choose it there under Settings > Preferences, then Share > Add to Home Screen, and remove the old one.'
        : 'Safari takes this icon when you tap Share > Add to Home Screen. To change an icon already on the Home Screen, add the page again after choosing, and remove the old one.';
    box.querySelector('#bl-pal').title = own.light || own.dark ? 'Your own colours under Colors are in use; choosing a palette clears them' : '';
  }

  // Open WebUI's Colors swatches show its defaults (white and black) when no colours of one's own are
  // set: show the paper and ink actually in use.
  function swatches() {
    let own = {};
    try { own = JSON.parse(localStorage.themeColors || '{}'); } catch (e) {}
    if (own[root.classList.contains('dark') ? 'dark' : 'light']) return;
    const cs = getComputedStyle(root);
    const inputs = document.querySelectorAll('#tab-general input[type=color]');
    const want = [cs.getPropertyValue('--app-bg').trim(), cs.getPropertyValue('--app-fg').trim()].map(v => v.toLowerCase());
    inputs.forEach((el, i) => { if (/^#[0-9a-f]{6}$/.test(want[i] || '') && el.value !== want[i]) el.value = want[i]; });
  }

  function check() {
    const color = document.querySelector('#tab-general input[type=color]');
    if (!color) return;
    if (!switchLook) {
      const on = document.querySelector('#tab-general button[role=switch][data-state=checked]');
      const off = document.querySelector('#tab-general button[role=switch][data-state=unchecked]');
      if (on && off) switchLook = { on: [on.className, on.querySelector('span')?.className || ''], off: [off.className, off.querySelector('span')?.className || ''] };
    }
    if (!document.getElementById('bstar-look')) {
      const row = color.closest('.group\\/setting-row');
      const after = row && row.nextElementSibling && row.nextElementSibling.tagName === 'P' ? row.nextElementSibling : row;
      if (!after) return;
      after.after(build());
      draw();
    } else if (switchLook && document.getElementById('bl-aids').classList.contains('bl-switch')) draw();
    swatches();
  }
  const start = () => {
    let queued = false;
    new MutationObserver(() => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; check(); paintAll(); });
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['src'] });
    new MutationObserver(swatches).observe(root, { attributes: true, attributeFilter: ['class'] });
    // a new palette, side (Theme) or colours of one's own: the models' icons in its colours
    new MutationObserver(() => { palette = null; paintAll(); draw(); }).observe(root, { attributes: true, attributeFilter: ['class', 'style', 'data-bstar-theme'] });
    check();
    paintAll();
  };
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
