'use strict';
// The shot player uses a sample-trimmed local WAV. The muted master is only
// a picture reference. Switching tracks never changes the saved edit.
let dubSession, dubTrack='voice';
function closeDubbing(){
  dubSession?.close();
  dubSession=undefined;
}
function openDubbing(n){
  if(!byId(n))return;
  shot=n;frame=0;
  if(chapter&&+chapter!==current().part)chapter='';
  go('dubbing');
}
function dubPeaks(buffer,window){
  const peaks=new Uint8Array(Math.ceil(buffer.length/window));
  for(let ch=0;ch<buffer.numberOfChannels;ch++){
    const samples=buffer.getChannelData(ch);
    for(let i=0;i<peaks.length;i++){
      let v=0,end=Math.min(samples.length,(i+1)*window);
      for(let p=i*window;p<end;p++)v=Math.max(v,Math.abs(samples[p]));
      peaks[i]=Math.max(peaks[i],Math.min(128,Math.round(128*v)));
    }
  }
  return peaks;
}

// Resolve neighbours in narration order, including the first/last cue of a
// shot. Read real room tone between cues from the published voice stem. No
// picture, music or time stretching enter this audition. Selected buffers
// already contain the exact repairs and gain used for the local takes.
function voiceNeighbours(cues,draft,n,k){
  const index=cues.findIndex(q=>q.n===n&&q.k===k);
  if(index<0)throw Error('找不到本句旁白。');
  return [-1,0,1].map(offset=>{
    const cue=cues[index+offset];
    if(!cue)return null;
    const line=draft.lines.find(d=>d.n===cue.n&&d.k===cue.k);
    const follows=p=>p.n===cue.n&&p.k===cue.k;
    const pause=draft.sentencePauses?.find(follows)||draft.pauses?.find(follows);
    if(pause&&(pause.changed||pause.samples!==Math.round(pause.oldEnd*48000)-Math.round(pause.oldStart*48000)))
      return {cue,line,pause};
    return {cue,line};
  });
}

// All intervals below are half-open, in 48 kHz samples. Fetch everything
// before starting a single source so network delays never become pauses.
async function voiceSequence(context,shots,neighbours,selection,mode,read){
  const rate=context.sampleRate,win=Math.round(rate*1.5);
  const [prev,here]=neighbours;
  const pieces=[];
  const at=t=>Math.round(t*rate);
  function piece(side,source,from,to){
    if(to>from)pieces.push({side,source,from,to});
  }
  function voice(side,a,b){
    // A gap or a neighbouring cue can span more than one shot.
    let cursor=a;
    for(const row of shots){
      const {first,samples}=row.voice;
      const end=Math.min(first+samples,b);
      if(end<=cursor)continue;
      if(first>cursor)break;
      piece(side,{shot:row.n},cursor-first,end-first);
      cursor=end;
      if(cursor===b)break;
    }
    if(cursor<b)throw Error('前后句的音轨不连续，请重新打开配音页。');
  }
  function sentence(side,entry){
    const {cue,line}=entry;
    let from=at(cue.a),to=at(cue.b),src=null;
    const clip=side===0&&selection||entry.selection;
    if(clip){
      src={buffer:clip.buffer};[from,to]=clip.bounds;
    }else if(line?.changed&&line.take){
      src={take:line.take.audio};from=line.take.start;to=line.take.end;
    }else if(line?.changed&&line.applied&&!line.take){
      // A pending "restore original" must not replay the published replacement.
      src={original:[cue.n,cue.k]};from=0;to=at(line.end)-at(line.start);
    }
    const start=from;
    if(mode==='in'){
      if(side<0)from=Math.max(from,to-win);
      else to=Math.min(to,from+win);
    }else if(mode==='out'){
      if(side>0)to=Math.min(to,from+win);
      else from=Math.max(from,to-win);
    }
    if(src)piece(side,src,from,to);else voice(side,from,to);
    return from-start;
  }
  function gap(side,left,right){
    const p=left.pause;
    if(p&&p.next===right.cue.n&&p.nextK===right.cue.k)piece(side,{pause:p},0,p.samples);
    else voice(side,at(left.cue.b),at(right.cue.a));
  }
  if(prev&&mode!=='out'){
    sentence(-1,prev);
    gap(-.5,prev,here);
  }
  const offset=sentence(0,here);
  // The sentence-pause editor can audition several contiguous joins.
  for(let i=2;mode!=='in'&&neighbours[i];i++){
    gap(i-1.5,neighbours[i-1],neighbours[i]);
    sentence(i-1,neighbours[i]);
  }
  const audio=await Promise.all(pieces.map(p=>p.source.buffer||read(p.source)));
  const length=pieces.reduce((total,p)=>total+p.to-p.from,0);
  const buffer=context.createBuffer(1,length,rate),out=buffer.getChannelData(0);
  const spans=[];
  let cursor=0;
  pieces.forEach(({from,to,side},i)=>{
    const clip=audio[i];
    if(clip.sampleRate!==rate||clip.numberOfChannels!==1||from<0||to>clip.length)
      throw Error('旁白长度与选段不符，请重新打开配音页。');
    out.set(clip.getChannelData(0).subarray(from,to),cursor);
    const start=cursor;
    cursor+=to-from;
    if(spans.at(-1)?.side===side)spans.at(-1).end=cursor;
    else spans.push({side,start,end:cursor});
  });
  return {buffer,spans,offset};
}
function paintDubWave(canvas,peaks,lines,duration,color){
  const scale=Math.min(devicePixelRatio||1,2);
  const w=Math.max(1,Math.round(canvas.clientWidth*scale));
  const h=Math.max(1,Math.round(canvas.clientHeight*scale));
  canvas.width=w;canvas.height=h;
  const g=canvas.getContext('2d');
  g.fillStyle='#1c252e';g.fillRect(0,h/2,w,scale);
  for(const {a} of lines){
    g.fillStyle='#33424d';g.fillRect(Math.round(a/duration*w),0,scale,h);
  }
  if(!peaks)return;
  const n=Math.max(1,Math.min(peaks.length,Math.floor(w/(1.5*scale))));
  g.fillStyle=color||(dubTrack==='voice'?'#84d8ca':dubTrack==='mix'?'#a7c3f7':'#c2a6f0');
  for(let i=0;i<n;i++){
    const end=Math.ceil((i+1)*peaks.length/n);
    let value=0;
    for(let p=Math.floor(i*peaks.length/n);p<end;p++)value=Math.max(value,peaks[p]);
    const amp=value>0?Math.max(.8*scale,Math.pow(value/128,.7)*h*.47):0;
    g.fillRect(Math.round(i*w/n),h/2-amp,Math.max(1,Math.round(w/n-.55*scale)),2*amp);
  }
}
function dubbing(){
  const row=current(), pos=state.shots.indexOf(row), rate=state.dubbing.rate;
  const duration=row.voice.samples/rate;
  const lines=state.cues.filter(c=>c.n===row.n).map(c=>({
    k:c.k,text:c.text,a:clamp(c.a-row.start,0,duration),b:clamp(c.b-row.start,0,duration),crossing:c.b>row.end
  }));
  const tracks={voice:'旁白',mix:'成片混音'};
  if(state.dubbing.score)tracks.score='配乐与拟音';
  if(!tracks[dubTrack])dubTrack='voice';
  const label=num(row.n);
  const url=()=>`/dubbing/${dubTrack}/${row.n}`;
  const trackFile=(line)=>`${label}镜-${tracks[dubTrack]}${line?'-第'+(line.k+1)+'句':''}.wav`;
  const source=row.voice.source||'预剪旁白';
  const editor=state.voiceDraft&&window.voiceUI;
  const gaps=state.voiceDraft?.sentencePauses?.filter(p=>p.n===row.n)||[];
  const afterLine=new Map(gaps.map(g=>[g.k,g]));
  main.innerHTML=shotSidebar()+`<section class="listen">
    <div class="between dubHead"><div class="shotHeading"><b>${label}</b><h2>${esc(row.title)}</h2></div>
      <button id="dubReturn">${icon('comment',15)} 回此帧批注</button></div>
    <div class="dubStage"><video muted playsinline preload="metadata" id="dubFilm" aria-label="当前镜头画面" src="/movie/${state.current}.mp4"></video></div>
    <div class="between dubTrackbar"><div class="switch" role="group" aria-label="试听音轨">
      ${Object.entries(tracks).map(([key,title])=>`<button data-track="${key}">${title}</button>`).join('')}</div>
      <span id="dubStatus" aria-live="polite"></span></div>
    <div class="waveFrame"><canvas id="dubWave" aria-hidden="true"></canvas>
      <i id="dubSelection" hidden></i><i id="dubCursor"></i>
      <input type="range" id="dubSeek" aria-label="配音定位" min="0" max="${duration}" value="0" step="0.001"></div>
    <div class="between dubTimes"><time id="dubClock"></time><span id="dubText"></span><time>${tc(duration,true)}</time></div>
    <div class="between dubButtons"><div class="buttons">
      <button class="icon" id="dubPrev" title="上一镜" aria-label="上一镜" ${pos===0?'disabled':''}>${icon('prev')}</button>
      <button class="icon central" id="dubPlay" aria-label="播放">${icon('play')}</button>
      <button class="icon" id="dubNext" title="下一镜" aria-label="下一镜" ${pos===state.shots.length-1?'disabled':''}>${icon('next')}</button>
      <button id="dubRange">整镜</button><button id="dubLoop" aria-pressed="false">循环</button>
      </div>
      <a id="dubSave" download>${icon('download',15)} <span></span></a></div>
    <div class="between dubFoot"><small>${esc(source)}　·　${rate/1000} kHz　·　原声 ${state.dubbing.depth} 位</small>
      <small>全片 <time id="dubTotal"></time></small></div>
    </section><aside class="dubScript">
      <div class="between"><h2>${editor?'逐句配音':'逐句试听'} <small>${lines.length} 句</small></h2>
        ${gaps.length?`<button id="editSentencePauses">${icon('pause',12)} 句间停顿</button>`:''}</div>
      <p>${editor?'点文字试听，点麦克风录音。在「改配音」里可导入、裁剪或连听前后句。':'点一句，按字幕范围播放。切换音轨可听同一段。'}</p>
      <div id="dubLines">${lines.map((c,i)=>`<div class="dubLine"><button data-cue="${i}">
        <time>${tc(c.a,true)}</time><span>${esc(c.text)}${c.crossing?'（试听至镜尾）':''}</span></button>
        ${editor?editor.button(row.n,c):''}</div>${afterLine.has(c.k)?voicePauses.marker(afterLine.get(c.k)):''}`).join('')||'<small>这一镜没有字幕</small>'}</div>
      ${editor?editor.footer():''}
      <div class="dubLinks"><a href="/export/${state.current}.m4a" download>${icon('download',14)} 无损旁白</a>
      ${state.dubbing.score?`<a href="/export/${state.current}.flac" download>${icon('download',14)} 配乐与拟音</a>`:''}</div>
    </aside>`;
  connectSidebar();
  const controller=new AbortController(), video=$('#dubFilm'), wave=$('#dubWave'), playBtn=$('#dubPlay');
  const seek=$('#dubSeek'),cursor=$('#dubCursor'),selection=$('#dubSelection');
  const cueButtons=$$('#dubLines [data-cue]'),lineOut=$('#dubText');
  const context=new AudioContext({sampleRate:rate});
  let at=clamp(frame/30,0,duration), playing=false, loop=false, line=null, buffer=null, node=null;
  let from=0, until=duration, anchor=0, offset=0, raf=0, loadId=0, saying=-1, disposed=false;
  let peaks=row.voice.peaks, request;
  const repaint=()=>paintDubWave(wave,peaks,lines,duration);
  const observer=new ResizeObserver(repaint);
  observer.observe(wave);
  function update(){
    frame=clamp(Math.floor((at+.000001)*30),0,count(row)-1);
    seek.value=at;
    cursor.style.left=Math.min(99.98,100*at/duration)+'%';
    $('#dubClock').textContent=tc(at,true);
    $('#dubTotal').textContent=tc(row.start+at,true);
    const idx=lines.findIndex(c=>c.a<=at&&at<c.b);
    if(idx!==saying){
      saying=idx;
      cueButtons.forEach((el,i)=>el.classList.toggle('spoken',i===idx));
      lineOut.textContent=lines[idx]?.text||'';
      if(idx>=0){
        const target=cueButtons[idx], box=$('#dubLines');
        const bounds=box.getBoundingClientRect(),r=target.getBoundingClientRect();
        if(r.top<bounds.top||r.bottom>bounds.bottom)box.scrollTop+=r.top-bounds.top-bounds.height*.35;
      }
    }
  }
  function syncPicture(force){
    const goal=clamp(row.start+at,start(row),endFrame(row)/30-.005);
    if(video.readyState<1)return;
    if(force||(!video.seeking&&Math.abs(video.currentTime-goal)>.075))video.currentTime=goal;
  }
  function stop(){
    cancelAnimationFrame(raf);
    playing=false;
    if(node){node.onended=null;node.stop();node.disconnect();node=null;}
    video.pause();
    playBtn.innerHTML=icon('play');playBtn.setAttribute('aria-label','播放');
  }
  function range(line_){
    line=line_;
    from=line?line.a:0;until=line?line.b:duration;
    selection.hidden=!line;
    selection.style.left=100*from/duration+'%';
    selection.style.width=100*(until-from)/duration+'%';
    cueButtons.forEach((el,i)=>el.classList.toggle('selected',lines[i]===line));
    $('#dubRange').classList.toggle('on',!line);
    const save=$('#dubSave');
    save.href=url()+(line?'/'+line.k:'')+'.wav';
    save.download=trackFile(line);
    save.querySelector('span').textContent=line?.crossing?'导出至镜尾 WAV':line?'导出本句 WAV':'导出本镜 WAV';
  }
  const seekTo=p=>{at=clamp(p,0,duration);syncPicture(true);update();};
  function playback(){
    if(!playing||disposed)return;
    const t=context.currentTime-anchor+offset;
    if(!loop&&t>=until){stop();seekTo(Math.max(from,until-.001));return;}
    at=loop?from+(t-from)%(until-from):t;
    syncPicture(false);
    if(video.ended&&loop)video.play().catch(()=>{});
    update();raf=requestAnimationFrame(playback);
  }
  function play(){
    if(disposed||!buffer||until<=from)return;
    stop();
    if(at<from||at>=until-.003)at=from;
    context.resume().catch(()=>{if(!disposed)toast('浏览器未能开启声音，请重试。',true);});
    node=context.createBufferSource();node.buffer=buffer;
    node.connect(context.destination);
    node.loop=loop;
    node.loopStart=from; node.loopEnd=until;
    anchor=context.currentTime;offset=at;
    if(loop)node.start(anchor,at);else node.start(anchor,at,until-at);
    playing=true;
    playBtn.innerHTML=icon('pause');playBtn.setAttribute('aria-label','暂停');
    syncPicture(true);
    video.play().catch(()=>{});
    playback();
  }
  function toggle(){if(playing)stop();else play();}
  async function load(track,resume=false){
    const key=++loadId;
    if(request)request.abort();
    request=new AbortController();
    stop();buffer=null;dubTrack=track;
    peaks=track==='voice'?row.voice.peaks:null;repaint();
    range(line);
    const status=$('#dubStatus');
    status.textContent='正在读取音轨…';
    playBtn.disabled=true;
    for(const b of cueButtons)b.disabled=true;
    for(const b of $$('[data-track]')){
      b.classList.toggle('on',b.dataset.track===track);
      b.setAttribute('aria-pressed',b.dataset.track===track?'true':'false');
    }
    try{
      const response=await fetch(url()+'.wav',{signal:request.signal});
      if(!response.ok)throw new Error('读取分轨失败，请核对本机配音包');
      const data=await response.arrayBuffer();
      if(disposed||key!==loadId)return;
      const buf=await context.decodeAudioData(data);
      if(disposed||key!==loadId)return;
      if(Math.abs(buf.duration-duration)>1/rate)throw new Error('音轨与镜头长度不符');
      buffer=buf;
      peaks=dubPeaks(buf,state.dubbing.window);
      repaint();playBtn.disabled=false;
      for(const b of cueButtons)b.disabled=false;
      status.textContent=peaks.some(v=>v)?(buf.numberOfChannels===1?'单声道':'立体声'):'本镜无明显声音';
      if(resume&&!$('#modal').open)play();
    }catch(err){
      if(!disposed&&key===loadId){status.textContent='读取失败';toast(err.message,true);}
    }
  }
  $('#dubPrev').onclick=()=>openDubbing(state.shots[pos-1]?.n);
  $('#dubNext').onclick=()=>openDubbing(state.shots[pos+1]?.n);
  $('#dubReturn').onclick=()=>{scope='shot';selectShot(row.n,frame/30);};
  $('#dubLoop').onclick=e=>{
    const active=playing;stop();loop=!loop;
    e.currentTarget.setAttribute('aria-pressed',String(loop));
    if(active)play();
  };
  $('#dubRange').onclick=()=>{stop();range(null);seekTo(0);};
  for(const b of $$('[data-track]'))b.onclick=()=>load(b.dataset.track,playing);
  for(const b of cueButtons)b.onclick=()=>{
    stop();range(lines[+b.dataset.cue]);seekTo(from);play();
  };
  if(editor)editor.bind(stop);
  seek.oninput=()=>{
    const p=+seek.value;stop();
    if(p<from||p>=until)range(null);
    seekTo(p);
  };
  playBtn.onclick=video.onclick=toggle;
  document.addEventListener('keydown',e=>{
    if($('#modal').open||e.code!=='Space'||e.altKey||e.metaKey||e.ctrlKey||e.target.closest('input,textarea,select,button,a,dialog'))return;
    e.preventDefault();toggle();
  },{signal:controller.signal});
  video.onloadedmetadata=()=>syncPicture(true);
  update();
  load(dubTrack);
  dubSession={
    voice:n=>!disposed&&n===row.n&&dubTrack==='voice'?buffer:null,
    close(){
      disposed=true;stop();observer.disconnect();controller.abort();request?.abort();
      video.onloadedmetadata=null;
      context.close().catch(()=>{});
    }
  };
}
