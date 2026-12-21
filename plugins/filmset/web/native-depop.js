'use strict';
// Narration repair runs in a dedicated worker. Only a time-local, low-band
// correction is synthesized. The full-rate input never passes through an FFT,
// a resampler or an encoder. All API positions are absolute 48 kHz samples.
const HZ=48000,DEC=12,FS=HZ/DEC,N=256,HOP=24,HALF=N/2,EDGE=72;
const maxRegions=256;
const unit=x=>Math.min(1,Math.max(0,x));
const smooth=x=>{x=unit(x);return x*x*(3-2*x);};
const db=p=>10*Math.log10(Math.max(1e-15,p));
const hann=Float64Array.from({length:N},(_,i)=>.5-.5*Math.cos(2*Math.PI*i/N));

// Symmetric Blackman-windowed lowpass. Centre every analysis/synthesis
// tap at the original sample time, including for a partially filled last hop.
const fir=Float64Array.from({length:EDGE*2+1},(_,i)=>{
  const t=i-EDGE,a=Math.PI*t/EDGE;
  const sinc=t?Math.sin(2*Math.PI*1120*t/HZ)/(Math.PI*t):2240/HZ;
  return sinc*(.42+.5*Math.cos(a)+.08*Math.cos(2*a));
});
const dc=fir.reduce((sum,x)=>sum+x,0);
for(let i=0;i<fir.length;i++)fir[i]/=dc;
function downsample(x){
  const y=new Float64Array(Math.ceil(x.length/DEC));
  for(let i=0;i<y.length;i++){
    const centre=i*DEC,first=Math.max(-EDGE,-centre),last=Math.min(EDGE,x.length-centre-1);
    let v=0;
    for(let j=first;j<=last;j++)v+=x[centre+j]*fir[EDGE+j];
    y[i]=v;
  }
  return y;
}

// Fixed-size radix-2 transform. Precompute the unit-circle factors once.
const cos=Float64Array.from(hann,(_,i)=>Math.cos(2*Math.PI*i/N));
const sin=Float64Array.from(hann,(_,i)=>Math.sin(2*Math.PI*i/N));
function transform(re,im,inverse=false){
  for(let i=1,j=0;i<N;i++){
    let bit=N>>1;
    while(j&bit){j^=bit;bit>>=1;}
    j^=bit;
    if(i<j){
      const a=re[i],b=im[i];re[i]=re[j];im[i]=im[j];re[j]=a;im[j]=b;
    }
  }
  for(let h=1;h<N;h*=2){
    const step=HALF/h;
    for(let j=0;j<h;j++){
      const c=cos[j*step],s=(inverse?1:-1)*sin[j*step];
      for(let i=j;i<N;i+=2*h){
        const m=i+h,a=c*re[m]-s*im[m],b=s*re[m]+c*im[m];
        re[m]=re[i]-a;im[m]=im[i]-b;re[i]+=a;im[i]+=b;
      }
    }
  }
  if(inverse)for(let i=0;i<N;i++)re[i]/=N;
}
function frame(y,centre,re,im){
  im.fill(0);
  for(let j=0;j<N;j++)re[j]=(y[centre+j-HALF]||0)*hann[j];
  transform(re,im);
  let sub=0,edge=0,bass=0,mid=0,peak=-1,bin=0;
  for(let i=0;i<=80;i++){
    const p=(re[i]*re[i]+im[i]*im[i])*(i?2:1)/(.375*N*N);
    const f=i*FS/N;
    if(f<72)sub+=p;
    if(f>=72&&f<115)edge+=p;
    if(f<200){bass+=p;if(p>peak){peak=p;bin=i;}}
    else mid+=p;
  }
  let ridge=0;
  for(let j=Math.max(0,bin-1);j<=Math.min(12,bin+1);j++)
    ridge+=(re[j]*re[j]+im[j]*im[j])*(j?2:1)/(.375*N*N);
  return {sub:db(sub),edge:db(edge),bass:db(bass),mid:db(mid),level:db(bass+mid),
    purity:ridge/(bass+1e-15)};
}

// A low vowel normally repeats at a pitch period. Turbulent air can have
// similar power at 100–200 Hz but much less periodicity.
function periodicity(y,pos,maxLag=45){
  let best=0;
  const a=Math.max(maxLag,pos-83),b=Math.min(y.length,pos+82);
  for(let lag=15;lag<=maxLag;lag++){
    let xy=0,xx=0;
    for(let i=a;i<b;i++){
      const l=y[i],r=y[i-lag];xy+=l*r;xx+=l*l+r*r;
    }
    best=Math.max(best,2*xy/(xx+1e-14));
  }
  return best;
}
function percentile(values,p){
  values.sort((a,b)=>a-b);
  return values[Math.floor((values.length-1)*p)];
}

// A region is [inclusive start, exclusive end, kind]. Kind 0 is a broad
// pop, 1 a hand-marked spot, 2 a sub-bass-only puff. Never change room
// tone, sustained hum or a whole line just because there is a low note.
function detect(y,lo,hi){
  const re=new Float64Array(N),im=new Float64Array(N),frames=[];
  for(let t=Math.ceil(lo/DEC);t*DEC<hi;t+=HOP){
    const f=frame(y,t,re,im);
    frames.push({...f,t});
  }
  if(!frames.length)return [];
  const reference=Math.max(-31,percentile(frames.map(f=>f.level),.9));
  const hits=[];
  for(const f of frames){
    const {sub,edge,bass,mid,purity,t}=f;
    const rumble=sub>Math.max(-55,reference-23,mid-7,bass-16);
    const burst=edge>Math.max(-47,reference-17,bass-13,mid-14)&&bass>mid-5&&purity<.92;
    if(!rumble&&!burst)continue;
    const tone=periodicity(y,t,64);
    if(!rumble&&(tone>.72||tone>.6&&purity>.81))continue;
    if(rumble&&tone>.83&&sub<bass-.5)continue;
    const last=hits.at(-1);
    if(!last||t-last.end>FS*.042)hits.push({start:t,end:t,count:1,edge,sub,tone});
    else{
      last.end=t;last.count++;last.edge=Math.max(last.edge,edge);
      last.sub=Math.max(last.sub,sub);last.tone+=tone;
    }
  }
  const ranges=[];
  for(const hit of hits){
    if(hit.count<3||hit.end-hit.start>FS*.40)continue;
    const kind=hit.sub>hit.edge-7?2:0;
    if(kind===2&&hit.tone/hit.count>.82&&hit.end-hit.start>FS*.16)continue;
    const band=kind===2?'sub':'edge';
    const start=Math.round((hit.start-frames[0].t)/HOP),end=Math.round((hit.end-frames[0].t)/HOP);
    const left=frames.slice(Math.max(0,start-29),Math.max(0,start-7)),right=frames.slice(end+8,end+30);
    const flat=side=>side.length>5&&hit[band]<percentile(side.map(f=>f[band]),.45)+8;
    if(kind===2?(flat(left)||flat(right)):flat(left.concat(right)))continue;
    // Include a resonant tail even when the very last cycles appear tonal.
    let tail=end;
    while(tail+1<frames.length&&tail-end<8&&frames[tail+1][band]>hit[band]-17
      &&frames[tail+1].bass>frames[tail+1].mid-4)tail++;
    const a=Math.max(lo,(hit.start-160)*DEC),b=Math.min(hi,(frames[tail].t+160)*DEC);
    const prev=ranges.at(-1);
    if(prev&&a<=prev[1]){
      prev[1]=b;
      prev[2]=Math.min(prev[2],kind);
    }else ranges.push([a,b,kind]);
  }
  return ranges;
}

// A puff can obscure the pitch inside a sustained vowel. Spare spectral
// peaks that remain stable on both sides, even when the middle is noisy.
function sustainedPeaks(y,start,end,re,im){
  function peaks(t){
    if(periodicity(y,t)<.76)return [];
    const {level}=frame(y,t,re,im),result=[];
    if(level< -48)return result;
    const p=i=>re[i]**2+im[i]**2;
    for(let k=6;k<=40;k++){
      const a=p(k-1),b=p(k),c=p(k+1);
      if(b<=a||b<=c||db(b*2/(.375*N*N))<level-16)continue;
      result.push(k+(a-c)/2/(a-2*b+c));
    }
    return result;
  }
  const left=peaks(start),right=peaks(end),stable=[];
  for(const a of left){
    const b=right.find(k=>Math.abs(a-k)<.8);
    if(b!==undefined)stable.push((a+b)/2);
  }
  return stable;
}

// Estimate the removable part of each frequency bin. Apply a gentler
// mask to periodic frames; narrow sub-bass repairs stop below most speech.
function suppress(y,out,[a,b,kind],level){
  const re=new Float64Array(N),im=new Float64Array(N);
  const a0=Math.floor(a/DEC)-EDGE/DEC,b0=Math.ceil(b/DEC)+EDGE/DEC;
  const low=new Float64Array(b0-a0),weights=new Float64Array(b0-a0);
  const depth=[0,10,19,30][level],top=[0,325,460,640][level];
  const keep=new Float64Array(HALF+1).fill(1);
  for(const peak of sustainedPeaks(y,Math.round(a/DEC),Math.round(b/DEC),re,im)){
    for(let k=0;k<=HALF;k++)keep[k]=Math.min(keep[k],smooth((Math.abs(k-peak)-.7)/1.5));
  }
  for(let t=a0-HALF+HOP;t<b0+HALF;t+=HOP){
    const f=frame(y,t,re,im);
    const tone=periodicity(y,t);
    const pitched=Math.max(smooth((tone-.61)/.27),smooth((f.purity-.83)/.16)*smooth((tone-.46)/.36));
    const protect=pitched*(kind===1 ? .72 : .98);
    for(let k=0;k<N;k++){
      const hz=Math.min(k,N-k)*FS/N;
      const broad=1-smooth((hz-175)/(top-175));
      const narrow=1-smooth((hz-60)/70);
      const mask=kind===2?narrow:broad*(1-protect)+narrow*protect;
      const remove=(1-10**(-mask*depth/20))*keep[Math.min(k,N-k)];
      re[k]*=remove;im[k]*=remove;
    }
    transform(re,im,true);
    for(let i=0;i<N;i++){
      const j=t-HALF+i-a0;
      if(j<0||j>=low.length)continue;
      low[j]+=re[i]*hann[i];weights[j]+=hann[i]*hann[i];
    }
  }
  for(let i=0;i<low.length;i++)low[i]/=weights[i]||1;
  const ramp=Math.min(.016*HZ,(b-a)/3);
  for(let i=a;i<b;i++){
    const centre=Math.floor(i/DEC),phase=i-centre*DEC;
    let v=0;
    for(let j=-EDGE/DEC+1;j<=EDGE/DEC;j++)v+=low[centre+j-a0]*fir[EDGE+phase-j*DEC];
    const weight=smooth(Math.min((i-a)/(a===0?192:ramp),(b-1-i)/(b===out.length?192:ramp)));
    out[i]=Math.max(-1,Math.min(1,out[i]-v*DEC*weight));
  }
}

// Optional speech-level matching. Ignore silence and the lowest frequencies
// so a wind burst in the reference cannot dictate the level of the new line.
function speechLevel(x,lo,hi){
  const energy=[],alpha=Math.exp(-2*Math.PI*190/HZ);
  let lp=0,lp2=0,p=0,count=0;
  for(let i=lo;i<hi;i++){
    lp+=(1-alpha)*(x[i]-lp);
    const h=x[i]-lp;lp2+=(1-alpha)*(h-lp2);
    p+=(h-lp2)**2;
    if(++count===1920||i===hi-1){
      if(count>480)energy.push(db(p/count));
      p=0;count=0;
    }
  }
  const active=energy.filter(v=>v>-58);
  if(!active.length)return null;
  const high=percentile(active,.9);
  const voiced=active.filter(v=>v>high-18);
  return db(voiced.reduce((sum,v)=>sum+10**(Math.min(high+2,v)/10),0)/voiced.length);
}
function matchLevel(out,lo,hi,reference){
  const level=speechLevel(out,lo,hi);
  if(level===null||reference===null)return null;
  let peak=0;
  for(const x of out)peak=Math.max(peak,Math.abs(x));
  const limit=Math.max(0,-1-db(peak*peak));
  return Math.trunc(10*Math.max(-9,Math.min(9,limit,reference-level)))/10;
}
function repair(x,y,settings){
  const {regions,level,dbGain}=settings;
  const out=x.slice();
  for(const region of regions)suppress(y,out,region,level);
  return applyGain(out,dbGain);
}
function applyGain(out,dbGain){
  if(dbGain){
    const gain=10**(dbGain/20);
    for(let i=0;i<out.length;i++)out[i]=Math.max(-1,Math.min(1,out[i]*gain));
  }
  return out;
}

// The client transfers a copy of its dry buffer. Reprocessing is always
// relative to that recording, even when the user tweaks an existing repair.
function processTake({samples,bounds,scan,regions,level,reference,dbGain,balance,targetDb}){
  const [lo,hi]=bounds;
  if(!(samples instanceof Float32Array)||samples.length>300*HZ||lo<0||lo>=hi||hi>samples.length)
    throw Error('请检查录音长度和保留范围。');
  const y=scan||regions.length?downsample(samples):null;
  if(scan){
    const manual=regions.filter(r=>r[2]===1);
    const automatic=detect(y,lo,hi).filter(r=>!manual.some(m=>m[0]<r[1]&&m[1]>r[0]));
    regions=[...manual,...automatic].sort((a,b)=>a[0]-b[0]);
  }
  if(regions.length>maxRegions)throw Error('标记太多，请缩小保留范围后重新检测。');
  const result=repair(samples,y,{regions,level,dbGain:null});
  if(balance){
    if(typeof module==='undefined'&&!self.voiceLevels)importScripts('/native-levels.js');
    const meter=typeof module==='undefined'?self.voiceLevels:require('./native-levels.js');
    if(targetDb!==undefined){
      const plan=meter.propose(result,lo,hi,targetDb);
      if(!plan)throw Error('可用人声太短或太轻，请手动调整音量。');
      dbGain=plan.gain;
    }
    if(!Number.isFinite(dbGain)||Math.abs(dbGain)>9)throw Error('请在 ±9 分贝内调整。');
    const limited=meter.render(result,dbGain,lo,hi);
    return {samples:result,regions,level,dbGain:dbGain||null,balance:!!dbGain,limited};
  }
  if(reference){
    const target=speechLevel(reference,0,reference.length);
    dbGain=matchLevel(result,lo,hi,target);
    if(dbGain===null)throw Error('没有检测到足够的人声来匹配音量。');
  }
  applyGain(result,dbGain);
  return {samples:result,regions,level,dbGain};
}
if(typeof module!=='undefined')module.exports={downsample,detect,repair,speechLevel,matchLevel,processTake};
else self.onmessage=({data})=>{
  try{
    if(data.inspect){
      const regions=detect(downsample(data.samples),...data.bounds);
      return self.postMessage({count:regions.length});
    }
    const result=processTake(data);
    self.postMessage(result,[result.samples.buffer]);
  }catch(e){self.postMessage({error:e.message});}
};
