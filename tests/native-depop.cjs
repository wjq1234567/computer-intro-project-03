// Run with node tests/native-depop.cjs. All input is synthesized locally.
'use strict';
const assert=require('node:assert/strict');
const {processTake}=require('../plugins/filmset/web/native-depop.js');
const hz=48000;
const tone=(f,t)=>Math.sin(2*Math.PI*f*t);
const source=fn=>Float32Array.from({length:hz},(_,i)=>fn(i/hz));
const envelope=(t,centre=.5,duration=.14)=>Math.abs(t-centre)<duration/2?
  .5+.5*Math.cos(2*Math.PI*(t-centre)/duration):0;
let seed=37;
const random=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/2**31-1);
const noise=Array.from({length:18},(_,i)=>[91+random()*11+i*9,random()]);
const burst=(t,c=.5)=>envelope(t,c)*noise.reduce((sum,[f,p])=>sum+tone(f,t+p),0)*.04;
const power=x=>x.reduce((s,v)=>s+v*v,0);
const processClip=(samples,options={})=>processTake({samples,bounds:[0,samples.length],
  scan:true,regions:[],level:2,dbGain:null,...options});
const normal=[source(()=>0),source(t=>tone(50,t)*.1),source(t=>.22*envelope(t,.5,.4)*tone(150+t*30,t))];
for(const f of [65,80,95,112,135,175,214])normal.push(source(t=>
  .25*envelope(t,.5,.41)*(tone(f,t)+.55*tone(f*2,t)+.1*tone(f*3,t))));
for(const clip of normal){
  const result=processClip(clip);
  assert.deepEqual(result.regions,[]);
  assert.deepEqual(result.samples,clip);
}
// Preserve normal speech over a short blast, both in pitch and in time.
const clean=source(t=>.12*tone(160,t)+.05*tone(320,t));
const puff=source(t=>envelope(t,.5,.12)*.35*tone(54,t));
const mix=clean.map((v,i)=>v+puff[i]),reference=mix.slice();
const repaired=processClip(mix);
assert.equal(repaired.regions.length,1);
assert.equal(repaired.samples.length,mix.length);
assert.deepEqual(mix,reference);
assert(power(repaired.samples.map((v,i)=>v-clean[i]))<.06*power(puff));
// A high-passed wind blast overlaps the fundamental of a held syllable.
// Keep the same steady peaks present to either side of the damaged region.
const held=source(t=>.12*tone(202,t)+.06*tone(404,t));
const air=source(t=>.069*envelope(t)*[94,111,129,143,159,176,234,273,295]
  .reduce((s,f)=>s+tone(f,t-.5+f*.01),0));
const clear=processClip(held.map((v,i)=>v+air[i]));
assert(power(clear.samples.map((v,i)=>v-held[i]))<.12*power(air));
const clicks=source(t=>burst(t,.25)+burst(t,.76)+.025*tone(3800,t));
const mild=processClip(clicks,{level:1}),medium=processClip(clicks),strong=processClip(clicks,{level:3});
assert.equal(medium.regions.length,2);
const residual=clip=>power(clip.samples.map((v,i)=>v-.025*tone(3800,i/hz)));
assert(residual(strong)<residual(medium)&&residual(medium)<residual(mild));
assert(residual(medium)<.05*power(clicks));
assert(medium.samples.every(v=>Number.isFinite(v)&&Math.abs(v)<=1));
for(let i=0;i<clicks.length;i++){
  if(!medium.regions.some(([a,b])=>i>=a&&i<b))assert.equal(medium.samples[i],clicks[i]);
}
for(const [a,b] of medium.regions){
  assert.equal(medium.samples[a],clicks[a]);
  assert.equal(medium.samples[b-1],clicks[b-1]);
}
const half=processClip(clicks,{bounds:[hz/2,hz]});
assert.equal(half.regions.length,1);
assert.deepEqual(half.samples.subarray(0,hz/2),clicks.subarray(0,hz/2));
const manual=[8400,15600,1];
const hand=processClip(clicks,{scan:false,regions:[manual]});
assert.deepEqual(hand.samples.subarray(manual[1]),clicks.subarray(manual[1]));
const rescan=processClip(clicks,{regions:[manual]});
assert.equal(rescan.regions.length,2);assert.deepEqual(rescan.regions[0],manual);
assert.deepEqual(processClip(mix,{scan:false,regions:repaired.regions}).samples,repaired.samples);
const quieter=clean.map(x=>x*.5);
const matched=processClip(quieter,{reference:clean});
assert(Math.abs(matched.dbGain-6)<.11);
assert(Math.abs(power(matched.samples)/power(clean)-1)<.01);
const loud=quieter.slice();loud[0]=.84;
const limited=processClip(loud,{reference:clean});
assert(limited.dbGain<1&&limited.samples.every(v=>Math.abs(v)<.892));
assert.throws(()=>processClip(clean,{reference:normal[0]}),/人声/);
assert.throws(()=>processClip(clean,{bounds:[0,0]}),/保留范围/);
for(const centre of [.01,.98]){
  const atEdge=processClip(source(t=>burst(t,centre)));
  assert(atEdge.regions.length&&atEdge.samples.every(Number.isFinite));
}
console.log('Plosive detection, harmonic preservation, crop, hand marks, A/B and gain passed.');
