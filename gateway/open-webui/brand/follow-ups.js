/* Binary Star on the chat page: follow-up questions you can read before you ask them.
   The image build loads this from index.html (gateway/compose.yaml).

   Open WebUI cut each suggested follow-up to one line and showed the rest only in a tooltip, under
   the pointer. A click asks the question at once, so reading one meant sending it, and a finger,
   which never hovers, could not read it at all. Here each question shows whole (custom.css), the
   tooltip that repeated it is gone, and Edit beside it puts the question in the message box to
   change before you send it (after what is already there, so a draft is never lost). A click on
   the question itself still asks it.

   The heading folds the list away and opens it again (a press, or Enter or Space). The choice is
   remembered in this browser (localStorage "bstar-followups") and holds for every reply, in every
   tab: folded, a reply shows only "Follow up" and how many it suggests. */
(() => {
  const ASK = 'button[aria-label^="Follow up:"]';
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const PEN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" ' +
    'stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/></svg>';

  // The tooltip appears on its first hover or focus (Tooltip.svelte listens on the row): stopped
  // on the way down, it never does.
  for (const type of ['pointerenter', 'mouseenter', 'focusin'])
    document.addEventListener(type, e => {
      if (e.target instanceof Element && e.target.closest('[data-bstar-fu]')) e.stopPropagation();
    }, true);

  const question = row => (row.querySelector(ASK)?.textContent || '').trim();

  // Folded or open: an attribute on the root, so a reply that arrives later is drawn folded at once
  // (custom.css), before this script sees it.
  const KEY = 'bstar-followups';
  const root = document.documentElement;
  const folded = () => root.hasAttribute('data-bstar-fu-folded');
  function apply(value) {
    root.toggleAttribute('data-bstar-fu-folded', value === 'folded');
    for (const head of document.querySelectorAll('[data-bstar-fu-head]'))
      head.setAttribute('aria-expanded', String(!folded()));
  }
  const stored = () => { try { return localStorage.getItem(KEY); } catch (e) { return null; } };
  apply(stored());
  addEventListener('storage', e => { if (e.key === KEY) apply(e.newValue); });
  function toggle() {
    const value = folded() ? 'open' : 'folded';
    try { localStorage.setItem(KEY, value); } catch (e) {}
    apply(value);
  }
  let lists = 0;

  // Each section's heading becomes the fold's button, apart from the rows, so it never depends on
  // which of them were marked first.
  function heading(section) {
    section.setAttribute('data-bstar-fus', '');
    const head = section.firstElementChild, list = head?.nextElementSibling;
    if (!head || !list || head.hasAttribute('data-bstar-fu-head')) return head;
    list.id ||= 'bstar-fu-list-' + ++lists;
    head.setAttribute('data-bstar-fu-head', '');
    head.setAttribute('role', 'button');
    head.tabIndex = 0;
    head.setAttribute('aria-controls', list.id);
    head.setAttribute('aria-expanded', String(!folded()));
    return head;
  }

  function mark() {
    const sections = new Set();
    for (const ask of document.querySelectorAll(ASK)) {
      const row = ask.parentElement;
      if (!row) continue;
      const section = row.closest('.mt-4');
      if (section) sections.add(section);
      if (row.hasAttribute('data-bstar-fu')) continue;
      row.setAttribute('data-bstar-fu', '');
      const edit = document.createElement('button');
      edit.type = 'button';
      edit.className = 'bstar-fu-edit';
      edit.setAttribute('aria-label', T('Edit before asking: ', '先编辑再提问：', '先編輯再提問：') + question(row));
      edit.innerHTML = PEN + `<span>${T('Edit', '编辑', '編輯')}</span>`;
      row.appendChild(edit);
    }
    for (const section of sections) {
      const head = heading(section);
      const n = String(section.querySelectorAll(ASK).length);
      if (head && head.dataset.bstarFuCount !== n) head.dataset.bstarFuCount = n;
    }
  }

  const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  // Into the message box, after anything already typed, with the cursor at its end.
  function put(text) {
    const box = document.getElementById('chat-input');
    if (!box || !text) return;
    const ed = box.editor;
    if (ed && !ed.isDestroyed) {
      const html = text.split('\n').map(l => `<p>${esc(l)}</p>`).join('');
      const opts = { parseOptions: { preserveWhitespace: 'full' } };
      if (ed.isEmpty) ed.commands.setContent(html, opts);
      else ed.commands.insertContentAt(ed.state.doc.content.size, html, opts);
      ed.commands.focus('end');
    } else if (box instanceof HTMLTextAreaElement) {    // Settings > Interface: rich text off
      const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      set.call(box, box.value.trim() ? box.value.replace(/\s*$/, '\n') + text : text);
      box.dispatchEvent(new Event('input', { bubbles: true }));
      box.focus();
      box.setSelectionRange(box.value.length, box.value.length);
    }
  }

  document.addEventListener('click', e => {
    if (e.target instanceof Element && e.target.closest('[data-bstar-fu-head]')) { toggle(); return; }
    const edit = e.target instanceof Element && e.target.closest('.bstar-fu-edit');
    if (!edit) return;
    e.preventDefault();
    put(question(edit.parentElement));
  });

  document.addEventListener('keydown', e => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target instanceof Element && e.target.matches('[data-bstar-fu-head]')) {
      e.preventDefault();
      toggle();
    }
  });

  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; mark(); });
  }).observe(document.documentElement, { childList: true, subtree: true });
  mark();
})();
