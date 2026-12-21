'use strict';
// Modal state is separate from the current shot. Only Save commits a revision.
const drawing=(()=>{
 const kinds={circle:'圆形',ring:'圆环',glow:'光晕',rect:'矩形',text:'文字',line:'折线',arrow:'箭头',polygon:'多边形',dots:'点阵'};
 const shapes={
   circle:{r:55},ring:{r:88,width:6},glow:{r:192},rect:{w:160,h:90},text:{size:42,text:'$title'},
   line:{points:[[-170,50],[0,-50],[170,50]],width:6},arrow:{points:[[-150,0],[150,0]],width:7},
   polygon:{points:[[-90,66],[0,-88],[90,66]]},dots:{points:[[-45,0],[0,0],[45,0]],r:8}
 };
 const labels={r:'半径',width:'线宽',size:'字号',w:'宽度',h:'高度',x:'位置 X',y:'位置 Y',opacity:'不透明度',scale:'缩放',angle:'角度 °',draw:'绘制进度'};
 const limits={r:[1,1600],width:[1,100],size:[10,144],w:[1,3000],h:[1,3000],x:[-3000,3000],y:[-3000,3000],opacity:[0,1],scale:[0,4],angle:[-1440,1440],draw:[0,1]};
 const defaults={x:0,y:0,opacity:1,scale:1,angle:0,draw:1};
 const palette=['bg','ink','accent','gold'];
 const paletteName=['背景','文字','主色','强调'];
 const modalEl=$('#modal');
 let editor=null;
 const library=()=>editor.shot.design.layers;
 const partsOf=l=>l.parts||[l];
 const uses=id=>state.shots.filter(s=>s.unitId!==editor.shot.unitId&&s.design?.layers.some(l=>l.asset===id));
 const graphic=()=>layer()?.parts?.[editor.part]||layer();
 const primitiveCount=()=>library().reduce((n,l)=>n+partsOf(l).length,0);
 const clamp=(value,min,max)=>Math.min(max,Math.max(min,value));
 const rounded=value=>Math.round(value*1000)/1000;
 const button=(name,title,cls='',disabled=false)=>'<button type="button" class="'+cls+'" data-do="'+name+'" '+(disabled?'disabled':'')+'>'+title+'</button>';
 function colorOf(color){
   const role=state.palette.roles[color];
   if(role)return role[2][editor.tones[role[0]]||editor.style];
   const slot=palette.indexOf(color);
   return slot===-1?color:state.styles[editor.style][slot+1];
 }
 function createLayer(type){
   return {type,name:kinds[type],color:type==='text'?'ink':'gold',x:640,y:335,...structuredClone(shapes[type])};
 }
 function newDesign(base){
   const ring=createLayer('ring');
   ring.scale=.6;ring.opacity=0;ring.keys=[{t:.45,scale:1,opacity:1}];
   return {base,layers:[ring]};
 }
 const layer=()=>editor.shot.design.layers[editor.selected];
 const keyNow=()=>layer()?.keys?.find(k=>k.t===editor.t);
 const snapshot=()=>JSON.stringify({design:editor.shot.design,selected:editor.selected,t:editor.t,part:editor.part});
 function remember(){
   editor.undo.push(snapshot());
   if(editor.undo.length>48)editor.undo.shift();
   editor.redo=[];
   editor.modified=true;
 }
 function restore(from,to){
   if(!from.length)return;
   to.push(snapshot());
   const prev=JSON.parse(from.pop());
   editor.shot.design=prev.design;
   editor.selected=prev.selected;editor.t=prev.t;editor.part=prev.part;
   refresh();
 }
 // Property tracks are independent, just as in filmset.motion.sample.
 function valueAt(l,prop,t){
   let start=0,v=l[prop]??defaults[prop];
   for(const k of l.keys||[]){
     if(!(prop in k))continue;
     if(k.t>t){
       let u=(t-start)/(k.t-start);
       if(l.ease==='out')u=1-(1-u)**3;
       else if(l.ease!=='linear')u=u*u*(3-2*u);
       return rounded(v+(k[prop]-v)*u);
     }
     start=k.t;v=k[prop];
   }
   return v;
 }
 function tracks(l){
   return Object.keys(defaults).filter(f=>(f!=='angle'||l.type!=='text')&&(f!=='draw'||['line','arrow'].includes(l.type)));
 }
 function setPose(values,force=false){
   const l=layer(),current=keyNow();
   if(current){Object.assign(current,values);return;}
   if(!force&&(!l.keys?.length||editor.t===0)){Object.assign(l,values);return;}
   if(l.keys?.length>=20)throw Error('本层已有 20 个关键帧，请先移除一个。');
   (l.keys??=[]).push({t:editor.t,...values});
   l.keys.sort((a,b)=>a.t-b.t);
 }
 function alertUser(msg){
   if($('#drawMsg'))$('#drawMsg').textContent=msg||'';
 }
 function preview(e){
   e.pending=true;
   if(!e.requesting)paint(e);
 }
 // Keep at most one in-flight image. While scrubbing, coalesce intermediate changes.
 async function paint(e){
   e.pending=false;e.requesting=true;
   const progress=e.t;
   let next;
   try{
     const res=await fetch(projectPath+'/api/pose',{method:'POST',headers:{'Content-Type':'application/json'},
       body:JSON.stringify({shot:e.shot,style:e.style,tones:e.tones,t:e.t,captions:e.captions})});
     if(!res.ok)throw Error((await res.json()).error||'预览失败');
     next=URL.createObjectURL(await res.blob());
     const img=new Image();
     img.src=next;await img.decode();
     if(editor!==e)return;
     if(!e.pending||e.playing||e.drag){
       const displayed=$('#drawImage');
       displayed.src=next;
       displayed.dataset.progress=progress;
       if(e.url)URL.revokeObjectURL(e.url);
       e.url=next;next=null;
     }
   }catch(err){
     if(editor===e&&!e.pending){pause();alertUser(err.message);}
   }finally{
     if(next)URL.revokeObjectURL(next);
     e.requesting=false;
     if(editor===e&&e.pending)paint(e);
   }
 }
 function pause(){
   if(!editor)return;
   editor.playing=false;cancelAnimationFrame(editor.raf);
   if($('#drawPlay'))$('#drawPlay').innerHTML=icon('play')+'播放';
   $('#drawArea')?.classList.remove('moving');
 }
 function playback(){
   if(editor.playing){pause();syncTime();return;}
   const e=editor;
   const start=performance.now()-(e.t>=1?0:e.t*e.shot.duration*1000);
   e.playing=true;
   $('#drawPlay').textContent='Ⅱ　暂停';
   $('#drawArea').classList.add('moving');
   let last=-Infinity;
   function step(now){
     if(editor!==e||!e.playing)return;
     const t=clamp((now-start)/(e.shot.duration*1000),0,1);
     if(now-last>=50||t===1){
       last=now;
       e.t=rounded(t);
       if(t===1)pause();
       syncTime();preview(e);
     }
     if(t<1)e.raf=requestAnimationFrame(step);
   }
   e.raf=requestAnimationFrame(step);
 }
 function seek(t){
   pause();editor.t=t;syncTime();preview(editor);
 }
 function syncTime(){
   const e=editor;
   $('#drawTime').textContent=e.t===1?'末帧':(e.t*e.shot.duration).toFixed(2)+' s';
   $('#drawSeek').value=e.t;
   if(e.readonly)return;
   const l=layer();
   if(!l){$('#drawPin').hidden=true;return;}
   const x=valueAt(l,'x',e.t),y=valueAt(l,'y',e.t);
   const pin=$('#drawPin');
   pin.hidden=x<0||x>1280||y<0||y>720;
   pin.style.left=x/12.8+'%';pin.style.top=y/7.2+'%';
   for(const el of modalEl.querySelectorAll('[data-track]')){
     if(el!==document.activeElement)el.value=valueAt(l,el.dataset.track,e.t);
   }
   const hasKey=!!keyNow(), add=$('[data-do="key"]');
   add.disabled=!hasKey&&(l.keys?.length||0)>=20;
   add.textContent=hasKey?'移除关键帧':'＋ 关键帧';
   $('#drawHint').textContent=l.keys?.length?'移动时间轴，再拖动画面中的当前图层，自动记录关键帧。':'拖动画面可移动本层。添加关键帧后，可在其他时间设置位置。';
   for(const el of modalEl.querySelectorAll('.keyMark'))el.classList.toggle('on',Number(el.dataset.do.split(':')[1])===e.t);
 }
 function timeline(){
   const l=layer();
   $('#drawKeys').innerHTML=(l?.keys||[]).map(k=>'<button class="keyMark" style="left:'+k.t*100+'%" data-do="seek:'+k.t+'" title="跳到 '+(k.t*editor.shot.duration).toFixed(2)+' 秒" aria-label="关键帧 '+k.t+'"></button>').join('');
   $('[data-do="key"]').hidden=!l;
   if(!l)$('#drawHint').textContent='底图显示在所有图层下方。';
 }
 function layers(){
   const e=editor, list=e.shot.design.layers;
   const panel=$('#layerList'),scroll=panel.scrollTop;
   panel.innerHTML=list.map((l,i)=>button('select:'+i,
     (l.parts?icon('layers'):'<i style="background:'+colorOf(l.color)+'"></i>')+'<span class="ell grow">'+esc(l.name||kinds[l.type])+'</span>'+
     (l.keys?.length?'<small>◆ '+l.keys.length+'</small>':''),'layerItem '+on(e.selected===i))).reverse().join('');
   panel.scrollTop=scroll;
   $('#layerCount').textContent=list.length;
   $('[data-do="select:-1"]').classList.toggle('on',e.selected===-1);
   $('[data-do="insert"]').disabled=primitiveCount()>=64;
   $('[data-do="undo"]').disabled=!e.undo.length;
   $('[data-do="redo"]').disabled=!e.redo.length;
 }
 function colorPicker(field,label,color){
   const {roles,groups}=state.palette;
   const choices=Object.entries(groups).map(([key,g])=>'<optgroup label="'+g.name+'">'+options(
      Object.fromEntries(Object.entries(roles).filter(([,r])=>r[0]===key).map(([k,r])=>[k,r[1]])),color)+'</optgroup>').join('');
   return '<label>'+label+'</label><div class="drawColor flex"><input type="color" data-field="'+field+'" aria-label="'+label+'" value="'+colorOf(color)+'">'+
     palette.map((c,i)=>'<button title="跟随风格 · '+paletteName[i]+'" aria-label="'+paletteName[i]+'" class="'+on(c===color)+'" data-do="palette:'+field+':'+c+'" style="background:'+colorOf(c)+'"></button>').join('')+
     '<small class="mono">'+esc(colorOf(color))+'</small></div>'+
     '<select class="rolePick" data-field="'+field+'" aria-label="'+label+'来源">'+
     '<option value="" '+(color.startsWith('#')?'selected':'')+'>固定颜色</option><optgroup label="全片基础色">'+
     options(Object.fromEntries(palette.map((p,i)=>[p,paletteName[i]])),color)+'</optgroup>'+choices+'</select>';
 }
 function numeric(f,v,isTrack=false){
   const [lo,high]=limits[f];
   const hi=f==='r'?({dots:32,glow:900}[graphic().type]||high):high;
   return '<label>'+labels[f]+'<input type="number" step="any" required min="'+lo+'" max="'+hi+'" data-'+(isTrack?'track':'field')+'="'+f+'" value="'+v+'"></label>';
 }
 function properties(){
   const e=editor,l=layer(),s=e.shot.design,box=$('#drawProps');
   if(!l){
     const {custom,...templates}=state.scenes;
     box.innerHTML='<h3>画面背景</h3><label>底图<select data-field="base">'+options({'':'纯色或渐变',...templates},s.base||'')+'</select></label>'+
       (s.base?'<p class="note">保留原模板的标题、标注和动效。将底图切换为纯色后，你可以从空白画面开始构图。</p>':
       colorPicker('background','顶部颜色',s.background||'bg')+colorPicker('bottom','底部颜色',s.bottom||s.background||'bg')+
       '<p class="note">选择元素名称可跟随全片风格。自选颜色将固定不变。</p>');
     return;
   }
   const part=graphic(),others=l.asset?uses(l.asset):[];
   const fields=Object.keys(shapes[part.type]);
   const shapeFields=fields.filter(f=>limits[f]).map(f=>numeric(f,part[f])).join('');
   const linked=l.parts?'<div class="sharedInfo"><small>项目元素 · '+l.parts.length+' 个图层</small>'+
     (others.length?'<label class="syncCheck"><input id="syncAsset" type="checkbox" '+(e.sync.has(l.asset)?'checked':'')+'>同步外观到另外 '+others.length+' 镜</label>'+
     '<small>位置和运动仅改本镜。未勾选时，修改外观会生成独立副本。</small>':'')+'</div>':'';
   const motionFields='<h3>'+(l.parts?'本镜位置与动画':'动画属性')+'</h3><div class="propGrid">'+tracks(l).map(f=>numeric(f,valueAt(l,f,e.t),true)).join('')+'</div>'+
     '<label>缓动方式<select data-field="ease">'+options({smooth:'平滑进出',linear:'匀速',out:'减速停止'},l.ease||'smooth')+'</select></label>';
   box.innerHTML='<div class="row"><h3>'+(l.parts?state.categories[l.category]:kinds[l.type])+'</h3><span class="flex">'+
     button('up','上移','',e.selected===s.layers.length-1)+button('down','下移','',!e.selected)+button('delete','删除','bad',s.layers.length===1)+'</span></div>'+
     linked+'<label>'+(l.parts?'元素名称':'图层名')+'<input data-field="name" maxlength="32" '+(l.parts?'required':'')+' value="'+esc(l.name||'')+'"></label>'+
     (l.parts?motionFields+'<div class="rule"></div><label>外观图层<select id="partPick">'+options(Object.fromEntries(l.parts.map((p,i)=>[i,pad(i+1)+'  '+(p.name||kinds[p.type])])),String(e.part))+'</select></label>':'')+
     (part.type==='text'?'<label>文字<input data-field="text" maxlength="60" required value="'+esc(part.text)+'"><small>$title 绑定标题，$labelA / $labelB 绑定标注</small></label>':'')+
     colorPicker('color','图层颜色',part.color)+
     (shapeFields?'<div class="propGrid">'+shapeFields+'</div>':'')+
     (l.parts?'':'<div class="rule"></div>'+motionFields)+
     (part.points?'<details><summary>编辑相对坐标</summary><label>以图层位置为原点的 [x,y] 数组<textarea data-field="points" rows="4">'+esc(JSON.stringify(part.points))+'</textarea></label></details>':'');
 }
 function refresh(reveal=false){
   alertUser('');
   const scroll=$('#drawProps').scrollTop;
   layers();properties();timeline();syncTime();
   $('#drawProps').scrollTop=reveal?0:scroll;
   if(reveal)$('#layerList .on')?.scrollIntoView({block:'nearest'});
   preview(editor);
 }
 function change(el){
   const e=editor;
   if(el.id==='drawSubtitles'){e.captions=el.checked;preview(e);return;}
   if(el.id==='partPick'){e.part=Number(el.value);properties();return;}
   if(el.id==='syncAsset'){
     if(el.checked)e.sync.add(layer().asset);else e.sync.delete(layer().asset);
     return;
   }
   if(!el.dataset.field&&!el.dataset.track)return;
   el.setCustomValidity('');
   if(!el.reportValidity()){alertUser('请检查输入范围。');return;}
   pause();
   const f=el.dataset.field,l=layer(),value=el.type==='number'?Number(el.value):el.value;
   let points;
   if(f==='points'){
     try{points=JSON.parse(value);}catch{throw Error('坐标格式有误，请使用 [[x,y],[x,y]]。');}
     if(!Array.isArray(points)||!points.length||points.length>180||points.some(p=>!Array.isArray(p)||p.length!==2||p.some(v=>typeof v!=='number'||Math.abs(v)>3000)))throw Error('每个点应有两个数字坐标，范围为 ±3000。');
   }
   remember();
   if(el.dataset.track)setPose({[el.dataset.track]:value});
   else if(f==='base'){
      e.shot.design=value?{base:value,layers:e.shot.design.layers}:{background:'bg',layers:e.shot.design.layers};
   }else{
     const target=['name','ease'].includes(f)?l:(graphic()||e.shot.design);
     target[f]=f==='points'?points:el.classList.contains('rolePick')&&!value?colorOf(target[f]||'bg'):value;
   }
   if(['base','background','bottom','color'].includes(f))properties();
   alertUser('');layers();timeline();syncTime();preview(e);
 }
 function pointer(ev){
   const e=editor,l=layer();
   if(!l||ev.button!==0||e.readonly)return;
   pause();syncTime();
   const area=$('#drawArea');
   area.setPointerCapture(ev.pointerId);
   e.drag={left:ev.clientX,top:ev.clientY,x:valueAt(l,'x',e.t),y:valueAt(l,'y',e.t),moved:false};
   area.onpointermove=move=>{
     if(!e.drag||move.pointerId!==ev.pointerId)return;
     const drag=e.drag;
     const dx=move.clientX-drag.left,dy=move.clientY-drag.top;
     if(!drag.moved&&Math.hypot(dx,dy)<2)return;
     if(!drag.moved){remember();drag.moved=true;}
     try{
       setPose({x:clamp(Math.round(drag.x+dx*1280/area.clientWidth),-3000,3000),
         y:clamp(Math.round(drag.y+dy*720/area.clientHeight),-3000,3000)});
       timeline();syncTime();preview(e);
     }catch(err){alertUser(err.message);e.drag=null;}
   };
   area.onlostpointercapture=()=>{e.drag=null;area.onpointermove=null;if(editor===e)layers();};
 }
 async function assetPreviews(e){
   for(const canvas of document.querySelectorAll('[data-thumb]')){
     if(editor!==e||!canvas.isConnected)return;
     const source=e.catalog.get(canvas.dataset.thumb).layer;
     const bounds=source.parts.map(p=>{
       const x=valueAt(p,'x',1),y=valueAt(p,'y',1),s=valueAt(p,'scale',1);
       const points=p.points||[[0,0]];
       const r=s*(p.r||p.width||0),w=r+s*(p.w||p.size*(p.text?.length||1)||0)/2,h=r+s*(p.h||p.size||0)/2;
       return points.map(([u,v])=>[x+u*s-w,y+v*s-h,x+u*s+w,y+v*s+h]);
     }).flat();
     const [left,top,right,bottom]=[0,1,2,3].map(i=>(i<2?Math.min:Math.max)(...bounds.map(b=>b[i])));
     const scale=Math.min(4,1080/Math.max(1,right-left),580/Math.max(1,bottom-top));
     const clip={...source,scale,x:clamp(640-(left+right)*scale/2,-3000,3000),
       y:clamp(360-(top+bottom)*scale/2,-3000,3000),angle:0,opacity:1,keys:[]};
     const design={background:'#323947',bottom:'#586273',layers:[clip]};
     await stillPreview(canvas,{...e.shot,design},e.style,e.tones);
   }
 }
 function assetAction(cmd,id){
   const e=editor,desk=$('#assetDesk'),list=library();
   if(cmd==='use'){
     const source=e.catalog.get(id).layer;
     const i=list.findIndex(l=>l.asset===id);
     if(i>=0)e.selected=i;
     else{
       const instance=structuredClone(source);
       for(const f of tracks(source))instance[f]=valueAt(source,f,1);
       delete instance.keys;
       delete instance.ease;
       if(primitiveCount()+instance.parts.length>64)throw Error('本镜图形数将超过 64，请先精简图层。');
       remember();
       if(e.starter&&list.length===1&&list[0]===e.starter&&e.undo.length===1)list.pop();
       list.push(instance);
       e.selected=list.length-1;
     }
     e.part=0;cmd='back';
   }
   if(cmd==='group'){
     const ids=Array.from(desk.querySelectorAll('[name="part"]:checked'),el=>Number(el.value));
     const name=$('#assetName').value.trim();
     if(!ids.length||!name){$('#assetWarning').textContent='请命名并勾选要组合的图层。';return;}
     const parts=ids.map(i=>structuredClone(list[i]));
     const group={type:'group',parts,asset:crypto.randomUUID(),name,category:$('#assetCategory').value};
     // Recenter both the rest pose and the position tracks. World coordinates stay unchanged.
     for(const f of ['x','y']){
       const center=Math.round(parts.reduce((n,p)=>n+(p[f]||0),0)/parts.length);
       const origin=parts.some(p=>[p,...(p.keys||[])].some(k=>f in k&&Math.abs(k[f]-center)>3000))?0:center;
       group[f]=origin;
       for(const p of parts){
         p[f]=(p[f]||0)-origin;
         for(const k of p.keys||[])if(f in k)k[f]-=origin;
       }
     }
     remember();
     e.selected=ids.at(-1)-ids.length+1;
     e.part=0;
     e.shot.design.layers=list.filter((l,i)=>!ids.includes(i));
     library().splice(e.selected,0,group);
     cmd='back';
   }
   const open=cmd!=='back';
   desk.hidden=!open;$('.drawGrid').hidden=open;
   $('[data-do="save"]').hidden=open;
   if(!open){desk.innerHTML='';refresh(true);return;}
   alertUser('');
   const nav='<div class="row wrap"><div class="flex">'+button('back',icon('left')+'返回画布','secondary')+
     '<h2>项目元素库</h2></div>'+button(cmd==='assets'?'make':'assets',cmd==='assets'?'＋ 从图层创建':'查看已有元素','primary')+'</div>';
   if(cmd==='make'){
     const rows=list.map((l,i)=>l.parts?'':'<label class="pickPart flex"><input type="checkbox" name="part" value="'+i+'" '+(i===e.selected?'checked':'')+'>'+
       '<i style="background:'+colorOf(l.color)+'"></i><span class="ell">'+esc(l.name||kinds[l.type])+'</span></label>').reverse().join('');
     desk.innerHTML=nav+'<p class="note">选中的图层会组合到其中最上层的位置，保留内部动画。保存本镜后，其他镜头就能复用这个元素。</p>'+
       '<div class="assetForm"><label>元素名称<input id="assetName" maxlength="32" value="'+esc(layer()?.parts?'':layer()?.name)+'" placeholder="例如，月球"></label>'+
       '<label>类别<select id="assetCategory">'+options(state.categories,'prop')+'</select></label>'+button('group','组合到本镜','primary',!rows)+'</div>'+
       '<p id="assetWarning" class="bad"></p><div class="partGrid">'+(rows||'<p class="note">请先添加普通图层。</p>')+'</div>';
     return;
   }
   e.catalog=new Map();
   const collect=(layers,i)=>{
     for(const l of layers)if(l.parts){
       if(!e.catalog.has(l.asset))e.catalog.set(l.asset,{layer:l,shots:[]});
       e.catalog.get(l.asset).shots.push(i);
     }
   };
   collect(list,index);
   state.shots.forEach((s,i)=>{if(i!==index)collect(s.design?.layers||[],i);});
   let html='';
   for(const [key,label] of Object.entries(state.categories)){
     const cards=[];
     for(const [asset,item] of e.catalog){
       const l=item.layer;
       if(l.category!==key)continue;
       const here=item.shots.includes(index);
       cards.push('<div class="assetCard"><canvas class="assetPhoto" width="240" height="135" data-thumb="'+asset+'"></canvas>'+
         '<div class="grow"><h3 class="ell">'+esc(l.name)+'</h3><small>'+l.parts.length+' 层 · 镜头 '+item.shots.map(i=>shotNo(i)).join('、')+'</small></div>'+
         button('use:'+asset,here?'定位':'加入本镜',here?'secondary':'primary',!here&&primitiveCount()+l.parts.length>64)+'</div>');
     }
     if(cards.length)html+='<h3>'+label+'</h3><div class="assetCards">'+cards.join('')+'</div>';
   }
   desk.innerHTML=nav+'<p class="note">复用外观和内部图层，在每一镜单独安排位置、大小和运动。每镜合计最多 64 个图形。</p>'+
     (html||'<div class="empty">项目中还没有共享元素。选择「从图层创建」开始。</div>');
   assetPreviews(e);
 }
 async function act(action){
   const [cmd,arg,color]=action.split(':'),e=editor;
   if(cmd==='play')return playback();
   pause();syncTime();
   if(cmd==='seek')return seek(Number(arg));
   if(cmd==='compare'){
     e.shot=e.group[arg];
     for(const b of modalEl.querySelectorAll('[data-do^="compare:"]'))b.classList.toggle('on',b.dataset.do===action);
     $('#drawLength').textContent=e.shot.duration.toFixed(1)+' s';seek(e.t);return;
   }
   if(cmd==='save'){
     for(const el of modalEl.querySelectorAll('#drawProps input,#drawProps textarea'))if(!el.reportValidity())return;
     const submit=$('[data-do="save"]');
     submit.disabled=true;
     try{
       const sync=library().filter(l=>e.sync.has(l.asset)).map(l=>l.asset);
       const data=await api('edit',{unitId:e.shot.unitId,shot:e.shot,sync});
       e.modified=false;await updated(data,sync.length>0);
     }finally{submit.disabled=false;}
     return;
   }
   if(cmd==='undo'||cmd==='redo')return cmd==='undo'?restore(e.undo,e.redo):restore(e.redo,e.undo);
   if(cmd==='select'){e.selected=Number(arg);e.part=0;refresh(true);return;}
   if(cmd==='assets'||cmd==='make'||cmd==='back'||cmd==='use'||cmd==='group')return assetAction(cmd,arg);
   const list=e.shot.design.layers,i=e.selected,l=layer();
   remember();
   if(cmd==='insert'){
     list.push(createLayer($('#shapeType').value));e.selected=list.length-1;
   }else if(cmd==='delete'){
     list.splice(i,1);e.selected=Math.min(i,list.length-1);e.part=0;
   }else if(cmd==='up'||cmd==='down'){
     const j=i+(cmd==='up'?1:-1);
     [list[i],list[j]]=[list[j],list[i]];e.selected=j;
   }else if(cmd==='key'){
     if(keyNow()){
       l.keys=l.keys.filter(k=>k.t!==e.t);
       if(!l.keys.length)delete l.keys;
     }else setPose(Object.fromEntries(tracks(l).map(f=>[f,valueAt(l,f,e.t)])),true);
   }else if(cmd==='palette')(graphic()||e.shot.design)[arg]=color;
   refresh(['insert','delete','up','down'].includes(cmd));
 }
 function launch(e,title,notice=''){
   editor=e;
   e.captions=state.settings.captions;
   const edit=!e.readonly;
   const left='<div class="drawSide"><div class="row"><h3>图层</h3><span class="badge" id="layerCount"></span></div>'+
     '<div class="flex"><select aria-label="图层类型" id="shapeType">'+options(kinds,'circle')+'</select>'+button('insert','＋ 添加','secondary')+'</div>'+
     button('assets',icon('layers')+'元素库','secondary gold')+
     '<div class="scroll" id="layerList"></div>'+button('select:-1',icon('image')+'底图与背景','backdropBtn')+'</div>';
   const middle='<div class="drawStage"><div class="row wrap"><div class="flex">'+(edit?
     button('undo','撤销','secondary')+button('redo','重做','secondary'):
     e.group?button('compare:before','原稿','secondary '+on(e.shot===e.group.before))+button('compare:after','建议版本','secondary '+on(e.shot===e.group.after)):'<small>分镜草稿</small>')+
     '</div><label class="flex"><input type="checkbox" id="drawSubtitles" '+(e.captions?'checked':'')+'>预览字幕</label></div>'+
     '<div id="drawArea"><img id="drawImage" alt="" draggable="false"><i id="drawPin" hidden></i></div>'+
     '<div class="row drawTransport"><button id="drawPlay" data-do="play">'+icon('play')+'播放</button><span class="mono" id="drawTime"></span>'+
     '<div class="grow"><div id="drawKeys"></div><input type="range" min="0" max="1" step=".001" id="drawSeek" aria-label="动画进度"></div>'+
     '<span class="mono sub" id="drawLength">'+e.shot.duration.toFixed(1)+' s</span></div>'+
     (edit?'<div class="row drawKeyRow"><small id="drawHint"></small>'+button('key','＋ 关键帧','secondary gold')+'</div>':'')+'</div>';
   modal(title,'<div class="drawGrid">'+(edit?left:'')+middle+(edit?'<div id="drawProps" class="scroll"></div>':'')+'</div><div id="assetDesk" hidden></div>'+
     '<div class="row drawBottom"><div><p id="drawMsg" class="bad" role="alert"></p><small>'+esc(notice)+'</small></div>'+
     (edit?button('save',icon('save')+'保存并更新','primary'):'')+'</div>',
     'drawing'+(edit?'':' readOnly'));
   const content=$('.drawGrid');
   content.oninput=ev=>{if(ev.target.id==='drawSeek')seek(Number(ev.target.value));};
   content.onchange=ev=>{
     try{change(ev.target);}
     catch(err){ev.target.setCustomValidity(err.message);alertUser(err.message);}
   };
   if(edit){
     $('#drawArea').onpointerdown=pointer;
     refresh(true);
   }else{syncTime();preview(e);playback();}
 }
 function canClose(){
   return !editor?.modified||confirm('有未保存的图层修改，确定关闭吗？');
 }
 function open(s){
   const design=s.scene==='custom'?structuredClone(s.design):newDesign(s.scene);
   const distances=design.layers.map(l=>Math.hypot(valueAt(l,'x',1)-valueAt(l,'x',0),valueAt(l,'y',1)-valueAt(l,'y',0)));
   const selected=Math.max(...distances)>0?distances.indexOf(Math.max(...distances)):design.layers.length-1;
   const data={shot:{...s,scene:'custom',effect:'animate',design},t:1,style:state.style,
               selected,part:0,tones:state.tones,sync:new Set(),undo:[],redo:[],readonly:false,
               starter:s.scene!=='custom'?design.layers[0]:null};
   launch(data,'图层动画  /  '+s.title,(s.effect!=='animate'?'保存时将切换为场景动画。':'')+
     (dirty?'将同时保存分镜表单的修改。':'')+'末帧作为审片图。预览不含声音。');
 }
 function review(group,view){
   launch({group,shot:group[view],style:group.style||state.style,tones:group.tones||{},readonly:true,t:0},'动画对比  /  '+group.before.title,'切换版本可对比相同进度的画面。预览不含声音。');
 }
 modalEl.addEventListener('click',ev=>{
   const el=ev.target.closest('[data-do]');
   if(editor&&el&&!el.disabled)act(el.dataset.do).catch(err=>alertUser(err.message));
 });
 modalEl.addEventListener('cancel',ev=>{if(!canClose())ev.preventDefault();});
 modalEl.addEventListener('close',()=>{
   if(!editor||modalEl.open)return;
   pause();if(editor.url)URL.revokeObjectURL(editor.url);editor=null;
 });
 window.addEventListener('beforeunload',ev=>{if(editor?.modified){ev.preventDefault();ev.returnValue='';}});
 function sample(s,style){
   launch({shot:s,style,tones:{},readonly:true,t:0},'试播  /  '+s.title,'可拖动时间轴核对动作。试播不含声音。');
 }
 return {open,review,sample,canClose};
})();
