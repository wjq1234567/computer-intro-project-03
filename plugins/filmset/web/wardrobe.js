'use strict';
// The picker stages local and AI alternatives without touching the current document.
const wardrobe=(()=>{
 const dialog=document.querySelector('#wardrobe');
 let session;
 const button=(op,title,cls='secondary')=>`<button type="button" data-w="${op}" class="${cls}">${title}</button>`;
 const unit=id=>doc.shots.find(s=>s.unitId===id);
 const label=s=>`${s.unitId} · ${s.title}　${(s.start/doc.source.fps).toFixed(2)} s`;
 const inform=(s,error=false)=>{
   const el=$('#wardrobeStatus');
   el.classList.toggle('error',error);el.textContent=s;
 };
 async function api(op,data){
   const response=await fetch('/api/wardrobe'+(op?'/'+op:''),op?{
     method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
   }:{});
   if(!response.headers.get('content-type')?.includes('application/json'))throw Error('本机服务没有载入角色工具，请重启确认页。');
   const result=await response.json();
   if(!response.ok)throw Error(result.error||'无法读取角色资料。');
   return result;
 }
 function chosen(){
   return session.images[session.choice];
 }
 function currentShots(){
   if(!session.add)return occurrences(key);
   if(session.target==='free')return [active()];
   const match=doc.shots.filter(s=>session.catalog.targets[s.unitId][session.target]);
   return match.sort((a,b)=>Number(b===active())-Number(a===active()));
 }
 function scope(){
   const st=session,shots=currentShots();
   $('#artPrompt').placeholder=st.add&&st.target==='crab'?'例如，保留橘色方块身体和两只黑眼睛，去掉桌面与阴影。':'例如，保留发饰和服装配色，简化轮廓，去掉背景和投影。';
   st.preview=(shots[0]||active()).unitId;
   st.ids=new Set((st.add?shots.slice(0,1):shots).map(s=>s.unitId));
   const many=st.add&&shots.length>1;
   $('#scope').innerHTML=many?`<div class="row"><b>替换范围</b>${button('all','选择全部','quiet gold')}</div>
     <div class="targets">${shots.map(s=>{
       const entry=st.catalog.targets[s.unitId][st.target];
       return `<label class="marked"><input type="checkbox" data-unit="${s.unitId}" ${st.ids.has(s.unitId)?'checked':''}>${s.unitId} × ${entry.copies.length+1}</label>`;
     }).join('')}</div>`:'';
   $('#previewShot').innerHTML=opts(Object.fromEntries((shots.length?shots:[active()]).map(s=>[s.unitId,label(s)])),st.preview);
   $('#previewShot').disabled=shots.length<=1;
   preview();
 }
 function preview(){
   const st=session,art=chosen(),s=unit(st.preview),model=st.add?'guest':key;
   const size=Number($('#artScale').value),selected=st.ids.has(st.preview);
   const roles={...s.roles},cast={...doc.cast};
   if(selected&&art){
     cast[model]={model:'custom',detail:'normal',scale:size,art};
     if(st.add)roles[model]=st.target==='free'?{x:400,y:265,size:180,turn:0,pose:'stand'}:st.catalog.targets[s.unitId][st.target];
   }
   const msg=!art?'应用前':selected?'应用后预览':st.add?'未勾选 · 保留原样':'本镜无该角色';
   $('#stageLabel').textContent=msg;
   $('#roleScene').innerHTML=sketch.frame({...doc,cast},{...s,roles});
   $('#roleThumb').innerHTML=art?sketch.portrait({palette:doc.palette,cast:{show:{art,model:'custom',scale:95,detail:'normal'}}},'show'):'';
   $('#roleThumb').hidden=!art;
   $('#wardrobeScale').textContent=size+'%';
   $('#wardrobeApply').disabled=!!(st.uploading||st.submitting||busy||!art||(st.add&&!st.ids.size)||!$('#artName').value.trim()||conflict);
   $('#aiDraw').disabled=!!(st.uploading||st.submitting||!art);
   $('#aiDraw').textContent=st.choice==='ai'?'用同一张参考图重新绘制':'生成 AI 提案';
   const count=st.ids.size;
   const total=st.add&&st.target!=='free'?[...st.ids].reduce((n,id)=>n+1+st.catalog.targets[id][st.target].copies.length,0):count;
   $('#scopeLabel').textContent=st.add?`已选 ${count} 镜 · ${total} 处${st.target==='free'?'新增':'替换'}`:`全片共享 · ${count} 镜`;
   $('#wardrobeApply').textContent=st.add?'添加并应用':'应用到角色';
   const current=art?.kind==='drawing'?art.description:st.choice==='clean'?'自动去背景可能保留少量杂色，请核对边缘。':art?'保留图片配色与原有姿势。':'先选一张角色图，查看换角效果。';
   $('#artCaption').textContent=current;
   $('#artSwatches').innerHTML=(art?.colors||[]).slice(0,7).map(color=>`<i title="${color}" style="background:${color}"></i>`).join('');
 }
 function options(){
   const st=session;
   $('#alternatives').innerHTML=Object.entries({original:'原图',clean:'自动去背景',ai:'AI 剪纸稿'})
     .filter(([id])=>st.images[id]).map(([id,t])=>button('choose:'+id,t,id===st.choice?'selected':'secondary')).join('');
   preview();
 }
 function read(file){
   return new Promise((resolve,reject)=>{
     const reader=new FileReader();
     reader.onload=()=>resolve(String(reader.result).split(',')[1]);
     reader.onerror=()=>reject(Error('无法读取该图片。'));
     reader.readAsDataURL(file);
   });
 }
 async function pick(file,ref){
   const st=session;
   if(!st||st.uploading||st.submitting||busy||!st.catalog)return;
   if(!file&&!ref)return;
   if(file&&file.size>8*1024*1024)return inform('请选择 8 MB 以内的图片。',true);
   st.uploading=true;preview();inform('在本机处理图片…');
   try{
     const result=await api('upload',file?{image:await read(file)}:{ref:ref.id});
     if(session!==st)return;
     const name=ref?ref.name:file.name.replace(/\.[^.]+$/,'');
     const nameBox=$('#artName');
     if(st.add&&(!nameBox.value.trim()||nameBox.value===st.prefill)){
       st.prefill=name.slice(0,40);nameBox.value=st.prefill;
     }
     st.images=result;st.choice=result.clean?'clean':'original';
     $('#pickedFile').textContent=name;
     for(const b of dialog.querySelectorAll('[data-w^="ref:"]'))b.classList.toggle('selected',b.dataset.w==='ref:'+ref?.id);
     inform('已在本机载入，尚未应用。');
   }catch(e){if(session===st)inform(e.message,true)}
   finally{if(session===st){st.uploading=false;options()}}
 }
 async function generate(){
   const st=session,art=st.choice==='ai'?st.images[st.reference]:chosen();
   if(!art||st.submitting||st.uploading||art.kind!=='picture')return;
   if(!confirm('将所选的单张图片和造型要求发给 Codex 绘制静态形象？会使用账号额度，完成后由你选择是否应用。'))return;
   st.submitting=true;
   $('#wardrobeInputs').disabled=true;
   $('#stopDrawing').hidden=false;
   $('#stopDrawing').disabled=true;
   preview();inform('正在提交 AI 造型任务…');
   try{
     let state=await api('generate',{candidate:art.id,instruction:$('#artPrompt').value,consent:true});
     st.job=state.id;
     if(session!==st){await api('cancel',{job:st.job});return;}
     $('#stopDrawing').disabled=false;
     while(state.phase==='running'&&session===st){
       inform(state.message);
       await new Promise(done=>setTimeout(done,750));
       if(session!==st)return;
       state=await api('poll',{job:st.job});
     }
     if(session!==st)return;
     if(state.phase==='done'){
       if(st.choice!=='ai')st.reference=st.choice;
       st.images.ai=state.art;st.choice='ai';
     }
     inform(state.message,state.phase==='error');
   }catch(e){if(session===st)inform(e.message,true)}
   finally{
     if(session===st){
       st.submitting=false;st.job=null;
       $('#stopDrawing').hidden=true;
       $('#wardrobeInputs').disabled=false;
       options();
     }
   }
 }
 async function apply(){
   const st=session,art=chosen();
   if($('#wardrobeApply').disabled||!art)return;
   const before=codes();
   const data={area:'cast',action:st.add?'add':'assign',id:key,candidate:art.id,
     name:$('#artName').value.trim(),scale:Number($('#artScale').value),target:st.target,shots:[...st.ids]};
   dialog.inert=true;
   let ok=false;
   try{ok=await request(data)}
   finally{dialog.inert=false}
   if(!ok){inform($('#toast').textContent||'保存失败，请重新选择。',true);return}
   if(st.add){
     key=codes().find(k=>!before.includes(k));
     idx=doc.shots.indexOf(unit(st.ids.has(st.preview)?st.preview:data.shots[0]));
     section=query=filter='';
   }else if(st.ids.has(st.preview))idx=doc.shots.indexOf(unit(st.preview));
   pose='stand';dialog.close();go(st.add?'shots':'cast');
   msg(st.add?'已添加角色。点击角色名可继续修改或移除。':'已应用新形象，可在「基础造型」切回内置造型。');
 }

 async function open(add){
   if(dialog.open)return;
   const st=session={add,images:{},choice:'',ids:new Set()};
   const v=doc.cast[key];
   dialog.innerHTML=`<div class="row wardrobeHead"><div><small>${add?esc(label(active())):esc(v.source)+' → '+esc(v.name)}</small>
     <h2 id="wardrobeTitle">${add?'添加角色形象':'上传角色形象'}</h2></div>${button('close','关闭','quiet')}</div>
     <p class="sub">正在读取本机参考图…</p>`;
   dialog.showModal();dialog.scrollTop=0;
   try{
     const info=await api();
     if(session!==st)return;
     st.catalog=info;
     const local=info.targets[active().unitId],targets={};
     for(const [k,p] of Object.entries(local))targets[k]=`替换${info.labels[k]} × ${p.copies.length+1} · 本镜`;
     targets.free='本镜新增 · 自由放置';
     for(const [k,name] of Object.entries(info.labels)){
       if(!targets[k]&&Object.values(info.targets).some(x=>x[k]))targets[k]='替换'+name+' · 其他分镜';
     }
     st.target=Object.keys(targets)[0];
     dialog.lastElementChild.outerHTML=`<div class="wardrobeBody">
      <fieldset id="wardrobeInputs">
       <label id="dropArt" for="artInput"><span class="arrow">↑</span><span><b id="pickedFile">上传角色形象</b><small>选择、拖入或粘贴图片 · PNG / JPG / WebP · 8 MB</small></span>
        <input id="artInput" type="file" accept="image/png,image/jpeg,image/webp"></label>
       ${info.refs.length?`<div class="row"><b>本机参考图</b><small>${info.refs.length} 张</small></div><div id="roleRefs">${info.refs.map(r=>
         button('ref:'+r.id,`<img loading="lazy" src="/wardrobe/${r.id}.png" alt=""><span class="ell">${esc(r.name)}</span>`,'refItem')).join('')}</div>`:''}
       <div id="alternatives" class="flex wrap"></div>
       <div class="aiPrompt">
        <div class="row"><b>AI 剪纸重绘</b><small>可选</small></div>
        <textarea id="artPrompt" maxlength="500" rows="2" aria-label="给 AI 的造型要求"></textarea>
        <small>提交后，Codex 仅接收所选图片和造型要求，会使用账号额度。</small>
        <button id="aiDraw" data-w="generate" class="secondary gold">生成 AI 提案</button>
       </div>
      </fieldset>
      <div class="fitting">
       <div class="artFields">
        <label>角色名<input id="artName" maxlength="40" value="${add?'':esc(v.name)}" placeholder="为新角色取名"></label>
        ${add?`<label>出场方式<select id="artTarget">${opts(targets,st.target)}</select></label>`:`<div class="sub">替换「${esc(v.name)}」全部出场的形象</div>`}
       </div>
       <div id="scope"></div>
       <div class="row previewTitle"><b id="stageLabel"></b><select aria-label="预览分镜" id="previewShot"></select></div>
       <div class="screening" id="roleScene"></div>
       <div class="fitControls"><div id="roleThumb" hidden></div><div class="grow">
        <label class="row" for="artScale">全片尺寸<span id="wardrobeScale"></span></label>
        <input id="artScale" aria-label="角色全片尺寸" type="range" min="60" max="155" value="${add?100:v.scale}">
        <div class="inks" id="artSwatches"></div>
        <small id="artCaption"></small>
       </div></div>
      </div>
     </div>
     <div class="wardrobeFoot">
       <div><b id="scopeLabel"></b><div id="wardrobeStatus" role="status">应用后会保存到本机，仍需你确认方案。</div></div>
       <div class="flex"><button class="secondary" id="stopDrawing" data-w="stop" hidden>停止 AI</button>${button('close','取消','quiet')}<button id="wardrobeApply" class="primary" data-w="apply" disabled></button></div>
     </div>`;
     scope();
   }catch(e){if(session===st)dialog.lastElementChild.textContent=e.message}
 }
 dialog.addEventListener('click',async e=>{
   const b=e.target.closest('[data-w]');if(!b||busy)return;
   const [op,id]=b.dataset.w.split(':'),st=session;
   if(op==='close'){closeDialog();return;}
   if(op==='ref')return pick(null,st.catalog.refs.find(r=>r.id===id));
   if(op==='choose'){st.choice=id;options();return}
   if(op==='all'){
     const shots=currentShots(),all=st.ids.size!==shots.length;
     st.ids=new Set((all?shots:shots.slice(0,1)).map(s=>s.unitId));
     for(const check of dialog.querySelectorAll('[data-unit]'))check.checked=st.ids.has(check.dataset.unit);
     b.textContent=all?'只选首镜':'选择全部';
     if(!st.ids.has(st.preview))$('#previewShot').value=st.preview=shots[0].unitId;
     preview();return;
   }
   if(op==='generate')return generate();
   if(op==='stop'&&st.job){
     try{await api('cancel',{job:st.job})}catch(e){inform(e.message,true)}
   }
   if(op==='apply')return apply();
 });
 dialog.addEventListener('input',e=>{
   const t=e.target,st=session;
   if(t.id==='artScale'||t.id==='artName')preview();
   if(t.id==='artTarget'){st.target=t.value;scope()}
   if(t.id==='previewShot'){st.preview=t.value;preview()}
   if(t.dataset.unit){
     if(t.checked){
       st.ids.add(t.dataset.unit);
       $('#previewShot').value=st.preview=t.dataset.unit;
     }else st.ids.delete(t.dataset.unit);
     $('[data-w="all"]').textContent=st.ids.size===currentShots().length?'只选首镜':'选择全部';
     preview();
   }
 });
 dialog.addEventListener('change',e=>{
   if(e.target.id==='artInput'){pick(e.target.files[0]);e.target.value=''}
 });
 dialog.addEventListener('paste',e=>{
   const file=e.clipboardData?.files[0];
   if(file){e.preventDefault();pick(file)}
 });
 dialog.addEventListener('dragover',e=>{e.preventDefault();$('#dropArt')?.classList.add('over')});
 dialog.addEventListener('dragleave',()=>$('#dropArt')?.classList.remove('over'));
 dialog.addEventListener('drop',e=>{
   e.preventDefault();$('#dropArt')?.classList.remove('over');pick(e.dataTransfer.files[0]);
 });
 function closeDialog(){
   if(!busy&&(!session?.submitting||confirm('停止 AI 任务并关闭？本次提案不会应用。')))dialog.close();
 }
 dialog.addEventListener('cancel',e=>{e.preventDefault();closeDialog()});
 dialog.addEventListener('close',()=>{
   if(dialog.open)return;
   if(session?.job)api('cancel',{job:session.job}).catch(()=>{});
   session=null;dialog.replaceChildren();sketch.release(doc);
 });
 return {open};
})();
