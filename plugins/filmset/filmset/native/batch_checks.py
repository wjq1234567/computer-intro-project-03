"""Serial native inspections. Each model request belongs to a confirmed run."""
from copy import deepcopy
from datetime import datetime
import re
import time
from uuid import uuid4

from ..project import Cancelled,Conflict
from . import batch,editing as ed,reprocess
from .inspection import Inspection
from .runtime import put_json
from .timeline import read,shot_code


ACTIONS=('check-batch','resume-checks','continue-checks','compare-and-check')
FINISHED=('pass','flag','waiting','error','cancelled','interrupted')


def load(work,checks):
    result={}
    for path in (work/'check-queues').glob('*.json'):
        if path.is_symlink() or not re.fullmatch('[a-f0-9]{32}',path.stem): continue
        try:
            q=read(path)
            if q['id']!=path.stem or q['format']!='filmset.queue/1': continue
            if q['status']=='running':
                q['status']='interrupted'
                for m in q['items']:
                    if m['status']=='running':
                        # A shutdown can occur between saving the individual
                        # check and writing the queue's next checkpoint.
                        r=next((r for r in checks.values()
                                if r.get('series')==q['id'] and r['n']==m['n']),None)
                        m.update(status='interrupted',check=r['id'] if r else None)
            result[q['id']]=q
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return result


def view(q,checks):
    q=deepcopy(q)
    for m in q['items']:
        r=checks.get(m.get('check'))
        if r and r['status'] in FINISHED:
            m['status']=r['status']
    return q


def preflight(payload):
    if payload.get('send') is not True: raise ValueError('请先确认检查范围和调用次数')
    limit=payload.get('limit')
    if type(limit)!=int or limit not in (0,1) or limit and payload.get('tune') is not True:
        raise ValueError('批量检查只支持只检查或每镜最多修正一次，请确认调整范围')
    if payload.get('scope') not in ('marks','all') or type(payload.get('references'))!=bool:
        raise ValueError('请选择要检查的画面和参考图范围')
    if not isinstance(payload.get('focus',''),str) or len(payload.get('focus',''))>500:
        raise ValueError('检查重点限 500 字以内')


def combine(project,data,payload,report):
    """Trial the explicitly selected corrections together, keeping solo previews."""
    uid=payload.get('queue')
    q=project.queues.get(uid) if isinstance(uid,str) else None
    trust=payload.get('trust')
    if not q or q['current']!=data['current'] or q['updated']!=payload.get('updated'):
        raise Conflict('当前剪辑或批量记录已变化，请刷新后重新选择')
    if not isinstance(trust,dict) or not trust: raise ValueError('请核对要合并试绘的修正方案')
    items=[m for m in q['items'] if m['check'] in trust]
    if len(items)!=len(trust): raise Conflict('所选修正不属于这轮检查')
    bid=uuid4().hex
    for m in items:
        record=project.checks[m['check']]
        if record['status']!='pass' or not record['child'] or record.get('series')!=uid:
            raise Conflict('只能合并试绘本轮已复核的修正')
        last=record['rounds'][-1]
        note=ed.find_note(data,record['child'])
        offer=ed.candidate(note)
        c=offer['comparison'] or {}
        if (offer['id']!=last['offer'] or offer['key']!=last['key'] or
                offer['key']!=trust[record['id']] or note['targets']!=[m['n']] or
                c.get('base')!=data['current'] or c.get('next')!=last['version']
                or not ed.is_open(note,project.current,data)):
            raise Conflict('修正方案已变化，请核对当前版本')
        ed.add_offer(note,'Codex · 合并修正',offer['key'],offer['reply'],batch=bid,
                     checkedFrom=record['id'],series=uid)
    batch.review(project.media,data,project.current,dict(batch=bid,trust=sorted(set(trust.values()))),report)
    return f'已合并试绘 {len(items)} 镜，请检查相邻转场后决定是否统一采纳'


class Queue:
    def __init__(self,project,data,payload,report):
        self.p=project
        self.media=project.media
        self.data=data
        self.payload=payload
        self.report=report

    def prepare(self,action):
        body=self.payload
        preflight(body)
        if action=='compare-and-check':
            # A completed comparison remains useful even if the user stops
            # the first inspection or the model service is offline.
            batch.review(self.media,self.data,self.p.current,body,self.report)
            with self.p.lock:
                self.media.rt.check()
                self.p.commit(deepcopy(self.data))
                self.data['rev']=self.p.data['rev']
            rows=self.media.src.timeline(self.p.current)['shots']
            items=batch.candidates(self.data,self.p.current,body['batch'],rows)
            ids={n['id'] for n,_ in items}
            options=reprocess.catalog(self.data,self.p.current,rows)
            source=next((s for s in options if s['batch']==body['batch']
                         and s['compared']==self.data['current']
                         and s['next']==items[0][1]['comparison']['next']),None)
            if not source or {k for g in source['groups'] for k in g['notes']}!=ids:
                raise Conflict('试绘范围已变化，请重新选择检查范围')
            body=dict(body,current=self.data['current'],source=source['id'],
                      groups=[g['id'] for g in source['groups']])
        points=reprocess.points(self.media,self.data,body)
        if not points: raise ValueError('没有可检查的镜头')
        self.q=dict(format='filmset.queue/1',id=uuid4().hex,source=body['source'],
                    current=self.data['current'],scope=body['scope'],limit=body['limit'],
                    focus=body.get('focus','').strip(),references=body['references'],
                    created=ed.stamp(),elapsed=0,
                    items=[dict(p,status='queued',check=None) for p in points])
        return self.q['items']

    def restore(self,action):
        body=self.payload
        uid=body.get('queue')
        if body.get('send') is not True: raise ValueError('请先确认剩余检查范围')
        if not isinstance(uid,str) or uid not in self.p.queues: raise ValueError('找不到这轮检查')
        q=self.q=view(self.p.queues[uid],self.p.checks)
        if q['current']!=self.data['current'] or q['updated']!=body.get('updated'):
            raise Conflict('检查记录或当前剪辑已变化，请刷新后重新选择')
        if action=='resume-checks':
            pending=[m for m in q['items'] if m['status']=='queued']
            if not pending: raise Conflict('没有未开始的检查，请勿重复提交')
            if q['limit'] and body.get('tune') is not True: raise ValueError('请确认可试绘受限调整')
            return pending
        trust=body.get('trust')
        if not isinstance(trust,dict) or not trust: raise ValueError('请选择已核对的方案')
        selected=[m for m in q['items'] if m['status']=='waiting' and m['check'] in trust]
        if len(selected)!=len(trust): raise Conflict('待核对源码的列表已变化')
        # Check every hash before drawing any candidate or starting a paid call.
        for m in selected:
            self.inspector(m,'continue').restore('check-continue')
        return selected

    def inspector(self,m,mode):
        q=self.q
        if mode=='sample':
            args=m
        elif mode=='continue':
            args=dict(check=m['check'],send=True,trust=self.payload['trust'][m['check']])
        else:
            args=dict(check=m['check'],send=True,limit=q['limit'],tune=bool(q['limit']),
                      focus=q['focus'],reference=q['references'])
        return Inspection(self.p,self.data,args,self.report,series=q['id'])

    def save(self,status):
        q=self.q
        q.update(status=status,updated=datetime.now().astimezone().isoformat(),
                 elapsed=round(self.base+time.monotonic()-self.start,2))
        with self.p.lock:
            put_json(self.media.work/'check-queues'/(q['id']+'.json'),q)
            self.p.queues[q['id']]=deepcopy(q)
            self.p.job['queue']=q['id']

    def progress(self,m,index,count,continuing):
        saved=self.p.checks
        q=self.q
        other=sum(saved[x['check']]['calls'] for x in q['items']
                  if x is not m and x['check'] in saved)
        # The lightweight progress endpoint also serves freshly reloaded tabs.
        # Do not include notes, drawings or inspection images in its polling loop.
        items=[(x['n'],x['status']) for x in q['items']]
        with self.p.lock:
            job=self.p.job
            job.pop('rendering',None)
            job.update(check=None,stage='preparing',shot=m['n'],note=m['note'],offer=m['offer'],
                       series=dict(index=index,count=count,other=other,capacity=len(q['items'])*(q['limit']+1),
                                   prior=self.base,continuing=continuing,items=items),
                       calls=0,round=1,limit=q['limit'],message=f'准备检查第 {shot_code(self.p.src.all[m["n"]])} 镜')

    def execute(self,action):
        self.start=time.monotonic()
        pending=(self.prepare(action) if action in ('check-batch','compare-and-check')
                 else self.restore(action))
        self.base=self.q['elapsed']
        continuing=action=='continue-checks'
        self.save('running')
        try:
            for i,m in enumerate(pending,1):
                self.media.rt.check()
                m['status']='running'
                self.progress(m,i,len(pending),continuing)
                self.save('running')
                try:
                    if not continuing:
                        sample=self.inspector(m,'sample')
                        sample.execute('check-sample')
                        m['check']=sample.r['id']
                    runner=self.inspector(m,'continue' if continuing else 'run')
                    runner.execute('check-continue' if continuing else 'check-run')
                    m['status']=runner.r['status']
                except Exception as exc:
                    m['status']='cancelled' if isinstance(exc,Cancelled) else 'error'
                    m['check']=self.p.job.get('check') or m['check']
                    m['message']=str(exc)[:500]
                    raise
                self.save('running')
        except Cancelled:
            self.save('cancelled')
            raise
        except Exception:
            self.save('error')
            raise
        self.save('done')
        waiting=sum(m['status']=='waiting' for m in self.q['items'])
        return f'本次完成 {len(pending)} 镜，{waiting} 镜待核对源码。当前剪辑未变'
