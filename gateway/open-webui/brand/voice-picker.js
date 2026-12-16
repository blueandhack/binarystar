/* Binary Star on the chat page: choosing the voice that reads replies aloud and speaks in voice calls.
   Open WebUI's Settings > Audio offers it as a text box with a list of 72 bare Kokoro codes (af_heart,
   bm_george) and no way to hear one. This puts a card above that box (the voice by name, its language,
   Kokoro's own quality grade, Listen, Choose voice) and a sheet in the hub's style:

   - every voice Kokoro has (Open WebUI's /api/v1/audio/voices), by name, grouped by language, the best
     graded first, with a search and a Female / Male filter;
   - Listen on each row: a line in that voice's own language, through Open WebUI's speech route, so
     it sounds exactly as a reply will;
   - Mix: a second voice and how much of each (Kokoro blends them, af_heart(0.7)+bm_george(0.3)), a
     voice of its own;
   - Use this voice writes the code into Open WebUI's box and saves the tab, so read-aloud and voice
     calls use it at once. The box stays, for typing a code.

   Loaded from index.html after the other brand scripts (the image build in gateway/compose.yaml). */
(() => {
  const TOUCH = matchMedia('(pointer: coarse)').matches;
  const B = TOUCH ? 44 : 32;
  const LANGS = {
    a: ['English (US)', 'en'], b: ['English (UK)', 'en'], e: ['Spanish', 'es'], f: ['French', 'fr'],
    h: ['Hindi', 'hi'], i: ['Italian', 'it'], j: ['Japanese', 'ja'], p: ['Portuguese (Brazil)', 'pt'],
    z: ['Mandarin Chinese', 'zh'],
  };
  // Kokoro's own grades (its /v1/audio/voices, from the voice's training data and quality).
  const GRADES = {
    af_heart: 'A', af_bella: 'A-', af_nicole: 'B-', bf_emma: 'B-', ff_siwis: 'B-',
    af_aoede: 'C+', af_kore: 'C+', af_sarah: 'C+', am_fenrir: 'C+', am_michael: 'C+', am_puck: 'C+', jf_alpha: 'C+',
    af_alloy: 'C', af_nova: 'C', bf_isabella: 'C', bm_fable: 'C', bm_george: 'C', hf_alpha: 'C', hf_beta: 'C',
    hm_omega: 'C', hm_psi: 'C', if_sara: 'C', im_nicola: 'C', jf_gongitsune: 'C', jf_tebukuro: 'C',
    af_sky: 'C-', jf_nezumi: 'C-', jm_kumo: 'C-', bm_lewis: 'D+',
    af_jessica: 'D', af_river: 'D', am_echo: 'D', am_eric: 'D', am_liam: 'D', am_onyx: 'D', bf_alice: 'D',
    bf_lily: 'D', bm_daniel: 'D', zf_xiaobei: 'D', zf_xiaoni: 'D', zf_xiaoxiao: 'D', zf_xiaoyi: 'D',
    zm_yunjian: 'D', zm_yunxi: 'D', zm_yunxia: 'D', zm_yunyang: 'D', am_santa: 'D-', am_adam: 'F+',
  };
  const RANK = g => (g ? 'FDCBA'.indexOf(g[0]) * 3 + (g[1] === '+' ? 1 : g[1] === '-' ? -1 : 0) : -9);
  const SAMPLE = {
    en: n => `Hi, I'm ${n}. This is how I'll read your replies aloud.`,          // n: a name, or "a mix of A and B"
    es: () => 'Hola. Así leeré tus respuestas en voz alta.',
    fr: () => 'Bonjour. Voici comment je lirai vos réponses à voix haute.',
    hi: () => 'नमस्ते। आपके जवाब इसी आवाज़ में पढ़े जाएँगे।',
    it: () => 'Ciao. Ecco come leggerò ad alta voce le tue risposte.',
    ja: () => 'こんにちは。この声で返信を読み上げます。',
    pt: () => 'Olá. É assim que vou ler as suas respostas em voz alta.',
    zh: () => '你好，我会用这个声音朗读你的回复。',
  };
  const VOICE = /^\s*([a-z]{2}_[a-z0-9_]+)(?:\(([\d.]+)\))?(?:\s*\+\s*([a-z]{2}_[a-z0-9_]+)(?:\(([\d.]+)\))?)?\s*$/;

  // What a code is: af_heart is Heart, English (US), female; af_v0bella is Bella from Kokoro v0.19.
  function about(id) {
    const m = /^([a-z])([fm])_(.+)$/.exec(id) || [];
    const [lang, code] = LANGS[m[1]] || ['Other', 'en'];
    let rest = m[3] || id, tag = '';
    if (/^v0/.test(rest)) { tag = 'v0.19'; rest = rest.slice(2) || 'default'; }
    if (/_inno$/.test(rest)) { tag = 'extra'; rest = rest.replace(/_inno$/, ''); }
    const name = rest.split('_').map(w => w[0].toUpperCase() + w.slice(1)).join(' ');
    return { id, name, lang, code, gender: m[2] === 'm' ? 'Male' : m[2] === 'f' ? 'Female' : '', grade: GRADES[id] || '', tag };
  }
  const parse = v => {
    const m = VOICE.exec(v || '');
    if (!m) return null;
    if (!m[3]) return { a: m[1], b: '', share: 1 };
    const wa = Number(m[2] || 1), wb = Number(m[4] || 1);
    return { a: m[1], b: m[3], share: wa / (wa + wb) };
  };
  const code = p => (p.b ? `${p.a}(${p.share.toFixed(1)})+${p.b}(${(1 - p.share).toFixed(1)})` : p.a);
  const describe = p => {
    if (!p) return { title: 'Custom', line: '' };
    const a = about(p.a);
    if (!p.b) return { title: a.name, line: [a.lang, a.gender, a.grade && `grade ${a.grade}`, a.tag].filter(Boolean).join(' · ') };
    const b = about(p.b), pa = Math.round(p.share * 100);
    return { title: `${a.name} ${pa} + ${b.name} ${100 - pa}`, line: `Mix · ${a.lang}${b.lang !== a.lang ? ` and ${b.lang}` : ''}` };
  };

  const css = document.createElement('style');
  css.textContent = `
.bvo-card{display:flex;align-items:center;gap:10px;margin:6px 0 8px;padding:10px 10px 10px 12px;border:1px solid var(--app-fg,#111)}
.bvo-card .bvo-what{flex:1;min-width:0}
.bvo-card b{display:block;font:700 15px/1.2 var(--app-font-family,sans-serif);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bvo-tag{font:500 10.5px/1.3 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase;color:var(--bstar-mute,#777)}
.bvo-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;flex:none;min-width:${B}px;height:${B}px;padding:0 10px;
 border:1px solid var(--bstar-hair,#ccc);background:transparent;color:inherit;font:500 10.5px/1 var(--font-mono,monospace);
 letter-spacing:.09em;text-transform:uppercase;cursor:pointer;-webkit-tap-highlight-color:transparent}
.bvo-btn:hover{border-color:var(--app-fg,#111)}
.bvo-btn:active{opacity:.55}
.bvo-btn.bvo-ink{background:var(--app-fg,#111);color:var(--app-bg,#fff);border-color:var(--app-fg,#111)}
.bvo-btn:disabled{opacity:.4;cursor:default}
.bvo-btn svg{width:13px;height:13px;flex:none}
.bvo-btn[data-busy] svg{animation:bvo-blink .8s linear infinite}
@keyframes bvo-blink{50%{opacity:.2}}
#bstar-voices{position:fixed;inset:0;z-index:10000;display:flex;align-items:center;justify-content:center}
#bstar-voices .bvo-scrim{position:absolute;inset:0;background:rgba(10,10,9,.55)}
#bstar-voices section{position:relative;display:grid;grid-template-rows:auto auto minmax(0,1fr) auto;width:min(600px,calc(100vw - 32px));
 height:min(760px,calc(100vh - 48px));background:var(--app-bg,#F2F1EC);color:var(--app-fg,#111);border:1px solid var(--app-fg,#111)}
#bstar-voices header{display:flex;align-items:center;gap:10px;padding:10px 10px 10px 16px;border-bottom:2px solid var(--app-fg,#111)}
#bstar-voices header h2{flex:1;margin:0;font:800 17px/1 var(--app-font-family,sans-serif);letter-spacing:-.02em;text-transform:uppercase}
#bstar-voices .bvo-find{display:flex;gap:6px;padding:8px 10px;border-bottom:1px solid var(--app-fg,#111)}
#bstar-voices .bvo-find input{flex:1;min-width:0;height:${B}px;padding:0 10px;border:1px solid var(--bstar-hair,#ccc);background:transparent;
 color:inherit;font:inherit;font-size:${TOUCH ? 16 : 13}px;outline-offset:-2px}
#bstar-voices .bvo-btn[aria-pressed=true]{background:var(--app-fg,#111);color:var(--app-bg,#fff)}
#bstar-voices .bvo-list{overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}
#bstar-voices h3{position:sticky;top:0;z-index:1;margin:0;padding:8px 16px 6px;background:var(--app-bg,#F2F1EC);
 border-bottom:1px solid var(--app-fg,#111);font:500 10.5px/1 var(--font-mono,monospace);letter-spacing:.09em;text-transform:uppercase}
#bstar-voices .bvo-row{display:flex;align-items:center;gap:10px;padding:4px 10px 4px 16px;border-bottom:1px solid var(--bstar-hair,#ccc);cursor:pointer}
#bstar-voices .bvo-row:hover{background:var(--bstar-paper2,#E9E8E2)}
#bstar-voices .bvo-row[aria-selected=true]{box-shadow:inset 4px 0 0 var(--app-fg,#111);background:var(--bstar-paper2,#E9E8E2)}
#bstar-voices .bvo-row .bvo-what{flex:1;min-width:0;padding:6px 0}
#bstar-voices .bvo-row b{font:600 14px/1.25 var(--app-font-family,sans-serif)}
#bstar-voices .bvo-grade{flex:none;min-width:30px;text-align:center;font:600 12px/1 var(--font-mono,monospace)}
#bstar-voices .bvo-none{padding:24px 16px;color:var(--bstar-mute,#777)}
#bstar-voices footer{display:grid;gap:8px;padding:10px;padding-bottom:max(10px,env(safe-area-inset-bottom));border-top:2px solid var(--app-fg,#111)}
#bstar-voices .bvo-pick{display:flex;align-items:center;gap:8px}
#bstar-voices .bvo-pick .bvo-what{flex:1;min-width:0}
#bstar-voices .bvo-pick b{display:block;font:700 15px/1.2 var(--app-font-family,sans-serif);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#bstar-voices .bvo-mix{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#bstar-voices .bvo-mix select{flex:1 1 160px;min-width:0;height:${B}px;padding:0 8px;border:1px solid var(--bstar-hair,#ccc);background:var(--app-bg,#fff);
 color:inherit;font:inherit;font-size:${TOUCH ? 16 : 13}px}
#bstar-voices .bvo-mix input[type=range]{flex:1 1 140px;accent-color:var(--app-fg,#111);height:${B}px}
#bstar-voices .bvo-mix[hidden]{display:none}
@media (max-width:640px){
 #bstar-voices{align-items:flex-end}
 #bstar-voices section{width:100%;height:calc(100dvh - max(24px,env(safe-area-inset-top)));border-width:1px 0 0}
 .bvo-card .bvo-btn span{display:none}}
@media (prefers-reduced-motion:reduce){.bvo-btn[data-busy] svg{animation:none}}
`;
  document.head.append(css);

  const icon = d => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">${d}</svg>`;
  const PLAY = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5v11L13 8z" fill="currentColor"/></svg>';
  const STOP = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 3.5h9v9h-9z" fill="currentColor"/></svg>';
  const CLOSE = icon('<path d="m3.5 3.5 9 9M12.5 3.5l-9 9"/>');

  /* ---- listening ---- */
  const clips = new Map();               // voice code -> object URL of its sample
  let audio = null, playingBtn = null;
  function stop() {
    if (audio) { audio.pause(); audio = null; }
    if (playingBtn) { playingBtn.innerHTML = PLAY + (playingBtn.dataset.label ? `<span>${playingBtn.dataset.label}</span>` : ''); playingBtn.setAttribute('aria-label', playingBtn.dataset.name || 'Listen'); }
    playingBtn = null;
  }
  async function listen(voice, btn) {
    if (playingBtn === btn) { stop(); return; }
    stop();
    const p = parse(voice);
    const a = about(p ? p.a : voice);
    const text = SAMPLE[a.code](p && p.b ? `a mix of ${a.name} and ${about(p.b).name}` : a.name);
    btn.dataset.busy = '';
    try {
      if (!clips.has(voice)) {
        const r = await fetch('/api/v1/audio/speech', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.token}` },
          body: JSON.stringify({ input: text, voice }),
        });
        if (!r.ok) throw new Error(String(r.status));
        clips.set(voice, URL.createObjectURL(await r.blob()));
      }
      delete btn.dataset.busy;
      audio = new Audio(clips.get(voice));
      playingBtn = btn;
      btn.innerHTML = STOP + (btn.dataset.label ? `<span>Stop</span>` : '');
      btn.setAttribute('aria-label', 'Stop');
      audio.onended = stop;
      await audio.play();
    } catch (e) {
      delete btn.dataset.busy;
      stop();
      btn.title = "Couldn't play this voice";
    }
  }
  const listenBtn = (voice, label, name) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'bvo-btn';
    b.dataset.voice = voice;
    b.dataset.name = name || 'Listen';
    if (label) b.dataset.label = label;
    b.innerHTML = PLAY + (label ? `<span>${label}</span>` : '');
    b.setAttribute('aria-label', b.dataset.name);
    b.addEventListener('click', e => { e.stopPropagation(); listen(b.dataset.voice, b); });
    return b;
  };

  /* ---- the sheet ---- */
  let voicesCache = null;
  async function voices() {
    if (voicesCache) return voicesCache;
    const r = await fetch('/api/v1/audio/voices', { headers: { Authorization: `Bearer ${localStorage.token}` } });
    if (!r.ok) throw new Error(String(r.status));
    voicesCache = ((await r.json()).voices || []).map(v => about(v.id));
    return voicesCache;
  }

  async function sheet(input) {
    if (document.getElementById('bstar-voices')) return;
    let list;
    try { list = await voices(); } catch (e) { return; }
    const start = parse(input.value) || { a: 'af_heart', b: '', share: 1 };
    const pick = { ...start, share: start.b ? start.share : 0.7 };
    let mixing = !!start.b, gender = '';
    const root = document.createElement('div');
    root.id = 'bstar-voices';
    root.innerHTML = '<div class="bvo-scrim"></div><section role="dialog" aria-modal="true" aria-label="Choose a voice">' +
      `<header><h2>Voice</h2><span class="bvo-tag">${list.length} voices</span><button type="button" class="bvo-btn bvo-ink" data-act="close" aria-label="Close">${CLOSE}</button></header>` +
      '<div class="bvo-find"><input type="search" placeholder="Search by name or language" aria-label="Search voices" enterkeyhint="search">' +
      '<button type="button" class="bvo-btn" data-g="Female" aria-pressed="false">Female</button><button type="button" class="bvo-btn" data-g="Male" aria-pressed="false">Male</button></div>' +
      '<div class="bvo-list" role="listbox" aria-label="Voices"></div>' +
      '<footer><div class="bvo-pick"><div class="bvo-what"><span class="bvo-tag" data-line></span><b data-title></b></div></div>' +
      '<div class="bvo-mix" hidden><select aria-label="Mix with"></select>' +
      '<input type="range" min="10" max="90" step="10" aria-label="How much of the first voice"><span class="bvo-tag" data-share></span></div>' +
      '<div class="bvo-pick"><button type="button" class="bvo-btn" data-act="mix" aria-pressed="false">Mix</button><span style="flex:1"></span>' +
      '<button type="button" class="bvo-btn bvo-ink" data-act="use">Use this voice</button></div></footer></section>';
    const q = s => root.querySelector(s);
    const box = q('.bvo-list'), search = q('input[type=search]'), sel = q('select'), range = q('input[type=range]');
    const pickBtn = listenBtn(code(pick), 'Listen', 'Listen to this voice');
    q('.bvo-pick').append(pickBtn);            // the first row: what is chosen, and Listen

    const sorted = [...list].sort((x, y) => RANK(y.grade) - RANK(x.grade) || x.name.localeCompare(y.name));
    sel.innerHTML = sorted.filter(v => !v.tag).map(v => `<option value="${v.id}">${v.name} · ${v.lang} · ${v.gender}</option>`).join('');

    function rows() {
      stop();
      const words = search.value.trim().toLowerCase();
      const match = v => (!gender || v.gender === gender) &&
        (!words || `${v.name} ${v.lang} ${v.gender} ${v.id}`.toLowerCase().includes(words));
      const groups = [['Best', sorted.filter(v => RANK(v.grade) >= RANK('B-'))]];
      for (const [k, [lang]] of Object.entries(LANGS)) groups.push([lang, sorted.filter(v => v.id[0] === k && !v.tag && RANK(v.grade) < RANK('B-'))]);
      groups.push(['Earlier and extra voices', sorted.filter(v => v.tag)]);
      groups.push(['Other', sorted.filter(v => !LANGS[v.id[0]] && !v.tag)]);
      box.replaceChildren();
      let n = 0;
      for (const [title, vs] of groups) {
        const shown = vs.filter(match);
        if (!shown.length) continue;
        const h = document.createElement('h3');
        h.textContent = `${title} · ${shown.length}`;
        box.append(h);
        for (const v of shown) {
          n++;
          const r = document.createElement('div');
          r.className = 'bvo-row';
          r.setAttribute('role', 'option');
          r.setAttribute('aria-selected', String(v.id === pick.a));
          r.tabIndex = 0;
          r.dataset.id = v.id;
          r.innerHTML = '<div class="bvo-what"><b></b><div class="bvo-tag"></div></div><span class="bvo-grade" title="Kokoro\'s quality grade"></span>';
          r.querySelector('b').textContent = v.name;
          r.querySelector('.bvo-tag').textContent = [title === 'Best' && v.lang, v.gender, v.tag].filter(Boolean).join(' · ');
          r.querySelector('.bvo-grade').textContent = v.grade || '–';
          r.prepend(listenBtn(v.id, '', `Listen to ${v.name}`));
          r.addEventListener('click', () => choose(v.id));
          r.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(v.id); } });
          box.append(r);
        }
      }
      if (!n) box.innerHTML = '<div class="bvo-none">No voice matches</div>';
    }
    function choose(id) {
      pick.a = id;
      if (pick.b === id) pick.b = sorted.find(v => v.id !== id && !v.tag)?.id || '';
      box.querySelectorAll('.bvo-row').forEach(r => r.setAttribute('aria-selected', String(r.dataset.id === id)));
      foot();
    }
    function foot() {
      if (mixing && (!pick.b || pick.b === pick.a)) pick.b = sorted.find(v => v.id !== pick.a && !v.tag)?.id || '';
      const p = mixing ? pick : { a: pick.a, b: '', share: 1 };
      const d = describe(p);
      q('[data-title]').textContent = d.title;
      q('[data-line]').textContent = d.line;
      pickBtn.dataset.voice = code(p);
      q('[data-act=mix]').setAttribute('aria-pressed', String(mixing));
      q('.bvo-mix').hidden = !mixing;
      if (mixing) {
        sel.value = pick.b;
        range.value = String(Math.round(pick.share * 100));
        const a = about(pick.a), b = about(pick.b);
        q('[data-share]').textContent = `${range.value} / ${100 - Number(range.value)}`;
      }
      if (playingBtn === pickBtn) stop();
    }

    const back = document.activeElement;
    function close() {
      stop();
      root.remove();
      window.removeEventListener('keydown', onKey, true);
      if (back && back.isConnected) back.focus({ preventScroll: true });
    }
    const onKey = e => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
    };
    // Before Open WebUI's focus trap, which would close Settings on the same Escape.
    window.addEventListener('keydown', onKey, true);
    // Settings is a modal that closes on a press outside its panel: the sheet's presses stay its own.
    for (const type of ['mousedown', 'pointerdown', 'touchstart', 'click']) root.addEventListener(type, e => e.stopPropagation());
    q('.bvo-scrim').addEventListener('click', close);
    q('[data-act=close]').addEventListener('click', close);
    q('[data-act=mix]').addEventListener('click', () => { mixing = !mixing; foot(); });
    sel.addEventListener('change', () => { pick.b = sel.value; foot(); });
    range.addEventListener('input', () => { pick.share = Number(range.value) / 100; foot(); });
    search.addEventListener('input', rows);
    root.querySelectorAll('[data-g]').forEach(b => b.addEventListener('click', () => {
      gender = gender === b.dataset.g ? '' : b.dataset.g;
      root.querySelectorAll('[data-g]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.g === gender)));
      rows();
    }));
    q('[data-act=use]').addEventListener('click', () => {
      const v = code(mixing ? pick : { a: pick.a, b: '', share: 1 });
      close();
      set(input, v);
    });

    rows();
    foot();
    // Inside Settings' modal, where its focus trap lets the search box take the keyboard.
    (input.closest('.modal') || document.body).append(root);
    requestAnimationFrame(() => box.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'center' }));
    (TOUCH ? q('[data-act=close]') : search).focus({ preventScroll: true });
  }

  // Into Open WebUI's own box (its binding listens for input), then the tab's Save.
  function set(input, v) {
    input.value = v;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    const form = input.closest('form');
    if (form && form.requestSubmit) form.requestSubmit();
    card(input);
  }

  /* ---- the card in Settings > Audio ---- */
  function card(input) {
    let c = input.parentElement.parentElement.querySelector(':scope > .bvo-card');
    if (!c) {
      c = document.createElement('div');
      c.className = 'bvo-card';
      c.innerHTML = '<div class="bvo-what"><span class="bvo-tag" data-line></span><b data-title></b></div>';
      const choose = document.createElement('button');
      choose.type = 'button';
      choose.className = 'bvo-btn bvo-ink';
      choose.textContent = 'Choose voice';
      choose.addEventListener('click', () => sheet(input));
      c.append(listenBtn(input.value, 'Listen', 'Listen to this voice'), choose);
      input.parentElement.before(c);
      input.addEventListener('input', () => card(input));
      input.setAttribute('placeholder', 'A voice code, or two mixed: af_heart(0.7)+bm_george(0.3)');
    }
    const d = describe(parse(input.value) || (input.value ? null : { a: 'af_heart', b: '', share: 1 }));
    c.querySelector('[data-title]').textContent = d.title;
    c.querySelector('[data-line]').textContent = d.line || input.value;
    const l = c.querySelector('[data-voice]');
    if (l.dataset.voice !== input.value) { if (playingBtn === l) stop(); l.dataset.voice = input.value || 'af_heart'; }
  }

  // Settings > Audio's box: give it its card, and look again while it is there, as Open WebUI fills
  // the box after it appears, without an input event.
  function check() {
    const input = document.querySelector('#tab-audio input[list="voice-list"]');
    if (!input) return;
    const l = input.parentElement.parentElement.querySelector(':scope > .bvo-card [data-voice]');
    if (!l || l.dataset.voice !== (input.value || 'af_heart')) card(input);
  }
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; check(); });
  }).observe(document.body, { childList: true, subtree: true });
  setInterval(check, 400);
  check();
})();
