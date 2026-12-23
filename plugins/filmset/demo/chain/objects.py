"""An inextensible chain at rest. All coordinates are in a 1920 by 1080 design space."""
from functools import lru_cache
from math import asinh, atan2, cos, cosh, exp, log, pi, sin, sinh, sqrt
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import ink

S = ink.state
GOLD = (255, 201, 111)
LIGHT = (255, 234, 185)
WHITE = (246, 244, 235)
INK = (12, 23, 33)
FAINT = (146, 169, 184)
GRAY = (184, 202, 209)
SEA = (104, 227, 214)
ROSE = (245, 148, 144)
AX, ZERO, UNIT = 1267, 855, 178
ARC = UNIT * sinh(2)
FONTS = Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts"


def clamp(u):
    return min(1.,max(0.,u))


def go(t, a, b):
    u=clamp((t-a)/(b-a))
    return u*u*(3-2*u)


def blend(a,b,f):
    return a+(b-a)*f


def rgba(color, alpha=1):
    return (*color,round(255*clamp(alpha)))


def xy(point):
    return (round(point[0]*S.k),round(point[1]*S.k))


def line(a, b, color, width=2, alpha=1):
    if alpha>0:
        S.draw.line((xy(a),xy(b)),rgba(color,alpha),max(1,round(width*S.k)))


def path(points,color,width=2,alpha=1):
    if len(points)>1 and alpha>0:
        coords=[xy(p) for p in points]
        size=max(1,round(width*S.k))
        if len(coords)>32 and alpha<1:
            # Composite a translucent stroke once, including its joins.
            xs,ys=zip(*coords)
            x,y=min(xs)-size,min(ys)-size
            box=(x,y,max(xs)+size+1,max(ys)+size+1)
            mask=Image.new('L',(box[2]-x,box[3]-y))
            ImageDraw.Draw(mask).line([(u-x,v-y) for u,v in coords],round(255*alpha),size,joint='curve')
            S.image.paste(color,box,mask)
        else:
            S.draw.line(coords,rgba(color,alpha),size,joint='curve')


def disk(x,y,r,color,alpha=1):
    if alpha>0:
        S.draw.ellipse((xy((x-r,y-r)),xy((x+r,y+r))),rgba(color,alpha))


def point(x,y,color,r=7,alpha=1):
    for scale,opacity in ((3.8,.045),(2.4,.10),(1.6,.20)):
        disk(x,y,r*scale,color,alpha*opacity)
    disk(x,y,r+2,INK,alpha)
    disk(x,y,r,color,alpha)
    disk(x-r*.15,y-r*.21,r*.43,WHITE,alpha*.68)


def dotted(a,b,color,width=2,alpha=1,period=14):
    dx,dy=b[0]-a[0],b[1]-a[1]
    count=max(1,round((dx*dx+dy*dy)**.5/period))
    for i in range(count):
        line((a[0]+dx*i/count,a[1]+dy*i/count),
             (a[0]+dx*(i+.55)/count,a[1]+dy*(i+.55)/count),color,width,alpha)


@lru_cache(maxsize=96)
def face(size,kind):
    # Use the same installed type family for all symbols, powers and numeric ticks.
    candidates={
        'italic':[FONTS/'cambriai.ttf',FONTS/'timesi.ttf',Path('/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf'),
                  Path('/System/Library/Fonts/Supplemental/Times New Roman Italic.ttf')],
        'math':[FONTS/'cambria.ttc',FONTS/'times.ttf',Path('/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf'),
                Path('/System/Library/Fonts/Supplemental/Times New Roman.ttf')],
        'strong':[FONTS/'msyhbd.ttc',Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc')],
    }
    for p in candidates.get(kind,[]):
        if p.is_file(): return ImageFont.truetype(str(p),round(size*S.k))
    return ink.font(size)


def txt(x,y,text,size=32,color=WHITE,a=1,align='lm',kind=''):
    if a>0:
        S.draw.text(xy((x,y)),text,fill=rgba(color,a),font=face(size,kind),anchor=align)


def typeset(x,y,parts,size=65,a=1):
    # Baseline-relative script sizes keep superscripts away from neighboring terms.
    for text,kind,color,*power in parts:
        small=bool(power)
        font=face(round(size*.61) if small else size,kind)
        if a>0:
            S.draw.text(xy((x,y+(.29 if not small else -.15)*size)),text,font=font,
                        fill=rgba(color,a),anchor='ls')
        x+=font.getlength(text)/S.k+(4 if small else 0)
    return x


def exponential(x,y,negative=False,size=60,a=1,color=None):
    color=color or (ROSE if negative else SEA)
    return typeset(x,y,[('e','italic',color),('−x' if negative else 'x','italic',color,1)],size,a)


def paper(width):
    height=round(width*9/16)
    k=width/1920
    face.cache_clear()
    y,x=np.ogrid[:height,:width]
    xx,yy=x.astype('f')/width,y.astype('f')/height
    wash=np.exp(-((xx-.68)**2/.068+(yy-.42)**2/.19))
    warmth=np.exp(-((xx-.59)**2/.18+(yy-.08)**2/.31))
    light=np.clip((1-yy)*6,0,1)
    grain=np.random.default_rng(37).standard_normal((height,width),dtype='f')*1.12
    data=np.empty((height,width,3),dtype=np.uint8)
    for j,(base,blue,gold) in enumerate([(10,8,4),(20,22,3),(30,25,0)]):
        data[:,:,j]=np.clip(base+(blue*wash+gold*warmth)*light+grain,0,255).astype('uint8')
    im=Image.fromarray(data)
    pen=ImageDraw.Draw(im,'RGBA')
    for dx in range(-12,13):
        for dy in range(17):
            x,y=(AX+44.5*dx)*k,(ZERO-44.5*dy)*k
            alpha=round(60*min(1,(13-abs(dx))/4,(dy+1)/3,(17-dy)/3))
            r=max(1,k)
            pen.ellipse((x-r,y-r,x+r,y+r),rgba(FAINT,alpha/255))
    return im


def emblem():
    # A tiny chain with two overlapping links, drawn as part of the title.
    for x,c in ((127,GOLD),(151,SEA)):
        a=-.62
        path([(x+19*cos(t)*cos(a)-10*sin(t)*sin(a),84+19*cos(t)*sin(a)+10*sin(t)*cos(a))
              for t in (i*pi/18 for i in range(37))],c,3)
    txt(191,83,'曲  线  实  验  室',27,GRAY,kind='strong')
    line((411,83),(513,83),FAINT,1,.38)
    txt(541,83,'01     /     自然的形状',24,FAINT)
    for i in range(5):
        x=1452+i*50
        line((x,84),(x+35,84),FAINT,4,.25)
        f=1 if i<S.n-1 else S.p if i==S.n-1 else 0
        if f>0: line((x,84),(x+35*f,84),GOLD,4)
    txt(1805,83,f'{S.n:02} / 05',25,GRAY,align='rm',kind='math')


def heading(name,desc,alpha=1,y=342):
    shift=14*(1-alpha)
    txt(116,y-99+shift,desc,31,FAINT,alpha)
    txt(110,y+shift,name,85 if len(name)<6 else 76,WHITE,alpha,kind='strong')
    if S.n>1: line((117,y+98),(117+82*alpha,y+98),GOLD,5,alpha)


def pin(x,y,a):
    for r,c,opacity in ((39,GOLD,.045),(29,GOLD,.08),(23,INK,1),(20,(136,83,44),1),
                        (18,LIGHT,.90),(15,(121,80,46),1),(12,GOLD,1),(8,LIGHT,.88)):
        disk(x,y,r,c,a*opacity)
    line((x-7,y+3),(x+7,y-3),(122,78,39),3,a)
    disk(x-8,y-10,2.5,WHITE,a*.9)


def catenary_point(s,scale=UNIT,bottom=ZERO-UNIT):
    """Arc length s measured from the lowest point. Screen y increases down."""
    return (AX+scale*asinh(s/scale),bottom-(sqrt(scale*scale+s*s)-scale))


def chain(scale=UNIT,bottom=ZERO-UNIT,opacity=1,guide=1):
    if opacity<=0: return
    x0,top=catenary_point(-ARC,scale,bottom)
    x1=2*AX-x0
    dotted((x0,top),(x1,top),GOLD,1.7,opacity*guide*.37,13)
    count=62
    pitch=ARC*2/count
    links=[]
    for i in range(count):
        s=(i+.5)*pitch-ARC
        x,y=catenary_point(s,scale,bottom)
        # The tangent is (a,-s)/sqrt(a²+s²). Neighboring rings alternate their planes.
        angle=atan2(-s,scale)
        u,v=cos(angle),sin(angle)
        radius=6.4 if i%2 else 1.9
        points=[]
        for j in range(25):
            t=j*pi/12
            du,dv=13.8*cos(t),radius*sin(t)
            points.append((x+u*du-v*dv,y+v*du+u*dv))
        links.append(points)
        path([(x+1.6,y+4.6) for x,y in points],INK,10,opacity*.61)
    for i,pts in enumerate(links):
        path(pts,(119,72,29),7.4,opacity)
        path(pts,(212,142,55) if i%2 else (236,166,65),5.2,opacity)
        path([(x-.25,y-1.2) for x,y in pts[12:]],LIGHT,2.7,opacity)
        path(pts[3:10],GOLD,2,opacity*.86)
    for i in range(1,len(links),2):
        pts=links[i]
        path(pts[11:16],(207,125,39),4.5,opacity)
        path(pts[12:15],LIGHT,2.7,opacity)
        path(pts[18:23],WHITE,1.8,opacity*.9)
    for x in (x0,x1): pin(x,top,opacity)


def graph(x,y,sx=UNIT,sy=UNIT):
    return AX+x*sx,ZERO-y*sy


def axes(sx,sy,a):
    if a<=0:return
    c=FAINT
    for x in (-2,-1,0,1,2):
        px=graph(x,0,sx,sy)[0]
        if x: line((px,ZERO),(px,153),c,1.2,.17*a)
        line((px,ZERO-5),(px,ZERO+5),c,2,a*.75)
        txt(px,ZERO+28,str(x).replace('-','−'),24,c,a,'mm','math')
    for y in range(1,9):
        py=ZERO-sy*y
        f=a*go(py,137,175)
        if f<=0:continue
        line((AX-2.14*sx,py),(AX+2.14*sx,py),c,1.2,f*.17)
        line((AX-5,py),(AX+5,py),c,2,.75*f)
        if y%2==0 or (y>1 and sy>112):txt(AX-16,py,str(y),23,c,f,'rm','math')
    end=AX+2.14*sx
    line((AX-2.14*sx,ZERO),(end,ZERO),c,2,a*.8)
    line((AX,ZERO),(AX,144),c,2,a*.8)
    path([(end-10,ZERO-5),(end,ZERO),(end-10,ZERO+5)],c,2,a)
    path([(AX-5,154),(AX,144),(AX+5,154)],c,2,a)
    txt(end+21,ZERO,'x',34,GRAY,a,'lm','italic')
    txt(AX+19,148,'y',34,GRAY,a,'lm','italic')


def trace(func,lo,hi,sx,sy,color,width=6,a=1):
    if a<=0 or hi<=lo:return
    n=max(2,round((hi-lo)*58))
    pts=[graph(x,func(x),sx,sy) for x in (lo+(hi-lo)*i/n for i in range(n+1))]
    path(pts,color,width*3,a*.06)
    path(pts,color,width*1.6,a*.13)
    path(pts,color,width,a)


def lift(n,p,dt):
    emblem()
    f=go(dt,.05,2.96)
    heading('一条链子','两端等高，自由垂落',1,343)
    txt(111,465,'的答案',85,GOLD,kind='strong')
    a=go(dt,3.04,3.66)
    typeset(117,638,[('y','italic',GRAY),(' = ','math',GRAY),('ax','italic',GRAY),
                     ('2','math',GRAY,1),(' + ','math',GRAY),('b','italic',GRAY),('  ?','math',SEA)],60,a)
    # Quasi-static lift. Both endpoints are raised without stretching a single link.
    chain(UNIT*exp((1-f)*1.26),ZERO-UNIT+73*(1-f))


def parabola(x):
    return 1+x*x/2


def compare(n,p,dt):
    emblem()
    a=go(dt,0,.45)
    heading('叠上抛物线','同一个最低点，同一条切线',a)
    line((118,527),(188,527),GOLD,6,a)
    txt(218,525,'链条',33,GOLD,a)
    dotted((118,610),(188,610),SEA,5,a,21)
    txt(218,608,'抛物线',33,SEA,a)
    typeset(117,722,[('y','italic',SEA),(' = 1 + ','math',SEA),('x','italic',SEA),('2','math',SEA,1),
                       (' / 2','math',SEA)],54,a)
    x=2*go(dt,.22,2.24)
    fill=go(dt,3.03,4.80)
    axes(UNIT,UNIT,.56*a)
    if fill>0:
        for sign in (-1,1):
            xx=[sign*i/64 for i in range(129)]
            pts=[graph(z,cosh(z)) for z in xx]+[graph(z,parabola(z)) for z in reversed(xx)]
            S.draw.polygon([xy(pt) for pt in pts],rgba(SEA,fill*.125))
    chain(opacity=1-.48*a,guide=1-a)
    trace(cosh,-2,2,UNIT,UNIT,GOLD,4,a)
    if x>0:
        for sign in [-1,1]:
            count=round(x*65)
            for i in range(0,count,3):
                lo=sign*i/65
                hi=sign*min(x,(i+1.8)/65)
                line(graph(lo,parabola(lo)),graph(hi,parabola(hi)),SEA,5)
            point(*graph(sign*x,parabola(x)),SEA,6)
    z=2*go(dt,3.24,5.35)
    if z>0:
        for sign in [-1,1]:
            high,low=graph(sign*z,cosh(z)),graph(sign*z,parabola(z))
            line(high,low,LIGHT,2.8,.87)
            point(*high,GOLD,7)
            point(*low,SEA,6)


def gap_measurements(dt):
    a=go(dt,3.13,4.02)
    for sign in [-1,1]:
        x=sign*2
        px,top=graph(x,cosh(x))
        bottom=graph(x,parabola(x))[1]
        bx=px+sign*39
        for y in (top,bottom):
            line((px+sign*15,y),(bx+sign*8,y),LIGHT,2,a)
        line((bx,top),(bx,bottom),LIGHT,2,a)
        txt(bx+sign*15,(top+bottom)/2,'≈ 0.76',30,LIGHT,a,'lm' if sign>0 else 'rm','math')


def cosh_name(x,y,a):
    typeset(x,y,[('y','italic',GOLD),(' = cosh ','math',GOLD),('x','italic',GOLD)],72,a)


def normal(n,p,dt):
    emblem()
    a=go(dt,.0,.46)
    heading('悬链线','均匀的柔链，在重力下静止',a)
    cosh_name(117,558,go(dt,1.35,2.16))
    txt(117,667,'以最低点为 (0, 1)，选取合适的单位',30,GRAY,go(dt,1.69,2.34))
    axes(UNIT,UNIT,.55+.45*a)
    chain(opacity=.52*(1-go(dt,0,1.60)),guide=0)
    trace(cosh,-2,2,UNIT,UNIT,GOLD,5+2*a)
    point(*graph(0,1),GOLD,8,a)
    txt(AX+24,ZERO-UNIT+32,'(0, 1)',32,LIGHT,a,kind='math')


def curves(sx,sy,alpha,r=1):
    if alpha<=0:return
    # While the vertical scale changes, keep the graph inside the plotting area.
    edge=min(2.,log((ZERO-163)/sy))
    trace(exp,-2,edge,sx,sy,SEA,5,alpha)
    if r>0:
        pts=[graph(x*(1-2*r),exp(x),sx,sy) for x in (-2+(2+edge)*i/224 for i in range(225))]
        path(pts,ROSE,5,alpha*go(r,0,.18))
        point(*pts[-1],ROSE,7,alpha)


def divider(x,sx,sy,alpha):
    hi,lo=graph(x,exp(x),sx,sy),graph(x,exp(-x),sx,sy)
    mid=graph(x,cosh(x),sx,sy)
    dotted(mid,(mid[0],ZERO),FAINT,2,alpha*.84)
    line(hi,lo,LIGHT,3,alpha)
    point(*hi,SEA,6,alpha)
    point(*lo,ROSE,6,alpha)
    point(*mid,GOLD,9,alpha)
    return mid


def reflect(n,p,dt):
    emblem()
    a=go(dt,.04,.70)
    sx,sy=blend(UNIT,205,a),blend(UNIT,88,a)
    r=go(dt,1.13,2.37)
    heading('左右翻转','从一条指数曲线出发',a)
    edge=typeset(117,551,[('y','italic',SEA),(' = ','math',SEA)],61,a)
    exponential(edge,551,False,61,a)
    line((310,552),(360,552),GRAY,2,r)
    path([(352,547),(360,552),(352,557)],GRAY,2,r)
    edge=typeset(396,551,[('y','italic',ROSE),(' = ','math',ROSE)],61,r)
    exponential(edge,551,True,61,r)
    m=go(dt,2.33,2.87)
    txt(118,679,'在同一个 x 处，取两点的中点',34,LIGHT,m)
    axes(sx,sy,1)
    trace(cosh,-2,2,sx,sy,GOLD,6,1-a)
    curves(sx,sy,a,r)
    x=1.18+.82*go(dt,2.88,4.96)
    mid=divider(x,sx,sy,m)
    txt(mid[0]-24,mid[1],'中点',29,LIGHT,m,'rm','strong')


def answer(alpha):
    pos=typeset(117,570,[('cosh ','math',GOLD),('x','italic',GOLD),(' = ','math',GOLD)],68,alpha)
    a=exponential(pos+20,516,False,62,alpha)
    b=typeset(a+12,516,[('+','math',WHITE)],54,alpha)
    end=exponential(b+12,516,True,62,alpha)+23
    line((pos,570),(end,570),WHITE,2.6,alpha)
    txt((pos+end)/2,618,'2',57,WHITE,alpha,'mm','math')


def reveal(n,p,dt):
    emblem()
    f=go(dt,0,1.96)
    r=go(dt,2.24,3.28)
    a=go(dt,.10,.64)
    sx,sy=blend(205,UNIT,r),blend(88,UNIT,r)
    heading('双曲余弦','把中点依次连起来',a)
    answer(go(dt,.51,1.45))
    axes(sx,sy,1-.66*r)
    curves(sx,sy,1-go(dt,1.82,2.38))
    x=2-4*f
    trace(cosh,x,2,sx,sy,GOLD,6,1-.74*go(dt,3,3.55))
    for i in range(17):
        u=2-i*.25
        if u>=x:point(*graph(u,cosh(u),sx,sy),GOLD,4.6,1-r)
    divider(x,sx,sy,1-go(dt,1.91,2.28))
    if r>.8:chain(opacity=go(dt,2.89,3.65),guide=.65)
    credit=go(dt,2.18,2.75)
    txt(118,779,'选题致意',23,FAINT,credit)
    txt(118,829,'漫士《双曲余弦：三角函数本来就是指数函数》',25,GRAY,credit)
