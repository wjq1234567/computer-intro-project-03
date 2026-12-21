"""Lossless picture assembly, playback proofs and versioned review masters."""
from pathlib import Path
import tempfile

from ..render import digest
from . import score_cues,voice_mix,retime
from .runtime import Runtime,atomic,put_json
from .segments import Segments,frames,plan,changed
from .soundtrack import Soundtrack,check_sound
from .timeline import FPS,HZ,text,srt,schedule

MOV=['-movie_timescale',HZ,'-video_track_timescale',15360,'-movflags','+faststart']


def listing(rows,paths):
    lines=['ffconcat version 1.0']
    total=0
    for s in rows:
        f=paths[s['n']].resolve().as_posix().replace("'","'\\''")
        if '\n' in f or '\r' in f: raise ValueError('分镜路径中有非法换行')
        # Round the running duration, not every shot separately.
        start=round(total*1e6/FPS)
        total+=frames(s)
        duration=round(total*1e6/FPS)-start
        lines.extend([f"file '{f}'",f'duration {duration/1e6:.6f}'])
    return '\n'.join(lines)+'\n'


def chapters(timeline):
    rows=timeline['shots']
    return [s for i,s in enumerate(rows) if not i or s['part']!=rows[i-1]['part']]


def metadata(src,timeline):
    def escape(s):
        return ''.join('\\'+c if c in r'\=#;' else c for c in s.replace('\n',' ').replace('\r',''))
    lines=[';FFMETADATA1','title='+escape(src.title)]
    if src.metadata.is_file():
        head=text(src.metadata).split('[CHAPTER]',1)[0].strip().splitlines()
        if head and head[0]==lines[0]: lines=head
    parts=chapters(timeline)
    for i,part in enumerate(parts):
        end=parts[i+1]['start'] if i+1<len(parts) else timeline['total']
        lines.extend(['[CHAPTER]','TIMEBASE=1/1000',f"START={round(part['start']*1000)}",
                      f'END={round(end*1000)}','title='+escape(part['group'])])
    return '\n'.join(lines)+'\n'


def verify_master(info,timeline):
    vs,au=info['streams'][:2]
    if (int(vs['nb_frames'])!=round(timeline['total']*FPS) or vs['codec_name']!='h264' or
            vs['width']!=2560 or vs['height']!=1440 or vs['avg_frame_rate']!='30/1' or
            vs['pix_fmt']!='yuv420p' or
            any(vs.get(k)!='bt709' for k in ('color_space','color_transfer','color_primaries'))):
        raise ValueError('成片帧数、速率、尺寸或色彩校验失败')
    check_sound(au,round(timeline['total']*HZ),2,'aac')
    parts=chapters(timeline)
    if len(info['chapters'])!=len(parts) or any(
            abs(float(c['start_time'])-r['start'])>=.001 or c['tags']['title']!=r['group']
            for c,r in zip(info['chapters'],parts)):
        raise ValueError('成片章节标记校验失败')


class Media:
    def __init__(self,work,src):
        self.src=src
        self.rt=Runtime(work,src)
        self.work=self.rt.work
        self.segments=Segments(self.rt)
        self.audio=Soundtrack(self.rt)
        self.previews=self.work/'previews'
        self.render=self.work/'render'
        for folder in (self.previews,self.render): folder.mkdir(exist_ok=True)

    def key(self,edit):
        return digest([self.segments.renderer,self.src.identity,edit])

    def master(self,edit):
        if self.src.master and edit==plan(): return self.src.master
        return self.render/(self.key(edit)+'.mp4')

    def diff(self,before,after):
        return changed(self.segments.paths(before),self.segments.paths(after))

    def preview_name(self,edit,start,end):
        return f'{self.key(edit)}-{start:03}-{end:03}.mp4'

    def voice(self,edit):
        if retime.voice_key(edit):
            return voice_mix.files(self.audio,edit,score_cues.gather(self.src,self.segments,edit))[0]
        return self.audio.voice if edit['attached'] else self.src.voice

    def timeline(self,edit):
        table=self.src.timeline(edit)
        if not retime.voice_key(edit):return table
        manifest=voice_mix.files(self.audio,edit,score_cues.gather(self.src,self.segments,edit))[-1]
        return voice_mix.with_peaks(table,manifest)

    def sound(self,edit,report=lambda *args:None,*,cached_only=False,ids=None):
        if retime.voice_key(edit):
            cues=score_cues.gather(self.src,self.segments,edit)
            return voice_mix.prepare(self.audio,edit,self.src.timeline(edit),cues,report,cached_only=cached_only)
        if edit['attached']:
            if cached_only:return self.audio.stem,self.audio.mix
            return self.audio.stem,self.audio.prepare(True,report)
        if ids is not None:
            edit=plan(False,{str(n):edit['edits'][str(n)] for n in ids if str(n) in edit['edits']})
        cues=score_cues.gather(self.src,self.segments,edit)
        if not cues:return self.src.score,self.src.mix
        if cached_only:
            paths=score_cues.paths(self.audio,cues)
            if not all(p.is_file() for p in paths):raise ValueError('该次混音缓存缺失，请重新试绘')
            return paths
        return score_cues.prepare(self.audio,cues,report)

    def preview(self,edit,start,end,report=lambda *args:None,*,cached_only=False):
        """Join whole authored clips with an exact, local slice of the soundtrack."""
        dest=self.previews/self.preview_name(edit,start,end)
        if dest.is_file(): return dest
        timeline=self.src.timeline(edit)
        ids=[s['n'] for s in timeline['shots']]
        a,b=ids.index(start),ids.index(end)
        if b<a: raise ValueError('预览范围有误')
        rows=timeline['shots'][a:b+1]
        if cached_only:
            # A historical comparison must never execute an old proposal again.
            paths=self.segments.paths(edit)
            if any(not paths[n].is_file() for n in ids[a:b+1]): return None
        else:
            self.segments.ensure(edit,ids[a:b+1],report)
        first=round(rows[0]['start']*FPS)*HZ//FPS
        last=min(round(rows[-1]['end']*FPS)*HZ//FPS,round(timeline['total']*HZ))
        # Decode from one second before the in point to retain AAC priming.
        seek=max(0,first//HZ-1)
        aa,bb=first-seek*HZ,last-seek*HZ
        with tempfile.TemporaryDirectory(dir=self.previews) as tmp:
            local=(not cached_only and retime.voice_key(edit) and first==rows[0]['voice']['first']
                   and last-first==sum(r['voice']['samples'] for r in rows))
            if local:
                cues=score_cues.gather(self.src,self.segments,edit)
                mix=voice_mix.audition(self.audio,edit,timeline,rows,cues,Path(tmp))
                seek,aa,bb=0,0,last-first
            else:
                _,mix=self.sound(edit,report,cached_only=cached_only,ids=ids[a:b+1])
            bundle=Path(tmp)/'input.ffconcat'
            output=Path(tmp)/'sample.mp4'
            atomic(bundle,listing(rows,self.segments.paths(edit)))
            self.rt.ffmpeg(['-f','concat','-safe',0,'-i',bundle,'-ss',seek,'-i',mix,
                '-map','0:v:0','-map','1:a:0','-map_chapters',-1,'-c:v','copy','-c:a','aac','-b:a','256k',
                '-af',f'atrim=start_sample={aa}:end_sample={bb},asetpts=PTS-STARTPTS',*MOV,output])
            streams=self.rt.info(output)['streams']
            if int(streams[0]['nb_frames'])!=sum(map(frames,rows)):
                raise ValueError('审片样片帧数异常')
            check_sound(streams[1],last-first,2,'aac')
            output.replace(dest)
        return dest

    def proof_path(self,edit,n,at,png=False):
        clip=self.segments.paths(edit)[n]
        key=digest([clip.name,n,round(at*FPS),'frame']) if png else digest([clip.name,n,at,png])
        return self.previews/(key+('.png' if png else '.jpg'))

    def proof(self,edit,n,at,png=False):
        dest=self.proof_path(edit,n,at,png)
        if dest.is_file(): return dest
        row=next(r for r in self.src.timeline(edit)['shots'] if r['n']==n)
        clip=self.segments.paths(edit)[n]
        # Annotation positions are local frame indices, already rounded once.
        index=round(at*FPS) if png else round((row['start']+at)*FPS)-round(row['start']*FPS)
        frame=min(frames(row)-1,max(0,index))
        with tempfile.TemporaryDirectory(dir=self.previews) as tmp:
            out=Path(tmp)/dest.name
            self.rt.ffmpeg(['-ss',f'{max(0,frame/FPS-.00001):.9f}','-i',clip,'-an','-frames:v',1,
                            '-vf','scale=1280:720' if png else 'scale=640:360','-q:v',2,out])
            out.replace(dest)
        return dest

    def inspection_frames(self,edit,n,points,receive):
        """Decode one clip once, publishing only complete PNGs in timestamp order."""
        paths=[self.proof_path(edit,n,f/FPS,True) for f in points]
        missing=[i for i,path in enumerate(paths) if not path.is_file()]
        clip=self.segments.paths(edit)[n]
        cursor=0

        def publish():
            nonlocal cursor
            while cursor<len(paths) and paths[cursor].is_file():
                self.rt.check()
                receive(cursor,paths[cursor])
                cursor+=1

        publish()
        if len(missing)>1 and clip.is_file():
            with tempfile.TemporaryDirectory(dir=self.previews) as tmp:
                folder=Path(tmp)
                def tick():
                    for index,i in enumerate(missing):
                        file=folder/f'frame-{index:02}.png'
                        if file.is_file(): file.replace(paths[i])
                    publish()
                select='+'.join(f'eq(n,{points[i]})' for i in missing)
                try:
                    self.rt.ffmpeg(['-i',clip,'-an','-vf',f"select='{select}',scale=1280:720",
                                    '-frames:v',len(missing),'-fps_mode','passthrough','-threads',2,
                                    '-start_number','0','-atomic_writing','1',folder/'frame-%02d.png'],tick=tick)
                    tick()
                except ValueError as exc:
                    # Older FFmpeg builds may lack per-stream fps_mode or atomic_writing.
                    if not any(k in str(exc) for k in ('fps_mode','atomic_writing')): raise
        while cursor<len(points):
            self.rt.check()
            receive(cursor,self.proof(edit,n,points[cursor]/FPS,True))
            cursor+=1

    def export_tables(self,edit):
        timeline=self.timeline(edit)
        paths=self.segments.paths(edit)
        key=self.key(edit)
        prefix=self.render/key
        generated=[n for n,file in paths.items() if file!=self.src.clips.get(n)]
        put_json(prefix.with_suffix('.json'),dict(format='filmset.native.cut/1',source=self.src.identity,
            edition=key,plan=edit,rendered=generated,reused=len(paths)-len(generated),
            frames=round(timeline['total']*FPS),samples=round(timeline['total']*HZ),**timeline))
        atomic(prefix.with_suffix('.srt'),'\ufeff'+srt(timeline['cues']))
        atomic(prefix.with_suffix('.csv'),'\ufeff'+schedule(timeline['shots']))
        events=self.audio.events(edit['attached'])
        cues=score_cues.gather(self.src,self.segments,edit)
        if cues:events=score_cues.events(events,cues)
        if retime.voice_key(edit):events=retime.events(events,timeline)
        atomic(prefix.with_suffix('.tsv'),'\ufeff'+events)
        atomic(prefix.with_suffix('.ffmeta'),metadata(self.src,timeline))

    def assemble(self,edit,report=lambda *args:None):
        dst=self.master(edit)
        self.src.check_inputs()
        timeline=self.src.timeline(edit)
        if retime.voice_key(edit) and dst.is_file():self.sound(edit,report)
        if not dst.is_file():
            self.segments.ensure(edit,report=report)
            _,audio=self.sound(edit,report)
            report(87,'复用现有分镜，无损拼接视频流')
            with tempfile.TemporaryDirectory(dir=self.render) as tmp:
                stage=Path(tmp)
                bundle,meta,out=stage/'input.ffconcat',stage/'chapters.ffmeta',stage/'joined.mp4'
                atomic(bundle,listing(timeline['shots'],self.segments.paths(edit)))
                atomic(meta,metadata(self.src,timeline))
                self.rt.ffmpeg(['-f','concat','-safe',0,'-i',bundle,'-i',audio,'-i',meta,
                    '-map','0:v:0','-map','1:a:0','-map_metadata',2,'-map_chapters',2,'-c','copy',
                    '-metadata:s:v:0','language=zho','-metadata:s:a:0','language=zho',
                    '-metadata:s:v:0','handler_name=数学动画','-metadata:s:a:0','handler_name=中文旁白 · 立体声',
                    *MOV,'-max_interleave_delta',1500000,out])
                report(94,'校验总帧数、声轨、色彩和章节')
                verify_master(self.rt.info(out),timeline)
                self.rt.check()
                out.replace(dst)
        else:
            verify_master(self.rt.info(dst),timeline)
        self.export_tables(edit)
        return dst

    def verify(self,edit):
        """Check all PTS/DTS and compare untouched H.264 packets with the input master."""
        dest=self.render/(self.key(edit)+'.verified.json')
        with tempfile.TemporaryDirectory(dir=self.render) as tmp:
            request=Path(tmp)/'check.json'
            put_json(request,dict(master=str(self.master(edit)),
                table=str(self.render/(self.key(edit)+'.json')),
                base=str(self.src.master) if self.src.master else None,
                timeline=str(self.src.engine/'时间线.json')))
            self.rt.process([self.rt.python,'-B','-s',Path(__file__).with_name('verify.py').resolve(),request])
            request.with_suffix('.verified').replace(dest)
        return dest
