"""One project, one writer. User changes are events; media are immutable by content."""
import json
import os
import re
import threading
from datetime import datetime,timezone
from uuid import uuid4

from .art import SCENES,STYLES
from .render import ROOT,digest,movie,poster,segments,ticks,tool,FPS
from . import motion,palette,rework,narration

FIELDS={'title':24,'chapter':24,'labelA':16,'labelB':16,'spoken':60,
        'composition':500,'motion':300,'notes':300}
EFFECTS={'animate':'场景动画','still':'静帧停留','fade':'淡入定格'}
ART_ID=digest((ROOT/'filmset/art.py').read_text(encoding='utf8'))
MOTION_ID=digest((ROOT/'filmset/motion.py').read_text(encoding='utf8'))
ALL_SCENES=SCENES | {'custom':'自定义图层'}
VIDEO_ID=digest([(ROOT/f'filmset/{f}').read_text(encoding='utf8') for f in ['render.py','narration.py']])

def read_rows(path):
    with path.open(encoding='utf-8-sig') as f:
        return [json.loads(line) for line in f if line.strip()]

def validate(row,*,recorded=False):
    if not isinstance(row,dict): raise ValueError('缺少分镜数据')
    result={}
    for field,limit in FIELDS.items():
        if recorded and field=='spoken': limit=120
        v=row.get(field,'')
        if not isinstance(v,str) or len(v.strip())>limit: raise ValueError(f'{field} 最多 {limit} 字')
        if field in ('title','spoken','chapter') and not v.strip(): raise ValueError('标题、旁白和段落名不能为空')
        result[field]=' '.join(v.split()) if field in ('title','chapter','spoken','labelA','labelB') else v.strip()
    if row.get('scene') not in ALL_SCENES or row.get('effect') not in EFFECTS:
        raise ValueError('请选择有效的场景和动效')
    if row['scene']=='custom':
        result['design']=motion.validate(row.get('design'))
    n=row.get('duration')
    if type(n) not in (int,float) or not 1<=n<=60 or round(n,1)!=n: raise ValueError('镜头时长为 1 至 60 秒，精度 0.1 秒')
    return dict(result,scene=row['scene'],effect=row['effect'],duration=float(n))

def mark(shot,style,tones=None):
    # Director notes do not invalidate media. Labels, timing, narration and visual fields do.
    visual=[ART_ID,style,*(shot[k] for k in ['scene','title','chapter','labelA','labelB'])]
    if shot['scene']=='custom':
        design=shot['design']
        colors=palette.colors(style,tones)
        # A change to water, for example, must not invalidate a sky-only shot.
        if 'base' not in design and shot['effect']!='fade': visual[1]=None
        visual.extend([MOTION_ID,design,{key:colors[key] for key in palette.used(design)}])
        if tones: shot=dict(shot,tones=tones)
    key=digest(visual)
    return dict(shot,key=key,version=digest([key,shot['spoken'],shot['duration'],shot['effect']]))

class Conflict(ValueError): pass
class Cancelled(Exception): pass

class Project:
    recorded=False

    def __init__(self,work,script=None):
        self.work=work.resolve()
        self.lock=threading.RLock()
        for folder in ('frames','render'):
            (self.work/folder).mkdir(exist_ok=True,parents=True)
        self.log=self.work/'events.jsonl'
        self.job={'phase':'idle'}
        self.rev=0
        self.style='lake'
        self.tones={}
        self.settings={'captions':True,'voice':True}
        self.voice_table={} if self.recorded else narration.load(self.work)
        self.voice_demo=script.name if script and script.resolve().parent==narration.DEMO else None
        self.history={}
        self.reviews={}
        self.rounds={}
        self.released=None
        self.title=script.stem if script else '天空为什么是蓝的'
        for n,row in enumerate(read_rows(script or ROOT/'demo/shots.jsonl'),1):
            if not isinstance(row,dict): raise ValueError(f'第 {n} 行必须是分镜对象')
            if n==1 and 'look' in row:
                look=row['look']
                if not isinstance(look,dict) or look.get('style') not in STYLES: raise ValueError('分镜风格无效')
                self.style=look['style']
                self.tones=palette.overrides(look.get('tones',{}))
            uid=row.get('unitId',f'ch01-U{n:03}')
            if not isinstance(uid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,48}',uid) or uid in ['preview','full'] or uid in self.history:
                raise ValueError(f'第 {n} 行镜号重复或无效')
            defaults=dict(scene='day',effect='animate',chapter='正文',duration=4.0)
            self.history[uid]=[validate(defaults|row,recorded=self.recorded)]
        if not self.history: raise ValueError('分镜稿不能为空')
        # Carry over the original outstanding note. The human still needs to check the new drawing.
        uid='ch01-U021'
        if not script:
            self.reviews['c-0001']=dict(id='c-0001',unitId=uid,state='replied',
                text='底下的文字不对：左「紫光本来就少」右「人眼不敏感」，而非“白天”和“傍晚”。',
                reply='已把通用分屏改为光源与人眼两幅图，左右标签分别从此镜的分镜参数读取。请核对两侧文字。',
                version=mark(self.history[uid][0],'lake')['version'])
        if self.log.exists():
            for e in read_rows(self.log): self.apply(e)

    def apply(self,e):
        kind=e['kind']
        if kind=='edit': self.history[e['unitId']].append(e['shot'])
        elif kind=='sync':
            for uid,row in e['shots'].items(): self.history[uid].append(row)
        elif kind=='style':
            self.style=e['style']
            self.tones=e.get('tones',{})
        elif kind=='settings': self.settings=e['settings']
        elif kind=='review': self.reviews[e['entry']['id']]=e['entry']
        elif kind=='proposal':
            self.rounds[e['id']]=dict(id=e['id'],at=e['at'],source=e['source'],groups=e['groups'])
        elif kind=='decision':
            groups=self.rounds[e['id']]['groups']
            for uid in e['units']:
                group=groups[uid]
                group['status']=e['action']
                if e['action']=='adopted' and group['before']!=group['after']:
                    self.history[uid].append(group['after'])
            for entry in e['entries']:
                self.reviews[entry['id']]=entry
        elif kind=='release': self.released=e
        else: raise ValueError('无法识别的项目事件')
        self.rev+=1

    def record(self,kind,**fields):
        event=dict(kind=kind,at=datetime.now(timezone.utc).isoformat(),**fields)
        with self.log.open('a',encoding='utf8') as f:
            f.write(json.dumps(event,ensure_ascii=False)+'\n')
            f.flush()
            os.fsync(f.fileno())
        self.apply(event)

    def shots(self):
        items=[]
        pos=0
        for uid,versions in self.history.items():
            shot=mark(versions[-1],self.style,self.tones)
            image=shot['key']+'.png'
            items.append(dict(shot,unitId=uid,start=pos/FPS,revision=len(versions),
                              image=image if (self.work/'frames'/image).is_file() else None))
            pos+=ticks(shot)
        return items

    def voiced(self,shots):
        # The storyboard stays portable. Only private render jobs see take identifiers.
        if self.recorded: return shots
        items=[dict(s,voiceKey=narration.resolve(self.work,self.voice_table,self.voice_demo,
                                                  s['unitId'],s['spoken'])) for s in shots]
        complete=all(s['voiceKey'] for s in items)
        for s in items: s['voiceReady']=complete
        return items

    def output(self,shots):
        if self.recorded or shots[0].get('voiceReady'): return self.settings
        return dict(self.settings,voice=False)

    def voice_info(self,shots):
        if self.recorded: return None
        missing=[s['unitId'] for s in shots if not s.get('voiceKey')]
        examples=sum((s.get('voiceKey') or '').startswith('demo-') for s in shots)
        return dict(ready=not missing,missing=missing,examples=examples,total=len(shots))

    def media(self,shots,scope):
        if shots and 'voiceReady' not in shots[0]:
            shots=self.voiced(shots)
        parts=list(segments(shots,scope))
        if not parts: raise ValueError('没有这个镜头')
        settings=self.output(shots)
        code=digest([VIDEO_ID,settings,[(s['version'],n,s.get('voiceKey') if settings['voice'] else None) for s,n in parts]])
        filename=scope+'-'+code+'.mp4'
        path=self.work/'render'/filename
        return dict(name=filename,ready=path.is_file(),seconds=sum(n for _,n in parts)/FPS,
                    size=path.stat().st_size if path.is_file() else 0)

    def state(self):
        with self.lock:
            shots=self.shots()
            by_id={s['unitId']:s for s in shots}
            comments=[]
            for c in self.reviews.values():
                changed=c.get('version')!=by_id[c['unitId']]['version']
                comments.append(dict(c,state='open' if changed else c['state'],changed=changed))
            missing=sum(not s['image'] for s in shots)
            pending=sum(c['state']!='verified' for c in comments)
            render_shots=self.voiced(shots)
            full=self.media(render_shots,'full')
            # A new review, edit or setting change invalidates a prior sign-off.
            allowed=not pending and not missing and full['ready']
            released=bool(allowed and self.released and self.released['rev']==self.rev and self.released['name']==full['name'])
            for s,item in zip(shots,render_shots):
                s['clip']=self.media([item],s['unitId'])
            return dict(rev=self.rev,title=self.title,shots=shots,comments=comments,settings=self.output(render_shots),
                        narration=self.voice_info(render_shots),
                        scenes=ALL_SCENES,effects=EFFECTS,styles=STYLES,style=self.style,job=self.job.copy(),
                        palette=palette.info(shots),tones=self.tones,categories=motion.CATEGORIES,
                        full=full,preview=self.media(render_shots,'preview'),missing=missing,pending=pending,
                        allowed=allowed,released=released,ffmpeg=bool(tool()),windows=os.name=='nt',
                        rounds=self.round_state(),roundLimit=rework.LIMIT)

    def snapshot(self,uid,answers,after):
        before=self.history[uid][-1]
        data=[self.style,ART_ID,len(self.history[uid]),before,[self.reviews[a['id']] for a in answers]]
        if 'design' in before or 'design' in after:
            data.extend(mark(s,self.style,self.tones)['key'] for s in (before,after))
        return digest(data)

    def export_row(self,uid,row):
        return dict(unitId=uid,**row)

    def export(self):
        with self.lock:
            rows=[self.export_row(uid,items[-1]) for uid,items in self.history.items()]
            if self.style!='lake' or self.tones:
                rows[0]['look']=dict(style=self.style,tones=self.tones)
            return ''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows)

    def asset_edits(self,uid,row,sync):
        """Return complete replacements. Only explicit sync can change another shot."""
        groups={l['asset']:l for l in row.get('design',{}).get('layers',[]) if l['type']=='group'}
        if not isinstance(sync,list) or not all(isinstance(k,str) and k in groups for k in sync):
            raise ValueError('请选择当前镜头中的共享元素')
        if not groups: return {uid:row}
        fields=('parts','name','category')
        edits={}
        fork=set()
        for target,history in self.history.items():
            if target==uid: continue
            current=history[-1]
            layers=current.get('design',{}).get('layers',[])
            changed={}
            for i,layer in enumerate(layers):
                key=layer.get('asset')
                if key not in groups: continue
                source=groups[key]
                if all(layer[f]==source[f] for f in fields): continue
                if key in sync:
                    changed[i]=layer | {f:source[f] for f in fields}
                else:
                    fork.add(key)
            if changed:
                design=current['design'] | dict(layers=[changed.get(i,l) for i,l in enumerate(layers)])
                edits[target]=validate(current | dict(design=design),recorded=self.recorded)
        if fork:
            layers=[dict(l,asset=uuid4().hex) if l.get('asset') in fork else l for l in row['design']['layers']]
            row=validate(row | dict(design=row['design'] | dict(layers=layers)),recorded=self.recorded)
        edits[uid]=row
        return edits

    def round_state(self):
        rounds=[]
        for r in reversed(self.rounds.values()):
            groups=[]
            for uid,g in r['groups'].items():
                status=g['status']
                if status=='ready' and g['snapshot']!=self.snapshot(uid,g['answers'],g['after']):
                    status='stale'
                groups.append(dict(g,unitId=uid,status=status))
            rounds.append(dict(r,groups=groups))
        return rounds

    def stage(self,task,answer):
        """Render candidates without changing the current edits or review states."""
        groups={}
        for uid,patch in rework.parse(task,answer).items():
            before=self.history[uid][-1]
            after=validate(before | patch['patch'],recorded=self.recorded)
            after=self.asset_edits(uid,after,[])[uid]
            for a in patch['answers']:
                if a['fields'] and not any(before.get(k)!=after.get(k) for k in a['fields']):
                    raise ValueError('批注 '+a['id']+' 声称已修改，但对应参数没有变化。')
            groups[uid]=dict(status='ready',before=before,after=after,style=self.style,tones=self.tones,answers=patch['answers'],
                             snapshot=self.snapshot(uid,patch['answers'],after))
        for g in groups.values():
            for key in ('before','after'):
                frame=mark(g[key],self.style,self.tones)
                g[key+'Image']=poster(self.work,frame,self.style).name
        return groups

    def decide(self,data):
        rid=data.get('id')
        r=self.rounds.get(rid)
        action=data.get('action')
        units=data.get('units')
        if not r or action not in ('adopted','discarded') or not isinstance(units,list) or not units or len(set(units))!=len(units):
            raise ValueError('请指定有效的方案和镜头。')
        entries=[]
        for uid in units:
            g=r['groups'].get(uid)
            if not g or g['status']!='ready':
                raise Conflict('该镜头已经处理或不在本轮中。')
            if action=='discarded': continue
            if self.snapshot(uid,g['answers'],g['after'])!=g['snapshot']:
                raise Conflict('原稿或批注已经变化，请按当前版本重新生成。')
            frame=mark(g['after'],self.style,self.tones)
            poster(self.work,frame,self.style)
            for a in g['answers']:
                old=self.reviews[a['id']]
                entries.append(dict(old,reply=a['reply'],decision=a['decision'],roundId=rid,
                                    version=frame['version'],sequence=self.rev+1,
                                    state='open' if a['decision']=='clarify' else 'replied'))
        # A single append applies all chosen shots and replies, or none of them.
        self.record('decision',id=rid,action=action,units=units,entries=entries)

    def propose(self,task,attach):
        def report(percent,message):
            with self.lock:
                if self.stop.is_set(): raise Cancelled()
                self.job.update(percent=percent,message=message)
        try:
            images=[]
            if attach:
                for shot in task['shots']:
                    report(5,'准备所选镜头的关键帧')
                    images.append(poster(self.work,mark(shot,self.style,self.tones),self.style))
            answer=rework.invoke(task,images,self.stop,report)
            report(85,'核对回执并绘制候选画面')
            groups=self.stage(task,answer)
            with self.lock:
                report(98,'保存方案')
                self.record('proposal',id=self.job['id'],source='Codex',groups=groups)
                self.job.update(phase='done',percent=100,message='方案已生成')
        except Cancelled:
            with self.lock: self.job.update(phase='cancelled',message='已取消')
        except Exception as exc:
            with self.lock: self.job.update(phase='error',message=str(exc))

    def review(self,data,shot):
        action=data.get('action')
        def body():
            v=data.get('text','')
            if not isinstance(v,str) or not 1<=len(v.strip())<=800: raise ValueError('请输入 1 至 800 字')
            return v.strip()
        if action=='add':
            entry=dict(id='c-'+uuid4().hex[:12],unitId=shot['unitId'],state='open',text=body(),reply='',version=shot['version'])
        else:
            old=self.reviews.get(data.get('id'))
            if not old or old['unitId']!=shot['unitId']: raise ValueError('找不到这条批注')
            entry=old.copy()
            if action=='reply':
                entry.update(state='replied',reply=body(),version=shot['version'])
                entry.pop('decision',None)
                entry.pop('roundId',None)
            elif action=='supplement':
                if old['state']!='open' and old.get('version')==shot['version']:
                    raise ValueError('请先重新打开批注。')
                entry.update(state='open',supplement=body())
            elif action=='verify':
                if not shot['image'] or entry['version']!=shot['version'] or entry['state']!='replied':
                    raise ValueError('请先生成当前帧，并对当前版本填写处理回执。')
                entry.update(state='verified')
            elif action=='reopen': entry.update(state='open')
            else: raise ValueError('未知复核操作')
        self.record('review',entry=dict(entry,sequence=self.rev+1))

    def change(self,op,data):
        with self.lock:
            if op=='cancel':
                if self.job['phase']=='running' and self.job['id']==data.get('id'): self.stop.set()
                return self.state()
            if self.job['phase']=='running': raise Conflict('当前有生成任务，请等待完成或先取消。')
            if data.get('rev')!=self.rev: raise Conflict('其他页面已保存修改，请刷新后核对再操作。')
            uid=data.get('unitId')
            if op in ['edit','review','restore'] and uid not in self.history: raise ValueError('镜头不存在')
            if op=='edit':
                row=validate(data.get('shot'),recorded=self.recorded)
                replacements=self.asset_edits(uid,row,data.get('sync',[]))
                edits={k:v for k,v in replacements.items() if v!=self.history[k][-1]}
                if edits.keys()=={uid}: self.record('edit',unitId=uid,shot=edits[uid])
                elif edits: self.record('sync',shots=edits)
            elif op=='restore':
                i=data.get('index')
                if type(i)!=int or not 0<=i<len(self.history[uid]): raise ValueError('版本不存在')
                self.record('edit',unitId=uid,shot=self.asset_edits(uid,self.history[uid][i],[])[uid])
            elif op=='style':
                if data.get('style') not in STYLES: raise ValueError('未知风格')
                style=data['style']
                tones={g:v for g,v in palette.overrides(data.get('tones',{})).items() if v!=style}
                if (self.style,self.tones)!=(style,tones): self.record('style',style=style,tones=tones)
            elif op=='settings':
                options={k:data.get(k) for k in ['voice','captions']}
                if any(type(v)!=bool for v in options.values()): raise ValueError('输出设置无效')
                if not self.recorded and not self.voice_info(self.voiced(self.shots()))['ready']:
                    if options['voice']: raise ValueError('请先补齐逐镜配音。')
                    options['voice']=self.settings['voice']
                self.record('settings',settings=options)
            elif op=='review':
                self.review(data,next(s for s in self.shots() if s['unitId']==uid))
            elif op in ('handoff','propose','import'):
                task=rework.assignment(self,data.get('ids'))
                if op=='handoff':
                    return dict(prompt=rework.prompt(task,False))
                if op=='import':
                    groups=self.stage(task,data.get('answer'))
                    self.record('proposal',id=uuid4().hex,source='手动导入',groups=groups)
                else:
                    attach=data.get('images') is True
                    self.stop=threading.Event()
                    self.job=dict(id=uuid4().hex,phase='running',target='codex',percent=0,
                                  ids=data['ids'],message='正在准备返工任务')
                    self.worker=threading.Thread(target=self.propose,args=(task,attach),daemon=True)
                    self.worker.start()
            elif op=='decide':
                self.decide(data)
            elif op=='release':
                state=self.state()
                if not state['allowed']: raise Conflict('请先补齐关键帧、完成复核并生成当前全片。')
                self.record('release',name=state['full']['name'],rev=self.rev+1)
            elif op=='job':
                self.start(data.get('target'),uid)
            else: raise ValueError('未知操作')
            return self.state()

    def start(self,target,uid=None):
        with self.lock:
            if self.job['phase']=='running': raise Conflict('已有任务在运行')
            if target not in ('frame','frames','preview','full','clip'): raise ValueError('未知生成任务')
            shots=self.voiced(self.shots())
            if target in ('frame','clip'):
                shots=[s for s in shots if s['unitId']==uid]
                if not shots: raise ValueError('镜头不存在')
            self.stop=threading.Event()
            self.job=dict(id=uuid4().hex,phase='running',target=target,unitId=uid,percent=0,message='准备中')
            self.worker=threading.Thread(target=self.generate,args=(target,shots),daemon=True)
            self.worker.start()

    def render_movie(self,shots,scope,name,report):
        movie(self.work,shots,self.style,scope,self.output(shots),name,report)

    def generate(self,target,shots):
        def report(percent,message):
            with self.lock:
                if self.stop.is_set(): raise Cancelled()
                self.job.update(percent=percent,message=message)
        try:
            if target in ('frame','frames'):
                for i,s in enumerate(shots):
                    report(round(99*i/len(shots)),f"绘制关键帧 · {i+1}/{len(shots)}")
                    poster(self.work,s,self.style,target=='frame')
            else:
                scope=shots[0]['unitId'] if target=='clip' else target
                media=self.media(shots,scope)
                if not media['ready']:
                    self.render_movie(shots,scope,media['name'],report)
            result=dict(phase='done',percent=100,message='生成完成')
        except Cancelled:
            result=dict(phase='cancelled',message='已取消')
        except Exception as exc:
            result=dict(phase='error',message=str(exc))
        with self.lock: self.job.update(result)
