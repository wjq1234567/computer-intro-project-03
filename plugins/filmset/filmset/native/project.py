"""One local writer. A candidate cannot replace the active cut until it is reviewed."""
from copy import deepcopy
import threading
import time
from uuid import uuid4

from ..project import Cancelled,Conflict
from . import batch,batch_checks,editing as ed,feedback,handoff,inspection,mixing,music_uploads,reprocess,retime,score_cues,takes
from .chat_delivery import Delivery
from .media import Media
from .runtime import put_json
from .timeline import FPS,read,text
from .timewarp import player_clock


class NativeProject:
    def __init__(self,work,src):
        self.media=Media(work,src)
        self.src=src
        self.work=self.media.work
        self.path=self.work/'edition.json'
        self.lock=threading.RLock()
        self.thumbnails=threading.BoundedSemaphore(2)
        self.voice_upload=threading.BoundedSemaphore(1)
        self.stop=threading.Event()
        self.media.rt.stop=self.stop
        self.media.rt.on_frame=self._frame
        self.checks=inspection.load(self.work)
        self.queues=batch_checks.load(self.work,self.checks)
        self.worker=None
        self.job=dict(phase='idle',percent=0,message='',id=None)
        self.nonce=uuid4().hex
        if self.path.exists():
            self.data=read(self.path)
            if self.data['source']!=src.identity: raise ValueError('剪辑记录与当前原生工程不一致')
            self.media.segments.match_edition(self.current,self.data['current'])
        else:
            self.data=ed.initial(self.media)
            put_json(self.path,self.data)
        self.media.assemble(self.current)
        if src.extra: self.media.audio.audition()
        self.chat=Delivery(self)
        self.collect_chat()

    def collect_chat(self):
        # The HTTP loop must stay free to shut down while a request owns the lock.
        if not self.lock.acquire(blocking=False):
            return
        try:
            if not self.chat.active: return
            try:
                self.chat.receive()
            except OSError:
                # A locked or temporarily inaccessible file must not stop the web server.
                if self.chat.record:
                    self.chat.record['message']='无法读取或保存本轮文件，会稍后重试。'
        finally:
            self.lock.release()

    @property
    def current(self):
        return ed.entry(self.data)['plan']

    def state(self):
        with self.lock:
            src=self.src
            edit=self.current
            timeline=self.media.timeline(edit)
            indexed={r['n']:r for r in timeline['shots']}
            result=deepcopy(self.data)
            plans={r['id']:r['plan'] for r in result['history']}
            for item in result['history']:
                key=item['id']
                item['verified']=(self.media.render/(key+'.verified.json')).is_file()
                item['ready']=self.media.master(item['plan']).is_file()
            for note in result['notes']:
                note['frame']=retime.note_frame(src,note,edit)
                note['replaced']=ed.replaced_by_followup(note,edit,self.data)
                note['pending']=not note['replaced'] and ed.is_open(note,edit)
                note['folder']=str(handoff.task_dir(self.media,note)) if not note['example'] else None
                for offer in note['offers']:
                    old=plans.get((offer.get('comparison') or {}).get('base'))
                    if old and retime.voice_key(old)!=retime.voice_key(edit):offer['timingMismatch']=True
                    offer['applied']=ed.applied(edit,note,offer)
                    if offer['key']:
                        warnings=self.media.segments.math_warnings(offer['key'])
                        if warnings: offer['mathLines']=warnings
                        if self.chat.preview(note,offer):
                            offer['chatPreview']=True
                            # A passive chat screener stays on its original clock.
                            # Legacy screeners predate all narration edits.
                            if (retime.voice_key(edit) or offer.get('clipBase')) and note['n'] in indexed:
                                clip=plans.get(offer.get('clipBase'),{'attached':False})
                                row=next(r for r in src.timeline(clip)['shots'] if r['n']==note['n'])
                                pairs=player_clock(row,indexed[note['n']])
                                if pairs:offer['chatClock']=pairs
                        if getattr(src,'dubbing',None):
                            try:
                                sounds=self.media.segments.sound_cues(offer['key'])
                            except (OSError,ValueError,SyntaxError,RecursionError):
                                sounds=()
                            if sounds:
                                offer['soundLabels']=[score_cues.KINDS[k] for _,_,k in sounds]
                del note['base']
            # Use the encoder's own rounding, including half-frame boundaries.
            shots=[dict(s,startFrame=round(s['start']*FPS),endFrame=round(s['end']*FPS))
                   for s in timeline['shots']]
            if getattr(src,'dubbing',None) and not edit['attached']:
                result['dubbing']=dict(timeline['dubbing'],score=src.score in src.hashes)
                result['voiceDraft']=takes.Draft(self.media,edit).view()
                result['mixing']=mixing.available(self.media,edit)
            proofs=[dict(r,at=retime.mapped(indexed,r['n'],r['at'])) for r in src.proofs] if retime.voice_key(edit) else src.proofs
            result.update(title=src.title,adapter=src.config['adapter'],nonce=self.nonce,batchReview=True,followups=True,
                chat=self.chat.view(),noteReferences=True,adjacentNotes=True,
                reprocess=reprocess.catalog(self.data,edit,shots),
                queues=sorted((batch_checks.view(q,self.checks) for q in self.queues.values()),
                              key=lambda q:q['updated'],reverse=True),
                checks=sorted(deepcopy(list(self.checks.values())),key=lambda r:r['updated'],reverse=True),
                shots=shots,cues=timeline['cues'],total=timeline['total'],proofs=proofs,
                insert=ed.splice_summary(self.media,edit,self.data.get('savedInsert')),job=self.job.copy(),
                sourcePath=str(src.root),folder=str(self.work))
            return result

    def check_image(self,uid,index,i):
        with self.lock:
            if uid not in self.checks: raise ValueError('找不到该次检查')
            return inspection.image(self.work,self.checks[uid],index,i)

    def _frame(self,n,count,total):
        with self.lock:
            self.media.rt.check()
            if self.job['phase']!='running': return
            last=self.job.get('rendering')
            now=time.monotonic()
            start=last['started'] if count and last and last['shot']==n else now
            part,parts,offset,group_total=self.media.rt.frame_group or (1,1,0,total)
            self.job['rendering']=dict(shot=n,done=count,total=total,started=start,
                part=part,parts=parts,overall=offset+count,overallTotal=group_total,
                remaining=round((now-start)*(total-count)/count) if count>=5 and now-start>=1 else None)

    def code(self,note_id,offer_id):
        with self.lock:
            note=ed.find_note(self.data,note_id)
            item=ed.candidate(note,offer_id)
            if not item['key']: raise ValueError('这条回复没有绘图代码')
            return dict(key=item['key'],code=text(self.media.segments.version(item['key'])))

    def commit(self,data):
        data['rev']=self.data['rev']+1
        put_json(self.path,data)
        self.data=data

    def _move(self,data,edit,label,report):
        self.media.assemble(edit,report)
        previous=ed.entry(data)['plan']
        if previous['attached'] and not edit['attached']:
            data['savedInsert']={n:v for n,v in previous['edits'].items() if int(n) in self.src.extra_ids}
        key=self.media.key(edit)
        if not any(r['id']==key for r in data['history']):
            data['history'].append(ed.edition(self.media,edit,label))
        data['current']=key
        data['signoff']=None

    def _work(self,data,action,payload,report):
        media=self.media
        src=self.src
        edit=ed.entry(data)['plan']
        if action in mixing.ACTIONS:
            return mixing.execute(media,edit,action,payload,report)
        if action in takes.RENDER_ACTIONS:
            draft=takes.Draft(media,edit)
            if action=='voice-align':return draft.prepare(payload,report)
            target,label=draft.prepare(payload,report,apply=True)
            self._move(data,target,label,report)
            return label+'，画面和声音已同步，原版仍可恢复'
        if action=='codex-batch':
            return batch.draft(media,data,edit,payload,self.stop,report)
        if action=='chat-batch':
            return self.chat.send(data,edit,payload,report)
        if action=='redraft-batch':
            return reprocess.redraft(media,data,payload,self.stop,report)
        if action=='compare-batch':
            return batch.review(media,data,edit,payload,report)
        if action=='compare-fixes':
            return batch_checks.combine(self,data,payload,report)
        if action=='adopt-batch':
            proposal,label=batch.reviewed(media,data,edit,payload)
            self._move(data,proposal,label,report)
            return '本轮方案已合成一个新版本，需确认的批注仍保留'
        if action in ('preview-splice','splice'):
            if not src.extra: raise ValueError('当前没有待补片段')
            pair=ed.splice_plans(src,edit,data.get('savedInsert'))
            if action=='preview-splice':
                for p in pair: media.preview(p,src.after,src.next_id,report)
                return '接缝样片已就绪，当前版本保持不变'
            if payload.get('attached') is not (not edit['attached']):
                raise Conflict('补段状态已改变，请刷新后查看')
            target=pair[int(not edit['attached'])]
            label='补回 '+str(len(src.extra_ids))+' 镜' if target['attached'] else '撤回补段'
            self._move(data,target,label,report)
            return label+'，已同步画面、章节、字幕和声音'
        if action=='restore':
            target=ed.entry(data,payload['version'])
            self._move(data,target['plan'],target['label'],report)
            return '已切换版本，历史记录已保留'
        if action in ('verify','signoff'):
            if action=='signoff':
                if src.extra and not edit['attached']: raise ValueError('请先补回缺段')
                if any(ed.is_open(n,edit,data) for n in data['notes']): raise ValueError('请先处理未完成的批注')
                if payload.get('confirmed') is not True: raise ValueError('请确认已审看本版')
            report(55,'逐包核对帧时间、关键帧和原样复用的镜头')
            media.verify(edit)
            if action=='signoff':
                data['signoff']=dict(id=data['current'],time=ed.stamp())
                return '已标记本地审定，未上传成片'
            return '时间线及视频数据校验通过'
        note=ed.find_note(data,payload['note'])
        if note['closed']: raise ValueError('请先重新打开批注')
        if action in ('codex','local'):
            if note['example']: raise ValueError('示例使用随工程提供的原生方案')
            if action=='codex':
                if payload.get('send') is not True: raise ValueError('请先确认要发送的材料')
                code,reply=handoff.ask(media,note,self.stop,report,reference=payload.get('reference') is True)
            else: code,reply=handoff.local(media,note)
            ed.propose(media,note,'Codex' if action=='codex' else '本地代码',code,reply)
            return '方案已存为独立版本，请核对代码后试绘'
        offer=ed.candidate(note,payload['offer'])
        if not offer['key']: raise ValueError('这条回复需要确认，没有绘图方案')
        if action=='compare':
            if payload.get('trust')!=offer['key']: raise ValueError('请核对并信任本次试绘的源码')
            media.segments.version(offer['key'])
            ed.compare(media,edit,note,offer,report,data=data)
            return '试绘完成，对比不会替换当前成片'
        if action=='adopt':
            proposal=ed.propose_edit(media,edit,note,offer)
            comparison=offer['comparison']
            if (not comparison or comparison.get('batch') or comparison['base']!=data['current'] or
                    comparison['next']!=media.key(proposal)):
                raise Conflict('请在当前版本上重新对比后采纳')
            media.segments.version(offer['key'])
            self._move(data,proposal,ed.revision_label(note,self.src.all),report)
            return '已采纳原生方案，可从成片版本切回'
        raise ValueError('未知的任务类型')

    def upload_music(self,stream,size,name,rev,cut):
        """Only the binary HTTP route may supply a staged file to this worker."""
        def check():
            if self.job['phase']=='running':raise Conflict('请先等待当前任务完成')
            if rev!=self.data['rev']:raise Conflict('工作台已更新，请刷新后再上传')
            config=mixing.available(self.media,self.current)
            if not config or cut not in [c['key'] for c in config.get('cuts',[])]:
                raise Conflict('混音时间轴已变化，请刷新后再上传')
        with self.voice_upload:
            with self.lock:check()
            upload=music_uploads.stage(self.media,stream,size,name)
            try:
                with self.lock:
                    check()
                    return self._launch(None,'music-upload',dict(upload=upload,cut=cut))
            except BaseException:
                upload['temp'].cleanup()
                raise

    def _launch(self,data,action,payload):
        self.stop.clear()
        focus=payload.get('note')
        if action in ('codex-batch','chat-batch') and isinstance(payload.get('notes'),list) and payload['notes']:
            focus=payload['notes'][0]
        self.job=dict(id=uuid4().hex,phase='running',message='检查时间线与现有分镜',percent=1,
                      started=time.time(),action=action,note=focus)
        def report(percent,message):
            with self.lock:
                self.media.rt.check()
                self.job.update(percent=max(self.job['percent'],percent),message=message)
                frames=self.job.get('rendering')
                if frames and frames['done']==frames['total']:
                    self.job.pop('rendering',None)
        def run():
            try:
                checking=action in inspection.ACTIONS or action in batch_checks.ACTIONS
                if action=='music-upload':
                    track,reused=music_uploads.finish(self.media,payload['upload'],mixing.peaks,report)
                    message=('已选用已有配乐' if reused else '已导入配乐')+'「'+track['title']+'」'
                    with self.lock:
                        self.job.update(phase='done',percent=100,message=message,track=track['id'],cut=payload['cut'])
                    return
                if action in batch_checks.ACTIONS:
                    message=batch_checks.Queue(self,data,payload,report).execute(action)
                elif checking:
                    message=inspection.Inspection(self,data,payload,report).execute(action)
                else:
                    message=self._work(data,action,payload,report)
                with self.lock:
                    self.media.rt.check()
                    if not checking and action not in ('chat-batch','voice-align') and action not in mixing.ACTIONS:
                        previous=takes.Draft(self.media,self.current) if action=='voice-apply' else None
                        self.commit(data)
                        if previous:
                            try:previous.clear()
                            except OSError:message+='。旧版配音草稿仍保存在本地'
                    self.job.update(phase='done',percent=100,message=message)
            except Cancelled:
                with self.lock:
                    self.stop.clear()
                    message='已停止，保留原剪辑'
                    if action=='chat-batch' and self.chat.active:
                        message='已停止等待发送结果，请核对聊天。不会重复发送。'
                    self.job.update(phase='cancelled',message=message)
            except Exception as ex:
                with self.lock: self.job.update(phase='error',message=str(ex)[:900] or '任务未完成')
            finally:
                with self.lock:
                    if self.job['id']==uid: self.job['ended']=time.time()
        uid=self.job['id']
        self.worker=threading.Thread(target=run,name='native-render',daemon=True)
        self.worker.start()
        return dict(job=self.job.copy())

    def change(self,action,payload):
        with self.lock:
            if action=='cancel':
                if self.job['phase']=='running' and self.job['id']==payload.get('id'):
                    self.stop.set()
                    self.job['stopping']=True
                return dict(job=self.job.copy())
            if self.job['phase']=='running': raise Conflict('当前任务正在进行中，请等待完成或停止')
            if type(payload.get('rev'))!=int or payload['rev']!=self.data['rev']:
                raise Conflict('工作台有新版本，请刷新后核对')
            if action=='music-remove':
                if not self.src.dubbing or self.current['attached'] or payload.get('confirmed') is not True:
                    raise ValueError('请先确认要移除的自备配乐')
                music_uploads.remove(self.media,payload.get('track'))
                return {'removed':True}
            if action=='bind-chat': return self.chat.bind(payload)
            if action=='stop-chat': return self.chat.stop(payload)
            if self.chat.active and action in ('codex-batch','chat-batch','redraft-batch'):
                raise Conflict('上一轮仍在等待聊天回复，请勿重复发送')
            if action in takes.DRAFT_ACTIONS:
                draft=takes.Draft(self.media,self.current)
                draft.stage(action,payload)
                return takes.Draft(self.media,self.current).view()
            if self.chat.active and action=='voice-apply':
                raise Conflict('聊天仍在按当前时间线返工，请等回执收取后再切换配音版本')
            data=deepcopy(self.data)
            if action in mixing.ACTIONS or action in takes.RENDER_ACTIONS or action in inspection.ACTIONS or action in batch_checks.ACTIONS or action in (
                    'preview-splice','splice','restore','verify','signoff','compare','adopt','local','codex',
                    'codex-batch','chat-batch','compare-batch','adopt-batch','redraft-batch','compare-fixes'):
                return self._launch(data,action,payload)
            if action=='note':
                item=ed.add_note(self.media,data,payload['n'],payload['frame'],payload['text'],payload['scope'],
                                 bounds=payload.get('bounds'),reference=feedback.picture(payload.get('reference')))
                data['signoff']=None
            elif action=='followup':
                item=feedback.add(self.media,data,payload)
                data['signoff']=None
            elif action=='resolve':
                item=ed.find_note(data,payload['note'])
                if type(payload['closed'])!=bool: raise ValueError('批注状态无效')
                item['closed']=payload['closed']
                if not item['closed']: data['signoff']=None
            else: raise ValueError('未知操作')
            self.commit(data)
            return dict(note=item['id'],rev=data['rev'])

    def close(self):
        self.stop.set()
        if self.worker: self.worker.join(12)
