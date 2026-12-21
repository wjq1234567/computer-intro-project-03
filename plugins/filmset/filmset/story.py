"""Screenplay -> editable shot plan -> independent, validated storyboard rows."""
import math
import re

from . import motion, palette, storyart
from .project import validate
from .render import digest

EXAMPLE = '风的来信'
ACTIONS = {'stay':'停留', 'right':'向右移动', 'left':'向左移动', 'up':'上升', 'down':'下降',
           'send':'送出道具', 'fly':'跟随道具', 'receive':'接住道具', 'meet':'靠近对方'}
SIZES = {'wide':'远景', 'medium':'中景', 'close':'近景'}
MAX_SHOTS = 60
MAX_TEXT = 6000
MAX_NAMES = 40
PLACES = {'海边山坡':'coast','山坡':'coast','山顶':'wood','森林':'wood','树林':'wood','山谷':'wood','公园':'wood',
          '海湾灯塔':'beacon','灯塔':'beacon','海滩':'coast','海边':'coast','湖边':'coast','港口':'coast',
          '海湾':'coast','湖畔':'coast','校园':'city','车站':'city','车水马龙':'city','街道':'city',
          '城市':'city','街头':'city','教室':'room','窗边':'room','家里':'room','卧室':'room','房间':'room','小屋':'room'}
PROPS = {'纸飞机':'plane','飞机':'plane','明信片':'letter','信封':'letter','信件':'letter','一封信':'letter',
         '星灯':'lamp','灯笼':'lamp','提灯':'lamp','彩球':'ball','气球':'ball','皮球':'ball','足球':'ball',
         '箱子':'box','包裹':'box','礼物':'box','星星':'star','星光':'star'}
ANIMALS = {'小猫':'cat','猫咪':'cat','橘猫':'cat','小兔子':'rabbit','小兔':'rabbit','兔子':'rabbit',
           '白兔':'rabbit','机器人':'robot','小巡':'robot','女孩':'traveler','男孩':'traveler','少年':'traveler','少女':'traveler'}
HEADINGS = {'角色':'character','人物':'character','主角':'character','道具':'prop','场景':'scene','地点':'scene'}
FIELDS = ('place','lead','other','prop')
TYPES = ('scene','character','character','prop')


def line(value, length, label, empty=False):
    if not isinstance(value,str) or len(value.strip())>length or (not empty and not value.strip()):
        raise ValueError(f'{label}需要{0 if empty else 1} 到 {length} 字')
    return ' '.join(value.split())


def clean_source(text):
    if isinstance(text,str): text=text.lstrip('\ufeff').replace('\r\n','\n').replace('\r','\n')
    if not isinstance(text,str) or not text.strip() or len(text)>MAX_TEXT:
        raise ValueError(f'请填写 1 到 {MAX_TEXT} 字的剧本')
    return text.strip()


def duration(text):
    return round(max(2.4, .9 + .216*len(text) + .12*len(re.findall(r'[，：。！？、]',text))),1)


def sentences(text):
    """Retain punctuation and all dialogue, including sentences longer than the TTS limit."""
    for chunk in re.findall(r'.+?(?:[。！？!?]+[”’」』）"]*|[.](?=\s|$)|$)',text):
        chunk=chunk.strip()
        while len(chunk)>60:
            cut=max([i+1 for i,v in enumerate(chunk[:60]) if v in '，,；;、： ' and i>=20] or [60])
            yield chunk[:cut].strip()
            chunk=chunk[cut:].strip()
        if chunk: yield chunk


def guess(category, hint):
    if category=='character':
        if '猫' in hint: return 'cat'
        if '兔' in hint: return 'rabbit'
        return next((m for k,m in ANIMALS.items() if k in hint),'traveler')
    table,default=(PLACES,'coast') if category=='scene' else (PROPS,'box')
    return next((m for k,m in table.items() if k in hint),default)


def action_for(text, has_prop, pair):
    if has_prop:
        if re.search('接住|接过|收到|捡起|捡到|抱住|取下|落在|落入',text): return 'receive'
        if re.search('抛|扔|放飞|送出|甩出|扔出|传给|递给|寄出|松开',text): return 'send'
        if re.search('飞向|掠过|越过|飘过|划过|飞过|飞往|穿过|飞走',text): return 'fly'
    if pair and re.search('迎|会合|相遇|靠近|走向',text): return 'meet'
    if re.search('向左|往左|折返|返回|回头',text): return 'left'
    if re.search('跳起|升起|上升|跃起|飞起|飞上',text): return 'up'
    if re.search('落下|下落|下降|降落|落地',text): return 'down'
    if re.search('向右|往右|跑|向前|走向|走到|走进|来到|奔向|出发|前行|追赶|飞向',text): return 'right'
    return 'stay'


def analyze(text):
    text=clean_source(text)
    title=''
    cast={}
    beats=[]
    place=lead=prop=''
    explicit_place=False

    def add(name,kind,hint=''):
        name=line(name,24,'元素名称')
        if name in cast and cast[name]['category']!=kind:
            raise ValueError('角色、道具和地点请使用不同名称：'+name)
        if name not in cast:
            cast[name]=dict(name=name,category=kind,model=guess(kind,hint or name))
        return name

    def mentions(kind,s):
        return sorted((n for n,c in cast.items() if c['category']==kind and n in s),key=s.index)

    for raw in text.splitlines():
        raw=raw.strip()
        if not raw: continue
        h=re.fullmatch(r'(?:《(.+)》|#\s+(.+)|(?:剧名|标题|片名)\s*[:：]\s*(.+))',raw)
        if h and not beats:
            title=next(g for g in h.groups() if g).strip()
            continue
        h=re.fullmatch(r'(?:【(.+?)】|\[(.+?)\]|##\s+(.+)|(?:第[零一二三四五六七八九十\d]+[场幕])\s*[:： ]\s*(.+))',raw)
        if h:
            place=add(re.sub('^(场景|地点)[:： ]+','',next(g for g in h.groups() if g)),'scene')
            explicit_place=True
            continue
        speaker=''
        prefix=re.fullmatch(r'([^:：，。！？]{1,12})[:：]\s*(.+)',raw)
        if prefix:
            tag,content=prefix[1].strip(),prefix[2]
            if tag in HEADINGS:
                kind=HEADINGS[tag]
                for label in re.split(r'[、,，;；]',content):
                    if not label.strip(): continue
                    name=add(re.split(r'[（(]',label)[0],kind,label)
                    if kind=='scene': place,explicit_place=name,True
                continue
            if tag not in ('旁白','独白','画外音','叙述','动作','镜头','对白') and not tag.endswith(('说','道','问','喊','写着','个字')):
                speaker=add(re.split('[（(]',tag)[0],'character',tag)
            if speaker or tag in ('旁白','独白','画外音','叙述','动作','镜头','对白'):
                raw=content
        for s in sentences(raw):
            if not explicit_place:
                found=next((k for k in PLACES if k in s),None)
                if found: place=add(found,'scene')
            if not place: place=add('海边山坡','scene')
            # Register named protagonists before looking for generic animal descriptions.
            for name in re.findall(r'(?:小|阿|老)[\u4e00-\u9fff](?=在|向|拿|把|从|对|走|跑|抬|望|看|说|和|与|带|捡|接|笑|飞|停|正|来|迎|放|送|捧|等|，|。)',s):
                if name not in ('小屋','小路','小时','小心','小手','小船','小镇','小山','小河','小岛') and not any(name in n for n in cast):
                    add(name,'character',s if not mentions('character',s) else name)
            if not mentions('character',s):
                for n in ANIMALS:
                    if n in s:
                        add(n,'character')
                        break
            if not mentions('prop',s):
                obj=next((k for k in PROPS if k in s),None)
                if obj: add(obj,'prop')
            people=mentions('character',s)
            if speaker: people=[speaker]+[n for n in people if n!=speaker]
            items=mentions('prop',s)
            if items: prop=items[0]
            if not prop:
                declared=[n for n,v in cast.items() if v['category']=='prop']
                if len(declared)==1: prop=declared[0]
            action=action_for(s,bool(prop),len(people)>1)
            if people: lead=people[0]
            elif not lead:
                lead=next((n for n,c in cast.items() if c['category']=='character'),'')
            focus='' if action=='fly' and not people else lead
            other=people[1] if len(people)>1 else ''
            obj=prop if items or action in ('receive','send','fly') or (beats and beats[-1]['prop'] and
                beats[-1]['action'] not in ('fly','send') and beats[-1]['lead']==focus) else ''
            if not beats and not obj: obj=prop
            same=bool(beats and beats[-1]['place']==place)
            size='wide' if not same or other else 'close' if action=='receive' else 'medium'
            subject=focus or obj or place
            headline=(subject+' · '+ACTIONS[action])[:24] if action!='stay' else re.split(r'[，。！？、：]',s)[0][:18] or subject
            beats.append(dict(title=headline,spoken=s,place=place,lead=focus,other=other,prop=obj,
                              action=action,size=size,duration=duration(s)))
    return check(dict(title=title or (beats[0]['title'] if beats else '未命名故事'),cast=list(cast.values()),shots=beats))


def check(plan):
    if not isinstance(plan,dict): raise ValueError('缺少拆镜方案')
    title=line(plan.get('title'),32,'片名')
    rows,cast=plan.get('shots'),plan.get('cast')
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_SHOTS:
        raise ValueError(f'需要 1 到 {MAX_SHOTS} 镜。请检查是否有正文，长剧本可按章节拆分。')
    if not isinstance(cast,list) or len(cast)>MAX_NAMES: raise ValueError(f'每份剧本最多 {MAX_NAMES} 个元素')
    by_name={}
    for entry in cast:
        if not isinstance(entry,dict): raise ValueError('元素定义无效')
        name=line(entry.get('name'),24,'元素名')
        cat,model=entry.get('category'),entry.get('model')
        if name in by_name: raise ValueError('元素重名：'+name)
        if not isinstance(cat,str) or not isinstance(model,str) or model not in storyart.MODELS.get(cat,{}):
            raise ValueError(name+' 的造型无效')
        by_name[name]=dict(name=name,category=cat,model=model)
    result=[]
    for i,row in enumerate(rows,1):
        if not isinstance(row,dict): raise ValueError('无效的镜头')
        label=f'第 {i} 镜'
        out=dict(title=line(row.get('title'),24,label+'标题'),spoken=line(row.get('spoken'),60,label+'旁白'))
        for field,kind in zip(FIELDS,TYPES):
            name=out[field]=line(row.get(field,''),24,label+'元素',True)
            if (name or field=='place') and by_name.get(name,{}).get('category')!=kind:
                raise ValueError(label+'缺少对应的'+motion.CATEGORIES[kind]+'：'+name)
        if out['other'] and (not out['lead'] or out['other']==out['lead']):
            raise ValueError(label+'请先选主角，另外一名角色不能重复')
        for field,options in [('action',ACTIONS),('size',SIZES)]:
            value=row.get(field)
            if not isinstance(value,str) or value not in options: raise ValueError(label+'的景别或动作无效')
            out[field]=value
        if out['action'] in ('send','fly','receive') and not out['prop']:
            raise ValueError(label+'的动作需要道具')
        if out['action']=='meet' and not out['other']: raise ValueError(label+'的靠近动作需要两名角色')
        n=row.get('duration')
        if type(n) not in (int,float) or not 1<=n<=60 or round(n,1)!=n:
            raise ValueError(label+'时长应为 1 到 60 秒，保留一位小数')
        out['duration']=float(n)
        result.append(out)
    return dict(title=title,cast=list(by_name.values()),shots=result)


def compose(plan, style):
    """Resolve the cut in order. Every plan edit recomputes subsequent starting poses."""
    if not isinstance(style,str) or style not in palette.PRESETS: raise ValueError('未知全片风格')
    plan=check(plan)
    assets={}
    for i,c in enumerate(plan['cast']):
        name,cat=c['name'],c['category']
        assets[name]=dict(type='group',asset='story-'+digest([cat,name]),category=cat,name=name,
                          parts=storyart.parts(cat,c['model'],i))
    result,links=[],[]
    previous={}
    last_place=None
    for i,b in enumerate(plan['shots']):
        place,hero,other,obj=(b[f] for f in FIELDS)
        action,size=b['action'],b['size']
        here=place==last_place
        layers=[]
        ending={}
        carried=[]

        def move(name,start,end,via=None):
            if here and name in previous:
                start=previous[name]
                if name!=place: carried.append(name)
            start,end=tuple(start),tuple(end)
            keys=[]
            for t,pose in ([via] if via else [])+[(1,end)]:
                keys.append(dict(t=t,x=pose[0],y=pose[1],scale=pose[2],angle=pose[3]))
            layers.append(assets[name] | dict(x=start[0],y=start[1],scale=start[2],angle=start[3],keys=keys))
            ending[name]=end

        zoom={'wide':1,'medium':1.055,'close':1.13}[size]
        move(place,(640,360,1,0),(round(640-110*(zoom-1)),360,zoom,0))
        factor={'wide':.84,'medium':1.04,'close':1.28}[size]
        receive=action=='receive'
        x=866 if receive else 386 if action=='send' or other else 462
        y=round(521-118*factor)
        if here and hero in previous and action not in ('send','receive','meet'):
            x=previous[hero][0]
        if hero:
            begin=(x,y,factor,0)
            if action=='right':
                begin=(192,y,factor,0)
                x=min(993,x+289)
            elif action=='left':
                begin=(1038,y,factor,0)
                x=max(246,x-196)
            elif action=='up': y-=97
            elif action=='down': begin=(x,y-99,factor,0)
            elif action=='meet':
                begin=(218,y,factor,0)
                x=484
            elif not here and not receive:
                begin=(x-59,y+3,factor,0)
            actual=previous.get(hero,begin) if here else begin
            via=(.5,(round((actual[0]+x)/2),round((actual[1]+y)/2)-10,round((actual[2]+factor)/2,3),3 if receive else -3))
            move(hero,begin,(x,y,factor,0),via)
        if other:
            opposite=326 if x>700 else 888
            move(other,(220 if x>700 else 1012,y,factor,0),(786 if action=='meet' else opposite,y,factor,0))
        if obj:
            rest=(round(x+99*factor),round(y+34*factor),round(.74*factor,3),-8)
            start=end=rest
            via=None
            following=plan['shots'][i+1] if i+1<len(plan['shots']) else None
            continues=following and following['place']==place and following['prop']==obj
            if action=='send':
                end=(1140,165,.69,-12) if not other else (790,y+20,.7,0)
                via=(.46,(736,199,.86,-23))
                if continues and following['action'] in ('fly','receive'):
                    end=(607,221,.78,-17)
                    via=(.46,(559,288,.86,-23))
            elif action=='fly':
                start=(91,176,.69,-12)
                origin=previous[obj][0] if here and obj in previous else start[0]
                finish=694 if continues and following['action']=='receive' else min(1150,max(694,origin+385))
                end=(finish,254,.88,-4)
                via=(.49,(round(origin+(finish-origin)*.565),145,1.02,-10))
            elif receive:
                start=(120,161,.73,-10)
                end=(round(x-112*factor),round(y+48*factor),round(.73*factor,3),12)
                begin=previous.get(obj,start) if here else start
                via=(.58,(round(begin[0]+.4*(end[0]-begin[0])),round((begin[1]+end[1])/2)+14,.91,18))
            elif not hero:
                start=(417,292,.85,0)
                end=(270 if action=='left' else 774,178 if action=='up' else 372 if action=='down' else 284,1,2)
            move(obj,start,end,via)
        if i==0:
            # The opening title belongs to the film, subsequent shots carry only the spoken subtitles.
            w=min(54,math.floor(540/len(plan['title'])))
            layers.extend([
                storyart.shape('text','片名','heading',87+round(w*len(plan['title'])/2),112,
                               text=plan['title'],size=w,opacity=0,keys=[dict(t=.18,opacity=1)]),
                storyart.shape('line','片名装饰线','tag',90,165,width=4,points=[[0,0],[77,0]],
                               draw=0,keys=[dict(t=.34,draw=1)])])
        names='、'.join(n for n in [hero,other,obj] if n) or '空镜'
        continuity='开场建立环境' if not i else '同场景继续' if here else '切换到'+place
        if carried: continuity+='，承接'+'、'.join(carried)+'的上一镜落点'
        if not here and obj and obj in previous and action in ('fly','receive'):
            continuity+='，'+obj+'从左侧入画，保持向右的飞行方向'
        move_note=continuity+'。'+(obj if action=='fly' else hero or obj or place)+' · '+ACTIONS[action]+'。'
        if obj:
            start=next(l for l in layers if l.get('name')==obj)
            move_note+=f" {obj}从 ({start['x']}, {start['y']}) 到 ({ending[obj][0]}, {ending[obj][1]})。"
        desc=SIZES[size]+'，'+place+'。'+names+'。'
        note='核对'+(obj or hero or place)+'的位置、字幕及切镜时的方向。'
        design=dict(background='sky',bottom='horizon',layers=layers)
        try:
            shot=validate(dict(scene='custom',effect='animate',chapter=place,title=b['title'],spoken=b['spoken'],
                               duration=b['duration'],composition=desc,motion=move_note,notes=note,design=design))
        except ValueError as exc:
            raise ValueError(f'第 {i+1} 镜 · {exc}') from exc
        result.append(dict(unitId=f'story-{i+1:03}',**shot))
        links.append(continuity)
        previous,last_place=ending,place
    return dict(plan=plan,style=style,shots=result,links=links,seconds=round(sum(s['duration'] for s in result),1))
