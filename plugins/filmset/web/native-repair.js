'use strict';
// Browser-only audition. The editor owns recording, trim points and the
// save action. A repair keeps a dry source and a separate rendered clip.
window.voiceRepair=(()=>{
  const rate=48000;
  const secs=n=>(n/rate).toFixed(3);
  function markup(balance){
    return `<section id="fixBox" aria-label="声音修复">
      <div class="fixBar">
        <button type="button" id="fixScan">修复喷麦</button>
        <label id="fixPower" hidden>强度 <select id="fixLevel" aria-label="修复强度">
          <option value="1">轻柔</option><option value="2" selected>标准</option><option value="3">加强</option>
        </select></label>
        <label id="fixCompareLevel" title="按当前成片中的人声音量调整整条录音，保留峰值余量">
          <input type="checkbox" id="fixMatch">匹配原句音量 ${balance?'':'<span id="fixDb"></span>'}
        </label>
        <button type="button" id="fixUndo" hidden>撤销修复</button>
      </div>
      ${balance?`<div id="fixVolume" class="fixBar" role="group" aria-label="本句音量">
        <button type="button" id="fixBalance" title="比较保留选段与附近的人声，按前后句确定本句音量">匹配前后句</button>
        <div class="fixStepper">
          <button type="button" id="fixLess" aria-label="降低 0.5 分贝">−</button>
          <output id="fixDb" aria-label="音量调整值">0.0 dB</output>
          <button type="button" id="fixMore" aria-label="提高 0.5 分贝">+</button>
        </div>
        <button type="button" id="fixResetVolume" title="只还原音量，保留喷麦修复">还原音量</button>
        <small id="fixVolumeNote" hidden></small>
      </div>`:''}
      <div id="fixDetail" hidden>
        <small id="fixMessage" role="status"></small>
        <div class="fixBar">
          <select id="fixSpot" aria-label="试听修复位置"></select>
          <button type="button" id="fixDry">${icon('play',13)} 修复前</button>
          <button type="button" id="fixWet">${icon('play',13)} 修复后</button>
          <button type="button" id="fixMark" aria-pressed="false">手动标记</button>
          <button type="button" id="fixRemove">移除这处</button>
        </div>
      </div>
    </section>`;
  }

  // Reading the local PCM directly avoids a browser-dependent rescale of
  // positive samples when a repaired clip is saved back to 16/24-bit WAV.
  function pcm(context,bytes){
    const v=new DataView(bytes);
    if(v.byteLength<44||v.getUint32(0)!==0x52494646||v.getUint32(8)!==0x57415645)return null;
    let width=0;
    for(let i=12;i+8<=v.byteLength;){
      const tag=v.getUint32(i),size=v.getUint32(i+4,true),data=i+8;
      if(data+size>v.byteLength)return null;
      if(tag===0x666d7420&&size>=16){
        const format=v.getUint16(data,true);
        if(format!==1&&!(format===65534&&size>=40&&v.getUint16(data+24,true)===1))return null;
        if(v.getUint16(data+2,true)!==1||v.getUint32(data+4,true)!==rate)return null;
        width=v.getUint16(data+14,true)/8;
      }else if(tag===0x64617461&&(width===2||width===3)&&size&&size%width===0){
        const buf=context.createBuffer(1,size/width,rate),out=buf.getChannelData(0);
        for(let j=0,p=data;j<out.length;j++,p+=width){
          out[j]=width===2?v.getInt16(p,true)/32768:(v.getUint16(p,true)+v.getInt8(p+2)*65536)/8388608;
        }
        return buf;
      }
      i=data+size+(size&1);
    }
    return null;
  }
  function compute(job,signal){
    return new Promise((resolve,reject)=>{
      if(signal.aborted)return reject(new Error('编辑窗口已关闭'));
      const worker=new Worker('/native-depop.js');
      function cleanup(){worker.terminate();signal.removeEventListener('abort',cancel);}
      function cancel(){cleanup();reject(new Error('已取消修复'));}
      signal.addEventListener('abort',cancel,{once:true});
      worker.onmessage=({data})=>{
        cleanup();
        if(data.error)reject(new Error(data.error));else resolve(data);
      };
      worker.onerror=()=>{cleanup();reject(new Error('无法启动本地修复，请刷新片场后重试。'));};
      const transfers=[job.samples.buffer];
      if(job.reference)transfers.push(job.reference.buffer);
      try{worker.postMessage(job,transfers);}catch(e){cleanup();reject(e);}
    });
  }

  function attach({context,signal,alive,blocked,busy,stop,read,published,output,bounds,target,line}){
    const wave=$('#takeWave'),box=$('#fixBox'),details=$('#fixDetail'),message=$('#fixMessage');
    const level=$('#fixLevel'),match=$('#fixMatch'),gain=$('#fixDb'),scan=$('#fixScan'),undo=$('#fixUndo');
    const spot=$('#fixSpot'),mark=$('#fixMark'),remove=$('#fixRemove'),dry=$('#fixDry'),wet=$('#fixWet');
    const balanceBtn=$('#fixBalance'),less=$('#fixLess'),more=$('#fixMore'),restore=$('#fixResetVolume');
    const layer=document.createElement('div');
    layer.className='fixMarks';layer.setAttribute('aria-hidden','true');wave.prepend(layer);
    let state,marking=false,drag,point;
    const active=()=>!!state&&(!!state.dbGain||state.regions.length>0);
    const selected=()=>state?.regions[+spot.value];
    function setSource(buffer,key,config,fromMovie,snapshot){
      state=snapshot||{raw:config?null:buffer,source:config?.source||key,fromMovie,
        level:config?.level||2,regions:config?.regions||[],dbGain:config?.dbGain??null,
        balance:!!config?.balance,open:!!config,length:buffer.length};
      marking=false;drag=null;update();
    }
    async function raw(){
      const s=state;
      if(!s.raw){
        const buf=await read('/take/'+s.source+'.wav','无法读取修复前的录音。');
        if(buf.length!==s.length)throw Error('修复前后的录音长度不一致。');
        s.raw=buf;
      }
      return s.raw;
    }
    // A level comparison holds the performance and any pop repairs fixed.
    // The existing dry/wet buttons intentionally include both effects.
    async function withoutGain(){
      const current=state;
      const original=await raw();
      if(!current.regions.length||!alive())return original;
      if(current.neutral)return current.neutral;
      const result=await compute({samples:original.getChannelData(0).slice(),bounds:bounds().slice(),
        level:current.level,regions:current.regions,dbGain:null},signal);
      const b=context.createBuffer(1,original.length,rate);
      b.copyToChannel(result.samples,0);
      current.neutral=b;
      return b;
    }
    async function save(persist){
      if(!active())return;
      if(!state.source)state.source=await persist(await raw());
      const {source,regions,dbGain,level}=state;
      return {version:1,source,regions,dbGain,level,...(state.balance?{balance:true}:{})};
    }
    function show(){
      if(!state)return;
      mark.setAttribute('aria-pressed',String(marking));
      mark.textContent=marking?'取消标记':'手动标记';
      wave.classList.toggle('marking',marking);
      if(marking)wave.tabIndex=0;else wave.removeAttribute('tabindex');
      const count=state.regions.length;
      let hint=count?`已标记 ${count} 处 · 选择位置可对比，试听衔接会用修复结果。`:
        state.scanned?'未发现明显喷麦，未自动处理。可手动标记。':'可在波形上手动标记漏掉的喷麦。';
      if(!count&&match.checked)hint='已按人声音量调整整条录音。可在波形上另行标记喷麦。';
      if(!count&&state.balance)hint='本句音量已调整。点「试听衔接」连听前后句。';
      if(state.matched&&!state.dbGain)hint='音量已接近前后句。';
      if(state.dbGain===0)hint=count?`已标记 ${count} 处 · 音量未调整。`:'音量已接近原句或没有提升余量，音量未变。';
      if(marking)hint='在波形上点一下标记约 0.18 秒，或拖出要修的范围。方向键移动，回车确认。';
      message.textContent=hint;
      const chosen=selected();
      remove.disabled=blocked()||!chosen||marking;
      for(const btn of [dry,wet])btn.disabled=blocked()||!active()||marking;
      undo.disabled=blocked();
      if(balanceBtn){
        less.disabled=blocked()||state.dbGain<=-9;
        more.disabled=blocked()||state.dbGain>=9;
        restore.disabled=blocked()||state.dbGain===null;
      }
      layer.replaceChildren();
      for(const region of state.regions)paint(region,region===chosen?'current':'');
      if(marking)paint(drag?interval(drag.start,point):interval(point,point),'pending');
    }
    function paint([a,b],cls){
      const piece=document.createElement('i');
      piece.className=cls;
      piece.style.left=100*a/state.length+'%';
      piece.style.width=100*(b-a)/state.length+'%';
      layer.append(piece);
    }
    function update(index=0){
      if(!state)return;
      const {regions,dbGain,open}=state;
      level.value=String(state.level);match.checked=!state.balance&&dbGain!==null;
      gain.textContent=dbGain===null?(balanceBtn?'0.0 dB':''):(dbGain>0?'+':'')+dbGain.toFixed(1)+' dB';
      if(balanceBtn){
        const note=$('#fixVolumeNote');
        note.hidden=!state.limited&&Math.abs(dbGain)!==9;
        note.textContent=state.limited?'已保护峰值':note.hidden?'':'已到调整上限';
      }
      $('#fixCompareLevel').hidden=state.fromMovie;
      const volumeOnly=balanceBtn&&(state.balance||state.matched)&&!regions.length&&!state.scanned;
      details.hidden=!open;
      $('#fixPower').hidden=undo.hidden=!open||!!volumeOnly;
      spot.hidden=mark.hidden=remove.hidden=!!volumeOnly;
      undo.textContent=active()?'撤销修复':'收起';
      scan.textContent=state.scanned||regions.length?'重新检测':'修复喷麦';
      spot.replaceChildren(new Option('保留选段','-1'),...regions.map(([a,b,k],i)=>
        new Option(`${k===1?'手动':'自动'} ${i+1} · ${secs(a)}–${secs(b)} 秒`,String(i))));
      spot.value=String(regions[index]?index:-1);
      show();
    }
    // Disable all edits during one job. A failed job leaves both buffers,
    // the previous settings and the retained interval untouched.
    async function apply({auto=false,regions=state.regions,reset=false,index=+spot.value,volume}={}){
      if(blocked()||!alive())return;
      stop();marking=false;drag=null;
      const order=+level.value,align=match.checked&&!reset&&volume===undefined;
      const balance=!reset&&!align&&(volume===undefined?state.balance:volume!=='reset');
      busy(true);
      details.hidden=false;
      message.textContent='正在本机处理录音…';
      let failed;
      try{
        const original=await raw();
        if(!alive())return;
        if(reset||!auto&&!regions.length&&!align&&!balance){
          state={...state,regions:[],level:reset?2:order,dbGain:null,balance:false,limited:false,matched:false,neutral:null,
            scanned:false,open:!reset&&volume!=='reset'};
          output(original,state.source);
        }else{
          const reference=align?await published():null;
          const targetDb=volume==='auto'?await target(line):undefined;
          if(!alive())return;
          const result=await compute({samples:original.getChannelData(0).slice(),bounds:bounds().slice(),
            reference:reference?.getChannelData(0).slice(),scan:auto,level:order,regions,balance,targetDb,
            dbGain:balance?(typeof volume==='number'?volume:state.dbGain):null},signal);
          if(!alive())return;
          const changed=result.regions.length||result.dbGain;
          const next=changed?context.createBuffer(1,original.length,rate):original;
          if(changed)next.copyToChannel(result.samples,0);
          state={...state,regions:result.regions,level:order,dbGain:result.dbGain,open:true,scanned:auto,
            balance:!!result.balance,limited:result.limited,matched:volume==='auto',neutral:null};
          output(next,changed?null:state.source);
        }
      }catch(e){failed=e.message;if(alive())state.open=true;}
      finally{
        if(alive()){
          busy(false);
          update(auto?0:index);
          if(failed){details.hidden=false;message.textContent=failed;}
          box.scrollIntoView({block:'nearest'});
        }
      }
    }
    function interval(a,b){
      const [start,end]=bounds();
      if(Math.abs(a-b)<rate*.015){a-=Math.round(.09*rate);b=a+Math.round(.18*rate);}
      return [Math.max(start,Math.min(a,b)),Math.min(end,Math.max(a,b)),1];
    }
    function add(region){
      if(region[1]<=region[0])return;
      const regions=[];
      for(const r of state.regions){
        if(r[0]<region[1]&&r[1]>region[0]){
          region[0]=Math.min(r[0],region[0]);region[1]=Math.max(r[1],region[1]);
        }else regions.push(r);
      }
      regions.push(region);regions.sort((a,b)=>a[0]-b[0]);
      apply({regions,index:regions.indexOf(region)});
    }
    function pointer(e){
      const rect=wave.getBoundingClientRect(),[a,b]=bounds();
      return clamp(Math.round((e.clientX-rect.left)/rect.width*state.length),a,b);
    }
    mark.onclick=()=>{
      stop();marking=!marking;drag=null;
      const [a,b]=bounds();point=Math.round((a+b)/2);
      show();
      if(marking)wave.focus();
    };
    wave.addEventListener('pointerdown',e=>{
      if(!marking||blocked()||e.button!==0)return;
      e.preventDefault();e.stopImmediatePropagation();
      point=pointer(e);drag={id:e.pointerId,start:point};
      wave.setPointerCapture(e.pointerId);show();
    },true);
    wave.addEventListener('pointermove',e=>{
      if(drag?.id!==e.pointerId)return;
      point=pointer(e);show();
    });
    wave.addEventListener('pointerup',e=>{
      if(drag?.id!==e.pointerId)return;
      const a=drag.start;drag=null;add(interval(a,pointer(e)));
    });
    wave.addEventListener('lostpointercapture',()=>{drag=null;});
    wave.addEventListener('keydown',e=>{
      if(!marking||blocked()||!['Enter','Escape','ArrowLeft','ArrowRight'].includes(e.key))return;
      e.stopPropagation();e.preventDefault();
      if(e.key==='Enter')return add(interval(point,point));
      if(e.key==='Escape'){mark.click();return;}
      point=clamp(point+(e.key==='ArrowLeft'?-1:1)*(e.shiftKey?4800:480),...bounds());show();
    });
    scan.onclick=()=>apply({auto:true});
    if(balanceBtn){
      const step=d=>apply({volume:clamp(Math.round(((state.dbGain||0)+d)*10)/10,-9,9)});
      balanceBtn.onclick=()=>apply({volume:'auto'});
      less.onclick=()=>step(-.5);more.onclick=()=>step(.5);
      restore.onclick=()=>apply({volume:'reset'});
    }
    level.onchange=match.onchange=()=>apply();
    spot.onchange=()=>{stop();show();};
    undo.onclick=()=>apply({reset:true});
    remove.onclick=()=>apply({regions:state.regions.filter(r=>r!==selected()),index:0});
    async function audition(btn){
      if(btn!==dry&&btn!==wet)return null;
      const [lo,hi]=bounds(),r=selected();
      const start=r?Math.max(lo,r[0]-rate*.32):lo,end=r?Math.min(hi,r[1]+rate*.32):hi;
      if(start>=end||r&&(r[1]<=lo||r[0]>=hi))throw Error('此处已在裁剪范围外，请重新选择试听位置。');
      return {start,end,raw:btn===dry?await raw():null};
    }
    return {setSource,snapshot:()=>state,release:()=>{state=null;},active,save,show,withoutGain,
      buttons:[dry,wet],audition,scan:()=>apply({auto:true}),balance:()=>apply({volume:'auto'})};
  }
  // Scan only the sentences the user is editing. Keep counts, never audio,
  // between visits to the list. An updated crop or WAV has a new cache key.
  async function inspect(lines,cache,choose,focus){
    const dialog=$('#modal');
    modal(`排查喷麦 · ${lines.length} 句`,`<section id="fixList">
      <div class="between"><b id="fixProgress" role="status"></b>
        <label><input type="checkbox" id="fixFilter" checked> 只看可疑</label></div>
      <progress max="${lines.length}" value="0"></progress>
      <small>检查已暂存的录音和对应的成片原句。点右边的按钮试修，暂存前保留原草稿。</small>
      <div class="fixResults">
        ${lines.map((l,i)=>`<div class="fixItem" data-check="${i}" hidden>
          <div><b>${num(l.n)} 镜 · 第 ${l.k+1} 句</b><small>${esc(l.text)}</small></div>
          <button type="button" data-source="movie" disabled>原句</button>
          <button type="button" data-source="draft" disabled>草稿</button>
        </div>`).join('')}
      </div>
      <small id="fixEmpty">正在读取录音…</small>
    </section>`,null,null,'关闭');
    const list=$('#fixList'),rows=$$('#fixList .fixItem'),filter=$('#fixFilter'),empty=$('#fixEmpty');
    filter.checked=focus?.onlyFlagged??true;
    const progress=$('#fixProgress'),bar=list.querySelector('progress');
    const controller=new AbortController(),{signal}=controller;
    const context=new AudioContext({sampleRate:rate});
    const alive=()=>dialog.open&&list.isConnected&&!signal.aborted;
    const flags=[0,0];
    let finished=0,errors=0;
    function update(){
      for(const row of rows)row.hidden=!row.dataset.done||filter.checked&&!row.dataset.flagged;
      empty.hidden=rows.some(r=>!r.hidden);
      empty.textContent=finished===lines.length?'没有发现明显喷麦，可取消勾选查看全部。':'正在查找可疑位置…';
      bar.value=finished;
      progress.textContent=(finished===lines.length?`已检查 ${finished} 句`:`检查中 ${finished} / ${lines.length}`)+
        ` · 原句 ${flags[0]} 句可疑，草稿 ${flags[1]} 句可疑`+(errors?` · ${errors} 条读取失败`:'');
    }
    filter.onchange=update;update();
    dialog.addEventListener('close',()=>controller.abort(),{once:true});
    list.onclick=e=>{
      const btn=e.target.closest('[data-source]');
      if(!btn||btn.disabled)return;
      const i=+btn.closest('[data-check]').dataset.check;
      const {n,k}=lines[i];
      dialog.addEventListener('close',()=>choose(lines[i],btn.dataset.source,{n,k,onlyFlagged:filter.checked}),{once:true});
      dialog.close();
    };
    async function count(url,bounds){
      const key=url+'|'+bounds;
      if(cache.has(key))return cache.get(key);
      const res=await fetch(url,{signal,cache:'no-store'});
      if(!res.ok)throw Error('读取失败');
      const blob=pcm(context,await res.arrayBuffer());
      if(!blob)throw Error('无法解码旁白');
      const r=await compute({inspect:true,samples:blob.getChannelData(0).slice(),
        bounds:bounds||[0,blob.length]},signal);
      cache.set(key,r.count);
      return r.count;
    }
    try{
      for(const [i,line] of lines.entries()){
        const {n,k,take}=line,row=rows[i],buttons=row.querySelectorAll('button');
        const files=[`/dubbing/voice/${n}/${k}.wav`,`/take/${take.audio}.wav`];
        for(let j=0;j<2;j++){
          if(!alive())return;
          const btn=buttons[j];
          try{
            const hits=await count(files[j],j?[take.start,take.end]:null);
            if(!alive())return;
            if(hits){flags[j]++;btn.classList.add('flagged');row.dataset.flagged='yes';}
            btn.textContent+=(hits?` · ${hits} 处`:' · 未检出');
            btn.disabled=false;
          }catch(e){
            if(!alive())return;
            errors++;row.dataset.flagged='yes';btn.textContent+=' · 失败';
          }
        }
        row.dataset.done='yes';finished++;update();
        if(n===focus?.n&&k===focus?.k&&!row.hidden)row.scrollIntoView({block:'nearest'});
      }
    }finally{context.close().catch(()=>{});}
  }
  return {markup,attach,pcm,compute,inspect};
})();
