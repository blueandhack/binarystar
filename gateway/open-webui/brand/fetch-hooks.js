/* Binary Star on the chat page: one place for the page scripts' request hooks, so they stay on every
   request whatever Open WebUI does to window.fetch.

   Open WebUI copies window.fetch when the page starts, waits for the sign-in check, then sets its own
   wrapper around that copy (it adds the session's token). A script that had wrapped window.fetch in
   between was dropped, so the picture and video size, the references and poses and the temporary
   chat's check-ins went with some page loads and not others. So window.fetch becomes a getter and a
   setter, set up here, first and without defer, before any of Open WebUI's code runs:

     set     each wrapper set (Open WebUI's, or any other) is kept as a layer, in order
     get     gives "the fetch as it is now": the hooks, then the newest layer. A layer that kept this
             as its inner fetch therefore calls the hooks, then the layer below it, down to the
             browser's own fetch, as if nothing were here.

   A hook is fn(url, init) -> a new init, or nothing to send it as it is; the newest runs first. Hooks
   must not mind running twice (a layer may call its copy again): a request they have changed is
   marked, and they are skipped for it. brand/temporary-chat.js, image-size.js and image-chips.js use
   window.bstarFetch.use. Loaded before look.js (the image build in gateway/compose.yaml). */
(() => {
  if (window.bstarFetch) return;
  const native = window.fetch;
  const layers = [];               // the wrappers set as window.fetch, oldest first
  const hooks = [];
  const DONE = Symbol('bstar-fetch-hooked');   // object spread keeps it, so a layer's copy of init does too
  const urlOf = input => typeof input === 'string' ? input
    : input instanceof URL ? input.href : (input && typeof input.url === 'string' ? input.url : '');

  function hooked(input, init) {
    if (init && init[DONE]) return init;
    let out = init;
    for (let i = hooks.length - 1; i >= 0; i--) {
      try {
        const next = hooks[i](urlOf(input), out);
        if (next) out = next;
      } catch (e) {
        // a hook that fails leaves the request as it was
      }
    }
    if (out && typeof out === 'object') out = { ...out, [DONE]: true };
    return out;
  }

  // The fetch as it is when k layers are set: the hooks, then layer k (or the browser's own).
  const views = [];
  const view = k => views[k] || (views[k] = function (input, init) {
    const below = k ? layers[k - 1] : native;
    return below.call(this === window || this === undefined ? window : this, input, hooked(input, init));
  });

  Object.defineProperty(window, 'fetch', {
    configurable: true,
    enumerable: true,
    get: () => view(layers.length),
    set: (fn) => {
      if (typeof fn !== 'function') return;
      const k = views.indexOf(fn);
      if (k >= 0) layers.length = k;   // set back to an earlier fetch: the layers after it go
      else if (fn !== native) layers.push(fn);
      else layers.length = 0;
    },
  });

  window.bstarFetch = { use: fn => { if (typeof fn === 'function') hooks.push(fn); } };
})();
