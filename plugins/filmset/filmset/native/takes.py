"""Local voice takes and reversible, per-cut narration drafts."""
import math
import re
import tempfile
import wave
from pathlib import Path

from ..project import Conflict
from ..recording import sha
from ..render import digest
from . import pauses,retime
from .retime import cue_id
from .runtime import put_json
from .segments import plan
from .timeline import HZ,read,shot_code

MAX_BYTES=64*1024*1024
MAX_SECONDS=300
MIN_SAMPLES=HZ//20
DRAFT_ACTIONS={'voice-stage','voice-undo','voice-original','voice-discard','voice-balance','voice-unbalance','voice-pauses'}
RENDER_ACTIONS={'voice-align','voice-apply'}


def container(data):
    # Never pass a browser-supplied name, URL, playlist or command to FFmpeg.
    if data[:4] in (b'RIFF',b'RF64') and data[8:12]==b'WAVE':return 'wav'
    if data[4:8]==b'ftyp':return 'mov'
    if data.startswith(b'fLaC'):return 'flac'
    if data.startswith(b'OggS'):return 'ogg'
    if data.startswith(b'\x1aE\xdf\xa3'):return 'matroska'
    if data.startswith(b'ID3'):return 'mp3'
    if len(data)>2 and data[0]==255 and data[1]&224==224:
        return 'mp3' if data[1]&6 else 'aac'
    raise ValueError('无法识别录音，请使用 WAV、M4A、MP3、AAC、FLAC、OGG 或 WebM')


def recording(audio,key,*,verify=False):
    if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{64}',key):
        raise ValueError('无效的配音编号')
    path=audio.audio/'takes'/(key+'.wav')
    if not path.is_file() or (verify and sha(path)!=key):
        raise ValueError('本地录音已缺失或被改动，请重新导入')
    return path


def ingest(audio,raw):
    if not 0<len(raw)<=MAX_BYTES:raise ValueError('请选择 64 MB 以内的录音')
    fmt=container(raw)
    depth=audio.src.dubbing['depth']
    folder=audio.audio/'takes'
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as name:
        tmp=Path(name)
        upload,pcm,output=tmp/'input.bin',tmp/'mono.pcm',tmp/'take.wav'
        upload.write_bytes(raw)
        try:
            audio.rt.ffmpeg(['-protocol_whitelist','file','-f',fmt,'-i',upload,
                '-map','0:a:0','-vn','-sn','-dn','-map_metadata','-1','-t',MAX_SECONDS+1,
                '-ar',HZ,'-ac',1,'-f',f's{depth}le',pcm],timeout=90)
        except ValueError as err:
            raise ValueError('录音无法解码，请检查文件是否完整或改用 WAV 格式') from err
        count=pcm.stat().st_size//(depth//8)
        if not MIN_SAMPLES<=count<=MAX_SECONDS*HZ:
            raise ValueError('单条录音长度应在 0.05 秒到 5 分钟之间')
        with wave.open(str(output),'wb') as w:
            w.setparams((1,depth//8,HZ,0,'NONE',''))
            w.writeframes(pcm.read_bytes())
        key=sha(output)
        saved=folder/(key+'.wav')
        if not saved.exists() or sha(saved)!=key:output.replace(saved)
    return dict(audio=key,samples=count,rate=HZ)


def checked(audio,take):
    path=recording(audio,take.get('audio'),verify=True)
    with wave.open(str(path),'rb') as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,audio.src.dubbing['depth']//8,HZ):
            raise ValueError('配音格式与工程不符')
        a,b=take.get('start'),take.get('end')
        if (type(a)!=int or type(b)!=int or a<0 or b>w.getnframes() or b-a<MIN_SAMPLES):
            raise ValueError('裁剪范围超出了录音，或选段不足 0.05 秒')
    return path


def repair_settings(audio,take,value):
    """Keep a dry source for further changes. The mixer uses the normal,
    already auditioned WAV, so older projects and exports need no DSP."""
    if (not isinstance(value,dict) or type(value.get('version')) is not int or value['version']!=1
            or type(value.get('level')) is not int or value['level'] not in (1,2,3)):
        raise ValueError('不支持的录音修复设置')
    regions=value.get('regions')
    gain=value.get('dbGain')
    if (not isinstance(regions,list) or len(regions)>256
            or gain is not None and (type(gain) not in (int,float) or not -9<=gain<=9 or not math.isfinite(gain))
            or not regions and not gain):
        raise ValueError('请检查修复范围或匹配音量')
    source=value.get('source')
    dry=checked(audio,dict(take,audio=source))
    wet=recording(audio,take['audio'])
    with wave.open(str(dry),'rb') as a,wave.open(str(wet),'rb') as b:
        length=a.getnframes()
        if length!=b.getnframes():
            raise ValueError('修复前后的录音长度不一致')
    previous=0
    for entry in regions:
        if (not isinstance(entry,list) or len(entry)!=3 or any(type(i) is not int for i in entry)
                or not previous<=entry[0]<entry[1]<=length or entry[2] not in (0,1,2)):
            raise ValueError('修复标记超出范围或有重叠')
        previous=entry[1]
    result=dict(version=1,source=source,level=value['level'],regions=regions,dbGain=gain)
    if 'balance' in value:
        if value['balance'] is not True or not gain:
            raise ValueError('请检查音量调整值')
        result['balance']=True
    return result


class Draft:
    """Takes are a separate local draft until the user approves a preview."""
    def __init__(self,media,edit):
        if not getattr(media.src,'dubbing',None) or edit['attached']:
            raise ValueError('请打开带独立旁白的按镜配音工程')
        self.media=media
        self.src=media.src
        self.edit=edit
        self.saved=edit.get('takes',{})
        self.saved_gaps=edit.get('pauses',{})
        self.base=media.key(edit)
        # Drawing-only revisions can share a draft. The preview and token still
        # bind the exact drawing cut, so stale previews cannot be applied.
        self.file=media.audio.audio/'drafts'/(digest([self.src.identity,retime.voice_key(edit) or {}])+'.json')
        self.levels=self.file.with_suffix('.levels')
        self.changes=read(self.file) if self.file.is_file() else {}
        self.token=digest([self.base,self.changes])

    def require(self,payload):
        if payload.get('draft')!=self.token:
            raise Conflict('剪辑或配音草稿已经变化，请刷新后再操作')

    def candidate(self):
        takes=dict(self.saved)
        gaps=dict(self.saved_gaps)
        for key,value in self.changes.items():
            target=takes
            if key.endswith(':pause'):
                key=key.removesuffix(':pause')
                target=gaps
            if value:target[key]=value
            else:target.pop(key,None)
        return plan(False,self.edit['edits'],takes=takes,pauses=gaps)

    def stage_pauses(self,items):
        pairs=pauses.boundaries(self.src.base)
        inner=pauses.sentences(self.src.base)
        if not isinstance(items,list) or not 0<len(items)<=len(pairs)+len(inner):
            raise ValueError('请选择要调整的停顿')
        pending={}
        for p in items:
            if not isinstance(p,dict) or any(type(p.get(k)) is not int for k in ('n','next','frames')):
                raise ValueError('请检查镜号和停顿长度')
            n=p['n']
            if n==p['next']:
                if any(type(p.get(k)) is not int for k in ('k','nextK')):
                    raise ValueError('请选择同一镜的相邻两句')
                target=cue_id(n,p['k'])
                gap=inner.get(target)
                if not gap or gap['nextK']!=p['nextK']:raise ValueError('两句之间没有可调的空白')
            else:
                target=str(n)
                gap=pairs.get(n)
                if not gap or gap['next']!=p['next'] or 'k' in p or 'nextK' in p:
                    raise ValueError('请选择相邻镜头')
            if target in pending:raise ValueError('请勿重复提交同一处停顿')
            pauses.check(gap,p['frames'])
            pending[target]=p['frames']
        for target,frames in pending.items():
            key=f'{target}:pause'
            if frames==self.saved_gaps.get(target,0):self.changes.pop(key,None)
            else:self.changes[key]=frames

    def previous_levels(self):
        if not self.changes or not self.levels.is_file():return {}
        record=read(self.levels)
        return record['before'] if record['after']==self.token else {}

    def balance(self,payload):
        # Bind the rendered WAV to the existing dry recording, trim and pop
        # settings. Never let a volume adjustment rewrite captions or timing.
        items=payload.get('items')
        if not isinstance(items,list) or not 0<len(items)<=len(self.changes):
            raise ValueError('请选择要平衡音量的配音草稿')
        changed={}
        for item in items:
            if not isinstance(item,dict) or any(type(item.get(k)) is not int for k in ('n','k')):
                raise ValueError('请选择旁白句子')
            key=cue_id(item['n'],item['k'])
            old=self.changes.get(key)
            if not old or key in changed:raise ValueError('请选择不同的配音草稿')
            gain=item.get('gain')
            if type(gain) not in (float,int) or not -9<=gain<=9:
                raise ValueError('音量调整应在 ±9 分贝以内')
            take=dict(old,audio=item.get('audio'))
            checked(self.media.audio,take)
            fx=take.pop('repair',dict(version=1,source=old['audio'],level=2,regions=[]))
            settings=dict(fx,dbGain=gain or None)
            settings.pop('balance',None)
            if gain:settings['balance']=True
            if gain or settings['regions']:
                take['repair']=repair_settings(self.media.audio,take,settings)
            elif take['audio']!=settings['source']:
                raise ValueError('还原音量时应使用修复前的录音')
            if take==old:raise ValueError('这句的音量没有变化')
            changed[key]=take
        return changed

    def stage(self,action,payload):
        self.require(payload)
        previous=None
        if action=='voice-discard':self.changes.clear()
        elif action=='voice-pauses':self.stage_pauses(payload.get('items'))
        elif action=='voice-balance':
            changed=self.balance(payload)
            previous={key:self.changes[key] for key in changed}
            self.changes.update(changed)
        elif action=='voice-unbalance':
            restored=self.previous_levels()
            if not restored:raise Conflict('没有可撤销的音量调整，请刷新后检查草稿')
            for take in restored.values():
                checked(self.media.audio,take)
                if 'repair' in take:repair_settings(self.media.audio,take,take['repair'])
            self.changes.update(restored)
        else:
            n,k=payload.get('n'),payload.get('k')
            if type(n)!=int or type(k)!=int:raise ValueError('请选择旁白句子')
            cue=next((q for q in self.src.base['cues'] if q['n']==n and q['k']==k),None)
            if not cue:raise ValueError('找不到原始旁白')
            key=cue_id(n,k)
            if action=='voice-stage':
                txt=payload.get('text',cue['text'])
                if not isinstance(txt,str) or not txt.strip() or len(txt)>300 or any(c in txt for c in '\r\n\x00'):
                    raise ValueError('请填写 1–300 字的单行字幕')
                take={field:payload.get(field) for field in ('audio','start','end')}
                take['text']=txt.strip()
                checked(self.media.audio,take)
                if 'repair' in payload:
                    take['repair']=repair_settings(self.media.audio,take,payload['repair'])
            elif action=='voice-undo':take=self.saved.get(key)
            elif action=='voice-original':take=None
            else:raise ValueError('未知的配音操作')
            if take==self.saved.get(key):self.changes.pop(key,None)
            else:self.changes[key]=take
        self.src.timeline(self.candidate())  # Never persist an invalid clock.
        if previous:
            # One atomic draft write for the entire batch. An interrupted
            # write cannot make an undo applicable to a different draft.
            put_json(self.levels,dict(after=digest([self.base,self.changes]),before=previous))
        if self.changes:put_json(self.file,self.changes)
        else:self.clear()

    def clear(self):
        self.file.unlink(missing_ok=True)
        self.levels.unlink(missing_ok=True)

    def windows(self):
        """An affected boundary needs both shots. Merge overlapping previews."""
        selected={int(k.split(':')[0]) for k in self.changes}
        ids=[r['n'] for r in self.src.base['shots']]
        windows=[]
        for i,n in enumerate(ids):
            if n not in selected:continue
            if not windows or windows[-1][-1]!=n:windows.append([n])
            if f'{n}:pause' in self.changes:windows[-1].append(ids[i+1])
        return windows

    def view(self):
        before=self.src.timeline(self.edit)
        candidate=self.candidate()
        after=self.src.timeline(candidate)
        lines=[]
        for orig,cur,new in zip(self.src.base['cues'],before['cues'],after['cues']):
            n,k=orig['n'],orig['k']
            key=cue_id(n,k)
            if key in self.saved or key in self.changes:
                lines.append(dict(n=n,k=k,changed=key in self.changes,applied=key in self.saved,
                    take=candidate.get('takes',{}).get(key),text=new['text'],original=orig['text'],
                    oldStart=cur['a'],oldEnd=cur['b'],start=new['a'],end=new['b']))
        rows=[]
        old={r['n']:r for r in before['shots']}
        new={r['n']:r for r in after['shots']}
        for members in self.windows():
            n,last=members[0],members[-1]
            name=self.media.preview_name(candidate,n,last)
            rows.append(dict(n=n,last=last,members=members,oldStart=old[n]['start'],oldEnd=old[last]['end'],
                start=new[n]['start'],end=new[last]['end'],
                preview=name if (self.media.previews/name).is_file() else None))
        gaps=pauses.describe(self.src.base,before,after,self.saved_gaps,candidate.get('pauses',{}))
        inner=pauses.describe(self.src.base,before,after,self.saved_gaps,candidate.get('pauses',{}),inside=True)
        count=sum(p['changed'] for p in gaps+inner)
        return dict(token=self.token,lines=lines,shots=rows,count=len(self.changes)-count,total=after['total'],repairVersion=1,
                    pauses=gaps,sentencePauses=inner,pauseCount=count,
                    balanceVersion=1,undoBalance=len(self.previous_levels()),
                    ready=bool(rows) and all(v['preview'] for v in rows),maxBytes=MAX_BYTES,
                    maxSeconds=MAX_SECONDS,minSamples=MIN_SAMPLES)

    def prepare(self,payload,report,*,apply=False):
        self.require(payload)
        if not self.changes:raise ValueError('请先暂存需要修改的句子或停顿')
        candidate=self.candidate()
        for take in candidate.get('takes',{}).values(): checked(self.media.audio,take)
        windows=self.windows()
        gaps=sum(k.endswith(':pause') for k in self.changes)
        lines=len(self.changes)-gaps
        label=' · '.join(filter(None,[f'重配 {lines} 句' if lines else '',f'调整 {gaps} 处停顿' if gaps else '']))
        if apply:
            if payload.get('confirmed') is not True or not self.view()['ready']:
                raise ValueError('请先生成并确认当前草稿的声画对齐试看')
            return candidate,f'{label} · {sum(map(len,windows))} 镜'
        report(3,'按录音和镜间停顿计算动画、字幕和声音的位置')
        self.media.segments.ensure(candidate,report=report)
        for i,ids in enumerate(windows):
            code=shot_code(self.src.all[ids[0]])
            if len(ids)>1:code+=' → '+shot_code(self.src.all[ids[-1]])
            report(63+int(35*i/len(windows)),f'混合分轨，合成 {code} 镜对齐试看')
            self.media.preview(candidate,ids[0],ids[-1],report)
        summary='、'.join(filter(None,[f'{lines} 句' if lines else '',f'{gaps} 处停顿' if gaps else '']))
        return f'已对齐 {summary}，请试听后决定是否另存新版本'
