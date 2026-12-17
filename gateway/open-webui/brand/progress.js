/* Binary Star on the chat page: how far along a picture or video is, and when it will be done.

   While one is being made, its message shows the status line the server sends at the start
   ("Making the picture", "Changing the picture", "Making the video", "Making the song";
   gateway/open-webui/progress.py).
   Under that line this draws a bar and the numbers, asked each second from
   GET /api/binarystar/progress: the percent, the time left, the sampling step, the time so far.
   With no estimate yet (the first job of its model and size, or past the usual time) the bar runs
   without a percent and only the time so far shows.

   It asks only while such a line is on the page, and the bar goes when the line does: the server
   ends each job with a done line ("Video made in 2 min 3 s"). Styles are in custom.css. */
(() => {
  const ROUTE = '/api/binarystar/progress';
  const EVERY = 1000;
  const WORDS = { 'Making the picture': 'picture', 'Changing the picture': 'edit', 'Making the video': 'video',
    'Making the song': 'song' };
  const send = window.fetch;
  let asking = false;

  const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

  function timeLeft(s) {
    if (s < 5) return 'a few seconds left';
    if (s < 60) return `about ${Math.ceil(s / 5) * 5} s left`;
    let m = Math.floor(s / 60), r = Math.round((s % 60) / 10) * 10;
    if (r === 60) { m += 1; r = 0; }
    return `about ${m} min${r ? ` ${r} s` : ''} left`;
  }

  function words(job) {
    const out = [];
    if (job.percent != null) out.push(`${job.percent}%`);
    if (job.left != null) out.push(timeLeft(job.left));
    // a song's first pass is its music tokens (thousands), the second its 15 steps (music.py)
    if (job.stage === 'sampling' && job.steps > 100) out.push(`token ${job.step} of ${job.steps}`);
    else if (job.stage === 'sampling' && job.steps) out.push(`step ${job.step} of ${job.steps}`);
    else if (job.stage === 'finishing') out.push('finishing');
    else if (job.stage === 'starting') out.push('loading');
    out.push(`${clock(job.elapsed)} so far`);
    return out;
  }

  // The status lines of jobs still running, each with the message it belongs to.
  function lines() {
    const found = [];
    document.querySelectorAll('.status-description .shimmer').forEach((el) => {
      const kind = WORDS[el.textContent.trim()];
      const row = el.closest('.relative.w-full');
      const message = el.closest('[id^="message-"]');
      if (kind && row && message) found.push({ kind, row, message: message.id.slice('message-'.length) });
    });
    return found;
  }

  function draw(row, job) {
    let box = row.nextElementSibling;
    if (!box || !box.classList.contains('bstar-progress')) {
      box = document.createElement('div');
      box.className = 'bstar-progress';
      box.innerHTML = '<div class="bstar-progress-bar"><span></span></div><div class="bstar-progress-text"></div>';
      row.after(box);
    }
    const known = job && job.percent != null;
    box.classList.toggle('bstar-progress-running', !known);
    box.querySelector('.bstar-progress-bar span').style.width = known ? `${job.percent}%` : '';
    // Each part in its own span that never breaks, so a narrow phone wraps only between parts.
    const text = box.querySelector('.bstar-progress-text');
    text.replaceChildren(...(job ? words(job) : []).flatMap((w, i) => {
      const part = document.createElement('span');
      part.textContent = w;
      return i ? [' · ', part] : [part];
    }));
  }

  async function tick() {
    const shown = lines();
    document.querySelectorAll('.bstar-progress').forEach((box) => {
      if (!shown.some((l) => l.row.nextElementSibling === box)) box.remove();
    });
    if (!shown.length || asking) return;
    const token = localStorage.getItem('token');
    if (!token) return;
    asking = true;
    try {
      const r = await send.call(window, ROUTE, { cache: 'no-store', headers: { Authorization: 'Bearer ' + token } });
      if (!r.ok) return;
      const { jobs = [] } = await r.json();
      for (const l of shown) {
        const mine = jobs.filter((j) => j.kind === l.kind && j.message === l.message);
        const job = mine[0] || (jobs.filter((j) => j.kind === l.kind).length === 1 ? jobs.find((j) => j.kind === l.kind) : null);
        if (l.row.isConnected) draw(l.row, job);
      }
    } catch (e) {
      /* the next second asks again */
    } finally {
      asking = false;
    }
  }

  setInterval(tick, EVERY);
})();
