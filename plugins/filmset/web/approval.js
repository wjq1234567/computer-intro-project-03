'use strict';
const $=q=>document.querySelector(q);
const esc=v=>String(v??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const pad=(n,w=2)=>String(n).padStart(w,'0');
const areas={shots:'分镜稿',cast:'角色形象',palette:'配色',summary:'确认单'};
const choices={lady:'橘发大小姐',whale:'圆滚滚的小鲸鱼',whaleGirl:'Q 版鲸鱼娘'};
const detail={lady:{flower:'花形发饰',pin:'星芒发夹',ribbon:'蝴蝶结'},whale:{fork:'分叉尾鳍',fan:'扇形尾鳍',spray:'喷水花'},whaleGirl:{bow:'头顶蝴蝶结',fin:'耳鳍花饰',pin:'星芒发夹'},custom:{normal:'原方向',mirror:'水平镜像'}};
const poseNames={stand:'正面',rest:'闭眼',flip:'侧翻',tube:'扶泳圈',bend:'向左俯身',bendRight:'向右俯身',tuck:'收膝',arms:'展开双臂',point:'指向左侧',salute:'抬手',seat:'坐姿',hold:'怀抱',umbrella:'撑伞',run:'奔跑',right:'面向右边',float:'漂浮',climb:'上阶',kneel:'蹲下',reach:'伸手'};
const colorLabels={dark:'暗场',deep:'深影',mid:'中景',water:'水面',pool:'亮面',light:'高光',hair:'主发色',shade:'发梢',skin:'肤色',dress:'裙装',fish:'鲸蓝',belly:'腹白'};
const themes={
 '薄荷杏橙':'161b33 263e72 167889 15b69d 55dfbb fff3ca ff955b d95a38 ffe0bf fff8eb 3275ed e5f6ff',
 '暮色珊瑚':'15152c 452f69 78538b bd638d ed90a0 fff1b1 ffa051 b93e33 ffdfc5 fff6ea 354eda 95edff',
 '极夜冰蓝':'09142a 173661 28548a 317ca6 79cedb e3fff9 f58a5e bc4147 ffdfc9 fff5de 3944d5 c7f5ff'
};
let doc,area,idx,key,frame,section='',filter='',query='',busy=false,old,pose='stand',timer,conflict=false;
const active=()=>doc.shots[idx];
const tc=n=>{const fps=doc.source.fps,t=Math.floor(n/fps);return pad(Math.floor(t/60))+':'+pad(t%60)+':'+pad(n%fps)};
const opts=(items,value)=>Object.entries(items).map(([k,t])=>`<option value="${esc(k)}" ${k===value?'selected':''}>${esc(t)}</option>`).join('');
const btn=(a,t,cls='secondary',disabled=false)=>`<button data-cmd="${esc(a)}" class="${cls}" ${disabled?'disabled':''}>${t}</button>`;
const pic=(n,alt='原片参考帧',lazy=false)=>`<img ${lazy?'loading="lazy"':''} alt="${esc(alt)}" src="/source/${n}.jpg">`;
const codes=()=>Object.keys(doc.cast);
const posesFor=(k,p)=>doc.cast[k].model==='custom'?
 {...(!['stand','right','flip'].includes(p.pose)?{[p.pose]:poseNames[p.pose]+'（原稿）'}:{}),stand:'原图',right:'水平镜像',flip:'侧翻'}:doc.cast[k].model==='whale'?
 {stand:'朝左',right:'朝右',rest:'闭眼',flip:'侧翻'}:
 Object.fromEntries(Object.entries(poseNames).filter(([id])=>!['flip','right'].includes(id)));
const portraitPoses=v=>v.model==='custom'?{stand:'原图',right:'反向',silhouette:'剪影'}:{stand:'正面',rest:'闭眼',silhouette:'剪影',...(v.model==='whale'?{right:'反向'}:{run:'跑姿',kneel:'蹲姿'})};
const occurrences=k=>doc.shots.filter(s=>k in s.roles);
const pending=()=>doc.shots.filter(s=>s.flag);
const approvals=()=>Object.values(doc.approved).filter(Boolean).length;
const current=()=>area==='shots'?active():area==='cast'?doc.cast[key]:doc.palette;
const id=()=>area==='shots'?active().unitId:area==='cast'?key:null;
const clone=v=>structuredClone(v);
const delta=()=>Object.fromEntries(Object.entries(current()).filter(([k,v])=>JSON.stringify(v)!==JSON.stringify(old[k])));
const modified=()=>area!=='summary'&&Object.keys(delta()).length>0;
function msg(t){
 clearTimeout(timer);$('#toast').hidden=false;$('#toast').textContent=t;
 timer=setTimeout(()=>$('#toast').hidden=true,4200);
}
function download(title,content){
 const a=document.createElement('a');
 a.href=URL.createObjectURL(content);
 a.download=title;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
const svgData=svg=>new Blob([sketch.portable(svg)],{type:'image/svg+xml;charset=utf-8'});
async function exportPNG(title,svg){
 const image=new Image(),canvas=document.createElement('canvas');
 canvas.width=doc.source.width;canvas.height=doc.source.height;
 const url=URL.createObjectURL(svgData(svg));
 try{
   image.src=url;await image.decode();
   canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
   const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
   if(!png)throw Error('无法保存当前构图。');
   download(title+'.png',png);
 }finally{URL.revokeObjectURL(url)}
}
function header(){
 const links=Object.entries(areas).map(([k,label],i)=>btn('area:'+k,
  `<span class="step ${doc.approved[k]?'ok':''}">${doc.approved[k]?'✓':i+1}</span>${label}`,k===area?'on':'')).join('');
 $('#mast').innerHTML=`<div class="brand flex"><img src="/logo.svg" alt=""><b>片场</b><button type="button" data-update title="检查更新" aria-label="检查更新">检查更新</button><i class="divider"></i><span class="ell">${esc(doc.title)}</span></div><nav>${links}</nav>
 <div class="mastRight">${btn('area:summary','确认进度　'+approvals()+' / 3','secondary')}</div>`;
}
function footer(){
 const changed=modified(),ok=doc.approved[area]&&!changed;
 const state=conflict?'版本已变化，请刷新':busy?'正在保存…':changed?'有未保存的修改':ok?'本项已确认':'本机已保存';
 $('#bar').innerHTML=`<div class="status"><i class="dot ${changed||conflict?'gold':'good'}"></i>${state}<span class="wideOnly"> · 静态方案　/　${doc.source.width} × ${doc.source.height}　·　${doc.source.fps} fps</span></div><div class="flex">
 ${area==='summary'?'<span class="sub">确认不会启动视频生成</span>':(changed?btn('undo','撤销改动','')+btn('save','保存修改','secondary',busy||conflict):'')+
   btn('approve:'+area,(ok?'撤回确认':'确认'+areas[area]),ok?'secondary':'primary',busy||conflict)}
 </div>`;
}
async function request(data){
 if(busy||conflict)return false;
 busy=true;footer();$('#layout').inert=true;
 try{
  const response=await fetch('/api/review',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...data,rev:doc.rev})});
  const result=await response.json();
  if(!response.ok){if(response.status===409)conflict=true;throw Error(result.error)}
  doc=result;if(!Object.hasOwn(doc.cast,key))key=codes()[0];
  old=clone(current());return true;
 }catch(e){msg(e.message);return false}
 finally{busy=false;$('#layout').inert=false;footer();}
}
async function save(){
 if(!modified())return true;
 const saved=await request({action:'edit',area,id:id(),patch:delta()});
 if(saved){header();msg('修改已保存在本机');}
 return saved;
}
function field(title,k,val,n=400,lines=0){
 const v=esc(val);
 return `<label>${title}${lines?`<textarea data-field="${k}" maxlength="${n}" rows="${lines}">${v}</textarea>`:`<input data-field="${k}" maxlength="${n}" value="${v}">`}</label>`;
}
function sidebar(){
 const sections=[...new Set(doc.shots.map(s=>s.section))];
 return `<aside id="rail"><div class="tools">
 <div class="row"><h2>镜头列表</h2><span class="badge" id="total"></span>${btn('grid','对照总览','quiet gold')}</div>
 <select aria-label="按段落筛选" id="section">${opts({'':'全部段落',...Object.fromEntries(sections.map(s=>[s,s]))},section)}</select>
 <div class="find"><select id="filter" aria-label="筛选出场">${opts({'':'全部出场',both:'双人同框',flag:'待改',none:'无主角',...Object.fromEntries(codes().map(k=>[k,doc.cast[k].added?doc.cast[k].name:doc.cast[k].source]))},filter)}</select>
 <input id="query" type="search" aria-label="搜索分镜" value="${esc(query)}" placeholder="镜号、关键词"></div></div>
 <div id="list"></div></aside>`;
}
function eligible(s){
 if(section&&s.section!==section)return false;
 if(filter==='both'&&Object.values(s.roles).reduce((n,p)=>n+1+(p.copies?.length||0),0)<2||filter==='flag'&&!s.flag||filter==='none'&&Object.keys(s.roles).length)return false;
 if(filter in doc.cast&&!(filter in s.roles))return false;
 return [s.unitId,s.title,s.composition,s.motion,s.keep,s.adapt,s.note,...Object.keys(s.roles).map(k=>doc.cast[k].name)].join(' ').toLowerCase().includes(query.trim().toLowerCase());
}
function list(reveal=false){
 const el=$('#list');if(!el)return;
 const top=el.scrollTop,items=doc.shots.filter(eligible);
 $('#total').textContent=items.length+' / '+doc.shots.length;
 el.innerHTML=items.map(s=>btn('shot:'+doc.shots.indexOf(s),pic(s.ref,s.title,true)+
  `<span class="rowText"><strong class="ell">${s.flag?'★ ':''}${esc(s.title)}</strong><span class="track">${s.unitId}　${tc(s.start)}</span><small>${s.cut}　${Object.keys(s.roles).map(k=>esc(doc.cast[k].source)).join(' · ')||'空镜 / 图形'}</small></span>`,'shotRow '+(s===active()?'on':''))).join('')||'<p class="empty">没有匹配的记录</p>';
 el.scrollTop=top;
 if(reveal&&$('.shotRow.on')){
   const box=$('.shotRow.on').getBoundingClientRect(),rail=el.getBoundingClientRect();
   if(box.top<rail.top||box.bottom>rail.bottom)el.scrollTop+=box.top-rail.top-rail.height/2+box.height/2;
 }
}
function livePair(s){
 return `<div class="duo"><section><div class="labelrow"><b>原片</b><span class="track" id="frameLabel">F${pad(frame,4)}</span>${btn('zoom:source','放大','quiet')}</div>
 <div class="screening" id="rawFrame">${pic(frame)}</div></section>
 <section><div class="labelrow"><b class="gold">换角构图</b><small id="sampleRef">静态示意 · F${pad(s.ref,4)}</small>${btn('zoom:design','放大','quiet')}</div>
 <div class="screening" id="design">${sketch.frame(doc,s)}</div></section></div>`;
}
function inspector(s){
 const tags=Object.entries(s.roles).map(([k,p])=>btn('role:'+k,esc(doc.cast[k].source)+' → '+esc(doc.cast[k].name)+(p.copies?.length?' × '+(1+p.copies.length):''),'tag')).join('');
 return `<div class="transport">
 <div class="seek">${btn('step:-1','−1 帧','quiet',frame<=s.start)}<input aria-label="原片逐帧核对" type="range" min="${s.start}" max="${s.end-1}" value="${frame}" id="frame">${btn('step:1','+1 帧','quiet',frame>=s.end-1)}${btn('resetFrame','样帧','quiet')}${btn('setFrame','设为样帧','secondary',frame===s.ref)}</div>
 <div class="tags">${tags}${btn('addRole','＋ 添加角色形象','tag gold')}<div class="vectorLinks">${btn('svg','SVG','quiet')}${btn('png','PNG','quiet')}</div></div></div>
 ${Object.values(s.roles).some(p=>p.target)?'<p class="sub">上方已替换配角。下方文字保留原稿，可按需修改。取消该角色出场可还原本镜配角。</p>':''}
 <div class="editRow"><input aria-label="分镜标题" class="shotTitle" data-field="title" value="${esc(s.title)}" maxlength="64">
 <select data-field="cut" aria-label="衔接方式">${opts({开场:'开场',切镜:'切镜',连续:'连续动作',变形:'图形变换'},s.cut)}</select>
 <label class="marked"><input type="checkbox" data-field="flag" ${s.flag?'checked':''}>标为待改</label></div>
 <div class="textgrid">${field('原片构图','composition',s.composition,400,2)}${field('动作与运镜','motion',s.motion,400,2)}
 ${field('改编说明','adapt',s.adapt,400,2)}<div>${field('保留元素','keep',s.keep)}${field('审稿备注','note',s.note,500)}</div></div>
 <details class="fine" id="fine"><summary>调整出场、位置和切点</summary><div id="placement">${placement(s)}</div></details>`;
}
function placement(s){
 const params={x:'横向',y:'纵向',size:'尺寸',turn:'旋转角度'};
 return codes().map(k=>{
  const p=s.roles[k];
  return [p,...(p?.copies||[])].map((pos,i)=>{
   const data=`data-role="${k}" data-copy="${i}"`;
   return `<div class="adjust"><label class="marked">${i?'↳ ':`<input type="checkbox" data-show="${k}" ${p?'checked':''}>`}${esc(doc.cast[k].name)}${p?.copies?.length?' · '+(i+1):''}</label>${pos?
    `<label>姿势<select ${data} data-param="pose">${opts(posesFor(k,pos),pos.pose)}</select></label>`+
    Object.entries(params).map(([param,t])=>`<label>${t}<input type="number" ${data} data-param="${param}" value="${pos[param]}"></label>`).join(''):''}</div>`;
  }).join('');
 }).join('')+`<div class="flex"><label>起始帧<input type="number" data-field="start" min="${idx?doc.shots[idx-1].ref+1:0}" max="${s.ref}" value="${s.start}" ${idx?'':'disabled'}></label><small>调整起始帧会同步上一条的结束位置。坐标按 800 × 530 计算。变更样帧后请手动校正构图。</small></div>`;
}
function shotView(){
 const s=active();
 return sidebar()+`<article id="work"><div class="headrow">
 <div><div class="eyebrow">${esc(s.section)}　/　${s.unitId}</div><h1>${esc(s.title)}</h1></div>
 <div class="flex"><div class="timing"><span class="track">${tc(s.start)} – ${tc(s.end)}</span><small>${s.end-s.start} 帧　·　${((s.end-s.start)/doc.source.fps).toFixed(2)} 秒</small></div>
 ${btn('move:-1','‹','stepBtn',!idx)}${btn('move:1','›','stepBtn',idx===doc.shots.length-1)}</div></div>
 ${livePair(s)}${inspector(s)}</article>`;
}

function chips(items){
 return items.map(s=>btn('example:'+doc.shots.indexOf(s),s.unitId.slice(-3)+' '+esc(s.title),s===active()?'tag selected':'tag')).join('');
}
function castView(){
 const v=doc.cast[key],items=occurrences(key);
 const models=v.art?{custom:v.art.kind==='drawing'?'AI 剪纸画稿':'上传的形象',...choices}:choices;
 return `<article class="spread"><div class="headrow"><div><small>全片共享 · 仅修改提案</small><h1>修改角色</h1></div><div class="flex wrap">${btn('addRole','＋ 添加角色形象','secondary gold')}${btn('sheet','下载角色色卡 SVG')}</div></div>
 <div class="mapping">${codes().map(k=>btn('role:'+k,'<span>'+esc(doc.cast[k].source)+'</span> → <b>'+esc(doc.cast[k].name)+'</b><small>'+occurrences(k).length+' 条</small>',key===k?'selected':'secondary')).join('')}</div>
 <div class="castGrid"><section class="editor"><div class="labelrow"><b>造型预览</b><select id="pose" aria-label="展示姿势">${opts(portraitPoses(v),pose)}</select></div>
 <div id="hero"></div><div class="row"><small>原片 · ${esc(v.source)}　F${v.ref}</small>${btn('zoom:role','查看原角色','quiet')}</div>
 <div class="flex wrap">${btn('uploadRole','上传角色形象','primary')}${v.added?btn('removeRole','移除角色','quiet'):''}</div>
 <div id="artNote">${artNote(v)}</div>
 <div class="pairInput"><label>基础造型<select data-field="model">${opts(models,v.model)}</select></label>
 <label>造型细节<select data-field="detail">${opts(detail[v.model],v.detail)}</select></label></div>
 ${field('角色名','name',v.name,40)}
 <div class="flex"><label class="grow">全片尺寸<input data-field="scale" type="range" min="60" max="155" value="${v.scale}"></label><span id="percent" class="mono">${v.scale}%</span></div>
 ${field('造型与动作要求','notes',v.notes,500,3)}</section>
  <section class="examples"><div class="row"><div><small>场景示例　/　${active().unitId}</small><h2>${esc(active().title)}</h2></div>${btn('goto','检查本镜')}</div>
 ${livePair(active())}<div class="info">${esc(active().adapt)}</div>
 <div class="row"><h2>全部关联镜头 · ${items.length}</h2>${btn('area:palette','调整配色','quiet')}</div>
 <div class="chips">${chips(items)}</div></section></div></article>`;
}
function artNote(v){
 if(v.model!=='custom')return '';
 return `<div class="inks">${v.art.colors.slice(0,8).map(c=>`<i style="background:${c}" title="${c}"></i>`).join('')}<small>形象自带配色</small></div>
 <small>${esc(v.art.description)} 静态形象沿用位置、角度与尺寸，肢体姿势固定。</small>`;
}
function paletteView(){
 const s=active(),subs=Object.entries(colorLabels).map(([k,t],i)=>{
   const raw=doc.sourceColors[i],f=esc(doc.palette[k]);
   return `<div class="swatch"><span>${t}</span>${raw?`<i title="${raw}" style="background:${raw}"></i>`:'<span class="dash">＋</span>'}<small>→</small>
   <input aria-label="${t}取色" type="color" data-color="${k}" value="${f}"><input aria-label="${t}色号" data-hex="${k}" class="hex" value="${f.toUpperCase()}" maxlength="7"></div>`;
 });
 const samples=doc.shots.filter(s=>Object.keys(s.roles).length||['rings','credits','symbols'].includes(s.stage));
 return `<article class="spread"><div class="headrow"><div><small>原片六色取样　/　角色独立配色</small><h1>全片配色</h1></div>
 <div class="flex wrap">${['原片底色',...Object.keys(themes)].map(t=>btn('theme:'+t,t,'secondary')).join('')}</div></div>
 <div class="colorGrid"><section class="editor"><div class="row"><b>场景与道具</b><small>原色 → 提案</small></div>${subs.slice(0,6).join('')}<div class="row border"><b>人物与小鲸鱼</b><small>独立颜色</small></div>${subs.slice(6).join('')}</section>
 <section class="examples"><div class="row"><h2>${s.unitId}　${esc(s.title)}</h2>${btn('goto','检查本镜')}</div>${livePair(s)}
 <div id="otherLooks"></div><h2>换一镜检查</h2><div class="chips">${chips(samples)}</div></section></div></article>`;
}
function summary(){
 const n=pending().length;
 const src=doc.source;
 return `<article class="spread summary"><div class="headrow"><div><small>${esc(doc.credit)}</small><h1>${esc(doc.title)}　/　改编确认单</h1></div><span class="badge gold">${approvals()===3?'三项已确认':'待确认 '+(3-approvals())+' 项'}</span></div>
 <div class="overview"><div class="sheet">${sketch.sheet(doc)}</div><div>
 <p>${doc.shots.length} 条分镜与动作记录　·　${src.frames} 帧　·　${(src.frames/src.fps).toFixed(2)} 秒画面</p>
 <small>时间码为分、秒、帧，结束帧不计入本镜。图稿为静态构图示意，原片不会被覆盖。</small>
 ${Object.keys(doc.approved).map(k=>`<section class="check"><div class="row"><h2>${areas[k]}</h2><span class="${doc.approved[k]?'good':'gold'}">${doc.approved[k]?'已确认 · '+new Date(doc.approved[k]).toLocaleString('zh-CN'):'待确认'}</span></div>
 <p>${k==='shots'?n?'还有 '+n+' 条待改':'含切镜、连续动作与图形变换':k==='cast'?codes().map(id=>esc(doc.cast[id].source)+' → '+esc(doc.cast[id].name)).join('　'):'6 种场景色与 6 种角色色'}</p>
 <div class="flex">${btn('area:'+k,'返回检查')+(n&&k==='shots'?btn('flags','查看待改'):btn('approve:'+k,doc.approved[k]?'撤回确认':'确认'+areas[k],doc.approved[k]?'secondary':'primary'))}</div></section>`).join('')}
 </div></div><div class="exports"><div><h2>导出当前方案</h2><small>分镜稿和 JSON 都带有当前确认状态。修改已确认的项目后，需要重新确认该项。</small></div><div class="flex wrap">
 <a href="/plan.md" download class="secondary">分镜稿 MD</a><a href="/plan.json" download class="secondary">完整方案 JSON</a>${btn('sheet','角色色卡 SVG')}</div></div></article>`;
}
function refreshArt(){
 if($('#design'))$('#design').innerHTML=sketch.frame(doc,active());
 if($('#hero'))$('#hero').innerHTML=sketch.portrait(doc,key,pose==='silhouette'?'stand':pose,pose==='silhouette');
 if($('#percent'))$('#percent').textContent=doc.cast[key].scale+'%';
 if($('#otherLooks')){
  const extra=[...new Set([doc.shots.find(s=>s.stage==='return'&&s.props.length),doc.shots.find(s=>s.stage==='roll'),doc.shots.find(s=>s.stage==='rings'),...doc.shots])].filter(s=>s&&s!==active()).slice(0,3);
  $('#otherLooks').innerHTML=extra.map(s=>btn('example:'+doc.shots.indexOf(s),sketch.frame(doc,s)+'<small>'+esc(s.title)+'</small>','miniature')).join('');
 }
}
function draw(retain=false){
 const opened=$('#fine')?.open,top=$('#list')?.scrollTop||0,scroll=$('#work,.spread')?.scrollTop||0;
 frame=active().ref;
 header();$('#layout').className=area;
 $('#layout').innerHTML=area==='shots'?shotView():area==='cast'?castView():area==='palette'?paletteView():summary();
 if($('#list'))$('#list').scrollTop=top;
 if(retain&&$('#fine'))$('#fine').open=opened;
 if(retain)$('#work,.spread').scrollTop=scroll;
 list(!retain);
 if(area==='cast'||area==='palette')refreshArt();
 footer();
}
function go(dest,retain=false){
 area=dest;
 if(area==='cast'&&!(key in active().roles)){
   const both=doc.shots.findIndex(s=>key in s.roles&&Object.keys(s.roles).length>1);
   const hit=doc.shots.findIndex(s=>key in s.roles);
   if(hit>=0)idx=both<0?hit:both;
 }
 old=clone(current());draw(retain);
 history.replaceState(null,'','#'+area+'/'+active().unitId+'/'+key);
}
function seek(n){
 frame=Math.max(active().start,Math.min(active().end-1,n));
 $('#frame').value=frame;
 $('#frameLabel').textContent='F'+pad(frame,4);
 $('#rawFrame img').src='/source/'+frame+'.jpg';
 $('[data-cmd="step:-1"]').disabled=frame===active().start;
 $('[data-cmd="step:1"]').disabled=frame===active().end-1;
 $('[data-cmd="setFrame"]').disabled=frame===active().ref;
}
function changeField(el){
 const attr=el.dataset.field,k=el.dataset.color||el.dataset.hex;
 if(attr){
   current()[attr]=el.type==='checkbox'?el.checked:['range','number'].includes(el.type)?Number(el.value):el.value;
   if(attr==='model'){
     current().detail=Object.keys(detail[el.value])[0];
     const pick=$('[data-field="detail"]');pick.innerHTML=opts(detail[el.value],current().detail);
     pose='stand';$('#pose').innerHTML=opts(portraitPoses(current()),pose);
     $('#artNote').innerHTML=artNote(current());
     msg('已切换造型，原有文字要求保留，请一并核对。');
   }
 }else if(el.dataset.param){
   const first=active().roles[el.dataset.role],i=Number(el.dataset.copy);
   (i?first.copies[i-1]:first)[el.dataset.param]=el.type==='number'?Number(el.value):el.value;
 }else if(el.dataset.show){
   const id=el.dataset.show;
   if(el.checked)active().roles[id]=clone(old.roles[id]||{x:250+(Object.keys(active().roles).length%3)*180,y:274,size:doc.cast[id].model==='whale'?159:240,turn:0,pose:'stand'});
   else delete active().roles[id];
   $('#placement').innerHTML=placement(active());
 }else if(k){
   if(!/^#[a-f0-9]{6}$/i.test(el.value))return;
   doc.palette[k]=el.value.toLowerCase();
   $('[data-color="'+k+'"]').value=doc.palette[k];
   $('[data-hex="'+k+'"]').value=el.value.toUpperCase();
 }else return;
 refreshArt();footer();
}

async function handle(cmd){
 if(busy)return;
 const [what,arg]=cmd.split(':');
 const d=$('#panel');
 if(what==='close')return d.close();
 if(what==='grid'){
   if(!await save())return;
   const rows=doc.shots.filter(eligible);
   if(!rows.length)return msg('当前没有匹配的记录，请更换筛选条件。');
   d.className='gridPanel';
   d.innerHTML=`<div class="row"><div><h2>对照总览 · ${rows.length} 条</h2><small>左为原片，右为静态构图。选中可进入该镜。</small></div>${btn('close','关闭')}</div>
    <div class="contact">${rows.map(s=>btn('shot:'+doc.shots.indexOf(s),
    `<span>${pic(s.ref,s.title,true)}${sketch.frame(doc,s)}</span><small>${s.flag?'★ ':''}${s.unitId}　${esc(s.title)}　·　${tc(s.start)}</small>`,
    'contactItem '+(s===active()?'selected':''))).join('')}</div>`;
   d.showModal();d.scrollTop=0;return;
 }
 if(what==='zoom'){
  d.className='';
  const origin=arg==='role'?doc.cast[key].ref:frame;
  d.innerHTML=`<div class="row"><h2>${arg==='role'?esc(doc.cast[key].source):active().unitId}　${arg==='design'?'换角构图':'原片 F'+origin}</h2>${btn('close','关闭')}</div>`+
   (arg==='design'?sketch.frame(doc,active()):pic(origin));
  d.showModal();return;
 }
 if(what==='step')return seek(frame+Number(arg));
 if(what==='resetFrame')return seek(active().ref);
 if(what==='setFrame'){active().ref=frame;$('#sampleRef').textContent='静态示意 · F'+pad(frame,4);seek(frame);footer();return;}
 if(what==='theme'){
   if(arg==='原片底色')doc.sourceColors.forEach((v,i)=>doc.palette[Object.keys(colorLabels)[i]]=v);
   else themes[arg].split(' ').forEach((v,i)=>doc.palette[Object.keys(colorLabels)[i]]='#'+v);
   draw(true);return;
 }
 if(what==='undo'){
   const v=current();for(const k of Object.keys(v))delete v[k];
   Object.assign(v,clone(old));draw(true);return;
 }
 if(what==='move'||what==='shot'){
   let j=what==='shot'?Number(arg):idx+Number(arg);
   if(what==='move')while(doc.shots[j]&&!eligible(doc.shots[j]))j+=Number(arg);
   if(!doc.shots[j])return msg('已到当前筛选范围的边界。');
   if(!await save())return;
   if(d.open)d.close();
   idx=j;go('shots');return;
 }
 if(!await save())return;
 if(what==='addRole'||what==='uploadRole')return wardrobe.open(what==='addRole');
 if(what==='removeRole'&&doc.cast[key].added){
   if(!confirm(`移除「${doc.cast[key].name}」及其全部出场？已替换的配角会恢复。`))return;
   if(await request({action:'remove',area:'cast',id:key})){
     sketch.release(doc);section=filter=query='';pose='stand';go('shots');msg('已移除角色并还原原片配角');
   }
   return;
 }
 if(what==='save')return draw(true);
 if(what==='sheet')return download(doc.title+' 角色与配色.svg',svgData(sketch.sheet(doc)));
 if(what==='svg')return download(active().unitId+' '+active().title+'.svg',svgData(sketch.frame(doc,active())));
 if(what==='png')return exportPNG(active().unitId+' '+active().title,sketch.frame(doc,active()));
 if(what==='approve'){
   const ok=doc.approved[arg];
   if(!ok&&arg==='shots'&&pending().length){msg('还有 '+pending().length+' 条待改，请先核对。');return handle('flags');}
   if(!confirm(ok?'撤回「'+areas[arg]+'」的确认记录？':(arg==='shots'?'确认整份分镜稿（'+doc.shots.length+' 条）':'确认当前「'+areas[arg]+'」方案')+'？只记录本次选择，不会生成视频。'))return;
   if(await request({action:ok?'reopen':'confirm',area:arg})){
     go(approvals()===3?'summary':area,true);msg(areas[arg]+(ok?'已撤回确认':'已确认'));
   }
   return;
 }
 if(what==='flags'){section='';query='';filter='flag';idx=doc.shots.findIndex(s=>s.flag);return go('shots');}
 if(what==='role'){key=arg;pose='stand';return go('cast');}
 if(what==='example'){idx=Number(arg);return go(area,true);}
 if(what==='goto'){section='';query='';filter='';return go('shots');}
 if(what==='area')go(arg);
}
document.addEventListener('click',e=>{const b=e.target.closest('button[data-cmd]');if(b)handle(b.dataset.cmd).catch(ex=>msg(ex.message));});
$('#panel').addEventListener('close',()=>{if(!$('#panel').open)$('#panel').replaceChildren()});
document.addEventListener('input',e=>{
 const t=e.target;
 if(t.id==='frame'){seek(Number(t.value));return;}
 if(t.id==='query'){query=t.value;list();return;}
 if(t.id==='filter'){filter=t.value;list();return;}
 if(t.id==='section'){section=t.value;list();return;}
 if(t.id==='pose'){pose=t.value;refreshArt();return;}
 changeField(t);
});
document.addEventListener('change',e=>{
 const t=e.target;
 if(t.dataset.hex&&!/^#[a-f0-9]{6}$/i.test(t.value)){
   t.value=doc.palette[t.dataset.hex];msg('请输入 # 加六位色号');
 }
});
document.addEventListener('keydown',e=>{
 if(e.target.matches('textarea,input,select')||$('#panel').open||$('#wardrobe').open||area!=='shots')return;
 if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();handle('move:'+(e.key==='ArrowLeft'?-1:1));}
});
window.addEventListener('beforeunload',e=>{
 if(doc&&(busy||modified())){e.preventDefault();e.returnValue='';}
});
function openLocation(){
 const [first,shot,role]=location.hash.slice(1).split('/');
 idx=Math.max(0,doc.shots.findIndex(s=>s.unitId===(shot||doc.focus)));
 key=codes().includes(role)?role:codes()[0];
 section=filter=query='';pose='stand';
 go(first==='upload'?'cast':Object.hasOwn(areas,first)?first:'shots');
 if(first==='add'||first==='upload')wardrobe.open(first==='add');
}
window.addEventListener('hashchange',async()=>{
 if(doc&&!busy&&!$('#wardrobe').open&&await save())openLocation();
});
async function start(){
 doc=await (await fetch('/api/state')).json();
 document.title='片场 · '+doc.title+' · 改编确认';
 openLocation();
}
start().catch(e=>$('#layout').textContent='无法读取分镜　'+e.message);
