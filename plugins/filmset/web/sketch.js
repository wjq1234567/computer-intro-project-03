'use strict';
// Static, editable paper cutouts in an 800 × 530 design space. No frame interpolation.
const sketch=(()=>{
 let c;
 const path=(d,color,extra='')=>`<path d="${d}" fill="${color}" ${extra}/>`;
 const line=(d,color,w=3)=>path(d,'none',`stroke="${color}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"`);
 const dot=(x,y,r,f,ry=r)=>`<ellipse cx="${x}" cy="${y}" rx="${r}" ry="${ry}" fill="${f}"/>`;
 const box=(x,y,w,h,f,r=0)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${f}"/>`;
 const group=(html,x=0,y=0,s=1,r=0)=>`<g transform="translate(${x} ${y}) rotate(${r}) scale(${s})">${html}</g>`;
 const seq=(n,fn)=>Array.from({length:n},(_,i)=>fn(i)).join('');
 const faint=(html,a=.4)=>`<g opacity="${a}">${html}</g>`;
 const svg=(w,h,html)=>`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">${html}</svg>`;
 const spark=(x,y,s,color)=>group(path('M0 -14Q1 -1 12 0Q1 1 0 14Q-1 1 -12 0Q-1 -1 0 -14Z',color),x,y,s);
 const bow=(x,y,sz,f,g)=>group(path('M0 0L-16 -9Q-23 0 -16 9L0 2L16 9Q23 0 16 -9Z',f)+dot(0,0,5,g),x,y,sz);
 const flower=(x,y,s,f,g)=>group(seq(12,i=>group(box(-1.75,-15,3.5,14,f,1.7),0,0,1,30*i))+dot(0,0,4,f)+dot(0,0,2,g),x,y,s,9);
 function whale(role,pose){
   const b=c.fish,d=c.deep,w=c.belly,k=c.dark;
   const tail=role.detail==='fan'?'M64 3Q76 -48 123 -39Q116 -8 96 4Q119 13 122 41Q73 41 64 3Z':
     'M60 3Q77 -45 119 -51Q128 -24 96 -2Q121 2 128 27Q96 41 63 11Z';
   let art=path(tail,b)+path('M51 0Q80 18 110 16Q94 23 73 18L44 8',d);
   art+=path('M-119 -5C-119 -53 -75 -82 -23 -72C18 -66 30 -14 78 -15Q80 51 -16 67C-85 79 -125 45 -119 -5Z',b);
   art+=path('M-119 9C-96 -2 -75 18 -50 23C-11 34 42 22 72 2C58 35 23 62 -22 68C-80 77 -114 47 -119 9Z',w);
   art+=path('M-19 6Q-5 26 34 32Q18 56 -12 40Q-30 30 -19 6',d)+
     path('M-22 3Q-2 24 35 28Q14 48 -11 35Q-30 24 -22 3',b);
   art+=faint(line('M-91 -47Q-76 -59 -55 -60',w,5)+dot(-44,-59,3,w),.72);
   art+=dot(-68,4,10,c.hair,4);
   art+=['rest','flip'].includes(pose)?line('M-71 -10Q-62 -2 -53 -11',k,5):dot(-61,-11,8,k,9)+dot(-58,-14,2.8,w);
   art+=line('M-108 17Q-97 28 -87 18',k,3.8);
   if(role.detail==='spray')art+=line('M-37 -83Q-47 -108 -64 -97M-31 -85Q-23 -115 -4 -104',b,6)+dot(-36,-116,5,w);
   if(pose==='flip')return group(art,0,0,1,39);
   return pose==='right'?`<g transform="scale(-1 1)">${art}</g>`:art;
 }
 function lady(role,pose){
   if(pose==='bendRight')return '<g transform="scale(-1 1)">'+lady(role,'bend')+'</g>';
   const blue=role.model==='whaleGirl',h=blue?c.fish:c.hair,t=blue?c.deep:c.shade;
   const k=c.dark,w=c.dress,skin=c.skin,hem=blue?c.fish:c.hair;
   const seated=['seat','hold','kneel','tuck','tube','bend'].includes(pose);
   const lean=pose==='bend'||pose==='reach'||pose==='kneel';
   const turn=pose==='run'||pose==='climb'||pose==='kneel'||pose==='reach'||pose==='point';
   const shift=lean?-23:0;
   let back=path('M-52 -100C-83 -61 -47 -7 -88 18Q-66 23 -52 6Q-62 36 -81 45C-37 60 -13 26 7 22C35 62 91 45 99 21Q68 28 62 -8C79 5 87 -3 96 -15C59 -9 83 -112 37 -121Z',t);
   back+=path('M-55 -92Q-77 -23 -42 -8Q-44 20 -66 32Q-23 30 -15 -15L23 -15Q40 32 81 30C51 10 69 -56 45 -91Z',h);
   if(blue)back+=path('M32 44Q106 94 106 21Q77 10 85 -15L107 -1L130 -20Q146 11 116 26Q121 116 26 72Z',c.fish);
   let face=dot(0,-83,61,h,63)+dot(0,-76,53,skin,46)+dot(-50,-70,9,skin)+dot(50,-70,9,skin);
   const off=turn?-11:0;
   for(const j of [-1,1]){
     const x=j*22+off;
     face+=dot(x+j*6,-57,7,c.hair,3.1);
     if(pose==='rest'||pose==='hold')face+=line(`M${x-7} -69q7 6 14 -1`,k,3);
     else face+=dot(x,-70,5.3,k,8.5)+dot(x+1,-73,1.8,w)+line(`M${x} -77l${j*7} -2`,k,2.3);
   }
   face+=line(`M${off-5} -56q5 5 10 0`,k,2.3);
   face+=path('M-58 -65Q-51 -67 -41 -88Q-19 -87 4 -112Q11 -95 27 -89L22 -101Q33 -82 47 -81Q42 -44 56 -35C78 -81 67 -139 12 -145C12 -149 20 -155 30 -154Q10 -164 2 -146Q-70 -145 -58 -65Z',h);
   face+=path('M-45 -114Q-17 -140 16 -133Q-20 -132 -45 -114',blue?c.belly:c.light);
   face+=path('M-45 -88Q-59 -53 -36 -25Q-49 -29 -57 -49L-57 -82M49 -84Q58 -57 39 -24Q64 -38 59 -81',h);
   if(blue)face+=path('M-53 -85Q-85 -94 -81 -111Q-57 -112 -50 -102M53 -85Q85 -94 81 -111Q57 -112 50 -102',t);
   if(role.detail==='flower')face+=flower(46,-112,1.28,w,t);
   if(role.detail==='pin')face+=spark(49,-111,1.4,w)+spark(28,-120,.65,w);
   if(role.detail==='ribbon'||role.detail==='bow')face+=bow(40,-119,1.2,w,k);
   if(blue&&role.detail==='fin')face+=flower(43,-114,.89,w,h);
   const legs=pose==='run'?['M-11 42L-53 79L-29 127','M11 41L38 92L79 60']:
     pose==='climb'?['M-9 40L-48 56L-36 102','M14 47L25 91L48 131']:
     pose==='kneel'?['M-12 39L-55 65L-5 114','M13 38L-7 83L36 111']:
     seated?['M-16 39L-26 76L-18 129','M20 39L22 77L39 118']:
     ['M-16 43L-18 90L-24 134','M16 43L19 94L26 134'];
   let body=legs.map(d=>line(d,k,15)).join('');
   for(const d of legs){const [x,y]=d.split('L').at(-1).split(' ').map(Number);body+=box(x-14,y-5,22,12,k,6)+box(x-8,y-21,16,4,hem)}
   body+=path('M-27 -30L26 -30L25 8Q39 51 66 73Q15 100 -67 73Q-39 43 -25 8Z',k);
   body+=path('M-25 -28L25 -28L20 9Q31 44 60 65Q13 88 -61 65Q-29 37 -20 9Z',hem);
   body+=path('M-26 -30Q0 -42 26 -30L19 10Q33 45 49 60Q2 74 -49 60Q-31 41 -19 10Z',w);
   body+=path('M-21 5H21L24 13L-24 13Z',k)+bow(0,-20,.72,k,hem);
   body+=line('M-37 55Q0 66 37 55',hem,2.3);
   const arms=({
     point:[[-105,-25],[37,37]],arms:[[-95,-49],[95,-49]],rest:[[-38,38],[38,38]],salute:[[-43,-98],[44,24]],
     seat:[[-19,38],[24,40]],hold:[[-46,34],[23,23]],umbrella:[[-29,-145],[89,-21]],
     run:[[-78,6],[64,13]],climb:[[-41,15],[30,12]],tuck:[[-9,47],[9,47]],kneel:[[-69,7],[-23,25]],
     reach:[[-89,-26],[-60,6]],bend:[[-65,34],[-37,49]],tube:[[-41,3],[42,3]],float:[[-60,30],[60,30]]
   })[pose]||[[-42,39],[42,39]];
   const sleeves=arms.map(([x,y],i)=>{
     const side=i?1:-1;
     return line(`M${side*24} -22L${x} ${y}`,k,18)+line(`M${side*24} -22L${x} ${y}`,w,14)+
       dot(x,y,9,skin)+dot(side*26,-19,12,w);
   }).join('');
   const shape=group(back,shift,0)+body+sleeves+group(face,shift,lean?14:0,1,lean?-15:pose==='rest'?-8:0);
   return pose==='kneel'?group(shape,0,37):shape;
 }
 // Share one local blob between the shot grid and portraits. Downloads embed the PNG.
 const bitmaps=new Map();
 let serial=0;
 function urlFor(art){
   if(!bitmaps.has(art.id)){
     const bytes=Uint8Array.from(atob(art.png),c=>c.charCodeAt(0));
     bitmaps.set(art.id,{src:URL.createObjectURL(new Blob([bytes],{type:'image/png'})),png:art.png});
   }
   return bitmaps.get(art.id).src;
 }
 function release(doc){
   const keep=new Set(Object.values(doc.cast).map(role=>role.art?.id));
   for(const [id,item] of bitmaps)if(!keep.has(id)){
     URL.revokeObjectURL(item.src);bitmaps.delete(id);
   }
 }
 function portable(svg){
   for(const {src,png} of bitmaps.values())svg=svg.replaceAll(src,'data:image/png;base64,'+png);
   return svg;
 }
 function custom(role,p,shadow){
   const art=role.art,{width:w,height:h}=art;
   let shape;
   if(art.kind==='picture'){
     shape=`<image width="${w}" height="${h}" href="${urlFor(art)}"/>`;
     if(shadow){
       const mask='silhouette'+(++serial);
       shape=`<mask id="${mask}" mask-type="alpha">${shape}</mask><g mask="url(#${mask})">${box(0,0,w,h,shadow)}</g>`;
     }
   }else shape=art.parts.map(part=>path(part.path,shadow||part.color)).join('');
   shape=group(shape,-w/2,-h/2);
   if((role.detail==='mirror')!==(p.pose==='right'))shape=`<g transform="scale(-1 1)">${shape}</g>`;
   return group(shape,p.x,p.y,p.size/Math.max(w,h)*role.scale/100,p.turn+(p.pose==='flip'?39:0));
 }
 function actor(role,p,shadow=false){
   if(role.model==='custom')return custom(role,p,shadow);
   const saved=c;
   if(shadow)c=Object.fromEntries(Object.keys(c).map(k=>[k,shadow]));
   const fish=role.model==='whale',figure=fish?whale(role,p.pose):lady(role,p.pose);
   c=saved;
   return group(figure,p.x,p.y,p.size/(fish?246:300)*role.scale/100,p.turn);
 }

 function prop([name,x,y,size,angle=0]){
   const {light:l,deep:d,mid:m,water:w,pool:a,dark:k}=c;
   const prefix=name.match(/^(mint|deep|light|mid|water)([A-Z])/);
   const ink=prefix?(prefix[1]==='mint'?a:c[prefix[1]]):l;
   const t=prefix?name[prefix[0].length-1].toLowerCase()+name.slice(prefix[0].length):name;
   const crown='M-50 -26L-27 -5L0 -26L27 -5L50 -26V26H-50Z';
   const heart='M-50 -4L-28 -26L0 0L28 -26L50 -4L0 42Z';
   const pie=(n,r,f,g)=>seq(n,i=>group(path(`M0 0V-${r}A${r} ${r} 0 0 1 ${r*Math.sin(2*Math.PI/n+.006)} ${-r*Math.cos(2*Math.PI/n+.006)}Z`,i%2?f:g),0,0,1,360*i/n));
   let v;
   switch(t){
     case 'pulse':v=box(-50,-2,100,4,a);break;
     case 'wave':v=line('M-50 0H-15L0 29L15 -34L27 0H50',a,4);break;
     case 'outline':v=line(crown,a,5);break;
     case 'crown':v=path(crown,ink);break;
     case 'heart':v=path(heart,ink);break;
     case 'trail':v=seq(7,i=>group(line(crown,m,1.3),0,i*14,1,i*5))+path(crown,m);break;
     case 'bubbles':case 'sparks':v=seq(27,i=>dot(i*33.72%94-47,i*i*52.38%174-87,1.6+(i%4)*.65,t==='bubbles'?l:[w,a,d,m][i%4]));break;
     case 'ribbon':v=path('M-51 0Q-36 7 -10 0T32 -1L51 0Q37 5 16 0T-24 0T-51 0',l);break;
     case 'dot':v=dot(0,0,50,prefix?ink:m);break;
     case 'arcs':v=line('M-42 -24Q-56 0 -42 24M42 -24Q56 0 42 24',m,12)+line('M-42 -24Q-56 0 -42 24M42 -24Q56 0 42 24',d,5);break;
     case 'ripple':v=dot(0,0,50,w)+line('M-3 29Q-34 10 -13 -9Q-5 -19 7 -20',a,6);break;
     case 'ring':v=faint(dot(5,7,50,d),.32)+pie(12,50,d,l)+dot(0,0,24,w)+path('M-24 1A24 24 0 0 1 24 0Q-6 -17 -22 10Z',m);break;
     case 'ball':v=faint(dot(6,10,50,d),.32)+dot(0,0,50,l)+seq(4,i=>group(path('M0 0Q-9 -36 0 -50A50 50 0 0 1 35 -36Q4 -22 0 0',d),0,0,1,90*i));break;
     case 'bar':v=box(-50,-11,100,22,ink);break;
     case 'square':case 'seat':v=box(-50,-50,100,100,t==='seat'?m:ink);break;
     case 'vertical':v=box(-50,-400,100,800,m);break;
     case 'sector':v=path('M-50 -50A100 100 0 0 1 50 50H-50Z',ink);break;
     case 'note':v=dot(-12,18,23,d,16)+box(5,-49,6,66,d);break;
     case 'snail':v=line('M-44 13H24Q35 13 35 -16',l,12)+dot(-9,-5,22,d)+line('M-9 -4Q-17 -7 -10 -11Q-4 -15 1 -8Q4 2 -8 7Q-23 9 -27 -5',w,4)+dot(35,-16,11,l)+dot(39,-18,3,d)+line('M-46 28H33',d,2);break;
     case 'crab':v=dot(0,7,27,d,13)+seq(2,i=>{let j=i?1:-1;return line(`M${16*j} 5l${16*j} -17M${10*j} 2v-23M${12*j} 12l${14*j} 13`,d,5)+dot(35*j,-12,12,d)+dot(11*j,-19,7,l)+dot(12*j,-18,3,d) });break;
     case 'tadpole':v=dot(-19,0,31,l,6)+dot(24,0,24,d,13)+dot(35,-1,4,l)+dot(36,0,2,k);break;
     case 'umbrella':v=path('M-50 4A50 43 0 0 1 50 4Z',d)+line('M0 -42V60q0 9 -7 8q-5 0 -5 -5',d,2.2);break;
     case 'speed':v=line('M-47 0H42M-29 5H49',l,1.4);break;
     case 'hex':v=path('M-50 0L-24 -35H24L50 0L24 35H-24Z',d);break;
     case 'duck':v=path('M-33 -15Q-26 -41 -12 -12L-10 2L47 -6Q42 33 -20 16Z',d)+dot(-27,-19,12,d)+dot(-28,-19,5,l)+dot(-27,-20,2,k)+path('M-28 -13L-50 -19Q-46 -9 -28 -13',l);break;
     case 'fish':case 'striped':v=dot(0,0,35,t==='fish'?d:a,21)+path('M25 0L50 -16V16Z',t==='fish'?d:l)+dot(-17,-3,6,l)+dot(-18,-4,3,d)+(t==='striped'?line('M-3 -20V20M7 -19V19M17 -15V15',l,4):'');break;
     default:v='';
   }
   return group(v,x,y,size/100,angle);
 }
 function scene(s,animal,replaced,doc){
   const {light:l,deep:d,mid:m,water:w,pool:a,dark:k}=c;
   const bg=f=>box(0,0,800,530,f);
   const bars=(f,x=34)=>seq(Math.ceil(1550/x),i=>box(i*x-380,-500,x*.44,1600,f));
   const st=s.stage;
   const stairs=(x,y,n=6,f=l)=>line(`M${x} ${y}`+'h58v32'.repeat(n),f,3.5);
   const window=(x,y)=>box(x,y,89,131,l)+box(x+97,y,88,131,l);
   const beam=(x,width,y)=>box(x-width/2-21,-3,width+42,y,d)+box(x-width/2,0,width,y,w)+
     spark(x-20,104,1.4,l)+spark(x+51,52,.83,l)+spark(x+35,190,.53,l)+line(`M${x-width/2-42} ${y}h${width+84}`,l,3);
   const plank=(angle,y)=>group(box(-350,-23,700,43,d)+animal(['snail',-136,-62,111])+animal(['crab',-14,-60,113]),400,y,1,angle);
   const waterline=path('M0 194Q173 221 351 278T800 194V550H0Z',w);
   const rings=seq(14,i=>dot(400,265,514-36*i,[m,d,a,w][i%4]));
   const words=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
   const text=(v,y,f,size)=>`<text x="400" y="${y}" text-anchor="middle" font-family="Georgia,serif" font-size="${size}" font-style="italic" letter-spacing="6" fill="${f}">${words(v)}</text>`;
   const pedestal=box(313,405,103,85,a)+box(316,408,97,80,w);
   const trapezoid='M310 0H490L596 530H204Z';
   switch(st){
     case 'dark':case 'deep':case 'water':case 'mid':case 'pool':return bg(c[st]);
     case 'throne':return bg(k)+beam(389,188,479);
     case 'fall':return bg(k)+beam(340,211,475);
     case 'steps':return bg(k)+beam(221,169,370)+stairs(541,394,5);
     case 'windows':return bg(k)+window(174,-33)+window(778,44)+stairs(352,354);
     case 'surface':return bg(m)+waterline;
     case 'chain':return bg(w)+box(186,0,353,530,a)+seq(11,i=>dot(i*92-44,265,[55,18,121,33][i%4],i%3?d:m));
     case 'symbols':return bg(a)+bars(w,26)+dot(400,265,51,m)+dot(329,265,23,d)+dot(478,265,23,d)+dot(146,265,153,m)+dot(656,265,153,m)+prop(['heart',146,256,214])+prop(['mintCrown',656,265,210]);
     case 'porthole':return bg(m)+dot(400,265,210,a)+seq(36,i=>{const x=i%6*69-174,y=Math.floor(i/6)*69-174;return Math.hypot(x,y)<207?dot(400+x,265+y,16,w):''});
     case 'stripe':return bg(a)+group(bars(w,27),240,-65,1,14);
     case 'diagonal':return bg(d)+group(bars(m,29),256,-73,1,48);
     case 'rings':return rings;
     case 'cover':return bg(l)+box(193,58,414,414,w)+box(210,75,380,380,a)+line('M212 339L244 352L292 195L421 217L448 80M500 80L574 161M332 431L588 250',w,5)+prop(['deepHeart',401,248,130])+text(String(doc.title).slice(0,14),284,l,22);
     case 'lily':case 'pond':return bg(st==='lily'?d:m)+seq(43,i=>line(`M${i*25-100} -5q-25 107 0 220t0 330`,w,1.5))+[[148,442,118],[338,81,63],[633,273,64],[807,12,71]].map(([x,y,r],i)=>group(path('M0 0L38 -92A100 100 0 1 1 -38 -92Z',a),x,y,r/100,i*64-21)).join('')+(st==='pond'?animal(['tadpole',223,212,156,-26]):'');
     case 'wipe':return bg(a)+path('M512 0H800V530H230Z',m)+seq(16,i=>line(`M${508+i*34} 0l-283 530`,d,14));
     case 'parasols':return bg(a)+group(bars(w,23),164,-5,1,20)+seq(5,i=>prop(['umbrella',i*203,203-i*9,198]));
     case 'split':return bg(d)+waterline;
     case 'tilt':return bg(m)+path('M0 0H800V58L0 486Z',w);
     case 'leverA':case 'leverB':return bg(a)+path('M0 134L800 319V530H0Z',w)+path('M293 530L400 392L507 530Z',m)+(st==='leverA'?plank(7,406):plank(-12,377));
     case 'slope':return bg(w)+path('M0 530L800 10V530Z',m);
     case 'roll':return bg(w)+path('M0 496L800 191V530H0Z',m);
     case 'hill':return bg(w)+path('M0 501L800 317V530H0Z',m);
     case 'road':return bg(w)+path('M0 397Q440 356 800 358V530H0Z',m);
     case 'pier':return bg(w)+dot(172,267,270,a)+path('M84 341Q496 329 800 332V530Z',m);
     case 'dive':return bg(w)+dot(382,226,278,a)+path('M498 201L800 210V246Z',m);
     case 'beam':case 'swim':case 'fishbeam':case 'seaBeam':case 'garden':case 'turtle':case 'iris':{
       const bright=['beam','seaBeam','garden','turtle','iris'].includes(st);
       let v=bg(st==='seaBeam'||st==='fishbeam'?d:st==='swim'?m:k)+path(trapezoid,bright?a:w,bright?`stroke="${l}" stroke-width="9"`:'');
       if(['garden','turtle','iris'].includes(st)){
         const side=st==='turtle';
         if(!side)v+=seq(28,i=>prop(['deepHeart',259+Math.floor(i/7)*88,377+(i%7)*23,20]));
         if(!replaced.has('turtle'))v+=group(dot(17,9,82,d,45)+dot(side?-70:97,0,18,w)+dot(side?-74:101,-5,8,l)+dot(side?-76:103,-4,4,d)+path('M-42 26Q-15 86 17 48L-4 22M52 21Q95 69 92 23',m),side?357:382,side?308:365,1.23,side?13:0);
       }
       return v;
     }
     case 'curtain':return bg(a)+path('M0 100Q400 229 800 104V0H0Z',m)+path('M0 67Q383 174 800 49V0H0Z',k);
     case 'landing':return bg(k)+stairs(305,117);
     case 'stairs':case 'litSteps':return bg(k)+window(st==='stairs'?594:331,-11)+stairs(258,343,5,st==='stairs'?d:l);
     case 'lastStep':return bg(k)+window(677,-50)+line('M154 425H457v28h64v36h64',d);
     case 'return':return bg(k)+beam(392,181,489)+pedestal;
     case 'credits':return bg(k)+text(String(doc.title).slice(0,20),267,a,29)+text(String(doc.credit||'').slice(0,32),301,m,13);
     default:return bg(w);
   }
 }

 function frame(doc,s){
   c=doc.palette;
   const st=s.stage;
   const replaced=new Set(Object.values(s.roles).map(p=>p.target));
   const animal=item=>replaced.has(item[0])?'':prop(item);
   let html=scene(s,animal,replaced,doc)+s.props.map(animal).join('');
   const actors=Object.entries(s.roles).sort(([,a],[,b])=>Number(!!b.target)-Number(!!a.target))
     .flatMap(([key,p])=>[p,...(p.copies||[])].map(pos=>[key,pos]));
   const figures=(shadow,offset=0)=>actors.map(([key,p])=>actor(doc.cast[key],{...p,x:p.x+offset/2,y:p.y+offset},shadow)).join('');
   if(st==='pool')html+=faint(figures(c.deep,27),.33);
   if(st==='stairs'||st==='lastStep')html+=actors.map(([key,p])=>actor(doc.cast[key],p,doc.cast[key].model==='whale'?c.mid:c.deep)).join('');
   else if(st==='porthole'||st==='swim'||st==='litSteps'){
     const mask=st==='porthole'?dot(400,265,210,'white'):st==='swim'?path('M310 0H490L596 530H204Z','white'):box(331,0,185,530,'white');
     const id='light'+s.unitId+'-'+(++serial);
     html+=figures(c.deep)+`<clipPath id="${id}">${mask}</clipPath><g clip-path="url(#${id})">${figures()}</g>`;
   }else html+=figures();
   if(st==='surface')html+=box(337,282,281,47,c.deep,24)+line('M391 295H448M521 295H578',c.dress,12);
   if(st==='roll')html+=prop(['ball',410,287,143]);
   if(st==='iris')html+=dot(400,265,126,c.light)+dot(400,265,84,c.pool)+dot(400,265,72,c.light)+prop(['mintCrown',400,265,69]);
   return svg(800,530,html);
 }
 function figure(doc,key,pose='stand',shadow=false){
   c=doc.palette;
   const role=doc.cast[key];
   return actor(role,{x:0,y:0,size:role.model==='whale'?207:261,pose,turn:0},shadow?c.dark:false);
 }
 function portrait(doc,key,pose='stand',shadow=false){
   c=doc.palette;
   return svg(350,320,dot(175,159,125,c.pool)+group(figure(doc,key,pose,shadow),175,169,.91)+spark(50,104,.74,c.light)+spark(301,202,1.12,c.light));
 }
 function sheet(doc){
   c=doc.palette;
   const keys=Object.keys(doc.cast);
   const width=keys.length*344;
   return svg(width,475,box(0,0,width,475,c.dark)+keys.map((key,i)=>group(
    box(-160,16,320,377,c.mid,18)+dot(0,194,137,c.pool)+spark(-116,85,.96,c.light)+spark(135,211,1.06,c.light)+
    group(figure(doc,key),0,214)+group(figure(doc,key,'stand',true),-121,335,.21),172+i*344)).join('')+
    Object.values(c).map((f,i)=>box(13+i*(width-26)/12,408,(width-26)/12-4,46,f,8)).join(''));
 }
 return {frame,portrait,sheet,portable,release};
})();
