// The hub writes its latest status in here, so the first frame is drawn with real data.
let ST=/*STATUS*/null;
const $=id=>document.getElementById(id);
const HOST=location.hostname;
const BOXES=['pollux','castor'];   // pollux first, as in the diagram: the box people start at
const ROLE={castor:'coding and agent models · cluster-mode head',pollux:'chat · embeddings · images · video · gateway · monitoring'};
// Reach each box by the same kind of name this page was opened with: pollux.local, pollux (Tailscale), ...
function host(box){const m=HOST.match(/^(castor|pollux)(.*)$/);return m?box+m[2]:box+'.local'}
// The model servers and Prometheus have no login, so the firewall (host/firewall.sh) keeps them to
// Tailscale and the link: from a .local page they open by the box's Tailscale name. The Models page
// (:8090) answers only this box and the other one; people open it through the hub, at /models/.
const TAILNET_ONLY=[8080,8081,9090];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const GiB=2**30;
const gib=b=>b==null?'—':(b/GiB).toFixed(b>=100*GiB?0:1)+' GiB';
const mib=b=>b==null?'':b<GiB?Math.max(1,Math.round(b/2**20))+' MiB':gib(b);
const gb=b=>b==null?'—':b>=1e12?(b/1e12).toFixed(2)+' TB':b>=1e9?(b/1e9).toFixed(b>=1e11?0:1)+' GB':b>=1e6?(b/1e6).toFixed(1)+' MB':Math.round(b/1e3)+' kB';
const tps=v=>v==null?'—':v>=100?Math.round(v)+'':v.toFixed(1);
const ago=s=>s==null?'—':s<60?Math.round(s)+' s':s<3600?Math.round(s/60)+' min':s<172800?(s/3600).toFixed(s<36000?1:0)+' h':Math.round(s/86400)+' d';
const upt=s=>s==null?'—':s<3600?Math.round(s/60)+' min':s<86400?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':Math.floor(s/86400)+' d '+Math.floor(s%86400/3600)+' h';
const cnt=(n,a,b)=>n+' '+(n===1?a:(b||a+'s'));
const pct=(a,b)=>a!=null&&b?Math.max(0,Math.min(100,100*a/b)):0;
// Only touch the DOM when the markup really changed: keeps hover, focus and running animations.
const SEEN={};function put(id,html){if(SEEN[id]===html)return;SEEN[id]=html;const el=$(id);if(el)el.innerHTML=html}
function setText(id,t){const el=$(id);if(el&&el.textContent!==t)el.textContent=t}
// An SVG text of name+tail no wider than w: the name cut short with "…" if need be. Measured once per
// name, so an unchanged name never touches the drawing again.
const FIT={};function fitText(id,name,tail,w){const el=$(id),k=name+tail+'|'+w;if(!el||FIT[id]===k)return;FIT[id]=k;
 el.textContent=name+tail;for(let n=name.length-1;n>0&&el.getComputedTextLength()>w;n--)el.textContent=name.slice(0,n)+'…'+tail}
const meter=(p,cls)=>`<div class="meter ${cls||''}${p>92?' hot':''}"><i style="width:${p.toFixed(1)}%"></i></div>`;

// Node marks (assets/logo/*-small-mono.svg): pollux is the disc split by the ring, castor the ring holding the sliver.
const MARK={pollux:{vb:"30 12 96 96",d:"M92.12 16.22A46 46 0 1 0 92.12 103.78A53 53 0 0 1 92.12 16.22ZM110.12 27.08A46 46 0 0 1 110.12 92.92A35 35 0 0 1 110.12 27.08Z"},castor:{vb:"70 9 104 104",d:"M71 60a51 51 0 1 0 102 0a51 51 0 1 0 -102 0ZM85 60a37 37 0 1 0 74 0a37 37 0 1 0 -74 0ZM113.12 30.3A46 46 0 0 1 113.12 89.7A31 31 0 0 1 113.12 30.3Z"}};
function mark(n,st,px){const m=MARK[n];return m?`<svg class="mk ${n} ${st||''}" viewBox="${m.vb}" width="${px}" height="${px}" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="${m.d}"/></svg>`:''}

// ---- Reading the status -------------------------------------------------------------------
const B=n=>(ST&&ST.boxes&&ST.boxes[n])||{down:true,error:'no answer yet'};
const PM=()=>(ST&&ST.prom)||{};
const PB=n=>((PM().box||{})[n])||{};
const isUp=n=>!B(n).down;
const uptime=n=>B(n).uptime??(PB(n).boot&&ST?ST.time-PB(n).boot:null);
function portUp(n,p){const b=B(n);return !b.down&&!!(b.ports&&b.ports[p])}
// Cluster mode stops a box's own model server on purpose, also while it starts and stops: not a fault then.
// Any other time, or with an engine test on the box, a stopped one is.
function lent(n){const b=B(n);return !b.down&&!b.llm&&!ETEST(n)&&!!(b.cluster||['starting','stopping'].includes((b.cluster_mode||{}).state))}
const lentTarget=t=>t.job==='llama-swap'&&BOXES.some(n=>t.instance===n+':8080'&&lent(n));
function gpu(n){const b=B(n),p=PB(n);return {used:b.gpu_used??p.gpu_used,total:b.gpu_total??p.gpu_limit}}
// host/memory.py's readings for a box: GPU memory per model and other GPU user, RAM per container.
// Older than two minutes (the timer stopped, or the box is down): none, rather than stale numbers.
function MEM(n){const p=PB(n);return p.mem_age!=null&&p.mem_age<120?{g:p.gmem||{},o:p.gother||{},c:p.cmem||{}}:{g:{},o:{},c:{}}}

// Where every page and API lives. [name, what, box, port, path, login, flags]
const EP=[
 ['Chat','Open WebUI: chat, web search, documents, voice, images, video','pollux',3000,'/','login'],
 ['Gateway API','OpenAI- and Anthropic-compatible; one key per app (make key APP=name)','pollux',4000,'/v1','key',{nolink:1}],
 ['Gateway admin','LiteLLM: keys, spend and request logs','pollux',4000,'/ui','login'],
 ['Grafana','Dashboards over 90 days, email alerts','pollux',3001,'/d/binarystar','login'],
 ['llama-swap','pollux\'s model server; its page shows what is loaded and the logs','pollux',8080,'/ui','none'],
 ['llama-swap','castor\'s model server','castor',8080,'/ui','none'],
 ['Cluster mode','One huge model across both boxes, while switched on','castor',8081,'/','none',{optional:1}],
 ['Models page','The library on the NAS and both boxes; paste a Hugging Face link to download','pollux',8090,'/models/','login',{via:1}],
 ['Models page','The same page, served by castor\'s hub','castor',8090,'/models/','login',{via:1}],
 ['Prometheus','Raw metrics behind Grafana, kept 90 days','pollux',9090,'/','none'],
 ['Hub MCP','lab_status and list_models tools for the chat page; answers the box\'s containers only','pollux',80,'/mcp','none',{nolink:1,hub:1}],
 ['NAS','Synology DSM; models in /volume1/models, nightly backups','nas',5000,'/','login'],
 ['Tailscale','Machines, keys, SSH','ext','https://login.tailscale.com/admin/machines','','login'],
 ['Hugging Face','Tokens and gated-model licenses for the boxes\' account','ext','https://huggingface.co/settings/tokens','','login']];
function epUrl(e){if(e[2]==='ext')return e[3];
 if((e[6]||{}).via)return `http://${host(e[2])}${e[4]}`;   // through the hub: port 80, the hub's sign-in
 const b=B(e[2]);if(e[3]===3000&&b.chat_https)return b.chat_https+e[4];   // the microphone works only on HTTPS
 if(e[2]==='nas'){return ST&&ST.nas_host?`http://${ST.nas_host}:5000/`:''}
 let h=host(e[2]);if(TAILNET_ONLY.includes(e[3])&&h.endsWith('.local'))h=e[2];
 return `http://${h}${e[3]===80?'':':'+e[3]}${e[4]}`}
function epState(e){if(e[2]==='ext')return 'ext';if(e[2]==='nas')return ST.nas==null?'ext':ST.nas?'up':'down';
 if(!isUp(e[2]))return 'down';if((e[6]||{}).hub)return 'up';return portUp(e[2],e[3])?'up':(e[6]||{}).optional||e[3]===8080&&lent(e[2])?'off':'down'}
const epReach=e=>e[2]==='ext'?'internet':(e[6]||{}).hub?'the box\'s containers':e[2]==='nas'?'home network':TAILNET_ONLY.includes(e[3])&&!(e[6]||{}).via?'tailscale · link':'home network · tailscale';

// ---- What needs attention ------------------------------------------------------------------
// Each issue names the view with its detail (pg), and links there from the other views.
function issues(){const out=[],add=(sev,text,pg='status')=>out.push({sev,text,pg}),pm=PM();
 for(const n of BOXES){const b=B(n);
  if(b.down){add('crit',`${n} is not answering`);continue}
  for(const p of (b.assistant||{}).people||[])if(p.uses&&p.check&&!p.check.ok)add('bad',`${p.name||'an account'}: the Assistant's check failed · ${p.check.failed.map(f=>f.name).join(', ')}`,'assistant');
  for(const p of (b.assistant||{}).people||[])if(p.gmail.connected&&p.gmail.error)add('warn',`${p.name||'an account'}: Google refused its Gmail · Connect again in their Settings`,'assistant');
  if(!b.llm&&!lent(n))add('crit',`${n}: model server down${ETEST(n)?' · an engine test has the box':STRIX(n)?' · strix-halo-engine has the box':''}`);
  const g=gpu(n);if(g.total&&g.used/g.total>.97)add('warn',`${n}: GPU memory ${Math.round(100*g.used/g.total)}% full`);
  if(b.disk_size&&b.disk_free/b.disk_size<.08)add('warn',`${n}: drive ${Math.round(100*(1-b.disk_free/b.disk_size))}% full`);
  const u=b.updates;if(u){if(u.critical)add('crit',`${n}: ${cnt(u.critical,'critical vulnerability','critical vulnerabilities')} with a fix`,'upkeep');
   if(u.security)add('warn',`${n}: ${cnt(u.security,'security update')} waiting`,'upkeep');if(u.reboot)add('info',`${n}: reboot needed`,'upkeep');
   if(u.checked&&ST.time-u.checked>3*3600)add('warn',`${n}: update check last ran ${ago(ST.time-u.checked)} ago`,'upkeep')}
  const q=PB(n).queued;if(q)add('info',`${n}: ${cnt(q,'request')} queued`);
  const ea=PB(n).exporter_age;if(ea!=null&&ea>300)add('warn',`${n}: exporter silent for ${ago(ea)}`)}
 for(const n of BOXES){if(B(n).down)continue;const ct=CT(n);if(!ct)continue;   // containers (drawContainers)
  for(const [k,c] of Object.entries(ct)){const bad=ctBad(c);if(bad)add(bad[0],`${n}: ${k} ${bad[1]}`,'containers')}}
 for(const n of BOXES){const a=PB(n).mem_age;if(a!=null&&a>300&&!B(n).down)add('warn',`${n}: container readings ${ago(a)} old · make memory`,'containers')}
 for(const e of EP){const s=epState(e);if(s==='down'&&!(e[2]!=='nas'&&!isUp(e[2])))add(e[2]==='nas'?'warn':'crit',`${e[0]}${e[2]==='castor'||e[2]==='pollux'?' on '+e[2]:''} is down`,'connect')}
 for(const n of BOXES){const v=B(n).vpn;if(!v||B(n).down||VPNP)continue;   // the chat tools' VPN (vpnRow)
  if(v.want==='off')add('warn','VPN off: web search, page reading and code use the home connection');
  else if(v.up<v.tunnels.length)add('crit','VPN down: '+v.tunnels.filter(t=>!(t.status==='running'&&t.ip)).map(t=>t.tool).join(', ')+' stopped')}
 if(!pm.ok)add('warn','Prometheus not answering: live numbers are stale');
 else{for(const t of pm.targets||[])if(!t.up&&t.job!=='cluster'&&!lentTarget(t))add('warn',`Prometheus can't scrape ${t.instance}`);
  const bt=(pm.backup||{}).ts;if(bt&&ST.time-bt>36*3600)add('warn',`last backup ${ago(ST.time-bt)} ago`,'upkeep')}
 const order={crit:0,warn:1,info:2};return out.sort((a,b)=>order[a.sev]-order[b.sev])}
function drawAttention(){const is=issues(),real=is.filter(i=>i.sev!=='info'),crit=is.some(i=>i.sev==='crit');
 const v=$('verdict'),cls='verdict'+(crit?' bad':'');if(v.className!==cls)v.className=cls;
 setText('verdict-t',real.length?cnt(real.length,'issue'):'All clear');
 put('attn',`<span class="lbl">Attention</span>`+(is.length?is.map(i=>i.pg!==PAGE?`<a class="flag ${i.sev}" href="${PATH[i.pg]}" data-nav="${i.pg}" title="${esc(NAME[i.pg])}">${esc(i.text)} →</a>`
  :`<span class="flag ${i.sev}">${esc(i.text)}</span>`).join(''):
  `<span class="flag ok">nothing needs you · both boxes, every endpoint and the backups are fine</span>`));
 // each page's tab carries the mark of its worst Attention item
 const worst={};for(const i of is)if(i.sev==='crit'||i.sev==='warn'&&worst[i.pg]!=='crit')worst[i.pg]=i.sev;
 document.querySelectorAll('.bar .pgs [data-nav]').forEach(a=>{const s=worst[a.dataset.nav];if((a.dataset.sev||'')!==(s||''))s?a.dataset.sev=s:delete a.dataset.sev})}

// ---- Sparklines: thin lines on one shared scale, no fill ------------------------------------
function spark(lines,w,h,max){const all=lines.flatMap(([,v])=>v||[]).filter(x=>x!=null);
 if(!all.length)return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path class="none" d="M0 ${h-1}H${w}"/></svg>`;
 const top=Math.max(max||0,...all)||1;let out=`<path class="base" d="M0 ${h-.5}H${w}"/>`;
 for(const [cls,v] of lines){if(!v||!v.length)continue;const dx=w/(v.length-1);let d='',pen=false;
  v.forEach((y,i)=>{if(y==null){pen=false;return}d+=(pen?'L':'M')+(i*dx).toFixed(1)+' '+(h-1-(h-3)*y/top).toFixed(1);pen=true});
  out+=`<path class="${cls}" d="${d}"/>`}
 return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${out}</svg>`}
const SER=k=>((PM().series||{})[k])||{};

// ---- Readouts ------------------------------------------------------------------------------
function drawKpis(){const pm=PM();
 const eps=EP.filter(e=>e[2]!=='ext'&&!(e[6]||{}).optional&&!(e[2]==='nas'&&ST.nas==null)&&epState(e)!=='off'),upN=eps.filter(e=>epState(e)==='up').length;
 const sum=k=>BOXES.reduce((a,n)=>a+(PB(n)[k]||0),0),gen=BOXES.reduce((a,n)=>a+nowTps(n),0),t24=sum('tok24h'),nopen=n=>OPEN(n)?OPEN(n).length:PB(n).inflight||0,infl=BOXES.reduce((a,n)=>a+nopen(n),0),qd=sum('queued'),W=sum('gpu_watts'),bk=pm.backup||{};
 const t24s=t24>=1e6?(t24/1e6).toFixed(2)+'M':t24>=1e3?(t24/1e3).toFixed(1)+'k':Math.round(t24)+'';
 const tg=(pm.targets||[]).filter(t=>!lentTarget(t)),cap=t=>`<div class="cap mute" style="height:30px;display:flex;align-items:flex-end">${t}</div>`;
 const duo=n=>{const g=gpu(n),p=pct(g.used,g.total);return `<div class="duo cap"><span>${n}</span>${meter(p,'thin')}<span class="r">${g.used!=null?Math.round(g.used/GiB):'—'}/${g.total?Math.round(g.total/GiB):'—'}</span></div>`};
 const used=BOXES.reduce((a,n)=>a+(gpu(n).used||0),0),tot=BOXES.reduce((a,n)=>a+(gpu(n).total||0),0);
 const old=bk.ts&&ST.time-bk.ts>36*3600,ba=bk.ts?ago(ST.time-bk.ts).split(' '):null;
 const cells=[
  ['Endpoints up',`<div class="num${upN<eps.length?' red':''}">${upN}<small>/ ${eps.length}</small></div>`,`${BOXES.filter(isUp).length} of 2 boxes${ST.nas==null?'':' · NAS '+(ST.nas?'up':'down')}`,
   cap(pm.ok?`${tg.filter(t=>t.up).length}/${tg.length} scrape targets up`:'prometheus not answering')],
  ['Writing now',`<div class="num">${tps(gen)}<small>tok/s</small></div>`,`${t24s} tokens in 24 h`,spark(BOXES.map(n=>[n,SER('gen')[n]]),200,30)],
  ['Requests',`<div class="num">${infl}<small>running</small></div>`,((wn,rn)=>wn?`${fmtN(wn)} tokens written · ${qd} queued`:rn?`${fmtN(rn)} prompt tokens read · ${qd} queued`:`${qd} queued`)(BOXES.reduce((a,n)=>a+(writtenBox(n)||0),0),BOXES.reduce((a,n)=>a+((readBox(n)||{}).read||0),0)),cap(BOXES.map(n=>`${n} ${nopen(n)}`).join(' · '))],
  ['GPU memory',`<div class="num">${tot?Math.round(used/GiB):'—'}<small>/ ${tot?Math.round(tot/GiB):'—'} GiB</small></div>`,tot?gib(tot-used)+' free':'—',`<div style="display:grid;gap:4px;align-content:end;height:30px">${duo('pollux')}${duo('castor')}</div>`],
  ['GPU power',`<div class="num">${Math.round(W)}<small>W</small></div>`,costAll()||BOXES.map(n=>`${n} ${PB(n).gpu_temp!=null?Math.round(PB(n).gpu_temp)+' °C':'—'}`).join(' · '),spark(BOXES.map(n=>[n,SER('watts')[n]]),200,30)],
  ['Last backup',`<div class="num${old?' red':''}">${ba?`${ba[0]}<small>${ba[1]} ago</small>`:'—'}</div>`,bk.ts?`${gb(bk.bytes)} to the NAS`:'none recorded yet',cap('nightly · keeps 14')]];
 put('kpis',cells.map(([k,v,s,viz])=>`<div class="cell"><div class="cap ink">${k}</div>${v}<div class="sub m">${s}</div><div class="viz">${viz}</div></div>`).join(''))}

// ---- How it connects -----------------------------------------------------------------------
// One lane per box. In each, its Docker networks (dashed outlines) and the containers on them; the
// host network holds what runs with the box's own ports. Clients come in from the left, over the
// home network or Tailscale. The chat tools (search, page reading, code) run inside their own
// network, which sends out through one of the four Gluetun tunnels (the vpn-link network) and leaves
// home at the top, through NordVPN, or, for the sites on the private exit's list, through the owner's
// own WireGuard server (tunnel-private, the Tunnels box's last row). The assistant's Gmail and web push leave on the left, over the
// home line. Pictures, music and video skip LiteLLM: Open WebUI and the videos container ask pollux's
// llama-swap directly. Every node has a wide place (x, y,
// w, h) and a narrow one (nx: below 980 px, one 400-wide column), and keeps its id in both, so
// drawDiagram updates either drawing.
const NARROW=matchMedia('(max-width:980px)');
const WIDE=matchMedia('(min-width:1800px)');     // a large screen: the containers in two halves
const LP=84,LC=812,NP=100,NC=1778;   // the top of pollux's and castor's lane: wide, narrow
const N=[
 {id:'browser',x:16,y:LP+66,w:150,h:56,nx:[22,0,170,56],t:'Browser',s:'chat · hub · grafana',ext:1},
 {id:'apps',x:16,y:LP+146,w:150,h:56,nx:[208,0,170,56],t:'Apps and agents',s:'api · own key each',ext:1},
 {id:'nas',x:16,y:LP+688,w:150,h:52,nx:[208,NC+734,170,52],t:'NAS',s:'models · backups',ext:1},
 {id:'privexit',x:776,y:12,w:224,h:52,nx:[208,NC+794,170,52],t:'Private exit → the web',s:'your own wireguard server',nt:'Private exit',ns:'your server → web',ext:1},
 {id:'nordvpn',x:1010,y:12,w:160,h:52,nx:[22,NC+734,170,52],t:'NordVPN → the web',s:'a city per tunnel',nt:'NordVPN',ns:'wireguard → the web',ext:1},
 {id:'google',x:16,y:LP+324,w:150,h:52,nx:[22,NC+794,170,52],t:'Gmail · web push',s:'over the home line',ext:1},
 // pollux: the gateway network
 {id:'owui',x:248,y:LP+66,w:170,h:56,nx:[22,NP+66,170,56],t:'Open WebUI',s:':3000 · chat page',box:'pollux',port:3000,ep:0,ct:['open-webui']},
 {id:'litellm',x:248,y:LP+146,w:170,h:56,nx:[208,NP+66,170,56],t:'LiteLLM',s:':4000 · keys · logs',box:'pollux',port:4000,ep:2,ct:['litellm']},
 {id:'postgres',x:248,y:LP+226,w:120,h:52,nx:[208,NP+134,170,48],t:'Postgres',s:'keys · usage',box:'pollux',ct:['litellm-db']},
 {id:'vpn-search',x:470,y:LP+66,w:420,h:50,nx:[22,NP+194,356,50],t:'vpn-search',box:'pollux',tunnel:'search',tools:['searxng'],ct:['vpn-search','searxng']},
 {id:'vpn-read',x:470,y:LP+124,w:420,h:50,nx:[22,NP+252,356,50],t:'vpn-read',box:'pollux',tunnel:'page reading',tools:['playwright'],ct:['vpn-read','playwright']},
 {id:'vpn-code',x:470,y:LP+182,w:420,h:50,nx:[22,NP+310,356,50],t:'vpn-code',box:'pollux',tunnel:'code',tools:['jupyter','open-terminal'],ct:['vpn-code','jupyter','open-terminal']},
 {id:'docling',x:470,y:LP+256,w:99,h:48,nx:[22,NP+372,170,48],t:'Docling',s:'reads files',box:'pollux',ct:['docling']},
 {id:'kokoro',x:577,y:LP+256,w:99,h:48,nx:[208,NP+372,170,48],t:'Voice',s:'stt · kokoro',box:'pollux',ct:['kokoro','stt']},
 {id:'videos',x:684,y:LP+256,w:99,h:48,nx:[22,NP+428,170,48],t:'Videos',s:'makes video',box:'pollux',ct:['videos']},
 {id:'resolver',x:791,y:LP+256,w:99,h:48,nx:[208,NP+428,170,48],t:'Resolver',s:'dns → tunnel',box:'pollux',ct:['resolver']},
 {id:'assistant',x:248,y:LP+326,w:140,h:48,nx:[208,NP+484,170,48],t:'Assistant',s:'mail · push',box:'pollux',ct:['assistant']},
 {id:'approvals',x:470,y:LP+326,w:130,h:48,nx:[22,NP+484,170,48],t:'Approvals',s:'judges tool use',box:'pollux',ct:['approvals']},
 // pollux: the four Gluetun tunnels and the private exit's, on their own internal network (vpn-link)
 {id:'tunnels',x:920,y:LP+66,w:250,h:164,nx:[22,NP+580,356,152],t:'Tunnels',s:'',box:'pollux',gl:1,ct:['tunnel-1','tunnel-2','tunnel-3','tunnel-4']},
 // pollux: the model server
 {id:'swap-pollux',x:248,y:LP+422,w:170,h:150,nx:[22,NP+900,356,150],t:'llama-swap',s:':8080 · loads on demand',box:'pollux',port:8080,ep:4,swap:'pollux',ct:['llm']},
 {id:'ctl-pollux',x:470,y:LP+422,w:170,h:52,nx:[22,NP+1062,170,66],t:'halogen-ctl',s:'has the docker socket',ns:'docker socket',box:'pollux',ct:['halogen-ctl']},
 {id:'eng-pollux',x:470,y:LP+486,w:170,h:86,nx:[208,NP+1062,170,66],t:'Halogen · ComfyUI',s:'one container per model',ns:'one per model',box:'pollux',engine:1},
 // pollux: monitoring, and the host network
 {id:'prom',x:248,y:LP+624,w:170,h:52,nx:[22,NP+1410,170,52],t:'Prometheus',s:':9090 · scrapes both',box:'pollux',port:9090,ep:9,ct:['prometheus']},
 {id:'graf',x:470,y:LP+624,w:170,h:52,nx:[208,NP+1410,170,52],t:'Grafana',s:':3001 · email alerts',box:'pollux',port:3001,ep:3,ct:['grafana']},
 {id:'hub-pollux',x:680,y:LP+624,w:118,h:52,nx:[22,NP+1502,170,52],t:'Hub',s:':80 · lab tools',box:'pollux',hub:1,ct:['hub']},
 {id:'fetch-pollux',x:802,y:LP+624,w:118,h:52,nx:[208,NP+1502,170,52],t:'Models page',s:':8090 · hf↔nas',box:'pollux',port:8090,ep:7,ct:['fetcher']},
 {id:'exp-pollux',x:924,y:LP+624,w:118,h:52,nx:[22,NP+1566,170,52],t:'Exporters',s:':9100 metrics',box:'pollux',ct:['node-exporter','bstar-exporter','bstar-nas-exporter']},
 {id:'backup',x:1046,y:LP+624,w:118,h:52,nx:[208,NP+1566,170,52],t:'Backups',s:'nightly → nas',backup:1},
 // castor
 {id:'swap-castor',x:248,y:LC+66,w:170,h:150,nx:[22,NC+66,356,150],t:'llama-swap',s:':8080 · as memory allows',box:'castor',port:8080,ep:5,swap:'castor',ct:['llm']},
 {id:'ctl-castor',x:470,y:LC+66,w:170,h:52,nx:[22,NC+228,170,66],t:'halogen-ctl',s:'has the docker socket',ns:'docker socket',box:'castor',ct:['halogen-ctl']},
 {id:'eng-castor',x:470,y:LC+130,w:170,h:86,nx:[208,NC+228,170,66],t:'Halogen engine',s:'one container per model',ns:'one per model',box:'castor',engine:1},
 {id:'cluster',x:248,y:LC+272,w:170,h:52,nx:[208,NC+576,170,52],t:'Cluster mode',s:':8081 · when needed',box:'castor',port:8081,ep:6,optional:1,ct:['binarystar-cluster']},
 {id:'hub-castor',x:470,y:LC+272,w:118,h:52,nx:[22,NC+576,170,52],t:'Hub',s:':80 · status',box:'castor',hub:1,ct:['hub']},
 {id:'fetch-castor',x:594,y:LC+272,w:118,h:52,nx:[22,NC+640,170,52],t:'Models page',s:':8090 · hf↔nas',box:'castor',port:8090,ep:8,ct:['fetcher']},
 {id:'exp-castor',x:718,y:LC+272,w:118,h:52,nx:[208,NC+640,170,52],t:'Exporters',s:':9100 metrics',box:'castor',ct:['node-exporter','bstar-exporter','bstar-nas-exporter']}];
// The networks: [label, wide x y w h, narrow x y w h]
const NETS=[
 ['docker network · gateway · 10.77.10.0/24',[232,LP+42,672,344],[10,NP+42,380,502]],
 ['vpn-link',[912,LP+42,258,200],[10,NP+556,380,188]],
 ['docker network · llm',[232,LP+398,938,188],[10,NP+876,380,496]],
 ['docker network · ops',[232,LP+600,424,86],[10,NP+1386,380,86]],
 ['host network',[664,LP+600,506,86],[10,NP+1478,380,152]],
 ['docker network · llm',[232,LC+42,938,188],[10,NC+42,380,496]],
 ['host network',[232,LC+248,614,88],[10,NC+552,380,152]]];
const TUN=['vpn-search','vpn-read','vpn-code'],HELP=['docling','kokoro','videos','resolver'];
const GLX=[1040,1066,1092,1118],PXX=990;   // where each tunnel's line leaves the Tunnels box for NordVPN, and the private exit's (wide)
// A box's version: what host/updates.py learns each hour from the service itself (README, "Versions"),
// written short: no "v" before a dotted number, SearXNG's date without its commit.
const VER=s=>String(s||'').replace(/^1\.1\.1-dev /,'').replace(/^v(?=\d+\.)/,'').replace(/^(\d{4}\.\d+\.\d+)-\w+$/,'$1');
const verOf=n=>{const p=PB(n.box),vs=p.versions||{},ct=p.ct||{};
 if(n.swap)return VER(vs['llama-swap']);if(n.engine)return VER(vs.halogen);if(n.id==='cluster'){const t=ETEST('castor')?'':STRIX('castor');return t?(STRIXN('castor')==='StrixFold'?'fold ':'strix ')+t:VER(vs['llama.cpp'])}
 return VER(((n.ct&&ct[n.ct[0]])||{}).version)};   // its own container's: a tunnel's tools have theirs
function setVer(id,t){const el=$(id),bg=$(id+'-bg');if(!el||el.textContent===t)return;el.textContent=t;if(!bg)return;
 const b=t?el.getBBox():{x:0,y:0,width:0,height:0};bg.setAttribute('x',b.x-3);bg.setAttribute('y',b.y);bg.setAttribute('width',b.width&&b.width+6);bg.setAttribute('height',b.height)}
const E=[ // [id, wide path, narrow path (none: wide only), kind, what moves it (flows below)]
 ['browser-owui',`M166 ${LP+94}H246`,`M107 56V${NP+64}`,'req','owui'],
 ['apps-litellm',`M166 ${LP+174}H246`,`M293 56V${NP+64}`,'req','apps'],
 ['owui-litellm',`M333 ${LP+122}V${LP+144}`,`M192 ${NP+94}H206`,'req','owui-llm'],
 ['litellm-db',`M308 ${LP+202}V${LP+224}`,`M293 ${NP+122}V${NP+132}`,'req','db'],
 ['owui-tools',`M418 ${LP+94}H452V${LP+244}H840.5`,null,'bus','tools'],
 ...[91,149,207].map((d,i)=>['owui-t'+i,`M452 ${LP+d}H468`,null,'req',TUN[i]]),
 ...[519.5,626.5,733.5,840.5].map((x,i)=>['owui-h'+i,`M${x} ${LP+244}V${LP+254}`,null,'req',HELP[i]]),
 // each tool's network into the tunnels (whichever carries it now), each tunnel out to NordVPN, and
 // the private exit's out to the owner's server
 ...[91,149,207].map((d,i)=>['vpn-out'+i,`M890 ${LP+d}H918`,null,'req',TUN[i]]),
 ...GLX.map((x,i)=>['tun-out'+i,`M${x} ${LP+66}V66`,null,'req','tunnel-'+(i+1)]),
 ['tun-outp',`M${PXX} ${LP+66}V66`,null,'req','tunnel-private'],
 // the assistant: Open WebUI's tool calls in, its mail and pushes out on the left, the watcher's
 // sorting through LiteLLM; approvals: Open WebUI asks it whether a tool call may run
 ['owui-tools2',`M452 ${LP+244}V${LP+358}`,null,'bus','tools2'],
 ['owui-appr',`M452 ${LP+358}H468`,null,'req','approvals'],
 ['asst-out',`M248 ${LP+350}H168`,null,'req','assistant'],
 ['asst-llm',`M380 ${LP+326}V${LP+204}`,null,'req','asst-llm'],
 // pictures, music and video: straight to pollux's llama-swap, not through LiteLLM
 ['owui-direct',`M452 ${LP+358}V${LP+432}H420`,null,'req','direct'],
 ['p-swap-ctl',`M418 ${LP+448}H468`,`M107 ${NP+1050}V${NP+1060}`,'req','pollux:start'],
 ['p-swap-eng',`M418 ${LP+529}H468`,`M293 ${NP+1050}V${NP+1060}`,'req','pollux:eng'],
 ['p-ctl-eng',`M555 ${LP+474}V${LP+484}`,`M192 ${NP+1095}H206`,'req','pollux:start'],
 ['c-swap-ctl',`M418 ${LC+92}H468`,`M107 ${NC+216}V${NC+226}`,'req','castor:start'],
 ['c-swap-eng',`M418 ${LC+173}H468`,`M293 ${NC+216}V${NC+226}`,'req','castor:eng'],
 ['c-ctl-eng',`M555 ${LC+118}V${LC+128}`,`M192 ${NC+261}H206`,'req','castor:start'],
 ['prom-pollux',`M333 ${LP+624}V${LP+574}`,null,'scrape'],
 ['prom-castor',`M300 ${LP+676}V${LC+64}`,null,'scrape'],
 ['graf-prom',`M470 ${LP+650}H420`,`M208 ${NP+1436}H194`,'scrape'],
 ['litellm-out',`M400 ${LP+202}V${LP+392}`,`M378 ${NP+108}H386V${NP+975}`,'bus','models'],
 ['litellm-pollux',`M400 ${LP+392}V${LP+420}`,`M386 ${NP+975}H380`,'req','pollux'],
 // over: drawn last, on a paper-coloured underlay, so the lines it crosses pass under it
 ['owui-asst',`M452 ${LP+340}H390`,null,'req over','owui-asst'],
 ['litellm-castor',`M400 ${LP+392}H436V${LC+150}H420`,`M386 ${NP+975}V${NC+141}H380`,'req over','castor'],
 ['litellm-cluster',`M436 ${LC+150}V${LC+298}H420`,`M386 ${NC+141}V${NC+602}H380`,'req over','cluster']];
// What leaves home, and how (the panel beside the tunnels): wide lines, narrow lines.
const OUT=[['Each tool leaves by a tunnel; every','1–3 h the spare takes one over,','and listed sites the private exit.','A tunnel down stops its tool: no','fallback. Mail and push: home line.'],
 ['Each tool leaves by a tunnel; every 1–3 h the','spare takes one over, and listed sites take the','private exit. A tunnel down stops its tool: no','fallback. Mail and push use the home line.']];
// The one-column diagram is for narrow screens, but not in full screen, which shows the wide one.
let FULL=false;const NAR=()=>NARROW.matches&&!FULL;
const pos=n=>{if(!NAR())return n;const [x,y,w,h]=n.nx;return {...n,x,y,w,h,t:n.nt||n.t,s:n.ns||n.s}};
// The In memory panel beside (wide) or under (narrow) each llama-swap: x, y, width, and the most rows it lists.
const memBox=box=>{const sw=pos(N.find(n=>n.swap===box));return NAR()?{X:22,Y:sw.y+240,W:356,max:5,two:1}:{X:656,Y:sw.y,W:514,max:5}};
// The model containers halogen-ctl started: halogen-<model> (Halogen, Gufo) and comfyui-<model> (ComfyUI).
const ENG=box=>Object.entries(CT(box)||{}).filter(([k,c])=>/^(halogen|comfyui)-/.test(k)&&!/^halogen-(ctl|quant)/.test(k)&&c.state==='running').map(([k])=>k.replace(/^(halogen|comfyui)-/,''));
// strix-halo-engine, DeepSeek's two-box engine: the tag (its commit) of the image it runs from on this box, or
// ''. Read from the containers, so it shows when it was started by hand too, not only by the Cluster row.
const STRIX=box=>{const c=Object.values(CT(box)||{}).find(c=>c.state==='running'&&/(^|\/)strix(fold)?:/.test(c.image||'')),m=B(box).cluster_mode||{};
 return c?c.image.split(':').pop():m.model==='deepseek'&&m.state!=='off'?m.engine||'':''};
// An engine test: that engine in a container cluster/ didn't start (it names its halves binarystar-cluster and
// binarystar-rpc). It holds the box, but it isn't cluster mode: nothing answers on :8081. '' or the engine's tag.
const ETEST=box=>{const e=Object.entries(CT(box)||{}).filter(([,c])=>c.state==='running'&&/(^|\/)strix(fold)?:/.test(c.image||''));
 return e.length&&!e.some(([k])=>k==='binarystar-cluster'||k==='binarystar-rpc')?STRIX(box):''};
// Which of the two engines that is.
const STRIXN=box=>{const c=Object.values(CT(box)||{}).find(c=>c.state==='running'&&/(^|\/)strix(fold)?:/.test(c.image||''));
 return c?/strixfold:/.test(c.image)?'StrixFold':'strix-halo-engine':(B(box).cluster_mode||{}).engine_name||'strix-halo-engine'};
function ctUp(box,k){const c=CT(box);if(!c)return true;const x=c[k];return !!x&&x.state==='running'&&x.health!=='unhealthy'}
function nodeState(n){if(n.ext)return 'ext';
 if(n.backup){const t=(PM().backup||{}).ts;return !t?'off':ST.time-t<36*3600?'up':'down'}
 if(!isUp(n.box))return 'down';if(n.hub)return 'up';
 if(n.swap)return B(n.box).llm?'up':B(n.box).cluster||STRIX(n.box)?'off':'down';
 if(n.tunnel){const v=B(n.box).vpn;if(!v||v.want==='off')return 'off';const t=v.tunnels.find(t=>t.name===n.id);return t&&t.status==='running'&&t.ip?'up':'down'}
 if(n.gl){const v=B(n.box).vpn;if(!v||v.want==='off')return 'off';return n.ct.every(k=>ctUp(n.box,k))&&v.up===v.tunnels.length?'up':'down'}
 if(n.engine)return ENG(n.box).length?'up':'idle';
 if(n.port)return portUp(n.box,n.port)?'up':n.optional?'off':'down';
 return n.ct.every(k=>ctUp(n.box,k))?'up':'down'}
function nodeUrl(n){if(n.ep!=null)return epUrl(EP[n.ep]);if(n.hub)return `http://${host(n.box)}/`;return ''}
function drawDiagramOnce(){const nar=NAR();for(const k in FIT)delete FIT[k];   // its texts are new
 const node=n0=>{const n=pos(n0),u=nodeUrl(n),R=n.x+n.w;let tools='';
  if(n.tools){let r=R-30;tools=n.tools.slice().reverse().map(k=>{const w=Math.round(k.length*6.7+24);r-=w;const g=`<g class="tool" id="tool-${k}"><rect x="${r+.5}" y="${n.y+10.5}" width="${w}" height="29"/><text x="${r+w/2}" y="${n.y+29}" text-anchor="middle">${k}</text><rect class="verbg" id="ver-tool-${k}-bg" width="0" height="0"/><text class="ver" id="ver-tool-${k}" x="${r+w-5}" y="${n.y+14}" text-anchor="end"></text></g>`;r-=8;return g}).join('')}
  const inner=`<g class="n" id="n-${n.id}" data-st="${nodeState(n)}"><title id="tt-${n.id}">${esc(n.t)}${u?' · '+esc(u):''}</title>
  <rect class="box" x="${n.x+.5}" y="${n.y+.5}" width="${n.w}" height="${n.h}"/><rect class="st" x="${R-16}" y="${n.y+12}" width="7" height="7"/>
  <text class="t" x="${n.x+14}" y="${n.y+23}">${esc(n.t)}</text><text class="s" id="s-${n.id}" x="${n.x+14}" y="${n.y+40}">${esc(n.s||'')}</text>${tools}
  ${n.engine?`<text class="lv" id="lv-${n.id}" x="${n.x+14}" y="${n.y+58}"></text>`:''}
  ${n.gl?[1,2,3,4,'p'].map((i,j)=>{const y=n.y+(nar?40:42)+(j+1)*(nar?20:22);return `<g class="tun" id="tun-${i}"><rect class="tsq" x="${n.x+14.5}" y="${y-8.5}" width="7" height="7"/><text class="tnm" x="${n.x+30}" y="${y}">${i==='p'?'private':'tunnel-'+i}</text><text class="tus" id="tus-${i}" x="${n.x+96}" y="${y}"></text></g>`}).join(''):''}
  ${n.ct&&n.w>=150&&!n.tools?`<text class="ram" id="ram-${n.id}" x="${R-24}" y="${n.y+23}" text-anchor="end"></text>`:''}
  ${n.swap?`<g id="dsw-${n.swap}"></g>`:''}${n.ct||n.swap||n.engine||n.id==='cluster'?`<rect class="verbg" id="ver-${n.id}-bg" width="0" height="0"/><text class="ver" id="ver-${n.id}" x="${R-8}" y="${n.y+3.5}" text-anchor="end"></text>`:''}</g>`;return u?`<a href="${esc(u)}" target="_blank" rel="noopener">${inner}</a>`:inner};
 const mem=box=>{const m=memBox(box);return `<g><rect x="${m.X+.5}" y="${m.Y+.5}" width="${m.W}" height="${m.two?40+m.max*36:150}" fill="var(--paper)" stroke="var(--ink)"/><g id="dmem-${box}"></g></g>`};
 const nets=NETS.map(([l,w,nw])=>{const [x,y,ww,h]=nar?nw:w;return `<rect class="net" x="${x+.5}" y="${y+.5}" width="${ww}" height="${h}"/><text class="netl halo" x="${x+12}" y="${y+13}">${l}</text>`}).join('');
 const out=(X,Y,W,lines,step)=>`<rect x="${X+.5}" y="${Y+.5}" width="${W}" height="${54+(lines.length-1)*step+16}" fill="var(--paper)" stroke="var(--ink)"/>
  <text class="mh" x="${X+16}" y="${Y+23}">Leaving home</text><line class="rule" x1="${X}" y1="${Y+34.5}" x2="${X+W}" y2="${Y+34.5}"/>
  ${lines.map((l,i)=>`<text class="meng" x="${X+16}" y="${Y+54+i*step}">${esc(l)}</text>`).join('')}`;
 const edges=E.filter(e=>nar?e[2]:1).sort((a,b)=>/over/.test(a[3])-/over/.test(b[3]))
  .map(([id,w,nw,k])=>(/over/.test(k)?`<path class="eu" d="${nar?nw:w}"/>`:'')+`<path class="e ${k}" id="e-${id}" d="${nar?nw:w}"/>`).join('');
 const defs=`<defs><marker id="arw" viewBox="0 0 8 8" refX="7.5" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--ink)"/></marker>
  <marker id="arwm" viewBox="0 0 8 8" refX="7.5" refY="4" markerWidth="6" markerHeight="6" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--mute)"/></marker>
  <!-- a busy line's head: the same size whatever the line's width (userSpaceOnUse), and its tip 2.5 past the line's end, so the 2.5-wide line ends inside it -->
  <marker id="arwo" viewBox="0 0 8 8" refX="5.5" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--ink)"/></marker>
  <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="var(--paper)"/><line x1="0" y1="0" x2="0" y2="6" stroke="var(--hair)" stroke-width="2"/></pattern></defs>`;
 const legend=[['<path class="e req" d="M0 4H34"/>','request'],['<path class="e scrape" d="M0 4H34"/>','metrics scrape'],['<path class="e on" d="M0 4H34" style="animation:none"/>','traffic now'],
  ['<rect class="net" x="0.5" y="-3.5" width="34" height="14"/>','docker network'],
  ['<rect x="0.5" y="-3.5" width="34" height="14" fill="url(#hatch)" stroke="var(--mute)"/>','switched off'],['<rect x="0.5" y="-3.5" width="34" height="14" fill="none" stroke="var(--ink)" stroke-dasharray="3 3"/>','outside the boxes'],
  ['<rect x="0.5" y="-3.5" width="34" height="14" fill="none" stroke="var(--red)" stroke-width="2"/>','down']];
 const link=(x1,x2,y,lx,lw)=>`<line class="wire" x1="${x1}" y1="${y}" x2="${x2}" y2="${y}"/><line class="wire" x1="${x1}" y1="${y+4}" x2="${x2}" y2="${y+4}"/>
  <rect x="${lx-lw/2}" y="${y-7}" width="${lw}" height="18" fill="var(--paper)"/><text class="wirel" x="${lx}" y="${y+6}" text-anchor="middle">10 GbE direct link · 10.77.0.0/30 · jumbo frames</text>`;
 const aria='How Binary Star connects: clients, each box and its Docker networks, the VPN tunnels, the private exit and the link between the boxes';
 if(nar){
  const nlane=(n,y,h)=>`<rect class="lane" x="0.5" y="${y+.5}" width="399" height="${h}"/><rect class="lanetab ${n}" x="0" y="${y}" width="5" height="${h+1}"/><text class="ln halo" x="18" y="${y+28}">${n}</text>`;
  $('diagram').innerHTML=`<svg class="dg" viewBox="0 0 400 ${NC+958}" role="img" aria-label="${aria}">${defs}
  <line class="wire" x1="0" y1="78.5" x2="400" y2="78.5"/><rect x="62" y="71" width="276" height="16" fill="var(--paper)"/><text class="lr" x="200" y="82" text-anchor="middle">home network · tailscale · firewall</text>
  ${nlane('pollux',NP,1644)}${nlane('castor',NC,718)}${link(0,400,NP+1658,200,356)}${nets}
  <text class="netl" x="22" y="${NP+150}">open webui reaches</text><text class="netl" x="22" y="${NP+164}">each of these by name</text>
  <text class="netl" x="22" y="${NP+178}">↓</text>
  ${out(22,NP+752,356,OUT[1],15)}
  ${edges}${N.map(node).join('')}${mem('pollux')}${mem('castor')}
  <g class="lg" transform="translate(22 ${NC+862})">${legend.map(([g,s],i)=>`<g transform="translate(${i<4?0:186} ${(i%4)*25})">${g}<text x="44" y="8">${s}</text></g>`).join('')}</g>
  </svg>`;return}
 const lane=(n,y,h)=>`<rect class="lane" x="218.5" y="${y+.5}" width="965" height="${h}"/><rect class="lanetab ${n}" x="218" y="${y}" width="5" height="${h+1}"/>`;
 const label=(n,y)=>`<text class="ln halo" x="236" y="${y+28}">${n}</text><text class="lr halo" x="${n==='pollux'?314:322}" y="${y+27}">${ROLE[n]}</text>`;
 $('diagram').innerHTML=`<svg class="dg" viewBox="0 0 1200 1172" preserveAspectRatio="xMinYMin meet" role="img" aria-label="${aria}">${defs}
 <line class="wire" x1="196.5" y1="${LP}" x2="196.5" y2="${LC+348}"/>
 <text transform="translate(190 ${LP+476}) rotate(-90)" text-anchor="middle" class="lr">home network · tailscale · firewall</text>
 ${lane('pollux',LP,698)}${lane('castor',LC,348)}${link(218,1184,LP+711,875,370)}${nets}
 <text class="netl halo" x="890" y="${LP+55}" text-anchor="end">each tool runs in a network of its own</text>
 ${GLX.map((x,i)=>`<text class="netl" x="${x+4}" y="${LP+37}">${i+1}</text>`).join('')}<text class="netl" x="${PXX+4}" y="${LP+37}">p</text>
 <text class="netl halo" x="460" y="${LP+411}">pictures · music · video skip litellm</text>
 ${out(920,LP+254,250,OUT[0],15)}
 ${edges}${label('pollux',LP)}${label('castor',LC)}${N.map(node).join('')}${mem('pollux')}${mem('castor')}
 <g class="lg" transform="translate(862 ${LC+262})">${legend.map(([g,s],i)=>`<g transform="translate(${i<4?0:150} ${(i%4)*19})">${g}<text x="44" y="8">${s}</text></g>`).join('')}</g>
 </svg>`}
function busy(n){const p=PB(n);return (p.inflight||0)>0||(p.gen_tps||0)>.5}
// What crosses each line now, in bytes a second (1: moving, amount unknown). Two live sources from
// each box's hub: traffic, the bytes through each container's network over the last ~6 s (less than
// QUIET is background: health checks, the hubs' polls, a tunnel's keepalives), and inflight, the
// requests llama-swap is passing to a model, from its event stream. A tool shares its tunnel's
// network, so a tunnel's bytes are its tool's. Open WebUI and apps both reach LiteLLM; while both
// are busy at once, apps light only when LiteLLM moves clearly more than Open WebUI does. Cluster
// mode bypasses llama-swap: its line follows its own open requests, or Prometheus where it has no live count. A hub too old to send these falls back
// to Prometheus' requests and tokens for the model lines.
const QUIET={'vpn-search':8e3,'vpn-read':8e3,'vpn-code':8e3,'tunnel-1':8e3,'tunnel-2':8e3,'tunnel-3':8e3,'tunnel-4':8e3,'tunnel-private':8e3,resolver:200},HAL=['Halogen','Gufo','ComfyUI'];   // the engines halogen-ctl starts
// Requests that skip LiteLLM: Open WebUI's pictures (/v1/images/...), its music and the videos
// container's jobs (/upstream/<model>/...), all to pollux's llama-swap.
const DIRECT=/\/v1\/images\/|^\/upstream\//;
const TR=(box,c)=>{const v=((B(box).traffic||{})[c])||0;return v>(QUIET[c]??3e3)?v:0};
const LIVE=n=>B(n).inflight;
// Writing speed now, from the box's live token counts (live.py, collect_live: each busy model's slots,
// read every second). Prometheus' average, a minute long and late, only where there is no count:
// cluster mode on an engine that doesn't count (cluster_live says StrixFold does), a request whose model has no slots yet (or never: images
// and video), or a hub too old to send one.
const OPEN=n=>LIVE(n)?LIVE(n).filter(q=>!q.done):null;
function nowTps(n){const b=B(n),lv=b.live,o=OPEN(n);
 if(!lv||!o||(n==='castor'&&b.cluster&&!b.cluster_live))return PB(n).gen_tps||0;
 if(!o.length)return 0;
 const ms=Object.values(lv).filter(m=>m.tps!=null);
 return ms.length?ms.reduce((a,m)=>a+m.tps,0):o.some(q=>!lv[q.model])?PB(n).gen_tps||0:0}
const liveOf=(n,id)=>(B(n).live||{})[id];
// Tokens written so far by the replies being written now: one model's, or a box's (null: no live count).
const fmtN=v=>v>=1e5?Math.round(v/1e3)+'k':Math.round(v).toLocaleString('en-US');   // 99,999 at most: fits the row
const writtenBox=n=>{const lv=B(n).live;return lv?Object.values(lv).reduce((a,m)=>a+(m.written||0),0):null};
// A prompt being read: tokens read so far and how fast, over the slots reading one (the engines do not
// say how long the prompt is, so no share of it).
const readBox=n=>{const ms=Object.values(B(n).live||{}).filter(m=>m.reading);
 return ms.length?{read:ms.reduce((a,m)=>a+(m.read||0),0),tps:ms.some(m=>m.read_tps!=null)?ms.reduce((a,m)=>a+(m.read_tps||0),0):null}:null};
// Cluster mode's own requests, on the box that answers them, and the speed of its last reply.
const clOpen=n=>(LIVE(n)||[]).filter(q=>q.model==='cluster');
const lastTps=(n,id)=>id==='cluster'?B(n).cluster_last:(PB(n).speed||{})[id];
const writing=n=>{const l=LIVE(n),b=B(n);return l?l.some(q=>(b.loaded||[]).includes(q.model)):busy(n)};
function flows(){const f={},cl=!!B('castor').cluster,o=TR('pollux','open-webui'),mx=a=>Math.max(0,...a);
 const viaGw=n=>{const l=LIVE(n);return l?l.filter(q=>!DIRECT.test(q.path||'')):null};
 const srv=n=>{const l=viaGw(n);return (l?l.length:busy(n))?Math.max(((B(n).traffic||{}).llm)||0,1):0};
 f.pollux=srv('pollux');f.castor=cl?0:srv('castor');f.cluster=cl&&(B('castor').cluster_live?clOpen('castor').length:busy('castor'))?1:0;f.models=mx([f.pollux,f.castor,f.cluster]);
 f.direct=(LIVE('pollux')||[]).some(q=>DIRECT.test(q.path||''))?Math.max(o,TR('pollux','videos'),1):0;
 // LiteLLM's own bytes, less its Postgres writes (usage logs, after each request), which have their own
 // line; a model's open request is open through LiteLLM too, even while it moves no bytes (a long prompt)
 const raw=c=>((B('pollux').traffic||{})[c])||0,lb=raw('litellm')-raw('litellm-db'),l=(lb>3e3?lb:0)||(f.models?1:0);
 f.assistant=TR('pollux','assistant');f.approvals=TR('pollux','approvals');const inner=mx([o,f.assistant,f.approvals]);
 f.owui=o;f['owui-llm']=o&&l?Math.min(o,l):0;f.apps=l&&(!inner||l>3*inner)?l:0;f.db=TR('pollux','litellm-db');
 f['asst-llm']=f.assistant&&l?Math.min(f.assistant,l):0;f['owui-asst']=f.assistant&&o?Math.min(f.assistant,o):0;
 f.tools2=mx([f['owui-asst'],f.approvals,f.direct]);for(let i=1;i<=4;i++)f['tunnel-'+i]=TR('pollux','tunnel-'+i);f['tunnel-private']=TR('pollux','tunnel-private');
 for(const k of TUN.concat(HELP))f[k]=TR('pollux',k);f.kokoro=Math.max(f.kokoro,TR('pollux','stt'));f.tools=mx(TUN.concat(HELP).map(k=>f[k]));
 for(const n of BOXES){const b=B(n),hal=m=>HAL.includes((b.engines||{})[m]);
  f[n+':start']=(b.starting||[]).some(hal)?1:0;f[n+':eng']=(LIVE(n)||[]).some(q=>hal(q.model))?f[n]||1:0}
 return f}
function drawDiagram(){
 const v=B('pollux').vpn,nar=NAR();
 for(const n of N){const el=$('n-'+n.id),s=nodeState(n);if(el&&el.getAttribute('data-st')!==s)el.setAttribute('data-st',s);
  if(n.tunnel){const t=v&&v.tunnels.find(t=>t.name===n.id),city=t&&t.ip?t.city||'connected':'';
   setText('s-'+n.id,!v?'no vpn set up':v.want==='off'?(nar?'off':`${n.tunnel} · off: home line`):city?(nar?city:`${n.tunnel} · ${city}`):(nar?'down':`${n.tunnel} · down: tool offline`));
   for(const k of n.tools){const g=$('tool-'+k),st=isUp(n.box)&&ctUp(n.box,k)?'up':'down';if(g&&g.getAttribute('data-st')!==st)g.setAttribute('data-st',st);
    setVer('ver-tool-'+k,VER(((PB(n.box).ct||{})[k]||{}).version))}}
  if(n.ct||n.swap||n.engine||n.id==='cluster')setVer('ver-'+n.id,verOf(n));
  if(n.engine){const e=ENG(n.box);fitText('lv-'+n.id,e[0]||'none running',e.length>1?` +${e.length-1}`:'',pos(n).w-28)}
  if(!n.ct)continue;const c=MEM(n.box).c,have=n.ct.filter(k=>c[k]!=null),u=nodeUrl(n);
  setText('ram-'+n.id,have.length?mib(have.reduce((a,k)=>a+c[k],0)):'');
  setText('tt-'+n.id,n.t+(u?' · '+u:'')+(have.length?'\nRAM: '+have.sort((a,b)=>c[b]-c[a]).map(k=>k+' '+mib(c[k])).join(', '):''))}
 const fl=flows();
 // the Tunnels box: the VPN's state, then what each Gluetun tunnel carries (host/vpn.py's pool:
 // a tool's tunnel, the spare, or one still finishing a tool's open connections after a move)
 {const on=!!(v&&v.want!=='off'),spare=(v&&v.spare)||[];
  setText('s-tunnels',!v?'no vpn: NORDVPN_PRIVATE_KEY not set':!on?'vpn off: tools use the home line':`vpn on · ${v.up} of ${v.tunnels.length} tools connected`);
  for(let i=1;i<=4;i++){const k='tunnel-'+i,t=on&&v.tunnels.find(t=>t.via===k),sp=on&&spare.find(t=>t.name===k),g=$('tun-'+i);
   const st=!on?'off':ctUp('pollux',k)?'up':'down',use=!on?'off':t?t.tool:sp?(sp.use==='draining'?'finishing a move':'spare'):st==='up'?'idle':'down';
   if(g&&g.getAttribute('data-st')!==st)g.setAttribute('data-st',st);fitText('tus-'+i,use,'',pos(N.find(n=>n.gl)).w-108);
   const el=$('e-tun-out'+(i-1));if(el)el.classList.toggle('dim',!on||!t)}
  for(let i=0;i<3;i++){const el=$('e-vpn-out'+i);if(el)el.classList.toggle('dim',!on)}
  // the private exit's row: whether it is set up and up, and how many sites it carries
  const px=v&&v.private,pup=!!(on&&px&&px.status==='running'&&px.ip),g=$('tun-p'),k=px?px.sites.length:0;
  const st=!on||!px?'off':pup?'up':'down';if(g&&g.getAttribute('data-st')!==st)g.setAttribute('data-st',st);
  fitText('tus-p',!px?'not set up':!on?'off':pup?`${k} site${k===1?'':'s'} · ${px.city||'connected'}`:`down · ${k} site${k===1?'':'s'} unreachable`,'',pos(N.find(n=>n.gl)).w-108);
  const el=$('e-tun-outp');if(el)el.classList.toggle('dim',!pup);
  setText('s-privexit',px?(nar?'your server → web':'your own wireguard server'):(nar?'not set up':'not set up · make private-exit'))}
 // the assistant without Gmail still pushes and reminds; say so on its box
 {const gm=B('pollux').gmail;setText('s-assistant',gm&&!gm.accounts?'no gmail · push':'mail · push')}
 // the more bytes, the faster the dashes run
 for(const [id,,,,by] of E){const el=$('e-'+id),v=by?fl[by]||0:0;if(!el)continue;el.classList.toggle('on',v>0);
  const d=v>=2e5?'.35s':v>=2e4?'.55s':'.9s';if(v>0&&el.style.animationDuration!==d)el.style.animationDuration=d}
 for(const box of BOXES){const b=B(box),p=PB(box),sw=pos(N.find(n=>n.swap===box)),x=sw.x+14,y=sw.y;
  const rd0=readBox(box),onlyRd=rd0&&!writtenBox(box);
  const st=b.down?['bad','No answer']:!b.llm&&clOpen(box).length?['gen',onlyRd?'Reading':'Writing']:!b.llm?(ETEST(box)?['idle','Engine test']:b.cluster||STRIX(box)?['idle','Lent to cluster']:['bad','Down']):writing(box)?(Object.values(b.live||{}).some(m=>m.reading&&!m.written)&&!Object.values(b.live||{}).some(m=>m.written)?['gen','Reading']:['gen','Writing']):(b.starting||[]).length?['ld','Loading']:['idle','Idle'];
  const engines=[...new Set((b.loaded||[]).concat(b.starting||[]).map(m=>(b.engines||{})[m]).filter(Boolean))];
  put('dsw-'+box,`<line class="hair" x1="${sw.x}" y1="${y+54}" x2="${sw.x+sw.w}" y2="${y+54}"/>
   <text class="d1 ${st[0]}" x="${x}" y="${y+78}">${st[1]}</text>
   <text class="d2" x="${x}" y="${y+100}">${st[1]==='Reading'&&rd0?(r=>r.read?`${fmtN(r.read)} read`+(r.tps!=null?` · ${tps(r.tps)}/s`:''):r.tps!=null?tps(r.tps)+' tok/s in':'its prompt')(rd0):tps(nowTps(box))+' tok/s out'}</text>
   <text class="d2" x="${x}" y="${y+118}">${LIVE(box)?LIVE(box).filter(q=>!q.done).length:p.inflight||0} running · ${p.queued||0} queued</text>
   <text class="d2" id="dse-${box}" x="${x}" y="${y+138}" style="fill:var(--mute)">${esc(engines.join(' · ')||(STRIX(box)?STRIXN(box):'no engine running'))}</text>`);
  // as many engines as fit inside the box, then how many more
  const el=$('dse-'+box);if(el)for(let k=engines.length-1;k>0&&el.getComputedTextLength()>sw.w-28;k--)el.textContent=engines.slice(0,k).join(' · ')+` +${engines.length-k}`;
  const g=gpu(box);
  let rows=(b.loaded||[]).map(id=>({id,on:1})).concat((b.starting||[]).filter(id=>!(b.loaded||[]).includes(id)).map(id=>({id,ld:1})));
  const ceng=STRIX(box)?STRIXN(box):'llama.cpp RPC';
  if(box==='castor'&&b.cluster)rows.unshift({id:'cluster',on:1,eng:ceng});
  const mem=MEM(box);
  for(const id of Object.keys(mem.g))if(!rows.some(r=>r.id===id))rows.push({id,on:1,eng:id==='cluster'?ceng:'',t:id==='cluster'&&ETEST(box)?'engine test':''});
  for(const [pn,v] of Object.entries(mem.o))rows.push({id:pn,t:/^strix-/.test(pn)&&ETEST(box)?'engine test':'',on:1,eng:/^strix-/.test(pn)?'strix-halo-engine':'not a model',gb:v,other:1});
  const {X,Y,W,max,two}=memBox(box),R=X+W-16,more=rows.length>max?rows.length-(max-1):0,shown=more?rows.slice(0,max-1):rows,rh=two?36:22;
  let h=`<text class="mh" x="${X+16}" y="${Y+23}">In memory</text><text class="mhr" x="${R}" y="${Y+23}" text-anchor="end">${g.used!=null?gib(g.used)+' / '+gib(g.total):''}</text>
   <line class="rule" x1="${X}" y1="${Y+34.5}" x2="${X+W}" y2="${Y+34.5}"/>`;
  if(b.down)h+=two?`<text class="meng" x="${X+16}" y="${Y+60}">${esc(box)} is not answering:</text><text class="meng" x="${X+16}" y="${Y+78}">${esc((b.error||'').slice(0,48))}</text>`
   :`<text class="meng" x="${X+16}" y="${Y+60}">${esc(box)} is not answering: ${esc((b.error||'').slice(0,70))}</text>`;
  else if(!rows.length)h+=two?`<text class="meng" x="${X+16}" y="${Y+60}">Nothing loaded. The first request for a model</text><text class="meng" x="${X+16}" y="${Y+78}">loads it (5–60 s).</text>`
   :`<text class="meng" x="${X+16}" y="${Y+60}">Nothing loaded. The first request for a model loads it (5–60 s).</text>`;
  shown.forEach((r,i)=>{const yy=Y+58+i*rh,spd=lastTps(box,r.id),kv=p.kv&&p.kv[r.id],wr=(p.busy&&p.busy[r.id])||(LIVE(box)||[]).some(q=>q.model===r.id),
    gm=r.gb??mem.g[r.id],eng=r.eng||(b.engines||{})[r.id]||'',lv=liveOf(box,r.id),rd=lv&&lv.reading&&!lv.written,sp=r.ld?'loading…':lv&&lv.tps!=null&&lv.written?tps(lv.tps)+' tok/s':rd?(lv.read_tps!=null&&(lv.read||r.id==='cluster')?tps(lv.read_tps)+' tok/s in':'reading…'):spd?tps(spd)+' tok/s':'',gt=gm!=null?gib(gm):'',wt=lv&&lv.written?fmtN(lv.written)+' tokens':rd&&lv.read?fmtN(lv.read)+' read':'',ch=rd&&lv.cached?fmtN(lv.cached)+' cached':'';
   h+=`<g><title>${esc([r.id,eng,gm!=null?gib(gm)+' of GPU memory':'',rd?'reading its prompt'+(lv.read?`: ${fmtN(lv.read)} tokens read`:'')+(lv.cached?`, ${fmtN(lv.cached)} from the prompt cache`:''):wr?'writing'+(lv&&lv.written?`: ${lv.written} tokens so far`:''):'',kv?`KV cache ${Math.round(kv*100)}% full`:''].filter(Boolean).join(' · '))}</title>
   <rect class="mk ${box}" x="${X+16}" y="${yy-8}" width="7" height="7" ${r.ld?'opacity=".35"':''}${r.other?' style="fill:var(--faint)"':''}/><text class="mid${r.other?' oth':''}" x="${X+32}" y="${yy}">${esc(r.t||r.id)}</text>`+
   (two?`<text class="mspd${wr?' wr':''}" x="${R}" y="${yy}" text-anchor="end">${sp}</text>
   <text class="meng" x="${X+32}" y="${yy+16}">${esc(eng)}${wt?` · <tspan class="mwt">${wt}</tspan>`:''}${ch?` · ${ch}`:''}</text><text class="mgb" x="${R}" y="${yy+16}" text-anchor="end">${gt}</text></g>`
   :`<text class="meng${wt?' mwt':''}" x="${X+(eng==='strix-halo-engine'&&!wt?228:244)}" y="${yy}">${wt||esc(eng)}</text>
   <text class="mgb" x="${X+392}" y="${yy}" text-anchor="end">${gt}</text>
   <text class="mspd${wr?' wr':''}" x="${R}" y="${yy}" text-anchor="end">${sp}</text></g>`)+
   (i<shown.length-1?`<line class="hair" x1="${X+16}" y1="${yy+rh-14}" x2="${R}" y2="${yy+rh-14}"/>`:'')});
  if(more){const rest=rows.slice(max-1).map(r=>r.id).join(', ');h+=`<text class="meng" x="${X+32}" y="${Y+58+(max-1)*rh}">+ ${more} more: ${esc(two&&rest.length>40?rest.slice(0,39)+'…':rest)}</text>`}
  put('dmem-'+box,h)}}

// ---- Boxes ---------------------------------------------------------------------------------
// Network: each connected port, router cable first. Its link speed, then traffic now, both in bits
// per second (the units link speeds come in). The arrow marks the port internet traffic leaves by.
const NETR={router:['Router',0],link:['Link',1],cable:['Cable',2],wifi:['Wi-Fi',3]};
const bits=v=>v==null?'—':v>=1e9?+(v/1e9).toFixed(v>=1e10?0:1)+'G':v>=1e6?+(v/1e6).toFixed(v>=1e8?0:1)+'M':v>=1e3?Math.round(v/1e3)+'k':Math.round(v)+'';
function net(n){const ps=Object.entries(PB(n).net||{}).filter(([,d])=>NETR[d.role]).sort((a,b)=>NETR[a[1].role][1]-NETR[b[1].role][1]);
 if(!ps.length)return `<div class="one m mute">${isUp(n)?'not measured yet':'—'}</div><div class="x"></div>`;
 return `<div class="nps">${ps.map(([dev,d])=>{const w=d.role==='wifi',sp=w?d.wrx:d.speed,
  t=[dev,NETR[d.role][0],sp?'link '+bits(sp)+'b/s'+(w&&d.wtx?' down, '+bits(d.wtx)+'b/s up':''):'',w&&d.dbm!=null?d.dbm+' dBm':'',
     'in '+bits(d.rx)+'b/s','out '+bits(d.tx)+'b/s',d.inet?'internet traffic leaves here':''].filter(Boolean).join(' · ');
  return `<div class="np${w&&!d.inet?' aux':''}" title="${esc(t)}"><span class="h cap mute">${NETR[d.role][0]}${d.inet?' ↗':''} <span class="sp">${sp?bits(sp)+'b/s':'no link'}</span></span><span class="m">↓${bits(d.rx)} ↑${bits(d.tx)}</span></div>`}).join('')}</div>
  <div class="x">${spark([[n,SER('net')[n]]],120,28)}</div>`}
// Each container's RAM (host/memory.py), largest first; the whole list is in the tooltip.
function svc(n){const c=MEM(n).c,ks=Object.keys(c).sort((a,b)=>c[b]-c[a]),all=ks.map(k=>`${k} ${mib(c[k])}`).join(' · '),two=ks.map(k=>`${esc(k)}&nbsp;${mib(c[k]).replace(' ','&nbsp;')}`).join(' · ');
 if(!ks.length)return `<div class="one m mute">${isUp(n)?'not measured yet · make memory':'—'}</div><div class="x"></div>`;
 return `<div class="two m" title="${esc(all)}">${two}</div><div class="x cap mute">${gib(ks.reduce((a,k)=>a+c[k],0))} in all</div>`}
// NordVPN for the chat page's tools (search, page reading, code), on the box that has it. A click
// writes the switch (POST /api/vpn); host/vpn.py restarts the tools and Open WebUI's resolver, 10-30 s, so the
// row says Switching until the tunnel matches the switch, and for at least 15 s: switching off is done in a
// second, and a Turn on button in the same spot at once would catch a second click and switch straight back.
let VPNP=null;
const SVC={};   // box -> its Services row shows every container (a click toggles it)   // {want, t}: a click not yet carried out
function vpnRow(n){const b=B(n),v=b.vpn,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!v)return none(n==='pollux'?'not set up · NORDVPN_PRIVATE_KEY in .env':'none · the chat tools run on pollux');
 const done=v.want==='on'?v.up===v.tunnels.length:!v.any;
 if(VPNP&&(VPNP.want===v.want&&done&&Date.now()-VPNP.t>15000||Date.now()-VPNP.t>180000))VPNP=null;
 const busy=VPNP||!done,ago=s=>{const m=Math.max(0,Math.round((Date.now()/1000-s)/60));return m<60?m+' min':Math.floor(m/60)+' h '+m%60+' min'};
 const cities=v.tunnels.map(t=>t.ip?esc(t.city||'connected'):'<span class="red">down</span>').join(' · ');
 const tip=v.tunnels.map(t=>`${t.tool}: ${t.ip?`${t.city||''}, ${t.country||''} · ${t.ip}${t.via?' · '+t.via:''}${t.since?' · since '+ago(t.since)+' ago':''}`:'not connected'}`)
  .concat((v.spare||[]).map(s=>`${s.use==='draining'?'spare, finishing its last connections':'spare'}: ${s.name}${s.city?' · '+s.city:''}`))
  .concat(v.moves.length?['','last moves:'].concat(v.moves.slice().reverse().map(m=>`${new Date(m.t*1000).toTimeString().slice(0,5)} ${m.tunnel.replace('vpn-','')}: ${m.from} → ${m.to}`)):[]).join('\n');
 const txt=v.want==='off'?(busy?'switching off':`<span class="ink">off</span><span class="mute"> · tools use the home connection</span>`)
  :done?`<span class="ink">on</span><span class="mute"> · ${cities}</span>`:busy&&VPNP?'switching on':`<span class="red">on · ${v.up} of ${v.tunnels.length} up</span><span class="mute"> · ${cities}</span>`;
 const btn=VPNP?'<button class="act" disabled>Switching</button>'
  :`<button class="act" data-vpn="${v.want==='off'?'on':'off'}" title="Restarts the chat page's tools (10-30 s); the chat page stays up">${v.want==='off'?'Turn on':'Turn off'}</button>`;
 return `<div class="one m mute" title="${esc(tip)}">${txt}</div><div class="x b">${btn}</div>`}
// The private exit (gateway/compose.private.yaml): the owner's own WireGuard server, for the sites on its
// list; everything else keeps NordVPN. Sites opens the list in a dialog over the page: the cards are
// redrawn every few seconds, which would wipe out a field being typed into, and a dialog moves nothing.
function pxRow(n){const b=B(n),v=b.vpn,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!v)return none(n==='pollux'?'needs the VPN · NORDVPN_PRIVATE_KEY':'none · the chat tools run on pollux');
 const p=v.private;if(!p)return none('not set up · make private-exit');
 const k=p.sites.length,ns=k+' site'+(k===1?'':'s'),up=p.status==='running'&&p.ip;
 const tip=(k?p.sites.map(x=>x.site+(x.by==='model'?' · added by the model':'')+(x.why?' · '+x.why:'')).join('\n'):'no sites yet')
  +'\n\nThese sites go out through your own server, everything else through NordVPN.'+(up?`\n${[p.city,p.country].filter(Boolean).join(', ')} · ${p.ip}`:'');
 const txt=v.want==='off'?`<span class="ink">off</span><span class="mute"> · the VPN is off · ${ns} waiting</span>`
  :up?`<span class="ink">on</span><span class="mute"> · ${esc(p.city||'connected')} · ${ns}</span>`
  :`<span class="red">down · ${ns} can't be reached</span>`;
 return `<div class="one m mute" title="${esc(tip)}">${txt}</div><div class="x b"><button class="act" data-px="1" title="See and change which sites use it">Sites</button></div>`}
function pxDraw(){const d=$('pxd');if(!d||!d.open)return;const v=B('pollux').vpn,p=v&&v.private;
 if(!p){put('pxl','');setText('pxs','No private exit: run make private-exit on pollux.');return}
 const up=p.status==='running'&&p.ip;
 setText('pxs',(v.want==='off'?'The VPN is off: every site uses the home connection until it is on. '
  :up?`Up · ${[p.city,p.country].filter(Boolean).join(', ')} · ${p.ip}. `:'Down: the listed sites can\'t be reached until it is back. ')
  +'These sites and their subdomains go out through your own server, from search, page reading and the models\' browser; everything else through NordVPN. The models add a site when it walls them off.');
 put('pxl',pxList(p.sites))}
const pxList=sites=>sites.length?sites.slice().reverse().map(x=>`<div class="pr"><div><div class="m ink w">${esc(x.site)}</div><div class="m mute w">${x.by==='model'?'added by the model':'added by you'}${x.t?' · '+new Date(x.t*1000).toLocaleDateString():''}${x.why?' · '+esc(x.why):''}</div></div><button class="act" type="button" data-pxr="${esc(x.site)}">Remove</button></div>`).join('')
 :'<div class="pr"><div class="m mute">No sites yet.</div></div>';
async function pxSet(action,site,el){setText('pxe','');if(el)el.disabled=true;
 try{const r=await fetch('/api/private-exit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,site})});if(signin(r))return;
  const o=await r.json();if(!r.ok){setText('pxe',o.error||'failed');if(el)el.disabled=false;return}
  if(action==='add')$('pxi').value=''}catch(e){setText('pxe','failed: '+e.message);if(el)el.disabled=false;return}
 await refresh()}
document.addEventListener('submit',ev=>{if(ev.target.id!=='pxa')return;ev.preventDefault();const s=$('pxi').value.trim();if(s)pxSet('add',s,null)});
document.addEventListener('click',ev=>{if(ev.target.id==='pxd')ev.target.close()});   // the backdrop
async function vpnSet(want,el){el.disabled=true;el.textContent='Switching';VPNP={want,t:Date.now()};
 try{const r=await fetch('/api/vpn',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want})});if(signin(r))return;
  if(!r.ok){VPNP=null;el.textContent=((await r.json()).error||'failed').slice(0,10)}}catch(e){VPNP=null;el.textContent='failed'}setTimeout(refresh,1500)}
// The assistant's Gmail (host/gmail.py, pollux): each account on the chat page connects its own in its
// Settings, Preferences (open-webui/webpush.py), so the hub only counts: how many accounts have, with drafts
// or read-only, how many Google refuses now (they Connect again there), and how many use the assistant.
function gmailRow(n){const b=B(n),g=b.gmail,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!g)return none(n==='pollux'?'not set up · make gmail-client':'none · the assistant runs on pollux');
 if(!g.client)return none('no Google client yet · make gmail-client');
 const tip='Each account connects its own Gmail on the chat page: Settings, Preferences, Gmail. Nobody else sees it.';
 const pl=(k,w)=>k+' '+w+(k===1?'':'s');
 const txt=!g.accounts?`<span class="ink">none connected</span><span class="mute"> · each account connects in the chat page's Settings</span>`
  :`<span class="ink">${pl(g.accounts,'account')}</span><span class="mute"> · ${g.drafts===g.accounts?'read · drafts':g.drafts?g.drafts+' with drafts':'read-only'}</span>`+
   (g.errors?`<span class="red"> · ${g.errors} refused</span>`:'');
 return `<div class="one m ell" title="${tip}">${txt}</div><div class="x b"><a class="act" href="/assistant" data-nav="assistant" title="Each account's Assistant: Gmail, phones, reminders, watcher, brief">Accounts</a></div>`}
// The chat page owner's reminders and follow-ups (gateway/assistant/public.py, pollux), set and cancelled by asking the
// Assistant in a chat: how many, and the next one; the rest in the tooltip. Other accounts' stay theirs.
function whenAt(t){const d=new Date(t*1000),n=new Date(),day=(new Date(d).setHours(0,0,0,0)-new Date(n).setHours(0,0,0,0))/864e5;
 const hm=d.toTimeString().slice(0,5);return (day===0?'today':day===1?'tomorrow':d.toLocaleDateString('en-US',{weekday:'short',month:'short',day:'numeric'}))+' '+hm}
function remindersRow(n){const b=B(n),r=b.reminders,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!r)return none(n==='pollux'?'none yet · ask the Assistant: "remind me at 3pm to …"':'none · the assistant runs on pollux');
 if(!r.length)return none('none set · ask the Assistant: "remind me at 3pm to …"');
 const line=x=>`${whenAt(x.at)}${x.repeat?' ('+x.repeat+')':''} · ${x.kind==='follow'?'follow-up: ':''}${x.text}`;
 return `<div class="one m ell" title="${esc(r.map(line).join('\n'))}"><span class="ink">${esc(line(r[0]))}</span></div>`+
  `<div class="x cap m mute">${r.length} set</div>`}
// What the chat page remembers for the assistant's accounts (Settings > Personalization > Memory), counted by
// the assistant (gateway/assistant/public.py, pollux): how many, how many are about the person, when one last
// changed. What they say stays on the chat page.
function memoryRow(n){const b=B(n),m=b.memory,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!m)return none(n==='pollux'?'none yet · tell the Assistant: "remember that …"':'none · the assistant runs on pollux');
 const tip='Across every account. Each sees, edits or deletes its own on the chat page: Settings, Personalization, Memory. The Assistant saves one only with that person\'s Allow.';
 if(!m.count)return `<div class="one m mute" title="${tip}">none saved · tell the Assistant: "remember that …"</div><div class="x"></div>`;
 return `<div class="one m ell" title="${tip}"><span class="ink">${m.count} saved</span><span class="mute"> · ${m.about_you} about you</span></div>`+
  `<div class="x cap m mute">${m.changed?ago(Date.now()/1000-m.changed)+' ago':''}</div>`}
// DeepSeek cluster mode, on both boxes (host/cluster.py). Turn on asks twice: the second click within 6 s
// sends it (POST /api/cluster), and the hub passes it on to the other box. Each box's half stops its
// models, then the two find each other and load (~1 min on StrixFold, ~10 on strix-halo-engine). Each card shows its own half.
let CLP=null,CLC=0;   // CLP {want,t}: a click not yet carried out; CLC: when Turn on was clicked once
function clusterRow(n){const b=B(n),c=b.cluster_mode,none=t=>`<div class="one m mute">${t}</div><div class="x"></div>`;
 if(b.down)return none('—');
 if(!c)return none('not set up · make cluster-switch');
 if(CLP&&(BOXES.every(m=>(B(m).cluster_mode||{}).switch===CLP.want)||Date.now()-CLP.t>60000))CLP=null;
 const mins=t=>Math.max(0,Math.round((Date.now()/1000-t)/60))+' min',head=n==='castor',ds=c.model==='deepseek';
 // pollux's half is "on" once castor's has connected, ~9 min before castor's is ready: until then it loads
 const hc=B('castor').cluster_mode||{},early=!head&&c.state==='on'&&ds&&hc.state==='starting';
 const word=c.again?'restarting DeepSeek':'starting DeepSeek';   // StrixFold after a cable drop
 let txt,btn;
 if(early){txt=`${hc.again?'restarting':'starting'} DeepSeek · ${mins(hc.since)}<span class="mute"> · loading with castor</span>`;btn='off'}
 else if(c.state==='starting'){txt=head?`${word} · ${mins(c.since)}<span class="mute"> · ready in about ${c.ready_min||10}</span>`
   :b.cluster?`${word} · ${mins(c.since)}<span class="mute"> · loading with castor</span>`:`${word}<span class="mute"> · waiting for castor</span>`;btn='off'}
 else if(c.state==='stopping')txt='switching off';
 else if(BOXES.some(ETEST)){const t=ETEST(n)||BOXES.map(ETEST).find(Boolean);   // no button: either one would clash with it
  return `<div class="one m mute ell" title="${esc(`${STRIXN(n)} ${t}, started outside cluster mode: nothing answers on :8081. Cluster mode can be turned on when the test ends.`)}"><span class="ink">engine test running</span> · not on :8081</div><div class="x"></div>`}
 else if(b.cluster){txt=c.state==='on'&&ds?`<span class="ink">DeepSeek V4.1 Flash</span><span class="mute"> · ${head?'ready on :8081, since '+mins(c.since):'second half, for castor'}</span>`
   :`<span class="ink">on</span><span class="mute"> · started by hand (./cluster/)</span>`;btn='off'}
 else if(Date.now()-CLC<6000){txt='<span class="red">takes every model on both boxes offline</span>';btn='confirm'}
 else{txt=`<span class="ink">off</span><span class="mute"> · ${c.error?`<span class="red">last try: ${esc(c.error)}</span>`:'DeepSeek V4.1 Flash on both boxes'}</span>`;btn='on'}
 const tip=c.error?'Last try: '+c.error:`DeepSeek V4.1 Flash across both boxes: ~${c.tps||78} tok/s on code for one chat, the gateway's cluster model. The other models are offline meanwhile.`;
 const bt=CLP||c.state==='stopping'||!btn?'<button class="act" disabled>Switching</button>'
  :btn==='on'?`<button class="act" data-cl="ask" title="Stops every model on both boxes for DeepSeek (a minute or more to load)">Turn on</button>`
  :btn==='confirm'?'<button class="act" data-cl="deepseek">Confirm</button>'
  :`<button class="act" data-cl="off" title="Both boxes go back to their models in a few seconds; each loads at its first chat">Turn off</button>`;
 return `<div class="one m mute ell" title="${esc(tip)}">${txt}</div><div class="x b">${bt}</div>`}
async function clusterSet(want,el){if(want==='ask'){CLC=Date.now();drawBoxes();return setTimeout(drawBoxes,6100)}
 CLC=0;el.disabled=true;el.textContent='Switching';CLP={want,t:Date.now()};
 try{const r=await fetch('/api/cluster',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want})});if(signin(r))return;
  if(!r.ok){CLP=null;el.textContent=((await r.json()).error||'failed').slice(0,10);setTimeout(drawBoxes,4000)}}catch(e){CLP=null;el.textContent='failed'}setTimeout(refresh,1500)}
// What the box's electricity costs a month (hub/cost.py): the last 30 days, or what there is of them, at .env's prices.
const COST=n=>((ST&&ST.cost||{}).box||{})[n];
function costAll(){const c=BOXES.map(COST).filter(Boolean);return c.length?`≈ $${Math.round(c.reduce((a,x)=>a+x.usd,0))} a month at the wall`:''}
function costRow(n){const c=COST(n),s=ST&&ST.cost||{};
 if(!c)return `<div class="one m mute">${s.set?'no history yet':'no prices set'}</div><div class="x cap mute">${s.set?'':'.env'}</div>`;
 const tip='Estimated at the wall from the chip\'s own power sensor, at the peak and off-peak prices in .env. Without taxes and fixed charges.';
 return `<div class="one m" title="${esc(tip)}">≈ $${c.usd.toFixed(0)} a month<span class="mute"> · ${c.kwh.toFixed(0)} kWh · ${c.watts.toFixed(0)} W average</span></div><div class="x cap mute">${s.days<30?'from '+cnt(s.days,'day'):'last 30 days'}</div>`}
function drawBoxes(){put('boxes',BOXES.map(n=>{const b=B(n),p=PB(n),g=gpu(n),down=!!b.down;
 const gp=pct(g.used,g.total),dp=b.disk_size?100*(1-b.disk_free/b.disk_size):0,mp=b.mem_total?100*(1-b.mem_avail/b.mem_total):0;
 const state=down?'<span class="cap red">■ not answering</span>':!b.llm&&ETEST(n)?'<span class="cap ink">□ engine test</span>':!b.llm&&!b.cluster?'<span class="cap red">■ model server down</span>':b.cluster?'<span class="cap ink">□ cluster mode</span>':'<span class="cap ink">■ up</span>';
 const dl=(b.downloads||[]),d0=dl[0],dlp=d0&&d0.total?100*d0.have/d0.total:0;
 const side=t=>`<div class="x cap mute">${t}</div>`;
 return `<section><div class="bxh"><div class="id">${mark(n,down?'down':'',26)}<h3>${n}</h3><span class="role cap ell">${ROLE[n]}</span></div>
  <div class="rt"><span class="cap mute">${uptime(n)!=null?'up '+upt(uptime(n)):''}</span>${state}</div></div>
  <div class="kv"><span class="k">GPU memory</span><div><div class="top m"><span>${gib(g.used)} / ${gib(g.total)}</span><span class="mute">${g.total?gib(g.total-g.used)+' free':''}</span></div>${meter(gp)}</div>
   <div class="x">${spark([[n,SER('gpu')[n]]],120,28,g.total)}</div></div>
  <div class="kv"><span class="k">GPU</span><div class="one m">${p.gpu_busy!=null?Math.round(p.gpu_busy)+'% busy':'—'} · ${p.gpu_temp!=null?Math.round(p.gpu_temp)+' °C':'—'} · ${p.gpu_watts!=null?p.gpu_watts.toFixed(0)+' W':'—'}<span class="mute"> · ${tps(p.gen_tps)} out · ${tps(p.prompt_tps)} in tok/s</span></div>
   <div class="x">${spark([[n,SER('watts')[n]]],120,28)}</div></div>
  <div class="kv"><span class="k">Power cost</span>${costRow(n)}</div>
  <div class="kv"><span class="k">Memory</span><div><div class="top m"><span>${gib(b.mem_avail)} free / ${gib(b.mem_total)}</span><span class="mute">load ${b.load!=null?b.load.toFixed(2):'—'}</span></div>${meter(mp)}</div>${side('shared with gpu')}</div>
  <div class="kv svc${SVC[n]?' open':''}" data-svc="${n}" title="${SVC[n]?'Show less':'Show every container'}"><span class="k">Services <span class="faint">${SVC[n]?'−':'+'}</span></span>${svc(n)}</div>
  <div class="kv"><span class="k">Model drive</span><div><div class="top m"><span>${gb(b.disk_free)} free / ${gb(b.disk_size)}</span><span class="mute">${dp?dp.toFixed(0)+'% used':''}</span></div>${meter(dp)}</div>${side('/srv/models')}</div>
  <div class="kv"><span class="k">Downloads</span><div>${d0?`<div class="top m"><span class="ell">${esc(d0.model.split('/').pop())}${dl.length>1?` <span class="mute">+${dl.length-1}</span>`:''}</span><span class="mute">${dlp.toFixed(1)}% of ${gb(d0.total)}${d0.eta?' · '+ago(d0.eta)+' left':''}</span></div>${meter(dlp)}`:'<span class="mute">none</span>'}</div><div class="x"></div></div>
  <div class="kv"><span class="k">Network</span>${net(n)}</div>
  <div class="kv"><span class="k">VPN</span>${vpnRow(n)}</div>
  <div class="kv"><span class="k">Private exit</span>${pxRow(n)}</div>
  <div class="kv"><span class="k">Gmail</span>${gmailRow(n)}</div>
  <div class="kv"><span class="k">Reminders</span>${remindersRow(n)}</div>
  <div class="kv"><span class="k">Memory</span>${memoryRow(n)}</div>
  <div class="kv"><span class="k">Cluster</span>${clusterRow(n)}</div>
 </section>`}).join(''))}

// ---- Models --------------------------------------------------------------------------------
const CLUSTER={id:'cluster',ctx:1046510,name:'Cluster: one huge model on both boxes',desc:'Answers only while cluster mode is on (the Cluster row of each box): DeepSeek V4.1 Flash, Qwen3.5 397B or MiniMax REAP 139B across both boxes.'};
// Same order as the chat menu (gateway/webui-models.py, ORDER): the usual first choice first.
const ORDER=['qwen4-35b-a3b','qwen4-35b-code','qwen4-35b-thinkingcap','qwen3.8-flash-next','nemochonk-nano-95b','gpt-oss-120b','qwen4-35b','qwen3.8-flash-next-uncensored','nemochonk-nano-95b-uncensored','cluster','qwen4-35b-cyber','qwen4-35b-a3b-pollux','qwen4-35b-code-pollux','qwen4-35b-pollux','qwen4-35b-pi','qwen4-35b-pi-uncensored','qwen4-35b-pi-pollux','qwen4-35b-pi-uncensored-pollux','qwen3.8-flash-next-1m','minimax-m2.5','qwen-image-edit','qwen-rapid-sfw','qwen-rapid-nsfw','z-image-turbo','qwen-image-2.1','qwen-image-2.1-nsfw','ideogram-4.6','chroma-uncanny','minimax-h3','minimax-h3-nsfw','minimax-h3-singularity','ltx-2.5','wan-2.2','wan-2.2-v2v','wan-2.2-animate','wan-2.2-animate-2','wan-2.2-t2v','wan-2.2-i2v','wan-2.2-i2v-remix-3','ace-music','qwen3-embedding-0.6b','qwen3-reranker-0.6b','qwen3.5-4b'];
const rank=id=>{const i=ORDER.indexOf(id);return i<0?ORDER.length:i};
// Load and Unload buttons for the image, video and music models (CONTROL in models.py).
const CONTROL=['qwen-image-edit','qwen-rapid-sfw','qwen-rapid-nsfw','z-image-turbo','qwen-image-2.1','qwen-image-2.1-nsfw','ideogram-4.6','chroma-uncanny','minimax-h3','minimax-h3-nsfw','minimax-h3-singularity','ltx-2.5','wan-2.2','wan-2.2-v2v','wan-2.2-animate','wan-2.2-animate-2','wan-2.2-t2v','wan-2.2-i2v','wan-2.2-i2v-remix-3','ace-music'];
const kind=id=>/embedding/.test(id)?'embed':/rerank/.test(id)?'rerank':/image|chroma|rapid|ideogram/.test(id)?'image':/minimax-h3|ltx|^wan-2/.test(id)?'video':'chat';
let SEL=null,TAB='curl';
// Each box's model list as last seen, so a box that stops answering keeps its rows (marked unreachable)
// instead of the table, and everything under it, shrinking.
let KNOWN={};try{KNOWN=JSON.parse(localStorage.getItem('bstar-models')||'{}')}catch(e){}
function known(n){const b=B(n);if(b.models&&b.models.length){const keep=JSON.stringify(b.models);
  if(JSON.stringify(KNOWN[n])!==keep){KNOWN[n]=b.models;try{localStorage.setItem('bstar-models',JSON.stringify(KNOWN))}catch(e){}}return [b.models,false]}
 return [KNOWN[n]||[],true]}
function allModels(){const out=[];for(const n of BOXES){const b=B(n),[list,stale]=known(n);let ms=list.slice();if(n==='castor')ms.push(CLUSTER);
 for(const m of ms){const on=!stale&&(m.id==='cluster'?!!b.cluster:(b.loaded||[]).includes(m.id)),ld=!stale&&(b.starting||[]).includes(m.id);out.push({...m,box:n,on,ld,gone:stale&&m.id!=='cluster'||b.down})}}
 return out.sort((a,b)=>rank(a.id)-rank(b.id)||a.id.localeCompare(b.id))}
// The list shows one kind of model at a time (KINDS), chat first: the choice is kept in this browser.
const KINDS=[['chat','Chat'],['image','Images'],['video','Video'],['search','Search'],['all','All']];
const kindOf=id=>{const k=kind(id);return k==='embed'||k==='rerank'?'search':k};
let KIND='chat';try{KIND=localStorage.getItem('bstar-kind')||'chat'}catch(e){}
function drawModels(){const every=allModels(),bench=PM().bench||{};
 const n=k=>k==='all'?every.length:every.filter(m=>kindOf(m.id)===k).length;
 if(!KINDS.some(([k])=>k===KIND)||!n(KIND))KIND='all';
 const ms=KIND==='all'?every:every.filter(m=>kindOf(m.id)===KIND);
 if(!SEL||!ms.find(m=>m.id===SEL))SEL=(ms.find(m=>kind(m.id)==='chat')||ms[0]||{}).id;
 setText('mmeta',`${every.length} models · ${every.filter(m=>m.on).length} in memory · click one for how to call it, under it`);
 put('ktabs',KINDS.filter(([k])=>k==='all'||n(k)).map(([k,l])=>`<button role="tab" aria-selected="${k===KIND}" data-kind="${k}">${l}<i>${n(k)}</i></button>`).join(''));
 const head=`<div class="tr th cap"><span></span><span>Model</span><span>API id</span><span>Box</span><span class="r">Context</span><span class="r">tok/s</span><span>State</span><span></span></div>`;
 const rows=ms.map(m=>{const p=PB(m.box),lt=liveOf(m.box,m.id),live=lt&&lt.tps!=null&&lt.written?lt.tps:m.on&&lastTps(m.box,m.id),bn=bench[m.id]&&bench[m.id].generation,c=CONTROL.includes(m.id);
  const spd=live?`<span class="ink" title="${lt&&lt.tps!=null&&lt.written?'writing now':'last request'}">${tps(live)}</span>`:bn?`<span class="mute" title="make bench">${tps(bn)}</span>`:'<span class="faint">—</span>';
  const caps=[m.tools?'tools':'',m.vision?'sees images':''].filter(Boolean).join(' · ');
  const st=m.gone?'<span class="state bad">unreachable</span>':m.on?'<span class="state on">in memory</span>':m.ld?'<span class="state on">loading…</span>':m.id==='cluster'?'<span class="state">cluster only</span>':'<span class="state">on disk</span>';
  const btn=!c||m.gone?'':m.ld?'<button class="act" disabled>Loading</button>':`<button class="act" data-ctl="${m.on?'unload':'load'}" data-id="${esc(m.id)}">${m.on?'Unload':'Load'}</button>`;
  return `<div class="tr${m.id===SEL?' sel':''}" data-sel="${esc(m.id)}"><span class="sq ${m.gone?'':m.on?'on':m.ld?'ld':''}"></span>
   <div class="nm2"><b>${esc(m.name)}${caps?`<em>${caps}</em>`:''}</b><span title="${esc(m.desc)}">${esc(m.desc)}</span></div>
   <div class="idc"><code>${esc(m.id)}</code><button class="lnk" data-copy="${esc(m.id)}">Copy</button></div>
   <div class="boxc cap">${mark(m.box,m.on?'':'idle',13)}${m.box}</div>
   <div class="r m">${m.ctx?(m.ctx>=1048576?Math.round(m.ctx/1048576)+'M':Math.round(m.ctx/1024)+'k'):'<span class="faint">—</span>'}</div>
   <div class="r m">${spd}</div><div>${st}</div><div class="r">${btn}</div></div>`});
 // The rows are rebuilt only when the list itself changes; otherwise each row alone, when its own
 // markup does (its speed, every second while it writes). The how-to-call panel (CALL) sits under the
 // chosen row and is moved there, never rebuilt, so a selection in its code survives the live numbers.
 const box=$('models'),key=ms.map(m=>m.id).join('\n');
 if(box.dataset.key!==key){box.innerHTML=head+rows.join('');box.dataset.key=key;box.querySelectorAll(':scope>.tr[data-sel]').forEach((el,i)=>el._h=rows[i])}
 else box.querySelectorAll(':scope>.tr[data-sel]').forEach((el,i)=>{if(el._h===rows[i])return;
  const t=document.createElement('template');t.innerHTML=rows[i];const n=t.content.firstElementChild;n._h=rows[i];el.replaceWith(n)});
 const sel=box.querySelector(':scope>.tr.sel');if(sel&&sel.nextElementSibling!==CALL)sel.after(CALL);
 drawCall(ms)}
const CALL=$('call');
function drawCall(ms){const m=(ms||allModels()).find(x=>x.id===SEL)||{id:'qwen4-35b-a3b',box:'castor'},k=kind(m.id),gw=`http://${host('pollux')}:4000`;
 const ep={chat:'/v1/chat/completions',embed:'/v1/embeddings',rerank:'/v1/rerank',image:'/v1/images/generations',video:'/v1/videos'}[k];
 const body={chat:`{"model": "${m.id}", "messages": [{"role": "user", "content": "Hello"}]}`,embed:`{"model": "${m.id}", "input": ["some text to embed"]}`,
  rerank:`{"model": "${m.id}", "query": "which is about GPUs?", "documents": ["a poem", "GPU memory limits"]}`,image:`{"model": "${m.id}", "prompt": "a lighthouse at dusk", "size": "1024x1024"}`,
  video:`{"model": "${m.id}", "prompt": "waves on a beach at sunset"}`}[k];
 const py={chat:`client.chat.completions.create(\n    model="${m.id}",\n    messages=[{"role": "user", "content": "Hello"}],\n)`,embed:`client.embeddings.create(model="${m.id}", input=["some text to embed"])`,
  rerank:`# reranking has no OpenAI SDK call: POST ${gw}/v1/rerank (see curl)`,image:`client.images.generate(model="${m.id}", prompt="a lighthouse at dusk")`,video:`# videos are easiest from the chat page: + menu, Video`}[k];
 const code={curl:`curl ${gw}${ep} \\\n  -H "Authorization: Bearer $LITELLM_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '${body}'`,
  python:`import os\nfrom openai import OpenAI\n\nclient = OpenAI(base_url="${gw}/v1", api_key=os.environ["LITELLM_KEY"])\n${py}`,
  env:`# OpenAI-style tools (Codex, Aider, Continue, OpenCode, pi)\nexport OPENAI_BASE_URL=${gw}/v1\nexport OPENAI_API_KEY=$LITELLM_KEY\n\n# Anthropic-style tools (Claude Code)\nexport ANTHROPIC_BASE_URL=${gw}\nexport ANTHROPIC_AUTH_TOKEN=$LITELLM_KEY\nexport ANTHROPIC_MODEL=${m.id}`};
 put('callinfo',`<b>${esc(m.name||m.id)}</b><p>${m.box==='castor'&&m.id!=='cluster'?'Runs on castor; the gateway reaches it over the link.':'Runs on '+esc(m.box)+'.'} ${m.on?'In memory: answers at once.':'Not in memory: the first request loads it (5–60 s'+(m.box==='castor'?', and unloads what castor has loaded)':')')+'.'}</p>
  <p>Key: on pollux, <code>make key APP=name</code>. One per app, so its usage is logged apart.</p><p>No key, Tailscale only: <code>http://${esc(m.box)}:8080/v1</code></p>`);
 put('tabs',['curl','python','env'].map(t=>`<button class="${t===TAB?'on':''}" data-tab="${t}">${{curl:'curl',python:'Python',env:'Agent settings'}[t]}</button>`).join('')+`<span class="sp"></span><button class="cp" data-copycode="1">Copy</button>`);
 setText('code',code[TAB])}
async function ctl(action,id,el){el.disabled=true;el.textContent=action==='load'?'Loading':'Unloading';
 try{const r=await fetch('/api/model',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,model:id})});if(signin(r))return;
  if(!r.ok)el.textContent=((await r.json()).error||'failed').slice(0,10)}catch(e){el.textContent='failed'}setTimeout(refresh,1500)}

// ---- Containers ----------------------------------------------------------------------------
// Every container on both boxes: host/memory.py every 15 s (state, health, uptime, restarts, CPU,
// RAM), host/updates.py hourly (a newer image, a restart to use one) and weekly (vulnerabilities).
const CT=n=>{const p=PB(n);return p.mem_age!=null&&p.mem_age<120?p.ct||null:null};
// A container worth an Attention line: [severity, what]. A stop by hand exits 0, 137 or 143.
function ctBad(c){if(c.state==='restarting')return ['crit','is restarting'];if(c.state==='dead')return ['crit','is dead'];
 if(c.health==='unhealthy')return ['crit','is unhealthy'];
 if(c.restarts_1h>0)return ['warn',`restarted ${cnt(Math.round(c.restarts_1h),'time')} in the last hour`];
 if(c.state==='exited'&&![0,137,143].includes(c.exit))return ['warn',`exited with code ${c.exit}`];return null}
// The table keeps the tallest height it has had in this browser, per layout, so a container that
// comes and goes (Halogen's engine, cluster mode) never moves what is below it.
let CTH={};try{CTH=JSON.parse(localStorage.getItem('bstar-ctr-h3')||'{}')}catch(e){}
function drawContainers(){const groups=[];let all=0,run=0;
 for(const n of BOXES){const ct=CT(n),vu=PB(n).vuln||{};if(!ct)continue;
  const rows=Object.entries(ct).map(([k,c])=>({k,c,v:vu[c.image]||{}})).sort((a,b)=>a.c.project.localeCompare(b.c.project)||a.k.localeCompare(b.k));
  const r=rows.filter(x=>x.c.state==='running').length;all+=rows.length;run+=r;groups.push({n,rows,r})}
 setText('cmeta',all?`${cnt(all,'container')} · ${run} running · cpu in % of one core`:'');
 // an image reference: registry host (tooltip only), repository, then tag and the version it says it is
 const img=c=>{const ref=c.image.replace(/@sha256:[0-9a-f]+$/,''),m=ref.match(/^(?:([^/]+[.:][^/]*)\/)?([^:]+)(?::(.+))?$/)||[],tag=m[3]||'',
   ver=c.version&&!tag.includes(c.version)?c.version:'';return [m[2]||ref,[tag,ver].filter(Boolean).join(' · ')]};
 const head=`<div class="tr th cap"><span></span><span>Container</span><span>Image</span><span>State</span><span>Uptime</span><span class="r">Restarts</span><span class="r">CPU</span><span class="r">RAM</span><span>Updates</span></div>`,
  grp=({n,rows,r},more)=>`<div class="grp">${mark(n,'',15)}<b>${n}</b><span class="cap mute">${more?'continued':`${cnt(rows.length,'container')} · ${r} running`}</span></div>`,
  row=({k,c,v})=>{const on=c.state==='running',bad=ctBad(c),[repo,tag]=img(c);
   const fl=[];if(v.critical)fl.push(['crit',cnt(v.critical,'critical CVE')]);if(v.high)fl.push(['warn',cnt(v.high,'high CVE')]);
   if(c.newer)fl.push(['info','newer image']);if(c.stale)fl.push(['warn','restart to update']);fl.sort((a,b)=>'cwi'.indexOf(a[0][0])-'cwi'.indexOf(b[0][0]));
   const r1=c.restarts_1h>0,ttl=[k,c.image,c.version?'version '+c.version:'','compose project '+(c.project||'none'),'restart policy '+c.policy,c.health?'health check: '+c.health:'',...fl.map(f=>f[1])].filter(Boolean).join(' · ');
   return `<div class="tr" title="${esc(ttl)}"><span class="sq ${bad&&bad[0]==='crit'?'down':on?'on':''}"></span>
    <div><span class="l"><code>${esc(k)}</code><span class="l2 cap">${esc(c.project||'no compose project')}</span></span></div>
    <div class="m"><span class="l">${esc(repo)}<span class="l2">${esc(tag||(repo.startsWith('binarystar/')?'built here':'latest'))}</span></span></div>
    <div><span class="l state${c.health==='unhealthy'||!on&&bad?' bad':on?' on':''}">${on?esc(c.health||'running'):esc(c.state)+(c.state==='exited'?' '+c.exit:'')}</span></div>
    <div class="m mute">${on?(c.started?upt(ST.time-c.started):'—'):c.finished?ago(ST.time-c.finished)+' ago':'—'}</div>
    <div class="r m${r1?' red':''}${!r1&&!c.restarts?' z':''}"${r1?` title="${Math.round(c.restarts_1h)} in the last hour"`:''}>${c.restarts??'—'}</div>
    <div class="r m">${on&&c.cpu!=null?(c.cpu*100).toFixed(c.cpu<.1?1:0)+'%':'<span class="faint">—</span>'}</div>
    <div class="r m">${on&&c.ram!=null?mib(c.ram):'<span class="faint">—</span>'}</div>
    <div class="flags cap">${fl.length?`<span class="flag ${fl[0][0]}">${esc(fl[0][1])}</span>${fl.length>1?`<span class="mute">+${fl.length-1}</span>`:''}`:'<span class="mute">current</span>'}</div></div>`};
 // One list: each box's heading, then its containers. On a large screen it goes in two halves side by
 // side, each with the column heads; a box whose list goes on in the second half gets its heading again.
 const items=groups.flatMap(g=>[{g},...g.rows.map(x=>({g,x}))]);
 let html;
 if(!items.length)html=head+`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">No container readings: host/memory.py writes them every 15 s (make memory).</div></div>`;
 else if(WIDE.matches&&items.length>8){let cut=Math.ceil((items.length+1)/2);if(!items[cut-1].x)cut--;   // +1: the repeated heading
  const a=items.slice(0,cut),b=items.slice(cut),one=t=>t.x?row(t.x):grp(t.g);
  html=`<div class="half">${head}${a.map(one).join('')}</div><div class="half">${head}${b[0].x?grp(b[0].g,1):''}${b.map(one).join('')}</div>`}
 else html=head+items.map(t=>t.x?row(t.x):grp(t.g)).join('');
 put('ctrs',html);$('ctrs').classList.toggle('two',html.startsWith('<div class="half">'));
 // Keep the table's height while a box's readings are missing (host/memory.py late, a box down), so the
// page below doesn't jump; with both boxes in, the height is the real one, so a removed container
// leaves no gap. Kept per screen width: rows are taller on a narrow screen.
 const el=$('ctrs'),key=String(Math.round(innerWidth/40)),hs=[...el.children].map(c=>c.offsetHeight),
  h=el.classList.contains('two')?Math.max(0,...hs):hs.reduce((a,b)=>a+b,0);
 const full=groups.length===BOXES.length,keep=full?h:Math.max(h,CTH[key]||0);
 if(keep!==CTH[key]){CTH[key]=keep;try{localStorage.setItem('bstar-ctr-h3',JSON.stringify(CTH))}catch(e){}}
 el.style.minHeight=keep+'px'}

// ---- Endpoints -----------------------------------------------------------------------------
function drawEndpoints(){put('eps',`<div class="tr th cap"><span></span><span>Service</span><span>What</span><span>Box</span><span>Address</span><span>Reachable from</span><span>Login</span><span></span></div>`+
 EP.map(e=>{const u=epUrl(e),s=epState(e),shown=u.replace(/^https?:\/\//,'').replace(/\/$/,'');
 const name=(e[6]||{}).nolink||!u?`<b class="ink">${esc(e[0])}</b>`:`<a href="${esc(u)}" target="_blank" rel="noopener">${esc(e[0])}</a>`;
 return `<div class="tr"><span class="sq ${s==='up'?'on':s==='down'?'down':''}" title="${s}"></span><div class="ell">${name}${s==='off'?' <span class="cap mute">· off</span>':s==='down'?' <span class="cap red">· down</span>':''}</div>
  <div class="ell mute" title="${esc(e[1])}">${esc(e[1])}</div><div>${e[2]==='castor'||e[2]==='pollux'?`<span class="boxc cap">${mark(e[2],'',12)}${e[2]}</span>`:'<span class="faint">—</span>'}</div>
  <div class="ell m ink" title="${esc(u)}">${esc(shown||'not set')}</div><div class="cap mute">${epReach(e)}</div>
  <div><span class="auth ${e[5]}">${e[5]==='key'?'api key':e[5]}</span></div>
  <div class="r">${u?`<button class="lnk" data-copy="${esc(u)}">Copy</button>`:''}</div></div>`}).join(''))}

// ---- Upkeep and versions -------------------------------------------------------------------
// ---- Upgrades ------------------------------------------------------------------------------
// host/upgrades on each box: every upgrade waiting, how big a step it is, what its release notes
// say (quoted, and read by the helper model against how the lab uses it), and what it restarts. A
// version update from Renovate is merged on GitHub (Review), then deployed here (Deploy); a newer
// build of an image's tag is pulled here (Upgrade). Either rolls itself back if something that
// worked before stops working.
const UPP={};   // box+id -> when its button was pressed, until the box reports the run
const UPW={approving:'approving',looking:'starting',starting:'starting',pulling:'pulling',waiting:'waiting',writing:'writing',running:'make',restarting:'restarting',checking:'checking',rolling:'rolling back'};
const VSEV={breaking:'crit',check:'warn',safe:'ok'};
// An upgrade that needs nothing from you: Renovate brings it by itself (on its schedule, or once its
// checks finish), nothing in its notes breaks what the lab uses, and nothing is running for it. These
// fold into one row, opened on a click; the browser keeps the choice. So does one already approved,
// whose pull request Renovate is opening; Get now stays a click away on the folded ones.
const quiet=r=>(!r.it.action||r.it.action==='approve')&&['schedule','checks','approved'].includes(r.it.wait)
 &&r.it.verdict!=='breaking'&&!(r.run&&ST.time-(r.run.t||0)<3600)&&!UPP[r.key];
let UPALL=false;try{UPALL=localStorage.getItem('bstar-upg-all')==='1'}catch(e){}
let UPH={};try{UPH=JSON.parse(localStorage.getItem('bstar-upg-h')||'{}')}catch(e){}
function upRows(){const rows=[],byId={};
 for(const n of BOXES){const u=B(n).upgrades;if(!u)continue;
  for(const it of u.items||[]){const mine=(it.make||[]).length>0;
   if(it.kind==='pending'){let r=byId[it.id];if(!r){r=byId[it.id]={it,boxes:[],rs:{},key:it.id};rows.push(r)}
    if(mine){r.boxes.push(n);r.rs[n]=it.restarts}
    // One row for both boxes, at the furthest stage either reports (a box's list can be hours old);
    // at the same stage, the button goes to a box with the token.
    const far=w=>({pr:3,approved:2}[w]||0);
    if(far(it.wait)>far(r.it.wait)){r.it=it;r.box=it.action?n:undefined}
    else if(far(it.wait)===far(r.it.wait)&&it.action&&!r.box){r.it=it;r.box=n}
    const ru=u.run||{};if(ru.id===it.id&&(!r.run||(ru.t||0)>(r.run.t||0)))r.run=ru}
   else rows.push({it,boxes:[n],box:n,key:n+'|'+it.id,run:(u.run||{}).id===it.id?u.run:null,rs:{[n]:it.restarts}})}}
 const rank=r=>({deploy:0,rebuild:1}[r.it.kind]??(/\/pull\//.test(r.it.url||'')?2:3))*10-({breaking:2,check:1,safe:0}[r.it.verdict]||0);
 return rows.sort((a,b)=>rank(a)-rank(b)||(a.it.name||'').localeCompare(b.it.name||''))}
function upAct(r){const it=r.it,run=r.run||{},p=UPP[r.key];
 if(p&&(['starting','running'].includes(run.state)||Date.now()-p>20000))delete UPP[r.key];
 if(UPP[r.key]||['starting','running'].includes(run.state))return `<span class="cap hm" title="${esc(run.note||'starting')}">${UPW[(run.note||'').split(' ')[0]]||'working'}…</span>`;
 if(it.action)return `<button class="act" data-up="${esc(r.box)}" data-uid="${esc(it.id)}" title="${esc(it.kind==='deploy'
   ?'Write the merged files here, set the pin in .env, run make '+(it.make||[]).join(', make ')+' at a quiet moment; rolls back if anything stops working'
   :it.kind==='pending'?'Tick it on Renovate\'s dashboard and run Renovate now: its pull request opens in a few minutes. Then merge it on GitHub, and Deploy here. Nothing on the boxes changes yet.'
   :'Pull the newer build and restart '+(it.restarts||'')+' at a quiet moment; rolls back if anything stops working')}">${it.kind==='deploy'?'Deploy':it.kind==='pending'?(it.wait==='schedule'?'Get now':'Approve'):'Upgrade'}</button>`;
 if(it.blocked)return `<span class="cap bad" title="${esc(it.blocked.join('\n'))}">by hand</span>`;
 return it.url?`<a class="cap" href="${esc(it.url)}" target="_blank" rel="noopener" title="${esc(it.wait==='pr'?'Review and merge the pull request; then Deploy here':it.wait==='approved'?'Approved: Renovate is opening its pull request, and this row turns into Review within minutes':'Tick its box on the dashboard: Renovate opens the pull request at its next run (daily, about 5 am), or at once if you run its workflow on GitHub (Actions, Renovate, Run workflow)')}">${{pr:'Review',approval:'Approve',schedule:'Get now',checks:'Checking',approved:'Approved'}[it.wait]||'Open'} ↗</a>`:''}
function drawUpgrades(){const rows=upRows(),now=ST.time;
 const ts=BOXES.map(n=>(B(n).upgrades||{}).t).filter(Boolean),errs=BOXES.flatMap(n=>((B(n).upgrades||{}).errors||[]).map(e=>n+': '+e));
 setText('upmeta',ts.length?`${cnt(rows.length,'upgrade')} · listed ${ago(now-Math.min(...ts))} ago · rolls back by itself`+(errs.length?' · '+errs[0]:''):'');
 const head=`<div class="tr th cap"><span></span><span>Upgrade</span><span>Box</span><span>Version</span><span>Verdict</span><span>Restarts</span><span></span></div>`;
 let html;
 if(!ts.length)html=head+`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">No list yet: make upgrades, on each box.</div></div>`;
 else if(!rows.length)html=head+`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">Nothing waiting: every image, pin and engine is current.</div></div>`;
 else{const fold=rows.filter(quiet),names=fold.map(r=>r.it.name||r.it.dep),due=fold.map(r=>(/^due ([^;]+)/.exec(r.it.stage||'')||[])[1]).find(Boolean);
  const more=!fold.length?'':`<div class="tr more" data-upall="1" title="${esc(names.join('\n'))}"><span class="sq"></span>
   <div style="grid-column:2/6"><span class="l"><b class="ink">${UPALL?'Fold the '+cnt(fold.length,'upgrade')+' that need':cnt(fold.length,'more upgrade')+(fold.length>1?' need':' needs')} nothing from you</b></span>
   <span class="l l2">${UPALL?'shown above':esc(names.join(' · '))} · Renovate brings ${fold.length>1?'them':'it'} by itself${due?', due '+esc(due):''}</span></div>
   <div></div><div class="r"><button class="act" type="button">${UPALL?'Fold':'Show'}</button></div></div>`;
  html=head+(UPALL?rows:rows.filter(r=>!quiet(r))).map(r=>{const it=r.it,run=r.run||{},sev=VSEV[it.verdict]||'warn';
  const failed=run.state==='failed'&&now-run.t<86400,done=run.state==='done'&&now-run.t<3600;
  const tip=[it.title||it.dep,'',...(it.why||[]).map(w=>'· '+w),it.affects?'· helper model: '+it.affects:'',
   ...(it.hits||[]).length?['','from the notes:',...it.hits.map(h=>'  '+h)]:[],
   ...(it.also||[]).length?['','also brings:',...it.also.map(h=>'  '+h)]:[],...(it.left||[]).map(l=>'left alone: '+l),
   ...(it.blocked||[]),run.state?'':'',run.note&&(failed||done)?'last run: '+run.note:''].filter((x,i,a)=>x!==''||a[i-1]!=='').join('\n');
  const ver=it.jump==='restart'?'already here':it.frm||it.to?`${esc(it.frm||'?')} → ${esc(it.to||'?')}`:'new builds';
  const line2=failed?`<span class="bad">last run failed: ${esc(run.note||'')}</span>`:done?`done: ${esc(run.note||'')}`
   :esc(it.verdict!=='safe'&&(it.why||[])[0]||it.affects||(it.why||[])[0]||'nothing in the notes touches what the lab uses');
  const rv=Object.entries(r.rs||{}),same=rv.every(([,t])=>t===(rv[0]||[])[1]);
  const rs=!rv.length?'nothing on either box':same?rv[0][1]:rv.map(([n,t])=>n+': '+t).join(' · ');
  return `<div class="tr" title="${esc(tip)}"><span class="sq ${it.verdict==='breaking'||failed?'down':it.action?'on':''}"></span>
   <div><span class="l"><b class="ink">${esc(it.name||it.dep)}</b></span><span class="l l2 cap">${esc(it.stage||'')}</span></div>
   <div class="cap">${r.boxes.length?r.boxes.map(n=>`<span class="boxc">${mark(n,'',12)}${n}</span>`).join(' '):'<span class="mute">repo</span>'}</div>
   <div class="m"><span class="l">${ver}</span><span class="l l2">${esc(it.jump||'')}${it.notes_url?` · <a href="${esc(it.notes_url)}" target="_blank" rel="noopener">notes ↗</a>`:''}</span></div>
   <div><span class="l"><span class="flag ${sev} cap">${esc(it.verdict||'check')}</span></span><span class="l l2">${line2}</span></div>
   <div class="l2 two">${esc(rs)}</div>
   <div class="r">${upAct(r)}</div></div>`}).join('')+more}
 put('upgs',html);
 const el=$('upgs'),key=String(Math.round(innerWidth/40))+(UPALL?'a':''),h=[...el.children].reduce((a,c)=>a+c.offsetHeight,0),
  full=BOXES.every(n=>B(n).upgrades),keep=full?h:Math.max(h,UPH[key]||0);
 if(keep!==UPH[key]){UPH[key]=keep;try{localStorage.setItem('bstar-upg-h',JSON.stringify(UPH))}catch(e){}}
 el.style.minHeight=keep+'px'}
async function upGo(box,id,el){el.disabled=true;el.textContent='Starting';const key=box+'|'+id;UPP[key]=Date.now();
 try{const r=await fetch('/api/upgrade',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({box,id})});if(signin(r))return;
  if(!r.ok){delete UPP[key];el.textContent=((await r.json()).error||'failed').slice(0,16)}}catch(e){delete UPP[key];el.textContent='failed'}setTimeout(refresh,1500)}

function drawUpkeep(){const bk=PM().backup||{};
 const cell=(n,f)=>{const b=B(n);return b.down?'<span class="faint">—</span>':f(n,b.updates||null,PB(n))};
 const rows=[
  ['Up for',(n)=>uptime(n)!=null?upt(uptime(n)):'—'],
  ['Ubuntu updates',(n,u)=>!u?'—':u.security?`<span class="bad">${u.security} security</span>${u.other?` · ${u.other} other`:''}`:u.other?`${u.other} other`:'<span class="good">none</span>'],
  ['Reboot needed',(n,u)=>!u?'—':u.reboot?'<span class="hm">yes</span>':'<span class="good">no</span>'],
  ['Vulnerabilities',(n,u)=>!u?'—':u.critical||u.high?`<span class="${u.critical?'bad':'hm'}">${u.critical} critical · ${u.high} high</span>`:'<span class="good">none fixable</span>'],
  ['Newer images',(n,u)=>!u?'—':u.images||u.restart?`<span class="hm">${u.images}</span>${u.restart?` · ${u.restart} to restart`:''} <span class="mute">· see Upgrades</span>`:'<span class="good">none</span>'],
  ['Firmware',(n,u)=>!u?'—':u.firmware?`<span class="hm">${u.firmware} waiting</span>`:'<span class="good">current</span>'],
  ['Models upstream',(n,u)=>!u||u.models_checked==null?'<span class="mute">not checked yet</span>':u.models||u.models_odd?`<span class="hm">${[u.models?u.models+' newer':'',u.models_odd?u.models_odd+' differ':''].filter(Boolean).join(' · ')}</span>`:'<span class="good">all current</span>'],
  ['Last check · scan',(n,u)=>!u?'—':`${u.checked?ago(ST.time-u.checked):'—'} · ${u.scanned?ago(ST.time-u.scanned):'—'} ago`],
  ['Exporter',(n,u,p)=>p.exporter_age==null?'—':p.exporter_age>300?`<span class="bad">silent ${ago(p.exporter_age)}</span>`:'<span class="good">reporting</span>']];
 setText('hymeta',bk.ts?`backup ${ago(ST.time-bk.ts)} ago · ${gb(bk.bytes)}`:'');
 put('hygiene',`<div class="tr th cap"><span></span>${BOXES.map(n=>`<span>${mark(n,'ph',11)}${n}</span>`).join('')}</div>`+rows.map(([k,f])=>`<div class="tr"><div>${k}</div>${BOXES.map(n=>`<div class="m ink">${mark(n,'ph',11)}${cell(n,f)}</div>`).join('')}</div>`).join(''));
 const pref=['ubuntu','kernel','docker','tailscale','llama-swap','llama.cpp','llama.cpp toolbox','halogen','gufo','loom','strix-halo-engine','stable-diffusion.cpp'];
 const vs=BOXES.map(n=>PB(n).versions||{}),keys=[...new Set(vs.flatMap(v=>Object.keys(v)))].sort((a,b)=>{const i=pref.indexOf(a),j=pref.indexOf(b);return (i<0?99:i)-(j<0?99:j)||a.localeCompare(b)});
 put('versions',`<div class="tr th cap"><span>Component</span>${BOXES.map(n=>`<span>${mark(n,'ph',11)}${n}</span>`).join('')}</div>`+(keys.length?keys.map(k=>{const a=vs[0][k],b=vs[1][k],d=a&&b&&a!==b;
  return `<div class="tr"><div>${esc(k)}</div>${[a,b].map((v,i)=>`<div class="m ${d?'diff':'ink'}" title="${esc(v||'')}">${mark(BOXES[i],'ph',11)}${esc(v||'—')}</div>`).join('')}</div>`}).join(''):'<div class="tr"><div>Prometheus not answering</div><div></div><div></div></div>'))}

const CMDS=[["./host/status.py","Everything at a glance: boxes, downloads, NAS copies, jobs. Add --watch to refresh.","Mac"],
 ["ssh castor","Log in. Same for pollux. The repo is in ~/binarystar.","Mac"],
 ["make key APP=zed","New gateway key for an app.","pollux"],
 ["make bench MODEL=gpt-oss-120b","Speed test a model; the result appears in Grafana and the Models table.","either box"],
 ["./cluster/rpc-worker.sh","Lend pollux's GPU to cluster mode, then on castor: ./cluster/serve.sh reap. DeepSeek: the Cluster row's button.","pollux"],
 ["./cluster/down.sh","Leave cluster mode and go back to normal, on both boxes.","both"],
 ["./models/nas.sh list","What is on this box and on the NAS; push and pull copy models.","either box"],
 ["./host/updates.py status","What the last update check and vulnerability scan found.","either box"],
 ["sudo ./host/firewall.sh status","Firewall on or off, and how much it dropped.","either box"]];
// ---- The Assistant page (pollux's assistant, gateway/assistant/) ----------------------------------
// One line per chat page account: its Gmail (host/gmail.py), the phones that take its notifications, its
// reminders, its watcher, its memories and its Morning brief. States and counts only: no mail, and never
// what a reminder or memory says. Each person changes their own on the chat page; Disconnect here revokes
// an account's Gmail at Google (asks twice: a second click within 6 s sends it).
let ADIS=null;   // {id,t}: the first click of a Disconnect
const AWHO=n=>B(n).assistant?n:null;
function inS(s){return s<=0?'now':'in '+ago(s)}
function hm(t){return new Date(t*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}
function drawAssistant(){const n=BOXES.find(AWHO),a=n?B(n).assistant:null,now=Date.now()/1000-SKEW;
 if(ADIS&&now-ADIS.t>6)ADIS=null;
 const ppl=a?a.people:[],uses=ppl.filter(p=>p.uses).length,gm=ppl.filter(p=>p.gmail.connected).length;
 setText('ameta',a?`${cnt(ppl.length,'account')} on the chat page · ${uses} using the Assistant · ${gm} with Gmail${a.updated?' · '+ago(now-a.updated)+' ago':''}`:'');
 const head=`<div class="tr th cap"><span></span><span>Account</span><span>Google</span><span class="r">Phones</span><span>Reminders</span><span>Watcher</span><span class="r">Memories</span><span>Brief</span><span>Check</span><span></span></div>`;
 const dash='<span class="faint">—</span>';
 const row=p=>{const g=p.gmail,u=p.uses;
  const who=(p.owner?'owner':p.role==='admin'?'admin':p.role||'user')+(p.active?' · active '+ago(now-p.active)+' ago':'');
  const mail=g.busy?['<span class="ink">working</span>','host/gmail.py is carrying it out']
   :g.connected&&g.error?[`<span class="red">refused</span>`,esc(g.error)]
   :g.connected?[`<span class="ink">${['read',g.drafts?'drafts':'',g.calendar==='write'?'calendar':g.calendar?'calendar (view)':'',g.drive?'drive (read)':''].filter(Boolean).join(' · ')}</span>`,esc(g.account)]
   :g.error?[`<span class="red">off</span>`,esc(g.error)]:['<span class="mute">not connected</span>','Connect is in their Settings'];
  const rem=!u?[dash,'']:p.reminders?[`${p.reminders} set`,p.next_reminder?'next '+inS(p.next_reminder-now):'']:['<span class="mute">none</span>',''];
  const wt=!u?[dash,'']:p.watcher==='paused'?['<span class="ink">paused</span>','until '+hm(p.paused_until)]:p.watcher==='off'?['<span class="mute">off</span>','']
   :[`<span class="ink">on</span><span class="mute"> · quiet ${esc(p.quiet)}</span>`,[p.mail_watch&&g.connected?'mail':'',p.meetings?'meetings':''].filter(Boolean).join(' · ')+` · ${p.sent_today}/${p.daily_limit} today`];
  const br=p.brief?[p.brief_next?hm(p.brief_next):'on',p.brief_next?inS(p.brief_next-now):'']:['<span class="mute">off</span>',g.connected?'':'made at Connect'];
  const c=p.check,ck=!u?[dash,'']:!c?['<span class="mute">not yet</span>','a minute after start']
   :c.ok?[`<span class="ink">ok</span><span class="mute"> · ${c.calls} calls</span>`,ago(now-c.t)+' ago']
   :[`<span class="red">${c.failed.length} failed</span>`,esc(c.failed.map(f=>f.name).join(', '))];
  const sure=ADIS&&ADIS.id===p.id;
  const btn=g.busy?'<button class="act" disabled>Working</button>':g.connected?`<button class="act" data-adis="${esc(p.id)}" title="Revokes ${esc(p.name||'this account')}'s Gmail at Google and deletes it from pollux. They can Connect again in their Settings.">${sure?'Sure?':'Disconnect'}</button>`:'';
  const two=(x,y,cls='')=>`<div class="${cls}"><span class="l">${x}</span><span class="l2">${y||'&nbsp;'}</span></div>`;
  return `<div class="tr"><span class="sq ${g.connected&&g.error?'down':g.connected?'on':''}"></span>`+
   two(`<span class="ink">${esc(p.name||p.id.slice(0,8))}</span>`,`<span class="cap">${esc(who)}</span>`)+two(mail[0],mail[1])+
   `<div class="r m">${u?p.devices:dash}</div>`+two(rem[0],rem[1],'m')+two(wt[0],wt[1],'m')+
   `<div class="r m" title="${u?`${p.about_you} about them`:''}">${u?p.memories:dash}</div>`+two(br[0],br[1],'m')+`<div class="m" title="${c&&!c.ok?esc(c.failed.map(f=>f.name+': '+f.note).join('\n')):''}"><span class="l">${ck[0]}</span><span class="l2">${ck[1]||'&nbsp;'}</span></div><div class="act">${btn}</div></div>`};
 put('accts',head+(a?(ppl.length?ppl.map(row).join(''):`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">No accounts yet: the assistant lists the chat page's accounts every 5 minutes.</div></div>`)
  :`<div class="tr"><span></span><div class="mute" style="grid-column:2/-1">${BOXES.every(x=>B(x).down)?'—':'The assistant runs on pollux: make gateway there (docs: Assistant).'}</div></div>`));
 const ok=(t)=>`<span class="good">${t}</span>`,bad=t=>`<span class="bad">${t}</span>`;
 const rows=!a?[]:[
  ['Google OAuth client',a.client?ok('set · kept encrypted on pollux'):bad('none · make gmail-client')],
  ['Redirect URI',a.redirect_uri?`<code>${esc(a.redirect_uri)}</code>`:'—'],
  ['Who can connect','any Google account · the app must be In production'],
  ['User cap','each new Google account uses one of 100, for good'],
  ['Tokens renewed',a.gmail_t?ago(now-a.gmail_t)+' ago · every 30 min':'—'],
  ['Refused now',(()=>{const r=ppl.filter(p=>p.gmail.connected&&p.gmail.error).length;return r?bad(cnt(r,'account')):ok('none')})()],
  ['Daily check',`each account's read-only tools at 06:30, and a minute after each start · <button class="act" data-acheck${ACHK&&now-ACHK<45?' disabled>Checking':'>Check now'}</button>`],
  ['Where people change theirs','chat page Settings: Preferences (Gmail, notifications) · Personalization (Memory)']];
 put('asetup',rows.map(([k,v])=>`<div class="tr"><div>${k}</div><div class="m ink">${v}</div></div>`).join(''));
 put('acmds',ACMDS.map(c=>`<div class="tr"><div><kbd data-copy="${esc(c[0])}" title="Copy">${esc(c[0])}</kbd></div><div class="mute">${esc(c[1])}</div></div>`).join(''))}
const ACMDS=[["sudo ./host/gmail.py status","Each account's Gmail, and how long its token has left"],
 ["make gmail-client","Set or replace the Google OAuth client (prints the redirect URI)"],
 ["make gmail-logout","Disconnect every account's Gmail"],
 ["docker logs assistant","Tool calls by name and time, never mail or whose"]];
let ACHK=0;
async function assistantCheck(el){ACHK=Date.now()/1000-SKEW;drawAssistant();
 try{const r=await fetch('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want:'check'})});if(signin(r))return;
  if(!r.ok){ACHK=0;drawAssistant();return}}catch(e){ACHK=0;drawAssistant();return}
 for(const t of [15000,35000,50000])setTimeout(()=>{refresh();if(PAGE==='assistant')drawAssistant()},t)}
async function assistantDisconnect(id,el){const now=Date.now()/1000-SKEW;
 if(!ADIS||ADIS.id!==id||now-ADIS.t>6){ADIS={id,t:now};drawAssistant();setTimeout(()=>{if(PAGE==='assistant')drawAssistant()},6100);return}
 ADIS=null;el.disabled=true;el.textContent='Working';
 try{const r=await fetch('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({want:'disconnect',user:id})});if(signin(r))return;
  if(!r.ok){el.textContent=((await r.json()).error||'failed').slice(0,10);return setTimeout(drawAssistant,4000)}}catch(e){el.textContent='failed'}setTimeout(refresh,1500)}

function drawCmds(){put('cmds',CMDS.map(c=>`<div class="tr"><div><kbd data-copy="${esc(c[0])}" title="Copy">${esc(c[0])}</kbd></div><div class="mute">${esc(c[1])}</div><div class="cap mute r">${esc(c[2])}</div></div>`).join(''))}

// ---- Clock and freshness -------------------------------------------------------------------
let SKEW=0;
function tick(){const now=Date.now()/1000,age=ST?Math.max(0,now-ST.time-SKEW):null;
 setText('clock',new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})+' · '+HOST);
 setText('age',age==null?'checking':age>20?`stale · last update ${Math.round(age)} s ago`:`live · updated ${Math.round(age)} s ago`)}

// ---- Clicks: copy, select a model, tabs, load and unload -----------------------------------
function copy(t,el){const was=el.textContent,done=()=>{el.textContent='Copied';setTimeout(()=>el.textContent=was,1200)};
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(done);
 const ta=document.createElement('textarea');ta.value=t;ta.style.cssText='position:fixed;opacity:0';document.body.appendChild(ta);ta.select();   // plain HTTP: no clipboard API
 try{document.execCommand('copy');done()}finally{ta.remove()}}
document.addEventListener('click',ev=>{const t=ev.target.closest('[data-copy],[data-ctl],[data-vpn],[data-adis],[data-cl],[data-up],[data-tab],[data-copycode],[data-sel],[data-svc],[data-kind],[data-upall],[data-full],[data-px],[data-pxr],[data-pxc],[data-acheck]');if(!t)return;
 if(t.dataset.px){ev.stopPropagation();setText('pxe','');$('pxd').showModal();return pxDraw()}
 if(t.dataset.pxc)return $('pxd').close();
 if(t.dataset.pxr)return pxSet('remove',t.dataset.pxr,t);
 if(t.dataset.full)return fullDiagram(!FULL);
 if(t.dataset.adis){ev.stopPropagation();return assistantDisconnect(t.dataset.adis,t)}
 if('acheck' in t.dataset){ev.stopPropagation();if(!t.disabled)assistantCheck(t);return}
 if(t.dataset.upall){UPALL=!UPALL;try{localStorage.setItem('bstar-upg-all',UPALL?'1':'0')}catch(e){}return drawUpgrades()}
 if(t.dataset.kind){KIND=t.dataset.kind;try{localStorage.setItem('bstar-kind',KIND)}catch(e){}return drawModels()}
 if(t.dataset.copy!=null){ev.stopPropagation();return copy(t.dataset.copy,t)}
 if(t.dataset.ctl){ev.stopPropagation();return ctl(t.dataset.ctl,t.dataset.id,t)}
 if(t.dataset.vpn){ev.stopPropagation();return vpnSet(t.dataset.vpn,t)}
 if(t.dataset.cl){ev.stopPropagation();return clusterSet(t.dataset.cl,t)}
 if(t.dataset.up){ev.stopPropagation();return upGo(t.dataset.up,t.dataset.uid,t)}
 if(t.dataset.tab){TAB=t.dataset.tab;return drawCall()}
 if(t.dataset.copycode)return copy($('code').textContent,t);
 if(t.dataset.sel){if(t.dataset.sel===SEL)return;const y=t.getBoundingClientRect().top;SEL=t.dataset.sel;drawModels();
  const r=$('models').querySelector(`:scope>.tr[data-sel="${CSS.escape(SEL)}"]`);if(r)scrollBy(0,r.getBoundingClientRect().top-y)}
 if(t.dataset.svc){SVC[t.dataset.svc]=!SVC[t.dataset.svc];drawBoxes()}});

// ---- Pages: five views of this one page (VIEWS in pages.py), one status feed ----------------
// Only the current view is drawn: the others are hidden, and some parts measure their text to fit
// it (the diagram, the upgrades' height), which a hidden part would measure as nothing. A switch
// draws the new view at once from the status already here, with no reload; the address, the tab,
// the title and Back follow.
const PATH={status:'/',connect:'/connect',containers:'/containers',upkeep:'/upkeep',assistant:'/assistant'};
const NAME={status:'Status',connect:'Connect',containers:'Containers',upkeep:'Upkeep',assistant:'Assistant'};
const VIEW={status:()=>{drawKpis();drawDiagram();drawBoxes()},connect:()=>{drawModels();drawEndpoints()},
            containers:()=>drawContainers(),upkeep:()=>{drawUpkeep();drawUpgrades()},assistant:()=>drawAssistant()};
let PAGE=VIEW[document.documentElement.dataset.page]?document.documentElement.dataset.page:'status';
function draw(){drawAttention();VIEW[PAGE]();pxDraw();tick()}
function go(pg,push){if(!VIEW[pg])pg='status';if(FULL&&pg!=='status')fullDiagram(false);
 if(pg!==PAGE){PAGE=pg;document.documentElement.dataset.page=pg;
  document.title=(pg==='status'?'':NAME[pg]+' · ')+'Binary Star';
  document.querySelectorAll('.bar [data-nav]').forEach(a=>a.dataset.nav===pg?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current'));
  for(const k in SEEN)delete SEEN[k];for(const k in FIT)delete FIT[k];   // drawn afresh, measured while shown
  if(ST)draw()}
 if(push){history.pushState(null,'',PATH[pg]);scrollTo(0,0)}}
document.addEventListener('click',ev=>{const a=ev.target.closest('a[data-nav]');
 if(!a||ev.button||ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey)return;ev.preventDefault();go(a.dataset.nav,true)});
addEventListener('popstate',()=>go({'/':'status','/index.html':'status','/connect':'connect','/containers':'containers','/upkeep':'upkeep','/assistant':'assistant'}[location.pathname]||'status',false));
// Signed out (the 30 days ran out, or a new password): back through the sign-in page to here.
function signin(r){if(r.status!==401)return false;location.href='/login?next='+encodeURIComponent(location.pathname+location.search);return true}
async function refresh(){try{const r=await fetch('/api/status',{cache:'no-store'});if(signin(r))return;ST=await r.json();SKEW=Date.now()/1000-ST.time}catch(e){}draw()}
setText('foot','served by '+HOST);
try{if(ST)SKEW=Date.now()/1000-ST.time;drawDiagramOnce();drawCmds();if(ST)draw()}finally{document.documentElement.classList.add('drawn')}
if(!ST)refresh();
WIDE.addEventListener('change',()=>{if(ST&&PAGE==='containers')drawContainers()});
function redrawDiagram(){drawDiagramOnce();for(const k in SEEN)if(/^d(sw|mem)-/.test(k))delete SEEN[k];if(ST&&PAGE==='status')drawDiagram()}
NARROW.addEventListener('change',redrawDiagram);
// Full screen: the section is lifted over the page (a spacer keeps its place), in the browser's own
// full screen where it has one (not on an iPhone); Esc, Close, the browser leaving full screen, or
// another page closes it.
let DGSP=null;
function fullDiagram(on){if(on===FULL)return;const sec=$('dgsec');
 if(on){DGSP=document.createElement('div');DGSP.style.height=sec.offsetHeight+'px';DGSP.style.marginTop=getComputedStyle(sec).marginTop;sec.before(DGSP);FULL=true;sec.classList.add('full');
  document.documentElement.style.overflow='hidden';try{const r=document.documentElement.requestFullscreen;if(r&&!document.fullscreenElement)r.call(document.documentElement).catch(()=>{})}catch(e){}}
 else{FULL=false;sec.classList.remove('full');if(DGSP){DGSP.remove();DGSP=null}document.documentElement.style.overflow='';
  if(document.fullscreenElement&&document.exitFullscreen)document.exitFullscreen().catch(()=>{})}
 $('dgfull').textContent=on?'Close':'Full screen';redrawDiagram()}
addEventListener('keydown',e=>{if(e.key==='Escape'&&FULL)fullDiagram(false)});
document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement&&FULL)fullDiagram(false)});
// every second while a box is answering (its live tokens change by the second), every 3 s otherwise
(function poll(){setTimeout(()=>{if(!document.hidden)refresh();poll()},BOXES.some(n=>(OPEN(n)||[]).length)?1000:3000)})();setInterval(tick,1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
