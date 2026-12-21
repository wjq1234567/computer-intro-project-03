'use strict';

// The native editor owns playback and the single background job. A check
// reuses those controls and keeps its snapshots even after navigating away.
window.inspectionUI=(()=>{
  let selected,round,shownOffer;
  const labels={ready:'待确认发送',preparing:'核对材料',sampling:'本机抽帧',examining:'看图检查',
    drawing:'本机试绘',pass:'抽查未见问题',flag:'需要人工审片',waiting:'待核对源码',
    error:'未完成',cancelled:'已停止',interrupted:'已中断'};
  function elapsed(t){
    t=Math.max(0,Math.round(t));
    return t<60?`${t} 秒`:`${Math.floor(t/60)} 分 ${t%60} 秒`;
  }
  function progress(job){
    const bar=$('#progress progress'),stop=$('#progress [data-do="cancel"]');
    const stats=[],steps=$('#jobSteps');
    const frames=job.rendering,local=job.stage==='sampling',checking=!!job.check;
    const waiting=job.stage==='examining'||(['codex','codex-batch','redraft-batch'].includes(job.action)&&job.percent===15);
    const title=frames?`绘制 ${num(frames.shot)} 镜 · ${frames.done} / ${frames.total} 帧`:
        local?`提取 ${num(job.shot)} 镜 · ${job.done} / ${job.total} 张`:job.message;
    const series=job.series;
    window.reprocessUI?.progress(job);
    const prefix=series?`${series.continuing?'集中复核':'批量检查'} ${series.index}/${series.count} · `:'';
    $('#jobText').textContent=job.stopping?'正在停止，保留已完成的步骤…':prefix+title;
    stop.disabled=!!job.stopping;
    const spent=Date.now()/1000-job.started+(series?.prior??job.elapsedBase??0);
    if(job.started)stats.push('已用 '+elapsed(spent));
    if(series){
      stats.push(`${num(job.shot)} 镜`,`累计调用 ${series.other+job.calls} / ${series.capacity} 次`);
    }else if(checking&&job.limit!=null){
      stats.push(`${num(job.shot)} 镜 · 第 ${job.round} 轮`,`Agent ${job.calls} / ${job.limit+1} 次`);
    }
    if(job.stage==='examining')stats.push('本次等待 '+elapsed(Date.now()/1000-job.stageStarted));
    if(frames?.parts>1)stats.push(`绘制片段 ${frames.part} / ${frames.parts}`);
    if(frames?.remaining>0)stats.push('本镜预计还需 '+elapsed(frames.remaining));
    $('#jobStats').textContent=stats.join('　');
    if(frames||local){
      const f=frames||job;
      bar.value=100*(f.overall??f.done)/(f.overallTotal??f.total);
    }else if(waiting||checking||series)bar.removeAttribute('value');
    else bar.value=job.percent;
    steps.hidden=!checking;
    if(checking){
      const stages=job.limit==null&&!series?['本机抽帧','等你确认']:job.limit===0?['抽帧','检查']:['抽帧','检查','试绘','复核'];
      const current=job.stage==='drawing'?2:job.round>1?3:local?0:1;
      steps.innerHTML=stages.map((name,i)=>`<span class="${i===current?'now':i<current?'done':''}">${name}</span>`).join('');
      if(job.check===selected&&$('#checkPanel .checkStatus')){
        $('.checkStatus').textContent=labels[job.stage];
        $('.checkHint').textContent=$('#jobText').textContent;
        $('.checkHeading small').textContent=stats.join(' · ');
        for(const el of $$('#beginCheck,#continueCheck'))el.hidden=true;
      }
      const recent=$('[data-do="checkHistory"] small');
      if(recent&&!series)recent.textContent=`${num(job.shot)} 镜 · ${labels[job.stage]}`;
    }
  }

  function sample(){
    if(lastJob?.phase==='running')return toast('请先等待当前任务完成');
    const n=noteNow(),o=offerNow(),c=o.comparison;
    stopAll();
    const pos=pairPosition(n,c,$('#after'));
    if(!pos||!n.targets.includes(pos.n))return toast('请先定位到该方案负责的镜头',true);
    return run('check-sample',{...pos,note:n.id,offer:o.id,base:c.base,next:c.next});
  }
  function open(r){
    selected=r.id;round=undefined;
    noteId=r.child&&noteBy(r.child)?r.child:r.note;
    offerId=noteId===r.note?r.offer:r.pending||r.rounds.at(-1)?.offer;
    if(!offerNow())offerId=noteNow()?.active;
    if(noteId===r.note&&offerNow()?.comparison){
      resumeFollowup={preview:offerNow().comparison.after,offset:r.offset};
    }
    go('compare');
    $('#checkPanel')?.scrollIntoView({block:'nearest'});
  }
  function finished(job){
    const r=state.checks?.find(x=>x.id===job.check);
    if(!r||tab!=='compare')return false;
    if(![r.note,r.child].includes(noteId)){
      const entry=$('[data-do="checkHistory"]');
      if(entry)entry.outerHTML=recent();
      else $('.tasklist .notes')?.insertAdjacentHTML('beforebegin',recent());
      return false;
    }
    open(r);
    return true;
  }
  function historical(r){
    const last=r.rounds.at(-1);
    if(!last||last.version===state.current)return false;
    const note=noteBy(r.child||r.note);
    return r.current!==state.current||note?.active!==(r.pending||last.offer);
  }
  function recent(){
    const r=state.checks?.[0];
    if(!r)return '';
    return `<button data-do="checkHistory" class="checkHistory">${icon('search',15)} 检查记录
      <small>${num(r.n)} 镜 · ${historical(r)?'历史方案':esc(labels[r.status])}</small></button>`;
  }
  function showHistory(){
    modal('画面检查记录',`<div id="checkHistory">${state.checks.map((r,i)=>{
      const stage=lastJob?.phase==='running'&&lastJob.check===r.id?lastJob.stage:r.status;
      return `<button data-record="${i}"><b>${num(r.n)} 镜 · ${esc(labels[stage])}</b>
        <small>${historical(r)?'历史方案 · ':''}${esc(r.created.slice(5,19).replace('T',' '))} · ${r.calls} 次调用</small>
        <span>${esc(r.focus||noteBy(r.note)?.text||'')}</span></button>`;
    }).join('')}</div>`,null,null,'关闭');
    $('#checkHistory').onclick=e=>{
      const btn=e.target.closest('[data-record]');
      if(!btn)return;
      $('#modal').close();
      open(state.checks[+btn.dataset.record]);
    };
  }
  const imageUrl=(r,k,i)=>`/check-image/${r.id}/${k}/${i}.png`;
  function setup(r){
    const parent=noteBy(r.note);
    const body=`<div id="checkSetup">
      <p>只检查第 ${num(r.n)} 镜的改后画面。发送批注与检查重点、分镜与字幕时间、绘图模块和 ${new Set(r.rounds[0].images).size} 张不同的图片（${r.points.length} 个时点）。模块可能包含同场景的其他镜头。允许修正时还会发送原场景函数。复核另附上轮意见和最多 2 张对照帧。视频和音轨留在本机。</p>
      <label for="checkFocus">检查重点 <small>可选</small></label>
      <textarea id="checkFocus" rows="2" maxlength="500" placeholder="例如检查求导时的括号和撇号，保留左边的几何图"></textarea>
      <label for="fixLimit">处理范围</label>
      <select id="fixLimit">
        <option value="0">只检查，给我问题和帧号</option>
        <option value="1" selected>最多修正 1 次，并复核</option>
        <option value="2">最多修正 2 次，并复核</option>
      </select>
      ${parent.referenceHash?'<label class="check"><input id="checkRef" type="checkbox">每轮附上这条批注的参考图</label>':''}
      <p class="warn" id="checkTrust">允许片场在本机重跑已试绘的 Python 方案，自动微调固定坐标、字号和内置数学标签。遇到新的绘图逻辑会暂停，请你核对源码。</p>
      <p class="sendInfo" id="checkCost"></p></div>`;
    modal(`交给 Codex 检查 · ${num(r.n)} 镜`,body,'确认发送',()=>{
      const limit=+$('#fixLimit').value;
      return run('check-run',{note:r.note,check:r.id,limit,tune:limit>0,send:true,
        focus:$('#checkFocus').value,reference:!!$('#checkRef')?.checked});
    });
    const update=()=>{
      const k=+$('#fixLimit').value;
      $('#checkTrust').hidden=!k;
      $('#checkCost').textContent=`最多发起 ${k+1} 次 Codex 任务，使用当前账号额度。等待期间可手动停止。无须继续时提前结束，成片不会自动更改。`;
      $('#modal [data-do="confirm"]').textContent=k?'允许调整并发送':'发送并检查';
    };
    $('#fixLimit').onchange=update;
    update();
  }
  async function confirmSource(r){
    const info=await api('code/'+r.child+'/'+r.pending);
    const candidate=noteBy(r.child).offers.find(o=>o.id===r.pending);
    if(info.key!==candidate.key)throw new Error('待试绘源码已经变化');
    modal('核对新方案并继续检查',`<p>第 ${num(r.n)} 镜 · 版本 ${info.key.slice(0,12)}</p>
      ${numberedCode(info.code,candidate.mathLines)}
      <p class="warn">新方案将以当前用户权限在本机运行 Python，能访问本机文件。只运行你信任的代码。</p>
      <p>试绘后继续按原范围复核${r.reference||r.relatedRefs?'，包括所选参考图':''}，最多再调用 ${r.limit+1-r.calls} 次 Codex。不会自动采纳。</p>`,
      '信任并试绘复核',()=>run('check-continue',{check:r.id,note:r.note,trust:info.key,send:true}));
  }
  function locate(r,k,frame){
    const item=r.rounds[k];
    const id=k===0?r.note:r.child;
    const n=noteBy(id),o=n?.offers.find(a=>a.id===item.offer),c=o?.comparison;
    if(!c||c.next!==item.version||!byId(n.n)||!byId(r.n))return toast('对比片段已更新，仍可放大查看保留的检查帧');
    const offset=Math.round(c.at*30)-n.frame+firstFrame(byId(r.n))-firstFrame(byId(n.n))+frame;
    if(noteId===id&&offerId===o.id)seekPair(offset);
    else{
      noteId=id;offerId=o.id;
      resumeFollowup={preview:c.after,offset};
      go('compare');
    }
    $('#after')?.scrollIntoView({block:'center'});
  }
  function viewFrame(r,k,i){
    const frame=r.points[i];
    const note=r.rounds[k].issues.find(m=>m.frame===frame);
    modal(`${num(r.n)} 镜 · 第 ${frame+1} 帧 · +${tc(frame/30,true)}`,
      `<img id="checkStill" src="${imageUrl(r,k,i)}" alt="第 ${frame+1} 帧">${note?`<p>${esc(note.detail)}</p>`:''}`,
      '在对比中定位',()=>locate(r,k,frame),'关闭');
  }
  function panel(n,o){
    const root=$('#checkPanel');
    const records=(state.checks||[]).filter(r=>(r.note===n.id&&r.offer===o?.id)||r.child===n.id);
    const runs=records.filter(r=>r.pending===o?.id||
      r.rounds.some(v=>v.offer===o?.id&&v.key===o.key&&v.version===o.comparison?.next));
    if(!runs.length){
      if(records.length&&o?.comparison)root.innerHTML='<p class="checkOther">这份方案尚无对应的检查结果。其他方案的结论仅适用于当时的画面。 <button data-do="checkHistory">查看历史检查</button></p>';
      return;
    }
    const r=runs.find(x=>x.id===selected)||runs.find(x=>x.n===n.n)||runs[0];
    if(selected!==r.id||shownOffer!==o.id){selected=r.id;round=undefined;shownOffer=o.id;}
    const here=r.rounds.findIndex(v=>v.offer===o.id);
    const k=round??(here<0?r.rounds.length-1:here),item=r.rounds[k];
    const related=r.child&&noteBy(r.child);
    const canAct=r.current===state.current;
    const final=k===r.rounds.length-1,matching=k===here;
    const status=!matching&&here>=0?'其他方案的抽帧':!final?'发现问题':labels[r.status];
    const number=r.limit==null?'本地取帧':`Agent ${r.calls} / ${r.limit+1} 次 · 修正 ${r.fixes} 次`;
    const headline=`<div class="between checkHeading">
      <div><strong>画面检查 · ${num(r.n)} 镜</strong><span class="checkStatus ${final&&matching&&r.status==='pass'?'ok':''}">${esc(status)}</span></div>
      ${runs.length>1?`<select id="checkRuns" aria-label="切换检查记录">${runs.map(v=>`<option value="${v.id}" ${v===r?'selected':''}>${num(v.n)} 镜 · ${esc(v.created.slice(5,19).replace('T',' '))}</option>`).join('')}</select>`:''}
      <small>${number} · 用时 ${elapsed(r.elapsed)}</small></div>`;
    const thumbs=item?.images.map((v,i)=>{
      const f=r.points[i],warning=item.issues.some(m=>m.frame===f);
      return `<button data-frame="${i}" class="${warning?'flagged':f===r.frame?'paused':''}" title="放大查看第 ${f+1} 帧">
        <img loading="lazy" src="${imageUrl(r,k,i)}" alt="第 ${f+1} 帧">
        <time>${(f/30).toFixed(2)} s</time></button>`;
    }).join('')||'';
    const issues=item?.issues.map(m=>`<button class="finding" data-issue="${m.frame}"><time>第 ${m.frame+1} 帧</time><span>${esc(m.detail)}</span></button>`).join('')||'';
    const actions=[];
    if(r.status==='ready'&&canAct&&!r.series)actions.push('<button class="primary" id="beginCheck">交给 Codex 检查</button>');
    if(r.status==='waiting'&&canAct&&related?.active===r.pending&&!related.closed)
      actions.push('<button class="primary" id="continueCheck">核对源码并继续</button>');
    if(related&&n.id!==related.id)actions.push('<button id="openCorrection">查看修正方案</button>');
    if(r.series&&state.queues?.some(q=>q.id===r.series))actions.push('<button id="openSeries">查看整批</button>');
    root.innerHTML=`<section class="inspection">${headline}
      ${r.rounds.length>1?`<div class="checkRounds">${r.rounds.map((a,i)=>`<button data-round="${i}" aria-pressed="${i===k}">${i?'修正 '+i:'初次抽查'}</button>`).join('')}</div>`:''}
      ${thumbs?`<div class="checkStrip">${thumbs}</div>`:''}
      ${item?.summary?`<p class="checkSummary">${esc(item.summary)}</p>`:''}${issues}
      <p class="checkHint">${esc(!matching&&here>=0?'当前显示的是另一方案的抽帧，点击缩略图可定位到对应版本。':!final?'这是修正前的画面，后续检查结论见对应方案。':r.message)}${!canAct?' 剪辑已变化，重新取帧后可检查新版本。':''}</p>
      <div class="checkFoot"><details><summary>步骤与耗时</summary>
        ${r.steps.map((s,i)=>{
          if(!['sampling','examining','drawing','preparing'].includes(s.stage))return '';
          const count=s.stage==='examining'&&r.rounds[s.round-1]?.attachments;
          const seconds=(r.steps[i+1]?.at??r.elapsed)-s.at;
          return `<p>第 ${s.round} 轮 · ${esc(labels[s.stage])}${count?` · ${count} 张图`:''} <time>${seconds<1?'&lt; 1 秒':elapsed(seconds)}</time></p>`;
        }).join('')}
        <small>用时不含等待你确认的时间。静帧抽查无法覆盖所有动作和声音。</small>
      </details>${actions.join('')}</div></section>`;
    if($('#checkRuns'))$('#checkRuns').onchange=e=>{selected=e.target.value;round=undefined;panel(n,o);};
    if(lastJob?.phase==='running')progress(lastJob);
    root.onclick=async e=>{
      const btn=e.target.closest('button');
      if(!btn)return;
      try{
        if(btn.id==='beginCheck')return setup(r);
        if(btn.id==='openCorrection')return open(r);
        if(btn.id==='openSeries')return reprocessUI.view(r.series);
        if(btn.id==='continueCheck')return await confirmSource(r);
        if(btn.dataset.frame!==undefined)return viewFrame(r,k,+btn.dataset.frame);
        if(btn.dataset.issue!==undefined)return locate(r,k,+btn.dataset.issue);
        if(btn.dataset.round!==undefined){round=+btn.dataset.round;panel(n,o);}
      }catch(err){toast(err.message,true);}
    };
  }
  return {progress,panel,finished,sample,recent,open,history:showHistory};
})();
