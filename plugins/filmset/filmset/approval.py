"""Frame-indexed, still-only adaptation reviews. Kept separate from timed voice projects."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from threading import Lock
from uuid import uuid4

from .project import Conflict
from .render import tool, FLAGS
from . import wardrobe

FORMAT='filmset.review/1'
AREAS={'shots':'分镜稿','cast':'角色形象','palette':'配色'}
COLORS=('dark','deep','mid','water','pool','light','hair','shade','skin','dress','fish','belly')
MODELS={'lady':('flower','pin','ribbon'), 'whale':('fork','fan','spray'), 'whaleGirl':('bow','fin','pin'),
        'custom':('normal','mirror')}
POSES=('stand','rest','flip','tube','bend','bendRight','tuck','arms','point','salute','seat','hold','umbrella',
       'run','right','float','climb','kneel','reach')
TEXT_FIELDS=('title','composition','motion','adapt','keep')
CUTS=('开场','切镜','连续','变形')


def number(v,lo,hi):
    if type(v) is not int or not lo<=v<=hi:
        raise ValueError(f'请输入 {lo} 至 {hi} 之间的整数')
    return v


def label(v,n=400,optional=False):
    if not isinstance(v,str) or len(v)>n or (not optional and not v.strip()):
        raise ValueError(f'请检查文字内容，最多 {n} 字')
    return v


def validate_colors(colors):
    if not isinstance(colors,dict) or set(colors)!=set(COLORS):
        raise ValueError('色板缺少颜色')
    if not all(re.fullmatch(r'#[a-fA-F0-9]{6}',label(v,7)) for v in colors.values()):
        raise ValueError('请使用六位十六进制颜色')


def validate_role(item):
    if not isinstance(item,dict) or item.get('detail') not in MODELS.get(label(item.get('model'),30),()):
        raise ValueError('角色造型与细节不匹配')
    label(item.get('name'),40)
    label(item.get('notes'),500,True)
    number(item.get('scale'),60,155)
    if item['model']=='custom' or 'art' in item:
        wardrobe.validate_art(item.get('art'))


def validate_shot(row,cast):
    if row['cut'] not in CUTS: raise ValueError('未知的镜头衔接方式')
    for key in TEXT_FIELDS: label(row.get(key),64 if key=='title' else 400)
    label(row.get('note',''),500,True)
    if type(row.get('flag',False)) is not bool: raise ValueError('标记无效')
    number(row.get('ref'),row['start'],row['end']-1)
    if not isinstance(row.get('roles'),dict) or not set(row['roles'])<=set(cast):
        raise ValueError('角色不在本项目中')
    targets=wardrobe.placements(row)
    positions=[]
    for code,p in row['roles'].items():
        if not isinstance(p,dict): raise ValueError('无效的角色位置')
        positions.append(p)
        if 'target' in p or 'copies' in p:
            match=targets.pop(p.get('target'),None)
            if (not match or not cast[code].get('added') or not isinstance(p.get('copies'),list)
                    or len(p['copies'])!=len(match['copies'])):
                raise ValueError('请检查原片配角和替换数量')
            positions.extend(p['copies'])
    for p in positions:
        if not isinstance(p,dict) or p.get('pose') not in POSES:
            raise ValueError('请选择角色姿势')
        number(p.get('x'),-400,1200)
        number(p.get('y'),-265,795)
        number(p.get('size'),10,900)
        number(p.get('turn'),-180,180)


def validate(doc):
    if doc['format']!=FORMAT: raise ValueError('不支持的审稿格式')
    src=doc['source']
    number(src['fps'],1,120)
    number(src['frames'],1,1_000_000)
    validate_colors(doc['palette'])
    if len(doc['sourceColors'])!=6 or not all(re.fullmatch(r'#[a-fA-F0-9]{6}',c) for c in doc['sourceColors']):
        raise ValueError('原片取色无效')
    if not 1<=len(doc['cast'])<=12: raise ValueError('需要角色表')
    for key,role in doc['cast'].items():
        if not re.fullmatch('[a-z][a-z0-9_]{0,29}',key): raise ValueError('角色编号无效')
        validate_role(role)
        number(role['ref'],0,src['frames']-1)
    boundary=0
    seen=set()
    for s in doc['shots']:
        if not re.fullmatch('[A-Za-z0-9_-]{1,48}',s['unitId']) or s['unitId'] in seen:
            raise ValueError('分镜编号无效或重复')
        seen.add(s['unitId'])
        if s['start']!=boundary: raise ValueError('分镜时间不连续')
        boundary=number(s['end'],boundary+1,src['frames'])
        for prop in s['props']:
            if not 4<=len(prop)<=5 or not re.fullmatch('[a-zA-Z]+',prop[0]):
                raise ValueError('道具无效')
            for value in prop[1:]: number(value,-2000,2000)
        validate_shot(s,doc['cast'])
    if boundary!=src['frames']: raise ValueError('分镜没有覆盖全部画面')
    return doc


def fingerprint(path):
    result=sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): result.update(block)
    return result.hexdigest()


def load_plan(file):
    """Only accept a sibling video with the same content, even when opened by drag and drop."""
    if file.suffix.lower()=='.mp4':
        key=fingerprint(file)
        matches=[p for p in file.parent.glob('*.review.json')
                 if json.loads(p.read_text(encoding='utf-8-sig'))['source']['sha256']==key]
        if len(matches)!=1: raise ValueError('请指定与视频匹配的 .review.json 分镜确认稿')
        plan=matches[0]
    else:
        plan=file
    data=validate(json.loads(plan.read_text(encoding='utf-8-sig')))
    name=data['source']['file']
    if not name or Path(name).name!=name or Path(name).suffix.lower()!='.mp4':
        raise ValueError('请使用与确认稿同目录的 MP4')
    video=plan.with_name(name)
    if not video.is_file() or video.resolve().parent!=plan.resolve().parent or fingerprint(video)!=data['source']['sha256']:
        raise ValueError('视频文件与分镜对应的原片不一致，请检查文件名和内容')
    return data,video


def tc(frame,fps):
    sec,f=divmod(frame,fps)
    return f'{sec//60:02}:{sec%60:02}:{f:02}'


def markdown(doc):
    src=doc['source']
    fps=src['fps']
    status=doc.get('approved',{})
    lines=['# '+doc['title']+' · 同人改编分镜稿','',doc['credit'],'',
           f"画面 {src['width']} × {src['height']}，{fps} fps，共 {src['frames']:,} 帧，{len(doc['shots'])} 条记录。",
           '时间码按分、秒、帧书写。帧号从零开始，区间含起点、不含终点。连续动作和图形变化单列，不等同于硬切。','',
           ' / '.join(n+('已确认' if status.get(k) else '待确认') for k,n in AREAS.items()),'','## 角色与配色','']
    for key,c in doc['cast'].items():
        count=sum(key in s['roles'] for s in doc['shots'])
        lines.extend([f"- {c['source']} → **{c['name']}**，出场 {count} 条，比例 {c['scale']}%。{c['notes']}"])
    lines+=['','| 元素 | 原片取样 | 提案 |','|---|---|---|']
    for i,name in enumerate(('暗场','深影','中景','水面','亮面','高光','主发色','发梢','肤色','裙装','鲸蓝','腹白')):
        raw=doc['sourceColors'][i] if i<6 else '—'
        lines.append(f"|{name}|{raw}|{doc['palette'][COLORS[i]]}|")
    section=''
    for s in doc['shots']:
        if s['section']!=section:
            section=s['section']
            lines+=['','## '+section,'','| 镜号 · 衔接 | 起止时间码 · 样帧 | 构图与动作 | 出场与换角 | 保留元素 |',
                    '|---|---|---|---|---|']
        names='、'.join(doc['cast'][r]['name']+(' × '+str(1+len(p['copies'])) if p.get('copies') else '')
                        for r,p in s['roles'].items()) or '无主角'
        swaps='、'.join(wardrobe.ANIMALS[p['target']]+' → '+doc['cast'][r]['name']
                        for r,p in s['roles'].items() if 'target' in p)
        keep=s['keep'] if not swaps else '原片含'+s['keep']+'。换角以此为准　'+swaps
        notes=('　批注　'+s['note']) if s.get('note') else ''
        fields=[s['unitId']+' · '+s['cut']+(' ★' if s.get('flag') else ''),
                tc(s['start'],fps)+' – '+tc(s['end'],fps)+' · F'+str(s['ref']),
                '**'+s['title']+'**　'+s['composition']+s['motion'],names+'　'+s['adapt']+notes,keep]
        lines.append('| '+' | '.join(v.replace('|',r'\|').replace('\n',' ') for v in fields)+' |')
    return '\n'.join(lines)+'\n'


class Approval:
    """One versioned document per source and baseline, without a render or release path."""
    def __init__(self,work,data,video):
        self.work,self.video=work,video
        self.lock=Lock()
        self.images=Lock()
        self.wardrobe=wardrobe.Wardrobe(video)
        self.path=work/'review.json'
        self.cache=work/'references'
        self.cache.mkdir(parents=True,exist_ok=True)
        if self.path.exists():
            self.state=validate(json.loads(self.path.read_text(encoding='utf8')))
        else:
            self.state=deepcopy(data)
            self.state.update(rev=0,approved={k:None for k in AREAS})
            self.persist(self.state)

    def persist(self,doc):
        tmp=self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf8')
        tmp.replace(self.path)

    def change(self,d):
        with self.lock:
            if d.get('rev')!=self.state['rev']: raise Conflict('内容已在其他页面更新，请刷新后再修改。')
            doc=deepcopy(self.state)
            area=d.get('area')
            action=d.get('action')
            if area not in AREAS: raise ValueError('请选择一个确认项')
            if action in ('confirm','reopen'):
                if area=='shots' and action=='confirm' and any(s.get('flag') for s in doc['shots']):
                    raise ValueError('还有标为「待改」的镜头，请先核对并取消标记。')
                doc['approved'][area]=datetime.now(timezone.utc).isoformat() if action=='confirm' else None
            elif area=='cast' and action in ('assign','add','remove'):
                self.wardrobe.apply(doc,d)
                validate(doc)
            elif action=='edit':
                patch=d.get('patch')
                if not isinstance(patch,dict) or not patch: raise ValueError('没有可保存的修改')
                if area=='cast':
                    role=doc['cast'].get(d.get('id'))
                    if not role or not set(patch)<={'name','model','scale','detail','notes'}:
                        raise ValueError('角色字段无效')
                    role.update(patch)
                    validate_role(role)
                elif area=='palette':
                    doc['palette'].update(patch)
                    validate_colors(doc['palette'])
                else:
                    i=next((i for i,s in enumerate(doc['shots']) if s['unitId']==d.get('id')),None)
                    if i is None or not set(patch)<={*TEXT_FIELDS,'roles','note','flag','ref','start','cut'}:
                        raise ValueError('镜头字段无效')
                    row=doc['shots'][i]
                    if 'start' in patch:
                        prev=doc['shots'][i-1] if i else None
                        start=number(patch['start'],prev['ref']+1 if prev else 0,row['end']-1 if prev else 0)
                        if prev: prev['end']=start
                    row.update(patch)
                    validate_shot(row,doc['cast'])
                if doc[area]==self.state[area]: return self.state
                doc['approved'][area]=None
            else:
                raise ValueError('仅支持编辑和确认')
            doc['rev']+=1
            self.persist(doc)
            self.state=doc
            return doc

    def still(self,n):
        src=self.state['source']
        number(n,0,src['frames']-1)
        file=self.cache/f'{n}.jpg'
        with self.images:
            if not file.is_file():
                self.extract([n])
        return file

    def prepare(self):
        wanted={s['ref'] for s in self.state['shots']} | {v['ref'] for v in self.state['cast'].values()}
        missing=sorted(n for n in wanted if not (self.cache/f'{n}.jpg').exists())
        for i in range(0,len(missing),256): self.extract(missing[i:i+256])

    def extract(self,indices):
        # Frame numbers rather than rounded seconds. The only output is still JPEGs.
        ff=tool()
        if not ff: raise ValueError('提取原片参考帧需要 FFmpeg')
        prefix=uuid4().hex
        args=[ff,'-nostdin','-v','error']
        fps=self.state['source']['fps']
        if len(indices)==1:
            # Seek to the preceding frame boundary, then decode to the requested frame.
            args+=['-ss',f'{max(0,(indices[0]-.25)/fps):.8f}']
        args+=['-i',str(self.video),'-an','-sn','-dn']
        if len(indices)>1:
            # Bound expression depth for long shot lists.
            terms=[f'eq(n\\,{n})' for n in indices]
            blocks=['('+'+'.join(terms[i:i+16])+')' for i in range(0,len(terms),16)]
            args+=['-vf','select='+'+'.join(blocks)]
        args+=['-frames:v',str(len(indices)),'-fps_mode','passthrough','-q:v','2',
               '-threads','2',str(self.cache/(prefix+'-%05d.jpg'))]
        try:
            result=subprocess.run(args,timeout=120,capture_output=True,creationflags=FLAGS)
            files=sorted(self.cache.glob(prefix+'-*.jpg'))
            if result.returncode or len(files)!=len(indices):
                raise ValueError('未能读取指定的原片帧，请检查片源和帧号。')
            for n,file in zip(indices,files):
                file.replace(self.cache/f'{n}.jpg')
        except subprocess.TimeoutExpired as ex:
            raise ValueError('原片解码超时') from ex
        finally:
            for f in self.cache.glob(prefix+'-*.jpg'): f.unlink(missing_ok=True)
