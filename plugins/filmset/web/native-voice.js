'use strict';
// AudioWorklet loads this same local script in its own scope. Keep the
// microphone off the speakers and count actual samples, including the last
// partial block. The limit applies even if the UI is temporarily suspended.
if(typeof registerProcessor==='function'){
  registerProcessor('filmset-voice',class extends AudioWorkletProcessor {
    constructor({processorOptions}){
      super();
      this.left=processorOptions.limit;
      this.block=new Float32Array(2400);
      this.used=0;
      this.port.onmessage=({data})=>{
        if(this.done)return;
        this.paused=data==='pause';
        if(data!=='resume')this.send(data==='stop');
      };
    }
    send(done){
      this.done=done;
      const samples=this.block.subarray(0,this.used);
      this.port.postMessage({samples,done},[samples.buffer]);
      this.used=0;
      if(!done)this.block=new Float32Array(2400);
    }
    process(inputs){
      if(this.done)return false;
      const mono=inputs[0]?.[0];
      if(this.paused||!mono)return true;
      for(let i=0;i<mono.length;){
        const n=Math.min(mono.length-i,this.block.length-this.used,this.left);
        this.block.set(mono.subarray(i,i+n),this.used);
        this.used+=n;i+=n;this.left-=n;
        if(!this.left){this.send(true);return false;}
        if(this.used===this.block.length)this.send(false);
      }
      return true;
    }
  });
}else window.voiceUI=(()=>{
  // All audio stays on this computer. A draft can span many shots. Each cut
  // uses the same original cue index, even after several changes of duration.
  const rate=48000;
  let micId='';
  // PCM WAV is only sent to the local take store on an explicit save.
  function recordedWav(buffer,depth){
    const samples=buffer.getChannelData(0),bytes=depth/8,scale=2**(depth-1);
    const size=samples.length*bytes,view=new DataView(new ArrayBuffer(44+size+(size%2)));
    const tag=(pos,s)=>{for(let i=0;i<s.length;i++)view.setUint8(pos+i,s.charCodeAt(i));};
    tag(0,'RIFF');view.setUint32(4,view.byteLength-8,true);tag(8,'WAVEfmt ');
    view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);
    view.setUint32(24,rate,true);view.setUint32(28,rate*bytes,true);
    view.setUint16(32,bytes,true);view.setUint16(34,depth,true);
    tag(36,'data');view.setUint32(40,size,true);
    for(let i=0,j=44;i<samples.length;i++,j+=bytes){
      const v=clamp(Math.round(samples[i]*scale),-scale,scale-1);
      view.setUint16(j,v,true);
      if(bytes===3)view.setUint8(j+2,v>>16);
    }
    return new Blob([view],{type:'audio/wav'});
  }
  function micError(error){
    switch(error.name){
      case 'NotAllowedError':case 'SecurityError':
        return '麦克风未获授权。请在地址栏的网站设置中允许麦克风，并检查 Windows 的麦克风隐私设置。也可以导入配音。';
      case 'NotFoundError':case 'OverconstrainedError':
        micId='';
        return '找不到所选麦克风。请检查连接或换一个输入设备，然后重新录音。';
      case 'NotReadableError':case 'AbortError':
        return '无法启动麦克风。请检查设备连接，或关闭独占麦克风的应用后重试。';
      default:return '录音未能启动。请使用本机地址和新版 Edge 或 Chrome，或选择「导入配音」。';
    }
  }
  const sec=n=>(n/rate).toFixed(3);
  const diff=t=>Math.abs(t)<.0005?'时长不变':(t>0?'+':'−')+Math.abs(t).toFixed(3)+' 秒';
  const draft=()=>state.voiceDraft;
  const repairable=()=>draft().repairVersion===1&&window.voiceRepair;
  const balanceable=()=>repairable()&&draft().balanceVersion===1&&window.voiceLevels&&window.voiceBalance;
  async function upload(file,signal){
    const r=await fetch('/api/voice-upload',{method:'POST',headers:{
      'Content-Type':'application/octet-stream','X-Filmset':state.nonce},body:file,signal});
    const data=await r.json();
    if(!r.ok)throw Error(data.error||'录音导入失败。');
    return data;
  }
  async function savePcm(clip,signal){
    const data=await upload(recordedWav(clip,state.dubbing.depth),signal);
    if(data.rate!==rate||data.samples!==clip.length)throw Error('录音长度与选区不符，请再次暂存。');
    return data.audio;
  }
  const info=(n,k)=>draft().lines.find(x=>x.n===n&&x.k===k);
  const small=(id,word)=>`<button type="button" id="${id}">${word}</button>`;
  const button=(n,c)=>{
    if(c.crossing)return '';
    const line=info(n,c.k);
    const status=line?.changed?'pending':line?.take?'applied':'';
    const name=status==='pending'?'已暂存':status?'已重配':'改配音';
    const label=`直接录制第 ${c.k+1} 句旁白`;
    return `<button class="micQuick" data-record="${c.k}" title="${label}" aria-label="${label}">${icon('mic',16)}</button>
      <button class="takeButton ${status}" data-take="${c.k}" title="修改第 ${c.k+1} 句旁白" aria-label="修改第 ${c.k+1} 句旁白">${name}</button>`;
  };
  const draftLabel=d=>[d.count?`${d.count} 句`:'',d.pauseCount?`${d.pauseCount} 处停顿`:''].filter(Boolean).join(' · ');
  function footer(){
    const d=draft();
    const summary=draftLabel(d);
    const recorded=d.lines.some(l=>l.changed&&l.take);
    return `<section id="dubDraft" class="${summary?'waiting':''}">
      <div class="between"><b>${summary?`草稿 · ${summary}`:'修改旁白'}</b>
      <small>${summary?diff(d.total-state.total):'本机处理'}</small></div>
      ${d.pauses?.length?voicePauses.button(d,shot):''}
      <div class="dubDraftTools">
        ${repairable()&&recorded?small('inspectVoice','排查喷麦'):''}
        ${balanceable()&&recorded?small('balanceVoice','平衡音量'):''}
        <button id="voiceReview" ${summary?'':'disabled'}>${d.ready?'查看对齐试看':'声画对齐'} ${icon('arrow',15)}</button>
      </div>
      ${balanceable()&&d.undoBalance?small('undoVoiceBalance',`撤销上次音量平衡 · ${d.undoBalance} 句`):''}
      <small>${summary?'已暂存在本机，当前成片未变':'暂存后，可一起对齐画面和声音'}</small></section>`;
  }
  function finish(view,message){
    const scroll=$('#dubLines')?.scrollTop||0;
    state.voiceDraft=view;
    if(tab==='dubbing'){render();$('#dubLines').scrollTop=scroll;}
    toast(message);
  }
  function editPause(n,k=null){
    if(locked())return toast('请等待当前任务完成。');
    voicePauses.open(draft(),n,finish,k);
  }
  function bind(stop){
    for(const b of $$('[data-take]'))b.onclick=()=>{stop();edit(shot,+b.dataset.take);};
    for(const b of $$('[data-record]'))b.onclick=()=>{stop();edit(shot,+b.dataset.record,true);};
    $('#voiceReview').onclick=()=>{stop();review();};
    if($('#inspectVoice'))$('#inspectVoice').onclick=()=>{stop();inspectDraft();};
    if($('#editPauses'))$('#editPauses').onclick=()=>{stop();editPause(shot);};
    for(const b of $$('[data-sentence-pause]'))b.onclick=()=>{stop();editPause(shot,+b.dataset.sentencePause);};
    if($('#editSentencePauses'))$('#editSentencePauses').onclick=()=>{
      const choices=draft().sentencePauses.filter(p=>p.n===shot);
      const active=$('#dubLines [data-cue].selected,#dubLines [data-cue].spoken')?.dataset.cue;
      const changed=new Set(choices.filter(p=>p.changed).map(p=>p.k));
      const middle=choices.find(p=>p.changed&&changed.has(p.k-1)&&changed.has(p.k+1));
      const gap=choices.find(p=>p.k===Number(active))||middle||choices.find(p=>p.changed)||choices[0];
      stop();editPause(shot,gap.k);
    };
    if($('#balanceVoice'))$('#balanceVoice').onclick=()=>{
      stop();
      if(locked())return toast('请等待当前任务完成。');
      voiceBalance.open(draft(),savePcm,finish).catch(e=>toast(e.message,true));
    };
    if($('#undoVoiceBalance'))$('#undoVoiceBalance').onclick=()=>{
      stop();
      if(locked())return toast('请等待当前任务完成。');
      const {token,undoBalance}=draft();
      modal('撤销音量平衡',`<p>将 ${undoBalance} 句恢复到上次批量平衡前的草稿。保留当时的裁剪、字幕和喷麦修复。</p>`,
        '撤销音量平衡',async()=>finish(await api('voice-unbalance',{draft:token}),'已恢复平衡前的配音草稿。'));
    };
  }
  function inspectDraft(){
    if(locked())return toast('请等待当前任务完成。');
    const cache=new Map(),version=state.current;
    function open(focus){
      const lines=draft().lines.filter(l=>l.changed&&l.take);
      if(!lines.length||tab!=='dubbing'||locked()||state.current!==version)return;
      voiceRepair.inspect(lines,cache,({n,k},trial,selection)=>{
        if(n!==shot)openDubbing(n);
        edit(n,k,false,trial);
        if($('#modal').open)$('#modal').addEventListener('close',()=>open(selection),{once:true});
      },focus);
    }
    open();
  }
  const locked=()=>lastJob?.phase==='running';
  const warning=message=>{const box=$('#takeError');box.textContent=message;box.hidden=!message;};

  // Search only from the two ends. A pause in the middle is never removed.
  function suggest(buf){
    const signal=buf.getChannelData(0),block=480,levels=[];
    let peak=0;
    for(let i=0;i<signal.length;i+=block){
      let p=0;
      for(let j=i;j<Math.min(i+block,signal.length);j++)p+=signal[j]**2;
      const rms=Math.sqrt(p/block);
      peak=Math.max(peak,rms);levels.push(rms);
    }
    if(peak<.0004)return null;
    const threshold=Math.max(.00025,peak*.022);
    const first=levels.findIndex(v=>v>threshold);
    const last=levels.findLastIndex(v=>v>threshold);
    if(first<0)return null;
    return [Math.max(0,(first-7)*block),Math.min(buf.length,(last+11)*block)];
  }
  function waveMarkup(canRepair){
    return `<div class="takeTrim" hidden>
      <div class="between"><span id="takeName"></span><time id="takeDuration"></time></div>
      <div class="takeWave" id="takeWave">
        <canvas id="takeCanvas" aria-hidden="true"></canvas><i class="dimL"></i><i class="dimR"></i><i id="takeHead" hidden></i>
        ${['开始','结束'].map((label,i)=>`<button type="button" role="slider" data-bound="${i}" class="takeHandle"
          aria-label="保留区间${label}位置" aria-orientation="horizontal" title="拖动调整${label}位置，方向键微调"></button>`).join('')}
      </div>
      <div class="takeClocks">
        <label>开始 <input id="takeIn" type="number" min="0" step=".001" inputmode="decimal" aria-label="开始秒数"> 秒</label>
        <b id="keepTime"></b>
        <label>结束 <input id="takeOut" type="number" min="0" step=".001" inputmode="decimal" aria-label="结束秒数"> 秒</label>
      </div>
      <div class="between takeTools"><div class="buttons">
        ${small('takeListen',icon('play',14)+' 试听选段')+small('takeTail','听末尾')}
      </div><div class="buttons">${small('trimAuto','识别首尾静音')+small('trimReset','保留全部')}</div></div>
      <small id="takeHint">拖动两端手柄调整保留范围，也可以直接输入秒数。</small>
      ${canRepair?voiceRepair.markup(balanceable()):''}
    </div>`;
  }
  function joinMarkup(neighbours){
    const [prev,here,next]=neighbours;
    const scope=prev&&next?'前后各一句':prev?'上句和本句':'本句和下句';
    const parts=neighbours.map((entry,i)=>{
      if(!entry)return '';
      const {cue,line}=entry,label=['上句','本句','下句'][i];
      const shot=cue.n===here.cue.n?'':' · '+num(cue.n)+' 镜';
      const kind=line?.changed?(line.take?' · 草稿':' · 原录音'):'';
      const text=esc(line?.text??cue.text);
      return `<div data-side="${i-1}"><b>${label}${shot}<span>${kind}</span></b>
        <div title="${text}">${text}</div></div>`;
    }).join('');
    return `<section id="takeContext" aria-label="衔接试听" ${prev||next?'':'hidden'}>
      <div class="joinTools">
        ${small('takeJoin',icon('play',14)+' 试听衔接')}
        <button type="button" id="joinNeutral" title="只还原本句音量来对比，保留裁剪和喷麦修复" hidden>${icon('play',14)} 调音前</button>
        <button type="button" id="joinBefore" title="只把本句换回当前成片的旁白，前后句保持不变" hidden>${icon('play',14)} 原片对照</button>
        <select id="joinMode" aria-label="试听范围">
          <option value="all">${scope}</option>
          ${prev?'<option value="in">只听前接缝</option>':''}
          ${next?'<option value="out">只听后接缝</option>':''}
        </select>
        <label><input id="joinLoop" type="checkbox">循环</label>
        <small id="joinStatus" role="status"></small>
      </div>
      <div class="joinParts">${parts}</div>
      <small role="alert" id="joinError" hidden></small>
    </section>`;
  }
  function edit(n,k,direct=false,trial=null){
    if(locked())return toast('请等待当前任务完成。');
    const line=state.cues.find(q=>q.n===n&&q.k===k);
    if(!line)return;
    const originalLength=line.b-line.a,existing=info(n,k),source=draft().token,dialog=$('#modal');
    const canRepair=repairable();
    const neighbours=voiceNeighbours(state.cues,draft(),n,k),shots=state.shots;
    const body=`<section id="voiceEditor">
      <div class="takeOriginal">
        <div><small id="scriptLabel">当前旁白 · ${originalLength.toFixed(3)} 秒</small><p id="takeScript">${esc(line.text)}</p></div>
        <div class="originalTools">
          ${small('takeCompare',icon('play',14)+' 听当前句')}
          ${canRepair?small('repairPublished','修复原句'):''}
          ${balanceable()?small('levelPublished','调音量'):''}
        </div>
      </div>
      <div class="takeDrop" id="takeDrop">
        <input type="file" id="takeUpload" hidden accept="audio/*,.wav,.m4a,.mp3,.flac,.ogg,.aac,.webm">
        <div class="micEntry">
          ${small('takeRecord','开始录音')+small('takePick',icon('plus')+' 导入配音')}
          <label id="micSource" hidden>${icon('mic',16)}<select id="micSelect" aria-label="录音麦克风"></select></label>
        </div>
        <small id="takeStatus" role="status">单次最长 5 分钟 · 也可拖入 WAV、M4A、MP3 等音频，最大 64 MB</small>
      </div>
      <section id="micPanel" hidden aria-label="麦克风录音">
        <div class="between"><strong id="micPhase" role="status"></strong>
          <div><time id="micClock"></time><small> / ${tc(draft().maxSeconds)}</small></div></div>
        <div class="micTrace" aria-hidden="true"><canvas id="micWave"></canvas><i id="micCursor"></i></div>
        <div class="between micInfo"><small id="micDevice"></small><small id="micLevel" role="status"></small></div>
        <div class="micTransport">
          ${small('micPause',icon('pause',14)+' 暂停')+small('micStop','停止录音')+small('micCancel','取消录音')}
        </div>
      </section>
      <p role="alert" class="warn" id="takeError" hidden></p>
      ${waveMarkup(canRepair)}
      ${joinMarkup(neighbours)}
      <label for="takeCaption">对应字幕 <small>台词有变化时可一并修改</small></label>
      <input type="text" id="takeCaption" maxlength="300" value="${esc(existing?.text??line.text)}">
      <div class="takeActions">
        ${existing?.changed?small('takeUndo','撤回这句草稿'):''}
        ${existing?.applied&&existing.take?small('takeOriginal','改回原录音'):''}
        <small id="takeDelta">暂存后可继续修改其他句子</small>
      </div>
    </section>`;
    modal(`修改旁白 · ${num(n)} 镜第 ${k+1} 句`,body,'暂存这句',()=>stage('voice-stage'));
    const root=$('#voiceEditor'),save=$('#modal [data-do="confirm"]'),wave=$('#takeWave');
    const drop=$('#takeDrop'),picker=$('#takeUpload'),pick=$('#takePick'),status=$('#takeStatus');
    const context=new AudioContext({sampleRate:rate}),requests=new AbortController();
    const panel=$('#micPanel'),record=$('#takeRecord'),pause=$('#micPause'),finish=$('#micStop'),cancel=$('#micCancel');
    const device=$('#micSelect'),liveWave=$('#micWave'),phase=$('#micPhase'),timer=$('#micClock'),level=$('#micLevel');
    const cursor=$('#micCursor'),scriptLabel=$('#scriptLabel');
    const fields=[$('#takeIn'),$('#takeOut')],handles=$$('[data-bound]'),caption=$('#takeCaption');
    const listen=$('#takeListen'),tail=$('#takeTail'),compare=$('#takeCompare'),head=$('#takeHead');
    const join=$('#takeJoin'),before=$('#joinBefore'),neutral=$('#joinNeutral');
    const mode=$('#joinMode'),loop=$('#joinLoop'),joinStatus=$('#joinStatus');
    const parts=$$('#takeContext [data-side]'),here=parts.find(p=>p.dataset.side==='0');
    const joinBox=$('#takeContext'),joinError=$('#joinError'),joinCache=new Map();
    const trim=$('.takeTrim'),canvas=$('#takeCanvas');
    const paintSelection=()=>{
      if(buffer)paintDubWave(canvas,dryPeaks||peaks,[],buffer.duration,dryPeaks?'#ffcc86':'#84d8ca');
    };
    const obs=new ResizeObserver(paintSelection);
    const watch=[...root.querySelectorAll('button,input,select')].filter(el=>!panel.contains(el));
    let audio,buffer,peaks,dryPeaks,oldBuf,sourceNode,playbackId,dragging,raf=0,loading=false,saving=false;
    let session,worklet,fromMovie=false,otherTake;
    let bounds=[0,0],min=draft().minSamples;
    const alive=()=>dialog.open&&root.isConnected&&!requests.signal.aborted;
    const block=()=>loading||saving||!!session;
    const repairPublished=$('#repairPublished');
    async function published(){
      if(!oldBuf)oldBuf=await decode(`/dubbing/voice/${n}/${k}.wav`,'未能读取成片中的本句旁白。');
      return oldBuf;
    }
    function waveform(result,key){
      buffer=result;audio=key;
      peaks=dubPeaks(buffer,Math.max(1,Math.floor(buffer.length/5000)));
    }
    const repair=canRepair?voiceRepair.attach({
      context,signal:requests.signal,alive,blocked:block,stop,read:decode,published,bounds:()=>bounds,
      target:balanceable()?voiceBalance.meter(state.cues,draft(),decode):null,line,
      busy:value=>{loading=value;controls();},
      output:(result,key)=>{waveform(result,key);update();paintSelection();}
    }):null;
    function labelMiddle(){
      const comparing=playbackId?.btn===before;
      const text=comparing?line.text:caption.value.trim()||line.text;
      const part=here.querySelector('div');
      before.hidden=!buffer&&!existing?.changed;
      neutral.hidden=!repair?.snapshot()?.dbGain;
      const kind=comparing?'当前版':playbackId?.btn===neutral?'调音前':!neutral.hidden?'调音后':
        repair?.active()?'修复后':buffer?'选段':existing?.changed?(existing.take?'草稿':'原录音'):'';
      here.querySelector('span').textContent=kind?' · '+kind:'';
      part.title=part.textContent=text;
    }
    function controls(){
      for(const el of watch)el.disabled=block();
      for(const el of $$('#modal [data-do="dismiss"]'))el.disabled=saving;
      save.disabled=block()||!buffer||!caption.value.trim()||fromMovie&&!repair?.active();
      panel.hidden=!session;
      root.classList.toggle('capturing',!!session);
      record.textContent=buffer?'重新录音':'开始录音';
      labelMiddle();
      scriptLabel.textContent=(session?'录制台词 · 原句 ':'当前旁白 · ')+originalLength.toFixed(3)+' 秒';
      if(repair){
        repair.show();
        repairPublished.hidden=fromMovie&&!otherTake;
        repairPublished.textContent=fromMovie?'返回原选段':'修复原句';
        if($('#levelPublished'))$('#levelPublished').hidden=!!buffer;
      }
      save.textContent=saving?'正在暂存…':fromMovie&&existing?.changed?'用修复替换本句草稿':
        repair?.active()?'暂存修复':'暂存这句';
    }
    function update(){
      const length=buffer.length;
      for(let i=0;i<2;i++){
        const pos=bounds[i]/length*100+'%';
        const node=handles[i];
        node.style.left=pos;
        node.setAttribute('aria-valuemin',sec(i?bounds[0]+min:0));
        node.setAttribute('aria-valuemax',sec(i?length:bounds[1]-min));
        node.setAttribute('aria-valuenow',sec(bounds[i]));
        node.setAttribute('aria-valuetext',sec(bounds[i])+' 秒');
        fields[i].value=sec(bounds[i]);fields[i].max=sec(length);
      }
      wave.querySelector('.dimL').style.width=100*bounds[0]/length+'%';
      wave.querySelector('.dimR').style.width=100*(length-bounds[1])/length+'%';
      const duration=(bounds[1]-bounds[0])/rate;
      $('#keepTime').textContent=`保留 ${duration.toFixed(3)} 秒`;
      $('#takeDelta').textContent='本句 '+diff(duration-originalLength);
    }
    function change(i,value){
      if(block()||!buffer)return;
      if(playbackId)stop();
      bounds[i]=Math.round(clamp(value,i?bounds[0]+min:0,i?buffer.length:bounds[1]-min));
      update();
    }
    function showPart(span){
      for(const part of parts){
        const side=+part.dataset.side;
        part.hidden=mode.value==='in'&&side>0||mode.value==='out'&&side<0;
        part.classList.toggle('on',side===span?.side);
      }
      if(!span)joinStatus.textContent=mode.value==='all'?'仅旁白 · 保留原停顿':'接缝两侧各听最多 1.5 秒';
      else if(span.side===0&&playbackId?.btn===before)joinStatus.textContent='正在听改前的本句';
      else if(span.side===0&&playbackId?.btn===neutral)joinStatus.textContent='正在听调音前的本句';
      else if(Number.isInteger(span.side))joinStatus.textContent='正在听'+['上句','本句','下句'][span.side+1];
      else joinStatus.textContent='句间停顿 '+sec(span.end-span.start)+' 秒';
    }
    function stop(){
      if(repair?.buttons.includes(playbackId?.btn))repair.show();
      if(dryPeaks){dryPeaks=null;paintSelection();}
      playbackId=undefined;
      joinError.hidden=true;
      if(sourceNode){sourceNode.onended=null;sourceNode.stop();sourceNode.disconnect();sourceNode=null;}
      cancelAnimationFrame(raf);head.hidden=true;
      showPart();labelMiddle();
      for(const el of [listen,tail,compare,join,before,neutral,...(repair?.buttons||[])]){
        if(el.dataset.original){el.innerHTML=el.dataset.original;delete el.dataset.original;}
      }
    }
    async function decode(url,failure='未能读取录音，请重新导入。'){
      const r=await fetch(url,{signal:requests.signal,cache:'no-store'});
      if(r.status===404&&url.startsWith('/dubbing/original/'))
        throw Error('无法读取待恢复的原录音，请重启本机片场后重试。');
      if(!r.ok)throw Error(failure);
      const data=await r.arrayBuffer();
      const b=(canRepair&&voiceRepair.pcm(context,data))||await context.decodeAudioData(data);
      if(b.sampleRate!==rate)throw Error('浏览器无法使用 48 kHz 音频，请使用新版浏览器。');
      return b;
    }
    function readJoin({shot,take,original,pause}){
      if(pause)return voicePauses.audio(context,pause,url=>decode(url,'无法读取两句间的停顿，请刷新后重试。'));
      // The editor lives for one draft. Share both in-flight reads and
      // decoded clips between its repeated auditions, never between drafts.
      const loaded=shot!==undefined&&dubSession?.voice(shot);
      if(loaded)return loaded;
      const url=take?`/take/${take}.wav`:original?`/dubbing/original/${original.join('/')}.wav`:`/dubbing/voice/${shot}.wav`;
      if(!joinCache.has(url)){
        const failure=take?'无法读取相邻的配音草稿，请重试或检查那句录音。':'无法读取旁白，请检查本机片场后重试。';
        joinCache.set(url,decode(url,failure).catch(e=>{joinCache.delete(url);throw e;}));
      }
      return joinCache.get(url);
    }
    async function play(btn){
      const toggle=playbackId?.btn===btn;
      stop();if(toggle||block())return;
      // Starting the same button again while decoding is a new request.
      const id=playbackId={btn},current=()=>alive()&&playbackId===id;
      const original=btn===compare,comparing=btn===before,around=btn===join||comparing||btn===neutral;
      btn.dataset.original=btn.innerHTML;
      btn.innerHTML=icon('pause',14)+' 停止';
      if(around){
        labelMiddle();joinStatus.textContent='正在准备旁白…';
        joinBox.scrollIntoView({block:'nearest'});
      }
      try{
        await context.resume();
        if(!current())return;
        if(original)await published();
        const spot=repair?.buttons.includes(btn)?await repair.audition(btn):null;
        if(!current())return;
        if(spot){
          $('#fixMessage').textContent=spot.raw?'正在试听修复前的录音':'正在试听修复后的录音';
          if(spot.raw){
            dryPeaks=dubPeaks(spot.raw,Math.max(1,Math.floor(spot.raw.length/5000)));
            paintSelection();
          }
        }
        // For A/B comparison only swap the middle cue. Keep the exact same
        // two neighbours, including any draft replacements and their trims.
        const entries=comparing?[neighbours[0],{cue:line,pause:neighbours[1].pause},neighbours[2]]:neighbours;
        const voice=btn===neutral?await repair.withoutGain():buffer;
        if(!current())return;
        if(btn===neutral){
          dryPeaks=dubPeaks(voice,Math.max(1,Math.floor(voice.length/5000)));
          paintSelection();
        }
        const selected=!comparing&&voice?{buffer:voice,bounds:bounds.slice()}:null;
        const mix=around?await voiceSequence(context,shots,entries,selected,mode.value,readJoin):null;
        if(!current())return;
        const b=mix?.buffer||spot?.raw||(original?oldBuf:buffer);
        const from=spot?spot.start:mix||original?0:btn===tail?Math.max(bounds[0],bounds[1]-rate):bounds[0];
        const until=spot?spot.end:mix||original?b.length:bounds[1];
        function start(delay=0){
          const node=sourceNode=context.createBufferSource();
          node.buffer=b;node.connect(context.destination);
          const started=context.currentTime+delay;
          node.onended=()=>{
            if(!current())return;
            node.disconnect();sourceNode=null;
            cancelAnimationFrame(raf);head.hidden=true;
            if(mix&&loop.checked){
              // Separate repeats so the wrap isn't mistaken for a real cut.
              showPart();joinStatus.textContent='即将重播';
              start(.3);
            }else stop();
          };
          node.start(started,from/rate,(until-from)/rate);
          let last;
          function tick(){
            if(!current()||original)return;
            const pos=Math.floor((context.currentTime-started)*rate);
            const span=mix?.spans.find(s=>pos>=s.start&&pos<s.end);
            if(span!==last){showPart(span);last=span;}
            head.hidden=!selected||!!mix&&span?.side!==0;
            if(!head.hidden){
              const sample=mix?bounds[0]+mix.offset+pos-span.start:from+pos;
              head.style.left=clamp(100*sample/buffer.length,0,100)+'%';
            }
            raf=requestAnimationFrame(tick);
          }
          tick();
        }
        start();
      }catch(e){
        if(!current())return;
        stop();
        if(!around)return warning(e.message);
        joinError.textContent=e.message;joinError.hidden=false;
        joinBox.scrollIntoView({block:'nearest'});
      }
    }
    function selectAudio(result,key,name,previous,movie=false,snapshot=null){
      waveform(result,key);
      fromMovie=movie;
      if(!movie)otherTake=null;
      bounds=previous?[previous.start,previous.end]:[0,buffer.length];
      repair?.setSource(buffer,key,previous?.repair,fromMovie,snapshot);
      trim.hidden=false;drop.classList.add('loaded');obs.observe(wave);
      $('#takeName').textContent=name;
      $('#takeDuration').textContent=buffer.duration.toFixed(3)+' 秒';
      pick.innerHTML=icon('plus',14)+' 导入配音';
      status.textContent=movie?(otherTake?'正在试修成片原句，可返回原选段。':'正在试修成片原句，成片未变。'):
        key?'48 kHz 单声道 · 仅在本机使用':'48 kHz 单声道 · 录音尚未暂存';
      $('#takeHint').textContent='拖动手柄或输入秒数调整选区。方向键微调 10 毫秒。';
      update();paintSelection();
      // Keep the audition controls within reach after stopping or importing
      // on a short screen, without scrolling away from recording errors.
      requestAnimationFrame(()=>{
        if(alive()&&!block()&&$('#takeError').hidden)joinBox.scrollIntoView({block:'nearest'});
      });
    }
    // Try the published narration without destroying an imported, staged
    // or just-recorded alternative. Only the explicit save swaps a draft.
    async function loadPublished(volume){
      if(block())return;
      stop();warning('');
      if(fromMovie&&otherTake){
        const prev=otherTake;
        caption.value=prev.text;
        selectAudio(prev.buffer,prev.audio,prev.name,prev,false,prev.settings);
        controls();return;
      }
      loading=true;controls();
      try{
        const original=await published();
        if(!alive())return;
        if(original.length<min||original.duration>draft().maxSeconds)throw Error('原句应在 0.05 秒至 5 分钟之间。');
        if(buffer)otherTake={buffer,audio,name:$('#takeName').textContent,text:caption.value,
          start:bounds[0],end:bounds[1],settings:repair.snapshot()};
        caption.value=line.text;
        selectAudio(original,null,'成片原句 · 本机试修',null,true);
      }catch(e){if(alive())warning(e.message);return;}
      finally{loading=false;if(alive())controls();}
      if(alive())await (volume?repair.balance():repair.scan());
    }
    if(repair)repairPublished.onclick=()=>loadPublished(false);
    if($('#levelPublished'))$('#levelPublished').onclick=()=>loadPublished(true);
    async function load(file,previous){
      if(block())return;
      if(file&&(!file.size||file.size>draft().maxBytes))return warning('请选择 64 MB 以内的录音。');
      stop();loading=true;controls();warning('');
      status.textContent='在本机读取录音…';
      try{
        const key=file?(await upload(file,requests.signal)).audio:previous.audio;
        const result=await decode('/take/'+key+'.wav');
        if(!alive())return;
        selectAudio(result,key,file?.name||'本机已保存录音',previous);
      }catch(e){
        if(alive()){
          status.textContent=buffer?'保留了先前选择的录音':'请重新选择录音';
          warning(e.message);
        }
      }finally{loading=false;if(alive())controls();}
    }
    // Never request microphone access on page load or when opening the
    // import dialog. Before permission, browsers can hide device names.
    async function microphones(){
      if(!navigator.mediaDevices?.enumerateDevices)return;
      try{
        const inputs=(await navigator.mediaDevices.enumerateDevices()).filter(d=>
          d.kind==='audioinput'&&d.deviceId&&d.deviceId!=='default'&&d.label);
        if(!alive())return;
        device.replaceChildren(new Option('系统默认麦克风',''),...inputs.map(d=>new Option(d.label,d.deviceId)));
        if(!inputs.some(d=>d.deviceId===micId))micId='';
        device.value=micId;
        device.title=device.selectedOptions[0].text;
        $('#micSource').hidden=!inputs.length;
      }catch{} // The default input still works without device enumeration.
    }
    device.onchange=()=>{micId=device.value;device.title=device.selectedOptions[0].text;};
    const current=s=>session===s&&alive();
    const stopTracks=stream=>stream?.getTracks().forEach(t=>{t.onended=null;t.stop();});
    function release(s){
      clearTimeout(s.timeout);
      clearInterval(s.watchdog);
      stopTracks(s.stream);
      s.input?.disconnect();
      if(s.node){
        s.node.onprocessorerror=null;
        s.node.port.onmessage=null;
        s.node.port.postMessage('stop');
        s.node.port.close();
        s.node.disconnect();
      }
      if(session===s)session=null;
    }
    function endCapture(s,keep,message=''){
      if(!current(s))return;
      release(s);
      if(keep&&s.count<min)message='录音太短，请重新录制至少 0.05 秒。';
      else if(keep&&!s.heard)message='没有录到声音，请检查麦克风是否静音，或换一个输入设备。';
      else if(keep&&message&&(buffer||existing?.take)){
        keep=false;
        message='这次录音意外中断，已保留上一条录音。请检查麦克风后重试。';
      }
      else if(keep){
        const result=context.createBuffer(1,s.count,rate);
        const target=result.getChannelData(0);
        let at=0;
        for(const part of s.chunks){target.set(part,at);at+=part.length;}
        selectAudio(result,null,`${num(n)} 镜 · 第 ${k+1} 句 · 现场录音`);
        if(s.count===s.limit)status.textContent='已达录音时长上限，自动停止 · 点「暂存这句」保存';
      }
      $('#takeScript').textContent=line.text;
      controls();microphones();
      // A direct click should start immediately, even on a saved line. Only
      // fetch its earlier take if the new recording was cancelled or failed.
      if(!buffer&&existing?.take)load(null,existing.take).then(()=>{
        if(alive()&&buffer&&message)warning(message);
      });
      else{
        warning(message);
        (buffer&&keep?listen:record).focus({preventScroll:true});
      }
    }
    function finishCapture(s,message=''){
      if(!current(s)||s.stopping)return;
      if(!s.node)return endCapture(s,false,message);
      s.stopping=true;s.notice=message;
      finish.disabled=pause.disabled=true;
      phase.textContent='正在停止…';
      s.node.port.postMessage('stop');
      stopTracks(s.stream);
      // An interrupted audio context might not acknowledge the final block.
      s.timeout=setTimeout(()=>endCapture(s,s.count>=min,'录音中断，请试听检查末尾。'),1200);
    }
    // Show 10 ms peaks left to right. The first screen fits a short line,
    // then scrolls with the input. Pausing never advances the sample clock.
    function meter(s,samples){
      const step=rate/100,peaks=s.peaks;
      const first=Math.max(0,Math.ceil(s.count/step)-peaks.length);
      if(first>s.first){
        const shift=first-s.first;
        peaks.copyWithin(0,shift);peaks.fill(0,peaks.length-shift);
        s.first=first;
      }
      let peak=0;
      const base=s.count-samples.length;
      for(let i=0;i<samples.length;){
        const bin=Math.floor((base+i)/step),end=Math.min(samples.length,(bin+1)*step-base);
        let v=0;
        while(i<end)v=Math.max(v,Math.abs(samples[i++]));
        peaks[bin-first]=Math.max(peaks[bin-first],Math.min(128,Math.round(v*168)));
        peak=Math.max(peak,v);
      }
      cursor.style.left=100*(s.count/step-first)/peaks.length+'%';
      paintDubWave(liveWave,peaks,[],0,'#ff929a');
      return peak;
    }
    function samplesReady(s,{samples,done}){
      if(!current(s))return;
      if(samples.length){
        if(!s.count&&!s.stopping){
          phase.textContent='正在录音';
          finish.disabled=pause.disabled=false;
          finish.focus({preventScroll:true});
        }
        s.chunks.push(samples);s.count+=samples.length;s.lastSample=performance.now();
        const peak=meter(s,samples);
        if(peak>.0001)s.heard=s.count;
        if(peak>=.999)s.clip=s.count;
        const info=s.count-s.heard>rate*1.4?'没有检测到声音':s.count-s.clip<rate?'音量过高，请稍远一些':'';
        if(level.textContent!==info)level.textContent=info;
        timer.textContent=tc(s.count/rate,true).slice(0,-1);
      }
      if(done)endCapture(s,true,s.notice);
    }
    async function beginCapture(){
      if(!alive()||block())return;
      stop();warning('');
      const bins=Math.round(100*clamp(originalLength+.7,3,8));
      const s=session={chunks:[],count:0,heard:0,clip:-rate,limit:draft().maxSeconds*rate,first:0,peaks:new Uint8Array(bins)};
      controls();
      $('#takeScript').textContent=caption.value.trim()||line.text;
      root.closest('.dialogBody').scrollTop=0;
      phase.textContent='正在打开麦克风…';
      timer.textContent='00:00.00';level.textContent='';
      $('#micDevice').textContent='首次录音请允许浏览器使用麦克风';
      panel.classList.remove('paused');
      pause.innerHTML=icon('pause',14)+' 暂停';
      finish.disabled=pause.disabled=true;
      cursor.style.left='0%';paintDubWave(liveWave,s.peaks,[],0);
      try{
        if(!context.audioWorklet||!navigator.mediaDevices?.getUserMedia||context.sampleRate!==rate)throw Error();
        if(!worklet)worklet=context.audioWorklet.addModule('/native-voice.js').catch(e=>{worklet=null;throw e;});
        // A permission prompt can outlive this editor. Late streams must be
        // closed by their own request, never attached to a newer recording.
        const request=navigator.mediaDevices.getUserMedia({video:false,audio:{
          ...(micId?{deviceId:{exact:micId}}:{}),sampleRate:rate,channelCount:1,
          echoCancellation:false,autoGainControl:false,noiseSuppression:false
        }}).then(stream=>{
          if(!current(s))return stopTracks(stream);
          s.stream=stream;
          const track=stream.getAudioTracks()[0];
          if(!track||track.readyState==='ended')throw new DOMException('','NotFoundError');
          track.onended=()=>finishCapture(s,'麦克风已断开，请检查设备和录音末尾。');
          // Do not time out a permission prompt. Once the device is open,
          // release it if the audio thread stops delivering samples.
          s.lastSample=performance.now();
          s.watchdog=setInterval(()=>{
            if(!current(s)||s.stopping||s.paused)return;
            if(performance.now()-s.lastSample>=5000)
              endCapture(s,s.count>=min,'没有收到新的声音数据，录音已停止。请检查麦克风。');
          },2500);
          const label=track.label||'系统默认麦克风';
          $('#micDevice').title=$('#micDevice').textContent=label;
        });
        await Promise.all([request,context.resume(),worklet]);
        if(!current(s))return;
        s.input=context.createMediaStreamSource(s.stream);
        s.node=new AudioWorkletNode(context,'filmset-voice',{numberOfOutputs:0,channelCount:1,
          channelCountMode:'explicit',processorOptions:{limit:s.limit}});
        s.node.onprocessorerror=()=>endCapture(s,s.count>=min,'录音中断，请检查麦克风并试听。');
        s.node.port.onmessage=e=>samplesReady(s,e.data);
        s.input.connect(s.node);
      }catch(e){if(current(s))endCapture(s,false,micError(e));}
    }
    record.onclick=beginCapture;
    finish.onclick=()=>{if(session)finishCapture(session);};
    cancel.onclick=()=>{if(session)endCapture(session,false);};
    pause.onclick=()=>{
      const s=session;
      if(!s?.node||s.stopping)return;
      s.paused=!s.paused;
      s.lastSample=performance.now();
      s.node.port.postMessage(s.paused?'pause':'resume');
      s.stream.getAudioTracks()[0].enabled=!s.paused;
      phase.textContent=s.paused?'已暂停':'正在录音';
      panel.classList.toggle('paused',s.paused);
      pause.innerHTML=s.paused?icon('play',14)+' 继续':icon('pause',14)+' 暂停';
    };
    function pointer(e){
      const box=wave.getBoundingClientRect();
      return Math.round(buffer.length*clamp((e.clientX-box.x)/box.width,0,1));
    }
    wave.onpointerdown=e=>{
      if(block()||!buffer||e.button!==0)return;
      const pos=pointer(e);
      dragging=e.target.dataset.bound===undefined?(Math.abs(pos-bounds[0])<Math.abs(pos-bounds[1])?0:1):+e.target.dataset.bound;
      handles[dragging].focus({preventScroll:true});
      wave.setPointerCapture(e.pointerId);
      if(e.target.dataset.bound===undefined)change(dragging,pos);
      e.preventDefault();
    };
    wave.onpointermove=e=>{if(dragging!==undefined&&wave.hasPointerCapture(e.pointerId))change(dragging,pointer(e));};
    wave.onlostpointercapture=()=>dragging=undefined;
    fields.forEach((input,i)=>{
      input.onchange=()=>change(i,Number.isFinite(input.valueAsNumber)?input.valueAsNumber*rate:bounds[i]);
      handles[i].onkeydown=e=>{
        const step=e.shiftKey?rate/10:rate/100;
        const at={ArrowLeft:bounds[i]-step,ArrowRight:bounds[i]+step,Home:0,End:buffer.length}[e.key];
        if(at!==undefined){e.preventDefault();change(i,at);}
      };
    });
    $('#trimReset').onclick=()=>{stop();bounds=[0,buffer.length];update();warning('');};
    $('#trimAuto').onclick=()=>{
      stop();const guess=suggest(buffer);
      if(!guess||guess[1]-guess[0]<min)return warning('未检测到清晰的发声区间，请手动选择。');
      warning('');bounds=guess;update();
      $('#takeHint').textContent='已按音量标出建议范围，保留了前后余量。请试听确认首尾没有被切掉。';
    };
    for(const btn of [compare,listen,tail,join,before,neutral,...(repair?.buttons||[])])btn.onclick=()=>play(btn);
    mode.onchange=stop;
    showPart();
    pick.onclick=()=>picker.click();
    picker.onchange=()=>{if(picker.files[0])load(picker.files[0]);picker.value='';};
    root.ondragover=e=>{if(e.dataTransfer.types.includes('Files')){e.preventDefault();if(!block())drop.classList.add('over');}};
    root.ondragleave=e=>{if(!root.contains(e.relatedTarget))drop.classList.remove('over');};
    root.ondrop=e=>{
      e.preventDefault();drop.classList.remove('over');
      if(block())return;
      if(e.dataTransfer.files.length!==1)return warning('每次请选择一条录音。');
      load(e.dataTransfer.files[0]);
    };
    caption.oninput=controls;
    if($('#takeUndo'))$('#takeUndo').onclick=()=>stage('voice-undo');
    if($('#takeOriginal'))$('#takeOriginal').onclick=()=>stage('voice-original');
    const persist=clip=>savePcm(clip,requests.signal);
    async function stage(action){
      if(block()||action==='voice-stage'&&save.disabled)return;
      stop();saving=true;controls();warning('');
      try{
        const payload={draft:source,n,k};
        if(action==='voice-stage'){
          if(repair?.active())payload.repair=await repair.save(persist);
          if(!audio)audio=await persist(buffer);
          Object.assign(payload,{audio,start:bounds[0],end:bounds[1],text:caption.value.trim()});
        }
        state.voiceDraft=await api(action,payload);
        const scroll=$('#dubLines')?.scrollTop||0;
        dialog.close();
        if(tab==='dubbing'){
          render();$('#dubLines').scrollTop=scroll;
          if(shot===n)document.querySelector(`[data-take="${k}"]`)?.focus({preventScroll:true});
        }
        toast(action==='voice-undo'?'已撤回这一句的草稿':action==='voice-original'?'恢复原录音已加入草稿':'已暂存，当前成片未变。可继续改其他句子。');
      }catch(e){saving=false;if(alive()){controls();warning(e.message);}}
    }
    function guard(e){if(saving)e.preventDefault();}
    dialog.addEventListener('cancel',guard);
    window.addEventListener('pagehide',()=>{
      stop();if(session){release(session);dialog.close();}
    },{signal:requests.signal});
    dialog.addEventListener('close',()=>{
      if(session)release(session);
      requests.abort();stop();joinCache.clear();obs.disconnect();context.close().catch(()=>{});
      dialog.removeEventListener('cancel',guard);
      buffer=oldBuf=otherTake=null;repair?.release();
    },{once:true});
    controls();
    if(direct)beginCapture();
    else{
      microphones();
      if(existing?.take)load(null,existing.take).then(()=>{
        if(!alive()||!buffer||!repair)return;
        if(trial==='movie')repairPublished.click();
        else if(trial==='draft'&&!existing.take.repair)repair.scan();
      });
    }
  }
  // The server keeps the cut fixed while a chat job is using that timeline.
  function syncReview(){
    const wait=$('#voiceChatWait');
    if(!wait)return;
    const t=state.chat?.ticket,locked=!!t?.active;
    const message=locked?(t.phase==='queued'?'批注正在排队':'批注处理中')+'，任务结束后可另存。仍可试听和再改。':'';
    if(wait.textContent!==message)wait.textContent=message;
    wait.hidden=!locked;
    $('#modal [data-do="confirm"]').disabled=locked;
  }
  function review(){
    const d=draft(),dialog=$('#modal');
    if(!draftLabel(d)||locked())return;
    const gaps=(d.pauses||[]).filter(p=>p.changed).map(p=>({...p,isPause:true,text:`${num(p.n)} → ${num(p.next)} 镜间停顿`}));
    for(const p of d.sentencePauses||[])if(p.changed){
      const cue=state.cues.find(q=>q.n===p.n&&q.k===p.nextK);
      const line=d.lines.find(q=>q.n===p.n&&q.k===p.nextK);
      const text=line?.text??cue?.text??'';
      gaps.push({...p,isPause:true,text:`${num(p.n)} 镜 · 第 ${p.k+1} → ${p.nextK+1} 句　${text.slice(0,18)}${text.length>18?'…':''}`});
    }
    const lines=[...d.lines.filter(q=>q.changed),...gaps].sort((a,b)=>a.start-b.start);
    const includes=(row,l)=>row.members?row.members.includes(l.n):row.n===l.n;
    const title=row=>row.last&&row.last!==row.n?`${num(row.n)} → ${num(row.last)} 镜 · 连续试看`:`${num(row.n)} 镜 · ${esc(byId(row.n).title)}`;
    const timing=row=>row.members?.length>1?`时长 ${(row.oldEnd-row.oldStart).toFixed(3)} → ${(row.end-row.start).toFixed(3)} 秒`:
      `起点 ${tc(row.oldStart,true)} → ${tc(row.start,true)}`;
    const body=`<section id="voicePlan">
      <div class="voiceStats">
        <div><small>暂存修改</small><b>${draftLabel(d)}</b></div>
        <div><small>对齐后全片时长</small><b>${tc(d.total,true)}</b></div>
        <div><small>相对当前版</small><b>${diff(d.total-state.total)}</b></div>
      </div>
      ${d.ready?`<video id="voiceProof" controls playsinline preload="metadata" aria-label="对齐后试看"></video>
        <div class="between"><span id="proofLabel"></span><div class="buttons">${small('proofLine','从本句播放')+small('proofFull','从镜头开头播放')}</div></div>`:''}
      <div class="voiceRows">${d.shots.map(row=>`<section>
        <div class="between"><strong>${title(row)}</strong>
        <small>${timing(row)}</small></div>
        ${lines.filter(l=>includes(row,l)).map(l=>`<div class="voiceRow">
          <button data-proofcue="${lines.indexOf(l)}"><b>${l.isPause?icon('pause',15):l.k+1}</b><span>${esc(l.text)}
          <small>${!l.isPause&&row.members?.length>1?num(l.n)+' 镜 · ':''}${l.isPause?'停顿':l.take?.repair?'声音修复':l.take?'重配':'恢复原声'} · ${(l.oldEnd-l.oldStart).toFixed(3)} 秒 → ${(l.end-l.start).toFixed(3)} 秒</small></span>${d.ready?icon('play',15):''}</button>
          <button data-fixcue="${lines.indexOf(l)}">再改</button></div>`).join('')}
        </section>`).join('')}</div>
      <p class="sendInfo">按配音和停顿对齐动画、字幕和声音。录音保持原速，后续镜头自动顺移。${d.ready?'另存后将切换到新成片，可在成片版本切回。':'生成试看不会改变当前成片。'}</p>
      ${state.dubbing.score?'':'<p class="warn">此工程没有独立配乐，重配版只包含旁白。</p>'}
      <button class="clearDraft" id="voiceDiscard">放弃这批草稿</button>
    </section>`;
    modal(d.ready?'核对声画 · 对齐试看':'声画对齐',body,d.ready?'另存并切换版本':'生成对齐试看',
      ()=>run(d.ready?'voice-apply':'voice-align',{draft:d.token,confirmed:d.ready}));
    const video=$('#voiceProof');
    if(video){
      const wait=document.createElement('small');
      wait.id='voiceChatWait';wait.setAttribute('role','status');
      dialog.querySelector('.actions').prepend(wait);
      syncReview();
    }
    let selected=0;
    function fix(i){
      const {n,k}=lines[i];dialog.close();
      if(n!==shot)openDubbing(n);
      dialog.addEventListener('close',()=>lines[i].isPause?editPause(n,n===lines[i].next?k:null):edit(n,k),{once:true});
    }
    function select(i,play,whole=false){
      selected=i;
      const line=lines[i],row=d.shots.find(s=>includes(s,line));
      const from=whole?0:Math.max(0,line.start-row.start-(line.isPause?1.5:.22));
      $('#proofLine').textContent=line.isPause?'从衔接处播放':'从本句播放';
      $('#proofLabel').textContent=line.isPause?(line.next===line.n?
        `${num(line.n)} 镜 · 第 ${line.k+1} → ${line.nextK+1} 句`:line.text):`${num(line.n)} 镜 · 第 ${line.k+1} 句`;
      for(const el of $$('[data-proofcue]')){
        const active=+el.dataset.proofcue===i;
        el.classList.toggle('on',active);
        el.setAttribute('aria-pressed',String(active));
        if(active){
          const list=el.closest('.voiceRows'),r=el.getBoundingClientRect(),box=list.getBoundingClientRect();
          if(r.top<box.top||r.bottom>box.bottom)list.scrollTop+=r.top-box.top-box.height*.35;
        }
      }
      video.pause();
      if(video.dataset.version!==row.preview){
        video.dataset.version=row.preview;
        video.src='/preview/'+row.preview;
      }
      video.currentTime=from;
      if(play)video.play().catch(e=>{if(e.name!=='AbortError')toast('请点击视频播放。');});
    }
    for(const btn of $$('[data-fixcue]'))btn.onclick=()=>fix(+btn.dataset.fixcue);
    for(const btn of $$('[data-proofcue]'))btn.onclick=()=>d.ready?select(+btn.dataset.proofcue,true):fix(+btn.dataset.proofcue);
    if(video){
      select(Math.max(0,lines.findIndex(l=>l.n===shot)),false);
      $('#proofLine').onclick=()=>select(selected,true);
      $('#proofFull').onclick=()=>select(selected,true,true);
      dialog.addEventListener('close',()=>{video.pause();video.removeAttribute('src');video.load();},{once:true});
    }
    $('#voiceDiscard').onclick=()=>{
      dialog.close();
      dialog.addEventListener('close',()=>modal('放弃配音草稿？',`<p>将移除这批暂存修改（${draftLabel(d)}）。原始录音和已保存的版本都会保留。</p>`,
        '放弃草稿',async()=>{state.voiceDraft=await api('voice-discard',{draft:d.token});render();}),{once:true});
    };
  }
  return {button,footer,bind,review,syncReview};
})();
