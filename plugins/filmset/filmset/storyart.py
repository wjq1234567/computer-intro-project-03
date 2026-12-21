"""A small cast of editable vector illustrations for the first animatic."""
from functools import lru_cache
import math
from .project import read_rows
from .render import ROOT

MODELS = {
    'character': {'traveler':'旅行者', 'cat':'橘猫', 'rabbit':'白兔', 'robot':'巡航机器人'},
    'scene': {'coast':'海边山坡', 'beacon':'海湾灯塔', 'wood':'松林山谷', 'city':'城市天际线', 'room':'窗边小屋'},
    'prop': {'plane':'纸飞机', 'letter':'信封', 'lamp':'星灯', 'ball':'彩球', 'box':'包裹', 'star':'星星'}
}


def shape(kind, name, color, x=0, y=0, **spec):
    return dict(type=kind, name=name, color=color, x=x, y=y, **spec)


def poly(name, color, points, x=0, y=0, **spec):
    return shape('polygon', name, color, x, y, points=points, **spec)


def circle(name, color, x, y, r, **spec):
    return shape('circle', name, color, x, y, r=r, **spec)


def round_box(name, color, x, y, w, h, r, **spec):
    points = []
    for i, (a,b) in enumerate([(w-r,h-r), (r-w,h-r), (r-w,r-h), (w-r,r-h)]):
        for j in range(9):
            angle = (i+j/8)*math.pi/2
            points.append([round(a+r*math.cos(angle)),round(b+r*math.sin(angle))])
    return poly(name,color,points,x,y,**spec)


def actor(model, variant):
    rabbit, person = model=='rabbit', model=='traveler'
    fur = 'shine' if rabbit else '#ffcd9f' if person else '#ffac54'
    coat = 'body' if variant%2==0 else 'trim'
    scarf = '#f26857' if variant%2==0 else '#238993'
    ears=[]
    for sign in (-1,1):
        if rabbit:
            ears.append(round_box('长耳',fur,sign*37,-107,20,61,19,angle=sign*11))
            ears.append(round_box('耳廓','#f89b92',sign*38,-114,10,40,10,angle=sign*11))
        elif not person:
            ears.append(poly('猫耳',fur,[[sign*12,-63],[sign*65,-114],[sign*70,-36]]))
            ears.append(poly('耳廓','#f87a58',[[sign*32,-67],[sign*59,-97],[sign*61,-51]]))
    if person:
        ears.append(round_box('头发','shadow',0,-33,80,68,52))
    parts = [
        shape('dots','鞋子','shadow',0,103,points=[[-24,0],[24,0]],r=17),
        round_box('外套',coat,0,58,52,50,26),
        poly('飘带',scarf,[[-18,-9],[-98,6],[-76,17],[-93,35],[-10,11]],-20,20,
             keys=[dict(t=.32,angle=9),dict(t=.72,angle=-7),dict(t=1,angle=0)]),
        *ears,
        round_box('脸颊',fur,0,-29,78,61,54),
    ]
    if person:
        parts.append(round_box('帽檐',coat,0,-81,85,18,16))
        parts.append(round_box('帽子',coat,-7,-95,60,31,26))
    if model=='cat':
        parts.append(poly('额纹','#e37b37',[[-25,-86],[-12,-89],[-16,-67],[0,-90],[16,-67],[12,-89],[25,-86],[0,-90]]))
        parts.append(round_box('口鼻','shine',0,-3,28,18,17))
    parts.extend([
        shape('dots','眼睛','shadow',0,-32,points=[[-26,0],[26,0]],r=7,
              keys=[dict(t=.57,opacity=1),dict(t=.6,opacity=.12),dict(t=.64,opacity=1)]),
        shape('dots','腮红','#f68172',0,-12,points=[[-48,0],[48,0]],r=9,opacity=.8),
        shape('line','微笑','shadow',0,-4,width=3,points=[[-12,1],[-6,5],[0,1],[6,5],[12,1]]),
        circle('鼻尖','shadow',0,-7,5),
        round_box('围巾',scarf,0,28,55,12,11),
        shape('dots','衣扣','shine',0,54,points=[[0,0],[0,19]],r=4),
        shape('dots','双手',fur,0,53,points=[[-53,0],[53,0]],r=15),
    ])
    return parts


def setting(model):
    sx,sy=(-231,-82) if model=='beacon' else (218,-152)
    layers = [
        shape('glow','余晖','mist',sx,-20,r=820,opacity=.92),
        circle('太阳','sun',sx,sy,74),
        shape('glow','日晕','sunbeam',sx,sy,r=247,opacity=.54),
        shape('dots','星尘','spark',-641,-362,r=1.3,opacity=.76,
              points=[[(i*237+83)%1440, (i*i*91+43)%316] for i in range(72)]),
    ]
    if model=='room':
        return layers + [
            shape('rect','窗框左','ridge',-500,-80,w=520,h=940),
            shape('rect','窗框右','ridge',538,-80,w=380,h=940),
            shape('rect','窗台','slope',0,30,w=1700,h=46),
            shape('rect','墙面','range',0,170,w=1700,h=248),
            shape('rect','地板','shore',0,320,w=1700,h=294),
            shape('line','窗格','shine',0,0,width=12,points=[[63,6],[63,-600]]),
        ]
    for j,c in enumerate(('peak','range')):
        points = [[x,round(47+j*29+27*math.sin(x/97+j*4)+11*math.sin(x/38)+4*math.cos(x/16))]
                  for x in range(-900,901,14)]
        layers.append(poly('山影',c,points+[[900,490],[-900,490]]))
    layers.append(shape('rect','水面','water',0,265,w=1860,h=331))
    if model=='city':
        levels=[]
        for i in range(32):
            x=-900+i*56
            h=round(32+153*(.5+.5*math.cos(i*27)))
            levels.extend([[x,110-h],[x+56,110-h]])
        layers += [poly('楼宇','ridge',levels+[[900,210],[-900,210]]),
                   shape('dots','灯火','tag',-740,0,r=3,points=[[(i*59)%1480,(i*41)%47+77] for i in range(65)])]
    if model=='beacon':
        layers.extend([
            poly('岬角','ridge',[[75,167],[224,114],[342,66],[458,69],[665,161],[801,380],[90,380]]),
            poly('白塔','shine',[[383,-85],[429,-85],[453,78],[359,78]]),
            poly('信号带','#ec6348',[[375,-32],[435,-47],[441,-8],[369,12]]),
            shape('rect','灯室','shadow',406,-106,w=68,h=63),
            shape('rect','灯芯','sun',406,-108,w=48,h=45),
            poly('塔顶','#ec6348',[[360,-138],[406,-176],[451,-138]]),
            shape('glow','塔灯','flare',406,-107,r=113,opacity=.79),
        ])
    if model=='wood':
        for j,color in enumerate(('ridge','shore')):
            points=[]
            for i in range(36):
                x=-892+52*i
                height=round(98+math.sin(i*7)*36+abs(x)*.19)
                points.extend([[x-32,192],[x,192-height],[x+32,192]])
            layers.append(poly('松林',color,points,0,j*56))
    else:
        for j in range(3):
            layers.append(shape('line','波光','glint',-407+214*j,124+j*20,width=3,
                                points=[[-74,0],[54,0]],opacity=.47,keys=[dict(t=.5,x=-364+214*j),dict(t=1,x=-407+214*j)]))
    layers += [
        poly('山坡','ridge',[[-890,78],[-476,110],[-210,172],[86,144],[318,131],[648,173],[900,198],[900,600],[-900,600]]),
        poly('草岸','shore',[[-900,172],[-480,188],[-215,176],[23,198],[437,178],[840,145],[840,560],[-900,560]]),
        shape('dots','野花','tag',-700,0,r=3,points=[[(i*103)%1480,208+(i*i*31)%99] for i in range(43)],opacity=.7),
    ]
    return layers


def prop(model):
    if model=='plane':
        return [poly('机翼','shine',[[-82,-35],[90,-18],[-52,44],[-29,3]]),
                poly('折痕','#85bdd1',[[-52,44],[-29,3],[90,-18]]),
                poly('翼面','star',[[-5,51],[-29,3],[90,-18]]),
                poly('机尾','trim',[[-82,-35],[-18,-30],[-47,-8]])]
    if model=='letter':
        return [round_box('信封','shine',0,0,56,36,5),
                poly('信盖','#a1dce3',[[-54,-33],[0,10],[54,-33]]),circle('封印','trim',0,4,10)]
    if model=='box':
        return [round_box('包裹','trim',0,0,38,35,4),shape('rect','丝带','shine',0,0,w=12,h=70),
                shape('rect','盒盖','body',0,-25,w=86,h=18)]
    if model=='star':
        return [shape('glow','星芒','sunbeam',r=130),poly('星星','trim',[
            [round(math.sin(i*math.pi/5)*(29 if i%2 else 57)),round(-math.cos(i*math.pi/5)*(29 if i%2 else 57))]
            for i in range(10)])]
    return [circle('彩球','trim',0,0,42),circle('高光','shine',-15,-15,10)]


@lru_cache(maxsize=1)
def stock():
    return {l['asset']:l['parts'] for l in read_rows(ROOT/'demo/星灯归航.jsonl')[0]['design']['layers']
            if l.get('asset') in ('scout','lantern')}


def parts(category, model, variant):
    if model=='robot':
        # Leave room for a second robot, the lighthouse, a lamp and the title
        # even in the opening shot (18 + 18 + 20 + 6 + 2 = 64 shapes).
        accents={'推进器光芒','灯面反光','胸章图案','镜面反光','耳机高光','耳机外壳'}
        return [p for p in stock()['scout'] if p['name'] not in accents]
    if model=='lamp':
        return stock()['lantern']
    if category=='scene':
        return setting(model)
    if category=='character':
        return actor(model,variant)
    return prop(model)
