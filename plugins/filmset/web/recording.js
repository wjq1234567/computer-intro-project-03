'use strict';
// Source numbers are stable. Only the positions of the surrounding clips change.
const takes=(()=>{
 let deck=null,player=null,epoch=0,observer=null,raf=0;
 const r=()=>state.recording;
 const action=(cmd,n,label,cls='',off=false)=>btn('take:'+cmd,n,label,cls,off);
 const rangeLabel=()=>r().rows.length===1?r().rows[0].unitId:r().rows[0].unitId+'–'+r().rows.at(-1).unitId;
 const fmt=t=>time(t);
 const url=key=>projectPath+'/takes/'+key;
 function close(){
   epoch++;cancelAnimationFrame(raf);
   observer?.disconnect();observer=null;
   if(player){player.pause();player.removeAttribute('src');player.load();}
   player=null;deck=null;
 }
 function panel(){
   const d=r(),attached=d.inserted;
   if(!d.rows.length)return '<h2>分镜原声</h2><p class="note">点击波形或选择镜号试听。</p>';
   return '<div class="row"><h2>'+(attached?'已补入片段':'待补片段')+'</h2><span class="badge '+(attached?'good':'gold')+'">'+
     d.rows.length+' 镜 · '+d.length.toFixed(1)+' 秒</span></div>'+
     '<div class="splicePath mono"><span>'+d.after+'</span><i></i><b>'+rangeLabel()+'</b><i></i><span>'+(d.next||'片尾')+'</span></div>'+
     '<div class="row"><small>独立录音 · 旁白音频.m4a</small>'+action('extra','play','试听整段','secondary')+'</div>'+
     '<div class="cueBank">'+d.rows.map((s,i)=>'<button class="insertCue" data-act="take:cue'+i+'"><span class="row"><b class="mono">'+s.unitId+
      '</b><span class="grow ell">'+esc(s.title)+'</span><small>'+s.duration.toFixed(1)+' s</small>'+icon('play')+'</span><span>'+
      esc(s.spoken)+'</span></button>').join('')+'</div>'+
     '<div class="spliceAction"><p>'+(attached?'补段已经随项目保存。撤回后，后续镜头与原声会一起前移。':
       '补回后共 '+(count()+d.rows.length)+' 镜。后续画面、字幕和录音同步顺延，不会覆盖工作稿。')+'</p>'+
     action('ask',attached?'history':'layers',attached?'撤回补段':'补入 '+rangeLabel()+' 镜',(attached?'secondary':'primary')+' full',busy())+'</div>';
 }
 function mount(){
   const d=r(),has=d.rows.length>0;
   $('#audioDesk').innerHTML='<div class="audioHead row wrap"><div class="flex wrap"><h1>旁白剪辑</h1>'+
     (has?'<span class="badge '+(d.inserted?'good':'gold')+'">'+(d.inserted?'已补回 ':'待补回 ')+rangeLabel()+'</span>':'')+
     '<small>原镜号保留</small></div><div class="flex"><span class="mono sub">'+count()+' 镜 · '+fmt(d.seconds)+'</span>'+
     btn('page:board','board','分镜稿','secondary')+'</div></div>'+
     '<div class="audioLayout"><section class="deckPane"><div class="row wrap"><div class="flex wrap"><h2 id="takeHeading"></h2>'+
     '<span class="badge" id="trackTitle"></span></div><div class="flex wrap">'+(has?action('seam','mic','试听接缝','secondary'):'')+
     (has&&state.full.ready?action('watch','video','看接缝','secondary'):'')+
     action('whole','list','全片原声','secondary')+'</div></div>'+
     '<div class="cueView"><div id="takeStill"></div><div class="cueDetails"><div class="row"><span id="takeNumber" class="gold mono"></span>'+
     '<small id="takeStamp"></small></div><h2 id="takeName"></h2><p id="takeWords"></p>'+action('edit','edit','编辑本镜','sub')+'</div></div>'+
     '<div class="row wrap"><div class="flex">'+action('play','play','播放','secondary')+action('restart','history','从头听','sub')+
     '<span class="mono" id="playStamp"></span></div><div class="flex"><small>跳到</small><select id="takeJump" aria-label="跳到镜头"></select></div></div>'+
     '<div id="sound"><canvas id="wave"></canvas><div id="markers"></div><div id="head"></div>'+
     '<input type="range" aria-label="定位原声" id="takeTime" step="0.01"></div>'+
     '<div class="row mono sub" id="ruler"></div><div id="cutStrip"></div><p id="takeHint" class="sub"></p></section>'+
     '<aside class="bankPane">'+panel()+'</aside></div>';
   $('#takeTime').oninput=e=>seek(Number(e.target.value));
   $('#takeJump').onchange=e=>select(e.target.value);
   observer=new ResizeObserver(waveform);
   observer.observe($('#wave'));
   if(has)seam(false);else whole();
 }
 function seam(autoplay){
   const d=r(),from=state.shots[idx(d.after)],to=state.shots[idx(d.next)]||state.shots.at(-1);
   setDeck(d.track,'接缝检查',from.start,to.start+to.duration,
     state.shots.slice(idx(d.after),idx(to.unitId)+1),autoplay?Math.max(from.start,d.cut-3.5):from.start,autoplay);
 }
 function whole(){
   setDeck(r().track,'全片原声',0,r().seconds,state.shots,0,false);
 }
 function extra(i){
   let pos=0;
   const rows=r().rows.map(s=>{const row={...s,start:pos};pos+=s.duration;return row;});
   const s=rows[i];
   setDeck('insert',s?'单镜试听':'独立片段',s?s.start:0,s?s.start+s.duration:r().length,
     s?[s]:rows,s?s.start:0,true);
 }
 function setDeck(key,label,start,end,rows,at,autoplay){
   if(player)player.pause();
   cancelAnimationFrame(raf);
   const tag=++epoch;
   const source=key==='insert';
   if(!source)end=Math.min(end,r().seconds);
   deck={key,source,start,end,rows,at,label,current:null};
   const audio=player=new Audio(url(key)+'.wav');
   $('#takeHeading').textContent=label;
   $('#trackTitle').textContent=source?'片段时间':'全片时间';
   $('#takeTime').min=start;$('#takeTime').max=end;
   $('#takeJump').innerHTML=rows.map(s=>'<option value="'+s.unitId+'">'+s.unitId+' · '+esc(s.title)+'</option>').join('');
   $('#ruler').innerHTML=[0,.25,.5,.75,1].map(f=>'<span>'+fmt(start+f*(end-start))+'</span>').join('');
   const pct=t=>(t-start)*100/(end-start);
   const dots=source||!r().rows.length?[]:r().inserted?[r().cut,r().cut+r().length]:[r().cut];
   $('#markers').innerHTML=dots.map(t=>'<b style="left:'+pct(t)+'%"><i>'+fmt(t)+'</i></b>').join('');
   $('#markers').className=label==='全片原声'?'long':'';
   $('#cutStrip').innerHTML=rows.length>12?'':rows.map(s=>
     '<button data-act="take:jump'+s.unitId+'" class="cutCell '+(r().rows.some(v=>v.unitId===s.unitId)?'inserted':'')+
     '" style="flex:'+s.duration+'"><b class="mono">'+s.unitId+'</b><span class="ell">'+esc(s.title)+'</span></button>').join('');
   $('#takeHint').textContent=source?'正在试听独立录音。点击「试听接缝」返回当前剪辑。':
     label==='全片原声'?'点击波形定位，也可在上方选择镜号。':
     '金线标记接缝。'+(r().inserted?'绿色区间为已补入的镜头。':'镜头 '+r().after+' 后直接接到 '+(r().next||'片尾')+'。');
   audio.onloadedmetadata=()=>{if(tag===epoch)seek(deck.at);};
   audio.onerror=()=>{if(tag===epoch)toast('无法读取本机原声，请检查音频文件。');};
   audio.onplay=()=>{if(tag===epoch){button(true);tick();}};
   audio.onpause=()=>{if(tag===epoch){cancelAnimationFrame(raf);button(false);}};
   button(false);update(at);waveform();
   fetch(url(key)+'.json').then(res=>res.json()).then(data=>{
     if(tag===epoch){deck.peaks=data.peaks;waveform();}
   }).catch(()=>{if(tag===epoch)toast('暂时无法显示波形');});
   if(autoplay)play(audio);
 }
 function button(running){
   const b=$('[data-act="take:play"]');
   b.innerHTML=running?'Ⅱ　暂停':icon('play')+'播放';
 }
 function waveform(){
   if(!deck||!$('#wave'))return;
   const el=$('#wave'),scale=window.devicePixelRatio||1;
   el.width=Math.round(el.clientWidth*scale);el.height=Math.round(el.clientHeight*scale);
   const ctx=el.getContext('2d'),w=el.width,h=el.height;
   if(!deck.peaks)return;
   const {start,end,source,peaks}=deck;
   const bars=Math.max(1,Math.floor(el.clientWidth/3));
   for(let i=0;i<bars;i++){
     const t=start+i*(end-start)/bars;
     let peak=0;
     for(let j=Math.floor(t*20);j<Math.ceil((t+(end-start)/bars)*20);j++)peak=Math.max(peak,peaks[j]||0);
     const size=Math.max(scale*2,Math.min(.9,Math.sqrt(peak/80))*h);
     ctx.fillStyle=source||(r().inserted&&t>=r().cut&&t<r().cut+r().length)?'#71d6b4':'#8cb4e0';
     ctx.fillRect(i*w/bars,(h-size)/2,2*scale,size);
   }
 }
 function update(t){
   deck.at=t;
   $('#playStamp').textContent=fmt(t);
   $('#takeTime').value=t;
   $('#head').style.left=100*(t-deck.start)/(deck.end-deck.start)+'%';
   const s=deck.rows.findLast(v=>v.start<=t)||deck.rows[0];
   if(s===deck.current)return;
   deck.current=s;
   $('#takeJump').value=s.unitId;
   $('#takeNumber').textContent='镜头 '+s.unitId;
   $('#takeStamp').textContent=fmt(s.start)+' – '+fmt(s.start+s.duration);
   $('#takeName').textContent=s.title;
   $('#takeWords').textContent=s.spoken;
   const i=idx(s.unitId),active=i>=0;
   $('#takeStill').innerHTML=active&&state.shots[i].image?photo(state.shots[i],i):
      '<div class="noShot">'+icon('mic')+'<span>'+s.unitId+'</span></div>';
   $('[data-act="take:edit"]').hidden=!active;
   for(const b of document.querySelectorAll('.cutCell'))b.classList.toggle('on',b.dataset.act==='take:jump'+s.unitId);
   for(const [j,b] of document.querySelectorAll('.insertCue').entries())b.classList.toggle('on',s.unitId===r().rows[j].unitId);
 }
 function seek(t){
   update(t);
   if(player.readyState)player.currentTime=t;
 }
 function select(id){
   const row=deck.rows.find(s=>s.unitId===id);
   if(row)seek(row.start);
 }
 function tick(){
   if(!player||player.paused)return;
   if(player.currentTime>=deck.end){player.pause();seek(deck.start);return;}
   if(player.readyState)update(Math.max(deck.start,player.currentTime));
   raf=requestAnimationFrame(tick);
 }
 function listen(){
   const s=shot(),start=s.start,end=start+s.duration;
   if($('#movie'))$('#movie').pause();
   modal('镜头 '+s.unitId+' · 原声',stamp(s)+'<p class="note">'+esc(s.spoken)+'</p>'+
     '<audio controls id="original" class="full" src="'+url(r().track)+'.wav#t='+start+','+end+'"></audio>');
   const el=$('#original');
   el.onplay=()=>{if(el.currentTime<start||el.currentTime>=end-.03)el.currentTime=start;};
   el.ontimeupdate=()=>{if(el.currentTime>=end){el.pause();el.currentTime=start;}};
   $('#modal').addEventListener('close',()=>el.pause(),{once:true});
   play(el);
 }
 async function handle(cmd){
   if(cmd==='listen')return listen();
   if(cmd==='whole')return whole();
   if(cmd==='seam')return seam(true);
   if(cmd==='watch'){
     const d=r();
     scope='full';query='';filter=false;searching=false;
     navigate('video',idx(d.after));
     const movie=$('#movie');
     movie.currentTime=Math.max(shot().start,d.cut-3.5);
     return play(movie);
   }
   if(cmd==='extra')return extra();
   if(cmd.startsWith('cue'))return extra(Number(cmd.slice(3)));
   if(cmd.startsWith('jump'))return select(cmd.slice(4));
   if(cmd==='restart'){seek(deck.start);return play(player);}
   if(cmd==='play'){
     if(!player.paused)return player.pause();
     if(deck.at>=deck.end-.04)seek(deck.start);
     return play(player);
   }
   if(cmd==='edit')return navigate('board',idx(deck.current.unitId));
   const d=r(),undo=d.inserted;
   if(cmd==='ask'){
     player.pause();
     modal(undo?'撤回补段':'核对插入位置','<p class="note">'+(undo?'移出':'在镜头 '+d.after+' 后插入')+' '+rangeLabel()+' 的分镜、字幕和 '+d.length.toFixed(1)+
       ' 秒原声。当前全片将切换到对应版本，已有放行失效。原始素材保持不变。</p><div class="row">'+
       btn('close','','取消','secondary')+action('apply','check',undo?'确认撤回':'确认插入','primary')+'</div><p class="bad" id="spliceError"></p>');return;
   }
   if(cmd==='apply'){
     const b=$('[data-act="take:apply"]');b.disabled=true;b.textContent='正在对齐原声…';
     try{
       state=await api('splice',{after:d.after,insert:!undo});
       $('#modal').close();index=idx(undo?d.after:d.rows[0].unitId);
       filter=false;query='';scope='full';
       if(state.missing)await job('frames');else render(true);
       toast(undo?'已回到缺段版':'分镜、字幕与录音已补回，请试听接缝');
     }catch(e){
       if($('#spliceError')){$('#spliceError').textContent=e.message;b.disabled=false;b.textContent='重试';}
       else{render(true);toast(e.message);}
     }
   }
 }
 return {mount,handle,close};
})();
