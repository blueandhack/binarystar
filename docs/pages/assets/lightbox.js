// Keep the original image links for new tabs and browsers without modal dialogs.
(() => {
  const links = [...document.querySelectorAll('a[href*="assets/screenshots/"], a[href$="/routing.svg"]')]
    .filter(link => link.querySelector('img'));
  const viewer = document.createElement('dialog');
  if (!links.length || !viewer.showModal) return;

  viewer.className = 'lightbox';
  viewer.setAttribute('aria-label', 'Image viewer');
  viewer.innerHTML = `
    <div class="lightbox-tools">
      <button aria-label="Previous image" data-prev>←</button>
      <span data-count></span>
      <button aria-label="Next image" data-next>→</button>
      <button data-zoom>Zoom in</button>
      <button aria-label="Close viewer" data-close autofocus>×</button>
    </div>
    <div class="lightbox-stage"><img alt=""></div>
    <p aria-live="polite"></p>`;
  document.body.append(viewer);

  const stage = viewer.querySelector('.lightbox-stage');
  const image = stage.querySelector('img');
  const zoom = viewer.querySelector('[data-zoom]');
  const count = viewer.querySelector('[data-count]');
  const previous = viewer.querySelector('[data-prev]');
  const next = viewer.querySelector('[data-next]');
  previous.hidden = next.hidden = count.hidden = links.length === 1;
  let index;

  function setZoom(enlarged, x = 0.5, y = 0.5) {
    image.style.width = enlarged ? Math.max(image.naturalWidth, image.clientWidth * 2) + 'px' : '';
    stage.classList.toggle('enlarged', enlarged);
    zoom.textContent = enlarged ? 'Fit image' : 'Zoom in';
    stage.scrollLeft = x * image.clientWidth - stage.clientWidth / 2;
    stage.scrollTop = y * image.clientHeight - stage.clientHeight / 2;
  }

  function show(position) {
    index = (position + links.length) % links.length;
    const link = links[index];
    image.src = link.href;
    image.alt = link.querySelector('img').alt;
    viewer.querySelector('p').textContent = image.alt;
    count.textContent = `${index + 1} / ${links.length}`;
    setZoom(false);
    if (!viewer.open) viewer.showModal();
  }

  links.forEach((link, i) => {
    link.setAttribute('aria-haspopup', 'dialog');
    link.addEventListener('click', event => {
      if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey ||
          event.shiftKey || event.altKey) return;
      event.preventDefault();
      link.focus({preventScroll: true});
      show(i);
    });
  });
  previous.onclick = () => show(index - 1);
  next.onclick = () => show(index + 1);
  zoom.onclick = () => setZoom(!stage.classList.contains('enlarged'));
  image.onclick = event => setZoom(!stage.classList.contains('enlarged'),
    event.offsetX / image.clientWidth, event.offsetY / image.clientHeight);
  viewer.querySelector('[data-close]').onclick = () => viewer.close();
  viewer.addEventListener('click', event => {
    if (event.target === stage || event.target === viewer) viewer.close();
  });
  viewer.addEventListener('keydown', event => {
    // Leave Escape to the native dialog. Pan with the keyboard while zoomed.
    event.stopPropagation();
    if (stage.classList.contains('enlarged')) {
      const step = {ArrowLeft: [-80, 0], ArrowRight: [80, 0], ArrowUp: [0, -80], ArrowDown: [0, 80]};
      if (!step[event.key]) return;
      event.preventDefault();
      stage.scrollBy(...step[event.key]);
    } else if (links.length > 1) {
      if (event.key === 'ArrowLeft') previous.click();
      if (event.key === 'ArrowRight') next.click();
    }
  });
})();
