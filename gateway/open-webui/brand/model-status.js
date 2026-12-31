/* Binary Star on the chat page: models that can't answer right now are gray in the model menu, with the
   reason under them ("castor is off"). The status route is gateway/open-webui/models_status.py.

   It only writes style rules, one per model that is off, matched by the id each row carries (data-value).
   So the menu opens with them already in place, nothing in it moves, and Open WebUI redrawing a row
   can't lose them. A gray model can still be picked: its box may be back before the message is sent.
   Pi's models (pi/binarystar/<id>) follow the model they use, and so does the Assistant (EVERYDAY). In cluster
   mode DeepSeek answers for that one (gateway/litellm.yaml, fallbacks), so both stay as they are, with a note.

   Asks as the page opens, every 15 s while the tab is on screen, as it comes back, and as the menu's button
   is pressed. If the route doesn't answer, the
   rules go: better no mark than a wrong one. */
(() => {
  const EVERY = 15000;
  const EVERYDAY = 'qwen4-35b-a3b';
  const T = (en, hans, hant) => (window.bstarT ? window.bstarT(en, hans, hant) : en);   // lang.js
  const why = w => w === 'deepseek' ? T('Cluster mode: DeepSeek answers', '集群模式：由 DeepSeek 回答', '叢集模式：由 DeepSeek 回答')
    : w === 'cluster' ? T('Cluster mode is off', '集群模式未开启', '叢集模式未開啟')
    : w === 'both' ? T('Both boxes are off', '两台主机均已停止', '兩台主機均已停止')
    : T(`${w} is off`, `${w} 已停止`, `${w} 已停止`);
  const sheet = document.createElement('style');
  document.head.append(sheet);

  function rules(off) {
    return Object.entries(off).map(([id, w]) => {
      const rows = ['=' + JSON.stringify(id), '$=' + JSON.stringify('/binarystar/' + id)]
        .map(m => `#model-selector-list [data-value${m}]`);
      const each = (part = '') => rows.map(r => r + part).join();
      return `${each()}{flex-wrap:wrap;height:auto;padding-block:6px}
${each('>:first-child')}{flex-basis:0}
${w === 'deepseek' ? '' : each('>*') + '{opacity:.55;filter:grayscale(1)}'}
${each('::after')}{content:${JSON.stringify(why(w))};flex:0 0 100%;margin-top:2px;padding-inline-start:24px;
 color:var(--bstar-mute);font:500 11px/1.3 var(--font-mono)}
@media (pointer:coarse) and (max-width:767px){${each('::after')}{padding-inline-start:32px;font-size:12px}}`;   // under the description
    }).join('\n');
  }

  // The Assistant is Everyday with tools, and in cluster mode DeepSeek answers for both.
  function withStandIn(off) {
    if (!off[EVERYDAY]) return off;
    const w = off.cluster ? off[EVERYDAY] : 'deepseek';
    return { ...off, [EVERYDAY]: w, assistant: w };
  }

  async function ask() {
    let css = '';
    try {
      const r = await fetch('/api/binarystar/models', { credentials: 'same-origin', cache: 'no-store' });
      if (r.ok) css = rules(withStandIn((await r.json()).off || {}));
    } catch (e) { /* no answer: no marks */ }
    if (sheet.textContent !== css) sheet.textContent = css;
  }

  ask();
  const seen = () => { if (!document.hidden) ask(); };
  setInterval(seen, EVERY);
  document.addEventListener('visibilitychange', seen);
  document.addEventListener('pointerdown', e => {
    if (e.target.closest?.('[id^=model-selector][id$=button]')) ask();
  }, true);
})();
