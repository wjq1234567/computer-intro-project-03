"""Offline rendering. All work files stay in the project workspace."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import wave
from uuid import uuid4

from PIL import Image
from . import art, motion, narration
from .tools import executable

ROOT = Path(__file__).resolve().parents[1]
FPS = 30
HZ = narration.RATE
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:24]

def tool():
    return executable('ffmpeg')

def ticks(s):
    return round(s['duration']*FPS)

def segments(shots,scope):
    remaining = 30*FPS if scope=='preview' else sum(map(ticks,shots))
    for s in shots:
        if remaining<=0: break
        if scope not in ('preview','full') and s['unitId']!=scope: continue
        n=min(remaining,ticks(s))
        yield s,n
        remaining-=n

def stamp(frames):
    ms=round(frames*1000/FPS)
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'

def srt(shots,scope):
    out,offset=[],0
    for i,(s,n) in enumerate(segments(shots,scope),1):
        out.append(f"{i}\n{stamp(offset)} --> {stamp(offset+n)}\n{s['spoken']}\n\n")
        offset+=n
    return ''.join(out)

def poster(work,s,style,force=False):
    dst = work/'frames'/(s['key']+'.png')
    if not force and dst.is_file(): return dst
    temp=dst.with_name(uuid4().hex+'.tmp')
    im=motion.pose(s,style)
    im.save(temp,'PNG',compress_level=3)
    temp.replace(dst)
    return dst

def run(args,timeout=60,cwd=None):
    r=subprocess.run(args,capture_output=True,timeout=timeout,creationflags=FLAGS,cwd=cwd)
    if r.returncode:
        raise RuntimeError(r.stderr.decode('utf8','replace')[-480:] or '子进程执行失败')
    return r.stdout

def voice_track(parts,tmp,work,ffmpeg,report):
    """Preserve the actual take and its pauses. Only the preview may end mid-shot."""
    out=tmp/'voice.wav'
    with wave.open(str(out),'wb') as wav:
        wav.setparams((1,2,HZ,0,'NONE',''))
        for j,(s,n) in enumerate(parts):
            report(16+int(j*9/len(parts)),'对齐旁白 · '+s['unitId'])
            pcm=narration.read_pcm(work,s,ffmpeg,run)
            if len(pcm)>2*round(HZ*ticks(s)/FPS):
                raise ValueError(s['unitId']+' 的录音长于镜头，请调整时长或重新导入。')
            length=round(HZ*n/FPS)*2
            wav.writeframesraw(pcm[:length].ljust(length,b'\0'))
    return out

def frame_at(s,style,i,still=None):
    """Use the same time mapping for interactive previews and encoded video."""
    end=ticks(s)-1 if s['scene']=='custom' and s['effect']=='animate' else min(round(ticks(s)*.72),58)
    if s['effect']=='still' or i>=end:
        return still if still is not None else motion.pose(s,style)
    if s['effect']=='fade':
        still=still if still is not None else motion.pose(s,style)
        base=Image.new('RGB',still.size,art.STYLES[style][1])
        return Image.blend(base,still,.2+.8*art.ease(i/end))
    return motion.pose(s,style,i/end)

def frames(s,style,still,count,caption):
    """Animate into the reviewed PNG, holding that exact image to the cut."""
    def finish(im):
        if caption: art.subtitle(im,s['spoken'])
        return im.tobytes()
    raw=finish(still.copy())
    for i in range(count):
        im=frame_at(s,style,i,still)
        yield raw if im is still else finish(im)

def encode(ffmpeg,tmp,still_path,s,style,n,caption,on_frame,dst):
    out=tmp/'scene.mp4'
    args=[ffmpeg,'-nostdin','-y','-hide_banner','-loglevel','error','-f','rawvideo',
          '-pix_fmt','rgb24','-s','1280x720','-r',str(FPS),'-i','pipe:0',
          '-c:v','libx264','-pix_fmt','yuv420p','-preset','veryfast','-crf','17',
          '-threads','4',str(out)]
    with (tmp/'errors.log').open('w+b') as log, Image.open(still_path) as still:
        p=subprocess.Popen(args,stdin=subprocess.PIPE,stderr=log,creationflags=FLAGS)
        try:
            for i,frame in enumerate(frames(s,style,still,n,caption)):
                if i%10==0: on_frame(i)
                p.stdin.write(frame)
            p.stdin.close()
            if p.wait(timeout=45): raise BrokenPipeError()
        except BrokenPipeError as exc:
            log.seek(0)
            raise RuntimeError('FFmpeg 编码失败：'+log.read().decode('utf8','replace')[-440:]) from exc
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            if not p.stdin.closed:
                p.stdin.close()
    out.replace(dst)

def movie(work,shots,style,scope,settings,name,report):
    ffmpeg=tool()
    if not ffmpeg:
        raise RuntimeError('找不到 FFmpeg。请安装后加入 PATH，或设置 FILMSET_FFMPEG。')
    parts=list(segments(shots,scope))
    total=sum(n for _,n in parts)
    if not total: raise ValueError('没有可渲染的分镜')
    with tempfile.TemporaryDirectory(dir=work) as d:
        tmp=Path(d)
        for i,(s,n) in enumerate(parts):
            report(1+int(i*12/len(parts)),'准备关键帧 · '+s['unitId'])
            poster(work,s,style)
        listing=tmp/'concat.txt'
        # FFmpeg resolves concat entries as URLs. Keep # and ? in parent paths out of URL parsing.
        args=[str(Path(ffmpeg).resolve()),'-nostdin','-y','-hide_banner','-loglevel','error','-f','concat','-safe','0','-i',listing.name]
        if settings['voice']:
            report(14,'正在对齐已有配音')
            audio=voice_track(parts,tmp,work,ffmpeg,report)
            args += ['-i',str(audio),'-c:a','aac','-b:a','160k']
        out=tmp/'output.mp4'
        cache=work/'segments'
        cache.mkdir(exist_ok=True)
        code=digest(Path(__file__).read_text(encoding='utf8'))
        lines=[]
        done=0
        for s,n in parts:
            captions=settings['captions']
            key=digest([code,s['key'],ticks(s),s['effect'],s['spoken'] if captions else None,n])
            dst=cache/(key+'.mp4')
            def on_frame(i):
                report(25+int(73*(done+i)/total),'合成视频 · '+s['unitId'])
            on_frame(0)
            if not dst.exists():
                encode(ffmpeg,tmp,poster(work,s,style),s,style,n,captions,on_frame,dst)
            lines.append(f"file '../segments/{key}.mp4'\nduration {n/FPS:.6f}\n")
            done+=n
        listing.write_text(''.join(lines),encoding='ascii')
        report(99,'封装 MP4')
        run(args+['-c:v','copy','-movflags','+faststart',str(out)],180,cwd=tmp)
        out.replace(work/'render'/name)
