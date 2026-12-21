"""Local single-shot inspection runs. Only explicit actions can start an agent."""
from copy import deepcopy
from datetime import datetime
import re
import shutil
import time
from uuid import uuid4

from .. import rework
from ..project import Cancelled,Conflict
from ..recording import sha
from . import editing as ed,feedback,handoff,inspection_agent as agent,retime
from .runtime import put_json
from .timeline import read,shot_code,text


ACTIONS=('check-sample','check-run','check-continue')
ACTIVE=('sampling','examining','drawing','preparing')


def load(work):
    """Restore completed checkpoints, never replay a paid request after a restart."""
    results={}
    for f in (work/'checks').glob('*/check.json'):
        if not re.fullmatch('[a-f0-9]{32}',f.parent.name) or f.is_symlink(): continue
        try:
            r=read(f)
            if r['id']!=f.parent.name or r['format']!='filmset.check/1': continue
            if r['status'] in ACTIVE:
                r.update(status='interrupted',message='上次工作台已关闭，保留已完成的步骤，未重新发送')
            results[r['id']]=r
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return results


def image(work,r,index,i):
    if not 0<=index<len(r['rounds']) or not 0<=i<len(r['rounds'][index]['images']):
        raise ValueError('没有这张检查帧')
    folder=work/'checks'/r['id']
    path=folder/f'{index}-{i}.png'
    if (path.is_symlink() or not path.is_file() or path.resolve().parent!=folder
            or sha(path)!=r['rounds'][index]['images'][i]):
        raise ValueError('检查帧缺失或已变化，请重新抽帧')
    return path


class Inspection:
    def __init__(self,project,data,payload,report,*,series=None):
        self.p=project
        self.media=project.media
        self.data=data
        self.payload=payload
        self.report=report
        self.series=series
        self.start=time.monotonic()
        self.elapsed=0

    def execute(self,action):
        if action=='check-sample':
            self.new()
        else:
            self.restore(action)
        self.folder=self.media.work/'checks'/self.r['id']
        self.folder.mkdir(exist_ok=True,parents=True)
        try:
            if action=='check-sample':
                self.sample(self.original,self.offer)
                return self.save('ready','抽帧已就绪，仅保存在本机')
            if action=='check-continue':
                if not self.draw(): return self.r['message']
            return self.examine()
        except Cancelled:
            self.save('cancelled','检查已停止，保留已完成的步骤')
            raise
        except Exception as exc:
            self.save('error',str(exc)[:700] or '检查没有完成')
            raise

    def source(self,point):
        parent,offer,plan,link=feedback.position(self.media,self.data,dict(point,side='after'))
        if point['n'] not in parent['targets'] or plan['edits'].get(str(point['n']))!=offer['key']:
            raise ValueError('请先定位到本方案负责的镜头，再检查画面')
        self.parent,self.offer,self.original,self.link=parent,offer,plan,link
        return text(self.media.segments.version(offer['key']))

    def new(self):
        point={k:self.payload.get(k) for k in ('note','offer','base','next','n','frame','offset')}
        source=self.source(point)
        tl=self.media.src.timeline(self.original)
        row=next(s for s in tl['shots'] if s['n']==point['n'])
        related=self.payload.get('related',[]) if self.series else []
        notes=(ed.find_note(self.data,k) for k in related)
        anchors=[retime.note_frame(self.media.src,n,self.original) for n in notes if n['n']==point['n']]
        points=agent.sample_points(row,tl['cues'],point['frame'],source,anchors=anchors)
        self.r=dict(point,format='filmset.check/1',id=uuid4().hex,current=self.data['current'],
                    points=points,attached=self.original['attached'],rounds=[],steps=[],
                    created=ed.stamp(),calls=0,fixes=0,limit=None,child=None,pending=None)
        if self.series: self.r.update(series=self.series,related=related)

    def restore(self,action):
        uid=self.payload.get('check')
        r=deepcopy(self.p.checks.get(uid)) if isinstance(uid,str) else None
        if not r or r['current']!=self.data['current']:
            raise Conflict('剪辑已变更，请重新检查当前画面')
        if self.payload.get('send') is not True: raise ValueError('请先确认检查范围与调用次数')
        self.source(r)
        if action=='check-run':
            if r['status']!='ready': raise Conflict('这组检查帧已使用，请勿重复提交')
            if r.get('series')!=self.series: raise Conflict('请从原批量检查任务继续')
            limit=self.payload.get('limit')
            focus=self.payload.get('focus','')
            if type(limit)!=int or limit not in (0,1,2):
                raise ValueError('请选择只检查或最多修正 1–2 次')
            if not isinstance(focus,str) or len(focus)>500: raise ValueError('检查重点限 500 字以内')
            if limit and self.payload.get('tune') is not True:
                raise ValueError('请先确认是否允许本机试绘受限调整')
            r.update(limit=limit,focus=focus.strip(),
                     reference=bool(self.parent.get('referenceHash')) and self.payload.get('reference') is True)
            if self.series: r['relatedRefs']=self.payload.get('reference') is True
        else:
            if r['status']!='waiting' or not r['pending'] or r['calls']>r['limit']:
                raise Conflict('没有待确认的检查方案')
            note=ed.find_note(self.data,r['child'])
            proposed=ed.candidate(note,r['pending'])
            if (note['closed'] or note['active']!=r['pending'] or proposed['key']!=self.payload.get('trust')
                    or proposed.get('inspection')!=uid):
                raise Conflict('试绘版本有变化，请重新核对绘图代码')
            self.media.segments.version(proposed['key'])
        self.r=r
        self.elapsed=r['elapsed']

    def save(self,stage,message,done=None,total=None):
        r=self.r
        spent=round(self.elapsed+time.monotonic()-self.start,2)
        if stage!=r.get('status'):
            r['steps'].append(dict(stage=stage,message=message,at=spent,round=r['fixes']+1))
        r.update(status=stage,message=message,elapsed=spent,updated=datetime.now().astimezone().isoformat())
        with self.p.lock:
            put_json(self.folder/'check.json',r)
            self.p.checks[r['id']]=deepcopy(r)
            job=self.p.job
            if stage!=job.get('stage') or r['id']!=job.get('check'): job['stageStarted']=time.time()
            job.update(check=r['id'],note=r['note'],offer=r['offer'],shot=r['n'],stage=stage,
                       message=message,round=r['fixes']+1,calls=r['calls'],limit=r['limit'],
                       elapsedBase=self.elapsed,stageAt=r['steps'][-1]['at'],done=done,total=total)
            if stage!='drawing': job.pop('rendering',None)
        return message

    def checkpoint(self):
        # Commit an immutable copy only after a complete proposal or comparison.
        # Cancelling a later step must leave these earlier results available.
        with self.p.lock:
            self.media.rt.check()
            self.p.commit(deepcopy(self.data))
            self.data['rev']=self.p.data['rev']

    def sample(self,plan,offer):
        r=self.r
        index=len(r['rounds'])
        sample=dict(offer=offer['id'],key=offer['key'],version=self.media.key(plan),
                    images=[],issues=[],decision=None)
        r['rounds'].append(sample)
        count=len(r['points'])
        self.save('sampling','从试绘片段提取检查帧',0,count)
        def receive(i,frame):
            path=self.folder/f'{index}-{i}.png'
            shutil.copyfile(frame,path)
            sample['images'].append(sha(path))
            self.save('sampling',f'提取第 {shot_code(self.media.src.all[r["n"]])} 镜的检查帧',i+1,count)
        self.media.inspection_frames(plan,r['n'],r['points'],receive)

    def reference(self):
        if self.r.get('reference'):
            return handoff.attachment(self.media,self.parent,'reference')

    def materials(self,source):
        r=self.r
        index=len(r['rounds'])-1
        images=[image(self.media.work,r,index,i) for i in range(len(r['points']))]
        previous=[]
        if index:
            frames=dict.fromkeys(issue['frame'] for issue in r['rounds'][index-1]['issues'])
            for f in list(frames)[:2]:
                previous.append((f,image(self.media.work,r,index-1,r['points'].index(f))))
        related=[]
        for uid in r.get('related',[]):
            note=ed.find_note(self.data,uid)
            ref=None
            if r.get('relatedRefs') and note.get('referenceHash'):
                ref=handoff.attachment(self.media,note,'reference')
            related.append((dict(note,frame=retime.note_frame(self.media.src,note,self.original)),ref))
        return agent.request(self.media.src,self.parent,dict(r,cut=self.original),source,images,previous,self.reference(),related)

    def propose(self,program,summary):
        r=self.r
        key=self.media.segments.save_code(program)
        if key in {s['key'] for s in r['rounds']} or key==self.p.current['edits'].get(str(r['n'])):
            return False
        if not r['child']:
            ref=self.reference()
            note=ed.add_note(self.media,self.data,r['n'],r['frame'],r['focus'] or self.parent['text'],
                base=self.original,followup=self.link,reference=ref.read_bytes() if ref else None)
            r['child']=note['id']
            note['inspection']=r['id']
            self.data['signoff']=None
        else:
            note=ed.find_note(self.data,r['child'])
        candidate=ed.add_offer(note,'Codex · 画面检查',key,summary,inspection=r['id'])
        r['pending']=candidate['id']
        self.checkpoint()
        return True

    def draw(self):
        r=self.r
        note=ed.find_note(self.data,r['child'])
        candidate=ed.candidate(note,r['pending'])
        self.media.segments.version(candidate['key'])
        r['fixes']+=1
        self.save('drawing',f'试绘第 {r["fixes"]} 次修正')
        ed.compare(self.media,self.p.current,note,candidate,self.report)
        self.checkpoint()
        r['pending']=None
        edit=ed.propose_edit(self.media,self.p.current,note,candidate)
        self.sample(edit,candidate)
        if any(old['images']==r['rounds'][-1]['images'] for old in r['rounds'][:-1]):
            self.save('flag','抽帧与先前版本完全相同，已停止自动修正，请人工审片')
            return False
        return True

    def examine(self):
        r=self.r
        while r['calls']<=r['limit']:
            self.media.rt.check()
            current=r['rounds'][-1]
            source=text(self.media.segments.version(current['key']))
            self.save('preparing','核对图片与绘图版本')
            materials=self.materials(source)
            self.media.rt.check()
            current['attachments']=len(materials[2])
            r['calls']+=1
            self.save('examining','等待 Codex 复核修正后的画面' if r['fixes'] else '等待 Codex 检查画面')
            start=time.monotonic()
            answer=rework.structured(*materials,handoff.Stop(self.p.stop),lambda *_:self.media.rt.check())
            self.media.rt.check()
            current['seconds']=round(time.monotonic()-start,2)
            verdict,program=agent.parse(answer,source,r['points'],r['calls']<=r['limit'])
            current.update(verdict)
            if not program:
                if verdict['decision']=='pass':
                    return self.save('pass','抽查画面未发现明确问题，请播放确认')
                return self.save('flag','检查已完成，仍有细节需要你判断')
            if not self.propose(program,verdict['summary']):
                return self.save('flag','方案重复，已停止自动修正')
            if verdict['decision']=='rewrite':
                return self.save('waiting','新绘图代码已保存，核对源码后可继续试绘和复检')
            if not self.draw(): return r['message']
        raise ValueError('已用完本次检查额度')
