/* Binary Star on the chat page: how long the model thinks before it answers. While the message box's
   model is one listed in MODELS, a button stands beside the model's name, "Thinking: High", and opens a
   menu of the levels its engine takes.

   The choice is kept in this browser (localStorage), for every chat with that model, and goes with
   each message as params.reasoning_effort, which Open WebUI passes on to the engine. The button always
   says what is sent: it takes the place of Reasoning Effort in Controls and in Settings for these
   models, and Off sends "none".

   The menu is built as Open WebUI's own are ([data-dropdown], .app-dropdown-menu), so custom.css
   draws it like them and turns it into a sheet on a phone. The image build appends this file to
   image-size.js (gateway/compose.yaml), as it does video-models.js. */
(() => {
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  // [what is sent, the level's name, what it is for]
  const LEVELS = [
    ['none', ['Off', '关', '關'], ['Answers right away', '直接回答', '直接回答']],
    ['low', ['Low', '低', '低'], ['A short think first', '先简短思考', '先簡短思考']],
    ['medium', ['Medium', '中', '中'], ['Between Low and High', '介于低和高之间', '介於低和高之間']],
    ['high', ['High', '高', '高'], ['For code, math and plans', '适合代码、数学和规划', '適合程式碼、數學和規劃']],
    ['xhigh', ['Extra high', '很高', '很高'], ['For hard problems, slower', '适合难题，较慢', '適合難題，較慢']],
    ['max', ['Max', '最高', '最高'], ['The most, can take minutes', '思考最多，可能要几分钟', '思考最多，可能要幾分鐘']],
  ];
  const some = (...ids) => LEVELS.filter(l => ids.includes(l[0]));
  // By model id: its levels, all of them checked on its engine, and the one it starts on, which is what
  // the engine does when nothing is sent.
  // Everyday (Qwen4 on Halogen) treats Medium as High, and thought less on Extra high than on High.
  const EVERYDAY = { levels: some('none', 'low', 'high'), start: 'high' };
  const MODELS = {
    cluster: { levels: LEVELS, start: 'none' },    // DeepSeek V4.1 Flash on StrixFold
    'qwen4-35b-a3b': EVERYDAY,
    'qwen4-35b-a3b-pollux': EVERYDAY,
  };
  const key = id => 'bstar-thinking-' + id;
  const chosen = id => {
    let v = null;
    try { v = localStorage.getItem(key(id)); } catch (e) {}
    const { levels, start } = MODELS[id];
    return levels.find(l => l[0] === v) || levels.find(l => l[0] === start);
  };

  window.bstarFetch.use((url, init) => {
    if (!init || typeof init.body !== 'string' || !/\/api\/(v1\/)?chat\/completions(\?|$)/.test(url)) return;
    const body = JSON.parse(init.body);
    if (!body || !Object.hasOwn(MODELS, body.model)) return;
    body.params = { ...body.params, reasoning_effort: chosen(body.model)[0] };
    return { ...init, body: JSON.stringify(body) };
  });

  // The message box names its model but doesn't give the id, so the names come from the page's model list.
  // While that fails or lacks these models (the gateway is restarting), it is asked again every 3 s.
  let names = null, asking = false;
  async function learn() {
    if (names || asking) return;
    asking = true;
    try {
      const r = await fetch('/api/models', { credentials: 'same-origin' });
      const found = r.ok ? ((await r.json()).data || []).filter(m => Object.hasOwn(MODELS, m.id)) : [];
      if (found.length) names = found.map(m => [m.id, m.name]);
    } catch (e) { /* asked again */ }
    setTimeout(() => { asking = false; place(); }, names ? 0 : 3000);
  }

  let menu = null;
  function close(focus) {
    if (!menu) return;
    const { box, button } = menu;
    menu = null;
    box.remove();
    button.setAttribute('aria-expanded', 'false');
    if (focus) button.focus();
  }

  function open(button, id) {
    const box = document.createElement('div');
    box.dataset.dropdown = '';
    box.className = 'bstar-thinking-menu';
    box.setAttribute('role', 'menu');
    box.setAttribute('aria-label', T('Thinking', '思考', '思考'));
    const list = document.createElement('div');
    list.className = 'app-dropdown-menu border border-base-100 dark:border-base-800 bg-base-0 dark:bg-base-850 dark:text-base-0';
    for (const level of MODELS[id].levels) {
      const row = document.createElement('button');
      row.type = 'button';
      row.setAttribute('role', 'menuitemradio');
      row.setAttribute('aria-checked', level === chosen(id));
      const name = document.createElement('span'), what = document.createElement('span');
      name.textContent = T(...level[1]);
      what.textContent = T(...level[2]);
      row.append(name, what);
      row.addEventListener('click', () => {
        try { localStorage.setItem(key(id), level[0]); } catch (e) {}
        close(true);
        place();
      });
      list.append(row);
    }
    box.append(list);
    box.addEventListener('keydown', e => {
      const rows = [...list.children], at = rows.indexOf(document.activeElement);
      const to = { ArrowDown: (at + 1) % rows.length, ArrowUp: (at - 1 + rows.length) % rows.length,
        Home: 0, End: rows.length - 1 }[e.key];
      if (e.key === 'Tab') close(true);
      if (to === undefined) return;
      e.preventDefault();
      rows[to].focus();
    });
    document.body.append(box);
    // Under the button, or above it where there is no room (a phone's sheet has its own place: custom.css).
    const b = button.getBoundingClientRect(), h = box.offsetHeight, w = box.offsetWidth;
    box.style.top = (b.bottom + 4 + h <= innerHeight ? b.bottom + 4 : Math.max(8, b.top - 4 - h)) + 'px';
    box.style.left = Math.max(8, Math.min(b.right - w, innerWidth - w - 8)) + 'px';
    button.setAttribute('aria-expanded', 'true');
    menu = { box, button };
    list.querySelector('[aria-checked=true]').focus({ preventScroll: true });
  }

  addEventListener('pointerdown', e => {
    if (!menu || menu.box.contains(e.target) || menu.button.contains(e.target)) return;
    if (e.target.id === 'bstar-scrim') return;     // a phone's: touch.js closes the sheet with Escape once the tap ends
    close();
  }, true);
  addEventListener('keydown', e => {
    if (!menu || e.key !== 'Escape') return;
    e.preventDefault();
    e.stopPropagation();                            // Escape also stops a running reply
    close(true);
  }, true);
  addEventListener('resize', () => close());

  function place() {
    if (menu && !menu.button.isConnected) close();
    for (const input of document.querySelectorAll('#message-input-container')) {
      const model = input.querySelector('#model-selector-model-button');
      const slot = model && [...input.querySelectorAll('.self-end>*')].find(n => n.contains(model));
      let ours = input.querySelector('.bstar-thinking');
      if (slot && !names) learn();
      const label = model ? model.getAttribute('aria-label') || '' : '';
      const id = slot && names && (names.find(([, name]) => label.endsWith(name)) || [])[0];
      if (!id) { if (ours) ours.remove(); continue; }
      if (!ours || ours.previousElementSibling !== slot) {
        if (ours) ours.remove();
        ours = document.createElement('button');
        ours.type = 'button';
        ours.className = 'bstar-thinking';
        ours.setAttribute('aria-haspopup', 'menu');
        ours.setAttribute('aria-expanded', 'false');
        ours.title = T('How long the model thinks before it answers', '模型回答前思考多久', '模型回答前思考多久');
        const button = ours;
        button.addEventListener('click', () => (menu ? close(true) : open(button, button.dataset.model)));
        slot.after(ours);
      }
      ours.dataset.model = id;
      const text = T('Thinking: ', '思考：', '思考：') + T(...chosen(id)[1]);
      if (ours.textContent !== text) ours.textContent = text;
    }
  }

  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; place(); });
  }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['aria-label'] });
  addEventListener('storage', place);               // chosen in another tab
  place();
})();
