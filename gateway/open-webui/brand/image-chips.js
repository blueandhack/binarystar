/* Binary Star on the chat page: reference and pose chips in the message (models/references/README.md).
   A reference chosen in the References sheet, or a pose in the Pose sheet, goes into the message box as
   a chip where the cursor is, with its picture: "a fox in [pose] wearing [outfit]". The chips are the
   message box's own mention nodes (TipTap), so Open WebUI saves them in the message as
   <@ref:<collection>/<id>/<view>|<label>> or <@pose:<id>|<label>> (an NSFW one ends its id with "!"),
   and the chat shows them again, as chips with their pictures, in the history.

   window.bstarChips: insert, list and remove chips, and the tags above the message box can be dragged
   into the text to place or move a chip there. When a message is sent with Image on, its chips become
   features.image_generation.references (in their order) and .pose, the chips in the text the chat
   model reads become "[reference 1: outfit ...]", and a note tells it what the tool will add.
   With Video alone the pictures go to features.video_generation.references in message order.
   gateway/open-webui/references.py reads the same chips back to plain words (strip_notes). A pose made
   in the pose editor is a chip <@pose:made-<n>|...>: its picture stays in this tab (sessionStorage
   bstar-made-poses) and goes with the message as "pose": "made", "pose_image"; a chat opened in
   another tab shows the chip without its picture. Loaded
   before image-pose.js and image-references.js (the image build in gateway/compose.yaml). */
(() => {
  const MAX_REFS = 3;
  const DRAG = 'application/x-bstar-chip';
  const CHIP = /<@((?:ref|pose):[^|>]*)(?:\|([^>]*))?>/g;

  // Pictures of poses made in the pose editor, this tab only: {id: {png, thumb}}, the last few.
  const MADE = 'bstar-made-poses';
  const madeAll = () => { try { return JSON.parse(sessionStorage.getItem(MADE)) || {}; } catch (e) { return {}; } };
  const made = {
    get: id => madeAll()[id] || null,
    put(png, thumb) {
      const id = `made-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      const all = Object.entries(madeAll()).slice(-3);         // with this one, four at most
      all.push([id, { png, thumb }]);
      for (;;) {
        try { sessionStorage.setItem(MADE, JSON.stringify(Object.fromEntries(all))); break; } catch (e) {
          if (all.length <= 1) return null;                    // full: keep dropping the oldest
          all.shift();
        }
      }
      return id;
    },
  };
  const BLANK = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20">' +
    '<g fill="none" stroke="#888" stroke-width="1.2" stroke-linecap="round"><circle cx="10" cy="3.6" r="2"/>' +
    '<path d="M10 6.4v6M10 12.4 6.6 18M10 12.4l3.4 5.6M4.6 7.4 10 8.8l5.4-1.4"/></g></svg>');

  const editor = () => {
    const el = document.getElementById('chat-input');
    return el && el.editor && !el.editor.isDestroyed ? el.editor : null;
  };
  const clean = s => String(s || '').replace(/[|<>\n]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 90);
  const parts = full => {
    const [id, ...rest] = String(full || '').split('|');
    return { id, label: rest.join('|') };
  };
  // ref:<c>/<id>/<v>[!] or pose:<id>[!]
  function info(id) {
    const x = id.endsWith('!');
    const bare = x ? id.slice(0, -1) : id;
    if (bare.startsWith('pose:')) return { type: 'pose', pose: bare.slice(5), x };
    const [c, item, v] = bare.slice(4).split('/');
    return { type: 'ref', c, item, v: Number(v) || 0, x };
  }
  function thumb(id) {
    const i = info(id);
    if (i.type === 'pose' && i.pose.startsWith('made-')) return (made.get(i.pose) || {}).thumb || BLANK;
    return i.type === 'pose' ? `/api/binarystar/poses/${encodeURIComponent(i.pose)}.webp`
      : `/api/binarystar/references/thumb/${encodeURIComponent(i.c)}/${encodeURIComponent(i.item)}/${i.v}`;
  }
  const kindOf = label => (clean(label).split(' · ')[0] || 'reference').toLowerCase();
  const nameOf = label => { const p = clean(label).split(' · '); return p.length > 1 ? p.slice(1).join(' · ') : p[0]; };

  // The chips in the message box, in order: {id, label, pos, size}.
  function list() {
    const ed = editor();
    const out = [];
    if (!ed) return out;
    ed.state.doc.descendants((node, pos) => {
      if (node.type.name !== 'mention') return;
      const { id, label } = parts(node.attrs.id);
      if (/^(ref|pose):/.test(id)) out.push({ id, label: label || node.attrs.label || id, pos, size: node.nodeSize });
    });
    return out;
  }
  const node = (id, label) => ({ type: 'mention', attrs: { id: `${id}|${clean(label)}`, label: clean(label) } });

  function insert(id, label, at) {
    const ed = editor();
    if (!ed) return false;
    const pos = typeof at === 'number' ? at : ed.state.selection.from;
    const before = pos > 1 ? ed.state.doc.textBetween(pos - 1, pos, ' ', ' ') : ' ';
    const after = ed.state.doc.textBetween(pos, Math.min(pos + 1, ed.state.doc.content.size), ' ', ' ');
    const content = [...(/\s/.test(before) || !before ? [] : [{ type: 'text', text: ' ' }]),
                     node(id, label), ...(/^\s/.test(after) ? [] : [{ type: 'text', text: ' ' }])];
    ed.chain().focus().insertContentAt(pos, content).run();
    return true;
  }
  // Removes the chips the test picks (last first, so the positions stay right).
  function remove(test) {
    const ed = editor();
    if (!ed) return null;
    const gone = list().filter(test).reverse();
    if (!gone.length) return null;
    let tr = ed.state.tr;
    const doc = ed.state.doc;
    const ch = (a, b) => (a < 1 || b > doc.content.size ? '' : doc.textBetween(a, b, '\n', '\n'));
    for (const c of gone) {
      // with the space after it, when a space or the line's start is before it
      const end = c.pos + c.size;
      const space = ch(end, end + 1) === ' ' && /^(\s|)$/.test(ch(c.pos - 1, c.pos));
      tr = tr.delete(c.pos, space ? end + 1 : end);
    }
    ed.view.dispatch(tr);
    return tr.mapping;
  }

  // Drag a tag above the message box into the text: the chip moves (or goes) there.
  function dragSource(el, id, label) {
    el.draggable = true;
    el.addEventListener('dragstart', e => {
      e.dataTransfer.setData(DRAG, JSON.stringify({ id, label }));
      e.dataTransfer.setData('text/plain', clean(label));
      e.dataTransfer.effectAllowed = 'move';
    });
  }
  // A chip already in the text drags the same way (ProseMirror would not move it).
  document.addEventListener('dragstart', e => {
    const el = e.target instanceof Element && e.target.closest('#chat-input .mention[data-id^="ref:"],#chat-input .mention[data-id^="pose:"]');
    if (!el) return;
    e.stopPropagation();
    const { id, label } = parts(el.getAttribute('data-id'));
    e.dataTransfer.setData(DRAG, JSON.stringify({ id, label: label || el.getAttribute('data-label') }));
    e.dataTransfer.setData('text/plain', clean(label));
    e.dataTransfer.effectAllowed = 'move';
  }, true);
  const ours = e => e.dataTransfer && [...e.dataTransfer.types].includes(DRAG);
  const inBox = e => e.target instanceof Element && e.target.closest('#chat-input');
  document.addEventListener('dragover', e => {
    if (ours(e) && inBox(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; }
  }, true);
  document.addEventListener('drop', e => {
    if (!ours(e) || !inBox(e)) return;
    e.preventDefault();
    e.stopPropagation();
    const ed = editor();
    let data;
    try { data = JSON.parse(e.dataTransfer.getData(DRAG)); } catch (err) { return; }
    const at = ed && ed.view.posAtCoords({ left: e.clientX, top: e.clientY });
    if (!ed || !at) return;
    const moved = remove(c => c.id === data.id);
    const pos = moved ? moved.map(at.pos) : at.pos;
    insert(data.id, data.label, Math.min(pos, ed.state.doc.content.size));
  }, true);

  // How the chips look, in the message box and in the chat: a picture and the label, not "@...".
  const css = document.createElement('style');
  css.textContent = `
.mention[data-id^="ref:"],.mention[data-id^="pose:"]{display:inline-flex;align-items:center;vertical-align:middle;height:24px;
 margin:0 2px;padding:0 8px 0 30px;font-size:0;line-height:1;border:1px solid currentColor;border-radius:2px;
 background:#fff no-repeat 3px center/20px 20px;background-color:color-mix(in oklab,currentColor 7%,transparent);
 white-space:nowrap;cursor:default}
#chat-input .mention[data-id^="ref:"],#chat-input .mention[data-id^="pose:"]{cursor:grab}
.mention[data-id^="ref:"]::after,.mention[data-id^="pose:"]::after{content:attr(data-label);font-size:13px;font-weight:500;
 max-width:min(300px,60vw);overflow:hidden;text-overflow:ellipsis}
[data-link-preview-trigger]:has(>.mention[data-id^="ref:"]),[data-link-preview-trigger]:has(>.mention[data-id^="pose:"]){pointer-events:none}
`;
  document.head.append(css);
  const pictures = document.createElement('style');
  document.head.append(pictures);
  const pictured = new Set();
  function paint() {
    for (const el of document.querySelectorAll('.mention[data-id^="ref:"],.mention[data-id^="pose:"]')) {
      if (el.closest('#chat-input') && el.getAttribute('draggable') !== 'true') el.setAttribute('draggable', 'true');
      const { id } = parts(el.getAttribute('data-id'));
      if (pictured.has(id)) continue;
      pictured.add(id);
      const sel = JSON.stringify(id);
      pictures.append(`.mention[data-id=${sel}],.mention[data-id^=${JSON.stringify(id + '|')}]` +
        `{background-image:url(${JSON.stringify(thumb(id))})}\n`);
    }
  }

  // Sending: the chips of the last message become the Image feature's references and pose. Open WebUI
  // now sends only the new message (user_message) and rebuilds the conversation from the stored chat,
  // where the message stays as typed: then its text is left alone (it is what the chat shows), and the
  // words each chip stands for and the note go along as features.image_generation.chips, for the
  // server to write into the chat model's copy (references.chips_for_model). A request that still
  // carries the messages has them rewritten here.
  const isChat = url => /\/api\/(v1\/)?chat\/completions(\?|$)/.test(url);
  const mapText = (content, fn) => {
    if (typeof content === 'string') return fn(content);
    if (Array.isArray(content)) return content.map(p => (p && p.type === 'text' ? { ...p, text: fn(p.text) } : p));
    return content;
  };
  const textOf = content => typeof content === 'string' ? content
    : Array.isArray(content) ? content.filter(p => p && p.type === 'text').map(p => p.text).join('\n') : '';
  const words = text => text.replace(CHIP, (m, id, label) => `[${clean(label || id)}]`);

  function prepare(body) {
    const msgs = Array.isArray(body.messages) ? body.messages : [];
    const inRequest = msgs.length > 0;
    const last = inRequest ? msgs[msgs.length - 1]
      : body.user_message && typeof body.user_message === 'object' ? body.user_message : null;
    // earlier messages: the chips as words (the server does this for a conversation it rebuilds)
    msgs.forEach(m => { if (m && m !== last && m.role === 'user') m.content = mapText(m.content, words); });
    if (!last || (last.role && last.role !== 'user')) return;
    const found = [...textOf(last.content).matchAll(CHIP)].map(m => ({ id: m[1], label: m[2] || m[1] }));
    const video = !body.features?.image_generation && body.features?.video_generation;
    const feature = video ? 'video_generation' : 'image_generation';
    const image = body.features?.[feature];
    if (!found.length || !image) { if (inRequest) last.content = mapText(last.content, words); return; }

    const seen = new Set();
    const refs = [], poses = [];
    for (const f of found) {
      if (seen.has(f.id)) continue;
      seen.add(f.id);
      const i = info(f.id);
      if (i.type === 'pose') poses.push({ ...f, ...i });
      else if (refs.length < MAX_REFS) refs.push({ ...f, ...i, kind: kindOf(f.label), name: nameOf(f.label) });
    }
    const others = refs.filter(r => r.kind !== 'pose');
    const poseRefs = refs.filter(r => r.kind === 'pose');
    const apart = !video && others.length && poseRefs.length;        // the pose reference goes in a second step
    const numbered = apart ? others : refs;
    let mannequin = !video && poses[0];
    // a made pose: its picture, if this tab still has it
    const madePicture = mannequin && mannequin.pose.startsWith('made-') ? (made.get(mannequin.pose) || {}).png : null;
    if (mannequin && mannequin.pose.startsWith('made-') && !madePicture) mannequin = null;

    const label = new Map();
    numbered.forEach((r, k) => label.set(r.id, `[reference ${k + 1}: ${r.kind} "${r.name}"]`));
    if (apart) poseRefs.forEach(r => label.set(r.id, `[the chosen pose "${r.name}"]`));
    if (mannequin) label.set(mannequin.id, `[the chosen pose "${nameOf(mannequin.label)}"]`);
    if (inRequest) last.content = mapText(last.content, t => t.replace(CHIP, (m, id, l) => label.get(id) || ''));

    body.features[feature] = {
      ...(typeof image === 'object' ? image : {}),
      ...(refs.length ? { references: refs.map(r => ({ c: r.c, id: r.item, v: r.v })) } : {}),
      ...(mannequin ? (madePicture ? { pose: 'made', pose_image: madePicture } : { pose: mannequin.pose }) : {}),
    };

    let note = '';
    if (video && refs.length) {
      note = '\n\n(The video tool adds the selected pictures in order after uploads. Call generate_video ' +
        'with a description of the motion. Leave image_urls out for these pictures.)';
    } else if (refs.length) {
      note += `\n\n(References chosen in the + menu, placed in the message above; the image tool adds them by ` +
        `itself after the pictures you pass it: ${numbered.map((r, k) => `reference ${k + 1} is the ${r.kind} "${r.name}"`).join('; ')}. ` +
        'Call the image tool now. A picture attached to this message is used by itself: leave image_urls out then, ' +
        'and never make up an address. With a picture to change, it is picture 1 and the references are pictures ' +
        '2, 3 and 4; with none, the references are pictures 1, 2 and 3. In the prompt, follow the message and say ' +
        'what to take from each picture by its number, for example "dress the character from picture 1 in the ' +
        'outfit from picture 2". The references are only sources: do not draw the people in them.' +
        (apart ? ' The chosen pose is applied by the tool itself after the rest: do not describe it or count it.' : '') +
        ')';
    }
    if (mannequin) {
      note += `\n\n(Pose chosen in the + menu: "${nameOf(mannequin.label)}". ` + (refs.length ? '' : 'Call the image tool now: ' +
        'pass it the picture to change if there is one (one attached to this message is used by itself), otherwise ' +
        'describe the picture to make. ') + 'The tool puts the character into this pose itself, so do not describe the pose.)';
    }
    if (!inRequest) {
      body.features[feature].chips = { labels: Object.fromEntries(label), note };
      return;
    }
    if (typeof last.content === 'string') last.content += note;
    else if (Array.isArray(last.content)) last.content.push({ type: 'text', text: note.trim() });
  }

  // (brand/fetch-hooks.js keeps this on every request, whatever Open WebUI does to window.fetch.)
  window.bstarFetch.use((url, init) => {
    if (!isChat(url) || !init || typeof init.body !== 'string' || !init.body.includes('<@')) return;
    const body = JSON.parse(init.body);
    prepare(body);
    return { ...init, body: JSON.stringify(body) };
  });

  const listeners = new Set();
  let lastKey = '';
  function changed() {
    const key = list().map(c => c.id).join(',');
    if (key === lastKey) return;
    lastKey = key;
    for (const fn of listeners) fn();
  }
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; paint(); changed(); });
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });

  window.bstarChips = {
    MAX_REFS, list, insert, remove, thumb, info, dragSource, nameOf, kindOf, made,
    refs: () => list().filter(c => c.id.startsWith('ref:')),
    poses: () => list().filter(c => c.id.startsWith('pose:')),
    onChange: fn => listeners.add(fn),
    hasEditor: () => !!editor(),
    focus: () => { const ed = editor(); if (ed) ed.commands.focus(); return !!ed; },
  };
})();
