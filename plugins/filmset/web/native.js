'use strict';
const $ = sel => document.querySelector(sel), $$ = sel => [...document.querySelectorAll(sel)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clamp = (v,a,b) => Math.min(b,Math.max(a,v));
const pad3 = v => String(v).padStart(3,'0');
const num = v => {
  const code=state?.dubbing&&byId(v)?.code;
  return code&&/^\d{1,5}[a-z]{0,3}$/i.test(code)?code:pad3(v);
};
const tc = (sec,ms=false) => {
  const t=Math.max(0,Math.round(sec*1000));
  return `${String(Math.floor(t/60000)).padStart(2,'0')}:${String(Math.floor(t/1000)%60).padStart(2,'0')}${ms?'.'+pad3(t%1000):''}`;
};
const firstFrame = s => s.startFrame??Math.round(s.start*30);
const endFrame = s => s.endFrame??Math.round(s.end*30);
const count = s => endFrame(s)-firstFrame(s);
const start = s => firstFrame(s)/30;
const atFrame = (s,f) => start(s)+(clamp(f,0,count(s)-1)+.5)/30;
const active = () => state.history.find(v=>v.id===state.current);
const byId = n => state.shots.find(s=>s.n===+n);
const current = () => byId(shot);
const now = () => $('#screen')?.currentTime || 0;
const byTime = t => state.shots.find(s=>endFrame(s)>Math.floor(t*30+.0001))||state.shots.at(-1);
const noteBy = id => state.notes.find(n=>n.id===id);
const noteNow = () => noteBy(noteId);
const offerNow = () => noteNow()?.offers.find(o=>o.id===offerId);
const main = $('#main');
let state, shot, tab, frame=0, noteId, offerId, versionId, lastJob, toastTimer, onConfirm;
let scope='scene', attachedPreview=true, query='', chapter='', jobTimer, tick=0;
let resumeFollowup;
const drafts=new Map(),draftScopes=new Map();
const icons={
  batch:'M3 5h8M3 10h6M3 15h4M16 4l1.9 5.1L23 11l-5.1 1.9L16 18l-1.9-5.1L9 11l5.1-1.9zM8 17v5m-2.5-2.5h5',
  redo:'M3 4v6h6M4 9a9 9 0 1 1 0 7',
  play:'M7 4v16L20 12z',pause:'M7 5v14M17 5v14',
  prev:'M5 5v14M19 5L8 12l11 7z',next:'M19 5v14M5 5l11 7-11 7z',
  back:'M16 6l-6 6 6 6',forward:'M8 6l6 6-6 6',
  full:'M4 9V4h5M15 4h5v5M4 15v5h5M15 20h5v-5',
  sound:'M4 9v6h4l5 4V5L8 9zM16 8q4 4 0 8M19 5q7 7 0 14',
  mic:'M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 10v1a7 7 0 0 0 14 0v-1M12 18v4m-3 0h6',
  mute:'M4 9v6h4l5 4V5L8 9zM16 9l6 6m0-6-6 6',
  search:'M16 10a6 6 0 1 1-12 0 6 6 0 1 1 12 0m-2 5 6 6',
  picture:'M3 4h18v16H3zM3 16l5-5 4 4 4-5 5 6M8 8h.01',
  comment:'M4 4h16v13H9l-5 4zM8 9h8m-8 4h5',
  arrow:'M5 12h14m-6-6 6 6-6 6',download:'M12 4v11m-5-5 5 5 5-5M5 16v4h14v-4',
  check:'M4 12l5 5L20 6',code:'M8 6l-6 6 6 6M16 6l6 6-6 6M14 4l-4 16',
  close:'M6 6l12 12M18 6L6 18',plus:'M5 12h14M12 5v14',
  film:'M4 5h16v14H4zM8 5v14M16 5v14M4 10h4m8 0h4M4 14h4m8 0h4',
};
const icon=(key,size=17)=>`<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="${key==='play'?'currentColor':'none'}" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="${key==='pause'?3.2:1.8}"><path d="${icons[key]}"/></svg>`;
const icb=(action,key,title,cls='')=>`<button class="icon ${cls}" data-do="${action}" title="${title}" aria-label="${title}">${icon(key)}</button>`;
function toast(words,error=false) {
  clearTimeout(toastTimer);
  const box=$('#toast'); box.hidden=false; box.textContent=words; box.classList.toggle('bad',error);
  toastTimer=setTimeout(()=>box.hidden=true,error?10000:3800);
}
async function api(path,body) {
  const r=await fetch('/api/'+path,body===undefined?{}:{method:'POST',
    headers:{'Content-Type':'application/json','X-Filmset':state.nonce},body:JSON.stringify({rev:state.rev,...body})});
  const result=await r.json().catch(()=>({error:'连接已中断或服务已重启，请刷新工作台'}));
  if(!r.ok) throw new Error(result.error||'操作失败');
  return result;
}
async function refresh() {
  const initial=!state;
  state=await api('state');
  if(initial&&state.dubbing)scope='all';
  if(!current()) {shot=byId(state.insert?.after)&&shot?state.insert.after:state.example?.n||state.notes[0]?.n||state.shots[0].n; frame=state.notes.find(n=>n.n===shot)?.frame||0;}
  if(!state.history.some(v=>v.id===versionId)) versionId=state.current;
  if(!noteNow()) noteId=state.notes.at(-1)?.id;
  if(!offerNow()) offerId=noteNow()?.active;
  if(state.job.phase==='running') progress(state.job);
  document.title=state.title+' · 原生片场';
  $('#title').textContent=state.title;
  $('#current').innerHTML=`<i></i>${state.shots.length} 镜 <span>·</span> ${tc(state.total)}`;
  $('#gap').textContent=state.insert&&!active().plan.attached?String(state.insert.ids.length):'';
  $('#openCount').textContent=state.notes.filter(n=>n.pending).length||'';
  $('nav [data-tab="splice"]').hidden=!state.insert;
  $('nav [data-tab="dubbing"]').hidden=!state.dubbing;
  $('nav [data-tab="mix"]').hidden=!state.mixing;
  window.nativeChat?.watch();
}
function modal(title,body,button,fn,alt='取消') {
  const dialog=$('#modal');
  onConfirm=fn;
  $('#dialogContent').innerHTML=`<div class="between"><h2>${esc(title)}</h2>${icb('dismiss','close','关闭')}</div>
    <div class="dialogBody">${body}</div>
    <div class="actions"><button data-do="dismiss">${alt}</button>${button?`<button class="primary" data-do="confirm">${button}</button>`:''}</div>`;
  dialog.showModal();
}
function compactProgress(compact) {
  $('#progress').classList.toggle('compact',compact);
  $('#jobToggle').textContent=compact?'展开':'收起';
  $('#jobToggle').setAttribute('aria-expanded',String(!compact));
}
function progress(job) {
  clearTimeout(jobTimer);
  if(job.phase==='running'&&job.id!==lastJob?.id){
    clearTimeout(toastTimer);
    $('#toast').hidden=true;
    compactProgress(false);
  }
  lastJob=job;
  $('#progress').hidden=job.phase!=='running';
  if(job.phase==='running'){
    if(window.inspectionUI)inspectionUI.progress(job);
    else {$('#jobText').textContent=job.message;$('progress').value=job.percent;}
    jobTimer=setTimeout(poll,480);
  }
}
async function poll(){
  try{
    const job=await api('progress'); progress(job);
    if(job.phase==='running') return;
    if(window.reprocessUI&&['check-batch','continue-checks','resume-checks','compare-and-check'].includes(job.action)){
      await refresh();
      return reprocessUI.finish(job);
    }
    if(window.inspectionUI&&job.action?.startsWith('check-')){
      await refresh();
      if(!inspectionUI.finished(job))toast(job.message,job.phase==='error');
      return;
    }
    toast(job.message,job.phase==='error');
    if(job.action==='chat-batch'){
      await refresh();
      if(job.note){noteId=job.note;offerId=noteNow()?.active;}
      return go('compare');
    }
    if(job.phase==='done'){
      await refresh();
      if(job.action==='music-upload')return window.mixUI.uploaded(job).catch(err=>toast(err.message,true));
      if(job.note) {noteId=job.note; offerId=noteNow()?.active;}
      if(['splice','adopt','adopt-batch','restore'].includes(job.action)) versionId=state.current;
      if(job.action==='voice-apply'){
        versionId=state.current;frame=0;
      }
      if(job.action==='voice-align'&&tab==='dubbing'&&!$('#modal').open){
        render();return window.voiceUI?.review();
      }
      if(job.action==='splice') {attachedPreview=active().plan.attached; shot=attachedPreview?state.insert.ids[0]:state.insert.after;frame=0;}
      if(job.action==='preview-splice') attachedPreview=true;
      if(['codex-batch','redraft-batch','compare-batch','adopt-batch','compare-fixes'].includes(job.action))return go('compare');
      render();
    }
  }catch(e){toast(e.message,true);jobTimer=setTimeout(poll,2300);}
}
async function run(action,body={}) {
  if(lastJob?.phase==='running') {toast('请等待当前任务完成，或先停止任务');return;}
  const r=await api(action,body);
  if(r.job) progress(r.job);
  else {
    await refresh();noteId=r.note;offerId=noteNow()?.active;
    if(action==='note') {drafts.delete(body.n);draftImages.delete(body.n);draftScopes.delete(body.n);go('compare');}
    else render();
  }
}
function syncLink(place) {
  const editorial=state?.dubbing&&(place==='review'||place==='dubbing')&&current();
  const target=place==='compare'?noteNow()?.n:editorial?.n;
  const hash='#'+place+(target?'/'+num(target):'');
  if(location.hash!==hash)history.replaceState(null,'',hash);
}
function go(place) {
  if(place==='mix'&&tab!=='mix')window.mixUI?.enter(shot,frame);
  syncLink(place);
  tab=place;render();
}
function render() {
  reviewImage?.close();reviewImage=undefined;
  window.mixUI?.close();
  if(typeof closeDubbing==='function') closeDubbing();
  cancelAnimationFrame(tick);
  stopAll();
  $$('header [data-tab]').forEach(b=>b.classList.toggle('on',b.dataset.tab===tab));
  main.className=tab;
  if(tab==='review') review();
  else if(tab==='mix'&&state.mixing) mixUI.show();
  else if(tab==='dubbing'&&state.dubbing) dubbing();
  else if(tab==='proofs') proofs();
  else if(tab==='compare') compare();
  else if(tab==='splice') splice();
  else versions();
  player($('#prior')||$('#join')||$('#master'));
  for(const el of $$('#before,#after,#screen'))el.onclick=()=>act('play').catch(e=>toast(e.message,true));
  window.scrollTo(0,0);
}
function player(v) {
  if(!v)return;
  v.controls=false;
  const holder=document.createElement('div');
  holder.className='player';
  v.before(holder);holder.append(v);
  holder.insertAdjacentHTML('beforeend',`<div class="controls">
    ${icb('inlinePlay','play','播放或暂停')}<input type="range" aria-label="视频进度" class="scrub" min="0" max="1" value="0" step=".001">
    <time></time>${icb('inlineMute',v.muted?'mute':'sound','静音')}${icb('inlineFull','full','切换全屏')}</div>`);
  const input=holder.querySelector('input');
  function update(){
    if(!Number.isFinite(v.duration))return;
    input.max=v.duration;input.value=v.currentTime;
    input.style.setProperty('--fill',(v.currentTime/v.duration*100)+'%');
    holder.querySelector('time').textContent=tc(v.currentTime)+' / '+tc(v.duration);
  }
  const play=holder.querySelector('[data-do="inlinePlay"]');
  const mute=holder.querySelector('[data-do="inlineMute"]');
  const full=holder.querySelector('[data-do="inlineFull"]');
  v.onclick=play.onclick=()=>v.paused?v.play().catch(e=>toast(e.message,true)):v.pause();
  mute.onclick=()=>{v.muted=!v.muted;mute.innerHTML=icon(v.muted?'mute':'sound');};
  full.onclick=()=>document.fullscreenElement?document.exitFullscreen():holder.requestFullscreen();
  v.addEventListener('play',()=>play.innerHTML=icon('pause'));
  v.addEventListener('pause',()=>play.innerHTML=icon('play'));
  for(const key of ['timeupdate','loadedmetadata','seeked'])v.addEventListener(key,update);
  input.oninput=()=>{v.currentTime=Number(input.value);update();};
}
function stopAll(){ $$('video,audio').forEach(v=>v.pause()); }
function seekWhenReady(video,t){
  const position=()=>{video.currentTime=Math.max(0,Math.min(t,video.duration-.005));};
  if(video.readyState>=1) position();else video.addEventListener('loadedmetadata',position,{once:true});
}
function selectShot(n,at=0,play=false) {
  const s=byId(n);if(!s) return toast('这段镜头尚未加入当前剪辑');
  shot=s.n;frame=clamp(Math.round(at*30),0,count(s)-1);
  if(chapter&&+chapter!==s.part)chapter='';
  if(tab!=='review'||!$('#screen')) {query='';go('review');}
  else {
    const v=$('#screen');v.pause();v.currentTime=atFrame(s,frame);
    detail();markCurrent(true);setClock(v);
  }
  if(play) $('#screen').play().catch(e=>toast(e.message,true));
}
function playbackGroup(s){
  return state.shots.filter(r=>state.dubbing?r.part===s.part:r.scene===s.scene);
}
function scopes() {
  const s=current();
  if(scope==='all') return [0,state.total];
  if(scope==='shot') return [start(s),endFrame(s)/30];
  const group=playbackGroup(s);
  return [start(group[0]),endFrame(group.at(-1))/30];
}
function chapterOptions() {
  const chapters=new Map(state.shots.map(s=>[s.part,s.group]));
  return [...chapters.entries()].map(([id,title])=>`<option value="${id}" ${String(id)===chapter?'selected':''}>${id} · ${esc(title)}</option>`).join('');
}
function shotList() {
  const list=$('#shots');
  let group='',html='';
  const notes=new Set(state.notes.filter(n=>!n.closed).flatMap(n=>n.targets));
  const version=active();
  for(const s of state.shots){
    if(chapter&&s.part!==+chapter)continue;
    if(query&&!`${num(s.n)} ${s.title} ${s.text} ${s.group} ${s.shot}`.toLowerCase().includes(query.toLowerCase()))continue;
    const label=state.dubbing?s.part:s.scene;
    if(group!==label){
      group=label;
      html+=`<div class="groupHead"><span>${esc(label)}</span><strong>${esc(s.group)}</strong></div>`;
    }
    html+=`<button class="cut" data-shot="${s.n}" title="${esc(s.text)}">
      <span>${num(s.n)}</span><div><strong>${esc(s.title)}</strong><p>${esc(s.text||s.shot)}</p></div>
      ${notes.has(s.n)?icon('comment',14):s.extra||version.plan.edits[s.n]?'<i></i>':''}</button>`;
    if(state.insert&&s.n===state.insert.after&&!version.plan.attached){
      html+=`<button class="missing" data-tab="splice">${icon('plus',15)} 待补 ${state.insert.ids.join(' / ')}</button>`;
    }
  }
  list.innerHTML=html||'<p class="empty">未找到匹配的镜头</p>';markCurrent(!query);
}
function markCurrent(scroll) {
  $$('#shots .cut').forEach(b=>b.classList.toggle('selected',+b.dataset.shot===shot));
  const btn=$('#shots .selected'),box=$('#shots');
  if(btn&&scroll){
    const r=btn.getBoundingClientRect(),a=box.getBoundingClientRect();
    if(r.y<a.y+36||r.bottom>a.bottom)box.scrollTop+=r.y-a.y-a.height*.34;
  }
}
function shotSidebar(){
  return `<aside class="sidebar">
    <div class="between"><h2>分镜</h2><small>${state.dubbing?state.shots.length+' 镜':new Set(state.shots.map(s=>s.scene)).size+' 组场景'}</small></div>
    <div class="search">${icon('search')}<input type="search" aria-label="查找镜头" placeholder="搜镜号、旁白或画面" value="${esc(query)}" id="search"></div>
    <select id="chapter" aria-label="筛选章节"><option value="">全部章节</option>${chapterOptions()}</select>
    <div id="shots"></div></aside>`;
}
function connectSidebar(){
  $('#search').oninput=e=>{query=e.target.value.trim();shotList();};
  $('#chapter').onchange=e=>{chapter=e.target.value;shotList();};
  shotList();
}
function review(){
  main.innerHTML=shotSidebar()+`
    <section class="monitor">
      <div class="between" id="shotTitle"></div>
      <div class="stage"><video id="screen" playsinline preload="metadata" src="/movie/${state.current}.mp4" aria-label="当前成片"></video></div>
      <div class="transport">
        <div><time id="tc"></time><span id="duration"> / ${tc(state.total)}</span></div>
        <div class="buttons">${icb('prevShot','prev','上一镜')}${icb('prevFrame','back','上一帧 (←)')}${icb('play','play','播放或暂停 (空格)','central')}${icb('nextFrame','forward','下一帧 (→)')}${icb('nextShot','next','下一镜')}</div>
        <div class="buttons">${icb('mute','sound','静音')}${icb('full','full','全屏')}</div>
      </div>
      <div id="timeline"></div>
    </section><aside id="details"></aside>`;
  const v=$('#screen');v.volume=.86;
  connectSidebar();detail();seekWhenReady(v,atFrame(current(),frame));
  const update=()=>{setClock(v);if(!v.paused)tick=requestAnimationFrame(update);};
  v.onplay=()=>{playIcon(true);cancelAnimationFrame(tick);update();};
  v.onpause=()=>{playIcon(false);cancelAnimationFrame(tick);setClock(v);};
  v.onseeked=()=>{if(v.paused)setClock(v);};
  v.onerror=()=>toast('无法播放本地 H.264 成片，请检查文件和浏览器的解码支持。',true);
}
function playIcon(playing) {
  const b=$('[data-do="play"]');if(b)b.innerHTML=icon(playing?'pause':'play');
}
function detail(){
  reviewImage?.close();reviewImage=undefined;
  const s=current();
  if(tab==='review'&&state.dubbing)syncLink(tab);
  $('#shotTitle').innerHTML=`<div class="shotHeading"><b>${num(s.n)}</b><h2>${esc(s.title)}</h2></div>
    <small>${tc(s.start)} – ${tc(s.end)}</small>`;
  const scopeOptions=[['shot','本镜'],['scene',state.dubbing?'本章':'连续场景'],['all','全片']];
  const group=playbackGroup(s);
  $('#timeline').innerHTML=`<div class="between"><span class="subtle">${state.dubbing?'第 '+s.part+' 章':'场景 '+esc(s.scene)}</span>
    <div class="switch">${scopeOptions.map(([id,label])=>`<button data-scope="${id}" class="${scope===id?'on':''}">${label}</button>`).join('')}</div></div>
    <div class="rail">${group.map(r=>`<button title="${esc(r.title)}" data-shot="${r.n}" class="${r.n===s.n?'on':''}" style="flex-grow:${Math.max(2.5,r.end-r.start)}">${num(r.n)}</button>`).join('')}</div>
    <input class="scrub" type="range" id="seek" step="1" min="0" max="${count(s)-1}" value="${frame}" aria-label="镜内逐帧定位">
    <div class="between frameInfo"><span>${esc(s.module)} · ${esc(s.function)}()</span><span id="frame"></span></div>`;
  $('#seek').oninput=e=>{const v=$('#screen');v.pause();v.currentTime=atFrame(s,+e.target.value);setClock(v);};
  const notes=state.notes.filter(n=>n.targets.includes(s.n));
  const cues=state.cues.filter(c=>c.n===s.n);
  $('#details').innerHTML=`<div class="between"><h2>镜头批注</h2><span class="pill">${s.extra?'补段':active().plan.edits[s.n]?'已返工':'原生绘制'}</span></div>
    ${batchButton()}
    <section><div class="between"><h3>旁白</h3>${state.dubbing?' <button data-tab="dubbing" class="hearLine">听分轨</button>':''}</div><div class="lines">${cues.map(c=>`<button data-time="${c.a}" data-end="${c.b}"><time>${tc(c.a)}</time><span>${esc(c.text)}</span></button>`).join('')||esc(s.text)}</div></section>
    <section><h3>画面</h3><p class="brief">${esc(s.shot).replace(/\$([^$]+)\$/g,'<em>$1</em>')}</p></section>
    <section id="noteEditor"><div class="between"><h3>在当前帧留批注</h3><time id="mark"></time></div>
    <textarea id="note" maxlength="2000" rows="3" placeholder="描述想改的画面、动作或节奏…">${esc(drafts.get(s.n))}</textarea>
    ${state.noteReferences?referenceBox():''}
    ${adjacentOptions(s)}
    <div class="between noteActions"><select id="noteScope" aria-label="修改范围"><option value="shot">仅 ${num(s.n)} 镜</option>${state.dubbing&&state.shots.filter(v=>v.scene===s.scene).length===1?'':`<option value="scene">场景 ${esc(s.scene)}</option>`}</select>
    <button class="primary" data-do="note">创建批注</button></div></section>
    <div class="notes">${notes.map(n=>noteCard(n)).join('')}</div>`;
  $('#note').onfocus=()=>$('#screen').pause();
  $('#note').oninput=e=>drafts.set(s.n,e.target.value);
  bindNoteScope($('#noteEditor'),s,true);
  if(state.noteReferences){
    reviewImage=attachImage($('#noteEditor'),draftImages.get(s.n),
      pic=>{
        if(pic)draftImages.set(s.n,pic);else draftImages.delete(s.n);
        if($('#toast').textContent.includes('示意图')||$('#toast').textContent.includes('静态图'))$('#toast').hidden=true;
        $('#attachArea').scrollIntoView({block:'nearest'});
      },
      message=>toast(message,true),()=>writingNote,()=>$('#screen').pause());
  }
  displayTime(atFrame(s,frame));
}
function displayTime(t) {
  const s=current();
  frame=clamp(Math.floor((t-start(s))*30+.0001),0,count(s)-1);
  $('#tc').textContent=tc(t,true);
  $('#mark').textContent='+'+tc(frame/30,true);
  $('#frame').textContent=`${pad3(frame+1)} / ${pad3(count(s))} 帧`;
  const range=$('#seek');range.value=frame;
  range.style.setProperty('--fill',(100*frame/Math.max(1,count(s)-1))+'%');
  $$('.lines button').forEach(b=>b.classList.toggle('saying',+b.dataset.time<=t&&+b.dataset.end>t));
}
function setClock(v){
  if(v!==$('#screen')||v.readyState===0)return;
  const [a,b]=scopes();
  if(!v.paused&&v.currentTime>=b-.002){
    v.pause();v.currentTime=Math.max(a,b-1/60);displayTime(v.currentTime);return;
  }
  const s=byTime(v.currentTime);
  if(s.n!==shot) {shot=s.n;frame=0;detail();markCurrent(true);}
  displayTime(v.currentTime);
}
function noteCard(n,selected=false){
  const chosen=n.offers.find(o=>o.id===n.active);
  const status=n.example?'示例批注':n.closed?'已处理':n.replaced?'后续已采纳':!n.pending?'已采纳':
    !chosen?'待处理':!chosen.key?'需确认':chosen.comparison?.base===state.current?'待审片':chosen.chatPreview&&!chosen.comparison?'有试片':'已起草';
  return `<button class="noteCard ${selected?'chosen':''}" data-note="${n.id}">
    <div class="between"><b>${status} · ${num(n.n)}</b><time>+${tc(n.frame/30,true)}</time></div>
    ${n.targets.length>1?`<small class="noteExtent">修改范围 · ${scopeText(n)}</small>`:''}
    ${referenceBadge(n)}
    <p>${esc(n.text)}</p><div class="linktext">${chosen?.chatPreview&&!chosen.comparison?'看试片和回复':chosen?.key?'查看返工方案':chosen?'查看回复':n.closed?'查看记录':'交给 Agent'} ${icon('arrow',14)}</div></button>`;
}


function proofs(){
  main.innerHTML=`<section class="panel wide">
    <div class="pagehead"><div><h1>风格样片</h1><p>从当前版本取帧。点击画面，回到原生动画和旁白。</p></div><span class="pill">2560 × 1440　30 fps</span></div>
    <div class="samples">${state.proofs.map((p,i)=>`<button data-proof="${i}">
      <div class="thumb"><img src="/proof/${state.current}/${i}.jpg" alt="${esc(p.label)}"><i>${icon('play',14)}</i></div>
      <div class="between"><strong>${num(p.n)}　${esc(p.label)}</strong><time>${tc(byId(p.n).start+p.at)}</time></div>
      <p>${esc(byId(p.n).title)}</p></button>`).join('')||'<p>请在工程配置中标出样片镜号和取帧时间。</p>'}</div></section>`;
}
function selectableNotes(){
  const order=new Map(state.shots.map((s,i)=>[s.n,i]));
  return state.notes.filter(n=>n.pending&&n.targets.every(k=>order.has(k)))
    .sort((a,b)=>order.get(a.n)-order.get(b.n)||a.frame-b.frame);
}
function batchButton(){
  if(state.chat&&window.nativeChat)return nativeChat.entry();
  const pending=state.notes.filter(n=>n.pending).length;
  return `<button class="batchEntry" data-do="batch" ${pending?'':'disabled title="还没有待处理的批注"'}>
    ${icon('batch',18)} 让 Codex 统一处理 <span>${selectableNotes().length}</span></button>`;
}
function scopeText(n){
  if(n.scope==='adjacent')return `第 ${n.targets.map(num).join('、')} 镜`;
  return n.targets.length>1?`${n.scope==='range'?'镜头':'场景'} ${num(n.targets[0])}–${num(n.targets.at(-1))}`:`第 ${num(n.n)} 镜`;
}
function selectBatch(){
  if(lastJob?.phase==='running')return toast('请等待当前任务完成，或先停止任务');
  stopAll();
  if(!state.chat||!window.nativeChat)return modal('请重启原生片场',
    '<p>当前本地服务还不支持聊天交接，未发送任何批注。</p><p>请先保存正在输入的批注，在「成片版本 → 本地文件与服务」关闭服务，再用启动器打开原生片场。已保存的批注和剪辑版本都会保留。</p>',
    '',null,'知道了');
  if(state.chat.ticket?.active)return nativeChat.details();
  const notes=selectableNotes(), skipped=state.notes.filter(n=>n.pending).length-notes.length;
  const gap=skipped?`<p class="warn">另有 ${skipped} 条批注对应的镜头不在当前版。补回镜头后可选。</p>`:'';
  if(!notes.length)return modal('让 Codex 统一处理',gap||'<p>当前没有待处理的批注。</p>','',null,'知道了');
  const hasReplies=notes.some(n=>n.offers.length);
  const rows=notes.map(n=>`<label class="pick">
    <input type="checkbox" name="marked" value="${n.id}" ${n.offers.length?'':'checked'}>
    <span><span class="pickmeta"><b>${scopeText(n)}</b><time>${n.targets.length>1?num(n.n)+' · ':''}+${tc(n.frame/30,true)}</time>
      ${referenceBadge(n)}
      ${n.offers.length?'<small>有历史方案</small>':''}</span>
    <span class="words">${esc(n.text)}</span></span></label>`).join('');
  const body=`<div id="batchPicker">
    ${nativeChat.binding()}
    ${hasReplies?'<p class="sendInfo">默认只选还没有回复的批注。需要再处理的历史记录可以手动勾选。</p>':''}
    <div class="between"><label class="check"><input type="checkbox" id="pickAll" checked>全选待处理批注</label><strong id="picked"></strong></div>
    <div class="picklist">${rows}</div>${gap}
    <label class="check"><input type="checkbox" id="sendFrames" checked>附上批注帧 <small id="pictureCount"></small></label>
    <label class="check" id="refChoices" hidden><input type="checkbox" id="sendReferences" checked>附上所选示意图 <small id="refCount"></small></label>
    <p class="sendInfo">向上方聊天发送一条委托。Codex 将读取所选批注、分镜、字幕时间、绘图代码和勾选的图片，使用你的账号额度。视频和音轨留在本机。</p>
    <p class="sendInfo">同镜合并起草，逐条回复。等待不限时，回传只保存候选方案，采纳由你决定。</p>
  </div>`;
  const selected=()=>new Set($$('#batchPicker input[name="marked"]:checked').map(i=>i.value));
  modal('让 Codex 统一处理',body,'确认发送',()=>{
    const ids=[...selected()];
    return nativeChat.send({notes:ids,frames:$('#sendFrames').checked,references:!$('#refChoices').hidden&&$('#sendReferences').checked,send:true});
  });
  const all=$('#pickAll'),frames=$('#sendFrames'),submit=$('#modal [data-do="confirm"]');
  function update(){
    const ids=selected(),chosen=notes.filter(n=>ids.has(n.id));
    const shots=new Set(chosen.flatMap(n=>n.targets));
    const images=new Set(chosen.map(n=>[n.followup?.version||state.current,n.n,n.frame].join('-')));
    const refs=new Set(chosen.map(n=>n.referenceHash).filter(Boolean));
    all.checked=ids.size===notes.length;
    all.indeterminate=ids.size>0&&!all.checked;
    $('#picked').textContent=`已选 ${ids.size} 条 · ${shots.size} 镜`;
    $('#pictureCount').textContent=frames.checked?`${images.size} 张，重复帧只发一次`:'不发送批注帧';
    $('#refChoices').hidden=!refs.size;
    $('#refCount').textContent=$('#sendReferences').checked?`${refs.size} 张`:'不发送示意图';
    submit.disabled=ids.size===0||!nativeChat.ready();
    submit.textContent=!nativeChat.ready()?'请选择聊天':ids.size?`发到聊天 · ${ids.size} 条`:'请先选择批注';
  }
  nativeChat.connect(update);
  $('#batchPicker').onchange=e=>{
    if(e.target===all)$$('#batchPicker [name="marked"]').forEach(i=>i.checked=all.checked);
    update();
  };
  update();
}

function roundInfo(id){
  const items=state.notes.map(n=>({n,o:n.offers.find(o=>o.batch===id)})).filter(it=>it.o)
    .sort((a,b)=>a.n.n-b.n.n||a.n.frame-b.n.frame);
  const selected=items.filter(({n,o})=>o.key&&n.pending&&n.active===o.id&&n.targets.every(byId));
  const ready=selected.length>0&&selected.every(({o})=>o.comparison?.batch===id&&o.comparison.base===state.current&&o.comparison.size===selected.length)
    && new Set(selected.map(({o})=>o.comparison.next)).size===1;
  const unclear=items.filter(({n,o})=>!o.key&&n.pending&&n.active===o.id).length;
  return {id,items,selected,ready,unclear};
}
function batchBar(o){
  if(!o?.batch)return '';
  const b=roundInfo(o.batch);
  const options=b.items.map(({n,o:v},i)=>{
    const label=n.closed?'已处理':v.applied?'已采纳':n.active!==v.id?'历史回复':n.replaced?'后续已采纳':!v.key?'需确认':
      !byId(n.n)?'待补回':v.comparison?.base===state.current?'可对比':v.chatPreview&&!v.comparison?'有试片':'待试绘';
    return `<option value="${n.id}" ${v===o?'selected':''}>${i+1} / ${b.items.length}　${num(n.n)} 镜 · ${label}</option>`;
  }).join('');
  return `<div class="roundBar">
    <div><strong>${o.checkedFrom?'合并修正':o.redo?'重新处理':'本轮统一处理'}</strong><small>${b.items.length} 条回复${b.unclear?' · '+b.unclear+' 条需确认':''}</small></div>
    <select id="roundNotes" aria-label="查看本轮回复">${options}</select>
    ${window.nativeChat?.playlistButton(b.items)||''}
    ${b.selected.length?`<button class="primary" data-do="${b.ready?'adoptBatch':'trustBatch'}">${b.ready?'统一采纳':'检查并统一试绘'} · ${b.selected.length} 条</button>`:''}</div>`;
}

function numberedCode(source,mathLines=[]){
  // Preserve real newlines for copying. Soft-wrapped lines keep a single number.
  const lines=source.match(/[^\n]*\n|[^\n]+$/g)||[];
  const flagged=new Set(mathLines);
  return `<pre class="sourceLines">${lines.map((line,i)=>`<span data-line="${i+1}"${flagged.has(i+1)?' class="mathLine"':''}>${esc(line)}</span>`).join('')}</pre>`;
}
function mathAdvice(o){
  if(!o?.mathLines?.length)return '';
  const lines=o.mathLines.slice(0,5).join('、')+(o.mathLines.length>5?'…':'');
  return `<div class="mathAdvice"><span>排版提醒 · 方案第 ${lines} 行可能用普通文字画了数学符号，请核对字形和间距。</span>
    <button data-do="inspectMath">定位源码</button></div>`;
}
async function trustBatch(){
  const b=roundInfo(offerNow().batch);
  if(!b.selected.length)return toast('没有可试绘的方案');
  const unique=new Map();
  for(const {n,o} of b.selected){
    if(!unique.has(o.key))unique.set(o.key,{o,n,shots:new Set()});
    for(const k of n.targets)unique.get(o.key).shots.add(k);
  }
  const code=[];
  for(const [key,{o,n,shots}] of unique){
    const file=await api('code/'+n.id+'/'+o.id);
    if(file.key!==key)throw new Error('方案已变化，请刷新后重新核对。');
    code.push(`<h3>第 ${[...shots].sort((a,b)=>a-b).map(num).join('、')} 镜 · ${key.slice(0,10)}</h3>${numberedCode(file.code,o.mathLines)}`);
  }
  const fields={batch:b.id,trust:[...unique.keys()].sort(),note:b.selected[0].n.id};
  const extra=state.reprocess&&window.reprocessUI;
  modal('检查本轮绘图代码',`<p>${b.selected.length} 条待处理批注，共 ${unique.size} 份代码。只试绘当前可用的方案。</p>
    <div class="reviewCode">${code.join('')}</div>
    ${extra?reprocessUI.trialOptions(b):''}
    <p class="warn">试绘会以当前用户权限运行这些 Python 代码，能访问本机文件。请只运行你信任的代码。试绘不会切换成片。</p>`,
    '信任并统一试绘',()=>extra?reprocessUI.trial(fields):run('compare-batch',fields));
  if(extra)reprocessUI.bindTrial(b);
}
function adoptBatch(){
  const b=roundInfo(offerNow().batch);
  if(!b.ready)return toast('请先在当前版重新统一试绘');
  const affected=[...new Set(b.selected.flatMap(({o})=>o.comparison.affected))].sort((a,b)=>a-b);
  const labels=b.selected.map(({n,o})=>`<div class="batchReply"><b>${scopeText(n)} · +${tc(n.frame/30,true)}</b><p>${esc(o.reply)}</p></div>`);
  const corrections=state.checks?.filter(r=>r.child&&b.selected.some(({o})=>o.id===r.offer));
  modal('统一采纳并合成',`<p>采纳以下 ${b.selected.length} 条批注的绘图方案，更新 ${affected.length} 镜（含相邻转场），保存为一个新版本。</p>
    ${corrections?.length?`<p class="warn">第 ${[...new Set(corrections.map(r=>num(r.n)))].join('、')} 镜另有画面检查生成的修正。这里采纳的是本轮试绘，不含那些后续修正。</p>`:''}
    <div class="picklist">${labels.join('')}</div><p>原版和其他批注都会保留。</p>`,
    '确认采纳并合成',()=>run('adopt-batch',{batch:b.id,note:b.selected[0].n.id}));
}

function sideLabel(f){return {after:'改后方案',before:'改前画面',prior:'上一轮画面'}[f.side];}
function historical(c){return c.base!==state.current&&c.next!==state.current;}
function pairPosition(note,c,player){
  if(!player||!Number.isFinite(player.duration)||!byId(note.n))return;
  const offset=clamp(Math.floor(player.currentTime*30+.00001),0,Math.round(player.duration*30)-1);
  const absolute=firstFrame(byId(note.n))+note.frame-Math.round(c.at*30)+offset;
  const row=state.shots.find(s=>absolute>=firstFrame(s)&&absolute<endFrame(s));
  if(row)return {n:row.n,frame:absolute-firstFrame(row),offset};
}
// A file is local to the current draft. Never persist object URLs, filenames
// or bytes in localStorage, or attach the last image to the next shot.
const draftImages=new Map();
let reviewImage,writingNote=false;
function referenceBox(){
  return `<div id="attachArea">
    <input type="file" accept="image/png,image/jpeg,image/webp" hidden id="refFile">
    <a id="refOpen" hidden target="_blank" rel="noopener" title="放大查看示意图"><img alt="待保存的示意图" id="refThumb"></a>
    <button type="button" id="browseRef">${icon('picture',16)} 导入示意图</button>
    <button type="button" id="removeRef" hidden>移除</button>
    <small id="refInfo" aria-live="polite"></small>
  </div>`;
}
function attachImage(editor,initial,change,warn,locked,pause=()=>{}){
  const area=editor.querySelector('#attachArea'),picker=area.querySelector('#refFile');
  const thumb=area.querySelector('#refThumb'),open=area.querySelector('#refOpen');
  const browse=area.querySelector('#browseRef'),remove=area.querySelector('#removeRef');
  const events=new AbortController();
  let file=null,url='';
  function show(next){
    if(url)URL.revokeObjectURL(url);
    file=next;url=file?URL.createObjectURL(file):'';
    open.hidden=remove.hidden=!file;
    if(file){thumb.src=url;open.href=url;}
    else {thumb.removeAttribute('src');open.removeAttribute('href');}
    browse.innerHTML=icon('picture',16)+(file?' 更换':' 导入示意图');
    area.querySelector('#refInfo').textContent=file?
      `${Math.ceil(file.size/1024)} KB · 随这条批注保存，点击缩略图可放大`:
      'Ctrl+V 粘贴或拖入 · 单张 PNG、JPG、WebP，最大 8 MB';
  }
  function set(next){
    if(locked()||!editor.isConnected)return;
    if(next&&(!['image/png','image/jpeg','image/webp'].includes(next.type)||!next.size||next.size>8*1024*1024))
      return warn('请选择 8 MB 以内的 PNG、JPEG 或 WebP 静态图。');
    pause();show(next);change(next);
  }
  function take(e){
    if(e.defaultPrevented||!editor.isConnected||!editor.getClientRects().length)return;
    const data=e.clipboardData||e.dataTransfer;
    if(!data)return;
    const files=[...data.files];
    if(!files.length)for(const item of data.items||[]){
      if(item.kind==='file'){const f=item.getAsFile();if(f)files.push(f);}
    }
    if(!files.length)return; // A normal text paste must still reach the textarea.
    e.preventDefault();area.classList.remove('over');
    if(files.length!==1)return warn('每条批注可带一张示意图，请一次选择一张。');
    set(files[0]);
  }
  document.addEventListener('paste',e=>{
    if($('#modal').open!==!!editor.closest('#modal'))return;
    if(e.target.closest?.('input,textarea,[contenteditable]')&&!editor.contains(e.target))return;
    take(e);
  },{signal:events.signal});
  editor.ondragover=e=>{
    if(!Array.from(e.dataTransfer?.types||[]).includes('Files'))return;
    e.preventDefault();area.classList.add('over');pause();
  };
  editor.ondragleave=e=>{if(!editor.contains(e.relatedTarget))area.classList.remove('over');};
  editor.ondrop=take;
  browse.onclick=()=>{if(!locked()){pause();picker.click();}};
  remove.onclick=()=>set(null);
  picker.onchange=()=>{if(picker.files[0])set(picker.files[0]);picker.value='';};
  show(initial);
  return {close(){
    events.abort();
    if(url)URL.revokeObjectURL(url);
    file=null;url='';
  }};
}
function referenceBadge(n){
  const labels=[n.followup?'追评 · '+sideLabel(n.followup):'',n.referenceHash?'有示意图':''].filter(Boolean);
  return labels.length?`<small>${labels.join(' · ')}</small>`:'';
}
function adjacentOptions(row){
  if(!state.adjacentNotes||state.shots.length<2)return '';
  const i=state.shots.indexOf(row);
  const choice=(s,side,label)=>`<label><input type="checkbox" name="${side}" ${s?`value="${s.n}"`:'disabled'}
    aria-label="同时修改${label}${s?' '+num(s.n):''}">${label} <b>${s?num(s.n):'—'}</b></label>`;
  return `<div class="adjacentOptions" role="group" aria-label="同时修改相邻镜头"><span>同时修改</span>
    ${choice(state.shots[i-1],'prev','上一镜')}${choice(state.shots[i+1],'next','下一镜')}</div>`;
}
function noteScope(editor,row){
  const scope=editor.querySelector('#noteScope,#followScope').value;
  const prev=editor.querySelector('[name="prev"]:checked'),next=editor.querySelector('[name="next"]:checked');
  if(scope==='shot'&&(prev||next))return {scope:'adjacent',bounds:[prev?+prev.value:row.n,next?+next.value:row.n]};
  return {scope};
}
function bindNoteScope(editor,row,remember=false){
  const select=editor.querySelector('#noteScope,#followScope'),single=select.options[0].text;
  const checks=[...editor.querySelectorAll('.adjacentOptions input:not(:disabled)')];
  const range=editor.querySelector('.followRange');
  const draft=remember&&draftScopes.get(row.n);
  if(draft?.scope==='scene'&&select.querySelector('[value="scene"]'))select.value='scene';
  // Never transfer a draft selection to a new neighbour after a timeline change.
  if(draft?.scope==='adjacent')for(const box of checks)box.checked=draft.bounds.includes(+box.value);
  select.disabled=select.options.length===1;
  function update(){
    const value=noteScope(editor,row);
    select.options[0].text=value.bounds?`第 ${[...new Set([value.bounds[0],row.n,value.bounds[1]])].map(num).join('、')} 镜`:single;
    if(range)range.hidden=value.scope!=='range';
    if(remember)draftScopes.set(row.n,value);
  }
  select.onchange=()=>{
    $('#screen')?.pause();
    for(const box of checks)box.checked=false;
    update();
  };
  for(const box of checks)box.onchange=()=>{
    $('#screen')?.pause();
    select.value='shot';
    update();
  };
  update();
}
async function createNote(v){
  v.pause();
  if(writingNote)return;
  const button=$('[data-do="note"]'),text=$('#note');
  if(!text.value.trim()){text.focus();return toast('请写下希望怎样修改画面。');}
  const payload={n:shot,frame,...noteScope($('#noteEditor'),current()),text:text.value,rev:state.rev};
  const file=draftImages.get(shot);
  button.disabled=writingNote=true;text.readOnly=true;
  try{
    if(file)payload.reference=await referenceData(file);
    await run('note',payload);
  }finally{
    button.disabled=writingNote=false;text.readOnly=false;
  }
}
function referenceData(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(',')[1]);
    reader.onerror=()=>reject(new Error('无法读取参考图，请重新选择'));
    reader.readAsDataURL(file);
  });
}
function continueNote(){
  if(lastJob?.phase==='running')return toast('请先等待本次任务完成');
  if(!state.followups)return toast('本地服务还没更新，请重启原生片场',true);
  const n=noteNow(),o=offerNow(),c=o.comparison,after=$('#after'),before=$('#before');
  after.pause();before.pause();
  const point=pairPosition(n,c,after);
  if(!point)return toast('请等待对比画面加载',true);
  const row=byId(point.n),scene=state.shots.filter(s=>s.scene===row.scene);
  const left=$('#leftSource')?.value||'before';
  const options=scene.length>1?`<option value="range">自选镜头范围</option><option value="scene">连续场景 ${num(scene[0].n)}–${num(scene.at(-1).n)}</option>`:'';
  const rangeOptions=items=>items.map(s=>`<option value="${s.n}" ${s.n===row.n?'selected':''}>${num(s.n)} 镜</option>`).join('');
  const ix=scene.indexOf(row);
  const body=`<div id="followEditor">
    <div class="between followMeta"><time>镜内 +${tc(point.frame/30,true)} · 第 ${point.frame+1} 帧</time>
      <select id="followScope" aria-label="批注范围"><option value="shot">仅第 ${num(row.n)} 镜</option>${options}</select></div>
    ${adjacentOptions(row)}
    <div class="followRange" hidden><label>从 <select id="rangeFrom">${rangeOptions(scene.slice(0,ix+1))}</select></label>
      <label>至 <select id="rangeTo">${rangeOptions(scene.slice(ix))}</select></label><small>范围包含当前镜头</small></div>
    <div class="sideChoices">${[left,'after'].map(side=>`<label>
      <canvas width="480" height="270" id="still-${side==='prior'?'before':side}"></canvas>
      <span><input name="followSide" type="radio" value="${side}" ${side==='after'?'checked':''}>${sideLabel({side})}</span></label>`).join('')}</div>
    <label for="feedbackText">这版还需要怎样调整？</label>
    <textarea id="feedbackText" maxlength="2000" rows="3" placeholder="写下想保留的细节和需要修改的地方"></textarea>
    ${referenceBox()}
    ${historical(c)?'<p class="warn">这是历史对比。追评会从所选的旧版起草。采纳前需在当前剪辑上重新试绘。</p>':''}
    <p class="sendInfo">只在本机新增批注，保留这帧和所选版本的代码。原方案和当前剪辑不变，确认发送后才会交给 Codex。</p>
    <p class="warn" role="alert" id="followError" hidden></p></div>`;
  let file=null,saving=false;
  modal(`继续批注 · 第 ${num(row.n)} 镜`,body,'保存批注',async()=>{
    if(saving||!text.value.trim())return;
    saving=true;save.disabled=true;error.hidden=true;
    $$('#modal [data-do="dismiss"]').forEach(b=>b.disabled=true);
    save.textContent='正在保存…';
    try{
      const payload={...point,note:n.id,offer:o.id,base:c.base,next:c.next,
        side:editor.querySelector('[name="followSide"]:checked').value,...noteScope(editor,row),text:text.value.trim()};
      if(payload.scope==='range')payload.bounds=[+$('#rangeFrom').value,+$('#rangeTo').value];
      if(file)payload.reference=await referenceData(file);
      const result=await api('followup',payload);
      dialog.close();
      await refresh();
      noteId=result.note;offerId=noteNow()?.active;go('compare');
      toast('追评已保存在本机，未发送给 Codex');
    }catch(err){
      if(dialog.open)warn(err.message);else toast('批注已保存，请刷新查看',true);
      saving=false;save.disabled=!text.value.trim();save.textContent='保存批注';
      $$('#modal [data-do="dismiss"]').forEach(b=>b.disabled=false);
    }
  });
  const dialog=$('#modal'),editor=$('#followEditor'),text=$('#feedbackText');
  const save=dialog.querySelector('[data-do="confirm"]'),error=$('#followError');
  bindNoteScope(editor,row);
  const warn=message=>{error.textContent=message;error.hidden=false;};
  const guard=e=>{if(saving)e.preventDefault();};
  dialog.addEventListener('cancel',guard);
  const attachment=attachImage(editor,null,next=>{file=next;error.hidden=true;},warn,()=>saving);
  dialog.addEventListener('close',()=>{
    dialog.removeEventListener('cancel',guard);attachment.close();file=null;
  },{once:true});
  save.disabled=true;
  text.oninput=()=>save.disabled=saving||!text.value.trim();
  seekPair(point.offset);
  for(const video of [before,after]){
    const canvas=$('#still-'+video.id);
    const paint=()=>canvas.getContext('2d').drawImage(video,0,0,480,270);
    if(video.seeking||video.readyState<2)video.addEventListener('seeked',paint,{once:true});
    else paint();
  }
  text.focus({preventScroll:true});
}
function ancestry(n){
  const f=n.followup,children=state.notes.filter(k=>k.followup?.note===n.id&&k.followup.offer===offerId);
  if(!f&&!children.length&&!n.referenceHash)return '';
  return `<div class="lineage">${f?`<span>追评 · 来自第 ${num(f.parentShot)} 镜的${sideLabel(f)}</span>
    <button data-do="parentNote">回看上一轮</button>
    <a href="/note-image/${n.id}/frame.png" target="_blank" rel="noopener">批注帧</a>`:''}
    ${n.referenceHash?`<a class="reference" href="/note-image/${n.id}/reference.png" target="_blank" rel="noopener">
    <img src="/note-image/${n.id}/reference.png" alt="示意图缩略图"> 查看示意图</a>`:''}
    ${children.map((kid,i)=>`<button data-note="${kid.id}">追评 ${i+1} · ${num(kid.n)} 镜 +${tc(kid.frame/30,true)}</button>`).join('')}</div>`;
}

function compare(){
  const n=noteNow(),o=offerNow(),c=o?.comparison;
  const valid=c?.base===state.current;
  const canFollow=!!c&&!o.timingMismatch&&state.history.find(v=>v.id===c.base)?.plan.attached===active().plan.attached;
  const unified=!!c?.batch;
  const present=n&&byId(n.n);
  const pending=state.checks?.some(r=>r.pending===o?.id&&r.child===n?.id&&r.status==='waiting'&&r.current===state.current);
  const left=c?.prior&&(c.priorVersion?resumeFollowup?.preview===c.prior:resumeFollowup?.preview!==c.before)?'prior':'before';
  const label=n?.targets.length>1?'修改范围 '+scopeText(n):'单镜返工';
  const list=`<aside class="sidebar tasklist"><div class="between"><h2>返工记录</h2><small>${state.notes.length} 条</small></div>
    ${batchButton()}${window.reprocessUI?.buttons()||''}${window.inspectionUI?.recent()||''}<div class="notes">${state.notes.slice().reverse().map(a=>noteCard(a,n===a)).join('')}</div></aside>`;
  if(!n){
    main.innerHTML=list+`<div class="panel empty"><h2>还没有批注</h2><button data-tab="review">去分镜审片</button></div>`;return;
  }
  const head=`<div class="pagehead"><div><h1>第 ${num(n.n)} 镜 <span>·</span> ${label}</h1>
    <p class="quote">${esc(n.text)}</p></div>${present?`<button data-do="gotoMark">${n.followup?'在分镜中定位':'回到批注帧'}</button>`:'<button data-tab="splice">先补回镜头</button>'}</div>`;
  const actions=`<div class="actions">
    ${!n.example&&!n.closed?`<button data-do="readLocal">读入本地方案</button>
      <button class="${!o?'primary':''}" data-do="ask">请 Codex 起草</button>`:''}
    ${!n.example?`<button data-do="resolve">${n.closed?'重新打开':'标为已处理'}</button>`:''}
    ${o?.key?`<button data-do="code">${icon('code')} 查看源码</button>`:''}
    ${present&&o?.key&&!n.closed&&!o.applied?
      (valid&&!unified?'<button class="primary" data-do="adopt">采纳并合成</button>':
        `<button class="${o.batch||pending?'':'primary'}" data-do="trust">${pending?'只试绘，不复核':o.batch?'单独试绘本方案':c?'在当前版重新试绘':'检查代码并试绘'}</button>`):''}
    ${o?.applied?'<span class="pill">当前版已采纳</span>':''}</div>`;
  const canvas=c?`<div class="pair">
      <div><div class="between"><strong>改前</strong>${c.prior?`<select id="leftSource" aria-label="选择改前画面">
        <option value="prior" ${left==='prior'?'selected':''}>${c.priorVersion?'原返工前':'上一轮画面'}</option>
        <option value="before" ${left==='before'?'selected':''}>${valid?'当前剪辑':'试绘时的剪辑'}</option></select>`:
        `<small>${valid?'当前剪辑':'试绘时的剪辑'}</small>`}</div>
        <video id="before" src="/preview/${c[left]}" muted playsinline preload="auto"></video></div>
      <div><div class="between"><strong>改后</strong><small>${o.applied?'已采纳':'候选方案'}</small></div>
        <video id="after" src="/preview/${c.after}" playsinline preload="auto"></video></div>
    </div><div class="compareCtrls">
      ${icb('prevFrame','back','上一帧')}${icb('play','play','同步播放','central')}${icb('nextFrame','forward','下一帧')}
      <input type="range" class="scrub" min="0" max="1" step="1" aria-label="同步定位" id="pairSeek" value="0">
      <time id="pairTime"></time><select id="pairSound" aria-label="试听声轨">
        <option value="after">听改后</option><option value="before">听改前</option></select>
      ${icb('mute','sound','静音')}<select id="pairSpeed" aria-label="同步播放速度">
        <option value="1">1×</option><option value="0.5">0.5×</option><option value="0.25">0.25×</option></select>
      <button data-do="mark">批注帧</button></div>
    <div class="reviewPosition"><div><strong id="liveShot">${canFollow?'正在定位…':'时间线已变化，请重新试绘后继续批注'}</strong>
      <time id="liveFrame"></time></div>
      <select id="cueJump" aria-label="按本段旁白定位" hidden></select>
      ${state.checks&&window.inspectionUI?`<button data-do="sampleCheck" title="在本机抽取改后画面，确认后才会发给 Codex" disabled>${icon('search',16)} 画面检查</button>`:''}
      <button data-do="follow" class="continueButton" disabled>${icon('comment',16)} 继续批注</button></div>
    <p class="summary">${unified?'本段试绘':'原生绘制'} <b>${c.affected.map(num).join('、')}</b>　全片沿用 ${c.reused} 镜${!unified&&c.affected.length>n.targets.length?'　·　含相邻镜头的转场':''}</p>`:
    o?.chatPreview?nativeChat.clip(n,o,present,actions):
    `<div class="proposal"><video src="${n.followup?'/preview/'+n.followup.preview:'/movie/'+state.current+'.mp4'}" id="prior" muted playsinline controls preload="metadata"></video>
     <div><h2>${o?o.key?'等待试绘':'需要确认':n.followup?'追评已保存':'批注已保存'}</h2><p>${o?o.key?'先检查绘图代码。试绘生成独立样片，只有采纳后才会更新成片。':'请查看下方的回复。这条批注仍保留，未生成可执行方案。':n.followup?'左侧为追评时选定的画面。继续起草会沿用这版绘图代码，保留上一轮方案。':'可以委托已登录的 Codex，或在下方的本地委托目录完成方案。'}</p>${actions}</div></div>`;
  const description=o?`<div class="reply">
     <div class="between"><h2>${esc(o.source)}</h2>${n.offers.length>1?`<select id="offers" aria-label="绘制方案版本">${n.offers.map((v,i)=>`<option value="${v.id}" ${v===o?'selected':''}>方案 ${i+1} · ${esc(v.source)}</option>`).join('')}</select>`:''}</div>
     ${o.redo?`<p class="redoBasis">起草依据 · ${esc(state.history.find(v=>v.id===o.redo.base)?.label)}${o.redo.focus?' · '+esc(o.redo.focus):''}</p>`:''}
     ${o.soundLabels?.length?`<p class="cueBadge">${icon('sound',15)} 候选音效 · ${esc(o.soundLabels.join('、'))}</p>`:''}
     ${mathAdvice(o)}<p>${esc(o.reply)}</p>${c?actions:''}</div>`:'';
  const handoff=!n.example?`<details class="handoff" ${o?'':'open'}><summary>本地委托文件</summary>
    <p>委托包含批注帧、${n.referenceHash?'参考图、':''}原生场景代码和相关绘图版本。请让 Agent 读取「委托.md」，在同目录编辑「方案.py」。完成后点「读入本地方案」，检查代码再试绘。</p>
    <div class="path"><code>${esc(n.folder)}</code><button data-do="copy">复制委托</button></div></details>`:'';
  main.innerHTML=list+`<section class="panel">${batchBar(o)}${head}${ancestry(n)}${canvas}<div id="checkPanel"></div>${description}${handoff}</section>`;
  window.inspectionUI?.panel(n,o);
  const cards=$('.tasklist .notes'),chosen=cards.querySelector('.chosen');
  if(chosen)cards.scrollTop+=chosen.getBoundingClientRect().top-cards.getBoundingClientRect().top-20;
  if($('#roundNotes'))$('#roundNotes').onchange=e=>{
    noteId=e.target.value;offerId=noteNow().offers.find(a=>a.batch===o.batch).id;render();
  };
  if($('#offers'))$('#offers').onchange=e=>{offerId=e.target.value;render();};
  if(c)setupPair(c,n,canFollow);
  else if(o?.chatPreview)nativeChat.playClip(n,present,o.chatClock);
  else if(n.followup)seekWhenReady($('#prior'),(n.followup.offset+.5)/30);
  else if(present)seekWhenReady($('#prior'),atFrame(present,n.frame));
}
function setupPair(c,n,canFollow){
  const a=$('#before'),b=$('#after'),r=$('#pairSeek');
  a.volume=b.volume=.86;
  $('#pairSound').onchange=e=>{
    const muted=a.muted&&b.muted;
    a.muted=b.muted=true;
    if(!muted)(e.target.value==='before'?a:b).muted=false;
  };
  $('#pairSpeed').onchange=e=>{a.playbackRate=b.playbackRate=+e.target.value;};
  const at=resumeFollowup&&[c.before,c.after,c.prior].includes(resumeFollowup.preview)?resumeFollowup.offset/30:c.at;
  resumeFollowup=null;
  seekWhenReady(a,at+1/60);seekWhenReady(b,at+1/60);
  const left=$('#leftSource');
  if(left)left.onchange=()=>{
    b.pause();a.pause();
    a.src='/preview/'+c[left.value];
    seekWhenReady(a,b.currentTime);
    show();
  };
  function show(){
    if(b!==$('#after')||!Number.isFinite(b.duration))return;
    r.max=Math.max(1,Math.round(b.duration*30)-1);
    r.value=Math.floor(b.currentTime*30);
    r.style.setProperty('--fill',100*r.value/r.max+'%');
    $('#pairTime').textContent=tc(b.currentTime,true);
    if(canFollow){
      const select=$('#cueJump');
      if(!select.options.length){
        const first=firstFrame(byId(n.n))+n.frame-Math.round(c.at*30);
        select.add(new Option('按旁白定位',''));
        for(const q of state.cues){
          const f=Math.round(q.a*30)-first;
          if(f>=0&&f<=+r.max)select.add(new Option(num(q.n)+' · '+q.text,String(f)));
        }
        select.hidden=select.options.length<2;
        select.onchange=()=>{
          if(select.value!==''){seekPair(+select.value);select.selectedIndex=0;}
        };
      }
      const pos=pairPosition(n,c,b);
      $('[data-do="follow"]').disabled=!pos||a.readyState<2||b.readyState<2;
      const inspect=$('[data-do="sampleCheck"]');
      if(inspect){
        const inScope=pos&&n.targets.includes(pos.n);
        inspect.disabled=!inScope||b.readyState<2;
        inspect.title=inScope?'在本机抽取改后画面，确认后才会发给 Codex':'请先定位到这条批注负责的镜头';
      }
      if(pos){
        $('#liveShot').textContent=`${historical(c)?'历史对比':'当前画面'} · 第 ${num(pos.n)} 镜`;
        $('#liveFrame').textContent=`+${tc(pos.frame/30,true)} · 第 ${pos.frame+1} 帧`;
      }
    }
  }
  function sync(){
    if(b!==$('#after'))return;
    const drift=a.currentTime-b.currentTime;
    if(Math.abs(drift)>.085&&!a.seeking)a.currentTime=b.currentTime;
    a.playbackRate=b.playbackRate*(Math.abs(drift)>.018?clamp(1-drift*1.3,.9,1.1):1);
    show();
    if(!b.paused)tick=requestAnimationFrame(sync);
  }
  b.onplay=()=>{playIcon(true);a.currentTime=b.currentTime;a.play().catch(()=>{});cancelAnimationFrame(tick);sync();};
  b.onpause=()=>{a.pause();a.currentTime=b.currentTime;playIcon(false);show();};
  a.onloadeddata=a.onseeked=b.onloadeddata=b.onseeked=b.onloadedmetadata=show;
  r.oninput=()=>seekPair(+r.value);
}
function seekPair(f) {
  const a=$('#before'),b=$('#after');b.pause();a.pause();
  const t=(clamp(f,0,Math.max(0,Math.round(b.duration*30)-1))+.5)/30;
  if(Number.isFinite(t))a.currentTime=b.currentTime=t;
}
async function inspectCode(trust,focusMath=false){
  const n=noteNow(),o=offerNow();
  const info=await api('code/'+n.id+'/'+o.id);
  modal('原生绘图代码',`<p>${esc(o.source)} · 版本 ${info.key.slice(0,12)}</p>${numberedCode(info.code,o.mathLines)}
    ${trust?'<p class="warn">试绘会以当前用户权限在本机运行这段 Python，能访问本机文件。请仅运行你信任的代码。</p>':''}`,
    trust?'信任此版本并试绘':'',()=>run('compare',{note:n.id,offer:o.id,trust:info.key}),'关闭');
  if(focusMath)$('#modal .mathLine')?.scrollIntoView({block:'center'});
}


function splice() {
  const g=state.insert;
  if(!g){go('review');return;}
  const applied=active().plan.attached,clip=attachedPreview?g.afterPreview:g.before;
  const offset=g.cut-start(byId(g.after));
  const track=[byId(g.after),...(attachedPreview?g.shots:[]),byId(g.next)];
  const first=g.ids[0],last=g.ids.at(-1);
  const cutLabel=`${num(first)}–${num(last)}`;
  main.innerHTML=`<section class="panel">
    <div class="pagehead"><div><h1>片尾接缝 <span>·</span> ${cutLabel}</h1>
      <p>${applied?'三个镜头已加入当前剪辑。':'当前剪辑保留测试缺口。'} 可先预览，再决定是否更改。</p></div>
      <span class="pill ${applied?'':'amber'}">${applied?'已补回':'待补'} · ${g.added.toFixed(1)} 秒</span></div>
    <div class="spliceGrid"><div class="joinPreview">
      <div class="between"><h2>接缝样片</h2><div class="switch">
        <button data-insert="0" class="${attachedPreview?'':'on'}">缺段版</button>
        <button data-insert="1" class="${attachedPreview?'on':''}">补回版</button></div></div>
      ${clip?`<video playsinline controls id="join" preload="metadata" src="/preview/${clip}"></video>`:
        '<div class="empty"><p>用原生画面预览补段两侧的切点</p><button class="primary" data-do="prepare">生成接缝样片</button></div>'}
      <div class="rail joined">${track.map(s=>`<button class="${s.extra?'extra':''}" data-jump="${s.n}" style="flex-grow:${s.end-s.start}">${num(s.n)}</button>`).join('')}</div>
      <div class="between frameInfo"><span>从 ${num(g.after)} 播到 ${num(g.next)} 镜</span><span>点击镜号定位</span></div>
      <div class="audio"><div class="between"><h2>待补原声</h2><small>48 kHz · ${Math.round(g.added*48000).toLocaleString()} 采样点</small></div>
        <canvas id="wave" width="1344" height="96"></canvas>
        <audio controls src="/insert.wav" id="voice" preload="metadata"></audio></div>
    </div><div class="joinDetails">
      <h2>补段内容</h2>
      ${g.shots.map(s=>`<button class="added" data-jump="${s.n}">
        <div class="between"><b>${num(s.n)}　${esc(s.title)}</b><time>${(s.end-s.start).toFixed(1)} s</time></div>
        <p>${esc(s.text)}</p></button>`).join('')}
      <div class="facts">
        <div><span>插入点</span><time>${tc(g.cut,true)}</time></div>
        <div><span>第 ${num(g.next)} 镜</span><time>${tc(g.cut,true)} → ${tc(g.cut+g.added,true)}</time></div>
        <div><span>片尾音乐</span><time>${tc(g.cut+g.added-g.lead,true)} 起</time></div>
        <div><span>新增字幕</span><b>${g.cues.length} 条</b></div>
      </div>
      <button class="primary stretch" data-do="splice">${applied?'撤回补段':`补回 ${cutLabel} 镜`}</button>
      <small>${g.custom.length?'保留 '+g.custom.map(num).join('、')+' 镜的返工版本。':''}将生成独立版本，原工程和录音保持不变。</small>
    </div></div></section>`;
  const j=$('#join'),audio=$('#voice');
  if(j){
    seekWhenReady(j,Math.max(0,offset-1.1));
    j.onplay=()=>audio.pause();
    j.ontimeupdate=()=>{
      const t=j.currentTime-offset;
      const id=t<0?g.after:track.find(s=>s.extra&&s.end>t+g.cut)?.n||g.next;
      $$('[data-jump]').forEach(b=>b.classList.toggle('here',+b.dataset.jump===id));
    };
  }
  audio.onplay=()=>j?.pause();
  wave(audio,g).catch(()=>{if($('#wave'))$('#wave').hidden=true;});
}
async function wave(audio,g){
  const buf=await (await fetch('/insert.wav')).arrayBuffer();
  const ctx=new OfflineAudioContext(1,1,48000);
  const pcm=(await ctx.decodeAudioData(buf)).getChannelData(0);
  if(audio!==$('#voice'))return;
  const cv=$('#wave'),gfx=cv.getContext('2d'),w=cv.width,h=cv.height;
  const peaks=[];
  for(let i=0;i<w;i+=4){
    let peak=0;
    for(let k=Math.floor(i/w*pcm.length);k<(i+4)/w*pcm.length;k++)peak=Math.max(peak,Math.abs(pcm[k]));
    peaks.push(Math.max(2,Math.min(h,(peak**.7)*h*1.2)));
  }
  const draw=()=>{
    gfx.clearRect(0,0,w,h);
    peaks.forEach((a,i)=>{gfx.fillStyle=i*4/w<audio.currentTime/g.added?'#ffd692':'#73c9c6';gfx.fillRect(i*4,(h-a)/2,2.5,a);});
    gfx.fillStyle='#ecb95d';for(const s of g.shots.slice(1))gfx.fillRect((s.start-g.cut)/g.added*w,2,2,h-4);
  };
  draw();audio.ontimeupdate=draw;
  cv.onclick=e=>{audio.currentTime=clamp(e.offsetX/cv.clientWidth,0,1)*g.added;draw();};
}
function versions(){
  const v=state.history.find(r=>r.id===versionId),live=v.id===state.current;
  const inputs=state.insert&&!v.plan.attached;
  const block=inputs?'待补回片尾镜头':state.notes.some(n=>n.pending)?'还有未处理的批注':'';
  const codes=[['mp4','审片 MP4'],['srt','字幕'],['csv','分镜时间表'],['json','剪辑记录'],['tsv','声音事件']];
  if(state.insert||state.dubbing) codes.push(['m4a','无损旁白']);
  if(state.insert||state.dubbing?.score) codes.push(['flac','配乐与拟音']);
  if(v.verified)codes.push(['verified.json','校验记录']);
  const list=state.history.map((r,i)=>`<button class="noteCard ${r===v?'chosen':''}" data-version="${r.id}">
    <div class="between"><b>V${String(i+1).padStart(2,'0')} · ${esc(r.label)}</b>${r.id===state.current?'<span class="pill">当前</span>':''}</div>
    <p>${r.shots} 镜　${tc(r.total,true)}</p>
    <small>${esc(r.time.slice(5,16).replace('T',' '))}　${r.verified?'已校验':'已合成'}</small></button>`);
  main.innerHTML=`<aside class="sidebar tasklist"><div class="between"><h2>成片版本</h2><small>${list.length} 版</small></div>
    <div class="notes">${list.reverse().join('')}</div></aside>
    <section class="panel">
      <div class="pagehead"><div><h1>${esc(state.title)} <span>·</span> ${esc(v.label)}</h1>
        <p>${v.shots} 镜　${tc(v.total,true)}　${v.cues} 条字幕　2560 × 1440　30 fps</p></div>
        <span class="pill ${inputs?'amber':''}">${state.signoff?.id===v.id?'已审定':inputs?'保留缺段':'待审片'}</span></div>
      <div class="exportGrid"><div><video playsinline preload="metadata" controls id="master" src="/movie/${v.id}.mp4"></video>
        <p class="summary">沿用 ${v.shots-v.generated.length} 镜${v.generated.length?`　原生绘制 <b>${v.generated.map(num).join('、')}</b>`:''}</p>
      </div><div class="exportOptions">
        <h2>导出本版</h2>
        <div class="downloads">${codes.map(([ext,label])=>`<a download href="/export/${v.id}.${ext}">${icon('download',15)} ${label}</a>`).join('')}</div>
        <hr><h2>版本管理</h2>
        ${live?`<p>${block||'审定标记仅保存在本机。'}</p><button data-do="verify">${v.verified?'重新校验':'逐镜校验'}</button>
          <button class="primary" data-do="signoff" ${block||state.signoff?.id===v.id?'disabled':''}>标记审定</button>`:
          '<p>预览历史版本不影响当前剪辑。</p><button data-do="restore" class="primary">切换到这版</button>'}
      </div></div>
      <details class="handoff"><summary>本地文件与服务</summary><p>原生工程</p><code>${esc(state.sourcePath)}</code><p>剪辑、试绘与版本</p><code>${esc(state.folder)}</code>
      <div class="actions"><button data-do="shutdown">关闭本地服务</button></div></details>
    </section>`;
  seekWhenReady($('#master'),Math.min(v.total*.1,2.82));
}


function jump(n) {
  const g=state.insert;
  if(!attachedPreview&&g.ids.includes(n)){attachedPreview=true;render();}
  const j=$('#join'); if(!j)return toast('请先生成接缝样片');
  const offset=g.cut-start(byId(g.after));
  const t=n===g.after?0:n===g.next?offset+(attachedPreview?g.added:0):offset+g.shots.find(s=>s.n===n).start-g.cut;
  seekWhenReady(j,t+.017);
  j.play().catch(()=>{});
}
async function act(action){
  const n=noteNow(),o=offerNow(),v=$('#screen')||$('#after');
  switch(action){
    case 'play':
      if(!v)return;
      if(!v.paused)return v.pause();
      if(tab==='review'){
        const [a,b]=scopes();
        if(v.currentTime>=b-.045||v.currentTime<a)v.currentTime=a+.001;
      }else if(v.ended||v.currentTime>=v.duration-.045)seekPair(0);
      return v.play();
    case 'prevFrame':case 'nextFrame':{
      const delta=action==='prevFrame'?-1:1;
      if($('#screen')){v.pause();v.currentTime=atFrame(current(),frame+delta);setClock(v);}
      else if($('#after'))seekPair(Math.floor(v.currentTime*30)+delta);
      break;
    }
    case 'prevShot':case 'nextShot':{
      const index=state.shots.indexOf(current())+(action==='prevShot'?-1:1);
      const s=state.shots[index];if(s)selectShot(s.n);break;
    }
    case 'mute':{
      const sound=$('#pairSound')?.value==='before'?$('#before'):v;
      sound.muted=!sound.muted;$('[data-do="mute"]').innerHTML=icon(sound.muted?'mute':'sound');break;
    }
    case 'full':return v.requestFullscreen();
    case 'note':return createNote(v);
    case 'gotoMark':return selectShot(n.n,n.frame/30);
    case 'mark':return seekPair(Math.round(o.comparison.at*30));
    case 'readLocal':return run('local',{note:n.id});
    case 'resolve':return run('resolve',{note:n.id,closed:!n.closed});
    case 'copy':
      await navigator.clipboard.writeText(`请阅读「${n.folder}」里的「委托.md」、「批注帧.png」${n.referenceHash?'和「参考图.png」':''}，按批注修改同目录里的「方案.py」，在「回复.txt」里简述改动。保留原工程，交给片场试绘。`);
      return toast('已复制给 Agent 的委托和本地路径');
    case 'code':return inspectCode(false);
    case 'inspectMath':return inspectCode(false,true);
    case 'trust':return inspectCode(true);
    case 'follow':return continueNote();
    case 'sampleCheck':return inspectionUI.sample();
    case 'checkHistory':return inspectionUI.history();
    case 'reprocess':return reprocessUI.choose();
    case 'openQueue':return reprocessUI.view();
    case 'parentNote':
      resumeFollowup=n.followup;noteId=resumeFollowup.note;offerId=resumeFollowup.offer;return go('compare');
    case 'batch':return selectBatch();
    case 'chatDetails':return nativeChat.details();
    case 'chatPlayAll':return nativeChat.playlist(roundInfo(o.batch).items);
    case 'stopChat':return nativeChat.stop();
    case 'copyChat':
      await navigator.clipboard.writeText(state.chat.ticket.instruction);
      return toast('已复制本轮任务单入口');
    case 'trustBatch':return trustBatch();
    case 'adoptBatch':return adoptBatch();
    case 'ask':return modal('交给 Codex 起草',
      `<p>会通过已登录的 Codex CLI 发起一次独立任务，使用你的账号额度。</p><p>发送这条批注、目标分镜描述、字幕时间、场景函数、${n.followup?sideLabel(n.followup):'已有'}的绘图代码和一张批注帧。视频与音轨留在本机。</p>
      ${n.referenceHash?'<label class="check"><input type="checkbox" id="sendRef" checked>同时发送这条批注的示意图</label>':''}
      <p>返回的 Python 代码先展示给你检查，确认后才会在本机执行。</p>`,
      '发送并起草',()=>run('codex',{note:n.id,send:true,reference:!!$('#sendRef')?.checked}));
    case 'adopt':return modal('采纳返工方案',
      `<p>更新 ${o.comparison.affected.map(num).join('、')} 镜，沿用其余 ${o.comparison.reused} 镜。合成成功后再切换版本，旧版继续保留。</p>`,
      '采纳并合成',()=>run('adopt',{note:n.id,offer:o.id}));
    case 'prepare':return run('preview-splice');
    case 'splice':{
      const g=state.insert,inserting=!active().plan.attached;
      return modal(inserting?'把片尾三镜接回成片':'撤回片尾补段',
        `<p>将在 ${tc(g.cut,true)} ${inserting?'插入':'移除'} ${g.added} 秒，旁白、字幕、音乐、拟音和后续镜头一起${inserting?'顺延':'前移'}。</p>
        <p>${state.shots.length} 镜 → ${state.shots.length+(inserting?1:-1)*g.ids.length} 镜，旧版保留。</p>`,
        inserting?'确认补回':'确认撤回',()=>run('splice',{attached:inserting}));
    }
    case 'restore':return run('restore',{version:versionId});
    case 'verify':return run('verify');
    case 'shutdown':return modal('关闭当前原生工作台','<p>剪辑记录和成片保存在本机。关闭后，其他打开这份工程的页面也会断开。</p>','确认关闭',async()=>{
      await api('shutdown',{confirmed:true});stopAll();clearTimeout(jobTimer);
      $('header').hidden=true;main.className='empty';main.textContent='本地服务已关闭。双击启动器可重新打开。';
    });
    case 'signoff':return modal('标记本版已审定','<p>请确认已审看整片。片场会再次校验视频包，并将审定记录保存在本机。</p>','已审看，确认标记',()=>run('signoff',{confirmed:true}));
    case 'jobToggle':return compactProgress(!$('#progress').classList.contains('compact'));
    case 'cancel':{
      const current=lastJob.id;
      const result=await api('cancel',{id:current});
      if(lastJob.id===current&&lastJob.phase==='running'&&result.job.phase==='running')progress(result.job);
      return;
    }
    case 'dismiss':return $('#modal').close();
    case 'confirm':if(!$('#followEditor,#voiceEditor,#balancePanel,#pausePanel'))$('#modal').close();return onConfirm?.();
  }
}
document.addEventListener('click',async e=>{
  const b=e.target.closest('button');
  if(!b||b.disabled)return;
  const d=b.dataset;
  try{
    if(d.tab){if(d.tab==='versions'&&tab!=='versions')versionId=state.current;return go(d.tab);}
    if(d.do)return await act(d.do);
    if(d.shot&&tab==='dubbing')return openDubbing(+d.shot);
    if(d.shot)return selectShot(+d.shot);
    if(d.scope){scope=d.scope;return detail();}
    if(d.time){const v=$('#screen');v.pause();v.currentTime=Math.max(start(current())+.001,+d.time+.001);setClock(v);return;}
    if(d.proof){const p=state.proofs[+d.proof];scope='shot';return selectShot(p.n,p.at);}
    if(d.note){noteId=d.note;offerId=noteNow()?.active;return go('compare');}
    if(d.version){versionId=d.version;return render();}
    if(d.insert){attachedPreview=d.insert==='1';return render();}
    if(d.jump)return jump(+d.jump);
  }catch(ex){toast(ex.message,true);}
});
document.addEventListener('keydown',e=>{
  if(!state||$('#modal').open||e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,textarea,select,audio,video'))return;
  if(!$('#screen')&&!$('#after')){
    if(e.code==='Space'&&$('.player')&&!e.target.closest('button')){
      e.preventDefault();$('.player video').click();
    }
    return;
  }
  const k={Space:'play',ArrowRight:'nextFrame',ArrowLeft:'prevFrame'}[e.code];
  if(k){e.preventDefault();act(k).catch(ex=>toast(ex.message,true));}
});
document.addEventListener('play',e=>{
  if(!['before','after'].includes(e.target.id))$$('audio,video').filter(a=>a!==e.target).forEach(v=>v.pause());
},true);
function route(){
  const id=location.hash.slice(1);
  if(state.mixing&&/^mix(\/\d{1,5}[a-z]{0,3})?$/i.test(id)){
    const code=id.split('/')[1]?.toLowerCase();
    const row=state.shots.find(s=>num(s.n).toLowerCase()===code)||state.shots[0];
    window.mixUI.enter(row.n,0);
    tab='mix';return render();
  }
  const target=/^compare\/(\d{1,5}[a-z]{0,3})$/i.exec(id);
  if(target&&state){
    const key=target[1].toLowerCase();
    const notes=state.notes.filter(n=>state.dubbing?num(n.n).toLowerCase()===key:n.n===+key).reverse();
    const selected=notes.find(n=>n.offers.some(o=>o.comparison))||notes[0];
    if(selected){
      noteId=selected.id;
      offerId=selected.offers.slice().reverse().find(o=>o.comparison)?.id||selected.active;
    }
    return go('compare');
  }
  if(state.dubbing){
    const deep=/^(review|dubbing)\/(\d{1,5}[a-z]{0,3})$/i.exec(id);
    const row=deep&&state.shots.find(s=>num(s.n).toLowerCase()===deep[2].toLowerCase());
    if(row){shot=row.n;frame=0;query='';chapter='';return go(deep[1].toLowerCase());}
  }
  go(['review','proofs','compare','versions',...(state.dubbing?['dubbing']:[]),...(state.insert?['splice']:[])].includes(id)?id:'review');
}
window.addEventListener('hashchange',route);
refresh().then(route).catch(ex=>{main.textContent=ex.message;});
