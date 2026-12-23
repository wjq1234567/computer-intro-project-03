'use strict';
const projectPath=location.pathname.replace(/\/$/,'');
const $ = q => document.querySelector(q);
const paths = {
 rework:'M10 3c1 6 2 7 8 8-6 1-7 2-8 9-1-7-2-8-8-9 6-1 7-2 8-8z M19 2v5m-2.5-2.5h5M19 16v6m-3-3h6',
 board:'M3 4h18v16H3z M3 13h18M9 4v9M15 13v7',
 image:'M3 4h18v16H3z M3 16l5-5 4 4 3-3 6 6 M15.5 8a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0',
 video:'M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2M10 8l6 4-6 4z',
 done:'M21 12a9 9 0 1 1-6-8.5 M8 11l4 4 9-10',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
 play:'M7 4l13 8-13 8z',mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v4',
 prev:'M6 5v14M19 5 9 12l10 7z',next:'M18 5v14M5 5l10 7-10 7z',
 left:'M15 6l-6 6 6 6',right:'M9 6l6 6-6 6',close:'M5 5l14 14M5 19 19 5',
 comment:'M5 4h14q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 2-2M8 9h8m-8 4h5',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
 expand:'M3 9V3h6m6 0h6v6M3 15v6h6m12-6v6h-6',
 history:'M3 10a9 9 0 1 1 2 8M3 4v6h6m3-3v5l4 2',
 edit:'M13 5H5q-2 0-2 2v12q0 2 2 2h12q2 0 2-2v-8M18 3a2 2 0 0 1 3 3L11 16l-4 1 1-4z',
 refresh:'M21 10A9 9 0 0 0 5 6L3 9m0-6v6h6m-6 5a9 9 0 0 0 16 4l2-3m0 6v-6h-6',
 list:'M4 6h1M4 12h1M4 18h1M9 6h11M9 12h11M9 18h11',
 save:'M4 3h12l5 5v13H3V3zM8 3v7h8V3M8 21v-7h8v7',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2',
 sheet:'M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h6',
 layers:'M12 3l10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',
 settings:'M3 7h5m4 0h9M3 17h9m4 0h5M8 4h4v6H8zM12 14h4v6h-4z',
 check:'M4 12l5 5L20 6',
};
const icon=n=>'<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="'+paths[n]+'"/></svg>';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const btn=(a,n,label,cls='',dis=false)=>'<button type="button" data-act="'+a+'" class="'+cls+'" '+(dis?'disabled':'')+'>'+(n?icon(n):'')+label+'</button>';
const ib=(a,n,title,on=false,dis=false)=>'<button type="button" class="icon '+(on?'on':'')+'" data-act="'+a+'" title="'+title+'" aria-label="'+title+'" '+(dis?'disabled':'')+'>'+icon(n)+'</button>';
const pad=n=>String(n).padStart(2,'0');
function time(t,tenth=true){
 const d=Math.round(t*10);
 return pad(Math.floor(d/600))+':'+pad(Math.floor(d/10)%60)+(tenth?'.'+d%10:'');
}
const on=b=>b?'on':'';
const options=(items,v)=>Object.entries(items).map(([key,label])=>'<option value="'+esc(key)+'" '+(key===v?'selected':'')+'>'+esc(label)+'</option>').join('');
const link=(url,n,label,cls='')=>'<a href="'+projectPath+url+'" class="'+cls+'" download>'+icon(n)+label+'</a>';
let state,page='board',index=0,tab='params',scope='full',query='',filter=false,searching=false,onlyMissing=false;
let dirty=false,monitoring=false,autoPlay=false,toastTimer,lightIndex=0,scrollList=0,playingJob=null;
const shot=()=>state.shots[index];
const busy=()=>state.job.phase==='running';
const open=c=>c.state!=='verified';
const notes=s=>state.comments.filter(c=>c.unitId===s.unitId);
const pending=s=>notes(s).filter(open).length;
const idx=uid=>state.shots.findIndex(s=>s.unitId===uid);
const displayScope=()=>page==='release'?'full':scope;
const video=()=>displayScope()==='clip'?shot().clip:state[displayScope()];
const count=()=>state.shots.length;
const shotNo=i=>state.recording?state.shots[i].unitId:pad(i+1);
const positionText=i=>state.recording?'原镜号 '+shotNo(i):shotNo(i)+' / '+count();
const trigger=(a)=>handle(a).catch(err=>toast(err.message));
function toast(msg){
 clearTimeout(toastTimer);
 $('#toast').textContent=msg;$('#toast').hidden=false;
 toastTimer=setTimeout(()=>$('#toast').hidden=true,4500);
}
async function api(path,data){
 const response=await fetch(projectPath+'/api/'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rev:state.rev,...data})}:{});
 const v=await response.json();
 if(!response.ok)throw Error(v.error||'连接异常，请刷新页面。');
 return v;
}
function header(){
 document.title='片场 · '+state.title;
 const pages=[state.recording?['audio','旁白']:['story','剧本'],['board','分镜稿'],['image','关键帧'],['rework','AI 返工'],['video','动画预览'],['release','成片放行']];
 $('#top').innerHTML='<div class="brand flex"><img src="/logo.svg" alt=""><b>片场</b><button type="button" data-update title="检查更新" aria-label="检查更新">检查更新</button><i class="divider"></i><span class="projectName ell">'+esc(state.title)+'</span></div>'+
 '<nav>'+pages.map(([k,title])=>btn('page:'+k,k==='release'?'done':k==='story'?'sheet':k==='audio'?'mic':k,title,on(k===page))).join('')+'</nav>'+
 '<div class="actions flex">'+(state.pending?btn('pending','comment','<span class="pendingTxt">'+(state.comments.some(c=>c.state==='open')?'未完成':'待复核')+' </span>'+state.pending,'gold'):ib('reload','refresh','重新加载'))+
 (page==='audio'?btn('full','video',state.full.ready?'查看全片':'前往生成全片','primary'):page==='story'?btn('page:board','board','当前分镜','secondary'):page==='video'?btn('page:release','done','检查放行','primary'):page==='release'?btn('page:board','board','返回分镜','secondary'):btn('page:video','video','生成视频','primary'))+'</div>';
 $('#foot').innerHTML=page==='audio'?'<div class="line"><span class="flex"><i class="dot good"></i>本机原声</span><span class="extra">48 kHz · 单声道</span></div>'+
  '<div class="line">'+link('/track.m4a','mic','当前旁白')+link('/script.srt','sheet','字幕')+link('/materials.zip','download','素材包')+'</div>':page==='story'?'<div class="line"><span class="flex"><i class="dot good"></i>拆镜草稿</span><span class="extra">1280 × 720 · 30 fps</span></div>'+
  '<div class="line">'+btn('story:txt','sheet','保存原文','',true)+btn('story:jsonl','download','导出草稿','',true)+'</div>':
  '<div class="line"><span class="flex"><i class="dot good"></i>本地工作台</span><span class="extra">共 '+count()+' 镜</span><span class="mono">'+time(state.full.seconds)+'</span><span class="hideSmall">1280 × 720 · 30 fps</span></div>'+
 '<div class="line"><span class="extra" id="saved">'+(dirty?'有未保存的修改':'分镜已保存')+'</span>'+link('/storyboard.jsonl','sheet','导出分镜')+link('/script.srt','download','导出字幕')+'</div>';
 progress(state.job);
}
function progress(job){
 const count=job.percent||0;
 const inner=job.phase==='running'?'<span class="gold">生成中</span><span>'+esc(job.message)+'</span>'+(job.target==='codex'?'<progress></progress>':'<progress max="100" value="'+count+'"></progress><span class="mono">'+count+'%</span>')+btn('cancel','','取消'):
 job.phase==='error'?'<span class="message bad">'+esc(job.message)+'</span>'+ib('dismiss','close','关闭提示'):'';
 $('#job').innerHTML=inner?'<div class="flex wrap">'+inner+'</div>':'';
}
function photo(s,i){
 return s.image?'<img loading="lazy" src="'+projectPath+'/frames/'+s.image+'" alt="镜头 '+shotNo(i)+' · '+esc(s.title)+'">':'<div class="emptyPhoto">'+icon('image')+'</div>';
}
function sidebar(){
 return '<aside class="left"><div class="bar row"><div class="flex"><h2>镜头列表</h2><span class="badge">'+count()+'</span></div><div class="flex">'+ib('table','sheet','分镜总表')+ib('search','search','搜索镜头',searching)+ib('filter','comment','只看未完成批注',filter)+'<span class="mobileOnly">'+ib('toggle','close','收起列表')+'</span></div></div>'+
 '<div class="search" '+(searching?'':'hidden')+'><input type="search" id="query" placeholder="搜索编号、标题、旁白" value="'+esc(query)+'"></div><div class="list scroll"></div></aside>';
}
function showList(reveal=false){
 const list=$('.list');if(!list)return;
 let html='',group='',section=0,last='';
 state.shots.forEach((s,i)=>{
   if(s.chapter!==last){section++;last=s.chapter;}
   if((filter&&!pending(s))||![s.title,s.spoken,s.unitId,shotNo(i),s.chapter,s.composition].join(' ').toLowerCase().includes(query.toLowerCase()))return;
   if(s.chapter!==group){
     html+='<div class="group row"><span><span class="mono">'+pad(section)+'</span>　'+esc(s.chapter)+'</span></div>';
     group=s.chapter;
   }
   if(state.recording?.next===s.unitId&&!state.recording.inserted&&!filter&&!query)
     html+=btn('page:audio','mic','有待补片段','gold full');
   html+=btn('select:'+i,'','<span class="no mono">'+shotNo(i)+'</span>'+photo(s,i)+
       '<span class="grow"><span class="ell">'+esc(s.title)+'</span><span class="flex meta"><time>'+time(s.start)+'</time>'+(pending(s)?icon('comment'):!s.image?'<i class="dot gold"></i>':'')+'</span></span>',
       'item '+on(index===i));
 });
 list.innerHTML=html||'<div class="empty">没有匹配的镜头'+btn('clear','','清除筛选','secondary')+'</div>';
 list.scrollTop=scrollList;
 if(reveal) revealRow();
}
function revealRow(){
 const list=$('.list'),row=$('.item.on');
 if(!row)return;
 const x=list.getBoundingClientRect(),y=row.getBoundingClientRect();
 if(y.bottom>x.bottom||y.top<x.top)list.scrollTop+=y.top-x.top-list.clientHeight*.36;
}
function stepButtons(){
 return ib('prev','prev','上一镜',false,index===0)+ib('play','play','播放本镜','',busy())+ib('next','next','下一镜',false,index===count()-1);
}
function stamp(s){
 return '<span class="mono sub">'+time(s.start)+' – '+time(s.start+s.duration)+'</span>';
}
function caption(s){
 return '<div class="caption"><div class="row"><span class="sub flex">'+icon('mic')+'旁白</span><span class="flex">'+(state.recording?btn('take:listen','play','听本镜'):'')+btn('editText','edit','编辑')+'</span>'+'</div>'+
 '<h3>'+esc(s.spoken)+'</h3><div class="text">'+[['构图',s.composition],[state.recording?'屏显':'动效',s.motion],['验收',s.notes]].map(([n,v])=>'<span>'+n+'</span><div>'+esc(v||'—')+'</div>').join('')+'</div></div>';
}
function board(){
 const s=shot();
 return '<section class="stage"><div class="bar row"><div class="flex"><span class="mobileOnly">'+ib('toggle','list','镜头列表')+'</span><h2>镜头 '+shotNo(index)+'</h2><span class="sub hideSmall">'+(state.recording?'原镜号':'/ '+count())+'</span><i class="divider"></i>'+stamp(s)+'</div>'+
 '<div class="flex">'+(s.image?'<span class="badge hideSmall">V'+s.revision+'</span>'+ib('light:'+index,'expand','放大关键帧'):'<span class="flag">待绘制</span>')+'</div></div>'+
 '<div class="media"><div class="screen" id="canvas">'+(s.image?'<img src="'+projectPath+'/frames/'+s.image+'" alt="'+esc(s.title)+'" data-act="light:'+index+'">':'<div class="empty">'+icon('image')+'当前版本尚未绘制'+btn('job:frame','refresh','生成本镜','primary',busy())+'</div>')+'</div>'+
 '<div class="controls flex"><div class="player flex">'+stepButtons()+'</div><div class="position" title="本镜在全片中的位置"><span style="width:'+((s.start+s.duration)*100/state.full.seconds)+'%"></span></div><span class="mono">'+s.duration.toFixed(1)+' s</span><i class="divider"></i>'+
 ib('job:frame','refresh','重绘本镜',false,busy())+(s.image?'<a class="icon" href="'+projectPath+'/frames/'+s.image+'" title="保存 PNG" aria-label="保存 PNG" download="'+s.unitId+'.png">'+icon('download')+'</a>':'')+'</div></div>'+
 caption(s)+'</section>';
}
function field(key,label,len,rows=0){
 const v=esc(shot()[key]);
 return '<label>'+label+(rows?'<textarea rows="'+rows+'" name="'+key+'" maxlength="'+len+'">'+v+'</textarea>':'<input name="'+key+'" maxlength="'+len+'" value="'+v+'">')+'</label>';
}
function params(){
 const s=shot();
 const scenes={...state.scenes};
 if(!s.design)delete scenes.custom;
 return '<form id="form" class="column grow"><div class="fields scroll"><fieldset '+(busy()?'disabled':'')+'>'+
 '<div class="row formTitle"><h3>镜头内容</h3>'+btn('history','history','历史版本 · '+s.revision)+'</div>'+
 field('spoken',state.recording?'字幕文稿 · 修改不会改变原声':'旁白与字幕',state.recording?120:60,2)+field('title','画面标题',24)+
 '<div class="line"><label>画面来源<select name="scene">'+options(scenes,s.scene)+'</select></label>'+
 '<label>时长（秒）<input name="duration" '+(state.recording?'readonly title="时长跟随原声"':'')+' value="'+s.duration.toFixed(1)+'" type="number" min="1" max="60" step="0.1" required></label></div>'+
 '<div class="drawActions">'+btn('draw','layers',s.design?'编辑图层 · '+s.design.layers.length:'绘制画面','secondary')+btn('ai:draw','rework','AI 绘制','secondary gold')+'</div>'+
 '<div class="line">'+field('labelA','标注 A',16)+field('labelB','标注 B',16)+'</div>'+
 '<label>镜头动效<select name="effect">'+options(state.effects,s.effect)+'</select></label>'+
 '<div class="rule"></div><div class="row formTitle"><h3>导演备注</h3><small>供审阅，不直接绘制</small></div>'+
 field('composition','画面构图',500,3)+field('motion',state.recording?'屏显、声音与剪辑':'运动说明',300,2)+field('notes','验收要点',300,2)+
 '</fieldset></div><div class="bottom flex">'+btn('discard','','还原','secondary',!dirty)+btn('save','save','保存并更新','primary',busy()||!dirty)+'</div></form>';
}
function reviewPane(){
 const s=shot(),entries=notes(s);
 return '<div class="fields scroll"><div class="row"><h3>镜头 '+shotNo(index)+'</h3><small>'+entries.length+' 条批注</small></div>'+
 (entries.some(c=>c.state==='open')?btn('ai:shot','rework','交给 Codex 返工','secondary full ask',busy()):'')+
 entries.map(c=>{
  const status=c.state==='open'&&c.decision==='clarify'?'待澄清':{open:'待处理',replied:'待复核',verified:'已复核'}[c.state];
  return '<div class="review"><div class="row"><b class="'+(open(c)?'gold':'good')+'">'+status+'</b><small>'+esc(c.id.slice(0,8))+'</small></div><p>'+esc(c.text)+'</p>'+
   (c.supplement?'<p>补充 · '+esc(c.supplement)+'</p>':'')+
   (c.reply?'<div class="reply"><small>'+(c.changed?'旧版回执 · 当前镜头已修改':'处理回执')+'</small><p>'+esc(c.reply)+'</p></div>':'')+
   (c.roundId?btn('ai:round:'+c.roundId,'rework',decisionName[c.decision]+' · 查看方案','ask'):'')+
   (c.state==='open'?btn('ai:explain:'+c.id,'edit','补充说明','sub',busy()):'')+
   (c.state==='open'?'<textarea id="r'+c.id+'" rows="2" placeholder="这次改了什么？" maxlength="800"></textarea><br>'+btn('reply:'+c.id,'comment','提交回执','secondary',busy()):
   '<div class="flex wrap">'+(c.state==='replied'?btn('verify:'+c.id,'check','复核通过','primary',busy()||!s.image):'')+btn('reopen:'+c.id,'refresh','重新打开','secondary',busy())+'</div>')+'</div>';
 }).join('')+
 '<div class="rule"></div><label>新增批注<textarea id="newNote" placeholder="写下这一镜需要修改的地方…" rows="3" maxlength="800"></textarea></label>'+
 btn('add','comment','添加批注','secondary full',busy())+
 (state.pending?'<div class="rule"></div>'+btn('pending','list','全部未完成批注 · '+state.pending,'secondary full'):'')+'</div>';
}
function inspector(){
 const n=notes(shot()).length;
 return '<aside class="right"><div class="tabs">'+btn('tab:params','settings','分镜设置',on(tab==='params'))+
 btn('tab:notes','comment','批注'+(n?' <span class="badge gold">'+n+'</span>':''),on(tab==='notes'))+'</div>'+(tab==='params'?params():reviewPane())+'</aside>';
}
function lookControls(){
 const {presets,groups,affected}=state.palette;
 const active=Object.entries(groups).filter(([,g])=>g.count);
 const mixed=Object.keys(state.tones).length>0;
 const legacy=Object.entries(state.styles).map(([k,[n,bg,ink,c,g]])=>btn('style:'+k,'',[bg,c,g].map(col=>'<i style="background:'+col+'"></i>').join('')+n,on(k===state.style),busy()||!affected)).join('');
 if(!active.length)return '<div class="flex wrap"><span class="sub">全片风格</span><div class="swatches">'+legacy+'</div>'+
   (!affected?'<small>本片使用固定色。请在图层颜色中选择跟随风格的元素。</small>':'')+'</div>';
 const cards=Object.entries(presets).map(([key,title])=>btn('style:'+key,'',
   '<canvas width="192" height="108" data-preset="'+key+'"></canvas><span>'+title+'<small>'+
   active.slice(0,2).map(([,g])=>g.options[key]).join(' · ')+'</small></span>'+(state.style===key?icon('check'):''),
   'preset '+on(key===state.style),busy())).join('');
 const tones=active.map(([group,g])=>'<label><span>'+g.name+'<small>'+g.count+' 镜</small></span><select data-tone="'+group+'" '+(busy()?'disabled':'')+'>'+
   options(g.options,state.tones[group]||state.style)+'</select></label>').join('');
 return '<div class="looks"><div class="row wrap"><div class="flex"><h2>全片风格</h2><small>影响 '+affected+' / '+count()+' 镜 · 固定色保持不变</small></div>'+
  (mixed?btn('style:'+state.style,'refresh','还原整套风格','gold',busy()):'')+'</div><div class="presets">'+cards+'</div>'+
  '<div class="toneFields"><h3>按元素调整</h3>'+tones+'</div></div>';
}
async function previewLooks(){
 const sample=state.shots.find(s=>s.design&&[s.design.background,s.design.bottom,
    ...s.design.layers.flatMap(l=>(l.parts||[l]).map(part=>part.color))].some(c=>Object.hasOwn(state.palette.roles,c)));
 if(!sample)return;
 for(const canvas of document.querySelectorAll('[data-preset]')){
   if(!canvas.isConnected)return;
   await stillPreview(canvas,sample,canvas.dataset.preset,{});
 }
}
async function stillPreview(canvas,shot,style,tones){
 try{
   const res=await fetch(projectPath+'/api/pose',{method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({shot,t:1,style,tones})});
   if(!res.ok)throw Error();
   const image=await createImageBitmap(await res.blob());
   canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
   image.close();
 }catch{canvas.hidden=true;}
}
async function setLook(style,tones={}){
 if(busy()||(style===state.style&&JSON.stringify(tones)===JSON.stringify(state.tones)))return;
 if((state.released||state.comments.some(c=>c.state==='verified'))&&!confirm('切换配色将重新绘制受影响的镜头，更新后的画面需要重新复核和放行。继续吗？')){render();return;}
 state=await api('style',{style,tones});onlyMissing=false;render();
 if(state.missing)await job('frames');
}
function gallery(){
 let group='',html='',section=0;
 state.shots.forEach((s,i)=>{
  if(onlyMissing&&s.image)return;
  if(s.chapter!==group){
   if(html)html+='</div>';
   group=s.chapter;section++;
   html+='<h2><span class="mono sub">'+pad(section)+'</span>　'+esc(group)+'</h2><div class="gallery">';
  }
  html+='<article class="tile"><div data-act="'+(s.image?'light:':'board:')+i+'">'+photo(s,i)+'</div><div class="row" data-act="board:'+i+'"><span class="ell"><span class="mono sub">'+shotNo(i)+'</span>　'+esc(s.title)+'</span>'+
   (pending(s)?ib('review:'+i,'comment','查看批注',true):ib('board:'+i,'edit','编辑分镜'))+'</div></article>';
 });
 return '<section class="sheet"><div class="row wrap"><div class="flex"><h1>关键帧</h1><span class="badge">'+(count()-state.missing)+' / '+count()+'</span></div><div class="flex wrap">'+btn('missing','','仅看待绘制 · '+state.missing,onlyMissing?'flag':'secondary')+
 btn('job:frames','layers',state.missing?'补齐关键帧':'全部已生成','primary',busy()||!state.missing)+'</div></div><div class="rule"></div>'+lookControls()+'<div class="rule"></div>'+
 (html?html+'</div>':'<div class="empty">已补齐全部关键帧'+btn('missing','','显示全部','secondary')+'</div>')+'</section>';
}
function player(){
 const media=video(),s=shot(),poster=displayScope()==='clip'?s:state.shots[0];
 const title={full:'全片',preview:'前 30 秒',clip:'本镜'}[displayScope()];
 return '<div class="screen">'+(media.ready?'<video id="movie" controls playsinline preload="metadata" '+(poster.image?'poster="'+projectPath+'/frames/'+poster.image+'"':'')+' src="'+projectPath+'/render/'+media.name+'"></video>':
 (poster.image?photo(poster,index):'')+'<div class="overlay">'+(busy()?'生成中…':title+'尚未生成')+'</div>')+'</div>';
}
function videoStage(){
 const media=video();
 return '<section class="stage videoStage"><div class="row bar"><div class="flex"><span class="mobileOnly">'+ib('toggle','list','镜头列表')+'</span><h2>动画预览</h2><span class="badge">'+time(media.seconds)+'</span></div><span class="sub">'+(media.ready?'MP4　'+(media.size/1048576).toFixed(1)+' MB':'等待生成')+'</span></div><div class="media">'+player()+
 '<div class="row controls"><div class="flex">'+ib('prev','prev','上一镜',false,index===0)+'<span class="mono" id="current">'+positionText(index)+'</span>'+ib('next','next','下一镜',false,index===count()-1)+'</div>'+btn('editCurrent','edit','编辑当前镜头','secondary')+'</div></div><div id="now">'+caption(shot())+'</div></section>';
}
function settings(){
 const media=video();
 const voice=state.narration;
 const voiceNote=state.recording?'使用随项目导入的旁白录音。片段时长随录音锁定。':
  voice.ready?(voice.examples===voice.total?'示例已配好中文 AI 旁白。':voice.examples?'使用已导入的录音和示例旁白。':'逐镜配音已就绪，按原速播放。'):
  '待配音 '+voice.missing.length+' / '+voice.total+' 镜。当前导出无旁白。请按镜号补齐录音或生成的配音。';
 const toggle=(key,label,dis=false)=>'<label class="switch">'+label+'<input type="checkbox" id="'+key+'" '+(state.settings[key]?'checked':'')+' '+(dis||busy()?'disabled':'')+'></label>';
 return '<aside class="right"><div class="bar flex"><h2>视频设置</h2></div><div class="fields scroll"><h3>生成范围</h3><div class="segment">'+[['clip','本镜'],['preview','前 30 秒'],['full','全片']].map(([k,v])=>btn('scope:'+k,'',v,on(scope===k),busy())).join('')+'</div>'+
 '<div class="row"><span class="sub">总时长</span><time>'+time(media.seconds)+'</time></div><div class="rule"></div>'+
 toggle('captions','画面字幕')+toggle('voice',state.recording?'使用原声':'逐镜旁白',!state.recording&&!voice.ready)+'<p class="note">'+voiceNote+'</p>'+
 (voice?.missing.length?'<details class="note"><summary>查看缺少配音的镜号</summary><p style="overflow-wrap:anywhere">'+esc(voice.missing.join('、'))+'</p></details>':'')+
 '<div class="rule"></div><h3>输出格式</h3><p class="note">MP4 · H.264'+(state.settings.voice?' + AAC':'')+'<br>1280 × 720　/　30 fps</p>'+
 (state.ffmpeg?'':'<p class="bad">未找到 FFmpeg，请检查安装路径。</p>')+
 '<p class="note">生成时会自动补齐缺少的关键帧。修改旁白、模板或时间后，需要重新生成对应视频。</p>'+
 (media.ready?'<div class="good flex">'+icon('check')+'当前版本已生成</div>':'')+'</div>'+
 '<div class="bottom">'+(media.ready?btn('playVideo','play','播放视频','primary full'):btn('job:'+scope,'video','生成'+({full:'全片',clip:'本镜视频',preview:'30 秒预览'}[scope]),'primary full',busy()||!state.ffmpeg))+'</div></aside>';
}
function release(){
 const check=(name,ok,label,a)=>'<div class="row"><span class="flex '+(ok?'good':'gold')+'">'+icon(ok?'done':'clock')+name+'</span>'+(ok?'<span class="sub">'+label+'</span>':btn(a,'',label+' ›','gold'))+'</div>';
 return '<section class="sheet"><div class="fit"><div><div class="row"><h1>成片放行</h1><span class="sub">全片 · '+time(state.full.seconds)+'</span></div><div class="rule"></div>'+player()+
 '<p class="note">'+esc(state.title)+'　·　720p　·　'+(state.settings.voice?'中文旁白':'无旁白')+'　·　'+(state.settings.captions?'内嵌字幕':'无字幕')+'</p></div>'+
 '<div class="checks"><h2>放行检查</h2>'+(state.recording?.rows.length?check('原声补段',state.recording.inserted,state.recording.inserted?'已插入':'待手动补回','page:audio'):'')+check('关键帧',!state.missing,state.missing?'还缺 '+state.missing+' 镜':count()+' / '+count(),'page:image')+
 check('批注复核',!state.pending,state.pending?state.pending+' 条未完成':'全部通过','pending')+
 check('当前全片',state.full.ready,state.full.ready?'已生成':'前往生成','full')+
 '<p class="note">'+(state.released?'已放行当前版本，可以下载成片。':'请先观看全片并核对字幕、画面、旁白。后续修改会撤销本次放行。')+'</p>'+
 (state.released?link('/release.mp4','download','下载成片 MP4','primary full'):btn('release','done','确认放行','primary full',!state.allowed||busy()))+
 '<div class="rule"></div>'+link('/script.srt','sheet','保存 SRT 字幕','secondary full')+'</div></div></section>';
}
// Keep a single selected shot across board, gallery, timeline and sign-off.
function render(reveal=false){
 if($('.list'))scrollList=$('.list').scrollTop;
 if(state.recording&&page==='story')page='audio';
 if(state.recording&&location.hash!=='#'+page)history.replaceState(null,'','#'+page);
 if(!state.recording&&page==='story'&&location.hash!=='#story')history.replaceState(null,'','#story');
 else if(!state.recording&&page!=='story'&&location.hash==='#story')history.replaceState(null,'',location.pathname+location.search);
 if($('#audioDesk'))takes.close();
 header();
 const desk=$('#desk');
 desk.className=['release','image','rework','story','audio'].includes(page)?'wide':'';
 desk.innerHTML=page==='audio'?'<section id="audioDesk"></section>':page==='story'?'<section id="scriptDesk"></section>':page==='rework'?workbench():page==='release'?release():page==='image'?gallery():sidebar()+(page==='board'?board()+inspector():videoStage()+settings());
 if(page==='story')storyboard.mount();
 if(page==='audio')takes.mount();
 if(page==='rework')syncWork();
 if(page==='image'&&!busy())previewLooks();
 showList(reveal);
 const movie=$('#movie');
 if(movie&&page==='video'){
   if(scope!=='clip'&&index>0)movie.currentTime=shot().start;
   movie.ontimeupdate=()=>{
     if(scope==='clip')return;
     const i=state.shots.findLastIndex(s=>s.start<=movie.currentTime+.0001);
     if(i>=0&&i!==index){
       index=i;
       $('.item.on')?.classList.remove('on');
       $('[data-act="select:'+i+'"]')?.classList.add('on');
       revealRow();
       $('#current').textContent=positionText(i);
       $('[data-act="prev"]').disabled=i===0;
       $('[data-act="next"]').disabled=i===count()-1;
       $('#now').innerHTML=caption(shot());
     }
   };
   if(autoPlay)play(movie);
 }
 autoPlay=false;
 if(busy()&&!monitoring)watch();
}
function play(el){
 el.play().catch(err=>{if(err.name!=='AbortError')toast('请点播放器中的播放按钮，或用支持 H.264 的浏览器打开。');});
}
function modal(title,content,cls=''){
 const d=$('#modal');
 d.className=cls;
 d.innerHTML='<header class="row"><h2>'+esc(title)+'</h2>'+ib('close','close','关闭')+'</header>'+content;
 if(!d.open)d.showModal();
}
function light(i){
 lightIndex=i;
 const s=state.shots[i];
 if(!s.image)return;
 modal('镜头 '+shotNo(i)+' · '+s.title,photo(s,i)+'<div class="row responsive"><div class="flex">'+ib('light:'+(i-1),'prev','上一帧',false,!state.shots[i-1]?.image)+ib('light:'+(i+1),'next','下一帧',false,!state.shots[i+1]?.image)+'</div><p>'+esc(s.spoken)+'</p><div class="flex">'+btn('review:'+i,'comment','批注 '+notes(s).length,'secondary')+btn('board:'+i,'edit','编辑分镜','primary')+'</div></div>','light');
}
function canLeave(){
 if(dirty&&!confirm('当前编辑尚未保存，放弃这些修改吗？'))return false;
 dirty=false;return true;
}
function navigate(dest,i=index,nextTab='params'){
 if(!canLeave())return;
 $('#modal').close();
 page=dest;index=i;tab=nextTab;
 if(scope==='preview'&&shot().start>=30)scope='full';
 render(true);
 window.scrollTo(0,0);
}
async function watch(){
 monitoring=true;
 try{
  while(busy()){
   await new Promise(r=>setTimeout(r,550));
   state.job=await api('progress');
   progress(state.job);
  }
  state=await api('state');
  if(state.job.phase==='done'){
    if(playingJob===state.job.id&&page==='video')autoPlay=true;
    if(state.job.target==='codex'){
      selectedRound=state.job.id;
      selectedNotes.clear();
      toast('返工方案已生成，可在「AI 返工」中对比');
    }else toast('生成完成');
  }
  if(state.job.phase==='cancelled')toast('任务已取消，原稿未改动');
  playingJob=null;
  if(page==='story'){header();storyboard.signal();}
  else render(true);
 }catch(err){toast('任务状态连接中断，请刷新页面查看结果。');}
 finally{monitoring=false;}
}
async function job(target,watchVideo=false){
 if(!canLeave())return;
 state=await api('job',{target,unitId:shot().unitId});
 if(watchVideo)playingJob=state.job.id;
 render(true);
}
function choose(i){
 if(i<0||i>=count()||!canLeave())return;
 index=i;
 if(page==='video'){
   if(scope==='preview'&&shot().start>=30)scope='full';
   else if(scope!=='clip'&&$('#movie')){
     $('#movie').currentTime=shot().start;
     $('#now').innerHTML=caption(shot());
     $('#current').textContent=positionText(index);
     $('[data-act="prev"]').disabled=!index;
     $('[data-act="next"]').disabled=index===count()-1;
     showList(true);
     $('.left')?.classList.remove('open');
     return;
   }
 }
 render(true);
}
async function updated(data,multiple=false){
 state=data;dirty=false;
 if((multiple&&state.missing)||!shot().image){
   try{await job(multiple?'frames':'frame');}
   catch(err){render(true);throw err;}
   finally{$('#modal').close();}
 }else{$('#modal').close();render(true);}
 toast('已保存镜头 '+shotNo(index));
}
function formShot(){
 const data=Object.fromEntries(new FormData($('#form')));
 return {...shot(),...data,duration:Number(data.duration)};
}
async function handle(action){
 const [a,b]=action.split(':'),i=Number(b),s=shot(),uid=s.unitId;
 if(a==='ai')return reworkAction(action);
 if(a==='story')return storyboard.handle(action);
 if(a==='take')return takes.handle(b);
 if(a==='close'){if(drawing.canClose())$('#modal').close();return;}
 if(a==='draw'&&$('#form').reportValidity())return drawing.open(formShot());
 if(a==='toggle')return $('.left').classList.toggle('open');
 if(a==='page')return navigate(b);
 if(a==='reload'){if(canLeave()){const was=uid;state=await api('state');index=Math.max(0,idx(was));render(true);}return;}
 if(a==='dismiss'){$('#job').innerHTML=''; state.job.phase='idle';return;}
 if(a==='select')return choose(i);
 if(a==='prev'||a==='next')return choose(index+(a==='next'?1:-1));
 if(a==='light')return light(i);
 if(a==='table'){
   const rows=state.shots.map((item,j)=>'<tr><td>'+btn('board:'+j,'edit',shotNo(j),'secondary')+'<br><time>'+time(item.start)+'</time></td><td>'+photo(item,j)+'</td><td><strong>'+esc(item.title)+'</strong><p>'+esc(item.spoken)+'</p></td><td>'+esc(item.composition)+'</td><td>'+esc(item.motion)+'</td><td>'+esc(item.notes)+'</td></tr>').join('');
   return modal('分镜总表 · '+count()+' 镜','<div class="scroll"><table><thead><tr><th>镜号 / 起点</th><th>关键帧</th><th>标题与旁白</th><th>构图</th><th>运动说明</th><th>验收要点</th></tr></thead><tbody>'+rows+'</tbody></table></div>','tableView');
 }
 if(a==='full'){
   if(!canLeave())return;
   page='video';scope='full';index=0;render(true);return;
 }
 if(a==='board'||a==='review'){
   if(filter||query){filter=false;query='';searching=false;}
   navigate('board',i,a==='review'?'notes':'params');
   if(a==='review'&&innerWidth<=710)$('.tabs')?.scrollIntoView({block:'center'});
   return;
 }
 if(a==='tab'){
   if(b===tab||!canLeave())return;
   tab=b;$('.right').outerHTML=inspector();return;
 }
 if(a==='editText'||a==='editCurrent'){
   if(page!=='board'||tab!=='params')navigate('board');
   if(a==='editText')$('[name="spoken"]')?.focus();
   return;
 }
 if(a==='filter'||a==='clear'||a==='search'){
   if(a==='filter')filter=!filter;
   if(a==='search')searching=!searching;
   if(a==='clear'){filter=false;searching=false;}
   if(!searching)query='';
   $('.left').outerHTML=sidebar();if(innerWidth<=990)$('.left').classList.add('open');
   showList();if(searching)$('#query').focus();
   return;
 }
 if(a==='pending'){
   const content=state.comments.filter(open).map(c=>'<div class="review"><div class="row"><h3>镜头 '+shotNo(idx(c.unitId))+'</h3><span class="gold">'+(c.state==='open'?'待处理':'待复核')+'</span></div><p>'+esc(c.text)+'</p>'+btn('review:'+idx(c.unitId),'right','查看镜头','secondary')+'</div>').join('');
   return modal('待处理与待复核 · '+state.pending,(state.comments.some(c=>c.state==='open')?btn('ai:choose','rework','选择批注交给 Codex','secondary full ask',busy()):'')+content);
 }
 if(a==='history'){
   const history=await api('history/'+uid);
   return modal('镜头 '+shotNo(index)+' · 历史版本',history.map((h,n)=>'<div class="review"><div class="row"><b>V'+(n+1)+'　'+esc(h.title)+'</b>'+(n===history.length-1?'<small>当前版本</small>':btn('restore:'+n,'history','恢复此版','secondary'))+'</div><p>'+esc(h.spoken)+'</p><small>'+[state.scenes[h.scene],h.labelA,h.labelB,state.effects[h.effect],h.duration+'s'].map(esc).join(' · ')+'</small><p>'+esc(h.composition)+'</p></div>').reverse().join(''));
 }
 if(a==='restore'&&canLeave())return updated(await api('restore',{unitId:uid,index:i}));
 if(a==='discard'){dirty=false;render();return;}
 if(a==='save'){
   if(!$('#form').reportValidity())return;
   return updated(await api('edit',{unitId:uid,shot:formShot()}));
 }
 if(['add','reply','verify','reopen'].includes(a)){
   const text=a==='add'?$('#newNote').value:a==='reply'?$('#r'+b).value:'';
   state=await api('review',{unitId:uid,action:a,id:b,text});
   render(true);
   toast({add:'批注已添加',reply:'已提交回执，等待复核',verify:'当前版本已复核',reopen:'批注已重新打开'}[a]);return;
 }
 if(a==='missing'){onlyMissing=!onlyMissing;render();return;}
 if(a==='style')return setLook(b);
 if(a==='job')return job(b,b!=='frames'&&b!=='frame');
 if(a==='cancel'){await api('cancel',{id:state.job.id});toast('正在取消…');return;}
 if(a==='release'){
   if(!confirm('确定已审阅全片并放行当前版本？'))return;
   state=await api('release',{});render();toast('成片已放行');return;
 }
 if(a==='play'){
   if(!canLeave())return;
   if(s.clip.ready||state.full.ready||(state.preview.ready&&s.start+s.duration<=30)){
      const media=s.clip.ready?s.clip:state.full.ready?state.full:state.preview;
      const start=s.clip.ready?0:s.start;
      modal('镜头 '+shotNo(index)+' · '+s.title,'<div class="screen"><video id="single" src="'+projectPath+'/render/'+media.name+'" controls playsinline></video></div><div class="row">'+stamp(s)+btn('page:video','video','动画预览','secondary')+'</div>','light');
      const video=$('#single');
      video.currentTime=start;
      video.ontimeupdate=()=>{if(!s.clip.ready&&video.currentTime>=start+s.duration){video.pause();video.currentTime=start;}};
      play(video);
   }else{
     page='video';scope='clip';render();await job('clip',true);
   }
   return;
 }
 if(a==='playVideo')return play($('#movie'));
 if(a==='scope'){scope=b;if(scope!=='clip')index=0;render(true);return;}
}
document.addEventListener('click',e=>{
 if($('.left.open')&&!e.target.closest('.left,[data-act="toggle"]'))$('.left').classList.remove('open');
 const el=e.target.closest('[data-act]');
 if(el&&!el.disabled)trigger(el.dataset.act);
});
document.addEventListener('input',e=>{
 if(e.target.id==='query'){query=e.target.value;scrollList=0;showList();return;}
 if(e.target.closest('#form')){
   dirty=true;
   $('[data-act="save"]').disabled=$('[data-act="discard"]').disabled=false;
   $('#saved').textContent='有未保存的修改';
 }
});
document.addEventListener('change',async e=>{
 if(e.target.dataset.tone){
   const tones={...state.tones,[e.target.dataset.tone]:e.target.value};
   try{await setLook(state.style,tones);}catch(err){toast(err.message);render();}
   return;
 }
 if(!['captions','voice'].includes(e.target.id))return;
 try{
   state=await api('settings',{captions:$('#captions').checked,voice:$('#voice').checked});
 }catch(err){toast(err.message);}
 render(true);
});
document.addEventListener('keydown',e=>{
 if(e.target.matches('textarea,input,select'))return;
 if($('#modal').open){
    if($('#modal').classList.contains('light')&&!$('#single')&&!$('#modal .compareZoom')&&['ArrowLeft','ArrowRight'].includes(e.key)){
      const j=lightIndex+(e.key==='ArrowLeft'?-1:1);
      if(state.shots[j]?.image)light(j);
    }
 }else if(page==='board'){
   if(e.key==='ArrowLeft')trigger('prev');
   if(e.key==='ArrowRight')trigger('next');
 }
});
$('#modal').addEventListener('close',()=> {if(!$('#modal').open)$('#modal').innerHTML='';});
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
async function init(){
 state=await api('state');
 if(validHash())page=location.hash.slice(1);
 else if(state.recording)page='audio';
 else if(state.title==='返工练习'&&state.rounds.length)page='rework';
 render();
}
const validHash=()=>['#story','#image','#video','#rework'].includes(location.hash)||(state.recording&&['#audio','#board','#release'].includes(location.hash));
document.addEventListener('DOMContentLoaded',()=>init().catch(err=>$('#desk').innerHTML='<p class="empty">'+esc(err.message)+'</p>'));
window.addEventListener('hashchange',()=>{
 if(state&&validHash())navigate(location.hash.slice(1));
});
