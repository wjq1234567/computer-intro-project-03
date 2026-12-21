'use strict';
// A draft never writes to the open film. Only "create" makes a new project directory.
const storyboard=(()=>{
 const key=()=>'filmset-script:'+home.project;
 const bindings={place:'scene',lead:'character',other:'character',prop:'prop'};
 const names={place:'场景',lead:'主角',other:'次角',prop:'道具',size:'景别',action:'动作'};
 let home,draft,resolved,selected=0,revision=0,working=false,task=null,warning='',status='',thumbs=null,debounce;
 const stale=()=>draft.text!==draft.basis;
 const current=()=>draft.plan?.shots[selected];
 const titleOf=(kind)=>state.categories[kind];
 const storyAPI=(op,data)=>api('story/'+op,data);
 const action=(a,n,label,cls='',dis=false)=>btn('story:'+a,n,label,cls,dis);
 const tool=(a,n,label,dis=false)=>ib('story:'+a,n,label,false,dis);
 function persist(){
   try{sessionStorage.setItem(key(),JSON.stringify(draft));}catch{warning='当前浏览器无法保存草稿，请在关闭页面前创建项目。';}
 }
 function signal(){
   if(!draft||!$('#storyStatus'))return;
   $('#storyStatus').className=warning?'bad':stale()?'gold':'sub';
   $('#storyStatus').textContent=warning||status||(stale()?'原文有变化，请重新拆镜。':'草稿仅保存在当前标签页，创建后可在本机重新打开。');
   const create=$('[data-act="story:create"]');
   if(create)create.disabled=working||!resolved||stale();
   const play=$('[data-act="story:play"]');
   if(play)play.disabled=working||!resolved||stale();
   $('[data-act="story:txt"]').disabled=working||!draft.text.trim();
   $('[data-act="story:jsonl"]').disabled=working||!resolved||stale();
 }
 function download(ext){
   const file=document.createElement('a');
   const content=ext==='txt'?draft.text:resolved.shots.map((s,i)=>
     JSON.stringify(i?s:{...s,look:{style:resolved.style,tones:{}}})+'\n').join('');
   file.href=URL.createObjectURL(new Blob([content],{type:'text/plain;charset=utf-8'}));
   file.download=(draft.plan?.title||'剧本').replace(/[\\/:*?"<>|]/g,'_')+'.'+ext;
   file.click();
   setTimeout(()=>URL.revokeObjectURL(file.href),30000);
 }
 function sourcePane(){
   const recent=home.recent.map(r=>'<a class="bookLink" href="/p/'+r.id+'/"><span class="ell">'+esc(r.title)+'</span><small>'+
     r.count+' 镜 · '+new Date(r.at*1000).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})+'</small></a>').join('');
   return '<section class="sourcePane"><div class="row"><h2>剧本原文</h2><div class="flex">'+
     tool('file','sheet','导入 TXT 或 Markdown 剧本',working)+action('example','','载入示例','sub',working)+'</div></div>'+
     '<input type="file" id="storyFile" accept=".txt,.md,text/plain,text/markdown" hidden>'+
     '<textarea id="storyText" aria-label="剧本原文" rows="14" maxlength="'+home.maxText+'" placeholder="粘贴故事，或用【地点】分场。角色和道具可以另起一行列出。" '+(working?'disabled':'')+'>'+esc(draft.text)+'</textarea>'+
     '<div class="row"><small id="storyLength">'+draft.text.length+' / '+home.maxText+' 字</small>'+action('clear','','清空原文','sub',working)+'</div>'+
     '<div class="storyRun">'+action('local','board','本地拆镜','primary',working)+action('ask','rework','Codex 拆镜','secondary',working)+'</div>'+
     '<div class="row"><small>本地拆镜不联网</small>'+action('manual','sheet','手动交接','sub',working)+'</div>'+
     (task?action('cancel','close','取消 Codex 任务','secondary full'):'')+
     '<details class="writingHelp"><summary>剧本怎么写？</summary><p>可直接输入中文故事。复杂剧本建议分行写角色、道具、场景和对白。</p>'+
     '<p>角色：阿橘（小猫）、小白（白兔）<br>道具：纸飞机<br>【海边山坡】<br>阿橘放飞了纸飞机。<br>小白：我看见了！</p>'+
     '<p>本地模式按句号、问号、感叹号和换行拆镜，每镜旁白最长 60 字。可在右侧修正造型、动作和出场安排。</p></details>'+
     '<div class="rule"></div><div class="row"><h3>本机剧本项目</h3>'+tool('refresh','refresh','刷新项目列表')+'</div>'+
     (projectPath?'<a class="bookLink gold" href="/#story">'+icon('left')+'返回 '+esc(home.root)+'</a>':'')+
     (home.source?action('restore','history','载入本项目初稿','secondary full',working):'')+
     (recent||'<small>新项目将在这里列出。</small>')+'</section>';
 }
 function suggestions(){
   if(!draft.plan)return '<div class="empty">输入剧本后，点「本地拆镜」生成可编辑的分镜。</div>';
   const p=draft.plan;
   const groups=Object.keys(home.models).map(kind=>{
     const list=p.cast.filter(a=>a.category===kind);
     return list.length?'<span class="castTag"><small>'+titleOf(kind)+'</small>'+list.map(a=>esc(a.name)).join('、')+'</span>':'';
   }).join('');
   return '<div class="castLine">'+groups+action('cast','layers','管理元素','secondary',working)+'</div>'+
     '<div class="shotStrip" id="storyShots"></div>';
 }
 function strip(){
   const container=$('#storyShots');if(!container)return;
   const top=container.scrollTop;
   let start=0;
   container.innerHTML=draft.plan.shots.map((s,i)=>{
     const offset=time(start);start+=s.duration;
     return '<button type="button" class="storyCard '+on(i===selected)+'" data-act="story:select:'+i+'">'+
      '<span class="storyFrame"><canvas width="320" height="180" data-shot="'+i+'"></canvas><b>'+pad(i+1)+'</b></span>'+
      '<span class="storyInfo"><span class="row"><strong class="ell">'+esc(s.title)+'</strong><small class="mono">'+s.duration.toFixed(1)+' s</small></span>'+
      '<small class="ell">'+offset+'　'+esc(s.place)+'　/　'+home.sizes[s.size]+'</small><span class="storyWords">'+esc(s.spoken)+'</span>'+
      '<small class="storyCue">'+esc(home.actions[s.action])+'　'+esc(resolved?.links[i]||'等待更新')+'</small></span></button>';
   }).join('');
   container.scrollTop=top;
   if(thumbs)thumbs.disconnect();
   if(!resolved)return;
   const result=resolved;
   // Only request frames near the user, so a long script doesn't start dozens of renderers.
   const queue=[];
   let drawing=false;
   thumbs=new IntersectionObserver(async entries=>{
     for(const entry of entries)if(entry.isIntersecting){thumbs.unobserve(entry.target);queue.push(entry.target);}
     if(drawing)return;
     drawing=true;
     while(queue.length){
       const canvas=queue.shift();
       if(canvas.isConnected&&resolved===result)await stillPreview(canvas,result.shots[Number(canvas.dataset.shot)],result.style,{});
     }
     drawing=false;
   },{rootMargin:'180px'});
   for(const c of container.querySelectorAll('canvas'))thumbs.observe(c);
 }
 function selectField(name,s){
   const kind=bindings[name];
   const values=kind?Object.fromEntries(draft.plan.cast.filter(a=>a.category===kind).map(a=>[a.name,a.name])):name==='size'?home.sizes:home.actions;
   return '<label>'+names[name]+'<select data-story-field="'+name+'">'+
    (kind&&name!=='place'?'<option value="">无</option>':'')+options(values,s[name])+'</select></label>';
 }
 function inspector(){
   const s=current();if(!s)return '';
   const last=draft.plan.shots.length-1;
   return '<div class="row"><h2>镜头 '+pad(selected+1)+'</h2>'+action('play','play','试播','secondary',!resolved||stale())+'</div>'+
    '<label>镜头标题<input maxlength="24" data-story-field="title" value="'+esc(s.title)+'"></label>'+
    '<label>旁白与字幕<textarea rows="2" maxlength="60" data-story-field="spoken">'+esc(s.spoken)+'</textarea></label>'+
    '<div class="planPair">'+selectField('place',s)+selectField('size',s)+selectField('lead',s)+selectField('other',s)+selectField('prop',s)+selectField('action',s)+'</div>'+
    '<div class="planPair"><label>时长（秒）<input type="number" required min="1" max="60" step="0.1" value="'+s.duration+'" data-story-field="duration"></label>'+
    '<label>全片风格<select id="storyStyle">'+options(home.styles,draft.style)+'</select></label></div>'+
    '<div class="cutInfo"><b>动作衔接</b><p id="storyMotion">'+esc(resolved?.shots[selected].motion||'请先修正上方内容')+'</p></div>'+
    '<div class="storyTools">'+tool('prev','left','向前移一镜',selected===0)+tool('next','right','向后移一镜',selected===last)+
    action('insert','','＋ 插入','secondary',last+1>=home.maxShots)+action('remove','','删除','bad',!last)+'</div>';
 }
 function draw(){
   const root=$('#scriptDesk');if(!root)return;
   root.innerHTML='<div class="storyHead row wrap"><div><h1>剧本拆镜</h1><p id="storyStatus" role="status"></p></div>'+
    '<div class="flex wrap"><span id="storyTotal" class="mono"></span>'+action('create','board','创建独立项目','primary',true)+'</div></div>'+
    '<div class="storyGrid">'+sourcePane()+'<section class="planPane">'+
    (draft.plan?'<div class="row"><input aria-label="片名" maxlength="32" id="draftTitle" value="'+esc(draft.plan.title)+'"><span class="badge">分镜草稿</span></div>':'')+
    suggestions()+'</section><section class="beatPane">'+inspector()+'</section></div>';
   if(working)for(const el of root.querySelectorAll('.planPane input,.beatPane input,.beatPane select,.beatPane textarea,.beatPane button'))el.disabled=true;
   update();
 }
 function update(){
   if(!$('#scriptDesk'))return;
   $('#storyTotal').textContent=resolved?draft.plan.shots.length+' 镜 · '+time(resolved.seconds):'';
   if($('#storyMotion'))$('#storyMotion').textContent=resolved?.shots[selected].motion||'请先修正内容';
   signal();strip();
 }
 async function resolve(){
   clearTimeout(debounce);
   const tag=++revision;
   resolved=null;status='正在核对镜头…';warning='';persist();signal();
   try{
     const result=await storyAPI('resolve',{plan:draft.plan,style:draft.style});
     if(tag!==revision)return;
     resolved=result;
   }catch(e){if(tag===revision)warning=e.message;}
   if(tag===revision){status='';update();}
 }
 async function mount(){
   const root=$('#scriptDesk');
   if(home){draw();return;}
   root.innerHTML='<div class="empty">正在打开剧本…</div>';
   try{
     home=await storyAPI('home');
     try{draft=JSON.parse(sessionStorage.getItem(key()));}catch{}
     if(!draft){
       if(home.source)draft={...structuredClone(home.source),basis:home.source.text};
       else draft={text:home.example,basis:home.example,style:'lake',plan:null};
     }
     // A reload should resume polling the existing paid task, never resubmit it.
     if(draft.pending)return follow(draft.pending);
     if(!draft.plan&&draft.text===home.example){
       resolved=await storyAPI('analyze',{text:draft.text,style:draft.style});
       draft.plan=resolved.plan;
     }
     draw();
     if(!resolved&&draft.plan)await resolve();
   }catch(e){root.innerHTML='<p class="bad">'+esc(e.message)+'</p>';home=null;}
 }
 function accept(result){
   ++revision;selected=0;
   delete draft.pending;
   resolved=result;draft.plan=result.plan;draft.basis=draft.text;
   status='';warning='';working=false;task=null;persist();draw();
 }
 function castModal(){
   const rows=draft.plan.cast.map((entry,i)=>'<div class="castRow" data-cast="'+i+'"><small>'+titleOf(entry.category)+'</small>'+
     '<input aria-label="元素名称" maxlength="24" value="'+esc(entry.name)+'"><select aria-label="造型">'+options(home.models[entry.category],entry.model)+'</select>'+
     tool('drop:'+i,'close','删除未使用的元素',draft.plan.shots.some(s=>Object.keys(bindings).some(k=>s[k]===entry.name)))+'</div>').join('');
   modal('角色、场景和道具','<p class="note">在这里统一改名或替换造型。镜头中的引用会一起更新。移除元素前请先取消出镜。</p>'+
    '<div id="castRows">'+rows+'</div><div class="flex wrap">'+Object.keys(home.models).map(k=>action('add:'+k,'','＋ '+titleOf(k),'secondary')).join('')+
    '</div><p class="bad" id="castError"></p>'+action('apply','','应用到草稿','primary full'));
   for(const row of document.querySelectorAll('.castRow'))row.dataset.category=draft.plan.cast[Number(row.dataset.cast)].category;
 }
 async function run(ai){
   clearTimeout(debounce);
   ++revision;
   working=true;warning='';status=ai?'正在提交剧本…':'正在拆镜…';draw();
   try{
     const result=await storyAPI(ai?'ai':'analyze',{text:draft.text,style:draft.style});
     if(ai)return follow(result.id);
     accept(result);
   }catch(err){working=false;task=null;status='';warning=err.message;draw();}
 }
 async function follow(id){
   working=true;task=id;draft.pending=id;persist();status='正在获取拆镜进度…';draw();
   try{
     while(true){
       const result=await storyAPI('progress',{id});
       if(result.phase==='done')return accept(result.result);
       if(result.phase!=='running')throw Error(result.message);
       status=result.message;signal();
       await new Promise(r=>setTimeout(r,850));
     }
   }catch(err){
     delete draft.pending;persist();working=false;task=null;
     if(!resolved&&draft.plan)await resolve();
     status='';warning=err.message;draw();
   }
 }
 function sourceChange(value){
   draft.text=value;status='';warning='';
   $('#storyText').value=value;$('#storyLength').textContent=value.length+' / '+home.maxText+' 字';
   persist();signal();
 }
 async function handle(name){
   const [,cmd,arg]=name.split(':');
   if(cmd==='cancel'&&task){await storyAPI('cancel',{id:task});return;}
   if(cmd==='refresh'){home=await storyAPI('home');draw();return;}
   if(working)return;
   if(cmd==='txt'||cmd==='jsonl')return download(cmd);
   if(cmd==='select'){
     selected=Number(arg);
     for(const [i,card] of Array.from(document.querySelectorAll('.storyCard')).entries())card.classList.toggle('on',i===selected);
     $('.beatPane').innerHTML=inspector();
     if(innerWidth<940)$('.beatPane').scrollIntoView({block:'start'});
     return;
   }
   if(cmd==='file')return $('#storyFile').click();
   if(cmd==='clear')return sourceChange('');
   if(cmd==='example'||cmd==='restore'){
     if(draft.plan&&!confirm('用'+(cmd==='example'?'示例剧本':'项目初稿')+'替换当前草稿？已创建的项目会保留。'))return;
     if(cmd==='example'){sourceChange(home.example);return run(false);}
     draft={...structuredClone(home.source),basis:home.source.text};selected=0;resolved=null;draw();return resolve();
   }
   if(cmd==='local'||cmd==='ask'||cmd==='manual'){
     if(!draft.text.trim()){warning='请先输入剧本正文。';signal();return;}
     if(cmd==='local')return run(false);
     if(cmd==='ask'){
       modal('交给 Codex 拆镜','<p>本次将发送剧本原文（'+draft.text.length+' 字）和造型、动作选项，使用当前 Codex 账号额度。不会附带其他项目或图片。</p>'+
         '<p class="note">生成成功后替换拆镜草稿。你可以先修改，再决定是否创建独立项目。</p><div class="row">'+
         btn('close','','取消','secondary')+action('run','rework','确认提交','primary')+'</div>');return;
     }
     const packet=await storyAPI('handoff',{text:draft.text});
     modal('手动交接剧本','<p class="note">复制文字任务到你选用的对话，粘贴返回的完整 JSON。此处不会自动发送内容。</p>'+
       '<label>文字任务<textarea id="scriptPrompt" rows="5" readonly>'+esc(packet.prompt)+'</textarea></label>'+
       action('copy','sheet','复制任务','secondary')+'<label>返回的拆镜方案<textarea id="scriptReply" rows="7"></textarea></label>'+
       '<p id="scriptError" class="bad"></p>'+action('import','check','校验并载入','primary full'));return;
   }
   if(cmd==='copy'){
     $('#scriptPrompt').select();
     try{await navigator.clipboard.writeText($('#scriptPrompt').value);$('[data-act="story:copy"]').textContent='已复制';}
     catch{$('[data-act="story:copy"]').textContent='按 Ctrl+C 复制';}
     return;
   }
   if(cmd==='import'){
     try{
       const plan=JSON.parse($('#scriptReply').value.trim().replace(/^\x60\x60\x60json\s*|\s*\x60\x60\x60$/g,''));
       const result=await storyAPI('resolve',{plan,style:draft.style});
       $('#modal').close();accept(result);
     }catch(err){$('#scriptError').textContent=err instanceof SyntaxError?'请粘贴完整 JSON。':err.message;}
     return;
   }
   if(cmd==='run'){$('#modal').close();return run(true);}
   if(cmd==='create'){
     if(!resolved||stale())return;
     working=true;status='正在创建独立项目…';signal();
     try{
       const {id}=await storyAPI('create',{text:draft.text,plan:draft.plan,style:draft.style});
       location.assign('/p/'+id+'/');
     }catch(err){working=false;warning=err.message;signal();}
     return;
   }
   if(cmd==='play'&&resolved)return drawing.sample(resolved.shots[selected],draft.style);
   if(cmd==='cast')return castModal();
   if(cmd==='add'){
     $('#castRows').insertAdjacentHTML('beforeend','<div class="castRow" data-category="'+arg+'"><small>'+titleOf(arg)+'</small>'+
       '<input aria-label="元素名称" maxlength="24"><select aria-label="造型">'+options(home.models[arg],'')+'</select>'+
       tool('drop:new','close','删除元素')+'</div>');
     $('#castRows .castRow:last-child input').focus();return;
   }
   if(cmd==='drop'){
     if(arg!=='new')$('[data-cast="'+arg+'"]').remove();
     return;
   }
   if(cmd==='apply'){
     const cast=[],rename=new Map();
     for(const row of document.querySelectorAll('.castRow')){
       const name=row.querySelector('input').value.trim(),category=row.dataset.category;
       if(!name||cast.some(a=>a.name===name)){ $('#castError').textContent='名称不能为空或重复。';return; }
       cast.push({name,category,model:row.querySelector('select').value});
       if(row.dataset.cast!==undefined)rename.set(draft.plan.cast[Number(row.dataset.cast)].name,name);
     }
     const plan=structuredClone(draft.plan);plan.cast=cast;
     for(const s of plan.shots)for(const k of Object.keys(bindings))s[k]=rename.get(s[k])||s[k];
     try{
       const result=await storyAPI('resolve',{plan,style:draft.style});
       ++revision;draft.plan=result.plan;resolved=result;warning='';persist();$('#modal').close();draw();
     }catch(e){$('#castError').textContent=e.message;}
     return;
   }
   const rows=draft.plan.shots;
   if(cmd==='insert'){
     const next={...current(),title:'新镜头',spoken:'请输入旁白。',action:'stay'};
     rows.splice(++selected,0,next);
   }else if(cmd==='remove'){
     if(rows.length<2||!confirm('从草稿删除这一个镜头？'))return;
     rows.splice(selected,1);selected=Math.min(selected,rows.length-1);
   }else if(cmd==='next'||cmd==='prev'){
     const j=selected+(cmd==='prev'?-1:1);
     if(!rows[j])return;
     [rows[selected],rows[j]]=[rows[j],rows[selected]];selected=j;
   }else return;
   resolved=null;draw();await resolve();
   $('.storyCard.on')?.scrollIntoView({block:'nearest'});
 }
 document.addEventListener('click',e=>{
   const del=e.target.closest('[data-act="story:drop:new"]');
   if(del)del.closest('.castRow').remove();
 });
 document.addEventListener('input',e=>{
   const el=e.target;
   if(el.id==='storyText'){draft.text=el.value;$('#storyLength').textContent=el.value.length+' / '+home.maxText+' 字';status='';warning='';persist();signal();return;}
   if(!el.dataset.storyField&&el.id!=='draftTitle'&&el.id!=='storyStyle')return;
   const f=el.dataset.storyField;
   if(el.id==='draftTitle')draft.plan.title=el.value;
   else if(el.id==='storyStyle')draft.style=el.value;
   else current()[f]=f==='duration'?Number(el.value):el.value;
   ++revision;resolved=null;persist();signal();
   clearTimeout(debounce);
   debounce=setTimeout(resolve,320);
 });
 document.addEventListener('change',async e=>{
   const el=e.target;
   if(el.id==='storyFile'&&el.files[0]){
     try{
       const file=el.files[0];
       if(file.size>home.maxText*4)throw Error('文件过长，请按场次导入。');
       const text=(await file.text()).replace(/\r\n?/g,'\n');
       if(text.length>home.maxText)throw Error('文件过长，请按场次导入。');
       sourceChange(text);
     }catch(err){warning=err.message;signal();}
     el.value='';return;
   }
   if(!resolved&&(el.dataset.storyField||el.id==='draftTitle'||el.id==='storyStyle'))await resolve();
 });
 return {mount,handle,signal};
})();
