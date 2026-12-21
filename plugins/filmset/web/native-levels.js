'use strict';
// All positions are mono 48 kHz samples. Shared by the audio worker and the
// editor so the suggested adjustment and the staged WAV use the same rules.
(function(scope){
  const clamp=(v,a,b)=>Math.max(a,Math.min(v,b));
  const db=p=>10*Math.log10(Math.max(1e-15,p));
  const round=v=>Math.round(v*10)/10;
  const rate=48000,block=rate*.05;
  // Speech estimate in relative dB. De-emphasize wind and gently weight
  // intelligibility. Gate pauses, then cap the weight of isolated bursts.
  function measure(x,lo=0,hi=x.length){
    const bass=1-Math.exp(-2*Math.PI*100/rate),mid=1-Math.exp(-2*Math.PI*1650/rate);
    const frames=[];
    let low=0,rumble=0,body=0,energy=0,n=0;
    for(let i=lo;i<hi;i++){
      low+=bass*(x[i]-low);
      const h=x[i]-low;
      rumble+=bass*(h-rumble);
      const v=h-rumble;
      body+=mid*(v-body);
      energy+=(v+.42*(v-body))**2;
      if(++n===block||i===hi-1){
        if(n>=block/2)frames.push(db(energy/n));
        energy=0;n=0;
      }
    }
    const live=frames.filter(f=>f>-58).sort((a,b)=>a-b);
    if(live.length<2)return null;
    const top=live[Math.floor(.9*(live.length-1))];
    if(top< -48)return null;
    const speech=live.filter(f=>f>top-17);
    if(speech.length<2)return null;
    return db(speech.reduce((p,f)=>p+10**(Math.min(top+1.5,f)/10),0)/speech.length);
  }
  // Use the nearest two usable cues on either side. Treat a consecutive run
  // being balanced together as one gap so it cannot set its own reference.
  function anchors(cues,i,skip){
    return [-1,1].map(step=>{
      const result=[];
      for(let j=i+step;cues[j]&&result.length<2;j+=step){
        const a=cues[Math.min(j,j-step)],b=cues[Math.max(j,j-step)];
        if(b.a-a.b>3)break;
        if(!skip.has(j))result.push(j);
      }
      return result;
    });
  }
  function target(sides){
    const groups=sides.map(side=>side.filter(Number.isFinite)).filter(side=>side.length);
    const values=groups.flat().sort((a,b)=>a-b);
    if(!values.length)return null;
    const mid=Math.floor(values.length/2);
    const centre=(values[mid]+values[values.length-1-mid])/2;
    // Isolated whispers or emphatic endings should not set the next line.
    const bound=x=>clamp(x,centre-2.5,centre+2.5);
    const refs=groups.map(([near,far])=>far===undefined?bound(near):.7*bound(near)+.3*bound(far));
    return refs.reduce((s,v)=>s+v,0)/refs.length;
  }
  // Constant sentence gain, with short lookahead only for would-be overloads.
  // Each 2.5 ms block is covered on *both* edges by its own safe multiplier.
  // Smooth the approach and release without shifting the audio clock.
  function render(x,gain,lo=0,hi=x.length){
    if(!gain)return false;
    const scale=10**(gain/20),ceiling=10**(-1.5/20),size=120;
    let limited=false;
    function section(start,end){
      if(start>=end)return;
      const count=Math.ceil((end-start)/size);
      const envelope=new Float64Array(count+1).fill(scale);
      if(gain>0){
        for(let b=0;b<count;b++){
          let peak=0;
          const first=start+b*size,last=Math.min(first+size,end);
          for(let j=first;j<last;j++)peak=Math.max(peak,Math.abs(x[j]));
          if(peak*scale<=ceiling)continue;
          if(start===lo)limited=true;
          const safe=ceiling/peak;
          envelope[b]=Math.min(envelope[b],safe);
          envelope[b+1]=safe;
        }
        for(let b=count-1;b>=0;b--)envelope[b]=Math.min(envelope[b],.62*envelope[b+1]+.38*scale);
        for(let b=1;b<=count;b++)envelope[b]=Math.min(envelope[b],.94*envelope[b-1]+.06*scale);
      }
      for(let i=start;i<end;i++){
        const b=Math.floor((i-start)/size),t=(i-start)%size/size;
        x[i]*=envelope[b]+(envelope[b+1]-envelope[b])*t;
      }
    }
    // A discarded handling noise should not duck the start of the sentence.
    section(0,lo);section(lo,hi);section(hi,x.length);
    return limited;
  }
  function propose(x,lo,hi,reference){
    const current=measure(x,lo,hi);
    if(current===null||!Number.isFinite(reference))return null;
    const difference=reference-current;
    const gain=round(clamp(difference,-9,9));
    return {current,reference,gain,difference};
  }
  const api={measure,anchors,target,render,propose};
  if(typeof module==='object')module.exports=api;
  else scope.voiceLevels=api;
})(globalThis);
