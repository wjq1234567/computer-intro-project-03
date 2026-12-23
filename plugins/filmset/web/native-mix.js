'use strict';
// Preview the same sample-indexed stems and gain envelope used for export.
// Only two short blocks are prefetched. Switching songs changes a gain, not the clock.
window.mixUI=(()=>{
  const lanes=['music','voice','fx'],names=['背景音乐','人声配音','合成音效'];
  const colors=['#ffc26d','#76d7c5','#b69af1'];
  const amp=db=>10**(db/20);
  const decibel=x=>(x>0?'+':'')+x+' dB';
  const get=k=>{try{return JSON.parse(localStorage.getItem(k));}catch{return null;}};
  const put=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v));}catch{}};
  const action=(id,name,cls='')=>`<button type="button" class="${cls}" data-mix="${id}">${name}</button>`;
  let session,entry,cutKey,position=0,span=60,transfer,selection;
  const uploadLabel=()=>action('upload',icon('plus',15)+'上传自己的背景音频','mixUpload');
  const fileHint='支持 MP3、WAV、M4A、AAC、FLAC、OGG、WebM · 1 秒至 30 分钟，最大 256 MB。仅保存到本机当前工程。';
  const loopIndex=(song,n)=>n<song.samples?n:(song.loopStart||0)+(n-song.samples)%(song.samples-(song.loopStart||0));
  async function uploaded(job){
    const cfg=state.mixing,cut=cfg?.cuts?.find(c=>c.key===job.cut);
    if(!cut||!cfg.tracks.some(t=>t.id===job.track)){render();return;}
    const key='filmset.mix.'+cut.key;
    const remembered=get(key)||cfg.defaults;
    selection={key:cut.key,track:job.track};
    put(key,{...remembered,track:job.track,muted:(remembered.muted||[]).filter(k=>k!=='music')});
    if(tab!=='mix')return;
    render();
    if(!cut.ready&&cutKey===cut.key){
      await run('mix-prepare',{source:cut.source,key:cut.key,draft:state.voiceDraft.token});
    }
  }
  function attachUploader(cfg,cut,area,pause){
    const input=$('#mixFile'),btn=area.querySelector('[data-mix="upload"]');
    if(!cfg.uploadLimit){btn.hidden=true;return;}
    btn.title=fileHint;
    btn.onclick=()=>{if(transfer){transfer.abort();return;}pause();input.click();};
    function start(files){
      if(!files.length)return;
      if(transfer||lastJob?.phase==='running')return toast('请先等待当前任务完成',true);
      if(files.length!==1)return toast('请一次上传一首配乐',true);
      const file=files[0];
      if(!file.size||file.size>cfg.uploadLimit)return toast('请选择非空且不超过 256 MB 的背景音频',true);
      pause();
      const request=transfer=new XMLHttpRequest();
      request.open('POST','/api/music-upload');
      request.responseType='json';
      request.setRequestHeader('X-Filmset',state.nonce);
      request.setRequestHeader('X-Filmset-Rev',String(state.rev));
      request.setRequestHeader('X-Filmset-Cut',cut.key);
      request.setRequestHeader('X-Music-Name',encodeURIComponent([...file.name].slice(0,255).join('')));
      request.setRequestHeader('Content-Type','application/octet-stream');
      const label=msg=>{const el=$('[data-mix="upload"]');if(el){el.textContent=msg;el.title='点击取消本次上传';}};
      label('上传中 · 取消');
      request.upload.onprogress=e=>{if(e.lengthComputable)label('上传 '+Math.floor(e.loaded*100/e.total)+'% · 取消');};
      request.onload=()=>{
        if(request.status!==200||!request.response?.job){
          toast(request.response?.error||'上传失败，请刷新片场后重试',true);return;
        }
        progress(request.response.job);
      };
      request.onerror=()=>toast('上传中断，请检查本机服务并重试',true);
      request.onabort=()=>toast('已取消上传');
      request.onloadend=()=>{
        transfer=null;
        const el=$('[data-mix="upload"]');
        if(el){el.innerHTML=icon('plus',15)+'上传自己的背景音频';el.title=fileHint;}
      };
      request.send(file);
    }
    input.onchange=()=>{const files=[...input.files];input.value='';start(files);};
    area.ondragover=e=>{
      if(!e.dataTransfer.types.includes('Files'))return;
      e.preventDefault();e.dataTransfer.dropEffect='copy';area.classList.add('mixDrop');
    };
    area.ondragleave=e=>{if(!area.contains(e.relatedTarget))area.classList.remove('mixDrop');};
    area.ondrop=e=>{e.preventDefault();area.classList.remove('mixDrop');start(e.dataTransfer.files);};
  }
  function enter(n,f){entry={n,f};}
  function close(){session?.destroy();session=null;}
  function show(){
    const cfg=state.mixing;
    if(!cfg||cfg.error){
      main.innerHTML=`<div class="empty">${esc(cfg?.error||'当前工程还没有可用的独立音轨')}</div>`;return;
    }
    const cut=cfg.cuts.find(c=>c.key===cutKey)||cfg.cuts.find(c=>c.source==='draft'&&c.ready)||cfg.cuts[0];
    cutKey=cut.key;
    const opts=cfg.cuts.map(c=>`<option value="${c.key}" ${c===cut?'selected':''}>${c.source==='draft'?
      ['含配音草稿',state.voiceDraft.count?state.voiceDraft.count+' 句重配':'',state.voiceDraft.pauseCount?state.voiceDraft.pauseCount+' 处停顿':''].filter(Boolean).join(' · '):'当前剪辑'}</option>`).join('');
    main.innerHTML=`<div id="mixDesk">
      <input id="mixFile" type="file" hidden aria-label="选择背景音频" accept=".wav,.mp3,.m4a,.aac,.flac,.ogg,.oga,.opus,.webm,audio/*">
      <div class="mixTop"><div class="mixHeading"><h1>三轨混音</h1>
        <select id="mixCut" aria-label="混音时间轴">${opts}</select><small id="mixCutTime">${tc(cut.total,true)}</small>
      </div><div class="mixOutputs" id="mixOutputs"></div></div>
      <div id="mixBody" class="empty">正在读取分轨波形…</div>
    </div>`;
    $('#mixCut').onchange=e=>{
      // Pauses and re-recordings move later shots. Keep the same sentence in view.
      if(session?.anchor)entry=session.anchor();
      cutKey=e.target.value;render();
    };
    const body=$('#mixBody');
    const request={source:cut.source,key:cut.key,draft:state.voiceDraft.token};
    if(!cut.ready){
      body.innerHTML=`<h2>准备${cut.source==='draft'?'含配音草稿的':'当前剪辑的'}三条音轨</h2>
      <p>按这一版的画面和停顿生成波形与避让曲线。不会采纳草稿，也不会替换当前剪辑。</p>
      <div class="mixFirstActions">${action('prepare','准备混音','primary')}${uploadLabel()}</div>
      <small>也可直接拖入配乐，上传后自动准备混音。${fileHint}</small>`;
      body.querySelector('[data-mix="prepare"]').onclick=()=>run('mix-prepare',request).catch(err=>toast(err.message,true));
      attachUploader(cfg,cut,body,()=>{});
      return;
    }
    const prefix='/mix/'+cut.key+'/';
    const controller=new AbortController();
    session={destroy:()=>controller.abort()};
    fetch(prefix+'grid.json',{signal:controller.signal}).then(r=>{
      if(!r.ok)throw Error('混音素材未找到，请刷新片场');
      return r.json();
    }).then(grid=>{
      if(!controller.signal.aborted){
        if(grid.key!==cut.key||grid.rate!==48000)throw Error('音轨版本不一致，请刷新片场');
        if(entry){
          const row=grid.shots.find(s=>s.n===entry.n)||grid.shots[0];
          const cue=entry.cue&&grid.cues.find(c=>c.n===entry.n&&c.k===entry.cue.k);
          const t=cue?cue.a+(cue.b-cue.a)*entry.cue.fraction:row.start+entry.f/30;
          position=clamp(t,row.start,row.end-1/30);entry=null;
        }
        session=desk(cfg,cut,grid,request,body,prefix);
      }
    }).catch(err=>{if(!controller.signal.aborted)body.textContent='无法载入混音台。'+err.message;});
  }

  function desk(cfg,cut,grid,request,body,prefix){
    const tracks=cfg.tracks,rate=grid.rate,seconds=grid.samples/rate;
    const key='filmset.mix.'+cut.key,settings={...cfg.defaults,muted:[]};
    const saved=get(key);
    if(saved&&['none',...tracks.map(t=>t.id)].includes(saved.track)&&Array.isArray(saved.muted)){
      settings.track=saved.track;settings.muted=saved.muted.filter(k=>lanes.includes(k));
      for(const k of [...lanes,'duck']){
        const min=k==='duck'?0:k==='music'?-42:-36,max=k==='duck'?12:k==='music'?0:6;
        if(Number.isInteger(saved[k])&&saved[k]>=min&&saved[k]<=max)settings[k]=saved[k];
      }
    }
    if(selection?.key===cut.key){
      if(tracks.some(t=>t.id===selection.track))settings.track=selection.track;
      settings.muted=settings.muted.filter(k=>k!=='music');selection=null;
    }
    position=clamp(position,0,seconds);
    const url=row=>prefix+row.id+'.mp4';
    const repair=grid.repairs.length;
    const zooms=[15,30,60,120,300,600].filter(v=>v<seconds-.2).concat(seconds);
    span=zooms.find(s=>s>=span)||seconds;
    const choices=tracks.map((t,i)=>`<div class="mixChoice${t.uploaded?' own':''}">
      <button data-track="${esc(t.id)}" aria-pressed="false" title="${esc(t.title)}">
      <b>${t.uploaded?icon('sound',16):String.fromCharCode(65+i)}</b>
      <span><strong>${esc(t.title)}</strong><small>${t.uploaded?(t.samples<grid.samples?'本地上传 · 自动循环':'本地上传 · 随片淡出'):esc(t.style)}</small></span>
      <canvas data-song="${esc(t.id)}" aria-hidden="true"></canvas>
      <time>${tc(t.seconds)}</time><i aria-hidden="true">${icon('check',14)}</i></button>
      ${t.uploaded?`<button class="mixRemove" data-remove-music="${esc(t.id)}" title="从工程移除" aria-label="移除配乐 ${esc(t.title)}">${icon('close',15)}</button>`:''}</div>`).join('');
    const controls=lanes.map((k,i)=>`<div class="mixStrip" style="--lane:${colors[i]}">
      <div><strong>${names[i]}</strong><button data-mute="${k}" aria-label="静音${names[i]}">静音</button>
      <button data-solo="${k}" aria-label="独听${names[i]}" title="只影响试听，导出仍按三轨静音和音量设置混合">独听</button></div>
      <label><input type="range" data-gain="${k}" aria-label="${names[i]}音量" min="${k==='music'?-42:-36}" max="${k==='music'?0:6}" step="1">
      <output id="db-${k}"></output></label>
    </div>`).join('');
    const options=grid.shots.map(s=>`<option value="${s.n}">${esc(s.code)}　${esc(s.title)}</option>`).join('');
    $('#mixOutputs').innerHTML=`${action('reset','恢复默认')}${action('credit','曲源与署名')}
      ${action('files','已导出 · '+cut.exports.length)}<span id="mixDownload"></span>`;
    body.className='';
    body.innerHTML=`<div class="mixTopRow">
      <div class="mixPicture"><video id="mixVideo" playsinline muted preload="auto" src="${prefix}picture.mp4"
        aria-label="画面预览，点击播放或暂停"></video>
        <div id="mixVideoState" role="status" hidden></div>
        <button data-mix="fullscreen" aria-label="全屏预览" title="全屏预览">${icon('full')}</button></div>
      <section class="mixShelf">
        <div class="mixShelfHead"><h2>背景音乐</h2>${uploadLabel()}<button type="button" data-track="none" id="mixNone">无配乐</button></div>
        <div class="mixSongs">${choices||`<div class="mixNoSongs"><strong>把背景音频拖到这里</strong><span>${fileHint}</span></div>`}</div>
        <div class="duckBar">
          <div><label><input type="checkbox" id="mixAuto">人声避让</label>
          <span id="duckLive"></span></div>
          <label class="duckSlider">压低<input id="mixDuck" aria-label="人声避让幅度" type="range" min="1" max="12">
          <output id="duckDb"></output></label>
        </div>
      </section>
    </div>
    <div class="mixTransport">
      <div class="mixTransportLeft">
        <button data-mix="back" aria-label="后退 5 秒" title="后退 5 秒">${icon('back',15)}5</button>
        <button id="mixPlay" data-mix="play" aria-label="播放">${icon('play',17)}</button>
        <button data-mix="forward" aria-label="前进 5 秒" title="前进 5 秒">5${icon('forward',15)}</button>
        <time><b id="mixClock"></b><span> / ${tc(seconds)}</span></time>
      </div>
      <select id="mixJump" aria-label="跳转到镜头">${options}</select>
      ${repair?`<button data-mix="repair" class="repairJump" title="跳到下一处处理点前 0.8 秒，检查修复人声">喷麦修复 · ${repair} 处 ${icon('next',13)}</button>`:''}
      <div class="mixZoom">${action('zoomOut','−')}<button data-mix="wide" title="切换全片或一分钟视野"></button>${action('zoomIn','＋')}</div>
    </div>
    <section class="mixTrackGrid">
      <div class="mixHeaders"><div class="mixRulerLabel">轨道 <small>音量 · dB</small></div>${controls}</div>
      <div id="mixTrackArea"><canvas id="mixWaves" aria-label="拖动播放头定位三条同步音轨" role="slider" tabindex="0" aria-valuemin="0" aria-valuemax="${seconds}"></canvas>
      <div id="mixHead"></div><time id="mixHover" hidden></time></div>
    </section>
    <div class="mixFooter">
      <span id="mixHint"></span>
      <input type="range" id="mixPosition" min="0" max="${seconds}" step="0.01" aria-label="全片定位">
      <a href="${prefix}captions.srt" download>导出字幕</a>
    </div>`;
    const video=$('#mixVideo'),clock=$('#mixClock'),head=$('#mixHead'),waves=$('#mixWaves'),jump=$('#mixJump');
    const controller=new AbortController();
    let solo='',viewStart=0,dragging=false,resume=false,repairAt=-1,frameId=0,dead=false,lastShot=-1;
    let lastDepth=settings.duck||cfg.defaults.duck;
    const effectiveDuck=()=>settings.track==='none'||settings.muted.includes('music')||settings.muted.includes('voice')?0:settings.duck;
    const duckCell=i=>grid.duck[Math.min(grid.duck.length-1,i)]/255;
    const duckAt=t=>duckCell(Math.floor(t*rate/grid.step+1e-8));
    function fade(t){
      const v=Math.min(1,t/Math.min(2.8,seconds*.25),(seconds-t)/Math.min(5,seconds*.25));
      return Math.sin(Math.PI*.5*v)**2;
    }
    function audible(k){return solo?solo===k:!settings.muted.includes(k);}
    function mixGain(t){
      // Use the exact same two grid points as the offline export, including
      // a partial first cell on seek and a partial last cell at the fade-out.
      const step=grid.step/rate,i=Math.floor(t/step+1e-8),depth=effectiveDuck();
      const start=i*step,end=Math.min(seconds,(i+1)*step);
      const a=fade(start)*amp(-depth*duckCell(i));
      if(t<=start+1e-9||end<=start)return a;
      const b=fade(end)*amp(-depth*duckCell(i+1));
      return a+(b-a)*Math.min(1,(t-start)/(end-start));
    }
    function gainFor(id){
      const k=lanes.includes(id)?id:'music';
      if(k==='music'&&id!==settings.track||!audible(k))return 0;
      return amp(settings[k]);
    }
    function match(row){
      const b=row.settings,muted=settings.muted;
      const none=muted.includes('music')||settings.track==='none';
      if(b.track!==(none?'none':settings.track))return false;
      if(!none&&(b.music!==settings.music||b.duck!==settings.duck))return false;
      return ['voice','fx'].every(k=>b[k]===settings[k]&&b.muted.includes(k)===muted.includes(k));
    }
    function setButtons(){
      const matchFile=cut.exports.find(match);
      const silent=settings.muted.includes('voice')&&settings.muted.includes('fx')&&(settings.muted.includes('music')||settings.track==='none');
      $('#mixDownload').innerHTML=matchFile?`<a class="primary" href="${url(matchFile)}" download>${icon('download',15)}下载成片</a>`:
        `<button data-mix="export" class="primary" ${silent?'disabled':''}>导出混音</button>`;
      $('#mixHint').textContent=silent?'所有轨道都已关闭':solo?'独听仅用于监听，导出遵循各轨音量和静音设置':
        settings.track==='none'||!effectiveDuck()?'点击波形定位 · 空格播放或暂停':'音乐轨上的金线表示避让后的音量';
    }
    function apply(){
      put(key,settings);
      for(const b of $$('#mixDesk [data-track]'))b.setAttribute('aria-pressed',b.dataset.track===settings.track);
      for(const b of $$('#mixDesk [data-mute]'))b.setAttribute('aria-pressed',settings.muted.includes(b.dataset.mute));
      for(const b of $$('#mixDesk [data-solo]'))b.setAttribute('aria-pressed',b.dataset.solo===solo);
      for(const b of $$('#mixDesk [data-gain]')){
        const k=b.dataset.gain;
        b.value=settings[k];$('#db-'+k).textContent=decibel(settings[k]);
      }
      const noMusic=settings.track==='none';
      for(const b of $$('#mixDesk [data-gain="music"],#mixDesk [data-mute="music"],#mixDesk [data-solo="music"]'))b.disabled=noMusic;
      $('#mixAuto').disabled=noMusic;
      $('#mixAuto').checked=!!settings.duck;
      $('#mixDuck').value=settings.duck||lastDepth;
      $('#mixDuck').disabled=noMusic||!settings.duck;
      $('#duckDb').textContent=settings.duck?settings.duck+' dB':'关';
      setButtons();engine.update();draw();display();
    }

    // AudioContext is the clock. Preload the small preset list, but only read
    // a project's imported songs when selected. Hot switches keep the clock.
    function transport(){
      let ctx,master,duckBus,zero=0,epoch=0,playing=false,buffering=false,lastIndex=0,timer,tail=0;
      const nodes=new Set(),strips=new Map(),buffers=new Map(),piece=rate*6;
      const stems=[{id:'voice',ch:1},{id:'fx',ch:2},...tracks.map(t=>({...t,ch:2}))];
      const busy=$('#mixVideoState');
      const time=()=>playing?clamp(ctx.currentTime-zero,0,seconds):position;
      function status(){
        const active=playing||buffering;
        const button=$('#mixPlay');
        button.innerHTML=icon(active?'pause':'play',17);
        button.setAttribute('aria-label',active?'暂停':'播放');
        busy.textContent=buffering?'同步音轨…':'';
        busy.hidden=!buffering;
      }
      function create(){
        ctx=new AudioContext({sampleRate:rate,latencyHint:'interactive'});
        master=ctx.createGain();
        master.connect(ctx.destination);
        duckBus=ctx.createGain();duckBus.connect(master);
        for(const s of stems){
          const channel=ctx.createGain();
          channel.connect(s.ch===1||s.id==='fx'?master:duckBus);
          channel.gain.value=gainFor(s.id);
          strips.set(s.id,channel);
        }
      }
      function curve(start,end,reset){
        const gain=duckBus.gain;
        const at=Math.max(ctx.currentTime,zero+start);
        if(reset)gain.cancelScheduledValues(ctx.currentTime);
        const actual=clamp(at-zero,0,seconds);
        gain.setValueAtTime(mixGain(actual),at);
        const i=Math.floor(actual*rate/grid.step)+1;
        for(let j=i;j*grid.step/rate<end;j++){
          const t=j*grid.step/rate;
          gain.linearRampToValueAtTime(mixGain(t),zero+t);
        }
        if(zero+end>at)gain.linearRampToValueAtTime(mixGain(end),zero+end);
      }
      function update(){
        if(!ctx)return;
        for(const [k,g] of strips){
          g.gain.setTargetAtTime(gainFor(k),ctx.currentTime,.012);
        }
        if(playing){
          curve(time(),tail,true);
          for(const [i,rec] of buffers)if(rec.scheduled===epoch)queueMusic(i,rec);
        }
      }
      async function readStem(s,first,total,signal){
        const out=ctx.createBuffer(s.ch,total,rate);
        const channels=Array.from({length:s.ch},(_,i)=>out.getChannelData(i));
        let filled=0;
        while(filled<total){
          const index=s.samples?loopIndex(s,first+filled):first+filled;
          const count=Math.min(total-filled,(s.samples||grid.samples)-index);
          const a=index*s.ch*4,b=a+count*s.ch*4;
          const r=await fetch(prefix+s.id+'.f32',{headers:{Range:`bytes=${a}-${b-1}`},signal});
          if(r.status!==206)throw Error('分轨未就绪，请重新打开混音台');
          const values=new Float32Array(await r.arrayBuffer());
          if(values.length!==count*s.ch)throw Error('音轨读取不完整，请重试');
          if(s.ch===1)channels[0].set(values,filled);
          else for(let j=0;j<count;j++){
            channels[0][j+filled]=values[2*j];channels[1][j+filled]=values[2*j+1];
          }
          filled+=count;
        }
        return {id:s.id,buffer:out};
      }
      function pendingMusic(i,rec){
        const song=stems.find(t=>t.uploaded&&t.id===settings.track);
        if(!song)return null;
        if(!rec.music.has(song.id)){
          const first=i*piece,total=Math.min(piece,grid.samples-first);
          const promise=readStem(song,first,total,rec.abort.signal);
          rec.music.set(song.id,promise);
          promise.catch(()=>rec.music.delete(song.id));
        }
        return rec.music.get(song.id);
      }
      function queueMusic(i,rec){
        const token=epoch,promise=pendingMusic(i,rec);
        if(!promise||rec.queued.has(promise))return;
        rec.queued.add(promise);
        promise.then(item=>{
          if(dead||token!==epoch||rec.abort.signal.aborted)return;
          const first=i*piece/rate,when=Math.max(zero+first,ctx.currentTime);
          const offset=Math.max(0,when-zero-first);
          if(offset<item.buffer.duration)startSource(item,when,offset);
        }).catch(e=>{if(!rec.abort.signal.aborted)fail(e,token);});
      }
      function block(i){
        const first=i*piece;
        if(first>=grid.samples)return Promise.resolve([]);
        if(!buffers.has(i)){
          const abort=new AbortController();
          const total=Math.min(piece,grid.samples-first);
          const promise=Promise.all(stems.filter(s=>!s.uploaded).map(s=>readStem(s,first,total,abort.signal)));
          const rec={abort,promise,music:new Map()};
          buffers.set(i,rec);
          promise.catch(()=>{if(buffers.get(i)===rec)buffers.delete(i);});
        }
        const rec=buffers.get(i);
        return Promise.all([rec.promise,pendingMusic(i,rec)]).then(([list])=>list);
      }
      function prune(i){
        for(const [j,rec] of buffers)if(j<i||j>i+2){
          rec.abort.abort();buffers.delete(j);
        }
      }
      function startSource(item,when,offset){
        const source=ctx.createBufferSource();
        source.buffer=item.buffer;source.connect(strips.get(item.id));
        nodes.add(source);
        source.onended=()=>{nodes.delete(source);source.disconnect();};
        source.start(when,offset);
      }
      function schedule(list,i,offset){
        if(!list.length)return;
        const start=i*piece/rate+offset;
        for(const item of list)startSource(item,zero+start,offset);
        const rec=buffers.get(i);
        rec.scheduled=epoch;rec.queued=new Set();queueMusic(i,rec);
        tail=(i*piece+list[0].buffer.length)/rate;
        curve(start,tail,offset!==0);
      }
      function pause(){
        epoch++;
        if(playing)position=time();
        playing=false;buffering=false;
        clearInterval(timer);cancelAnimationFrame(frameId);
        for(const src of nodes){src.stop();src.disconnect();}
        nodes.clear();
        if(ctx)duckBus.gain.cancelScheduledValues(ctx.currentTime);
        video.pause();status();
      }
      function fail(e,token){
        if(dead||token!==epoch)return;
        pause();toast(e.message||'分轨播放失败',true);
      }
      function fill(token){
        if(token!==epoch||!playing)return;
        const i=Math.floor(time()*rate/piece);
        prune(i);
        if(lastIndex>=i+1||lastIndex*piece+piece>=grid.samples)return;
        const j=++lastIndex;
        block(j).then(list=>{
          if(token!==epoch||!playing)return;
          if(time()+.01>j*piece/rate){
            pause();position=j*piece/rate;play();return;
          }
          schedule(list,j,0);
        }).catch(e=>fail(e,token));
      }
      async function play(){
        if(playing||buffering)return;
        if(position>=seconds-.001)position=0;
        const token=++epoch;
        try{
          if(!ctx)create();
          buffering=true;status();
          const start=Math.round(position*rate)/rate,i=Math.floor(Math.round(start*rate)/piece);
          prune(i);video.currentTime=start;
          const [first,second]=await Promise.all([block(i),block(i+1),ctx.resume()]);
          if(token!==epoch||dead)return;
          await video.play();
          if(token!==epoch||dead){if(!playing&&!buffering)video.pause();return;}
          zero=ctx.currentTime+.035-start;
          playing=true;buffering=false;
          lastIndex=i+1;
          schedule(first,i,start-i*piece/rate);
          schedule(second,i+1,0);
          status();timer=setInterval(()=>fill(token),250);tick();
        }catch(e){fail(e,token);}
      }
      function tick(){
        if(dead||!playing)return;
        position=time();
        if(position>=seconds-.0001){
          pause();position=seconds;display();return;
        }
        if(!video.seeking&&Math.abs(video.currentTime-position)>.115)video.currentTime=position;
        display();frameId=requestAnimationFrame(tick);
      }
      function seek(t,again=playing||buffering){
        pause();position=clamp(t,0,seconds);
        video.currentTime=position;
        display();
        if(again)play();
      }
      function dispose(){
        pause();prune(-4);ctx?.close().catch(()=>{});
        video.removeAttribute('src');video.load();
      }
      return {update,seek,pause,play,dispose,active:()=>playing||buffering,
        toggle:()=>playing||buffering?pause():play()};
    }
    const engine=transport();
    attachUploader(cfg,cut,$('.mixShelf'),()=>engine.pause());
    $('[data-mix="credit"]').disabled=!tracks.length;

    function canvas(el){
      const w=el.clientWidth,h=el.clientHeight,ratio=Math.min(2,window.devicePixelRatio||1);
      const width=Math.round(w*ratio),height=Math.round(h*ratio);
      if(el.width!==width)el.width=width;
      if(el.height!==height)el.height=height;
      const c=el.getContext('2d');
      c.setTransform(ratio,0,0,ratio,0,0);
      c.clearRect(0,0,w,h);
      return {c,w,h};
    }
    function miniature(el){
      const {c,w,h}=canvas(el),peaks=grid.levels[el.dataset.song];
      if(!peaks?.length)return;
      const on=el.dataset.song===settings.track;
      c.fillStyle=on?'#ffd08b':'#737f8d';
      for(let x=0;x<w;x+=3){
        const a=Math.floor(x/w*peaks.length),b=Math.min(peaks.length,Math.ceil((x+3)/w*peaks.length));
        let p=0;
        for(let j=a;j<b;j++)p=Math.max(p,peaks[j]);
        const r=Math.max(1,(h-1)*p/255);
        c.fillRect(x,(h-r)/2,1.7,r);
      }
    }
    function display(){
      if(position<viewStart||position>viewStart+span-.002&&viewStart+span<seconds-.002){
        viewStart=clamp(position-span*.18,0,seconds-span);draw();
      }
      const shot=grid.shots.find(s=>s.end>position)||grid.shots.at(-1);
      if(lastShot!==shot.n){lastShot=shot.n;jump.value=String(shot.n);}
      head.style.left=clamp((position-viewStart)/span*100,0,100)+'%';
      clock.textContent=tc(position,true);
      $('#mixPosition').value=position;
      waves.setAttribute('aria-valuenow',position.toFixed(3));
      waves.setAttribute('aria-valuetext',tc(position,true));
      const depth=effectiveDuck();
      $('#duckLive').textContent=depth?'当前 −'+(depth*duckAt(position)).toFixed(1)+' dB':
        settings.track==='none'?'无配乐':settings.duck?'音轨已静音':'已关闭';
    }
    function draw(){
      const {c,w,h}=canvas(waves);
      if(!w||!h)return;
      const ruler=$('.mixRulerLabel').offsetHeight;
      const row=(h-ruler)/3;
      const xpos=t=>(t-viewStart)*w/span;
      const tpos=x=>viewStart+span*x/w;
      const step=[.1,.25,.5,1,2,5,10,15,30,60,120,180,300,600].find(v=>v*w/span>68)||600;
      c.font='11px Consolas,monospace';
      c.fillStyle='#171c22';c.fillRect(0,0,w,ruler);
      for(let i=0;i<3;i++){
        const top=ruler+i*row;
        c.fillStyle=['#261f18','#142827','#221f30'][i];c.fillRect(0,top,w,row);
        c.fillStyle=colors[i]+'32';c.fillRect(0,Math.round(top+row/2),w,1);
        c.fillStyle='#38404a';c.fillRect(0,Math.round(top),w,1);
      }
      for(let i=Math.ceil(viewStart/step-1e-6);i*step<viewStart+span;i++){
        const x=Math.round(xpos(i*step));
        c.fillStyle='#81909d29';c.fillRect(x,0,1,h);
        c.fillStyle='#98a7b6';c.fillText(tc(i*step,step<1),x+5,17);
      }
      for(const s of grid.shots){
        if(s.start<viewStart||s.start>viewStart+span)continue;
        const x=Math.round(xpos(s.start));
        c.fillStyle='#9ba8be44';c.fillRect(x,ruler,1,h-ruler);
        if((s.end-s.start)*w/span>45){
          c.fillStyle='#bba683';c.fillText(s.code,x+5,ruler+13);
        }
      }
      const per=rate/grid.step;
      for(let j=0;j<3;j++){
        const k=lanes[j],name=j?k:settings.track;
        const peaks=grid.levels[name],mid=ruler+(j+.5)*row;
        if(!peaks){
          c.fillStyle='#bbae9e';c.fillText('未选择背景音乐',14,mid-7);continue;
        }
        const song=j===0?tracks.find(t=>t.id===name):null;
        const scale=10**((settings[k]-cfg.defaults[k])/42);
        c.globalAlpha=audible(k) ? .94 : .21;c.fillStyle=colors[j];
        for(let x=0;x<w;x+=2){
          const t=tpos(x),t2=tpos(x+2);
          const a=Math.floor(t*per),b=Math.ceil(Math.min(seconds,t2)*per);
          let value=0;
          for(let i=a;i<b;i++){
            const index=song?Math.floor(loopIndex(song,i*grid.step)/grid.step):i;
            value=Math.max(value,peaks[index]||0);
          }
          const level=(value/255)*scale*(j?1:Math.pow(mixGain(t),.5));
          const pixels=Math.min(row*.41,level*row*.39);
          if(pixels>.12)c.fillRect(x,mid-pixels,1.55,Math.max(1,pixels*2));
        }
        if(j===0){
          c.beginPath();
          for(let x=0;x<=w;x++){
            const y=ruler+5+(1-mixGain(tpos(x)))*row*.48;
            if(!x)c.moveTo(x,y);else c.lineTo(x,y);
          }
          c.strokeStyle='#ffe2a9';c.lineWidth=1.25;c.stroke();
        }
        c.globalAlpha=1;
      }
      if(span<=120)for(const r of grid.repairs){
        if(r.at<viewStart||r.at>viewStart+span)continue;
        const x=xpos(r.at),y=ruler+row+2;
        c.beginPath();c.moveTo(x-3,y);c.lineTo(x+3,y);c.lineTo(x,y+5);c.fillStyle='#94f4e3';c.fill();
      }
      $('[data-mix="wide"]').textContent=span===seconds?'全片':span>=60?span/60+' 分钟':span+' 秒';
      $('[data-mix="zoomIn"]').disabled=span===zooms[0];
      $('[data-mix="zoomOut"]').disabled=span===seconds;
      for(const el of $$('#mixDesk [data-song]'))miniature(el);
    }
    function zoom(value){
      span=value;viewStart=clamp(position-span*.32,0,seconds-span);draw();display();
    }
    function scrub(e){
      const box=waves.getBoundingClientRect();
      const x=clamp(e.clientX-box.left,0,box.width);
      const t=viewStart+span*x/box.width;
      const hover=$('#mixHover');
      hover.hidden=false;hover.style.left=clamp(x,43,box.width-43)+'px';hover.textContent=tc(t,true);
      if(dragging){position=t;video.currentTime=position;display();}
      return t;
    }
    waves.onpointerdown=e=>{
      if(e.button!==0)return;
      e.preventDefault();waves.focus({preventScroll:true});
      resume=engine.active();engine.pause();waves.setPointerCapture(e.pointerId);dragging=true;scrub(e);
    };
    waves.onpointermove=scrub;
    waves.onpointerleave=()=>$('#mixHover').hidden=true;
    waves.onpointerup=waves.onpointercancel=e=>{
      if(!dragging)return;
      dragging=false;$('#mixHover').hidden=true;engine.seek(position,resume);
    };
    const scrubBar=$('#mixPosition');
    scrubBar.oninput=()=>{
      if(!dragging){resume=engine.active();engine.pause();dragging=true;}
      position=+scrubBar.value;video.currentTime=position;display();
    };
    scrubBar.onchange=()=>{dragging=false;engine.seek(+scrubBar.value,resume);};
    jump.onchange=()=>engine.seek(grid.shots.find(s=>s.n===+jump.value).start);
    video.onclick=()=>engine.toggle();
    video.onerror=()=>{if(!dead)toast('视频预览加载失败，请重新打开混音台',true);};
    const seekInitial=()=>{video.currentTime=position;};
    if(video.readyState)seekInitial();else video.addEventListener('loadedmetadata',seekInitial,{once:true});
    $('#mixAuto').onchange=e=>{settings.duck=e.target.checked?lastDepth:0;apply();};
    $('#mixDuck').oninput=e=>{settings.duck=lastDepth=+e.target.value;apply();};
    for(const slider of $$('#mixDesk [data-gain]')){
      slider.oninput=()=>{settings[slider.dataset.gain]=+slider.value;apply();};
      slider.ondblclick=()=>{settings[slider.dataset.gain]=cfg.defaults[slider.dataset.gain];apply();};
    }
    function credits(){
      engine.pause();
      const selected=tracks.find(t=>t.id===settings.track);
      const items=selected?[selected]:tracks;
      const info=items.map(t=>{
        if(t.uploaded)return `<h3>${esc(t.title)} · 本地上传</h3>
          <p>自备配乐仅保存在本机当前工程。请按原曲授权填写作者与来源，片场不会自动写入署名或许可。</p>`;
        const words=t.studioScore?`《${t.title}》 · ${t.artist}\n专为片场演示制作的 AI 器乐曲。`:
          t.generated?`《${t.title}》 · ${t.artist}\n片场在本机合成的练习配乐。`:
          `《${t.title}》 · ${t.artist}\n${t.source}\n${t.license} · ${t.licenseUrl}\n${t.trackUrl} · CC BY 4.0 https://creativecommons.org/licenses/by/4.0/\n本片使用了片段循环、均衡和音量调整。`;
        return `<h3>${esc(t.title)} · ${esc(t.artist)}</h3><textarea class="mixCredit" readonly rows="6">${esc(words)}</textarea>`;
      }).join('');
      const note=items.some(t=>!t.uploaded&&!t.generated)?'预设曲目在作者官网下载版标注 CC0，Bandcamp 标注 CC BY 4.0。发布时建议保留署名。':
        items.some(t=>t.studioScore)?'《弧光》由 AI 生成，其余练习曲在本机合成。':
        items.some(t=>t.generated)?'练习曲由片场在本机合成，未使用外部录音。':'';
      modal('曲源与署名',`<p>${note}</p>${info}`,'',null,'关闭');
      $$('.mixCredit').forEach(t=>t.onclick=()=>t.select());
    }
    function files(){
      engine.pause();
      const order=tracks.map(t=>t.id).concat('none');
      const entries=cut.exports.slice().sort((a,b)=>order.indexOf(a.settings.track)-order.indexOf(b.settings.track)).map(row=>{
        const x=row.settings;
        const summary='人声 '+decibel(x.voice)+' · 音效 '+decibel(x.fx)+(x.track==='none'?'':` · 音乐 ${decibel(x.music)} · 避让 ${x.duck} dB`)+
          (x.muted.length?' · 已静音 '+x.muted.map(k=>names[lanes.indexOf(k)]).join('、'):'');
        return `<div class="mixResult"><div><strong>${esc(row.label)}</strong><small>${esc(summary)}</small></div>
          ${order.includes(x.track)?`<button data-recall="${row.id}">载入</button>`:'<small>配乐已移除</small>'}<a href="${url(row)}" download>下载 MP4</a></div>`;
      }).join('');
      modal('此时间轴的混音成片',entries||'<p>还没有成片。调好三轨后，点「导出混音」另存。</p>','',null,'关闭');
      for(const b of $$('#modal [data-recall]'))b.onclick=()=>{
        const row=cut.exports.find(x=>x.id===b.dataset.recall);
        Object.assign(settings,row.settings,{muted:[...row.settings.muted]});
        if(!settings.duck&&settings.track==='none')settings.duck=lastDepth;
        if(settings.duck)lastDepth=settings.duck;
        solo='';$('#modal').close();apply();
      };
    }
    $('#mixDesk').onclick=async e=>{
      const button=e.target.closest('button');
      if(!button||button.disabled)return;
      if(e.detail>0)button.blur();
      const d=button.dataset;
      try{
        if(d.removeMusic){
          engine.pause();
          const t=tracks.find(t=>t.uploaded&&t.id===d.removeMusic);
          if(!t)return;
          return modal('从本工程移除配乐',`<p>移除「${esc(t.title)}」的本机混音副本？原始文件和已导出的 MP4 会保留。要再次载入这首配乐的混音设置，请重新上传同一份音频。</p>`,'移除',async()=>{
            await api('music-remove',{track:t.id,confirmed:true});
            if(settings.track===t.id)put(key,{...settings,track:'none'});
            await refresh();render();toast('已移除本工程的配乐副本');
          });
        }
        if(d.track){
          settings.track=d.track;
          settings.muted=settings.muted.filter(k=>k!=='music');
          if(solo==='music'&&d.track==='none')solo='';
          apply();return;
        }
        if(d.mute){
          if(solo===d.mute)solo='';
          settings.muted=settings.muted.includes(d.mute)?settings.muted.filter(k=>k!==d.mute):[...settings.muted,d.mute];
          apply();return;
        }
        if(d.solo){solo=solo===d.solo?'':d.solo;apply();return;}
        switch(d.mix){
          case 'back':return engine.seek(position-5);
          case 'forward':return engine.seek(position+5);
          case 'play':return engine.toggle();
          case 'fullscreen':
            if(document.fullscreenElement)await document.exitFullscreen();
            else await video.parentElement.requestFullscreen();
            return;
          case 'reset':
            Object.assign(settings,cfg.defaults,{muted:[]});solo='';lastDepth=settings.duck;
            apply();return;
          case 'repair':{
            const idx=grid.repairs.findIndex(r=>r.at>position+.86);
            repairAt=idx<0?0:idx;
            engine.seek(grid.repairs[repairAt].at-.8);
            zoom(zooms[0]);return;
          }
          case 'credit':return credits();
          case 'files':return files();
          case 'zoomOut':return zoom(zooms[zooms.indexOf(span)+1]);
          case 'zoomIn':return zoom(zooms[zooms.indexOf(span)-1]);
          case 'wide':return zoom(span===seconds?(zooms.find(t=>t>=60&&t<seconds)||zooms[0]):seconds);
          case 'export':
            engine.pause();
            if(solo)toast('独听只影响监听，按三轨设置导出');
            await run('mix-export',{...request,settings:{...settings,muted:[...settings.muted]}});
            return;
        }
      }catch(err){toast(err.message,true);}
    };
    document.addEventListener('keydown',e=>{
      if($('#modal').open||e.ctrlKey||e.metaKey||e.altKey||e.target.closest('input,textarea,select,a'))return;
      if(e.code==='Space'&&!e.target.closest('button')){
        e.preventDefault();if(!e.repeat)engine.toggle();
      }else if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
        e.preventDefault();engine.seek(position+(e.key==='ArrowRight'?1:-1)*(e.shiftKey?5:1/30));
      }else if(e.target===waves&&(e.key==='Home'||e.key==='End')){
        e.preventDefault();engine.seek(e.key==='Home'?0:seconds);
      }
    },{signal:controller.signal});
    function revealSong(){
      const el=$('.mixSongs [aria-pressed="true"]');
      if(!el)return;
      const list=$('.mixSongs'),box=list.getBoundingClientRect(),row=el.getBoundingClientRect();
      if(row.top<box.top||row.bottom>box.bottom)list.scrollTop+=row.top-box.top-(list.clientHeight-row.height)/2;
    }
    const observer=new ResizeObserver(()=>{if(!dead){draw();revealSong();}});
    observer.observe(waves);observer.observe($('.mixSongs'));
    viewStart=clamp(position-span*.32,0,seconds-span);
    apply();
    revealSong();
    function anchor(){
      const row=grid.shots.find(s=>s.end>position)||grid.shots.at(-1);
      const cue=grid.cues.find(c=>c.n===row.n&&c.a<=position&&c.b>position);
      return {n:row.n,f:(position-row.start)*30,
        cue:cue?{k:cue.k,fraction:(position-cue.a)/(cue.b-cue.a)}:null};
    }
    return {anchor,destroy(){
      dead=true;
      observer.disconnect();controller.abort();engine.dispose();
    }};
  }
  return {enter,show,close,uploaded};
})();
