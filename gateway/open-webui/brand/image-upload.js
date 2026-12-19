/* Binary Star on the chat page: a sharp, quick shrink for a big picture you send. Open WebUI shrinks a
   picture larger than the admin's image compression size (2048 px on its longest side, set by
   gateway/webui-models.py) in the browser before it uploads it: its compressImage draws an <img> of
   the picture (a data: URL) once onto a canvas of the new size, then saves it with toDataURL(type),
   or toBlob(type) on a phone. That draw uses the canvas's default smoothing ("low"), which shrinking
   a 24 MP photo 2.8x turns into jagged edges and moire; with no quality given, JPEG is saved at 0.92
   and WebP at 0.8; and a type the canvas can't write (an iPhone's HEIC) comes out a PNG several times
   larger than the photo.

   This changes that one canvas, known by how Open WebUI draws on it (an <img> from a data: URL, drawn
   whole at 0,0 to exactly the canvas's size, smaller than the picture), and leaves every other canvas
   as it is:
   - high-quality smoothing, in halving steps while the shrink is more than 2x, then the last step to
     the size asked for. Measured in Chrome on a 5712x4284 test picture (fine rings and text) shrunk
     to 2048x1536, brightness against an exact area-averaged shrink: 18.1 dB with Open WebUI's draw,
     27.1 dB with this (text 18.5 to 28.3). The steps add nothing in Chrome, whose one high-quality
     step scored the same; they are there for browsers that skip pixels when one step shrinks more
     than 2x. 24 ms, as before (2026-12-19).
   - JPEG and WebP are saved at quality 0.95, and a type the canvas can't write as JPEG at 0.95; PNG
     (lossless, and it may be transparent) and GIF stay PNG, as Open WebUI has them. Brightness after
     saving: JPEG 40.8 dB at Open WebUI's 0.92, 44.1 at 0.95 (1.0 MB to 1.3 MB, 19 ms); WebP 37.3 at
     0.8, 45.7 at 0.95. Colour is stored at half the resolution at any quality below 1 (as a phone's
     own JPEG and HEIC are).
   Loaded after loader.js (the image build in gateway/compose.yaml). */
(() => {
  const QUALITY = 0.95;
  const shrunk = new WeakSet();                       // the canvases this has drawn a shrink on
  const proto = CanvasRenderingContext2D.prototype;
  const draw = proto.drawImage;

  const isUpload = (ctx, img, args) => img instanceof HTMLImageElement && args.length === 4
    && args[0] === 0 && args[1] === 0 && args[2] === ctx.canvas.width && args[3] === ctx.canvas.height
    && /^data:image\//.test(img.currentSrc || img.src || '')
    && img.naturalWidth > args[2] && img.naturalHeight >= args[3];

  const smooth = ctx => { ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high'; return ctx; };
  const canvas = (w, h) => {
    if (typeof OffscreenCanvas === 'function') return new OffscreenCanvas(w, h);
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    return c;
  };

  proto.drawImage = function (img, ...args) {
    if (!isUpload(this, img, args)) return draw.call(this, img, ...args);
    try {
      const [, , tw, th] = args;
      let src = img, w = img.naturalWidth, h = img.naturalHeight;
      while (w > tw * 2 && h > th * 2) {
        const nw = Math.ceil(w / 2), nh = Math.ceil(h / 2);
        const step = canvas(nw, nh);
        // its own drawImage: an OffscreenCanvas's context isn't the one this replaced (and from a
        // canvas, not an <img>, the replaced one passes it straight on)
        smooth(step.getContext('2d')).drawImage(src, 0, 0, w, h, 0, 0, nw, nh);
        src = step; w = nw; h = nh;
      }
      draw.call(smooth(this), src, 0, 0, w, h, 0, 0, tw, th);
      shrunk.add(this.canvas);
    } catch (e) {
      draw.call(this, img, ...args);                  // Open WebUI's own draw, as it was
    }
  };

  // The type to save as: what the canvas can write, else JPEG.
  const type = t => (/^image\/(jpeg|webp)$/.test(t || '') ? t : /^image\/(png|gif)$/.test(t || '') ? 'image/png' : 'image/jpeg');
  const quality = (t, q) => (t === 'image/png' ? q : q ?? QUALITY);

  const toDataURL = HTMLCanvasElement.prototype.toDataURL;
  HTMLCanvasElement.prototype.toDataURL = function (t, q) {
    if (!shrunk.has(this)) return toDataURL.call(this, t, q);
    const as = type(t);
    return toDataURL.call(this, as, quality(as, q));
  };
  const toBlob = HTMLCanvasElement.prototype.toBlob;
  HTMLCanvasElement.prototype.toBlob = function (done, t, q) {
    if (!shrunk.has(this)) return toBlob.call(this, done, t, q);
    const as = type(t);
    return toBlob.call(this, done, as, quality(as, q));
  };
})();
