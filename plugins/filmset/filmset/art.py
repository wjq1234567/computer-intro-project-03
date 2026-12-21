"""Procedural illustrations. A keyframe is the exact settled pose of its scene."""
import math
import os
import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageColor

W, H = 1280, 720
SCENES = {
    'day':'晴空远山', 'sunset':'落日远山', 'air':'空气分子', 'scatter':'光线散射',
    'history':'时间轴', 'factor':'四次方', 'prism':'三棱镜', 'spectrum':'可见光谱', 'waves':'红蓝波长',
    'scale':'分子与波长', 'curve':'反四次方曲线', 'bars':'强度对比', 'view':'散射与观察',
    'reasons':'光源与人眼', 'source':'光源分布', 'eye':'蓝紫响应', 'mix':'混色',
    'path':'大气光程', 'loss':'沿途散射', 'warm':'暖色入眼', 'duo':'昼暮双景',
}
STYLES = {
    'lake': ['湖海蓝', '#eaf5f3', '#113554', '#087ea0', '#ffaa47'],
    'night':['深空蓝', '#10233d', '#ecf8ff', '#70ddf3', '#ffbb66'],
    'paper':['砂岩橙', '#fbf1d9', '#492e2b', '#bc512c', '#f1a739'],
}
COLORS = ['#925be2','#387ef0','#23b9c7','#8ac557','#ffa52f','#ed6052']
BLUE, RED = COLORS[1], COLORS[-1]

def rgb(color):
    return ImageColor.getrgb(color) if isinstance(color,str) else color

def mix(a,b,t):
    return tuple(round(x+(y-x)*t) for x,y in zip(rgb(a),rgb(b)))

@lru_cache(maxsize=128)
def font(size, bold=False):
    candidates = [os.getenv('FILMSET_FONT'), 'C:/Windows/Fonts/msyhbd.ttc' if bold else 'C:/Windows/Fonts/msyh.ttc',
                  '/System/Library/Fonts/PingFang.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
    for path in candidates:
        if path and Path(path).exists():
            return ImageFont.truetype(path,size)
    raise RuntimeError('未找到中文字体，请将 FILMSET_FONT 设为中文字体文件的路径。')

def text(d,xy,s,size,color,bold=False,width=1080,anchor='mm'):
    size=int(size)
    while size>10 and font(size,bold).getlength(s)>width:
        size-=1
    d.text(xy,s,font=font(size,bold),fill=color,anchor=anchor)

def ease(x):
    return 1-(1-min(1,max(x,0)))**3

def gradient(stops):
    im=Image.new('RGB',(W,H))
    d=ImageDraw.Draw(im)
    for (y1,c1),(y2,c2) in zip(stops,stops[1:]):
        for y in range(y1,y2):
            d.line((0,y,W,y),fill=mix(c1,c2,(y-y1)/(y2-y1)))
    return im

# Peaks, foothills and trees are reused across dawn and dusk.
@lru_cache(maxsize=6)
def mountains(style,dusk):
    im=Image.new('RGBA',(W,H))
    d=ImageDraw.Draw(im)
    rng=random.Random(38)
    colors = (['#b0605d','#864560','#583959','#272946','#191c32'] if dusk else
              ['#78b8d1','#4b98b8','#286986','#12465e','#0a2b42'])
    if style=='night':
        colors=[mix(c,'#11214a',.38) for c in colors]
    if style=='paper':
        colors=[mix(c,'#93513a',.35) for c in colors]
    for layer in range(5):
        base=424+layer*62
        def ridge(x):
            return base + 34*math.sin(x/139+layer*2) + 10*math.sin(x/43+layer)-abs(x-630)*(.065+layer*.038)
        points=[(x,int(ridge(x)+rng.uniform(-5,5))) for x in range(0,W+4,4)]
        d.polygon([(0,H),*points,(W,H)],fill=colors[layer])
        if layer==1:
            for x,y,h in [(318,455,127),(390,450,85),(777,459,54),(1080,429,105),(1145,417,82)]:
                d.polygon([(x-170,y+35),(x,y-h),(x+132,y+26)],fill=colors[layer])
                d.polygon([(x,y-h),(x+132,y+26),(x+10,y+40),(x-15,y+5),(x+9,y-h*.56)],fill=mix(colors[1],colors[2],.48))
                d.polygon([(x-64,y-h+int((h+35)*.38)),(x,y-h),(x+47,y-h+int((h+26)*.36)),
                           (x+14,y-h*.75),(x+7,y-h*.63),(x-8,y-h*.78),(x-29,y-h*.67),(x-24,y-h*.77)],
                          fill='#ffd5a4' if dusk else '#dbf3f6')
        if layer>=3:
            for x,y in points[::2]:
                h=rng.uniform(4,14) if layer==3 else rng.uniform(10,38)+max(0,abs(x-640)-414)*rng.random()*.65
                for k in range(3):
                    w=h*(.106+.031*k)
                    top=y-h+k*h*.24
                    d.polygon([(x-w,top+h*.56),(x,top),(x+w,top+h*.56)],fill=colors[layer])
    return im

@lru_cache(maxsize=6)
def sky(style,dusk):
    shades={'lake':['#105ea8','#49abe1','#ffefc6'],'night':['#0b183e','#21558f','#ffc889'],
            'paper':['#2a667f','#84b8c0','#ffe8bf']}[style]
    if dusk:
        shades={'lake':['#482960','#dc6265','#ffca68'],'night':['#181937','#a3335d','#ffab57'],
                'paper':['#773552','#e56a4a','#ffdc87']}[style]
    return gradient([(0,shades[0]),(245,shades[1]),(440,shades[2]),(H,shades[2])])

def panorama(style,dusk,t):
    im=sky(style,dusk).copy()
    d=ImageDraw.Draw(im,'RGBA')
    sy=(222+105*ease(t*.8)) if dusk else (302-138*ease(t*.86))
    cx=938
    for i in range(20,0,-1):
        r=85+i*6
        d.ellipse((cx-r,sy-r,cx+r,sy+r),fill=(255,221,150,4))
    for r,a in [(115,62),(102,83),(88,246)]:
        d.ellipse((cx-r,sy-r,cx+r,sy+r),fill=(255,249,205,a))
    for x,y,s in [(-104,347,.91),(467,340,.62),(1050,268,1.25),(785,284,.5),(681,132,.29),(1175,126,.55)]:
        x+=t*56*s
        # Long, wind-swept clouds with flat undersides.
        shape=[(0,0),(31,-4),(56,-15),(84,-16),(112,-26),(142,-26),(173,-14),(199,-12),(215,-5),(297,0)]
        d.polygon([(x+dx*s,y+dy*s) for dx,dy in shape],fill=(255,242,209,151))
        d.line((x+48*s,y+7*s,x+212*s,y+7*s),fill=(255,250,212,140),width=2)
    for x,y,s in [(723,218,8),(767,198,12),(803,233,6),(692,243,5)]:
        x+=t*60
        d.line([(x-s,y-s*.38),(x-s*.4,y-s*.36),(x,y),(x+s*.5,y-s*.65),(x+s,y-s*.7)],
               fill='#263e52',width=2)
    top=mountains(style,dusk)
    im.paste(top,(0,0),top)
    return im

def landscape(s,style,t):
    im=panorama(style,s['scene']=='sunset',t)
    d=ImageDraw.Draw(im)
    d.line((84,85,143,85),fill='#ffe09b',width=4)
    text(d,(159,84),'   /   '.join(filter(None,[s['labelA'],s['labelB']])),25,'#fff6cf',True,540,'lm')
    title=s['title']
    cut=5 if title.startswith('天空为什么') else (len(title)+1)//2
    parts=[title] if len(title)<=8 else [title[:cut],title[cut:]]
    for i,line in enumerate(parts):
        y=174+i*96
        text(d,(83,y+3),line,82,'#256185' if s['scene']=='day' else '#a34d50',True,610,'lm')
        text(d,(81,y),line,82,'#fffef5',True,610,'lm')
    return im

# A 2x drawing surface keeps fine diagram strokes legible after H.264 subsampling.
class Diagram:
    def __init__(self,style):
        _,self.bg,self.ink,self.accent,self.gold=STYLES[style]
        self.muted=mix(self.bg,self.ink,.19)
        self.im=Image.new('RGB',(2*W,2*H),self.bg)
        self.d=ImageDraw.Draw(self.im)
    def dot(self,x,y,r,c,outline=None,w=2):
        self.d.ellipse((2*(x-r),2*(y-r),2*(x+r),2*(y+r)),fill=c,outline=outline,width=w*2)
    def line(self,points,c,w=3):
        self.d.line([(x*2,y*2) for x,y in points],fill=c,width=round(w*2),joint='curve')
    def ray(self,x,y,x1,y1,c,t,w=5,r=6):
        if t<=0: return
        ex,ey=x+(x1-x)*t,y+(y1-y)*t
        self.line([(x,y),(ex,ey)],c,w)
        if r: self.dot(ex,ey,r,c)
    def box(self,x,y,x2,y2,r,c):
        self.d.rounded_rectangle((x*2,y*2,x2*2,y2*2),2*r,fill=c)
    def label(self,x,y,s,size=30,width=420,color=None,bold=True):
        text(self.d,(x*2,y*2),s,size*2,color or self.ink,bold,width*2)
    def eye(self,x,y,k):
        h=max(.028,k)
        pts=[(x+u*165,y+side*100*(1-u*u)*h) for side in [1,-1] for u in [side*(i-24)/24 for i in range(49)]]
        self.d.polygon([(a*2,b*2) for a,b in pts],fill='#fffef5')
        self.line(pts+[pts[0]],self.ink,7)
        for r,c in [(75,self.accent),(44,'#102339'),(12,'white')]:
            self.dot(x-(19 if r==12 else 0),y-(19*h if r==12 else 0),r*h,c)
    def wave(self,x,y,period,width,c,t):
        n=int(width*t)
        if n>1:
            self.line([(x+i,y-46*math.sin(math.tau*i/period)) for i in range(n+1)],c,6)
    def molecule(self,x,y,r,c):
        for sign,shade in [(1,mix(c,self.ink,.34)),(-1,c)]:
            dx=x+sign*r*.59
            dy=y-sign*r*.28
            self.dot(dx,dy,r,shade)
            self.dot(dx-r*.26,dy-r*.32,r*.24,mix(shade,'#ffffff',.67))

def illustration(s,style,t):
    v=Diagram(style)
    kind=s['scene']
    a,b=s['labelA'],s['labelB']
    ink,accent,gold,mute=v.ink,v.accent,v.gold,v.muted
    k=ease(t)
    def labels(x1=375,x2=905,y=542):
        v.label(x1,y,a,30,465)
        v.label(x2,y,b,30,465)
    if kind=='air':
        for i in range(7):
            for j in range(3):
                u=ease(t*2-i*.15)
                if u:
                    v.molecule(224+i*132+(j%2)*44,230+j*108+28*(1-u),27*u,gold if (i+2*j)%5==0 else BLUE)
        labels()
        for x,c in [(270,BLUE),(800,gold)]:
            v.dot(x,543,9,c)
    elif kind in ('scatter','loss','view'):
        p=ease(t*2)
        y=285 if kind=='view' else 349
        v.ray(158,y,1110,y,gold,p,14,0)
        v.dot(152,y,36,gold)
        v.dot(152,y,24,'#fff9da')
        if kind=='view':
            v.ray(588,y,873,439,BLUE,ease(t*1.6-.54),8)
            v.molecule(588,y,21,accent)
            v.eye(1036,439,1)
            labels(381,1037,582)
        else:
            points=[640] if kind=='scatter' else [373,613,853]
            for j,x in enumerate(points):
                u=ease(t*1.8-.3-j*.22)
                for deg in ([-147,-91,-34,34,91,147] if len(points)==1 else [-53,55]):
                    ang=math.radians(deg)
                    v.ray(x,y,x+237*math.cos(ang),y+141*math.sin(ang),BLUE,u,4,8)
                v.molecule(x,y,20,accent)
            labels(264,1016)
    elif kind in ('history','factor'):
        v.ray(172,361,1108,361,accent,k,4,10)
        for x in range(180,1110,46):
            v.line([(x,378),(x,392)],mute,2)
        r=ease(t*1.55-.36)
        v.dot(640,360,125*r,v.bg,accent,3)
        v.dot(640,360,105*r,accent)
        if r>.6: v.label(640,353,'4' if kind=='factor' else '1871',61,176,v.bg)
        labels(326,954,295)
    elif kind=='prism':
        v.ray(130,318,596,318,gold,ease(t*2),17,0)
        v.ray(130,318,596,318,'white',ease(t*2),9,0)
        for i,c in enumerate(reversed(COLORS)):
            v.ray(680,345,1116,220+52*i,c,ease(t*1.75-.64),12,0)
        v.line([(595,318),(680,345)],gold,17)
        v.line([(640,192),(465,481),(815,481),(640,192)],ink,6)
        labels()
    elif kind=='spectrum':
        for i,c in enumerate(COLORS):
            x=222+i*142
            h=258*ease(t*1.85-i*.16)
            if h>0: v.box(x,477-h,x+126,477,9,c)
        labels(286,997)
    elif kind=='waves':
        for y,period,c,lab in [(262,245,RED,a),(438,245*450/650,BLUE,b)]:
            v.label(226,y,lab,31,270)
            v.line([(390,y),(1140,y)],mute,2)
            v.wave(390,y,period,750,c,k)
            v.line([(390,y+70),(390+period,y+70)],c,3)
            for x in (390,390+period): v.line([(x,y+63),(x,y+78)],c)
    elif kind=='scale':
        v.dot(329,348,125,None,accent,4)
        v.line([(417,438),(479,498)],accent,19)
        v.molecule(329,348,40,BLUE)
        v.wave(535,346,289,578,accent,k)
        v.line([(535,439),(1113,439)],mute)
        labels(323,827,565)
    elif kind=='curve':
        v.line([(240,190),(240,492),(1040,492)],ink,3)
        path=[(240+i,492-282*(400/(400+300*i/800))**4) for i in range(int(k*800)+1)]
        v.line(path,BLUE,7)
        v.dot(*path[-1],10,accent)
        v.label(828,272,'I ∝ 1 / λ',54)
        v.label(950,242,'4',31,60,accent)
        labels(240,1040)
    elif kind=='bars':
        for x,c,h in [(375,RED,268/4.35),(905,BLUE,268)]:
            if k: v.box(x-94,486-h*k,x+94,486,6,c)
        v.line([(163,488),(1117,488)],ink,3)
        labels()
    elif kind=='reasons':
        v.line([(640,201),(640,556)],mute,3)
        for i,c in enumerate(COLORS[:3]):
            v.ray(182,277+i*63,182+[113,236,317][i],277+i*63,c,ease(2*t-i*.25),30,0)
        v.eye(923,337,ease(2*t-.75))
        labels(350,923)
    elif kind in ('source','eye','warm'):
        colors=(RED,'#fa8f23') if kind=='warm' else COLORS[:2]
        for i,c in enumerate(colors):
            y=286+i*116
            length=([318,674][i] if kind=='source' else 435)
            v.label(240,y,[a,b][i],29,290)
            v.ray(404,y,404+length+25*(kind!='source'),y,c,ease(t*1.5-i*.38),[12,27][i] if kind=='eye' else 29,0)
        if kind!='source': v.eye(962,344,ease(t*1.8-.64))
    elif kind=='mix':
        for i,c in enumerate(COLORS):
            v.ray(199,212+i*52,666,342,c,ease(t*1.8),9,0)
        v.ray(666,342,943,342,'#70bfef',ease(t*1.8-.5),22,0)
        v.dot(943,342,132*ease(t*1.8-.72),'#84cef7')
        labels(281,940)
    elif kind=='path':
        for r,c in [(1630,mix(v.bg,BLUE,.13)),(1573,mix(v.bg,BLUE,.26)),(1510,accent)]:
            v.dot(640,2024,r,c)
        v.box(0,566,W,H,0,v.bg)
        for x,y,c,r in [(884,212,gold,k),(150,298,'#f27936',ease(t*1.6-.42))]:
            v.ray(x,y,884,534,c,r,8)
            v.dot(x,y,33,c)
            v.dot(x,y,19,'#fff5cd')
        v.dot(884,534,10,ink)
        v.label(1060,222,a,25,249)
        v.label(283,228,b,25,348)
    elif kind=='duo':
        for x,dusk in [(100,False),(656,True)]:
            v.im.paste(panorama(style,dusk,t).resize((1048,590)),(2*x,398))
        labels(362,918,550)
    else:
        raise ValueError('未知画面类型：'+kind)
    v.line([(82,63),(140,63)],accent,4)
    text(v.d,(308,124),s['chapter'],45,accent,True,700,'lm')
    v.label(640,124,s['title'],54,1060)
    return v.im.resize((W,H),Image.Resampling.LANCZOS)

def pose(s,style,t=1):
    if s['scene'] in ('day','sunset'):
        return landscape(s,style,t)
    return illustration(s,style,t)

def subtitle(im,words):
    lines=[words]
    if len(words)>31:
        n=len(words)//2
        cut=min((i+1 for i,c in enumerate(words) if c in '，、。？！' and abs(i-n)<7),key=lambda i:abs(n-i),default=n)
        lines=[words[:cut],words[cut:]]
    d=ImageDraw.Draw(im,'RGBA')
    for i,line in enumerate(reversed(lines)):
        y=653-52*i
        size=min(34,round(1100/len(line)))
        w=min(1130,font(size).getlength(line)+56)
        d.rounded_rectangle((640-w/2,y-25,640+w/2,y+26),radius=8,fill=(6,20,36,208))
        text(d,(640,y-2),line,size,'white',False,1080)
    return im
