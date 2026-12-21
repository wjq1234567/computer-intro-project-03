"""Durable, single-flight chat delivery. A queued message is not an acknowledgment."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
from uuid import uuid4

from .. import rework
from ..project import Cancelled, Conflict
from ..recording import sha
from ..render import FLAGS
from . import batch, chat, editing as ed
from .runtime import put_json
from .timeline import read, shot_code

THREAD = r'[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}'


def target(thread, title):
    if not isinstance(thread,str) or not isinstance(title,str):
        raise ValueError('请填写本机的 Codex 聊天链接或 ID')
    match = re.fullmatch(r'(?:codex://threads/)?('+THREAD+r')(?:\?[^ \r\n]*)?',thread.strip(),re.I)
    if not match:
        raise ValueError('请使用 Codex 聊天的完整 ID 或 codex://threads/ 链接')
    return dict(thread=match[1].lower(),title=' '.join(title.split())[:80] or 'Codex 聊天')


def signature(notes):
    # Adding another note is fine. Closing, replacing or revising a selected one is not.
    rows = [dict(id=n['id'],text=n['text'],targets=n['targets'],n=n['n'],frame=n['frame'],
                 active=n['active'],base=n['base'],closed=n['closed'],followup=n.get('followup'),
                 image=n.get('frameHash'),reference=n.get('referenceHash')) for n in notes]
    return sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()


def enqueue(thread, message, stop):
    """Only the compact, workspace-local instruction goes on the command line."""
    cli = rework.executable()
    if not cli:
        raise ValueError('没有找到 Codex 程序，请在本机安装或配置 FILMSET_CODEX')
    args = [cli,'queue','--thread',thread,'--message',message,'--resume']
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                              creationflags=FLAGS) as process:
            while process.poll() is None:
                if stop.wait(.25):
                    if process.poll() is None:
                        process.kill()
                    raise Cancelled()
            log.seek(0)
            output = log.read(65536).decode('utf8','replace').lower()
            if process.returncode:
                if 'not found' in output or 'no session' in output or 'unknown thread' in output:
                    raise ValueError('未找到目标聊天，请核对当前 Codex 账号和聊天 ID')
                if 'unrecognized subcommand' in output or 'unexpected argument' in output:
                    raise ValueError('本机 Codex 版本不支持聊天排队，请更新后重试')
                raise ValueError('未能确认消息已送达，请先在目标聊天中核对')
            # --resume may warn after a successful enqueue. Do not send twice.
            return 'warn' in output or 'failed to resume' in output


class Delivery:
    def __init__(self, project):
        self.project = project
        self.root = project.work/'chat'
        self.pointer = self.root/'current.json'
        self.binding = self.root/'target.json'
        self.destination = target(**read(self.binding)) if self.binding.is_file() else None
        self.record = read(self.pointer) if self.pointer.is_file() else None
        self.invalid_stamp = None
        if self.record:
            if not re.fullmatch(r'[0-9a-f]{32}',self.record['id']):
                raise ValueError('本地聊天任务记录中的编号有误')
            if self.record['phase']=='sending':
                self.write('uncertain','发送时服务已关闭。请核对聊天，片场不会自动重发。')

    @property
    def active(self):
        return bool(self.record and self.record['active'])

    @property
    def folder(self):
        return self.root/self.record['id']

    def preview(self,note,offer):
        """Allow a passive MP4 for the corresponding shot and exact submitted code.

        Never treat it as a trusted render, comparison or approval. A retired
        ticket may still have useful previews, so use the offer's batch.
        """
        ticket=offer.get('batch')
        key=offer.get('key')
        if (offer.get('source')!='Codex · 聊天' or not isinstance(ticket,str)
                or not re.fullmatch('[a-f0-9]{32}',ticket)
                or not isinstance(key,str) or not re.fullmatch('[a-f0-9]{64}',key)
                or type(note['n'])!=int or note['n'] not in note['targets']):
            return None
        try:
            folder=self.root/ticket/'试看'
            if not folder.is_dir() or folder.resolve()!=self.root.parent.resolve()/'chat'/ticket/'试看':
                return None
            file=chat.safe_file(folder,f"{note['n']:03}-{key}.mp4",1024**3)
            with file.open('rb') as stream:
                if stream.read(12)[4:8]==b'ftyp':return file
        except (OSError,ValueError,RuntimeError):
            pass  # Missing, moved or incomplete screeners never block review.
        return None

    def write(self,phase,message,**fields):
        row = dict(self.record or {},phase=phase,message=message,updated=time.time(),**fields)
        put_json(self.pointer,row)
        self.record = row

    def view(self):
        ticket=None
        if self.record:
            ticket={k:v for k,v in self.record.items()
                    if k not in ('selection','signature','hash','base','lastProgress')}
            if self.active:
                ticket['instruction']=chat.message(self.folder,ticket['count'],ticket['groups'],ticket.get('codes',[]))
        return dict(target=self.destination,ticket=ticket)

    def bind(self, payload):
        if self.active: raise Conflict('请先等本轮处理完毕或停止接收')
        if payload.get('confirmed') is not True: raise ValueError('请确认连接目标聊天')
        dst=target(payload.get('thread'),payload.get('title',''))
        put_json(self.binding,dst)
        self.destination=dst
        return self.view()

    def send(self,data,edit,payload,report):
        p = self.project
        if self.active: raise Conflict('已有聊天任务正在等待回复，请勿重复发送')
        if (not self.destination or payload.get('thread')!=self.destination['thread'] or
                payload.get('send') is not True or type(payload.get('frames')) is not bool or
                type(payload.get('references',False)) is not bool):
            raise ValueError('请刷新后确认目标聊天、批注和图片范围')
        rows=p.src.timeline(edit)['shots']
        notes=batch.select(data,edit,rows,payload.get('notes'))
        groups=batch.group_scopes(notes)
        targets=set().union(*(g['targets'] for g in groups))
        codes=[shot_code(row) for row in rows if row['n'] in targets]
        uid=uuid4().hex
        folder=self.root/uid
        report(2,'正在整理所选批注和图片')
        checksum=chat.prepare(folder,p.media,edit,rows,groups,payload,report)
        report(75,'正在把任务单发送到 Codex 聊天')
        with p.lock:
            p.media.rt.check()
            self.write('sending','正在发送到聊天',id=uid,active=True,base=data['current'],hash=checksum,
                       target=self.destination,started=time.time(),count=len(notes),
                       shots=len(codes),codes=codes,groups=len(groups),done=0,
                       selection=[n['id'] for n in notes],signature=signature(notes),
                       lastProgress=0,note=notes[0]['id'])
            self.invalid_stamp=None
        try:
            warning=enqueue(self.destination['thread'],chat.message(folder,len(notes),len(groups),codes),p.stop)
        except (OSError,ValueError,Cancelled) as exc:
            with p.lock:
                msg=str(exc) if isinstance(exc,ValueError) else '未确认送达，请先查看聊天。'
                self.write('uncertain',msg+' 片场不会自动重发。')
            if isinstance(exc,Cancelled): raise
            return self.record['message']
        with p.lock:
            self.write('queued','任务已排队。请打开目标聊天查看。' if warning else '已排队，等待聊天接手')
            return self.record['message']

    def stop(self, payload):
        if not self.active or payload.get('ticket')!=self.record['id'] or payload.get('confirmed') is not True:
            raise Conflict('请刷新后核对要停止接收的轮次')
        self.write('cancelled','片场已停止接收。若聊天仍在处理，请在聊天里停止。',active=False)
        return self.view()

    def receive(self):
        """Called under the project lock, between other local jobs. Never execute a draft."""
        p=self.project
        if not self.active or p.job['phase']=='running': return
        r=self.record
        uid=r['id']
        if not self.folder.is_dir() or self.folder.is_symlink() or self.folder.resolve().parent!=self.root.resolve():
            self.write('stale','找不到本轮任务目录，保留原剪辑。',active=False)
            return
        final=self.folder/chat.ANSWER
        progress=self.folder/chat.PROGRESS
        if not final.exists():
            if progress.is_file():
                try:
                    update=read(chat.safe_file(self.folder,chat.PROGRESS,4096))
                    count=update['done']
                    if (update['ticket']==uid and type(count)==int and 0<=count<=r['groups']
                            and isinstance(update['message'],str) and isinstance(update['at'],(int,float))
                            and update['at']>r.get('lastProgress',0)):
                        self.write('working',update['message'][:180],done=count,lastProgress=update['at'])
                except (OSError,ValueError,TypeError,KeyError,RecursionError,OverflowError):
                    pass  # The result is validated independently.
            return
        stamp = (final.stat().st_mtime_ns,final.stat().st_size)
        if self.invalid_stamp==stamp: return
        try:
            data=deepcopy(p.data)
            edit=ed.entry(data)['plan']
            # Recover a crash between the atomic edition commit and updating the receipt.
            if any(o.get('batch')==uid for n in data['notes'] for o in n['offers']):
                self.write('received','本轮回复已经收取',active=False,done=r['groups'])
                return
            rows=p.src.timeline(edit)['shots']
            notes=batch.select(data,edit,rows,r['selection'])
            if data['current']!=r['base'] or signature(notes)!=r['signature']:
                raise Conflict('已切换剪辑或修改所选批注，本轮回执另存，未覆盖现有方案。')
            if sha(chat.safe_file(self.folder,chat.REQUEST,64*1024*1024))!=r['hash']:
                raise Conflict('任务单已变动，未收取回执。')
            result=read(chat.safe_file(self.folder,chat.ANSWER,65536+128000*r['groups']+8192*r['count']))
            if (not isinstance(result,dict) or set(result)!={'ticket','hash','groups'} or
                    result['ticket']!=uid or result['hash']!=r['hash']):
                raise ValueError('回执与本轮任务单不符')
            results=batch.parse(batch.group_scopes(notes),{'groups':result['groups']})
            message=batch.save_round(p.media,edit,results,chat_id=uid)
            p.commit(data)
            self.write('received',message,active=False,done=r['groups'])
        except Conflict as exc:
            self.write('stale',str(exc),active=False)
        except (ValueError,KeyError,TypeError,RecursionError,OverflowError) as exc:
            self.invalid_stamp=stamp
            self.write('invalid','回执需要修正。'+str(exc)[:170])
