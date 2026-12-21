'use strict';
// The local player remains usable while the selected conversation is busy.
window.nativeChat=(()=>{
  const phases={sending:'正在发送',queued:'已排队，等待接手',working:'聊天处理中',
    received:'已收到方案',uncertain:'请核对聊天',invalid:'回执需修正',stale:'版本已变化',cancelled:'已停止接收'};
  const link=t=>`<a class="chatOpen" href="codex://threads/${esc(t.thread)}" title="在 Codex 打开目标聊天">打开聊天 ↗</a>`;
  const name=t=>`<strong title="${esc(t.thread)}">${esc(t.title)}</strong> <small>· ${esc(t.thread.slice(-8))}</small>`;
  let timer=0,generation=0;
  function binding(){
    const t=state.chat.target;
    return `<div class="chatTarget">
      <div class="between"><span>${icon('comment',16)} 发送到 Codex 聊天</span>
      ${t?link(t):''}</div>
      ${t?`<div class="between"><div>${name(t)}</div><button type="button" id="editTarget">更换</button></div>`:''}
      <div id="targetForm" ${t?'hidden':''}>
        <label>聊天链接或 ID<input id="chatID" type="text" spellcheck="false" autocomplete="off" placeholder="codex://threads/…"></label>
        <label>本机显示名称（选填）<input id="chatTitle" type="text" maxlength="80" placeholder="例如，动画返工"></label>
        <small>请选择能打开本项目文件的本机聊天。确认后仅为此项目保存连接。</small>
      </div>
    </div>`;
  }
  function connect(update){
    if($('#editTarget'))$('#editTarget').onclick=()=>{
      const f=$('#targetForm');
      f.hidden=!f.hidden;
      $('#editTarget').textContent=f.hidden?'更换':'保留原聊天';
      if(!f.hidden)$('#chatID').focus();
      update();
    };
    $('#chatID').oninput=update;
  }
  function ready(){
    return $('#targetForm').hidden?!!state.chat.target:
        /^(?:codex:\/\/threads\/)?[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}(?:\?[^ ]*)?$/i.test($('#chatID').value.trim());
  }
  async function send(payload){
    if(!ready())throw new Error('请先填写目标聊天链接或完整 ID');
    if(!$('#targetForm').hidden){
      const thread=$('#chatID').value.trim(),title=$('#chatTitle').value.trim();
      state.chat=await api('bind-chat',{thread,title,confirmed:true});
    }
    await run('chat-batch',{...payload,thread:state.chat.target.thread});
  }
  function when(t){
    const minutes=Math.floor(Math.max(0,(t.active?Date.now()/1000:t.updated)-t.started)/60);
    return minutes<1?'不足 1 分钟':minutes<60?minutes+' 分钟':`${Math.floor(minutes/60)} 小时 ${minutes%60} 分钟`;
  }
  function receipt(){
    const t=state.chat?.ticket;
    if(!t||t.phase==='cancelled')return '';
    const caution=['uncertain','invalid','stale'].includes(t.phase);
    return `<button class="chatReceipt ${caution?'attention':''}" data-do="chatDetails">
      <span><b>${phases[t.phase]||'聊天任务'}</b><small>${t.done} / ${t.groups} 组</small></span>
      <small>${esc(t.active?t.target.title:t.message)}</small>
      ${t.active?`<progress value="${t.done}" max="${t.groups}" aria-label="本轮已完成组数"></progress>`:''}
      <span><small>${t.count} 条 · ${t.shots} 镜 · ${when(t)}</small>${icon('arrow',14)}</span>
    </button>`;
  }
  function summary(t){
    return `<div class="between"><div>${name(t.target)}</div>${link(t.target)}</div>
      <h3>${phases[t.phase]}　${t.done} / ${t.groups} 组</h3>
      <progress aria-label="已完成组数" value="${t.done}" max="${t.groups}"></progress>
      <p>${esc(t.message)}</p><small>${t.count} 条批注 · ${t.shots} 镜 · 已用 ${when(t)}</small>`;
  }
  function details(){
    const t=state.chat?.ticket;
    if(!t)return;
    const tools=t.active?`<p class="muted">可继续审片或关闭本页。即使重开片场，也会继续等本轮回执。若聊天没有出现任务，可先核对目标聊天，再手动粘贴下方委托。</p>
      <details><summary>手动交接</summary><pre>${esc(t.instruction)}</pre>
      <button data-do="copyChat">复制聊天委托</button></details>
      <button class="chatStop" data-do="stopChat">停止接收本轮</button>`:'';
    modal('聊天任务',`<section id="chatDetails"><div id="chatSummary">${summary(t)}</div>${tools}</section>`,
        t.phase==='received'?'查看本轮回复':'',async()=>{
          await refresh();
          const note=noteBy(t.note);
          noteId=note?.id;offerId=note?.offers.find(o=>o.batch===t.id)?.id;
          go('compare');
        },'关闭');
  }
  function stop(){
    const t=state.chat.ticket;
    modal('停止接收本轮回复',`<p>将停止接收这 ${t.count} 条批注的候选方案。批注和当前成片都会保留。已发出的消息无法撤回，如需停止聊天中的工作，请同时在聊天里停止。</p>`,
      '停止接收',async()=>{
        state.chat=await api('stop-chat',{ticket:t.id,confirmed:true});
        watch();draw();toast('已停止接收，保留原剪辑');
      });
  }
  function draw(){
    const area=$('#chatReceipt');
    if(area)area.outerHTML=entry();
    if($('#chatSummary')&&$('#modal').open){
      const t=state.chat.ticket;
      if(t?.active)$('#chatSummary').innerHTML=summary(t);
      else if(t)details();
    }
  }
  function entry(){
    const pending=selectableNotes(),fresh=pending.filter(n=>!n.offers.length).length;
    const t=state.chat?.ticket;
    return `<div id="chatReceipt"><button class="batchEntry" data-do="batch"
      ${!pending.length&&!t?.active?'disabled title="还没有待处理的批注"':''}>${icon('batch',18)}
      ${t?.active?'查看聊天任务':'让 Codex 统一处理'} <span title="${t?.active?'本轮批注':'尚未回复的批注'}">${t?.active?t.count:fresh}</span></button>${receipt()}</div>`;
  }
  function watch(){
    const key=++generation;
    clearTimeout(timer);
    if(!state.chat)return;
    const poll=async()=>{
      if(key!==generation)return;
      try{
        const info=await api('chat');
        if(key!==generation)return;
        const before=state.chat.ticket, t=info.ticket;
        state.chat=info;
        if(t&&t.phase==='received'&&(before?.id!==t.id||before.phase!=='received')){
          await refresh();
          if(tab==='compare'&&!$('#modal').open&&!$('#after'))render();
          toast(t.message);
        }
        window.voiceUI?.syncReview?.();
        if(t?.active||t?.id!==before?.id||t?.phase!==before?.phase)draw();
      }catch(_){ /* The desktop service can be restarted while this tab is open. */ }
      if(key===generation)timer=setTimeout(poll,state.chat.ticket?.active?1700:12000);
    };
    timer=setTimeout(poll,state.chat.ticket?.active?1050:10000);
  }
  function clip(n,o,present,actions){
    return `<div class="proposal chatProposal"><div>
      <div class="between"><select id="chatSource" aria-label="试片来源">
        <option value="draft">聊天试片 · 第 ${num(n.n)} 镜</option>
        ${present?'<option value="current">对照当前剪辑</option>':''}
      </select><button id="clipMark">定位批注帧</button></div>
      <video id="prior" src="/chat-film/${n.id}/${o.id}.mp4" playsinline controls preload="metadata"></video>
      <small id="clipInfo"></small></div>
      <div><h2>聊天试片</h2><p>${o.chatClock?'试片保留当时的配音和时长。切换时会定位到对应的动画位置。':'可以直接播放本镜。'+(present?'切换到当前剪辑时会保留镜内位置。':'')}正式试绘会按当前版本重画，之后可以继续批注或采纳。</p>${actions}</div></div>`;
  }
  function playClip(n,present,clock){
    const video=$('#prior'),choice=$('#chatSource'),info=$('#clipInfo');
    const draft=video.getAttribute('src'),start=present?firstFrame(present)/30:0;
    const length=present?count(present)/30:Infinity,mark=(n.frame+.5)/30;
    function translate(t,toDraft){
      if(!clock)return t;
      const i=toDraft?1:0;
      const index=clock.findIndex(p=>p[i]>=t);
      const k=index<0?clock.length-1:Math.max(1,index);
      const a=clock[k-1],b=clock[k];
      if(b[i]===a[i])return b[1-i];
      const u=clamp((t-a[i])/(b[i]-a[i]),0,1);
      return a[1-i]+u*(b[1-i]-a[1-i]);
    }
    let offset=0;
    video.volume=.86;
    function show(){
      info.textContent=(choice.value==='draft'?'聊天提供的单镜样片':'当前剪辑')+'　+'+tc(Math.max(0,video.currentTime-offset),true);
    }
    video.ontimeupdate=()=>{
      if(choice.value==='current'&&!video.paused&&video.currentTime>=start+length){
        video.pause();video.currentTime=start+length-1/60;
      }
      show();
    };
    video.onerror=()=>{info.textContent='试片无法播放，请切换到当前剪辑或重新试绘。';};
    function position(t){
      video.pause();
      const move=()=>{video.currentTime=clamp(offset+t,0,Math.max(0,video.duration-.005));show();};
      video.onloadedmetadata=move;
      if(video.readyState>=1)move();
    }
    choice.onchange=()=>{
      const toDraft=choice.value==='draft';
      const t=video.readyState>=1?translate(video.currentTime-offset,toDraft):(toDraft?translate(mark,true):mark);
      offset=choice.value==='draft'?0:start;
      video.src=choice.value==='draft'?draft:'/movie/'+state.current+'.mp4';
      video.load();position(clamp(t,0,toDraft?Infinity:length-1/60));
    };
    $('#clipMark').onclick=()=>position(choice.value==='draft'?translate(mark,true):mark);
    position(translate(mark,true));
  }
  function available(items){
    const seen=new Set();
    return items.filter(({n,o})=>{
      if(!o.chatPreview||seen.has(n.n))return false;
      seen.add(n.n);return true;
    });
  }
  function playlistButton(items){
    const count=available(items).length;
    return count<2?'':`<button data-do="chatPlayAll">${icon('play',15)} 连看 ${count} 镜</button>`;
  }
  function playlist(items){
    const entries=available(items);
    if(!entries.length)return;
    stopAll();
    let index=0;
    const options=entries.map(({n},i)=>`<option value="${i}">${i+1} / ${entries.length}　${num(n.n)} · ${esc(byId(n.n)?.title||'单镜试片')}</option>`).join('');
    modal('连看本轮聊天试片',`<section id="chatPlayer">
      <video controls playsinline preload="metadata"></video>
      <div class="between">${icb('clipBack','prev','上一镜')}<select aria-label="选择镜头">${options}</select>${icb('clipForward','next','下一镜')}</div>
      <small>按原片顺序播放有试片的镜头，跳过未修改部分。关闭后保留当前剪辑。</small>
      </section>`,'查看这镜的批注',()=>{
        const {n,o}=entries[index];
        noteId=n.id;offerId=o.id;go('compare');
      },'关闭');
    const v=$('#chatPlayer video'),menu=$('#chatPlayer select');
    const back=$('#chatPlayer [data-do=clipBack]'),next=$('#chatPlayer [data-do=clipForward]');
    v.volume=.86;
    function change(i){
      index=clamp(i,0,entries.length-1);
      const {n,o}=entries[index];
      back.disabled=!index;next.disabled=index===entries.length-1;
      menu.value=String(index);
      v.src=`/chat-film/${n.id}/${o.id}.mp4`;
      v.play().catch(()=>{}); // Native controls remain usable if autoplay is off.
    }
    menu.onchange=()=>change(+menu.value);
    back.onclick=e=>{e.stopPropagation();change(index-1);};
    next.onclick=e=>{e.stopPropagation();change(index+1);};
    v.onended=()=>{if(!next.disabled&&$('#modal').open)change(index+1);};
    $('#modal').addEventListener('close',()=>{v.pause();v.removeAttribute('src');v.load();},{once:true});
    change(0);
  }
  return {binding,connect,send,ready,entry,details,stop,watch,clip,playClip,playlistButton,playlist};
})();
