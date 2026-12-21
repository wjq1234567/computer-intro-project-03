'use strict';
// Work with server-side round IDs. A proposal never mutates a shot until explicitly adopted.
const decisionName={accept:'建议修改',partial:'部分可改',clarify:'需要澄清',reject:'无法执行',unchanged:'无需改动'};
const fieldName={title:'画面标题',spoken:'旁白与字幕',labelA:'标注 A',labelB:'标注 B',scene:'画面模板',
                 design:'自定义画面',effect:'镜头动效',duration:'时长',composition:'画面构图',motion:'运动说明',notes:'验收要点'};
const statusName={ready:'待采纳',stale:'原稿已变化',discarded:'未采纳',adopted:'已采纳'};
const selectedNotes=new Set();
let selectedRound=null, codexInfo=null, includeFrames=true, checking=false;
const actionable=()=>state.comments.filter(c=>c.state==='open');
const groupReady=g=>g.status==='ready';
const currentRound=()=>state.rounds.find(r=>r.id===selectedRound);
const numberOf=r=>pad(state.rounds.length-state.rounds.indexOf(r));
const localDate=r=>new Date(r.at).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});

function workbench(){
 const todo=actionable(), waiting=state.comments.filter(c=>c.state==='replied');
 if(selectedRound===null)selectedRound=state.rounds.find(r=>r.groups.some(groupReady))?.id||'new';
 const round=currentRound();
 const history=state.rounds.map(r=>{
   const ready=r.groups.filter(groupReady).length;
   const info=ready?ready+' 镜待采纳':r.groups.some(g=>g.status==='stale')?'有旧版方案':'已处理';
   return btn('ai:round:'+r.id,'','<span class="grow"><b>第 '+numberOf(r)+' 轮</b><small>'+esc(r.source)+' · '+localDate(r)+'</small></span><span class="'+(ready?'flag':'sub')+'">'+info+'</span>','roundRow '+on(round===r));
 }).join('');
 const side='<aside class="roundSide"><h2 class="flex">'+icon('rework')+'AI 返工</h2>'+
  btn('ai:choose','comment','<span class="grow">待处理批注</span><span class="badge">'+todo.length+'</span>','roundRow '+on(!round))+
  '<div class="rule"></div><div class="row"><h3>方案记录</h3><span class="sub">'+state.rounds.length+' 轮</span></div>'+
  '<div class="roundList">'+(history||'<p class="note">生成的方案会保存在这里，可随时对比。</p>')+'</div>'+
  (waiting.length?'<div class="rule"></div><div class="row"><h3>待你复核</h3><span class="badge gold">'+waiting.length+'</span></div>'+
    waiting.map(c=>btn('review:'+idx(c.unitId),'','<span class="mono">'+shotNo(idx(c.unitId))+'</span><span class="ell grow">'+esc(c.text)+'</span>'+icon('right'),'roundRow waiting')).join(''):'')+'</aside>';
 return '<section class="workGrid">'+side+'<div class="workMain">'+(round?comparison(round):compose(todo,waiting))+'</div></section>';
}
function compose(todo,waiting){
 const proposed=new Set(state.rounds.flatMap(r=>r.groups.filter(groupReady).flatMap(g=>g.answers.map(a=>a.id))));
 const items=todo.map(c=>{
   const i=idx(c.unitId),s=state.shots[i];
   return '<article class="dispatch"><label><input class="pick" type="checkbox" value="'+c.id+'" '+(selectedNotes.has(c.id)?'checked':'')+' '+(busy()?'disabled':'')+'>'+
     '<span class="thumb">'+photo(s,i)+'</span><span class="grow"><small>镜头 '+shotNo(i)+'　'+esc(s.title)+(proposed.has(c.id)?'　<span class="gold">已有待采纳方案</span>':'')+'</small><strong>'+esc(c.text)+'</strong>'+
     (c.supplement?'<small>补充 · '+esc(c.supplement)+'</small>':'')+'</span></label>'+ib('review:'+i,'right','查看原镜头')+'</article>';
 }).join('');
 const emptyShot=waiting.length?state.shots[idx(waiting[0].unitId)]:shot();
 const i=idx(emptyShot.unitId);
 const empty='<article class="reviewNext"><div class="thumb">'+photo(emptyShot,i)+'</div><div><small>镜头 '+shotNo(i)+'　'+esc(emptyShot.title)+'</small>'+
   '<h2>'+(waiting.length?'还有 '+waiting.length+' 条回执等你确认':'还没有待处理的批注')+'</h2><p class="note">'+
   (waiting.length?esc(waiting[0].text):'在分镜的「批注」页写下需要修改的内容，然后回到这里提交。')+'</p>'+
   btn('review:'+i,waiting.length?'done':'comment',waiting.length?'查看回执':'给当前镜头写批注','secondary')+'</div></article>';
 return '<div class="row wrap"><h1>选择返工批注</h1><div class="flex"><small id="cliState">正在检查 Codex…</small>'+ib('ai:check','refresh','检查登录状态')+'</div></div>'+
  '<p class="note">每轮最多 '+state.roundLimit+' 条。Codex 逐条提出修改建议，你可以按镜头采纳或保留原稿。</p>'+
  (todo.length?'<div class="row"><span class="sub">待处理 · '+todo.length+'</span>'+btn('ai:all','','全选 / 取消','sub',busy())+'</div>'+items+
   '<div class="sendBar"><div class="row wrap"><label class="flex"><input type="checkbox" id="attach" '+(includeFrames?'checked':'')+' '+(busy()?'disabled':'')+'>附上对应关键帧</label>'+
   '<div class="flex wrap">'+btn('ai:manual','sheet','手动交接','secondary',true)+btn('ai:send','rework','交给 Codex','primary',true)+'</div></div>'+
   '<p class="sub" id="sendHint"></p></div>':empty);
}
function syncWork(){
 if(!$('#cliState'))return;
 if(state.job.target==='codex'&&busy()){
   selectedNotes.clear();
   for(const id of state.job.ids)selectedNotes.add(id);
 }
 const valid=new Set(actionable().map(c=>c.id));
 for(const id of selectedNotes)if(!valid.has(id))selectedNotes.delete(id);
 for(const el of document.querySelectorAll('.pick'))el.checked=selectedNotes.has(el.value);
 refreshSelection();
 if(!codexInfo&&!checking){
   checking=true;
   api('codex').then(info=>codexInfo=info).catch(()=>codexInfo={ready:false,message:'登录检查失败，可使用手动交接'}).finally(()=>{
     checking=false;refreshSelection();
   });
 }
}
function refreshSelection(){
 if(!$('#cliState'))return;
 $('#cliState').className=codexInfo?.ready?'good':'sub';
 $('#cliState').textContent=codexInfo?.message||'正在检查 Codex…';
 if(!$('#sendHint'))return;
 const n=selectedNotes.size;
 const num=new Set(actionable().filter(c=>selectedNotes.has(c.id)).map(c=>c.unitId)).size;
 const send=$('[data-act="ai:send"]');
 send.disabled=busy()||!n||!codexInfo?.ready;
 send.innerHTML=icon('rework')+'交给 Codex'+(n?' · '+n:'');
 $('[data-act="ai:manual"]').disabled=busy()||!n;
 $('#sendHint').textContent=n?'已选 '+n+' 条批注，涉及 '+num+' 镜。提交将发送这些分镜的文字、批注'+(includeFrames?'和 '+num+' 张图':'')+'，使用 Codex 账号额度。':'请勾选批注。手动交接可以复制文字任务并粘贴返回的方案。';
}
function displayValue(field,v){
 if(field==='design')return v?v.layers.length+' 层 · '+v.layers.reduce((n,l)=>n+(l.keys?.length||0),0)+' 个关键帧':'使用模板';
 if(field==='duration')return v.toFixed(1)+' 秒';
 if(field==='scene')return state.scenes[v];
 if(field==='effect')return state.effects[v];
 return v||'（空）';
}
function comparison(round){
 const groups=round.groups, ready=groups.filter(groupReady);
 const total=groups.reduce((n,g)=>n+g.answers.length,0);
 const summary='<div class="row wrap"><div><h1>第 '+numberOf(round)+' 轮 · 方案对比</h1><p class="note">'+esc(round.source)+'　'+localDate(round)+'　/　'+groups.length+' 镜　/　已收到 '+total+' 条回执</p></div>'+
  (ready.length>1?btn('ai:adopt:all','check','采纳全部有效方案 · '+ready.length,'primary',busy()):'')+'</div>';
 return summary+groups.map((g,k)=>{
  const i=idx(g.unitId);
  const changed=Object.keys(fieldName).filter(f=>JSON.stringify(g.before[f])!==JSON.stringify(g.after[f]));
  const pictures=['before','after'].map((key,j)=>'<figure><figcaption class="row"><span>'+(j?'建议版本':'提交时的原稿')+'</span><span class="flex">'+btn('ai:motion:'+k+':'+key,'play','试看')+ib('ai:zoom:'+k+':'+key,'expand','放大'+(j?'建议版本':'原稿'))+'</span></figcaption><img data-act="ai:zoom:'+k+':'+key+'" src="'+projectPath+'/frames/'+g[key+'Image']+'" alt="'+esc(g[key].title)+'"></figure>').join('');
  const diff=changed.map(field=>'<div class="changeLine"><span>'+fieldName[field]+'</span><div>'+esc(displayValue(field,g.before[field]))+'</div>'+icon('right')+'<strong>'+esc(displayValue(field,g.after[field]))+'</strong></div>').join('');
  const answers=g.answers.map(a=>'<div class="answer"><div class="flex"><span class="badge">'+decisionName[a.decision]+'</span><b>'+esc(a.text)+'</b></div>'+
    (a.supplement?'<small>补充 · '+esc(a.supplement)+'</small>':'')+'<p>'+esc(a.reply)+'</p></div>').join('');
  const buttons=groupReady(g)?btn('ai:discard:'+k,'','保留原稿','secondary',busy())+
    btn('ai:adopt:'+k,'check',changed.length?'采纳本镜修改':'记录回执','primary',busy()):
    g.status==='adopted'?btn('review:'+i,'comment','查看与复核','primary'):
    btn('ai:shot:'+i,'refresh','回到待处理','secondary',busy());
  return '<article class="compare"><div class="row wrap"><div class="flex"><span class="mono sub">'+shotNo(i)+'</span><h2>'+esc(g.before.title)+'</h2><span class="'+(groupReady(g)?'flag':'badge')+'">'+statusName[g.status]+'</span></div><div class="decisions">'+btn('board:'+i,'board','查看分镜','sub')+buttons+'</div></div>'+
   (g.status==='stale'?'<p class="note gold">分镜或批注已变化，这份方案仅供查看。</p>':'')+
   '<div class="pictures">'+pictures+'</div>'+
   (g.beforeImage===g.afterImage?'<small>两张静帧相同，旁白、时长和动效的改动请在动画预览中核对。</small>':'')+
   (diff?'<div class="changes">'+diff+'</div>':'')+
   '<div class="answers">'+answers+'</div><small>'+(groupReady(g)?'采纳后仍需人工复核。'+(changed.length?'原稿可在历史版本中恢复。':''):'')+'</small></article>';
 }).join('');
}
function goWork(roundId='new'){
 if(!canLeave())return;
 selectedRound=roundId;
 navigate('rework');
 $('#desk').scrollTop=0;
}
async function reworkAction(action){
 const [,verb,value,view]=action.split(':');
 const ids=[...selectedNotes];
 const round=currentRound();
 const group=round?.groups[Number(value)];
 if(verb==='motion')return drawing.review(group,view);
 if(verb==='draw'){
   if(dirty)return toast('请先保存本镜修改，AI 会读取已保存的分镜。');
   const s=shot();
   modal('AI 绘制 · 镜头 '+shotNo(index),'<h3>'+esc(s.title)+'</h3><p class="note">'+esc(s.composition||s.spoken)+'</p>'+
    '<label>你想看到什么画面？<textarea id="drawBrief" rows="5" maxlength="700" placeholder="例如，让一束光穿过三棱镜，分成七条逐渐展开的彩色光线。">请根据本镜的构图和运动说明设计动画，保留旁白与时长。</textarea></label>'+
    '<p class="note">将添加一条绘制批注，下一步可选择附图、提交给 Codex 或手动交接。此步不会发送内容。</p>'+
    '<p id="drawError" class="bad"></p>'+btn('ai:brief','right','添加批注并继续','primary full'));
   return;
 }
 if(verb==='brief'){
   const brief=$('#drawBrief').value.trim();
   if(!brief){$('#drawBrief').focus();return;}
   const button=$('[data-act="ai:brief"]');
   button.disabled=true;
   try{
     const text='请用自定义图层和关键帧绘制此镜。'+brief;
     state=await api('review',{action:'add',text,unitId:shot().unitId});
     selectedNotes.clear();selectedNotes.add(state.comments.at(-1).id);goWork();
   }catch(err){$('#drawError').textContent=err.message;button.disabled=false;}
   return;
 }
 if(verb==='choose'||verb==='shot'){
   selectedNotes.clear();
   if(verb==='shot'){
     const uid=state.shots[value===undefined?index:Number(value)].unitId;
     for(const c of actionable().filter(c=>c.unitId===uid).slice(0,state.roundLimit))selectedNotes.add(c.id);
   }
   goWork();return;
 }
 if(verb==='round'){goWork(value);return;}
 if(verb==='check'){codexInfo=null;syncWork();return;}
 if(verb==='all'){
   selectedNotes.clear();
   if(!ids.length)for(const c of actionable().slice(0,state.roundLimit))selectedNotes.add(c.id);
   syncWork();return;
 }
 if(verb==='send'){
   if(!ids.length||busy())return;
   const n=new Set(actionable().filter(c=>selectedNotes.has(c.id)).map(c=>c.unitId)).size;
   modal('提交返工任务','<p>本次将向 Codex 发送 '+ids.length+' 条批注、'+n+' 个镜头的分镜内容'+(includeFrames?'和对应关键帧':'（不附图）')+'。</p>'+
    '<p class="note">将使用当前登录账号的额度。返回方案后，由你决定是否采纳。</p><div class="row">'+btn('close','','取消','secondary')+btn('ai:run','rework','确认提交','primary')+'</div>');
   return;
 }
 if(verb==='run'){
   const submit=$('[data-act="ai:run"]');
   if(!submit||submit.disabled)return;
   submit.disabled=true;
   try{state=await api('propose',{ids,images:includeFrames});$('#modal').close();render();}
   catch(e){$('#modal').close();throw e;}
   return;
 }
 if(verb==='manual'){
   const {prompt}=await api('handoff',{ids});
   modal('手动交接','<p class="note">复制下方文字任务到你选用的对话，拿到 JSON 后粘贴回来。本操作不会自动发送内容。</p>'+
    '<label>任务内容<textarea id="packet" rows="5" readonly>'+esc(prompt)+'</textarea></label>'+
    btn('ai:copy','sheet','复制文字任务','secondary')+'<div class="rule"></div>'+
    '<label>返回的 JSON 方案<textarea rows="6" id="importData" placeholder="粘贴完整 JSON"></textarea></label>'+
    '<p class="bad" id="validation"></p>'+btn('ai:import','rework','校验并预览','primary full'));
   return;
 }
 if(verb==='copy'){
   $('#packet').select();
   try{await navigator.clipboard.writeText($('#packet').value);$('[data-act="ai:copy"]').textContent='已复制';}
   catch{$('[data-act="ai:copy"]').textContent='请按 Ctrl+C 复制';}
   return;
 }
 if(verb==='import'){
   try{
    const answer=JSON.parse($('#importData').value.trim().replace(/^\x60\x60\x60json\s*|\s*\x60\x60\x60$/g,''));
    state=await api('import',{ids,answer});
    selectedNotes.clear();
    goWork(state.rounds[0].id);
   }catch(e){$('#validation').textContent=e instanceof SyntaxError?'JSON 格式有误，请粘贴完整对象。':e.message;}
   return;
 }
 if(verb==='zoom'){
   modal(view==='before'?'提交时的原稿':'建议版本','<img class="compareZoom" alt="关键帧" src="'+projectPath+'/frames/'+group[view+'Image']+'"><div class="row">'+btn('ai:zoom:'+value+':before','left','原稿','secondary')+btn('ai:zoom:'+value+':after','right','建议版本','secondary')+'</div>','light');
   return;
 }
 if(verb==='adopt'||verb==='discard'){
   const units=(value==='all'?round.groups.filter(groupReady):[group]).map(g=>g.unitId);
   const adopt=verb==='adopt';
   if(value==='all'&&!confirm('采纳这 '+units.length+' 个镜头的建议并写入回执？每条回执仍需复核。'))return;
   state=await api('decide',{id:round.id,action:adopt?'adopted':'discarded',units});
   render();
   toast(adopt?'已记录方案，请到批注中复核或补充说明。':'已保留原稿，批注仍待处理。');
   return;
 }
 if(verb==='explain'){
   const c=state.comments.find(c=>c.id===value);
   modal('补充说明','<p>'+esc(c.text)+'</p><p class="note">'+esc(c.reply)+'</p><label>给下一轮返工的补充信息<textarea id="supplement" rows="4" maxlength="800">'+esc(c.supplement)+'</textarea></label>'+
    btn('ai:supplement:'+value,'save','保存说明','primary full'));
   return;
 }
 if(verb==='supplement'){
   const text=$('#supplement').value.trim();
   if(!text){$('#supplement').focus();return;}
   try{state=await api('review',{action:'supplement',unitId:shot().unitId,id:value,text});}
   finally{$('#modal').close();}
   render(true);return;
 }
}
document.addEventListener('change',e=>{
 if(e.target.id==='attach'){includeFrames=e.target.checked;refreshSelection();}
 if(e.target.matches('.pick')){
   if(e.target.checked&&selectedNotes.size>=state.roundLimit){
     e.target.checked=false;toast('每轮最多选择 '+state.roundLimit+' 条批注');return;
   }
   if(e.target.checked)selectedNotes.add(e.target.value);
   else selectedNotes.delete(e.target.value);
   refreshSelection();
 }
});
