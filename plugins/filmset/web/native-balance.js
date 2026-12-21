'use strict';
// Measure the same takes, restorations and trims that the user hears in
// the join player. Only the final explicit confirmation can change a draft.
window.voiceBalance=(()=>{
  const rate=48000;
  const key=q=>q.n+':'+q.k;
  const signed=n=>(n>0?'+':'')+n.toFixed(1)+' dB';
  function meter(cues,draft,read,batch=false){
    const byCue=new Map(draft.lines.map(l=>[key(l),l]));
    const skipped=new Set(),levels=new Map();
    if(batch)cues.forEach((q,i)=>{
      const l=byCue.get(key(q));
      if(l?.changed&&l.take)skipped.add(i);
    });
    async function estimate(i){
      const q=cues[i],l=byCue.get(key(q));
      if(l?.changed&&l.take){
        const t=l.take,b=await read('/take/'+t.audio+'.wav');
        return voiceLevels.measure(b.getChannelData(0),t.start,t.end);
      }
      const route=l?.changed&&l.applied?'original':'voice';
      const buffer=await read('/dubbing/'+route+'/'+q.n+'/'+q.k+'.wav');
      return voiceLevels.measure(buffer.getChannelData(0));
    }
    function value(i){
      if(!levels.has(i))levels.set(i,estimate(i).catch(e=>{levels.delete(i);throw e;}));
      return levels.get(i);
    }
    // If an entire passage consists of new recordings, there are no kept
    // neighbours to aim at. A single median for the run avoids two adjacent
    // takes exchanging their levels on every pass.
    const groups=new Map();
    async function passage(i){
      if(groups.has(i))return groups.get(i);
      let start=i,end=i;
      while(skipped.has(start-1)&&cues[start].a-cues[start-1].b<=3)start--;
      while(skipped.has(end+1)&&cues[end+1].a-cues[end].b<=3)end++;
      const values=[];
      for(let j=start;j<=end;j++){
        const level=await value(j);
        if(Number.isFinite(level))values.push(level);
      }
      values.sort((a,b)=>a-b);
      const last=values.length-1;
      const ref=last>0?(values[last>>1]+values[Math.ceil(last/2)])/2:null;
      for(let j=start;j<=end;j++)groups.set(j,ref);
      return ref;
    }
    return async line=>{
      const i=cues.findIndex(q=>q.n===line.n&&q.k===line.k);
      if(i<0)throw Error('找不到本句旁白。');
      const sides=voiceLevels.anchors(cues,i,skipped);
      const refs=await Promise.all(sides.map(g=>Promise.all(g.map(value))));
      const target=voiceLevels.target(refs)??(batch?await passage(i):null);
      if(target===null)throw Error('附近没有足够的参考人声，建议手动调节。');
      return target;
    };
  }
  async function open(draft,save,finish){
    const lines=draft.lines.filter(l=>l.changed&&l.take);
    if(!lines.length)return;
    const dialog=$('#modal'),{shots,cues}=state;
    modal(`平衡音量 · ${lines.length} 句`,`<section id="balancePanel">
      <div class="between balanceHead"><b id="balanceState" role="status">正在比较前后句…</b>
        <label><input id="balanceAll" type="checkbox" disabled> 全选</label></div>
      <progress max="${lines.length}" value="0"></progress>
      <small>按前后人声估算。默认勾选相差至少 1.2 分贝的句子，保留语气轻重。点「调后」试听本句和已勾选的相邻句。</small>
      <div id="balanceRows">${lines.map((l,i)=>`<div class="balanceRow" data-volume="${i}">
        <label><input type="checkbox" disabled><span><b>${num(l.n)} 镜 · 第 ${l.k+1} 句</b>
          <small title="${esc(l.text)}">${esc(l.text)}</small></span></label>
        <span class="balanceAmount">待比较</span>
        <div class="balancePlay"><button type="button" data-sound="before" disabled>${icon('play',12)} 调前</button>
          <button type="button" data-sound="after" disabled>${icon('play',12)} 调后</button></div></div>`).join('')}</div>
      <small id="balanceHint" role="status"></small>
      <p id="balanceError" class="warn" role="alert" hidden></p>
    </section>`,'暂存音量',()=>stage());
    const panel=$('#balancePanel'),hint=$('#balanceHint'),headline=$('#balanceState'),error=$('#balanceError');
    const bar=panel.querySelector('progress'),bulk=$('#balanceAll'),confirm=$('#modal [data-do="confirm"]');
    const controller=new AbortController(),{signal}=controller;
    const context=new AudioContext({sampleRate:rate});
    const alive=()=>dialog.open&&panel.isConnected&&!signal.aborted;
    const description='只调整勾选的草稿，保留裁剪、字幕和喷麦修复。暂存后请重新生成对齐试看。';
    hint.textContent=description;
    const entries=lines.map((l,i)=>{
      const row=panel.querySelector(`[data-volume="${i}"]`);
      return {l,row,t:l.take,box:row.querySelector('input'),amount:row.querySelector('.balanceAmount')};
    });
    const byCue=new Map(entries.map(e=>[key(e.l),e]));
    const waves=new Map(),cacheLimit=rate*90;
    let cached=0,saving=false,complete=false,playing,node;
    confirm.disabled=true;
    function stop(){
      if(playing){
        playing.btn.innerHTML=playing.label;
        playing.btn.removeAttribute('aria-pressed');
      }
      playing=null;hint.textContent=description;hint.classList.remove('playing');
      if(node){node.onended=null;node.stop();node.disconnect();node=null;}
    }
    const guard=e=>{if(saving)e.preventDefault();};
    dialog.addEventListener('cancel',guard);
    dialog.addEventListener('close',()=>{
      dialog.removeEventListener('cancel',guard);
      controller.abort();stop();waves.clear();context.close().catch(()=>{});
    },{once:true});
    async function read(url){
      if(waves.has(url))return waves.get(url);
      const r=await fetch(url,{signal,cache:'no-store'});
      if(!r.ok)throw Error('未能读取旁白。');
      const b=voiceRepair.pcm(context,await r.arrayBuffer());
      if(!b)throw Error('无法读取 48 kHz 单声道旁白。');
      if(!waves.has(url)&&b.length<=cacheLimit){
        while(cached+b.length>cacheLimit){
          const first=waves.keys().next().value;
          cached-=waves.get(first).length;waves.delete(first);
        }
        waves.set(url,b);cached+=b.length;
      }
      return b;
    }
    const take=id=>read('/take/'+id+'.wav');
    const target=meter(cues,draft,read,true);
    const checked=()=>entries.filter(e=>e.available&&e.box.checked);
    function update(){
      const chosen=checked(),n=chosen.length;
      const available=entries.filter(e=>e.available).length;
      const failed=entries.filter(e=>e.failed).length;
      bulk.disabled=!complete||saving||available===0;
      bulk.checked=n>0&&n===available;bulk.indeterminate=n>0&&n<available;
      confirm.disabled=!complete||saving||!n;
      confirm.textContent=saving?'正在暂存…':n?`暂存 ${n} 句音量`:'暂存音量';
      if(complete&&!saving)headline.textContent=`已检查 ${lines.length} 句 · 勾选 ${n} 句`+(failed?` · 跳过 ${failed} 句`:'');
      for(const e of entries){
        e.row.classList.toggle('on',e.box.checked);
        e.box.disabled=saving||!complete||!e.available;
        const [before,after]=e.row.querySelectorAll('button');
        before.disabled=!complete||saving;
        after.disabled=!complete||saving||!e.available;
      }
      for(const btn of $$('#modal [data-do="dismiss"]'))btn.disabled=saving;
    }
    // Always rebuild from the dry recording. A previously repaired line
    // keeps its marks, strength and raw source, even across multiple passes.
    async function adjust(e,gain){
      const fx=e.t.repair,raw=await take(fx?.source||e.t.audio);
      const result=await voiceRepair.compute({samples:raw.getChannelData(0).slice(),
        bounds:[e.t.start,e.t.end],regions:fx?.regions||[],level:fx?.level||2,
        balance:true,dbGain:gain},signal);
      const b=context.createBuffer(1,raw.length,rate);
      b.copyToChannel(result.samples,0);
      return b;
    }
    async function compare(e){
      const {t,l}=e,ref=await target(l),current=await take(t.audio);
      const base=t.repair?.dbGain?await adjust(e,0):current;
      const plan=voiceLevels.propose(base.getChannelData(0),t.start,t.end,ref);
      const heard=voiceLevels.measure(current.getChannelData(0),t.start,t.end);
      if(!plan||heard===null)throw Error('可用人声太短或太轻。');
      e.gain=plan.gain;
      const delta=Math.round(10*(e.gain-(t.repair?.dbGain||0)))/10;
      e.available=!!delta;
      e.box.checked=e.available&&Math.abs(ref-heard)>=1.2;
      e.amount.textContent=e.available?signed(delta):'保持';
      e.amount.title=`人声估算与前后句相差 ${Math.abs(ref-heard).toFixed(1)} 分贝，调整后总增益 ${signed(e.gain)}`;
    }
    async function listen(e,btn){
      if(saving||!complete)return;
      const same=playing?.btn===btn;
      stop();error.hidden=true;
      if(same)return;
      const after=btn.dataset.sound==='after',id=playing={btn,label:btn.innerHTML};
      btn.setAttribute('aria-pressed','true');btn.innerHTML=icon('pause',12)+' 停止';
      hint.classList.add('playing');hint.textContent='正在准备前后句…';
      try{
        await context.resume();
        const group=voiceNeighbours(cues,draft,e.l.n,e.l.k);
        if(after)for(const part of group){
          if(playing!==id||!part)continue;
          const entry=byCue.get(key(part.cue));
          if(entry&&(entry===e||entry.box.checked)){
            const t=entry.t;
            part.selection={buffer:await adjust(entry,entry.gain),bounds:[t.start,t.end]};
          }
        }
        if(playing!==id)return;
        const mix=await voiceSequence(context,shots,group,null,'all',src=>src.pause?voicePauses.audio(context,src.pause,read):src.take?take(src.take):
          read(src.original?'/dubbing/original/'+src.original.join('/')+'.wav':'/dubbing/voice/'+src.shot+'.wav'));
        if(playing!==id)return;
        node=context.createBufferSource();node.buffer=mix.buffer;node.connect(context.destination);
        node.onended=()=>{if(playing===id)stop();};node.start();
        hint.textContent=`正在连听 · ${num(e.l.n)} 镜第 ${e.l.k+1} 句 · ${after?'调整后':'调整前'}`;
      }catch(err){
        if(playing===id){stop();error.textContent=err.message;error.hidden=false;}
      }
    }
    async function stage(){
      const selected=checked();
      if(saving||!complete||!selected.length||!alive())return;
      stop();saving=true;update();error.hidden=true;
      bar.max=selected.length;bar.value=0;
      const items=[];
      try{
        for(const e of selected){
          headline.textContent=`正在准备录音 ${items.length+1} / ${selected.length}`;
          const buffer=await adjust(e,e.gain);
          const audio=await save(buffer,signal);
          items.push({n:e.l.n,k:e.l.k,gain:e.gain,audio});
          bar.value=items.length;
        }
        headline.textContent='正在一起暂存…';
        const view=await api('voice-balance',{draft:draft.token,items});
        dialog.close();
        finish(view,`已平衡 ${items.length} 句音量，成片未变。请重新生成对齐试看。`);
      }catch(err){
        if(!alive())return;
        saving=false;bar.max=bar.value=entries.length;update();
        error.textContent=err.message;error.hidden=false;
      }
    }
    bulk.onchange=()=>{
      stop();
      for(const e of entries)if(e.available)e.box.checked=bulk.checked;
      update();
    };
    for(const e of entries){
      e.box.onchange=()=>{stop();update();};
      for(const btn of e.row.querySelectorAll('button'))btn.onclick=()=>listen(e,btn);
    }
    for(const [i,e] of entries.entries()){
      if(!alive())return;
      headline.textContent=`正在比较前后句 ${i+1} / ${lines.length}`;
      try{await compare(e);}
      catch(err){
        if(!alive())return;
        e.failed=true;e.amount.textContent='跳过';
        const why=document.createElement('small');
        why.textContent=err.message;e.row.append(why);
      }
      bar.value=i+1;
    }
    if(alive()){complete=true;update();}
  }
  return {meter,open};
})();
