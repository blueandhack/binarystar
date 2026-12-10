/* Binary Star on the chat page: the VPN badge. Open WebUI loads this file on every page
   (/static/loader.js; the image build puts it there). Bottom right, it says whether web search, page
   reading and code go out through NordVPN right now (gateway/compose.vpn.yaml), from the status
   route gateway/open-webui/vpn_status.py adds:

     ■ VPN · ATLANTA, US     on: the tools leave through the tunnel
     ■ VPN OFF               red: the hub's switch is off, the tools use the home connection
     ■ VPN DOWN              red: the switch is on but the tunnel isn't up; the tools are stopped

   Hidden when the box has no VPN or no one is signed in. Asks every 15 s while the tab is open. */
(() => {
  const RED = '#D3241A';
  const TEXT = {
    off: ['VPN OFF', 'The VPN is off (hub, VPN row): web search, page reading and code use the home connection.'],
    down: ['VPN DOWN', 'The VPN is on but not connected: web search, page reading and code are stopped until it is.'],
  };
  let el = null;

  function badge() {
    if (el) return el;
    el = document.createElement('div');
    el.id = 'bstar-vpn';
    el.setAttribute('role', 'status');
    el.style.cssText = [
      'position:fixed', 'right:12px', 'bottom:10px', 'z-index:9999', 'display:none',
      'align-items:center', 'gap:6px', 'height:22px', 'padding:0 8px',
      'font:600 10.5px/1 var(--font-mono,ui-monospace,monospace)', 'letter-spacing:.09em',
      'text-transform:uppercase', 'white-space:nowrap', 'cursor:default',
      'background:var(--app-bg,#F2F1EC)', 'color:var(--app-fg,#111110)',
      'border:1px solid currentColor',
    ].join(';');
    el.innerHTML = '<span style="width:7px;height:7px;background:currentColor;flex:none"></span><span></span>';
    document.body.appendChild(el);
    return el;
  }

  function show(s) {
    if (!s || s.state === 'none' || !TEXT[s.state] && s.state !== 'on') {
      if (el) el.style.display = 'none';
      return;
    }
    const b = badge(), on = s.state === 'on';
    const where = [s.city, s.country === 'United States' ? 'US' : s.country].filter(Boolean).join(', ');
    b.lastChild.textContent = on ? 'VPN' + (where ? ' · ' + where : '') : TEXT[s.state][0];
    b.title = on ? `Web search, page reading and code go out through NordVPN${where ? ' (' + where + ')' : ''}.`
                 : TEXT[s.state][1];
    b.style.color = on ? 'var(--app-fg,#111110)' : RED;
    b.style.display = 'flex';
  }

  async function poll() {
    const token = localStorage.getItem('token');
    if (!token || document.hidden) return;
    try {
      const r = await fetch('/api/binarystar/vpn', { headers: { Authorization: 'Bearer ' + token }, cache: 'no-store' });
      show(r.ok ? await r.json() : null);
    } catch (e) {
      // the chat page itself didn't answer (restarting): keep what the badge last said
    }
  }

  document.addEventListener('visibilitychange', poll);
  setInterval(poll, 15000);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', poll);
  else poll();
})();
