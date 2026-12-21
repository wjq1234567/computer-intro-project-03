"""An editable Film Set project with a continuous local recording and an optional insert."""
from array import array
import hashlib
import json
import re
import wave
from zipfile import ZipFile, ZIP_DEFLATED

from . import narrated
from .project import Project, Conflict, validate, read_rows, VIDEO_ID
from .render import FPS, ticks, segments, stamp, tool, run, digest


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as src:
        for chunk in iter(lambda:src.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


def load(path):
    path=path.resolve()
    spec=json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(spec,dict) or spec.get('format')!='filmset.audio/1':
        raise ValueError('不支持的录音项目')
    if not isinstance(spec.get('title'),str) or not spec['title'].strip(): raise ValueError('请填写项目名')
    # Only these named inputs belong to the recording project. No video discovery.
    files=[path.parent/'分镜.jsonl',path.parent/'旁白音频.m4a']
    if spec.get('after'): files.extend(path.parent/'待补片段'/p.name for p in files[:2])
    hashes=[sha(f) for f in files]
    if spec.get('audioHashes')!=hashes[1::2]:
        raise ValueError('录音内容发生了变化，请重新核对时间轴')
    return spec,files,digest([spec,hashes])


class Recording(Project):
    recorded=True

    def __init__(self,work,spec,files,identity):
        self.identity=identity
        self.source=files[1]
        self.after=spec.get('after')
        self.inserted=False
        self.takes={}
        self.stored={}
        self.durations={}
        self.cues={}
        self.configured=False
        if not tool(): raise ValueError('录音项目需要 FFmpeg')
        for i,path in enumerate(files[::2]):
            for raw in read_rows(path):
                uid=raw.get('unitId')
                if not isinstance(uid,str) or not re.fullmatch('[0-9]{1,6}',uid) or uid in self.durations:
                    raise ValueError('请使用唯一的数字镜号')
                row=validate(raw,recorded=True)
                self.durations[uid]=row['duration']
                self.cues[uid]=narrated.captions(dict(row,cues=raw.get('cues',[])))
                if i: self.stored[uid]=[row]
        self.ids=list(self.stored)
        main=[u for u in self.durations if u not in self.stored]
        if self.after and (self.after not in main or not self.ids):
            raise ValueError('找不到指定的补段位置或素材')
        self.next_id=main[main.index(self.after)+1] if self.after and self.after!=main[-1] else None
        self.cut=sum(round(self.durations[u]*FPS) for u in main[:main.index(self.after)+1]) if self.after else 0
        self.length=sum(round(self.durations[u]*FPS) for u in self.ids)
        super().__init__(work,files[0])
        if not self.configured: self.settings['voice']=True
        self.title=spec['title']
        self.takes['base']=self.prepare('base',self.source,sum(round(self.durations[u]*FPS) for u in main))
        if self.ids:
            self.extra=files[3]
            self.takes['insert']=self.prepare('insert',self.extra,self.length,exact=True)
            if self.inserted: self.join()

    def prepare(self,kind,source,frames,exact=False):
        """WAV is for browser scrubbing only. Movie and package use the original M4A."""
        wav=self.work/(kind+'.wav')
        if not wav.exists():
            tmp=self.work/'preview.tmp.wav'
            run([tool(),'-v','error','-xerror','-y','-i',str(source),'-map','0:a:0','-vn',
                 '-ar','48000','-ac','1','-c:a','pcm_s16le',str(tmp)],180)
            tmp.replace(wav)
        with wave.open(str(wav)) as f:
            diff=frames*48000//FPS-f.getnframes()
            if (exact and diff!=0) or not 0<=diff<4800:
                raise ValueError(f'{source} 与分镜时长不一致，请核对切点和尾帧')
            seconds=f.getnframes()/48000
            peaks=[]
            while block:=f.readframes(2400):
                values=array('h',block)
                peaks.append(round(max(abs(min(values)),max(values))/328))
        return dict(seconds=seconds,peaks=peaks)

    def join(self):
        if 'joined' in self.takes: return
        dst=self.work/'joined.m4a'
        at=self.cut*48000//FPS
        if not dst.exists():
            tmp=self.work/'track.tmp.m4a'
            graph=(f'[0:a]asplit=2[l][r];[l]atrim=end_sample={at},asetpts=PTS-STARTPTS[a];'
                   f'[r]atrim=start_sample={at},asetpts=PTS-STARTPTS[b];'
                   '[1:a]asetpts=PTS-STARTPTS[m];[a][m][b]concat=n=3:v=0:a=1[out]')
            run([tool(),'-v','error','-xerror','-y','-i',str(self.source),'-i',str(self.extra),
                 '-filter_complex',graph,'-map','[out]','-c:a','alac','-sample_fmt','s32p',str(tmp)],180)
            tmp.replace(dst)
        total=sum(round(t*FPS) for t in self.durations.values())
        self.takes['joined']=self.prepare('joined',dst,total)

    def audio(self):
        return self.work/'joined.m4a' if self.inserted else self.source

    def apply(self,e):
        if e['kind']=='settings': self.configured=True
        if e['kind']!='splice': return super().apply(e)
        # Preserve the inserted shots' individual edit histories across undo / redo.
        if e['insert']:
            rows={}
            for uid,versions in self.history.items():
                rows[uid]=versions
                if uid==self.after: rows.update(self.stored)
            self.history=rows
        else:
            self.stored={uid:self.history.pop(uid) for uid in self.ids}
        self.inserted=e['insert']
        self.rev+=1

    def change(self,op,data):
        if op!='splice': return super().change(op,data)
        with self.lock:
            if self.job['phase']=='running' or data.get('rev')!=self.rev: raise Conflict('请等当前任务完成并刷新核对')
            attach=data.get('insert')
            if not self.ids or data.get('after')!=self.after or type(attach)!=bool or attach==self.inserted:
                raise ValueError('请核对补段位置，不能重复插入或移除')
            if not attach and any(c['unitId'] in self.ids for c in self.reviews.values()):
                raise Conflict('补入镜头已有批注。为保留复核记录，请在新工作区测试撤回。')
            if attach: self.join()
            self.record('splice',insert=attach)
            return self.state()

    def asset_edits(self,uid,row,sync):
        if row['duration']!=self.durations[uid]: raise ValueError('原声项目已锁定时长，以免后续镜头错位')
        return super().asset_edits(uid,row,sync)

    def shots(self):
        rows=super().shots()
        for s in rows:
            s['cues']=narrated.captions(dict(s,cues=self.cues[s['unitId']]))
        return rows

    def media(self,shots,scope):
        parts=list(segments(shots,scope))
        if not parts: raise ValueError('没有这个镜头')
        code=digest([VIDEO_ID,narrated.CODE,self.identity,self.inserted,self.settings,
                     [(s['version'],s['start'],n,s['cues']) for s,n in parts]])
        path=self.work/'render'/(scope+'-'+code+'.mp4')
        return dict(name=path.name,ready=path.is_file(),seconds=sum(n for _,n in parts)/FPS,
                    size=path.stat().st_size if path.is_file() else 0)

    def render_movie(self,shots,scope,name,report):
        narrated.movie(self.work,shots,self.style,scope,self.settings,name,self.audio(),report)

    def state(self):
        with self.lock:
            out=super().state()
            key='joined' if self.inserted else 'base'
            extra=[dict(unitId=u,**{k:self.stored[u][-1][k] for k in ('title','spoken','duration')}) for u in self.ids]
            if self.ids and not self.inserted: out['allowed']=out['released']=False
            out['recording']=dict(after=self.after,next=self.next_id,cut=self.cut/FPS,inserted=self.inserted,
                                  length=self.length/FPS,rows=extra,track=key,seconds=self.takes[key]['seconds'])
            return out

    def export_row(self,uid,row):
        # Keep manually timed cues, including silent tails, when exporting this cut.
        return dict(super().export_row(uid,row),cues=narrated.captions(dict(row,cues=self.cues[uid])))

    def package(self):
        """Export the active edit, never replacing the three source files."""
        with self.lock:
            dst=self.work/f'材料-{self.rev}.zip'
            if dst.exists(): return dst
            txt=[self.title,'旁白稿','']
            md=['# '+self.title,'','| 镜号与时间 | 旁白原文 | 构图与动作 | 屏显、声音与剪辑 |','|---|---|---|---|']
            rows=self.shots()
            for s in rows:
                a=round(s['start']*FPS)
                t=lambda f:stamp(f)[3:].replace(',','.')
                if s['spoken']!=narrated.SILENT: txt.extend(['['+t(a)+']',s['spoken'],''])
                fields=[s['spoken'],s['composition'],s['motion']]
                md.append(f"| **{s['unitId']}** · {s['duration']:g} 秒<br>{t(a)}–{t(a+ticks(s))} | "+
                          ' | '.join(v.replace('\n','<br>').replace('|',r'\|') for v in fields)+' |')
            temp=dst.with_suffix('.tmp')
            with ZipFile(temp,'w') as z:
                z.write(self.audio(),'旁白音频.m4a')
                manifest=dict(format='filmset.audio/1',title=self.title,audioHashes=[sha(self.audio())])
                if self.ids and not self.inserted:
                    manifest.update(after=self.after)
                    manifest['audioHashes'].append(sha(self.extra))
                    z.write(self.extra,'待补片段/旁白音频.m4a')
                    extra=[self.export_row(u,self.stored[u][-1]) for u in self.ids]
                    script=''.join(json.dumps(s,ensure_ascii=False)+'\n' for s in extra)
                    z.writestr('待补片段/分镜.jsonl',script.encode('utf8'),compress_type=ZIP_DEFLATED)
                for name,data in [('旁白稿.txt','\n'.join(txt)),('分镜稿.md','\n'.join(md)),
                                  ('当前剪辑.film.json',json.dumps(manifest,ensure_ascii=False,indent=2)),
                                  ('分镜.jsonl',self.export()),('字幕.srt',narrated.srt(rows))]:
                    z.writestr(name,data.encode('utf-8-sig'),compress_type=ZIP_DEFLATED)
            temp.replace(dst)
            return dst
