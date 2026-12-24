/* The chat picker already groups permitted choices by connection_name (patch.py).
   Fold long lists in place. The original radio buttons still select the model,
   and a search shows every match, including those in a closed section. */
(() => {
  const menus = new WeakMap();

  function paint(list) {
    const rows = [...list.children];
    const choices = rows.filter(row => row.matches('button[role="menuitemradio"]'));
    const headings = rows.filter(row => row.matches('div.truncate'));
    // Open WebUI removes Default (the only row with a direct truncated label)
    // while searching. Short lists and single-group results need no folding.
    const fold = choices.length > 7 && headings.length > 1 &&
      choices.some(row => row.firstElementChild?.matches('div.truncate'));
    let state = menus.get(list);
    if (!fold && !state) return;
    if (!state) {
      state = { open: null };
      menus.set(list, state);
      const toggle = e => {
        const heading = e.target.closest('[data-video-group]');
        if (!heading || (e.type === 'keydown' && ![' ', 'Enter'].includes(e.key))) return;
        e.preventDefault();
        e.stopPropagation();
        state.open = state.open === heading.textContent ? null : heading.textContent;
        paint(list);
        heading.scrollIntoView({ block: 'nearest' });
      };
      list.addEventListener('click', toggle);
      list.addEventListener('keydown', toggle);
      let group;
      for (const row of rows) {
        if (headings.includes(row)) group = row.textContent;
        if (row.getAttribute('aria-checked') === 'true') state.open = group;
      }
    }

    let heading = null;
    for (const row of rows) {
      if (headings.includes(row)) {
        if (!fold) {
          for (const attr of ['role', 'tabindex', 'aria-expanded', 'aria-label', 'data-video-group', 'data-count'])
            row.removeAttribute(attr);
          continue;
        }
        heading = row;
        const title = window.bstarWord?.(row.textContent) || row.textContent;
        row.dataset.videoGroup = title;
        row.dataset.count = '0';
        row.setAttribute('role', 'button');
        row.tabIndex = 0;
        row.setAttribute('aria-label', title);
        row.setAttribute('aria-expanded', state.open === row.textContent);
      } else if (choices.includes(row)) {
        row.toggleAttribute('data-video-hidden', !!heading && state.open !== heading.textContent);
        if (heading) heading.dataset.count = String(Number(heading.dataset.count) + 1);
        const label = row.querySelector(':scope > div > .truncate');
        if (!label) continue;
        const name = label.textContent.trim();
        const short = name.replace(/^Wan 2\.2 (14|5)B · (?:Text · |Image · |Video · )?/, '')
          .replace(/ \(image (?:\+ motion video|to video)\)$/, '')
          .replace(/^Video to video \(VACE\)$/, 'VACE')
          .replace(/^Text or image to video$/, 'Wan 2.2 5B');
        if (heading && short !== name) {
          label.dataset.videoName = short;
          row.title = name;
        } else if (label.hasAttribute('data-video-name')) {
          delete label.dataset.videoName;
          row.removeAttribute('title');
        }
      }
    }
  }

  const selector = '[role="group"][aria-label="Video model"]';
  // Only repaint on changes to the picker. Chat replies stream into the same document.
  new MutationObserver(changes => {
    for (const list of document.querySelectorAll(selector)) {
      if (!menus.has(list) || changes.some(change => list.contains(change.target))) paint(list);
    }
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
