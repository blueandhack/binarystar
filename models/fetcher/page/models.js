// Node marks (assets/logo/*-small-mono.svg): pollux is the disc split by the ring, castor the ring holding the sliver.
const MARK={"pollux":{"vb":"30 12 96 96","d":"M92.12 16.22A46 46 0 1 0 92.12 103.78A53 53 0 0 1 92.12 16.22ZM110.12 27.08A46 46 0 0 1 110.12 92.92A35 35 0 0 1 110.12 27.08Z"},"castor":{"vb":"70 9 104 104","d":"M71 60a51 51 0 1 0 102 0a51 51 0 1 0 -102 0ZM85 60a37 37 0 1 0 74 0a37 37 0 1 0 -74 0ZM113.12 30.3A46 46 0 0 1 113.12 89.7A31 31 0 0 1 113.12 30.3Z"}};
function mark(n,st,px){const m=MARK[n];return m?`<svg class="mk ${n} ${st}" viewBox="${m.vb}" width="${px}" height="${px}" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="${m.d}"/></svg>`:''}

let BOXES=[],TARGET=null,SELF=null,LAST=null,SEL=null;const $=id=>document.getElementById(id);
const gb=b=>b>=1e12?(b/1e12).toFixed(2)+' TB':b>=1e9?(b/1e9).toFixed(1)+' GB':(b/1e6).toFixed(0)+' MB';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const dur=s=>s==null?'':s>=3600?Math.floor(s/3600)+' h '+Math.round(s%3600/60)+' min':s>=60?Math.round(s/60)+' min':Math.round(s)+' s';
// The hub serves this page at /models/ and asks for its password; when the sign-in runs out, go
// through its sign-in page and come back here.
function signin(r){if(r.status!==401)return false;location.href='/login?next='+encodeURIComponent(location.pathname+location.search);return true}
async function api(box,path,body,ms){const o=body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{};
 if(ms)o.signal=AbortSignal.timeout(ms);let r;try{r=await fetch(`api/box/${box}${path}`,o)}catch(e){throw new Error(e.name==='TimeoutError'?`${box} did not answer in ${ms/1000}s`:e.message)}
 if(signin(r))throw new Error('signed out');const j=await r.json().catch(()=>({error:r.statusText}));if(!r.ok)throw new Error(j.error||r.statusText);return j}
async function init(){const br=await fetch('api/boxes');if(signin(br))return;const b=await br.json();BOXES=b.boxes;TARGET=SELF=b.self;drawSeg();loop();liveLoop();loadLib();
 $('q').addEventListener('input',drawLib);setInterval(()=>{if(!document.hidden&&!OPEN.size)loadLib()},60000);
 $('url').addEventListener('keydown',e=>{if(e.key==='Enter')doCheck()})}
function drawSeg(){$('boxSeg').innerHTML=BOXES.map(b=>`<button class="${b===TARGET?'on':''}" onclick="pick('${b}')">${b}</button>`).join('')}
function pick(b){TARGET=b;drawSeg();if(LAST)doCheck()}
async function doCheck(){const url=$('url').value.trim();if(!url)return;$('checkBtn').disabled=true;
 $('result').innerHTML=`<div class="msg wait">Checking on ${esc(TARGET)}</div>`;
 try{LAST=await api(TARGET,'/api/check?url='+encodeURIComponent(url));
  SEL=(LAST.options.find(o=>o.selected)||LAST.options.find(o=>!o.mmproj&&o.fits==='one box'&&/Q4_K_M|Q4_K_XL/i.test(o.label))||LAST.options.find(o=>!o.mmproj&&o.fits==='one box')||LAST.options[0]||{}).pattern;drawResult()}
 catch(e){LAST=null;$('result').innerHTML=`<div class="msg err">${esc(e.message)}</div>`}finally{$('checkBtn').disabled=false}}
function tags(o,box){const t=[];
 t.push(o.fits==='one box'?'<span class="tag t-ok">fits one box</span>':o.fits==='cluster mode'?'<span class="tag t-warn">cluster mode</span>':
  o.fits==='vision add-on'?'<span class="tag t-info">vision add-on</span>':'<span class="tag t-bad">too big</span>');
 if(o.tight)t.push('<span class="tag t-warn" title="Little memory left for context. Use a smaller -c or an 8-bit context cache.">tight</span>');
 if(o.here)t.push(`<span class="tag t-ok">on ${esc(box)}</span>`);if(o.on_nas)t.push('<span class="tag t-info">on NAS</span>');return t.join('')}
function selOpt(i){SEL=LAST.options[i].pattern;drawResult()}
function drawResult(){const r=LAST;let h=`<div class="repo"><h3>${esc(r.repo)}</h3><a href="https://huggingface.co/${esc(r.repo)}" target="_blank" rel="noopener">Open on Hugging Face</a></div>
 <div class="meta">${r.downloads==null?'downloads not tracked':r.downloads.toLocaleString()+' downloads'} · ${r.likes} likes${r.license?' · '+esc(r.license)+' license':''}${r.gated?' · gated':''} · ${gb(r.free)} free on ${esc(r.box)}</div>`;
 if(!r.options.length){h+=r.safetensors_only?`<div class="msg err">No GGUF files here, and llama.cpp needs GGUF. <a href="${r.search}" target="_blank" rel="noopener">Search for a GGUF version</a>;
  unsloth, bartowski and mradermacher publish most of them.</div>`:'<div class="msg err">No GGUF files in this repo.</div>';$('result').innerHTML=h;return}
 h+='<div class="opts">'+r.options.map((o,i)=>`<div class="opt ${o.pattern===SEL?'sel':''}" onclick="selOpt(${i})">
  <input type="radio" name="opt" ${o.pattern===SEL?'checked':''}><div><div class="name">${esc(o.label)}</div>
  <div class="sub">${o.files.length} file${o.files.length>1?'s':''}${o.parts?', joined after download':''}</div></div>
  <div class="tags">${tags(o,r.box)}</div><div class="size">${gb(o.bytes)}</div></div>`).join('')+'</div>';
 const o=r.options.find(o=>o.pattern===SEL);
 if(o){const room=o.bytes<=r.free,nas=o.on_nas&&!o.here;h+=`<div class="actions">
  <span class="picked">Selected <b>${esc(o.label)}</b></span>
  ${nas?`<button onclick="go('nas')">Copy from NAS to ${esc(r.box)}</button>`:''}
  <button class="${nas?'quiet':''}" ${(!room||o.here)?'disabled':''} onclick="go('hf')">${o.here?'Already on '+esc(r.box):'Download '+gb(o.bytes)+' to '+esc(r.box)}</button>
  ${!room?'<span class="tag t-bad">not enough space</span>':''}
  ${o.fits==='cluster mode'?'<span class="meta">Cluster mode runs from castor, so download it there.</span>':''}</div>`}
 $('result').innerHTML=h}
async function go(source){try{await api(TARGET,'/api/download',{repo:LAST.repo,pattern:SEL,source,push_nas:$('pushNas').checked});
 $('result').insertAdjacentHTML('beforeend',`<div class="msg ok">Queued on ${esc(TARGET)}. Progress is under Downloads.</div>`);refresh()}
 catch(e){$('result').insertAdjacentHTML('beforeend',`<div class="msg err">${esc(e.message)}</div>`)}}
let NOTE='';
async function act(box,what,repo,pattern,source,push_nas){try{const r=await api(box,'/api/'+what,{repo,pattern,source,push_nas});
 if(what==='serve')NOTE=r.already?`Already on ${box}'s model list as ${r.id}.`:`Added to ${box} as ${r.id}. Use it at http://${box}:8080/v1 now. To reach it through the gateway, also add it to gateway/litellm.yaml.`;refresh()}
 catch(e){NOTE='Error: '+e.message;refresh()}}
const ACTIVE=['queued','downloading','checking','joining','copying to NAS','copying from NAS','downloading (pull.sh)'];
function stTag(s){return s==='done'?'t-ok':s==='failed'?'t-bad':['cancelled','queued','deleted'].includes(s)?'t-off':'t-info'}
// next refresh starts 3s after the last one finished (15s while the tab is hidden), so slow answers never pile up
async function loop(){try{await refresh()}catch(e){}setTimeout(loop,document.hidden?15000:3000)}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
// each box is drawn as soon as it answers, so a slow box never holds back the other one
const STATE={};
async function refresh(){await Promise.all(BOXES.map(async b=>{try{const [inf,jobs]=await Promise.all([api(b,'/api/info',null,6000),api(b,'/api/jobs',null,6000)]);STATE[b]={info:inf,jobs}}
 catch(e){STATE[b]={info:{box:b,error:e.message},jobs:(STATE[b]||{}).jobs||[]}}draw()}))}
let JOBALL=false;try{JOBALL=localStorage.getItem('fetcher-jobs-all')==='1'}catch(e){}
function draw(){const infos=Object.values(STATE).map(s=>s.info),all=Object.values(STATE).flatMap(s=>s.jobs);
 $('boxes').innerHTML=infos.sort((a,b)=>a.box.localeCompare(b.box)).map(i=>`<section class="card">${i.error?`<div class="boxcard"><h3>${mark(i.box,'down',24)}${esc(i.box)}</h3><span class="tag t-bad">unreachable</span></div><div class="sub">${esc(i.error)}</div>`:
  `<div class="boxcard"><h3>${mark(i.box,'ready',24)}${esc(i.box)}</h3><span class="meta">${gb(i.free)} free of ${gb(i.size)}</span></div>
  <div class="meter done"><i style="width:${(100*(1-i.free/i.size)).toFixed(1)}%"></i></div>
  <div class="sub" style="margin-top:10px">${i.nas?'NAS connected':'NAS not reachable'} · ${i.token?'Hugging Face token set':'No Hugging Face token'}</div>
  <div class="live" data-live="${esc(i.box)}">${liveLine(i.box)}</div>`}</section>`).join('');
 all.sort((a,b)=>(ACTIVE.includes(b.status)-ACTIVE.includes(a.status))||(b.started||0)-(a.started||0));
 let h=NOTE?`<div class="msg ${NOTE.startsWith('Error')?'err':'ok'}" style="margin:0 0 16px">${esc(NOTE)} <button class="link" onclick="NOTE='';refresh()">Dismiss</button></div>`:'';
 if(!all.length){$('jobs').innerHTML=h+'<div class="empty">Nothing downloaded yet.</div>';return}
 // Downloads that finished (or were deleted; older records only say when they started) more than a day ago fold into one row, opened on a click;
 // the browser keeps the choice. Running, queued, failed and stopped ones always show.
 const old=j=>['done','deleted'].includes(j.status)&&Date.now()/1000-(j.finished||j.started||Date.now()/1000)>86400,folded=all.filter(old);
 const fold=!folded.length?'':`<tr class="fold" onclick="JOBALL=!JOBALL;try{localStorage.setItem('fetcher-jobs-all',JOBALL?'1':'0')}catch(e){}draw()"><td colspan="4">
  <div class="name">${JOBALL?'Fold the '+folded.length+' earlier download'+(folded.length>1?'s':''):folded.length+' earlier download'+(folded.length>1?'s':'')}</div>
  <div class="sub">${JOBALL?'shown above':'finished more than a day ago · '+esc([...new Set(folded.map(j=>j.repo.split('/').pop()))].slice(0,4).join(' · '))+(folded.length>4?' …':'')}</div></td>
  <td style="text-align:right"><button class="quiet sm" type="button">${JOBALL?'Fold':'Show'}</button></td></tr>`;
 h+='<table><tr><th>Model</th><th style="width:32%">Progress</th><th style="text-align:right">Speed</th><th style="text-align:right">Left</th><th></th></tr>'+(JOBALL?all:all.filter(j=>!old(j))).map(j=>{
  const pct=j.total?Math.min(100,100*j.have/j.total):0,cls=j.status==='done'?'done':j.status==='failed'?'failed':j.status==='queued'?'queued':'';
  const mine=j.by==='fetcher',a=(w,label,cls2,extra='')=>`<button class="${cls2} sm" onclick="act('${esc(j.box)}','${w}','${esc(j.repo)}','${esc(j.pattern)}'${extra})">${label}</button>`;
  return `<tr><td><div class="name">${esc(j.repo)}</div><div class="sub">${esc(j.pattern)} · ${esc(j.box)}${j.source==='nas'?' · from NAS':j.source==='box'?' · to NAS':''}${mine?'':' · pull.sh'}</div></td>
  <td><div class="row" style="gap:8px"><span class="tag ${stTag(j.status)}">${esc(j.status.replace(' (pull.sh)',''))}</span><span class="sub">${j.status==='deleted'?gb(j.total):`${gb(j.have)} of ${gb(j.total)} · ${pct.toFixed(1)}%`}</span></div>
  <div class="meter ${cls}"><i style="width:${pct.toFixed(1)}%"></i></div>${j.note?`<div class="sub" style="margin-top:6px">${esc(j.note)}</div>`:''}</td>
  <td class="num">${j.rate>0?gb(j.rate)+'/s':''}</td><td class="num">${dur(j.eta)}</td><td style="text-align:right;white-space:nowrap">
  ${mine&&ACTIVE.includes(j.status)?a('cancel','Stop','quiet'):''}
  ${mine&&['failed','cancelled'].includes(j.status)?a('download','Resume','',`,'${j.source}',${!!j.push_nas}`):''}
  ${j.status==='done'&&j.served?`<span class="tag t-ok" title="In ${esc(j.box)}'s llama-swap model list">served on ${esc(j.box)}</span>`:''}
  ${j.status==='done'&&!j.served&&j.total<=104*2**30?a('serve','Serve on '+esc(j.box),'quiet'):''}
  ${mine&&['done','failed','cancelled','deleted'].includes(j.status)?`<button class="link" title="Remove from this list. The files stay." onclick="act('${esc(j.box)}','forget','${esc(j.repo)}','${esc(j.pattern)}')">Remove</button>`:''}
  </td></tr>`}).join('')+fold+'</table>';$('jobs').innerHTML=h;
 $('updated').textContent='Updated '+new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})}
// ---------------------------------------------------------------- live
// What each box's models are doing this second, from the hub (/api/live: the engines' own token
// counts, read every second while a request is open): asked every second while a box is answering,
// every 3 s otherwise. Nothing shows when the page is opened without the hub (no /api/live).
const LIVE={},fmtN=v=>v>=1e5?Math.round(v/1e3)+'k':Math.round(v).toLocaleString('en-US'),tps=v=>v>=100?Math.round(v)+'':v.toFixed(1);
function liveLine(b){const l=LIVE[b];if(!l)return '';if(l.down)return 'Live: no answer';
 if(l.engine_test&&!l.llm)return '<b>Engine test</b> · models offline';
 if(l.cluster&&!l.llm)return '<b>Cluster mode</b> · lent to the cluster';
 const ms=Object.entries(l.live||{}),more=a=>a.length>1?` · +${a.length-1}`:'';
 const wr=ms.filter(([,m])=>m.written).sort((a,b)=>(b[1].tps||0)-(a[1].tps||0));
 if(wr.length){const sp=wr.reduce((a,[,m])=>a+(m.tps||0),0),n=wr.reduce((a,[,m])=>a+m.written,0);
  return `<b>Writing</b> · ${esc(wr[0][0])}${more(wr)} · <b>${tps(sp)} tok/s</b> · ${fmtN(n)} tokens`}
 const rd=ms.filter(([,m])=>m.reading);
 if(rd.length){const n=rd.reduce((a,[,m])=>a+(m.read||0),0),sp=rd.some(([,m])=>m.read_tps!=null)?rd.reduce((a,[,m])=>a+(m.read_tps||0),0):null,c=rd.reduce((a,[,m])=>a+(m.cached||0),0);
  return `<b>Reading</b> · ${esc(rd[0][0])}${more(rd)} · ${fmtN(n)} read${sp!=null?` · <b>${tps(sp)}/s</b>`:''}${c?` · ${fmtN(c)} cached`:''}`}
 const open=[...new Set(l.open||[])];
 if(open.length)return `<b>Working</b> · ${esc(open[0])}${more(open)}`;
 const ld=(l.loaded||[]).length;return `Idle · ${ld} model${ld===1?'':'s'} in memory`}
function paintLive(){document.querySelectorAll('[data-live]').forEach(el=>{const h=liveLine(el.dataset.live);if(el.innerHTML!==h)el.innerHTML=h})}
async function liveLoop(){let busy=false;
 try{const r=await fetch('/api/live',{cache:'no-store'});if(r.ok){Object.assign(LIVE,await r.json());paintLive();busy=Object.values(LIVE).some(l=>(l.open||[]).length)}}catch(e){}
 setTimeout(liveLoop,document.hidden?15000:busy?1000:3000)}
// ---------------------------------------------------------------- library
// Each box lists its own models; this box also lists the NAS. A version counts as "on" a place
// when that place holds all of its bytes; a smaller copy is still being downloaded or copied.
const LIBS={},CARD={},OPEN=new Set();let LIBNOTE='',ACTS=[];
async function loadLib(){await Promise.all(BOXES.map(async b=>{try{LIBS[b]=await api(b,'/api/library'+(b===SELF?'?nas=1':''),null,15000)}
 catch(e){LIBS[b]={box:b,error:e.message,local:[]}}}));drawLib();
 const s=LIBS[SELF]||{};if(s.nas_ok&&s.nas==null)setTimeout(loadLib,4000);else prefetch()}
function libModels(){const m={},add=(where,list)=>(list||[]).forEach(x=>{const e=m[x.repo]||(m[x.repo]={repo:x.repo,v:{},served:{}});
  if(x.served)e.served[where]=1;x.versions.forEach(v=>{const k=v.pattern,ev=e.v[k]||(e.v[k]={label:v.label,pattern:k,bytes:0,at:{},package:!!v.package,mmproj:!!v.mmproj});
  ev.bytes=Math.max(ev.bytes,v.bytes);ev.at[where]=v.bytes})});
 add('NAS',(LIBS[SELF]||{}).nas);BOXES.forEach(b=>add(b,(LIBS[b]||{}).local));
 return Object.values(m).filter(e=>Object.keys(e.v).length).sort((a,b)=>a.repo.split('/')[1].localeCompare(b.repo.split('/')[1]))}
const full=(v,w)=>v.at[w]!=null&&v.at[w]>=v.bytes*0.999;
const fmtP=p=>!p?'':p>=1e9?(p/1e9).toFixed(p<1e10?1:0)+'B':Math.round(p/1e6)+'M';
const fmtC=n=>!n?'':n>=1048576?(n/1048576).toFixed(n%1048576?1:0)+'M':Math.round(n/1024)+'k';
const fmtD=s=>s?new Date(s).toLocaleDateString([], {year:'numeric',month:'short',day:'numeric'}):'';
function where(e){const places=['NAS',...BOXES],t=[];places.forEach(p=>{const vs=Object.values(e.v),n=vs.filter(v=>full(v,p)).length,part=vs.some(v=>v.at[p]!=null&&!full(v,p));
  if(n||part)t.push(`<span class="tag ${p==='NAS'?'t-info':part&&!n?'t-warn':'t-ok'}">${esc(p)}${part&&!n?' partial':''}</span>`)});
 BOXES.forEach(b=>{if(e.served[b])t.push(`<span class="tag t-ok" title="In ${esc(b)}'s llama-swap model list">served on ${esc(b)}</span>`)});return t.join('')}
let LIBALL=false;try{LIBALL=localStorage.getItem('fetcher-lib-all')==='1'}catch(e){}
function drawLib(){const q=$('q').value.trim().toLowerCase(),all=libModels(),nas=(LIBS[SELF]||{}).nas;
 const list=all.filter(e=>!q||(e.repo+' '+((CARD[e.repo]||{}).architecture||'')).toLowerCase().includes(q));
 // Models only on the NAS (on neither box) fold into one row, opened on a click and kept in this
 // browser; a search always looks through every model.
 const nasOnly=e=>!BOXES.some(b=>e.served[b]||Object.values(e.v).some(v=>v.at[b]!=null)),folded=q?[]:list.filter(nasOnly);
 const shown=q||LIBALL?list:list.filter(e=>!nasOnly(e));
 const fold=!folded.length?'':`<div class="lrow fold" onclick="LIBALL=!LIBALL;try{localStorage.setItem('fetcher-lib-all',LIBALL?'1':'0')}catch(e){}drawLib()"><div>
  <div class="lname">${LIBALL?'Fold the '+folded.length+' model'+(folded.length>1?'s':'')+' only on the NAS':folded.length+' more model'+(folded.length>1?'s':'')+' only on the NAS'}</div>
  <div class="sub">${LIBALL?'shown above':esc(folded.map(e=>e.repo.split('/')[1]).slice(0,4).join(' · '))+(folded.length>4?' …':'')}</div></div>
  <div class="tags"></div><div class="size">${gb(folded.reduce((s,e)=>s+Math.max(...Object.values(e.v).map(v=>v.bytes)),0))}</div><span class="chev">${LIBALL?'−':'+'}</span></div>`;
 const onNas=all.reduce((s,e)=>s+Object.values(e.v).reduce((t,v)=>t+(v.at.NAS||0),0),0);
 $('libsum').textContent=`${all.length} models${nas?' · '+gb(onNas)+' on the NAS':(LIBS[SELF]||{}).nas_ok===false?' · NAS not reachable':' · reading the NAS'}`;
 $('libnote').innerHTML=LIBNOTE?`<div class="msg ${LIBNOTE.startsWith('Error')?'err':'ok'}">${esc(LIBNOTE)} <button class="link" onclick="LIBNOTE='';drawLib()">Dismiss</button></div>`:'';
 const down=BOXES.filter(b=>(LIBS[b]||{}).error);
 ACTS=[];$('lib').innerHTML=(down.length?`<div class="msg err">${down.map(b=>esc(b)+': '+esc(LIBS[b].error)).join('; ')}</div>`:'')+
  (list.length?shown.map(e=>{const c=CARD[e.repo]||{},[org,name]=e.repo.split('/'),vs=Object.values(e.v),open=OPEN.has(e.repo);
   const sub=[org,vs.length+' version'+(vs.length>1?'s':''),c.architecture,fmtP(c.params)&&fmtP(c.params)+' parameters',c.loom?'Loom':''].filter(Boolean).join(' · ');
   return `<div class="lrow ${open?'open':''}" onclick="toggle(${JSON.stringify(e.repo).replace(/"/g,'&quot;')})"><div><div class="lname">${esc(name)}</div><div class="sub">${esc(sub)}</div></div>
   <div class="tags">${where(e)}</div><div class="size">${gb(Math.max(...vs.map(v=>v.bytes)))}</div><span class="chev">${open?'−':'+'}</span></div>
   ${open?`<div class="ldetail" data-repo="${esc(e.repo)}">${detail(e)}</div>`:''}`}).join('')+fold:`<div class="empty">${q?'No model matches.':'No models yet.'}</div>`)}
// The card is read where the model is: this box if it or the NAS has it, else the box that does.
function cardBox(repo){const e=libModels().find(x=>x.repo===repo);if(!e)return SELF;const vs=Object.values(e.v),has=p=>vs.some(v=>v.at[p]!=null);
 return has(SELF)||has('NAS')?SELF:BOXES.find(has)||SELF}
function toggle(repo){OPEN.has(repo)?OPEN.delete(repo):OPEN.add(repo);drawLib();if(OPEN.has(repo)&&!CARD[repo])getCard(repo)}
async function getCard(repo){try{CARD[repo]=await api(cardBox(repo),'/api/card?repo='+encodeURIComponent(repo),null,60000)}catch(e){CARD[repo]={error:e.message}}
 const el=document.querySelector(`.ldetail[data-repo="${CSS.escape(repo)}"]`),e=libModels().find(x=>x.repo===repo);if(el&&e)el.innerHTML=detail(e)}
async function prefetch(){for(const e of libModels())if(!CARD[e.repo]){try{CARD[e.repo]=await api(cardBox(e.repo),'/api/card?repo='+encodeURIComponent(e.repo),null,60000)}catch(x){}}
 if(!OPEN.size)drawLib()}
function act2(i){const [box,what,repo,pattern,source,msg]=ACTS[i];LIBNOTE='';
 api(box,'/api/'+what,{repo,pattern,source,push_nas:source==='box'}).then(r=>{LIBNOTE=what==='serve'?(r.already?`Already on ${box}'s model list as ${r.id}.`:
  `Added to ${box} as ${r.id}: use it at http://${box}:8080/v1. For the gateway, also add it to gateway/litellm.yaml.`):msg;refresh();loadLib()})
  .catch(x=>{LIBNOTE='Error: '+x.message;drawLib()})}
function btn(label,a){ACTS.push(a);return `<button class="quiet sm" onclick="event.stopPropagation();act2(${ACTS.length-1})">${esc(label)}</button>`}
function detail(e){const c=CARD[e.repo],vs=Object.values(e.v),[org,name]=e.repo.split('/');let h='';
 const hf=c&&c.hf_repo?`<a href="https://huggingface.co/${esc(c.hf_repo)}" target="_blank" rel="noopener">Open on Hugging Face</a>`:'';
 h+=`<div class="dhead"><h3>${esc(c&&c.loom&&c.loom.name||name)}</h3>${hf}</div>`;
 if(!c)h+='<div class="msg wait">Loading the model card</div>';
 else if(c.error)h+=`<div class="msg err">${esc(c.error)}</div>`;
 else{const L=c.loom,f=[['Made by',org==='loom'?'loom-fun (Loom package)':c.local?'Built on these boxes'+(c.hf_repo?', published as '+c.hf_repo:''):org],['Architecture',c.architecture],['Parameters',fmtP(c.params)],
   ['Context',fmtC(L&&L.context||c.context)+(L&&L.context?' (package)':c.context?' (trained)':'')],['License',c.license],['Task',c.pipeline],
   ['Base model',(L&&L.base?[L.base]:c.base_model||[]).map(b=>`<a href="https://huggingface.co/${esc(b)}" target="_blank" rel="noopener">${esc(b)}</a>`).join('<br>'),1],
   ['Updated',fmtD(c.updated)],['Downloads',c.downloads!=null?Number(c.downloads).toLocaleString():c.dl_checked?'not tracked by Hugging Face':''],['Likes',c.likes!=null?String(c.likes):''],
   ...(L?[['Loom model id',L.id],['Presets',(L.presets||[]).join(', ')],['Reply limit',L.max_tokens?Number(L.max_tokens).toLocaleString()+' tokens':'']]:[])];
  h+='<dl class="facts">'+f.filter(x=>x[1]).map(([k,v,raw])=>`<div><dt>${k}</dt><dd>${raw?v:esc(v)}</dd></div>`).join('')+'</dl>'}
 h+='<table class="vers"><tr><th>Version</th><th style="text-align:right">Size</th><th>Where</th><th></th></tr>'+vs.sort((a,b)=>a.bytes-b.bytes).map(v=>{
  const tg=['NAS',...BOXES].filter(p=>v.at[p]!=null).map(p=>full(v,p)?`<span class="tag ${p==='NAS'?'t-info':'t-ok'}">${esc(p)}</span>`:
   `<span class="tag t-warn">${esc(p)} ${Math.floor(100*v.at[p]/v.bytes)}%</span>`).join(' ');
  // Over one box's limit, a version only runs in cluster mode, which serves from castor.
  const big=v.bytes>104*2**30,b=[];BOXES.forEach(x=>{if(v.at[x]==null&&full(v,'NAS')&&(!big||x==='castor'))b.push(btn('Copy to '+x,[x,'download',e.repo,v.pattern,'nas',`Queued on ${x}: copying ${v.label} from the NAS. Progress is under Downloads.`]))});
  if(!full(v,'NAS')&&(LIBS[SELF]||{}).nas_ok){const src=BOXES.find(x=>full(v,x));if(src)b.push(btn('Copy to NAS',[src,'download',e.repo,v.pattern,'box',`Queued on ${src}: copying ${v.label} to the NAS. Progress is under Downloads.`]))}
  BOXES.forEach(x=>{if(full(v,x)&&!v.package&&!v.mmproj&&!e.served[x]&&v.bytes<=104*2**30)b.push(btn('Serve on '+x,[x,'serve',e.repo,v.pattern]))});
  const fit=v.mmproj?'vision add-on':!big?'':v.bytes<=200*2**30?'cluster mode':'too big to run';
  return `<tr><td><div class="name">${esc(v.label)}</div>${fit?`<div class="sub">${fit}</div>`:''}</td><td class="num">${gb(v.bytes)}</td><td>${tg}</td><td><div class="acts">${b.join('')}</div></td></tr>`}).join('')+'</table>';
 if(c&&!c.error)h+=c.readme?`<div class="readme">${md(c.readme)}</div>`:`<div class="sub" style="margin-top:18px">${c.local&&!c.hf_repo?'Built on these boxes and not published, so it has no model card.':'This model has no model card.'}</div>`;
 return h}
// A small Markdown reader for model cards: headings, paragraphs, lists, quotes, code and tables.
// Raw HTML is dropped and images are left out, so a card can't load anything into the page.
function inl(s){return s.replace(/!\[[^\]]*\]\([^)]*\)/g,'').replace(/\[\s*\]\([^)]*\)/g,'').replace(/^\s*\[!(\w+)\]\s*/,(m,k)=>'<b>'+k[0]+k.slice(1).toLowerCase()+':</b> ').replace(/`([^`]+)`/g,'<code>$1</code>')
 .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,'<a href="$2" target="_blank" rel="noopener">$1</a>').replace(/\[([^\]]+)\]\([^)]*\)/g,'$1')
 .replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/(^|[\s(])\*([^*\s][^*]*)\*/g,'$1<i>$2</i>')}
function mdTable(rows){const cells=r=>r.trim().replace(/^\||\|$/g,'').split('|').map(c=>c.trim()),body=rows.filter(r=>!/^\s*\|?\s*:?-{2,}/.test(r));
 if(!body.length)return '';const [h,...rest]=body;
 return '<div class="tw"><table class="mdt"><tr>'+cells(h).map(c=>'<th>'+inl(esc(c))+'</th>').join('')+'</tr>'+rest.map(r=>'<tr>'+cells(r).map(c=>'<td>'+inl(esc(c))+'</td>').join('')+'</tr>').join('')+'</table></div>'}
function md(src){src=src.replace(/\r/g,'').replace(/<!--[\s\S]*?-->/g,'').replace(/<(script|style)\b[\s\S]*?<\/\1>/gi,'').replace(/<(br|hr|p|div)\b[^>]*>/gi,'\n')
 .replace(/<\/?(a|b|i|u|s|em|strong|p|div|span|img|br|hr|h[1-6]|center|table|thead|tbody|tr|td|th|ul|ol|li|sup|sub|small|big|details|summary|picture|source|video|audio|iframe|font|figure|figcaption|section|article|header|footer|nav|kbd|mark|del|ins|svg|path|g)\b[^>]*>/gi,'')
 .replace(/&nbsp;/g,' ').replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>');
 const L=src.split('\n'),o=[],LI=/^\s*([-*+]|\d+\.)\s+/;let i=0;
 while(i<L.length){const l=L[i];let m;
  if(/^\s*```/.test(l)){const c=[];i++;while(i<L.length&&!/^\s*```/.test(L[i]))c.push(L[i++]);i++;o.push('<pre><code>'+esc(c.join('\n'))+'</code></pre>');continue}
  if((m=l.match(/^\s*(#{1,6})\s+(.*)/))){const n=Math.min(6,m[1].length+2);o.push(`<h${n}>${inl(esc(m[2].replace(/\s#+\s*$/,'')))}</h${n}>`);i++;continue}
  if(/^\s*\|/.test(l)){const r=[];while(i<L.length&&/^\s*\|/.test(L[i]))r.push(L[i++]);o.push(mdTable(r));continue}
  if(/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(l)){o.push('<hr>');i++;continue}
  if(LI.test(l)){const it=[],ol=/^\s*\d+\./.test(l);while(i<L.length&&LI.test(L[i]))it.push(L[i++].replace(LI,''));
   o.push(`<${ol?'ol':'ul'}>`+it.map(x=>'<li>'+inl(esc(x))+'</li>').join('')+`</${ol?'ol':'ul'}>`);continue}
  if(/^\s*>/.test(l)){const q=[];while(i<L.length&&/^\s*>/.test(L[i]))q.push(L[i++].replace(/^\s*>\s?/,''));o.push('<blockquote>'+inl(esc(q.join(' ')))+'</blockquote>');continue}
  if(!l.trim()){i++;continue}
  const p=[l];i++;while(i<L.length&&L[i].trim()&&!/^\s*(```|#{1,6}\s|\||>)/.test(L[i])&&!LI.test(L[i]))p.push(L[i++]);
  o.push('<p>'+inl(esc(p.map(x=>x.trim()).join(' ')))+'</p>')}
 return o.join('')}
// Guide: which model to use, what to download, and how to point a coding agent at the gateway.
// The model list mirrors llm/config/*.yaml (context = each entry's -c, or the model's native length on Halogen and Gufo).
const GM=[
 {id:'qwen4-35b-a3b',name:'Qwen4 35B',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen3.8-flash-next',name:'Qwen3.8 Flash-Next',ctx:262144,out:32768,think:1},
 {id:'qwen3.8-flash-next-1m',name:'Qwen3.8 Flash-Next 1M',ctx:1048576,out:32768,think:1},
 {id:'qwen4-35b-a3b-pollux',name:'Qwen4 35B (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'nemochonk-nano-95b',name:'Mistral 5 Nano 95B',ctx:262144,out:32768,think:1,img:1},
 {id:'gpt-oss-120b',name:'gpt-oss 120B',ctx:131072,out:32768,think:1},
 {id:'qwen4-35b',name:'Qwen4 35B uncensored',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pollux',name:'Qwen4 35B uncensored (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen3.8-flash-next-uncensored',name:'Qwen3.8 Flash-Next uncensored',ctx:262144,out:32768,think:1},
 {id:'nemochonk-nano-95b-uncensored',name:'Mistral 5 Nano 95B uncensored',ctx:262144,out:32768,img:1},
 {id:'qwen4-35b-cyber',name:'Qwen4 35B Cyber',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-code',name:'Qwen4 35B, faster code and edits',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-thinkingcap',name:'Qwen4 35B ThinkingCap',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi',name:'Qwen4 35B for pi',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi-uncensored',name:'Qwen4 35B for pi, uncensored',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-code-pollux',name:'Qwen4 35B, faster code and edits (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi-pollux',name:'Qwen4 35B for pi (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'qwen4-35b-pi-uncensored-pollux',name:'Qwen4 35B for pi, uncensored (pollux)',ctx:1048576,out:32768,think:1,img:1},
 {id:'minimax-m2.5',name:'MiniMax M2.5 230B',ctx:32768,out:8192,think:1}];
const GW=location.hostname.endsWith('.local')?'pollux.local':'pollux';
const KEYVAR='LITELLM_API_KEY';
let GTAB='g-use',HAR='pi';
// JSON as people write it: lists of plain values, and small objects of plain values, on one line.
const pj=o=>JSON.stringify(o,null,2).replace(/\[\n\s*([^\[\]{}]*?)\n\s*\]/g,(_,x)=>'['+x.split(/,\n\s*/).join(', ')+']')
 .replace(/\{\n\s*([^\[\]{}]*?)\n\s*\}/g,(m,x)=>{const one='{ '+x.split(/,\n\s*/).join(', ')+' }';return one.length<=72?one:m});
const HARS={
 pi:{name:'pi',run:(m,k,b)=>({
  lead:`pi (<a href="https://github.com/earendil-works/pi" target="_blank" rel="noopener">earendil-works/pi</a>; install with <code>npm i -g @earendil-works/pi-coding-agent</code>) reads extra models from one file. Add this provider, or merge it into the file you have:`,
  blocks:[{file:'~/.pi/agent/models.json',code:pj({providers:{binarystar:{baseUrl:b+'/v1',api:'openai-completions',apiKey:'$'+KEYVAR,
    models:[{id:m.id,name:m.name,reasoning:!!m.think,input:m.img?['text','image']:['text'],contextWindow:m.ctx,maxTokens:m.out,
     cost:{input:0,output:0,cacheRead:0,cacheWrite:0},compat:{thinkingFormat:'openai',supportsReasoningEffort:true}}]}}})},
   {file:'Shell (add to ~/.zshrc or ~/.bashrc)',code:`export ${KEYVAR}=${k}\npi --model binarystar/${m.id}`}],
  notes:[`Inside pi, <code>/model</code> switches models (and rereads the file) and <code>/thinking</code> sets how much it thinks. <code>pi --list-models</code> shows what it found.`,
   `Leave out <code>contextWindow</code> and pi assumes 128k.`]})},
 opencode:{name:'OpenCode',run:(m,k,b)=>({
  lead:`<a href="https://opencode.ai" target="_blank" rel="noopener">OpenCode</a> takes providers in its config file, globally or per project (<code>opencode.json</code> in the repo). This is the V2 format; OpenCode still reads the older one.`,
  blocks:[{file:'~/.config/opencode/opencode.json',code:pj({$schema:'https://opencode.ai/config.json',model:'binarystar/'+m.id,
    providers:{binarystar:{name:'Binary Star',package:'@opencode/ai/providers/openai-compatible',settings:{baseURL:b+'/v1',apiKey:'{env:'+KEYVAR+'}'},
     models:{[m.id]:{capabilities:{tools:true,input:m.img?['text','image']:['text'],output:['text'],...(m.think?{reasoning:{supported:true,effort:['low','medium','high']}}:{})},
      limit:{context:m.ctx,output:m.out}}}}}})},
   {file:'Shell',code:`export ${KEYVAR}=${k}\nopencode`}],
  notes:[`<code>/models</code> switches models in a session; <code>binarystar/${esc(m.id)}#high</code> picks a thinking level.`,
   `Set <code>limit</code>: for a model it does not know, OpenCode assumes 200k context.`]})},
 claude:{name:'Claude Code',run:(m,k,b)=>({
  lead:`Claude Code speaks Anthropic's API, which the gateway also answers. Put this in your user settings, not in a project's <code>.claude/settings.json</code>, so the key is never committed. Anthropic does not support Claude Code with other models; it works, but some features (effort levels, tool search) stay off.`,
  blocks:[{file:'~/.claude/settings.json',code:pj({env:Object.assign({ANTHROPIC_BASE_URL:b,ANTHROPIC_AUTH_TOKEN:k,ANTHROPIC_MODEL:m.id,
    ANTHROPIC_DEFAULT_OPUS_MODEL:m.id,ANTHROPIC_DEFAULT_SONNET_MODEL:m.id,ANTHROPIC_DEFAULT_HAIKU_MODEL:m.id,CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC:'1'},
    m.ctx<1000000?{CLAUDE_CODE_MAX_CONTEXT_TOKENS:String(m.ctx)}:{})})}],
  notes:[`The base URL has no <code>/v1</code>: Claude Code adds <code>/v1/messages</code> itself.`,
   `The Haiku setting is the model for background jobs such as naming a session; it must be one the gateway serves, or those calls fail. Use the same model as the main one so the box does not swap models between calls.`,
   `To keep your Anthropic account for other work, put the same lines in a separate file and start with <code>claude --settings ~/.claude/binarystar.json</code>.`]})},
 codex:{name:'Codex CLI',run:(m,k,b)=>({
  lead:`OpenAI's Codex CLI now talks only the Responses API (<code>wire_api = "responses"</code>), which the gateway answers. Providers belong in your user config; Codex ignores them in a project's <code>.codex/config.toml</code>.`,
  blocks:[{file:'~/.codex/config.toml',code:`model = "${m.id}"\nmodel_provider = "binarystar"\nmodel_context_window = ${m.ctx}\n${m.think?'model_reasoning_effort = "medium"\n':''}\n[model_providers.binarystar]\nname = "Binary Star"\nbase_url = "${b}/v1"\nenv_key = "${KEYVAR}"\nwire_api = "responses"`},
   {file:'Shell',code:`export ${KEYVAR}=${k}\ncodex`}],
  notes:[`<code>/model</code> or <code>codex -m &lt;id&gt;</code> switches models. To keep OpenAI as your default, put these lines in <code>~/.codex/binarystar.config.toml</code> and start with <code>codex --profile binarystar</code>.`]})},
 aider:{name:'Aider',run:(m,k,b)=>({
  lead:`<a href="https://aider.chat" target="_blank" rel="noopener">Aider</a> reaches the gateway as an OpenAI-compatible server; the model id gets an <code>openai/</code> prefix.`,
  blocks:[{file:'Shell',code:`export OPENAI_API_BASE=${b}/v1\nexport OPENAI_API_KEY=${k}\naider --model openai/${m.id} --edit-format diff`},
   {file:'~/.aider.model.metadata.json',code:pj({['openai/'+m.id]:{max_input_tokens:m.ctx,max_output_tokens:m.out,input_cost_per_token:0,output_cost_per_token:0,litellm_provider:'openai',mode:'chat'}})}],
  notes:[`<code>--edit-format diff</code> sends only the changed lines, much faster than whole files. The metadata file tells aider the context size; without it aider warns about an unknown model.`]})},
 continue:{name:'Continue',run:(m,k,b)=>({
  lead:`<a href="https://continue.dev" target="_blank" rel="noopener">Continue</a> (VS Code, JetBrains) reads models from its config file. Add this under <code>models:</code>.`,
  blocks:[{file:'~/.continue/config.yaml',code:`name: Binary Star\nversion: 0.0.1\nschema: v1\nmodels:\n  - name: ${m.name}\n    provider: openai\n    model: ${m.id}\n    apiBase: ${b}/v1\n    apiKey: ${k}\n    roles: [chat, edit, apply]\n    capabilities: [tool_use${m.img?', image_input':''}]\n    defaultCompletionOptions:\n      contextLength: ${m.ctx}\n      maxTokens: ${m.out}`}],
  notes:[`<code>tool_use</code> is what Agent mode needs; Continue does not detect it for these model ids. Pick the model in the dropdown under the chat box.`]})},
 cline:{name:'Cline',run:(m,k,b)=>({
  lead:`<a href="https://cline.bot" target="_blank" rel="noopener">Cline</a> (VS Code) is set up in its settings panel (the gear icon):`,
  blocks:[{file:'Settings',code:`API Provider        OpenAI Compatible\nBase URL            ${b}/v1\nAPI Key             ${k}\nModel ID            ${m.id}\nContext Window Size ${m.ctx}\nMax Output Tokens   ${m.out}\nSupports Images     ${m.img?'yes':'no'}`}],
  notes:[`Press Verify after filling them in. Set the context window, or Cline assumes a small one and trims the conversation early.`]})},
 other:{name:'Other apps',run:(m,k,b)=>({
  lead:`Anything that takes an OpenAI-compatible base URL works the same way: base URL, key, model id. To check a key and see every model:`,
  blocks:[{file:'Shell',code:`curl ${b}/v1/models -H "Authorization: Bearer ${k}"`},
   {file:'Python (pip install openai)',code:`from openai import OpenAI\nclient = OpenAI(base_url="${b}/v1", api_key="${k}")\nr = client.chat.completions.create(\n    model="${m.id}",\n    messages=[{"role": "user", "content": "Hello"}],\n    reasoning_effort="none",  # skip thinking; "high" for more\n)\nprint(r.choices[0].message.content)`}],
  notes:[`The gateway also answers OpenAI's Responses API (<code>/v1/responses</code>) and Anthropic's Messages API (<code>/v1/messages</code>), with tool calls and streaming.`]})}};
function gTab(t){GTAB=t;document.querySelectorAll('#gTabs button').forEach(x=>x.classList.toggle('on',x.dataset.t===t));
 document.querySelectorAll('.gpane').forEach(p=>p.hidden=p.id!==t);if(t==='g-agent')drawAgent()}
function gHar(h){HAR=h;drawAgent()}
function drawAgent(){const sel=$('gModel');if(!sel.options.length)sel.innerHTML=GM.map(m=>`<option value="${m.id}">${m.id}</option>`).join('');
 const m=GM.find(x=>x.id===sel.value)||GM[0],k=$('gKey').value.trim()||'<your key>',b=`http://${GW}:4000`;
 $('gwOpenai').textContent=b+'/v1';$('gwAnth').textContent=b;
 $('gHar').innerHTML=Object.entries(HARS).map(([h,v])=>`<button class="${h===HAR?'on':''}" onclick="gHar('${h}')">${v.name}</button>`).join('');
 const r=HARS[HAR].run(m,k,b);GBLOCKS=r.blocks.map(x=>x.code);
 $('gSnip').innerHTML=`<p class="gintro">${r.lead}</p>`+r.blocks.map((x,i)=>`<div class="gcode"><div class="ghead"><span>${esc(x.file)}</span><button class="copy" onclick="gCopy(${i},this)">Copy</button></div><pre>${esc(x.code)}</pre></div>`).join('')
  +`<ul class="gnotes">${r.notes.map(n=>`<li>${n}</li>`).join('')}</ul>`}
let GBLOCKS=[];
function gCopy(i,el){copy(GBLOCKS[i],el)}
// The clipboard API needs HTTPS or localhost; this page is plain HTTP on the home network, so fall back to a hidden text box.
function copy(t,el){const was=el.textContent,done=()=>{el.textContent='Copied';setTimeout(()=>el.textContent=was,1200)};
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(done);
 const ta=document.createElement('textarea');ta.value=t;ta.style.cssText='position:fixed;opacity:0';document.body.appendChild(ta);ta.select();
 try{document.execCommand('copy');done()}finally{ta.remove()}}
init();
