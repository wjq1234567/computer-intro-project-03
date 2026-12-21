'use strict';

window.reprocessUI=(()=>{
  const states={queued:'未开始',running:'检查中',cancelled:'已停止',error:'未完成',interrupted:'已中断',
    pass:'抽查未见问题',flag:'需要审片',waiting:'待核对源码',done:'本轮已结束'};
  const time=t=>t.slice(5,16).replace('T',' ');
  const span=shots=>shots.length===1?num(shots[0]):num(shots[0])+'–'+num(shots.at(-1));
  const totals=groups=>({
    notes:groups.flatMap(g=>g.notes.map(noteBy)),
    marks:new Set(groups.flatMap(g=>g.notes.map(id=>noteBy(id).n))).size,
    shots:new Set(groups.flatMap(g=>g.targets)).size
  });
  const protectedGroup=g=>g.protected.length||g.closed||g.superseded;
  const checkBy=id=>state.checks.find(r=>r.id===id);
  const queueBy=id=>state.queues?.find(r=>r.id===id);
  function entry(){
    const running=lastJob?.phase==='running'&&lastJob.series,latest=state.queues?.[0];
    if(!running&&!latest)return '';
    const label=running?`检查中 · ${running.index} / ${running.count}`:counts(latest);
    return `<button class="queueEntry" data-do="openQueue">${icon('film',16)} 批量记录<small>${label}</small></button>`;
  }
  function progress(job){
    const box=$('#jobQueue'),series=job.series;
    if(!box)return;
    box.hidden=!series?.items;
    if(box.hidden)return;
    const step=`${job.id}-${series.index}`;
    if(box.dataset.step===step)return;
    if($('.queueEntry'))$('.queueEntry').outerHTML=entry();
    else $('.redoEntry')?.insertAdjacentHTML('afterend',entry());
    if(box.dataset.job!==job.id)box.open=false;
    box.dataset.job=job.id;
    box.dataset.step=step;
    const items=series.items;
    const counts=items.reduce((totals,[,s])=>{totals[s]=(totals[s]||0)+1;return totals;},{});
    const stats=['pass','flag','waiting','queued'].filter(s=>counts[s]).map(s=>`${counts[s]} 镜${states[s]}`);
    box.querySelector('summary').textContent=['查看队列',...stats].join(' · ');
    const list=box.querySelector('ol');
    list.innerHTML=items.map(([n,s])=>`<li class="queueState ${s}" ${s==='running'?'aria-current="step"':''}>
      <b>${num(n)} 镜</b>${states[s]}</li>`).join('');
    const center=()=>{
      const active=list.querySelector('[aria-current]');
      if(active&&box.open)list.scrollTop=active.offsetTop-(list.clientHeight-active.offsetHeight)/2;
    };
    box.ontoggle=center;
    center();
  }
  const canContinue=m=>{
    const r=checkBy(m.check),n=r?.child&&noteBy(r.child);
    return r?.status==='waiting'&&r.current===state.current&&n&&!n.closed&&n.active===r.pending;
  };
  const canCombine=m=>{
    const r=checkBy(m.check),last=r?.rounds.at(-1),n=r?.child&&noteBy(r.child);
    const o=n?.offers.find(o=>o.id===last?.offer);
    return r?.status==='pass'&&n?.pending&&o&&n.active===o.id&&o.key===last.key&&
      o.comparison?.base===state.current&&o.comparison.next===last.version;
  };
  function buttons(){
    if(!state.reprocess?.length)return '';
    return `<button class="redoEntry" data-do="reprocess">${icon('redo',16)} 重新处理<small>批量检查或重做</small></button>
      ${entry()}`;
  }
  function modeFields(id){
    return `<select id="${id}" aria-label="批量检查处理方式">
      <option value="1">检查并修正 · 每镜最多一次</option>
      <option value="0">只检查 · 标记问题帧</option>
    </select>`;
  }
  function scopeFields(id,counts){
    return `<select id="${id}" aria-label="检查镜头范围">
      <option value="marks">批注所在镜头 · ${counts.marks} 镜</option>
      <option value="all">全部涉及镜头 · ${counts.shots} 镜</option>
    </select>`;
  }
  function request(scope,limit,focus='',references=false){
    return {scope,limit:+limit,tune:+limit>0,focus,references,send:true};
  }
  function explain(count,limit){
    return `逐镜处理，最多调用 Codex ${count*(1+limit)} 次。${limit?'可自动试绘受限的坐标、字号和数学标签调整。新绘图逻辑集中等你核对源码。':'只记录检查意见，不运行新代码。'} 等待期间可手动停止。`;
  }
  function choose(){
    if(lastJob?.phase==='running')return toast('已有任务正在进行，可先查看批量记录');
    stopAll();
    const source=state.reprocess;
    const o=offerNow();
    const first=source.find(s=>s.batch&&s.batch===o?.batch&&s.next===o?.comparison?.next)||source[0];
    if(!first)return toast('还没有试绘过的方案');
    const choices=source.map(s=>{
      const sum=totals(s.groups);
      const label=s.batch?`统一返工 · ${sum.notes.length} 条 · ${sum.shots} 镜`:
        `${span(s.groups[0].targets)} 镜 · 单独试绘`;
      const v=s.next===state.current?'当前版':state.history.some(h=>h.id===s.next)?'曾采纳':'候选';
      return `<option value="${s.id}" ${first===s?'selected':''}>${time(s.time)}　${label} · ${v}</option>`;
    }).join('');
    modal('重新处理',`<div id="redoPicker">
      <label class="redoSource">选择试绘记录<select id="redoSource">${choices}</select></label>
      <div class="redoTabs">
        <button type="button" id="runChecks" aria-pressed="true">批量检查改后画面</button>
        <button type="button" id="draftAgain" aria-pressed="false">从改前重新起草</button></div>
      <p id="redoExplain"></p>
      <p id="redoKept" hidden></p>
      <div class="between"><label class="check"><input type="checkbox" id="redoSelect">全选未被替换的组</label><b id="redoSummary"></b></div>
      <div id="redoRows" class="picklist"></div>
      <div class="redoSettings" id="checkOptions"><div id="redoScopeSlot"></div>${modeFields('redoLimit')}</div>
      <label class="check" id="redoFramesLabel" hidden><input type="checkbox" id="redoFrames" checked>附上改前的批注帧</label>
      <label class="check" id="redoRefLabel" hidden><input type="checkbox" id="redoRefs">附上所选批注的参考图</label>
      <textarea id="redoFocus" rows="2" maxlength="500" aria-label="本轮补充要求" placeholder="可补充要求，例如保留原构图，重点检查公式字形和运动中的遮挡"></textarea>
      <p id="redoProtected" class="warn" hidden></p><p id="redoCost" class="sendInfo"></p>
      <details class="redoSend"><summary>发送哪些材料</summary><p class="sendInfo" id="redoData"></p></details>
    </div>`,'确认发送',submit);
    const el=$('#redoPicker'),all=$('#redoSelect'),goBtn=$('#modal [data-do="confirm"]');
    let mode='check',round;
    const selected=()=>round.groups.filter(g=>el.querySelector(`[value="${g.id}"]`).checked);
    function show(){
      round=source.find(s=>s.id===$('#redoSource').value);
      $('#redoRows').innerHTML=round.groups.map(g=>{
        const {notes}=totals([g]);
        const warning=g.protected.length?`${g.protected.map(num).join('、')} 镜后来改过`:g.closed?'已处理':g.superseded?'已有更新方案':'';
        return `<label class="pick"><input type="checkbox" name="redoItem" value="${g.id}" ${protectedGroup(g)?'':'checked'}>
          <span><span class="pickmeta"><b>${span(g.targets)} 镜</b>
          <small>${notes.length} 条批注</small>${warning?`<small class="gold">${warning} · 默认保留</small>`:''}</span>
          ${notes.map(n=>`<span class="words" title="${esc(n.text)}">${num(n.n)}　${esc(n.text)}</span>`).join('')}</span></label>`;
      }).join('');
      update();
    }
    function update(){
      const redraw=mode==='draft';
      $('#runChecks').setAttribute('aria-pressed',String(!redraw));
      $('#draftAgain').setAttribute('aria-pressed',String(redraw));
      $('#redoExplain').textContent=redraw?
        `用「${round.title}」的画面和源码重新起草。方案加入原批注，保留旧稿。试绘与采纳都以当前剪辑为准。`:
        '只查所选试绘记录里的改后画面。范围重叠的批注归为一组，同一镜只检查一次。';
      $('#checkOptions').hidden=redraw;
      $('#redoFramesLabel').hidden=!redraw;
      const groups=selected(),count=totals(groups),base=round.groups.filter(g=>!protectedGroup(g));
      const keep=round.groups.filter(g=>protectedGroup(g)&&!groups.includes(g));
      $('#redoKept').hidden=!keep.length;
      $('#redoKept').textContent=`已跳过 ${keep.map(g=>span(g.targets)).join('、')} 镜，保留后续改动或已有方案。`;
      const active=base.filter(g=>groups.includes(g)).length;
      all.disabled=!base.length;all.checked=!!active&&active===base.length;all.indeterminate=!!active&&!all.checked;
      const scope=$('#redoScope')?.value||'marks';
      $('#redoScopeSlot').innerHTML=scopeFields('redoScope',count);
      $('#redoScope').value=scope;
      $('#redoRefLabel').hidden=!count.notes.some(n=>n.referenceHash);
      $('#redoSummary').textContent=`${groups.length} 组 · ${count.notes.length} 条 · 涉及 ${count.shots} 镜`;
      const total=count[scope==='marks'?'marks':'shots'],limit=+$('#redoLimit').value;
      const changed=groups.some(protectedGroup),closed=redraw&&groups.some(g=>g.closed);
      $('#redoProtected').hidden=!changed;
      $('#redoProtected').textContent=closed?'所选组包含已关闭的批注，请取消勾选或先重新打开。':
        '已包含有后续改动或已处理的组。将使用这次选定的历史画面，当前剪辑仍保留。';
      $('#redoCost').textContent=(redraw?'调用 1 次 Codex。发送原批注、改前的相关代码与勾选的图片。':
        explain(total,limit)+' 发送所选批注、绘图代码和检查帧。')+' 使用当前账号额度，不会自动采纳。';
      $('#redoData').textContent=(redraw?'原批注、相关分镜、字幕时间、改前代码及勾选的图片。':
        '每镜最多 9 个时点，发送同组相关批注、该镜分镜与字幕时间、绘图代码和检查图，复核时另附最多 2 张对照图。')+
        ' 包含补充要求与勾选的参考图，视频和音轨留在本机。';
      goBtn.disabled=!groups.length||closed;
      goBtn.textContent=!groups.length?'请先选择':redraw?`确认重新起草 ${count.notes.length} 条`:`确认检查 ${total} 镜 · 最多 ${total*(limit+1)} 次`;
    }
    function submit(){
      const groups=selected(),refs=!$('#redoRefLabel').hidden&&$('#redoRefs').checked;
      const fields={source:round.id,current:state.current,groups:groups.map(g=>g.id),
        includeChanged:groups.some(protectedGroup),note:groups[0].notes[0],
        ...request($('#redoScope').value,$('#redoLimit').value,$('#redoFocus').value,refs)};
      if(mode==='draft')return run('redraft-batch',{...fields,frames:$('#redoFrames').checked});
      return run('check-batch',fields);
    }
    $('#runChecks').onclick=()=>{mode='check';update();};
    $('#draftAgain').onclick=()=>{mode='draft';update();};
    el.onchange=e=>{
      if(e.target.id==='redoSource')return show();
      if(e.target===all)for(const g of round.groups){
        if(!protectedGroup(g))el.querySelector(`[value="${g.id}"]`).checked=all.checked;
      }
      update();
    };
    show();
  }
  function trialOptions(b){
    const t=totals(b.selected.map(({n})=>({notes:[n.id],targets:n.targets})));
    return `<div id="afterTrial"><label class="check"><input type="checkbox" id="includeChecks">统一试绘后接着批量检查</label>
      <div id="afterTrialScope" hidden>
        <div class="redoSettings">${scopeFields('trialScope',t)}${modeFields('trialLimit')}</div>
        <p class="sendInfo"></p></div></div>`;
  }
  function bindTrial(b){
    const t=totals(b.selected.map(({n})=>({notes:[n.id],targets:n.targets})));
    const update=()=>{
      const run=$('#includeChecks').checked;
      $('#afterTrialScope').hidden=!run;
      $('#afterTrialScope p').textContent=explain(t[$('#trialScope').value],+$('#trialLimit').value)+
        ' 使用账号额度，发送本轮相关批注、分镜与字幕时间、绘图代码和每镜最多 9 个时点的检查图。复核可另附最多 2 张对照图。视频、音轨和参考图不发送。';
      $('#modal [data-do="confirm"]').textContent=run?'信任并试绘、发送检查':'信任并统一试绘';
    };
    $('#afterTrial').onchange=update;update();
  }
  function trial(fields){
    if(!$('#includeChecks')?.checked)return run('compare-batch',fields);
    return run('compare-and-check',{...fields,...request($('#trialScope').value,$('#trialLimit').value)});
  }
  function counts(q){
    const pending=q.items.filter(m=>m.status==='waiting').length;
    if(pending)return `${pending} 镜待核对源码`;
    const done=q.items.filter(m=>['pass','flag'].includes(m.status)).length;
    return `${done} / ${q.items.length} 镜已检查`;
  }
  function view(id){
    if(lastJob?.phase==='running'&&lastJob.series?.items&&(!id||id===lastJob.queue)){
      compactProgress(false);
      $('#jobQueue').open=true;
      return;
    }
    const q=queueBy(id)||state.queues[0];
    if(!q)return toast('还没有批量检查记录');
    stopAll();
    const waiting=q.items.filter(canContinue);
    const later=q.items.filter(m=>m.status==='queued');
    const verified=q.items.filter(canCombine);
    const combined=state.notes.flatMap(n=>n.offers.filter(o=>o.series===q.id).map(o=>({n,o}))).at(-1);
    const rows=q.items.map((m,i)=>{
      const r=checkBy(m.check),detail=r?.rounds.at(-1)?.summary||r?.message||m.message;
      const line=['cancelled','error','waiting','interrupted'].includes(m.status)?r?.message||m.message:detail;
      return `<button data-item="${i}" ${r?'':'disabled'}><b>${num(m.n)} 镜</b>
        <span class="queueState ${m.status}">${esc(states[m.status])}</span>
        <small>${r?`${r.calls} 次 · ${Math.round(r.elapsed)} 秒`:''}</small>
        ${line?`<span class="queueDetail">${esc(line)}</span>`:''}</button>`;
    }).join('');
    const select=state.queues.map(v=>`<option value="${v.id}" ${v===q?'selected':''}>${time(v.created)} · ${v.items.length} 镜 · ${esc(states[v.status])}</option>`).join('');
    const calls=q.items.reduce((s,m)=>s+(checkBy(m.check)?.calls||0),0);
    const available=lastJob?.phase!=='running'&&q.current===state.current;
    modal('批量检查记录',`<div id="queueDetails">
      <div class="between"><select id="queuePick" aria-label="检查批次">${select}</select><b>${calls} 次调用 · ${Math.round(q.elapsed)} 秒</b></div>
      <p>${esc(q.focus)||'按原批注检查'} · ${q.limit?'每镜最多修正一次':'只检查'}</p>
      ${q.current!==state.current?'<p class="warn">剪辑已变化，保留这轮结果供回看。请从新版本重新发起检查。</p>':''}
      <div class="picklist queueList">${rows}</div>
      <div class="queueActions">
        ${available&&waiting.length?`<button id="trustChecks" class="primary">集中核对源码 · ${waiting.length} 镜</button>`:''}
        ${available&&verified.length>1?`<button id="combineChecks" class="primary">合并试绘修正 · ${verified.length} 镜</button>`:''}
        ${combined?'<button id="viewCombined">查看合并对比</button>':''}
        ${available&&later.length?`<button id="resumeChecks">继续未开始的 ${later.length} 镜</button>`:''}</div>
      <small>点击镜号查看对应版本、检查意见和帧。新方案要在对比页手动采纳。</small>
    </div>`,null,null,'关闭');
    $('#queuePick').onchange=e=>view(e.target.value);
    $('.queueList').onclick=e=>{
      const button=e.target.closest('button[data-item]');
      if(!button||button.disabled)return;
      const record=checkBy(q.items[+button.dataset.item].check);
      $('#modal').close();
      inspectionUI.open(record);
    };
    if($('#trustChecks'))$('#trustChecks').onclick=()=>trust(q,waiting).catch(e=>toast(e.message,true));
    if($('#combineChecks'))$('#combineChecks').onclick=()=>trust(q,verified,true).catch(e=>toast(e.message,true));
    if($('#viewCombined'))$('#viewCombined').onclick=()=>{
      $('#modal').close();noteId=combined.n.id;offerId=combined.o.id;go('compare');
    };
    if($('#resumeChecks'))$('#resumeChecks').onclick=()=>{
      modal('继续未开始的检查',`<p>只继续下列 ${later.length} 镜，不重复提交已经开始过的镜头。</p>
        <p>${later.map(m=>num(m.n)).join('、')}</p><p>${explain(later.length,q.limit)}</p>
        <p>沿用本轮批注、检查重点、分镜、字幕时间和绘图代码，每镜最多 9 个时点的图片${q.references?'和已选参考图':''}，复核另附最多 2 张对照图。使用当前账号额度。</p>`,
        '确认继续',()=>run('resume-checks',{queue:q.id,updated:q.updated,tune:!!q.limit,send:true}));
    };
  }
  async function trust(q,waiting,combine=false){
    const code=new Map();
    for(const m of waiting){
      const r=checkBy(m.check);
      const offer=combine?r.rounds.at(-1).offer:r.pending;
      const o=noteBy(r.child).offers.find(o=>o.id===offer);
      if(!code.has(o.key)){
        const v=await api('code/'+r.child+'/'+o.id);
        if(v.key!==o.key)throw new Error('待试绘的源码已更新，请先刷新');
        code.set(o.key,{source:numberedCode(v.code,o.mathLines),items:[]});
      }
      code.get(o.key).items.push(m);
    }
    const sections=[...code].map(([key,v])=>`<section>
      <label class="check"><input name="approved" type="checkbox" checked value="${key}">第 ${v.items.map(m=>num(m.n)).join('、')} 镜 · ${key.slice(0,10)}</label>
      ${v.source}</section>`).join('');
    const text=combine?'只将勾选的修正叠加在当前剪辑上。其他尚未采纳的方案不包含在内。共用转场可能变化，请看片后再统一采纳。不会调用 Codex。':
      `试绘后按原帧号复核，发送同范围的批注、检查重点、分镜和字幕时间、修改后的代码、抽帧与上轮对照图${q.references?'和所选参考图':''}。使用当前账号额度，不会自动采纳。`;
    modal(combine?'合并试绘已复核的修正':'核对源码并复核',`<div class="reviewCode" id="queueCode">${sections}</div>
      <p class="warn">以当前用户权限在本机运行勾选的 Python 源码，可以访问本机文件。只运行你信任的版本。</p>
      <p>${text}</p><p id="remainingChecks"></p>`,
      combine?'信任并合并试绘':'信任并试绘复核',()=>{
        const trust=chosen(),body={queue:q.id,updated:q.updated,trust};
        return combine?run('compare-fixes',{...body,note:checkBy(Object.keys(trust)[0]).child}):
          run('continue-checks',{...body,send:true});
      });
    function chosen(){
      const approved={};
      for(const el of $$('#queueCode input:checked'))for(const m of code.get(el.value).items)approved[m.check]=el.value;
      return approved;
    }
    const update=()=>{
      const count=Object.keys(chosen()).length;
      $('#modal [data-do="confirm"]').disabled=!count;
      $('#remainingChecks').textContent=combine?`已选 ${count} 镜，保留单镜检查记录。`:
        `已选 ${count} 镜，最多再调用 ${count} 次 Codex，等待期间可手动停止。`;
    };
    $('#queueCode').onchange=update;update();
  }
  function finish(job){
    const q=queueBy(job.queue);
    if(!q)return toast(job.message,job.phase==='error');
    if(tab!=='compare')return toast(job.message,job.phase==='error');
    if($('#modal').open&&!$('#queueDetails'))return toast(job.message,job.phase==='error');
    if(job.action==='compare-and-check'&&noteBy(job.note)){
      noteId=job.note;offerId=noteNow().active;
    }
    render();
    view(q.id);
  }
  return {buttons,choose,view,trialOptions,bindTrial,trial,finish,progress};
})();
