'use strict';
// Keep all changes private to this dialog until the user saves the batch.
// Deltas are whole video frames. The original cue gap can be fractional.
window.voicePauses=(()=>{
  const rate=48000,frame=1600;
  const sec=samples=>(samples/rate).toFixed(3);
  const length=(p,f)=>p.samples+(f-p.frames)*frame;
  const inside=p=>p.n===p.next;
  const key=p=>inside(p)?`${p.n}:${p.k}`:String(p.n);
  const label=p=>inside(p)?`第 ${p.k+1} → ${p.nextK+1} 句`:`${num(p.n)} → ${num(p.next)}`;
  const closest=(list,n)=>list.find(p=>p.n===n)||list.find(p=>p.next===n);

  function button(draft,n){
    const p=closest(draft.pauses,n);
    return `<button id="editPauses">${icon('pause',13)} 镜间停顿
      <span>${p?`${label(p)} · ${sec(p.samples)} 秒`:'选择镜头'}</span>${icon('forward',14)}</button>`;
  }

  function marker(p){
    const title=`调整第 ${p.k+1} 句和第 ${p.nextK+1} 句之间的停顿`;
    return `<button data-sentence-pause="${p.k}" class="sentenceGap ${p.changed?'pending':p.savedFrames?'applied':''}"
      aria-label="${title}，${sec(p.samples)} 秒" title="${title}">${icon('pause',10)}
      ${p.changed?'已暂存':p.savedFrames?'已调整':'停顿'} ${sec(p.samples)} 秒</button>`;
  }

  // Use the exact same gap PCM as the exported narration, including any
  // <1 frame compensation after the preceding replacement take.
  async function audio(context,p,read){
    const route=inside(p)?`${p.n}/${p.k}`:p.n;
    const clip=p.samples>p.pad?await read(`/dubbing/pause/${route}/${p.frames}.wav`):null;
    if((clip?.length||0)+p.pad!==p.samples)throw Error('停顿长度已变，请刷新后重试。');
    if(!p.pad)return clip;
    const out=context.createBuffer(1,p.samples,rate);
    if(clip)out.getChannelData(0).set(clip.getChannelData(0),p.pad);
    return out;
  }

  // For a group of edits, compare all adjacent changed pauses at once.
  // When editing just one gap, include one more sentence on either side.
  function passage(cues,draft,p,list,framesOf,compare,extend){
    const local=inside(p),byCue=new Map(list.map(g=>[g.k,g]));
    const pause=g=>{
      const frames=compare?g.savedFrames:framesOf(g);
      return {...g,frames,samples:length(g,frames)};
    };
    if(!local){
      const [,left,right]=voiceNeighbours(cues,draft,p.n,p.k);
      return {group:[null,{...left,pause:pause(p)},right],focus:.5};
    }
    const here=cues.filter(q=>q.n===p.n);
    let from=p.k,to=p.nextK;
    if(extend){
      const edited=g=>g&&(framesOf(g)!==g.savedFrames||g.changed);
      while(edited(byCue.get(from-1)))from--;
      while(edited(byCue.get(to)))to++;
      if(from===p.k&&to===p.nextK){from=Math.max(0,from-1);to=Math.min(here.length-1,to+1);}
    }
    const group=[null];
    for(const cue of here.slice(from,to+1)){
      const line=draft.lines.find(l=>l.n===cue.n&&l.k===cue.k);
      const g=byCue.get(cue.k);
      const join=g&&cue.k<to?pause(g):null;
      group.push({cue,line,pause:join});
    }
    return {group,focus:p.k-from+.5,from,to};
  }

  function open(draft,n,finish,k=null){
    const local=k!==null;
    const list=local?draft.sentencePauses.filter(p=>p.n===n):draft.pauses;
    const dialog=$('#modal'),pending=new Map();
    let p=local?list.find(g=>g.k===k):closest(list,n)||list[0];
    if(!p)return toast('这里没有可调整的停顿。');
    let f=p.frames,saving=false;
    const body=`<section id="pausePanel">
      <div class="pauseNav">
        <button id="pausePrev" aria-label="上一处">${icon('back',16)}<span>上一处</span></button>
        <select id="pausePair" aria-label="${local?'相邻两句':'相邻镜头'}">${list.map(g=>`<option value="${key(g)}"></option>`).join('')}</select>
        <button id="pauseNext" aria-label="下一处"><span>下一处</span>${icon('forward',16)}</button>
      </div>
      <div class="pauseContext">
        <div><b id="pauseFrom"></b><p id="pauseTail"></p></div>
        <div><b id="pauseTo"></b><p id="pauseHead"></p></div>
      </div>
      <div class="pauseWave"><canvas id="pauseWave" aria-hidden="true"></canvas>
        <i id="pauseBand" hidden></i><i id="pauseNeedle" hidden></i></div>
      <div class="between pauseBar">
        <div><button id="pausePlay">${icon('play',13)} 试听调整</button>
          <button id="pauseBefore">${icon('play',13)} 对照原停顿</button></div>
        <div>${local?`<select id="pauseScope" aria-label="试听范围">
          <option value="edge">只听衔接</option><option value="pair">完整两句</option>
          <option value="passage">连听本段</option></select>`:
          '<label><input type="checkbox" id="pauseWhole">完整两句</label>'}
          <label><input type="checkbox" id="pauseLoop">循环</label></div>
      </div>
      <small id="pauseStatus" role="status"></small>
      <section class="pauseControls">
        <div class="between"><label for="pauseSeconds">两句间的停顿</label><small id="pauseDelta"></small></div>
        <div class="pauseSteps">
          <button data-frames="-3">−0.1 秒</button><button data-frames="-1">−1 帧</button>
          <label><input id="pauseSeconds" type="number" inputmode="decimal" step="any" aria-describedby="pauseLimits"> 秒</label>
          <button data-frames="1">+1 帧</button><button data-frames="3">+0.1 秒</button>
        </div>
        <input type="range" id="pauseRange" step="1" aria-label="拖动调整停顿">
        <div class="between"><small id="pauseLimits"></small><span>
          <button id="pauseInitial">恢复初始</button><button id="pauseReset">还原本处</button></span></div>
      </section>
      <small id="pauseNote">每帧约 0.033 秒。只缩短${local?'两句之间':'镜头交界处'}的低音量部分，保留两侧字音。可连续改多处后一起暂存。</small>
      <p class="warn" role="alert" id="pauseError" hidden></p>
    </section>`;
    modal(local?`第 ${num(n)} 镜 · 句间停顿`:'镜间停顿',body,'暂存停顿',()=>save());
    const panel=$('#pausePanel'),confirm=$('#modal [data-do="confirm"]'),pair=$('#pausePair');
    const seconds=$('#pauseSeconds'),slider=$('#pauseRange'),status=$('#pauseStatus'),error=$('#pauseError');
    const before=$('#pauseBefore'),play=$('#pausePlay'),loop=$('#pauseLoop'),whole=$('#pauseWhole');
    const scope=$('#pauseScope');
    if(scope&&p.changed&&list.some(g=>g.changed&&Math.abs(g.k-p.k)===1))scope.value='passage';
    const canvas=$('#pauseWave'),needle=$('#pauseNeedle'),band=$('#pauseBand');
    const context=new AudioContext({sampleRate:rate}),cache=new Map(),controller=new AbortController();
    const alive=()=>dialog.open&&panel.isConnected&&!controller.signal.aborted;
    const framesOf=g=>pending.get(key(g))?.frames??g.frames;
    const extended=()=>scope?.value==='passage';
    const full=()=>local?scope.value!=='edge':whole.checked;
    const sequenceFor=compare=>passage(state.cues,draft,p,list,framesOf,compare,extended());
    function hint(){
      if(extended()){
        const {from,to}=sequenceFor(false);
        return `连听第 ${from+1}–${to+1} 句，对照时还原这段的所有停顿。`;
      }
      return full()?'连听前后两句，含已暂存的配音。':'连听前后各约 1.5 秒，含已暂存的配音。';
    }
    let node,playing,raf,timer,wave,sequence=0,replay=false;
    function problem(message=''){error.hidden=!message;error.textContent=message;}
    function stop(){
      ++sequence;clearTimeout(timer);cancelAnimationFrame(raf);replay=false;
      if(node){node.onended=null;node.stop();node.disconnect();node=null;}
      if(playing){playing.btn.innerHTML=playing.label;playing.btn.removeAttribute('aria-pressed');playing=null;}
      needle.hidden=true;status.textContent=hint();
    }
    const guard=e=>{if(saving)e.preventDefault();};
    dialog.addEventListener('cancel',guard);
    const observer=new ResizeObserver(()=>draw());
    observer.observe(canvas);
    dialog.addEventListener('close',()=>{
      dialog.removeEventListener('cancel',guard);
      controller.abort();observer.disconnect();stop();cache.clear();context.close().catch(()=>{});
    },{once:true});

    function read(url){
      if(cache.has(url))return cache.get(url);
      if(cache.size>=5)cache.delete(cache.keys().next().value);
      const pending=fetch(url,{signal:controller.signal,cache:'no-store'}).then(async r=>{
        if(!r.ok)throw Error('无法读取相邻旁白，请重新打开配音页。');
        const clip=voiceRepair.pcm(context,await r.arrayBuffer());
        if(!clip)throw Error('无法读取 48 kHz 单声道旁白。');
        return clip;
      }).catch(e=>{cache.delete(url);throw e;});
      cache.set(url,pending);
      return pending;
    }
    function draw(){
      const duration=wave?.duration||1;
      paintDubWave(canvas,wave?.peaks,[],duration,'#84d8ca');
      band.hidden=!wave?.gap;
      if(!band.hidden){
        const {start,end}=wave.gap;
        band.style.left=100*start/wave.length+'%';
        band.style.width=100*(end-start)/wave.length+'%';
      }
    }
    async function preview(btn=null){
      const toggle=playing?.btn===btn;
      stop();problem();
      if(saving)return;
      if(toggle){if(btn===before)schedule();return;}
      const id=sequence,compared=btn===before;
      const {group,focus}=sequenceFor(compared);
      const current=()=>alive()&&sequence===id;
      try{
        if(btn){
          playing={btn,label:btn.innerHTML};
          btn.innerHTML=icon('pause',13)+' 停止';btn.setAttribute('aria-pressed','true');
          status.textContent='正在准备前后两句…';
          await context.resume();
          if(!current())return;
        }
        const mix=await voiceSequence(context,state.shots,group,null,full()?'all':'out',src=>{
          if(src.pause)return audio(context,src.pause,read);
          if(src.take)return read(`/take/${src.take}.wav`);
          if(src.original)return read(`/dubbing/original/${src.original.join('/')}.wav`);
          return dubSession?.voice(src.shot)||read(`/dubbing/voice/${src.shot}.wav`);
        });
        if(!current())return;
        const {buffer,spans}=mix;
        wave={peaks:dubPeaks(buffer,240),duration:buffer.duration,length:buffer.length,gap:spans.find(s=>s.side===focus)};
        draw();
        if(!btn)return;
        node=context.createBufferSource();node.buffer=buffer;node.connect(context.destination);
        node.loop=loop.checked;
        node.onended=()=>{if(current()){stop();if(compared)schedule();}};
        const start=context.currentTime;node.start(start);
        status.textContent=`${compared?'原停顿':'调整后'} · ${sec(length(p,compared?p.savedFrames:f))} 秒　${hint()}`;
        needle.hidden=false;
        function tick(){
          if(!current())return;
          const t=context.currentTime-start;
          needle.style.left=100*(node.loop?t%buffer.duration:Math.min(t,buffer.duration))/buffer.duration+'%';
          raf=requestAnimationFrame(tick);
        }
        tick();
      }catch(e){if(current()){stop();problem(e.message);}}
    }
    function schedule(){
      // While looping, restart the adjusted pair after the slider settles.
      // A change of shot, a manual stop or a closed dialog cancels playback.
      const again=!!(loop.checked&&(playing||replay));
      stop();replay=again;wave=null;draw();
      timer=setTimeout(()=>preview(replay&&loop.checked?play:null),150);
    }
    function describe(g,i){
      const marker=pending.has(key(g))?'● ':g.changed?'已暂存 · ':g.savedFrames?'已调整 · ':'';
      pair.options[i].textContent=`${marker}${label(g)}　${sec(length(g,framesOf(g)))} 秒`;
    }
    function update(frames,typing=false,requested=null){
      if(saving)return;
      f=clamp(frames,p.minFrames,p.maxFrames);
      if(f===p.frames)pending.delete(key(p));
      else pending.set(key(p),{n:p.n,next:p.next,frames:f,...(local?{k:p.k,nextK:p.nextK}:{})});
      describe(p,pair.selectedIndex);
      if(!typing)seconds.value=sec(length(p,f));
      const initial=sec(length(p,p.savedFrames)),now=sec(length(p,f));
      if(f>+slider.max)slider.max=Math.min(p.maxFrames,f+15);
      slider.value=f;slider.setAttribute('aria-valuetext',now+' 秒');
      slider.title=`拖动可调至 ${sec(length(p,+slider.max))} 秒，更长可直接输入秒数`;
      const delta=f-p.savedFrames,notice=$('#pauseDelta');
      notice.textContent=`原 ${initial} 秒${delta?' · '+(delta>0?'+':'−')+sec(Math.abs(delta)*frame)+' 秒':' · 未调整'}`;
      const low=sec(length(p,p.minFrames)),high=sec(length(p,p.maxFrames));
      const snapped=requested!==null&&Math.abs(requested-Number(now))>=.0005;
      $('#pauseLimits').textContent=snapped?
        (frames<p.minFrames?'为保留字音，最短 ':frames>p.maxFrames?'最长 ':'按帧取整为 ')+now+' 秒':
        `最短 ${low} 秒 · 可延长至 ${high} 秒`;
      for(const b of $$('[data-frames]'))b.disabled=+b.dataset.frames<0?f===p.minFrames:f===p.maxFrames;
      $('#pauseReset').disabled=!delta;
      $('#pauseInitial').hidden=!p.savedFrames;
      $('#pauseInitial').textContent=`恢复初始 ${sec(length(p,0))} 秒`;
      $('#pauseInitial').disabled=!f;
      confirm.textContent=pending.size?`暂存 ${pending.size} 处停顿`:'暂存停顿';
      confirm.disabled=!pending.size;
      problem();schedule();
    }
    function changePair(g){
      if(!g||saving)return;
      stop();if(!local)cache.clear();p=g;pair.value=key(p);
      const i=list.indexOf(p);
      $('#pausePrev').disabled=i===0;$('#pauseNext').disabled=i===list.length-1;
      const entries=voiceNeighbours(state.cues,draft,p.n,p.k);
      const words=e=>e.line?.text??e.cue.text;
      $('#pauseFrom').textContent=local?`第 ${p.k+1} 句`:`${num(p.n)} 镜 · 末句`;
      $('#pauseTo').textContent=local?`第 ${p.nextK+1} 句`:`${num(p.next)} 镜 · 首句`;
      const tail=words(entries[1]),head=words(entries[2]);
      $('#pauseTail').textContent=tail.length>38?'…'+tail.slice(-38):tail;
      $('#pauseHead').textContent=head.length>38?head.slice(0,38)+'…':head;
      $('#pauseTail').title=tail;$('#pauseHead').title=head;
      seconds.min=sec(length(p,p.minFrames));seconds.max=sec(length(p,p.maxFrames));
      // Reserve the slider for short pauses. Longer holds remain editable in seconds.
      slider.min=p.minFrames;
      slider.max=Math.min(p.maxFrames,Math.max(45,Math.ceil((3*rate-length(p,0))/frame),framesOf(p)+15));
      update(framesOf(p));
    }
    async function save(){
      if(saving||!pending.size)return;
      stop();problem();saving=true;panel.inert=true;confirm.disabled=true;
      const dismiss=$$('#modal [data-do="dismiss"]');
      dismiss.forEach(b=>b.disabled=true);
      try{
        const result=await api('voice-pauses',{draft:draft.token,items:[...pending.values()]});
        dialog.close();
        finish(result,result.pauseCount?`已暂存 ${result.pauseCount} 处停顿，可在「声画对齐」中试看。`:'已还原停顿，其他配音草稿保留。');
      }catch(e){
        problem(e.message);saving=false;panel.inert=false;confirm.disabled=false;
        dismiss.forEach(b=>b.disabled=false);
      }
    }
    list.forEach(describe);
    pair.onchange=()=>changePair(list[pair.selectedIndex]);
    $('#pausePrev').onclick=()=>changePair(list[pair.selectedIndex-1]);
    $('#pauseNext').onclick=()=>changePair(list[pair.selectedIndex+1]);
    $('#pauseReset').onclick=()=>update(p.savedFrames);
    $('#pauseInitial').onclick=()=>update(0);
    for(const b of $$('[data-frames]'))b.onclick=()=>update(f+Number(b.dataset.frames));
    slider.oninput=()=>update(+slider.value);
    seconds.oninput=()=>{
      const value=seconds.valueAsNumber;
      if(Number.isFinite(value))update(Math.round((value*rate-length(p,0))/frame),true,value);
    };
    seconds.onblur=()=>{seconds.value=sec(length(p,f));};
    seconds.onkeydown=e=>{
      if(e.key==='Enter'){e.preventDefault();seconds.blur();}
      if(e.key==='ArrowUp'||e.key==='ArrowDown'){e.preventDefault();update(f+(e.key==='ArrowUp'?1:-1));}
    };
    play.onclick=()=>preview(play);
    before.onclick=()=>preview(before);
    loop.onchange=()=>{if(node)node.loop=loop.checked;};
    (scope||whole).onchange=schedule;
    changePair(p);
  }
  return {open,button,marker,audio,passage};
})();
