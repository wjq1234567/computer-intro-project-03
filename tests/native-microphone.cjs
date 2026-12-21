// Optional browser regression: node tests/native-microphone.cjs [chrome|msedge]
// Playwright only. Serve the real UI against in-memory fixtures.
// No Studio process, physical microphone, saved takes or project required.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const http=require('node:http');
const path=require('node:path');
const {chromium}=require('playwright');

function project(depth){
  return {title:'录音练习',rev:0,nonce:'local',total:1,current:'demo',history:[{id:'demo',plan:{edits:{}}}],
    notes:[],job:{phase:'idle'},shots:[{n:1,code:'01',part:1,group:'练习',title:'测试',text:'测试',
      start:0,end:1,voice:{first:0,samples:48000,peaks:[]}}],
    cues:[{n:1,k:0,a:.1,b:.8,text:'声音测试'}],dubbing:{rate:48000,depth,window:960},
    voiceDraft:{token:'new',count:0,lines:[],repairVersion:1,maxSeconds:300,maxBytes:64*1024*1024,minSamples:2400}};
}

function silence(depth,frames=48000){
  const step=depth/8,size=frames*step,bytes=Buffer.alloc(44+size);
  bytes.write('RIFF');bytes.writeUInt32LE(36+size,4);bytes.write('WAVEfmt ',8);
  bytes.writeUInt32LE(16,16);bytes.writeUInt16LE(1,20);bytes.writeUInt16LE(1,22);
  bytes.writeUInt32LE(48000,24);bytes.writeUInt32LE(48000*step,28);
  bytes.writeUInt16LE(step,32);bytes.writeUInt16LE(depth,34);
  bytes.write('data',36);bytes.writeUInt32LE(size,40);
  return bytes;
}

function wind(depth){
  const bytes=silence(depth),width=depth/8;
  for(let i=0;i<48000;i++){
    const t=i/48000,w=Math.abs(t-.5)<.06 ? .5+.5*Math.cos(2*Math.PI*(t-.5)/.12) : 0;
    const x=.12*Math.sin(2*Math.PI*160*t)+.05*Math.sin(2*Math.PI*320*t)+w*.35*Math.sin(2*Math.PI*54*t);
    bytes.writeIntLE(Math.round(x*2**(depth-1)),44+width*i,width);
  }
  return bytes;
}

function syntheticInput(){
  const fx=window.fx={mode:'tone',requests:[],tracks:[],played:[]};
  const start=AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start=function(...args){
    fx.played.push(this.buffer);return start.apply(this,args);
  };
  navigator.mediaDevices.enumerateDevices=async()=>[{kind:'audioinput',deviceId:'test',label:'测试输入'}];
  navigator.mediaDevices.getUserMedia=async options=>{
    fx.requests.push(options);
    if(fx.mode==='denied')throw new DOMException('','NotAllowedError');
    if(fx.mode==='missing')throw new DOMException('','NotFoundError');
    if(fx.mode==='pending')await new Promise(resolve=>fx.grant=resolve);
    fx.ctx??=new AudioContext({sampleRate:48000});
    await fx.ctx.resume();
    const dest=fx.ctx.createMediaStreamDestination();
    fx.tracks.push(...dest.stream.getTracks());
    const tone=fx.ctx.createOscillator(),gain=fx.ctx.createGain();
    gain.gain.value=fx.mode==='silent'?0:.5;
    tone.connect(gain).connect(dest);tone.start();
    return dest.stream;
  };
}

async function exercise(browser,origin,depth){
  const page=await browser.newPage({viewport:{width:390,height:844}});
  const app=project(depth),errors=[],posted=[];
  const click=s=>page.click(s),visible=s=>page.waitForSelector(s);
  const ended=()=>page.waitForFunction(()=>fx.tracks.every(t=>t.readyState==='ended'));
  const close=async()=>{await page.keyboard.press('Escape');await page.waitForSelector('#voiceEditor',{state:'hidden'});};
  const mode=name=>page.evaluate(v=>fx.mode=v,name);
  const value=s=>page.locator(s).inputValue();
  const quick='[data-record="0"]',ready='#micStop:enabled';
  let recording,take,releaseDraft,reads=0,unavailable=false,originalClip,balanced,pauseRequest;
  const store=new Map();
  page.setDefaultTimeout(7000);
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(syntheticInput);
  await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),file=url.pathname;
    if(url.origin!==origin)return route.abort();
    if(request.method()==='POST')posted.push(file);
    if(file==='/api/state')return route.fulfill({json:app});
    if(file==='/api/chat')return route.fulfill({json:app.chat});
    if(file==='/preview/trial.mp4')return route.fulfill({status:204});
    if(file==='/api/voice-upload'){
      recording=request.postDataBuffer();
      const audio=originalClip?'sample'+store.size:'voice';
      store.set('/take/'+audio+'.wav',recording);
      return route.fulfill({json:{audio,rate:48000,samples:recording.readUInt32LE(40)/(depth/8)}});
    }
    if(file==='/api/voice-stage'){
      take=request.postDataJSON();
      return route.fulfill({json:app.voiceDraft});
    }
    if(file==='/api/voice-balance'){
      balanced=request.postDataJSON().items;
      return route.fulfill({json:{...app.voiceDraft,undoBalance:balanced.length}});
    }
    if(file==='/api/voice-unbalance')return route.fulfill({json:app.voiceDraft});
    if(file==='/api/voice-pauses'){
      pauseRequest=request.postDataJSON();
      if(pauseRequest.items[0].k!==undefined){
        const d=app.voiceDraft;
        for(const {k,frames} of pauseRequest.items){
          const g=d.sentencePauses[k];
          Object.assign(g,{changed:true,frames,samples:4800+frames*1600,end:g.oldEnd+frames/30});
        }
        d.token='inside';d.pauseCount=4;d.total-=.1;
        return route.fulfill({json:d});
      }
      const [{frames}]=pauseRequest.items;
      const d=app.voiceDraft,gap=d.pauses[0],total=3+frames/30;
      Object.assign(gap,{changed:true,frames,samples:14400+frames*1600,end:1.1+frames/30});
      Object.assign(d,{token:'staged',pauseCount:1,total,shots:[
        {n:1,last:2,members:[1,2],oldStart:0,oldEnd:2,start:0,end:total-1}
      ]});
      return route.fulfill({json:d});
    }
    const gap=/^\/dubbing\/pause\/\d+\/(-?\d+)\.wav$/.exec(file);
    if(gap)return route.fulfill({contentType:'audio/wav',body:silence(depth,14400+Number(gap[1])*1600)});
    const inside=/^\/dubbing\/pause\/1\/[012]\/(-?\d+)\.wav$/.exec(file);
    if(inside)return route.fulfill({contentType:'audio/wav',body:silence(depth,4800+Number(inside[1])*1600)});
    if(file.startsWith('/movie/'))return route.fulfill({status:204});
    if(file.startsWith('/dubbing/'))return route.fulfill({contentType:'audio/wav',body:originalClip||silence(depth)});
    if(store.has(file))return route.fulfill({contentType:'audio/wav',body:store.get(file)});
    if(file==='/take/adjacent.wav'){
      if(unavailable)return route.fulfill({status:404});
      if(++reads===1)await new Promise(resolve=>releaseDraft=resolve);
      const body=silence(depth),sample=Buffer.alloc(depth/8);
      sample.writeIntLE(2**(depth-3),0,depth/8);body.fill(sample,44);
      return route.fulfill({contentType:'audio/wav',body});
    }
    if(/^\/(native[-a-z]*\.(html|css|js)|logo\.svg)$/.test(file))
      return route.fulfill({path:path.join(__dirname,'../plugins/filmset/web',file.slice(1))});
    return route.abort();
  });
  await page.goto(origin+'/native.html#dubbing/01');
  await visible('#dubPlay:enabled');await click('[data-take="0"]');await visible('#micSource');
  assert.ok(await page.isHidden('#takeContext'));
  assert.equal(await page.evaluate(()=>fx.requests.length),0);
  await page.selectOption('#micSelect','test');
  await mode('denied');await click('#takeRecord');await visible('#takeError');
  assert.match(await page.innerText('#takeError'),/未获授权/);
  assert.ok(await page.isEnabled('#takePick'));await close();

  await mode('pending');await click(quick);await visible('#micPanel');await click('#micCancel');
  await page.evaluate(()=>fx.grant());await page.waitForFunction(()=>fx.tracks.length===1);await ended();
  assert.ok(await page.isDisabled('#modal [data-do=confirm]'));
  await close();
  await mode('tone');await click(quick);await visible(ready);
  assert.equal(await page.evaluate(()=>fx.requests.at(-1).audio.deviceId.exact),'test');
  assert.equal(await page.evaluate(()=>fx.requests.at(-1).video),false);
  await page.waitForFunction(()=>document.querySelector('#micClock').textContent>='00:00.30');
  await click('#micPause');await page.waitForTimeout(110);
  const frozen=await page.innerText('#micClock');
  await page.waitForTimeout(170);assert.equal(await page.innerText('#micClock'),frozen);
  await click('#micPause');await page.waitForFunction(t=>document.querySelector('#micClock').textContent>t,frozen);
  await click('#micStop');await visible('#takeCanvas');await ended();
  await page.fill('#takeIn','0.025');await page.press('#takeIn','Tab');
  const original=await value('#takeOut');
  await click('#takeListen');await visible('#takeHead');
  await click('#takeRecord');await visible(ready);await click('#micCancel');await ended();
  await click('#takeRecord');await visible(ready);
  await page.evaluate(()=>fx.tracks.at(-1).dispatchEvent(new Event('ended')));
  await visible('#takeError');await ended();
  assert.match(await page.innerText('#takeError'),/保留上一条/);
  await mode('missing');await click('#takeRecord');await visible('#takeError');
  assert.match(await page.innerText('#takeError'),/找不到/);
  await mode('silent');await click('#takeRecord');await visible(ready);await click('#micStop');
  await visible('#takeError');await ended();
  assert.match(await page.innerText('#takeError'),/没有录到声音/);
  assert.equal(await value('#takeIn'),'0.025');assert.equal(await value('#takeOut'),original);
  assert.deepEqual(posted,[]);
  await page.click('#modal [data-do=confirm]');await page.waitForSelector('#voiceEditor',{state:'hidden'});
  assert.deepEqual(posted,['/api/voice-upload','/api/voice-stage']);
  assert.equal(recording.toString('ascii',0,4),'RIFF');
  assert.equal(recording.readUInt16LE(22),1);assert.equal(recording.readUInt32LE(24),48000);
  assert.equal(recording.readUInt16LE(34),depth);assert.equal(recording.readUInt32LE(40),take.end*depth/8);
  assert.equal(take.start,1200);assert.equal(take.audio,'voice');
  assert.ok(recording.subarray(44).some(x=>x!==0));
  await mode('tone');await click(quick);await visible(ready);await close();await ended();
  await click(quick);await visible(ready);
  await page.evaluate(()=>window.dispatchEvent(new Event('pagehide')));await ended();
  await page.waitForSelector('#voiceEditor',{state:'hidden'});
  await click(quick);await visible(ready);await click('#micPause');await click('#micStop');
  await visible('#takeCanvas');await ended();await close();
  // Shorten the fixture's limit to check auto-stop without a five-minute wait.
  app.voiceDraft.maxSeconds=.525;
  await page.reload();await click(quick);await visible('#takeCanvas');await ended();
  assert.equal(await value('#takeOut'),'0.525');
  assert.match(await page.innerText('#takeStatus'),/自动停止/);
  await close();
  // Use a freshly recorded line, a staged neighbour, and a deliberately
  // slow fetch. A play-stop-play sequence must produce only one source.
  app.cues=[{n:1,k:0,a:.01,b:.18,text:'上句'},{n:1,k:1,a:.24,b:.64,text:'本句'},
    {n:1,k:2,a:.71,b:.91,text:'下句'}];
  app.voiceDraft.lines=[{n:1,k:2,changed:true,text:'下句草稿',take:{audio:'adjacent',start:2400,end:12000}}];
  await page.reload();await visible('#dubPlay:enabled');
  await click('[data-record="1"]');await visible('#takeCanvas');await ended();
  await page.fill('#takeIn','.025');await page.press('#takeIn','Tab');
  await page.fill('#takeOut','.425');await page.press('#takeOut','Tab');
  assert.match(await page.innerText('.joinParts'),/下句草稿/);
  const firstRead=page.waitForRequest(r=>r.url().endsWith('/take/adjacent.wav'));
  await click('#takeJoin');await firstRead;
  await click('#takeJoin');await click('#takeJoin');
  assert.ok(releaseDraft);releaseDraft();
  await visible('.joinParts .on[data-side="0"]');await visible('#takeHead');
  assert.deepEqual(await page.evaluate(()=>{
    const a=fx.played.at(-1).getChannelData(0);
    // Browser decoders may scale positive PCM by either 32767 or 32768.
    return [fx.played.length,a.length,a[0],a.subarray(11040,30240).some(x=>x!==0),a[33599],
      Math.abs(a[33600]-.25)<1/32767,a[33600]===a.at(-1)];
  }),[1,43200,0,true,0,true,true]);
  await page.press('[data-bound="0"]','ArrowRight');
  assert.ok(await page.isHidden('#takeHead'));assert.match(await page.innerText('#takeJoin'),/试听衔接/);
  await page.selectOption('#joinMode','out');
  assert.ok(await page.isHidden('.joinParts [data-side="-1"]'));
  await page.check('#joinLoop');await click('#takeJoin');
  await page.waitForFunction(()=>fx.played.length>=3);
  assert.equal(await page.evaluate(()=>fx.played.at(-1).length),31680);
  await page.selectOption('#joinMode','in');
  assert.ok(await page.isHidden('.joinParts [data-side="1"]'));
  assert.match(await page.innerText('#takeJoin'),/试听衔接/);
  await page.uncheck('#joinLoop');await click('#takeJoin');await visible('#takeHead');
  assert.equal(await page.evaluate(()=>fx.played.at(-1).length),29760);
  await page.selectOption('#joinMode','all');
  await page.fill('#takeCaption','本句新词');
  await click('#joinBefore');await visible('.joinParts .on[data-side="0"]');
  assert.equal(await page.innerText('.joinParts .on div'),'本句');
  assert.ok(await page.isHidden('#takeHead'));
  assert.deepEqual(await page.evaluate(()=>{
    const a=fx.played.at(-1).getChannelData(0),b=fx.played[0].getChannelData(0);
    return [a.length,a.subarray(11040,30240).every(x=>x===0),a.slice(30240).every((x,i)=>x===b[30240+i])];
  }),[43200,true,true]);
  await click('#takeJoin');await visible('#takeHead');
  assert.equal(await page.innerText('.joinParts .on div'),'本句新词');
  assert.equal(await page.evaluate(()=>fx.played.at(-1).length),42720);
  await click('#takeRecord');await visible(ready);
  assert.ok(await page.isHidden('#takeContext'));
  await click('#micCancel');await ended();await close();
  assert.equal(reads,1);assert.equal(posted.length,2);
  // A missing neighbour is reported in place, never silently replaced.
  // A retry must not reuse the failed fetch.
  unavailable=true;
  await click('[data-take="1"]');await click('#takeJoin');await visible('#joinError');
  assert.match(await page.innerText('#joinError'),/相邻/);
  unavailable=false;await click('#takeJoin');await visible('.joinParts .on');
  assert.ok(await page.isHidden('#joinError'));await close();
  // Edge scopes are available before any recording. Check the file import
  // path too. Only the import uploads data, never the audition itself.
  await click('[data-take="0"]');await visible('#takeJoin');
  assert.ok(await page.isHidden('#joinBefore'));
  assert.deepEqual(await page.locator('#joinMode option').evaluateAll(list=>list.map(x=>x.value)),['all','out']);
  await click('#takeJoin');await visible('.joinParts .on');
  await page.waitForFunction(()=>!document.querySelector('#takeJoin').dataset.original);
  assert.equal(await page.evaluate(()=>fx.played.at(-1).length),30240);
  assert.equal(posted.length,2);assert.deepEqual(errors,[]);
  await page.setInputFiles('#takeUpload',{name:'test.wav',mimeType:'audio/wav',buffer:silence(depth)});
  await visible('#takeCanvas');await click('#takeJoin');await visible('#takeHead');
  assert.equal(await page.evaluate(()=>fx.played.at(-1).length),70080);
  await close();
  await click('[data-take="2"]');await visible('#takeJoin:enabled');
  assert.deepEqual(await page.locator('#joinMode option').evaluateAll(list=>list.map(x=>x.value)),['all','in']);
  await close();
  assert.deepEqual(posted.slice(2),['/api/voice-upload']);assert.deepEqual(errors,[]);
  // A pop in the original is repairable without a new recording. Keep all
  // processing local to the browser until the user explicitly stages it.
  originalClip=wind(depth);app.voiceDraft.maxSeconds=300;
  app.voiceDraft.lines=[];app.cues=[{n:1,k:0,a:0,b:1,text:'原句'}];
  await page.reload();await visible('#dubPlay:enabled');
  await click('[data-take="0"]');await click('#repairPublished');await visible('#fixWet:enabled');
  assert.equal(await page.locator('.fixMarks i').count(),1);
  assert.equal(await value('#takeOut'),'1.000');
  await click('#fixDry');await visible('#takeHead');await click('#fixWet');await visible('#takeHead');
  const compare=()=>page.evaluate(()=>fx.played.slice(-2).map(b=>b.getChannelData(0)
    .reduce((s,v)=>s+v*v,0)));
  const [unfiltered,filtered]=await compare();assert.ok(filtered<unfiltered*.96);
  await click('#fixWet');await page.selectOption('#fixLevel','3');await visible('#fixWet:enabled');
  assert.equal(posted.length,3);
  await click('#modal [data-do=confirm]');await page.waitForSelector('#voiceEditor',{state:'hidden'});
  assert.deepEqual(posted.slice(-3),['/api/voice-upload','/api/voice-upload','/api/voice-stage']);
  assert.equal(take.repair.level,3);assert.notEqual(take.repair.source,take.audio);
  const before=store.get('/take/'+take.repair.source+'.wav'),after=store.get('/take/'+take.audio+'.wav');
  assert(before.equals(originalClip));assert(!after.equals(before));
  const [[a,b]]=take.repair.regions;
  assert(before.subarray(0,44+a*depth/8).equals(after.subarray(0,44+a*depth/8)));
  assert(before.subarray(44+b*depth/8).equals(after.subarray(44+b*depth/8)));
  app.voiceDraft.lines=[{n:1,k:0,changed:true,text:take.text,take}];
  await page.reload();await visible('#dubPlay:enabled');await click('#inspectVoice');
  await visible('.fixItem [data-source=movie].flagged');
  await page.uncheck('#fixFilter');
  await click('.fixItem [data-source=movie]');await visible('#fixWet:enabled');
  await click('#repairPublished');await visible('#fixWet:enabled');assert.equal(await value('#fixLevel'),'3');
  await click('#fixUndo');await page.waitForSelector('#fixDetail',{state:'hidden'});
  await click('#takeListen');await visible('#takeHead');
  assert.equal(await page.evaluate(()=>fx.played.at(-1).getChannelData(0).reduce((s,v)=>s+v*v,0)),unfiltered);
  await click('#fixScan');await visible('#fixWet:enabled');await click('#fixRemove');
  await visible('#fixMark:enabled');await click('#fixMark');await page.keyboard.press('Enter');
  await visible('#fixWet:enabled');assert.match(await page.innerText('#fixSpot'),/手动/);
  await close();await visible('#fixList');assert.equal(await page.isChecked('#fixFilter'),false);
  await page.keyboard.press('Escape');
  // Unstaged microphone and imported audio use exactly the same panel.
  const prior=posted.length;
  await click(quick);await visible(ready);
  await page.waitForFunction(()=>document.querySelector('#micClock').textContent>='00:00.30');
  await click('#micStop');await visible('#takeCanvas');await ended();
  await click('#fixScan');await visible('#fixMark:enabled');await click('#fixMark');
  await page.keyboard.press('Enter');await visible('#fixWet:enabled');
  await click('#fixUndo');await close();assert.equal(posted.length,prior);
  await click('[data-take="0"]');await visible('#takePick:enabled');
  const quiet=Buffer.from(originalClip),size=depth/8;
  for(let i=44;i<quiet.length;i+=size)quiet.writeIntLE(quiet.readIntLE(i,size)>>1,i,size);
  await page.setInputFiles('#takeUpload',{name:'quiet.wav',mimeType:'audio/wav',buffer:quiet});
  await visible('#fixMatch:enabled');await page.check('#fixMatch');await visible('#fixWet:enabled');
  assert.match(await page.innerText('#fixDb'),/\+[56]\.[09] dB/);
  assert.equal(await page.innerText('#fixScan'),'修复喷麦');
  await click('#fixScan');await visible('#fixWet:enabled');
  assert.equal(await page.innerText('#fixScan'),'重新检测');
  assert.equal(await page.locator('.fixMarks i').count(),1);
  assert.equal(await page.isChecked('#fixMatch'),true);
  await close();assert.deepEqual(posted.slice(prior),['/api/voice-upload']);assert.deepEqual(errors,[]);

  // Rehearse a quiet replacement, retaining the pop repair in both versions
  // of the join. An unconfirmed balance must not change the local take store.
  const checkpoint=posted.length;
  app.cues=[{n:1,k:0,a:0,b:.18,text:'上句'},{n:1,k:1,a:.2,b:.75,text:'中间'},
    {n:1,k:2,a:.8,b:1,text:'下句'}];
  store.set('/take/quiet.wav',quiet);
  Object.assign(app.voiceDraft,{balanceVersion:1,count:1,total:1,shots:[{n:1}],
    lines:[{n:1,k:1,text:'中间',changed:true,take:{audio:'quiet',start:9600,end:36000}}]});
  await page.reload();await visible('#dubPlay:enabled');
  const volumeReady=()=>visible('#fixBalance:enabled');
  const listen=async selector=>{
    const n=await page.evaluate(()=>fx.played.length);
    await click(selector);await page.waitForFunction(n=>fx.played.length>n,n);
    await click(selector);
  };
  await click('[data-take="1"]');await volumeReady();await click('#fixScan');await visible('#fixWet:enabled');
  await listen('#takeJoin');await click('#fixBalance');await volumeReady();
  const gain=Number.parseFloat(await page.innerText('#fixDb'));
  assert.ok(gain>5&&gain<7);
  await listen('#joinNeutral');await listen('#takeJoin');
  assert.ok(await page.evaluate(()=>{
    const [x,y,z]=fx.played.slice(-3).map(b=>b.getChannelData(0));
    return x.length===48000&&x.every((v,i)=>y[i]===v)&&y.every((v,i)=>i>=9600&&i<36000||v===z[i])
      &&z.some((v,i)=>i>=9600&&i<36000&&Math.abs(v)>1.5*Math.abs(y[i]));
  }));
  await click('#fixLess');await volumeReady();
  assert.equal(await page.innerText('#fixDb'),'+'+(gain-.5).toFixed(1)+' dB');
  await click('#fixMore');await volumeReady();
  await click('#fixResetVolume');await volumeReady();
  assert.equal(await page.innerText('#fixDb'),'0.0 dB');
  assert.equal(await page.locator('.fixMarks i').count(),1);
  assert.ok(await page.isHidden('#joinNeutral'));await close();
  await click('[data-take="0"]');await click('#levelPublished');await volumeReady();
  await click('#fixLess');await volumeReady();await close();
  await click('#balanceVoice');await visible('#balanceAll:enabled');
  assert.equal(await page.locator('.balanceRow input:checked').count(),1);
  await listen('[data-sound=before]');await listen('[data-sound=after]');
  const [soft,aligned]=await compare();assert.ok(aligned>soft*1.2);
  await page.uncheck('#balanceAll');assert.ok(await page.isDisabled('#modal [data-do=confirm]'));
  await page.check('#balanceAll');assert.equal(posted.length,checkpoint);
  await click('#modal [data-do=confirm]');await visible('#undoVoiceBalance');
  assert.equal(balanced.length,1);assert.equal(balanced[0].k,1);assert.ok(balanced[0].gain>5);
  await click('#undoVoiceBalance');await click('#modal [data-do=confirm]');
  await page.waitForSelector('#undoVoiceBalance',{state:'hidden'});
  assert.deepEqual(posted.slice(checkpoint),['/api/voice-upload','/api/voice-balance','/api/voice-unbalance']);
  // Editing a pause alone must enable alignment. A/B uses identical cues.
  originalClip=null;
  Object.assign(app,project(depth),{total:3});
  const base=app.shots[0];
  app.shots=['01','02A','02B'].map((code,i)=>({...base,n:i+1,code,start:i,end:i+1,
    voice:{...base.voice,first:i*48000}}));
  app.cues=app.shots.map((s,i)=>({n:s.n,k:0,a:i+.1,b:i+.8,text:'第 '+s.code+' 镜'}));
  app.voiceDraft.pauses=[1,2].map(n=>({n,next:n+1,k:0,nextK:0,minFrames:-7,maxFrames:900,
    oldStart:n-.2,oldEnd:n+.1,start:n-.2,end:n+.1,pad:0,samples:14400,frames:0,savedFrames:0,changed:false}));
  const previous=posted.length,confirm='#modal [data-do="confirm"]';
  await page.goto(origin+'/native.html#dubbing/01');
  await page.reload();await visible('#dubPlay:enabled');await click('#editPauses');
  await visible('#pauseBand:not([hidden])');
  assert.equal(await value('#pauseSeconds'),'0.300');
  await page.check('#pauseLoop');await click('#pausePlay');await visible('#pauseNeedle');
  assert.equal(await page.evaluate(()=>fx.played.at(-1).length),81600);
  await click('[data-frames="-3"]');
  await page.waitForFunction(()=>fx.played.at(-1)?.length===76800);
  await click('#pauseBefore');await page.waitForFunction(()=>fx.played.at(-1)?.length===81600);
  await click('#pauseNext');assert.equal(await value('#pausePair'),'2');
  assert.match(await page.textContent('#pauseFrom'),/02A/);
  assert.match(await page.textContent('#pauseTo'),/02B/);
  assert.ok(await page.isHidden('#pauseNeedle'));
  await page.fill('#pauseSeconds','0');await page.press('#pauseSeconds','Enter');
  assert.equal(await value('#pauseSeconds'),'0.067');
  assert.match(await page.textContent(confirm),/2 处/);
  await click('#pauseReset');await click('#pausePrev');
  assert.equal(await value('#pauseSeconds'),'0.200');
  assert.ok(await page.evaluate(()=>{const e=document.querySelector('#pausePanel');return e.scrollWidth<=e.clientWidth;}));
  await page.keyboard.press('Escape');await page.waitForSelector('#pausePanel',{state:'hidden'});
  assert.deepEqual(posted.slice(previous),[]);
  await click('#editPauses');await page.fill('#pauseSeconds','0.201');await page.press('#pauseSeconds','Enter');
  assert.equal(await value('#pauseSeconds'),'0.200');
  await click(confirm);await visible('#voiceReview:enabled');
  assert.deepEqual(pauseRequest.items,[{n:1,next:2,frames:-3}]);
  assert.equal(pauseRequest.draft,'new');
  await click('#voiceReview');await visible('#voicePlan');
  assert.match(await page.textContent('.voiceRow'),/0\.300 秒 → 0\.200 秒/);
  await click('[data-fixcue="0"]');await visible('#pausePanel');
  assert.equal(await value('#pauseSeconds'),'0.200');
  assert.ok(await page.isDisabled(confirm));
  assert.deepEqual(posted.slice(previous),['/api/voice-pauses']);
  // Several gaps in the same shot can be adjusted before committing a
  // single batch. They share a key with neither the take nor the shot gap.
  app.cues.splice(0,1,...[0,1,2,3].map(k=>({n:1,k,a:k*.2+.05,b:k===3?.8:k*.2+.15,text:'台词 '+k})));
  app.voiceDraft.pauses[0].k=3;
  app.voiceDraft.sentencePauses=[0,1,2].map(k=>({n:1,next:1,k,nextK:k+1,minFrames:-1,maxFrames:900,
    oldStart:app.cues[k].b,oldEnd:app.cues[k+1].a,start:app.cues[k].b,end:app.cues[k+1].a,
    pad:0,samples:4800,frames:0,savedFrames:0,changed:false}));
  await page.reload();await visible('#dubPlay:enabled');
  assert.equal(await page.locator('[data-sentence-pause]').count(),3);
  await click('[data-sentence-pause="0"]');await visible('#pausePanel');
  assert.equal(await value('#pausePair'),'1:0');
  for(const k of [0,1,2]){
    if(k)await click('#pauseNext');
    await click('[data-frames="-1"]');
    assert.equal(await value('#pauseSeconds'),'0.067');
  }
  await click('#pausePrev');await page.selectOption('#pauseScope','passage');
  await click('#pausePlay');await page.waitForFunction(()=>fx.played.at(-1)?.length===31200);
  await click('#pauseBefore');await page.waitForFunction(()=>fx.played.at(-1)?.length===36000);
  assert.match(await page.textContent(confirm),/3 处/);
  await click(confirm);await visible('#editSentencePauses');
  assert.deepEqual(pauseRequest.items,[0,1,2].map(k=>({n:1,next:1,k,nextK:k+1,frames:-1})));
  assert.equal(pauseRequest.draft,'staged');
  await click('#editSentencePauses');await visible('#pausePanel');
  assert.equal(await value('#pausePair'),'1:1');
  assert.equal(await value('#pauseScope'),'passage');
  await page.keyboard.press('Escape');await page.waitForSelector('#pausePanel',{state:'hidden'});
  await click('#voiceReview');await visible('#voicePlan');
  assert.equal(await page.locator('[data-fixcue]').count(),4);
  await click('[data-fixcue="2"]');await visible('#pausePanel');
  assert.equal(await value('#pausePair'),'1:2');
  // While chat is using the current timeline, only publishing is gated.
  // Its status poll should release the open review without a page reload.
  app.chat={target:null,ticket:{id:'queued',phase:'queued',active:true,count:2,groups:1}};
  app.voiceDraft.shots[0].preview='trial.mp4';app.voiceDraft.ready=true;
  await page.reload();await visible('#dubPlay:enabled');await click('#voiceReview');
  await visible('#voiceChatWait');
  assert.ok(await page.isDisabled(confirm));
  assert.ok(await page.isEnabled('[data-fixcue="1"]'));
  app.chat.ticket={...app.chat.ticket,phase:'cancelled',active:false};
  await page.waitForSelector('#voiceChatWait',{state:'hidden'});
  assert.ok(await page.isEnabled(confirm));
  assert.deepEqual(posted.slice(previous),['/api/voice-pauses','/api/voice-pauses']);
  assert.equal(await page.evaluate(()=>fx.requests.length),0);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('Microphone, repair, level matching, context, shot and sentence pauses passed at '+depth+' bits');
}
(async()=>{
  const browser=await chromium.launch({channel:process.argv[2]||'chrome',headless:true,
    args:['--mute-audio','--use-fake-device-for-media-stream']});
  // Chromium loads AudioWorklet modules outside Playwright's page routes.
  const server=http.createServer((req,res)=>{
    if(!['/native-voice.js','/native-depop.js','/native-levels.js'].includes(req.url))return res.writeHead(404).end();
    res.writeHead(200,{'Content-Type':'text/javascript'});
    res.end(fs.readFileSync(path.join(__dirname,'../plugins/filmset/web',req.url.slice(1))));
  });
  try{
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    for(const depth of [16,24])await exercise(browser,'http://127.0.0.1:'+server.address().port,depth);
  }finally{await browser.close();server.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
