"""Import a local shot table without executing its Python drawing program."""
import ast
import csv
import io
import json
import math
import re
from pathlib import Path

from ..recording import sha
from ..render import digest

FPS = 30
HZ = 48000


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def text(path):
    return path.read_text(encoding='utf-8-sig')


def seconds(value):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError('时间码应为非负秒数')
    return value


def tc(t, sep='.'):
    ms = round(t*1000)
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}{sep}{ms%1000:03}'


def srt(cues):
    return ''.join(f"{i}\n{tc(q['a'],',')} --> {tc(q['b'],',')}\n{q['text']}\n\n"
                   for i,q in enumerate(cues,1))


def shot_code(row):
    """Keep editorial IDs outside route numbers and cache filenames."""
    return row.get('code') or f"{row['n']:03}"


def validate_dubbing(timeline):
    """Return the verified voice metadata. A legacy project has no such track."""
    sound=timeline.get('dubbing')
    if sound is None: return None
    if (not isinstance(sound,dict) or sound.get('rate')!=HZ or sound.get('depth') not in (16,24)
            or type(sound.get('window'))!=int or not 1<=sound['window']<=HZ
            or sound.get('samples')!=round(timeline['total']*HZ)):
        raise ValueError('配音采样率、位深、波形间隔或总长度有误')
    seen=set()
    starts={row['n']:[] for row in timeline['shots']}
    for q in timeline['cues']:
        positions=starts[q['n']]
        if q.get('k')!=len(positions): raise ValueError('镜内配音字幕序号不连续')
        positions.append(q['a'])
    for row in timeline['shots']:
        label=shot_code(row)
        if (not isinstance(label,str) or not re.fullmatch(r'[0-9]{1,5}[A-Za-z]{0,3}',label)
                or label.upper() in seen):
            raise ValueError('配音镜号不规范或重复')
        seen.add(label.upper())
        if any(not row['start']<=at<row['end'] for at in starts[row['n']]):
            raise ValueError(f'第 {label} 镜的配音字幕起点超出镜头范围')
        v=row.get('voice') or {}
        if not isinstance(v,dict): raise ValueError(f'第 {label} 镜缺少配音信息')
        start=round(row['start']*HZ)
        size=round(row['end']*HZ)-start
        block=sound['window']
        peaks=v.get('peaks')
        if (v.get('first')!=start or v.get('samples')!=size or not isinstance(peaks,list)
                or len(peaks)!=(size+block-1)//block or
                any(type(p)!=int or not 0<=p<=128 for p in peaks)):
            raise ValueError(f'第 {label} 镜配音长度或波形有误')
    return sound


def schedule(rows):
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(['镜号','起点','终点','时长（秒）','章节','场景','原生程序','原旁白'])
    for s in rows:
        writer.writerow([shot_code(s),tc(s['start']),tc(s['end']),round(s['end']-s['start'],6),
                         s['group'],s['title'],s['module'],s['text']])
    return out.getvalue()


def read_routes(path):
    """Read the source's literal route map and its incoming dissolve dependencies."""
    imports, routes, dissolves = {}, {}, set()
    tree = ast.parse(text(path))
    for node in tree.body:
        if isinstance(node,ast.ImportFrom) and node.module:
            for item in node.names:
                imports[item.asname or item.name] = (node.module,item.name)
        if not isinstance(node,ast.Assign) or not isinstance(node.targets[0],ast.Name):
            continue
        key = node.targets[0].id
        if key == 'dissolves':
            dissolves = set(ast.literal_eval(node.value))
        if key == 'routes':
            for t in node.value.elts:
                start,end,fn = t.elts
                lo,hi = ast.literal_eval(start),ast.literal_eval(end)
                if type(lo)!=int or type(hi)!=int or not 0<lo<=hi<=99999:
                    raise ValueError('场景中的镜号范围无效')
                module,name = imports.get(fn.id, ('film',fn.id))
                if not module.isidentifier(): raise ValueError('场景模块应在制作工程目录内')
                for n in range(lo,hi+1):
                    if n in routes: raise ValueError(f'镜头 {n} 有重复的场景定义')
                    routes[n] = dict(scene=f'{lo:03}–{hi:03}' if lo!=hi else f'{lo:03}',
                                     module=module+'.py',function=name)
    return routes,dissolves


def validate(rows,cues,total):
    if not rows: raise ValueError('时间线里没有分镜')
    ids=set()
    pos=0
    for s in rows:
        n=s['n']
        if type(n)!=int or not 1<=n<=99999 or n in ids:
            raise ValueError(f'无效或重复的镜号 {n}')
        ids.add(n)
        if abs(seconds(s['start'])-pos)>.00001 or round(seconds(s['end'])*FPS)<=round(pos*FPS):
            raise ValueError(f'镜头 {n} 的时间不连续或不足一帧')
        pos=s['end']
        for key in ('title','text','group','shot','notes'):
            if not isinstance(s[key],str): raise ValueError('分镜文字格式有误')
    if abs(pos-seconds(total))>1/HZ: raise ValueError('总时长与剪辑表不匹配')
    prev=0
    for c in cues:
        # Some subtitles legitimately carry over a cut. Do not truncate them by shot.
        if (c['n'] not in ids or not prev-1e-6<=seconds(c['a'])<seconds(c['b'])<=total+1e-6
                or not isinstance(c['text'],str) or not c['text'].strip()):
            raise ValueError('字幕时间重叠、越界或未关联镜头')
        prev=c['b']


def validate_insert(rows,cues,cut,lead):
    if not rows: raise ValueError('待补片段为空')
    duration=rows[-1]['end']-cut
    if abs(duration*FPS-round(duration*FPS))>1e-6 or abs(cut*FPS-round(cut*FPS))>1e-6:
        raise ValueError('补段和接缝必须精确落在视频帧边界')
    if not 0<=lead<min(cut,duration): raise ValueError('片尾音乐的提前量无效')
    if any(c['a']<cut<c['b'] for c in cues):
        raise ValueError('接缝处有未结束的字幕，请先调整这一条的切点')
    return round(duration*FPS)/FPS


def shift(s,duration):
    return dict(s, start=round(s['start']+duration,9),end=round(s['end']+duration,9),
                subs=[round(t+duration,9) for t in s.get('subs',[])])


def inserted_timeline(base,extra,after,length):
    """Source times remain stable, only published positions move."""
    index=next(i for i,s in enumerate(base['shots']) if s['n']==after)+1
    start=base['shots'][index-1]['end']
    shots=base['shots'][:index]+extra['shots']+[shift(s,length) for s in base['shots'][index:]]
    before=[q for q in base['cues'] if q['a']<start]
    later=[dict(q,a=round(q['a']+length,9),b=round(q['b']+length,9)) for q in base['cues'] if q['a']>=start]
    cues=before+extra['cues']+later
    total=round((base['total']+length)*HZ)/HZ
    validate(shots,cues,total)
    return dict(shots=shots,cues=cues,total=total)


def locate(path):
    """Accept a descriptor or the local team's 制作工程 folder / 时间线.json."""
    path=path.resolve()
    if path.name.lower().endswith('.native.json'):
        spec=read(path)
        if spec.get('format')!='filmset.native/1' or spec.get('adapter')!='skia-film/1':
            raise ValueError('请选择片场原生工程 skia-film/1')
        return path.parent,(path.parent/spec['project']).resolve(),spec
    directory=path.parent if path.name=='时间线.json' else path
    base=directory.parent if directory.name=='制作工程' else directory
    # A specified adapter may add a pre-authored insert and shot-specific proof points.
    for parent in [base,base.parent]:
        choices=[]
        for sidecar in sorted((parent/'原生片场').glob('*.native.json')):
            info=read(sidecar)
            if not isinstance(info,dict) or not isinstance(info.get('project'),str): continue
            target=(sidecar.parent/info['project']).resolve()
            if target==base or (parent==base and target.parent==base): choices.append(sidecar)
        if len(choices)>1: raise ValueError('这里有多个原生工程，请指定要打开的 .native.json 文件')
        if choices: return locate(choices[0])
    return base,base,dict(title=base.name,adapter='skia-film/1')


class Source:
    def __init__(self,path):
        folder,self.root,self.config=locate(path)
        self.folder=folder
        self.title=self.config['title']
        self.engine=self.root/'制作工程'
        self.build=self.root/'.build'
        self.mix=self.build/'mix.m4a'
        self.voice=self.root/'旁白音频.m4a'
        self.score=self.engine/'素材'/'配乐与拟音.flac'
        self.events=self.build/'声音事件.tsv'
        self.metadata=self.engine/'章节.ffmeta'
        self.master=None
        if name:=self.config.get('master'):
            self.master=(self.root/name).resolve()
            if not self.master.is_relative_to((self.root/'成片').resolve()) or self.master.suffix.lower()!='.mp4':
                raise ValueError('审片视频必须位于本工程的成片目录')
        self.base=read(self.engine/'时间线.json')
        validate(self.base['shots'],self.base['cues'],self.base['total'])
        self.dubbing=validate_dubbing(self.base) if self.config.get('dubbing') else None
        if self.config.get('dubbing') and not self.dubbing:
            raise ValueError('配音工程中没有按镜波形，请先导入按镜预剪配音包')
        self.routes,self.dissolves=read_routes(self.engine/'film.py')
        self.original={}
        for s in self.base['shots']:
            n=s['n']
            if n not in self.routes: raise ValueError(f'镜头 {n} 没有对应的绘制程序')
            s.update(self.routes[n],origin=s['start'],extra=False)
            if self.dubbing and s['scene']==f'{n:03}':
                s['scene']=shot_code(s)
            self.original[n]=s
        self.clips={n:self.build/'clips'/f'{n:03}.mp4' for n in self.original}
        self.extra=None
        self.inserted=None
        self.after=self.next_id=None
        self.cut=self.length=self.lead=0
        self.program=None
        self.extra_ids=[]
        if self.config.get('insert'): self._insert(self.config['insert'])
        self.all={s['n']:s for s in (self.inserted or self.base)['shots']}
        self.proofs=self.config.get('proofs',[])
        self.example=self.config.get('example')
        for item in [*self.proofs,*([self.example] if self.example else [])]:
            row=self.original.get(item['n'])
            if not row or seconds(item['at'])>=row['end']-row['start']:
                raise ValueError('样片或示例批注的时间超出镜头范围')
        if self.example:
            seed=(self.folder/self.example['file']).resolve()
            if seed.parent!=self.folder or seed.suffix!='.py' or not seed.is_file():
                raise ValueError('示例绘图必须是描述文件同目录下的 Python 文件')
        self.source_files=[self.engine/'时间线.json',*sorted(self.engine.glob('*.py'))]
        # Copy only drawing assets, never a neighbouring video or build folder.
        self.source_files.extend(sorted(p for p in (self.engine/'素材').rglob('*')
                                        if p.is_file() and p.suffix.lower() in ('.png','.jpg','.npy','.svg','.ttf','.otf','.json')))
        check=[*self.source_files,self.mix,*self.clips.values()]
        check.extend(p for p in (self.metadata,self.events) if p.is_file())
        if self.dubbing:
            check.append(self.voice)
            if self.score.is_file(): check.append(self.score)
        if self.master: check.append(self.master)
        if self.program: check.extend([self.voice,self.score,self.extra_voice,self.program,self.extra_script])
        for p in check:
            if not p.is_file(): raise ValueError(f'缺少原生工程文件 {p.name}')
        self.hashes={p:sha(p) for p in check}
        self.stamps={p:(p.stat().st_mtime_ns,p.stat().st_size) for p in check}
        self.identity=digest([self.config,[(p.name,h) for p,h in self.hashes.items()]])

    def check_inputs(self):
        for p,(mtime,size) in self.stamps.items():
            info=p.stat()
            if (info.st_mtime_ns,info.st_size)!=(mtime,size) and sha(p)!=self.hashes[p]:
                raise ValueError(f'工程文件 {p.name} 已变动，请重新打开工程，原有版本已保留')

    def _insert(self,config):
        self.after=config['after']
        try: i=list(self.original).index(self.after)
        except ValueError: raise ValueError('找不到补段位置') from None
        if i+1>=len(self.original): raise ValueError('补段后需有一个衔接镜头')
        self.next_id=list(self.original)[i+1]
        point=self.original[self.after]
        self.cut=point['end']
        self.lead=seconds(config.get('scoreLead',0))
        self.program=(self.folder/config['program']).resolve()
        source=(self.folder/config['source']).resolve()
        self.extra_voice=source/'旁白音频.m4a'
        self.extra_script=source/'分镜.jsonl'
        data=[json.loads(line) for line in text(self.extra_script).splitlines() if line.strip()]
        times=config['cues']
        if len(times)!=len(data) or not data: raise ValueError('补段镜头与字幕组数不符')
        self.extra_ids=[int(r['unitId']) for r in data]
        self.extra=dict(shots=[],cues=[])
        pos=self.cut
        for j,(row,phrases) in enumerate(zip(data,times)):
            n=self.extra_ids[j]
            end=round(pos+seconds(row['duration']),9)
            starts=[round(pos+seconds(at),9) for at,_ in phrases]
            if not starts or starts[0]<pos or starts[-1]>=end: raise ValueError('补段字幕起点有误')
            tail=seconds(config.get('tail',0)) if j==len(data)-1 else 0
            for k,((_,words),a,b) in enumerate(zip(phrases,starts,starts[1:]+[round(end-tail,9)])):
                self.extra['cues'].append(dict(n=n,k=k,text=words,a=a,b=b))
            self.extra['shots'].append(dict(n=n,start=pos,end=end,origin=pos,extra=True,
                title=row['title'],text=row['spoken'],shot=row['composition'],notes=row['motion'],
                subs=starts,part=point['part'],chap=point['chap'],group=point['group'],
                scene=f'{self.extra_ids[0]:03}–{self.extra_ids[-1]:03}',module=self.program.name,function='draw'))
            pos=end
        self.length=validate_insert(self.extra['shots'],self.base['cues'],self.cut,self.lead)
        self.inserted=inserted_timeline(self.base,self.extra,self.after,self.length)

    def timeline(self,attached):
        if isinstance(attached,dict):
            edit=attached
            if edit.get('takes') or edit.get('pauses'):
                from . import retime
                if edit['attached'] or not self.dubbing:
                    raise ValueError('局部重配需要有独立旁白的按镜配音工程')
                # Cache immutable clocks, not waveforms or edited program code.
                key=digest(retime.voice_key(edit))
                if not hasattr(self,'_clocks'): self._clocks={}
                table=self._clocks.get(key)
                if table is not None:return table
                table=retime.project(self.base,edit.get('takes',{}),edit.get('pauses'))
                if len(self._clocks)>=8:self._clocks.pop(next(iter(self._clocks),None),None)
                return self._clocks.setdefault(key,table)
            attached=edit['attached']
        if attached and not self.inserted: raise ValueError('本项目没有待补片段')
        return self.inserted if attached else self.base

    def function_source(self,n):
        """Describe local helper signatures without importing the drawing program."""
        s=self.all[n]
        src=text(self.program if s['extra'] else self.engine/s['module'])
        tree=ast.parse(src)
        for fn in tree.body:
            if isinstance(fn,ast.FunctionDef) and fn.name==s['function']:
                calls={node.func.id for node in ast.walk(fn)
                       if isinstance(node,ast.Call) and isinstance(node.func,ast.Name)}
                hints=[f'# 场景辅助函数 {f.name}({ast.unparse(f.args)})' for f in tree.body
                       if isinstance(f,ast.FunctionDef) and f.name in calls
                       and f is not fn and not f.name.startswith('_') and f.name not in ('original','draw')]
                return '\n'.join([*hints,ast.get_source_segment(src,fn)])
        return ''
