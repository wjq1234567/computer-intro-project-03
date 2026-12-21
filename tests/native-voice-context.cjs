// Run with node tests/native-voice-context.cjs. No browser, project or audio
// files needed. Each sample has a unique value to catch one-sample errors.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const code=fs.readFileSync(path.join(__dirname,'../plugins/filmset/web/native-dubbing.js'),'utf8');
const {voiceNeighbours,voiceSequence}=vm.runInNewContext(code+'\n;({voiceNeighbours,voiceSequence})');
const window={};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../plugins/filmset/web/native-pauses.js'),'utf8'),{window});
const rate=48000,seconds=x=>x/rate;
const context={sampleRate:rate,createBuffer(channels,length,sampleRate){
  const data=new Float32Array(length);
  return {numberOfChannels:channels,length,sampleRate,getChannelData:()=>data};
}};
function samples(start,length){
  const b=context.createBuffer(1,length,rate);
  for(let i=0;i<length;i++)b.getChannelData()[i]=(start+i)/1048576;
  return b;
}
const shots=[0,1,2].map(i=>({n:i+1,voice:{first:i*rate,samples:rate}}));
const published=shots.map(({voice})=>samples(voice.first,rate));
const local=samples(200000,100000),draft=samples(300000,95000),original=samples(400000,86543);
const cue=(n,k,a,b)=>({n,k,a:seconds(a),b:seconds(b)});
const cues=[cue(1,0,5,47003),cue(2,0,49007,90119),cue(3,0,96000,143998)];
const lines=[
  {n:1,k:0,changed:true,take:{audio:'draft',start:17,end:92401}},
  {n:2,k:0,changed:true,take:{audio:'overridden',start:10,end:79000}},
  {n:3,k:0,changed:true,applied:true,take:null,start:seconds(125179),end:seconds(211722)}
];
function read({take,original:base,shot}){
  if(take){assert.equal(take,'draft');return draft;}
  if(base){assert.equal(base.join('/'),'3/0');return original;}
  return published[shot-1];
}
const around=voiceNeighbours(cues,{lines},2,0);
const selection={buffer:local,bounds:[3001,99097]};
function check(mix,offset,ranges){
  const out=mix.buffer.getChannelData(0);
  assert.equal(mix.offset,offset);
  assert.equal(mix.spans.length,ranges.length);
  let pos=0;
  for(const [side,first,end] of ranges){
    const span=mix.spans.find(s=>s.side===side);
    assert.equal(span.start,pos);
    for(let i=first;i<end;i++)assert.equal(out[pos++],i/1048576);
    assert.equal(span.end,pos);
  }
  assert.equal(out.length,pos);
}
(async()=>{
  const play=mode=>voiceSequence(context,shots,around,selection,mode,read);
  // Both pauses cross a cut. Keep their actual samples, without fading or
  // inserting extra silence. A local selection overrides a previously saved take.
  const left=[-.5,47003,49007],right=[.5,90119,96000];
  check(await play('all'),0,[[-1,300017,392401],left,[0,203001,299097],right,[1,400000,486543]]);
  check(await play('in'),0,[[-1,320401,392401],left,[0,203001,275001]]);
  check(await play('out'),24096,[[0,227097,299097],right,[1,400000,472000]]);
  // Batch comparison supplies level-adjusted neighbours and the current
  // sentence but retains both original cross-shot gaps down to the sample.
  const balanced=around.map((p,i)=>({...p,selection:{buffer:local,bounds:[i*16000,(i+1)*16000]}}));
  check(await voiceSequence(context,shots,balanced,null,'all',read),0,
    [[-1,200000,216000],left,[0,216000,232000],right,[1,232000,248000]]);
  // Pending gap adjustments replace the old room tone in every context
  // audition. The two neighbouring takes still use their original trims.
  const pauses=[
    {n:1,k:0,next:2,nextK:0,changed:true,frames:1,samples:3604,pad:0},
    {n:2,k:0,next:3,nextK:0,changed:true,frames:-1,samples:4281,pad:0}
  ];
  const adjusted=voiceNeighbours(cues,{lines,pauses},2,0);
  const readGap=src=>src.pause?window.voicePauses.audio(context,src.pause,url=>{
    assert.equal(url,'/dubbing/pause/'+src.pause.n+'/'+src.pause.frames+'.wav');
    return samples(src.pause.n*50000,src.pause.samples);
  }):read(src);
  check(await voiceSequence(context,shots,adjusted,selection,'all',readGap),0,
    [[-1,300017,392401],[-.5,50000,53604],[0,203001,299097],[.5,100000,104281],[1,400000,486543]]);
  const padded=await window.voicePauses.audio(context,{...pauses[0],pad:9},()=>samples(44,3595));
  assert.equal(padded.length,3604);
  assert(padded.getChannelData(0).slice(0,9).every(x=>x===0));
  assert.equal(padded.getChannelData(0)[9],44/1048576);
  await assert.rejects(window.voicePauses.audio(context,pauses[0],()=>samples(0,10)),/停顿长度/);
  const noGap=voiceNeighbours(cues,{lines,pauses:[{...pauses[0],samples:0}]},2,0);
  check(await voiceSequence(context,shots,noGap,selection,'in',read),0,
    [[-1,320401,392401],[0,203001,275001]]);
  // Three edits in one shot must not overwrite one another or its outgoing
  // pause. The passage A/B keeps the same four lines and replacement take.
  const four=[cue(1,0,0,6000),cue(1,1,10800,16800),cue(1,2,21600,27600),cue(1,3,32400,38400)];
  const inner=[0,1,2].map(k=>({n:1,k,next:1,nextK:k+1,changed:k===0,frames:k===0?-1:0,
    savedFrames:0,pad:0,samples:k===0?3200:4800,oldStart:four[k].b,oldEnd:four[k+1].a}));
  const speech={pauses:[{n:1,k:3,next:2,nextK:0,changed:true,frames:3}],
    sentencePauses:inner,lines:[{n:1,k:2,changed:true,take:{audio:'draft',start:19,end:6019}}]};
  const {passage,audio}=window.voicePauses;
  const readLine=part=>part.pause?audio(context,part.pause,url=>{
    const p=part.pause;
    assert.equal(url,'/dubbing/pause/1/'+p.k+'/'+p.frames+'.wav');
    return samples(70000+10000*p.k,p.samples);
  }):read(part);
  for(const compare of [false,true]){
    const {from,to,group,focus}=passage(four,speech,inner[1],inner,g=>[g.frames,1,-1][g.k],compare,true);
    assert.deepEqual([from,to,group.length,focus],[0,3,5,1.5]);
    const mix=await voiceSequence(context,shots,group,null,'all',readLine);
    check(mix,0,[[0,0,6000],[.5,70000,compare?74800:73200],[1,10800,16800],
      [1.5,80000,compare?84800:86400],[2,300019,306019],[2.5,90000,compare?94800:93200],[3,32400,38400]]);
  }
  const inside=voiceNeighbours(four,speech,1,1);
  check(await voiceSequence(context,shots,inside,null,'in',readLine),0,
    [[-1,0,6000],[-.5,70000,73200],[0,10800,16800]]);
  // First and last lines. A cue can cross a cut. An applied, unchanged
  // take is already in the voice stem. Abutting cues have no empty segment.
  const crossing=[cue(1,0,5,51000),cue(2,0,51000,90119),cues[2]];
  const saved={lines:[{n:2,k:0,applied:true,changed:false,take:{audio:'published'}}]};
  const start=voiceNeighbours(crossing,saved,1,0),end=voiceNeighbours(crossing,saved,3,0);
  assert.equal(start[0],null);assert.equal(end[2],null);
  check(await voiceSequence(context,shots,start,null,'all',read),0,[[0,5,51000],[1,51000,90119]]);
  check(await voiceSequence(context,shots,end,null,'in',read),0,[[-1,51000,90119],[-.5,90119,96000],[0,96000,143998]]);
  // Stop on unreadable content rather than auditioning the wrong material.
  await assert.rejects(voiceSequence(context,shots.slice(1),around,selection,'all',read),/音轨不连续/);
  await assert.rejects(voiceSequence(context,shots,start,null,'all',()=>samples(0,100)),/旁白长度/);
  console.log('Narration context, shot and sentence gaps, multi-line A/B, trims and restores passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
