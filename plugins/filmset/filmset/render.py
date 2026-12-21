"""Offline rendering. All work files stay in the project workspace."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import wave
from array import array
from uuid import uuid4

from PIL import Image
from . import art, motion
from .tools import executable

ROOT = Path(__file__).resolve().parents[1]
FPS = 30
HZ = 16000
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
    """Reuse raw spoken sentences. Fit overruns with tempo changes, never change pitch."""
    cache=work/'speech'
    todo={}
    for shot,n in parts:
        key=digest(shot['spoken'])
        if not (cache/(key+'.wav')).is_file():
            todo[key]={'text':shot['spoken'],'path':str(tmp/(key+'.wav'))}
    if todo:
        f=tmp/'lines.json'
        f.write_text(json.dumps(list(todo.values()),ensure_ascii=False),encoding='utf8')
        try:
            run(['powershell.exe','-NoProfile','-NonInteractive','-File',str(ROOT/'filmset/voice.ps1'),str(f)],180)
            for key,item in todo.items():
                src=Path(item['path'])
                with wave.open(str(src)) as wav:
                    if not wav.getnframes(): raise ValueError('空音频')
                src.replace(cache/src.name)
        except Exception as exc:
            raise RuntimeError('中文配音失败。请检查 Windows 中文语音包和脚本权限，或关闭配音再试。'+str(exc)[:140]) from exc
    out=tmp/'voice.wav'
    with wave.open(str(out),'wb') as wav:
        wav.setparams((1,2,HZ,0,'NONE',''))
        for j,(s,n) in enumerate(parts):
            report(16+int(j*9/len(parts)),'对齐旁白 · '+s['unitId'])
            src=cache/(digest(s['spoken'])+'.wav')
            with wave.open(str(src)) as f:
                if f.getparams()[:3]==(1,2,HZ):
                    pcm=f.readframes(f.getnframes())
                else:
                    pcm=run([ffmpeg,'-v','error','-i',str(src),'-ar',str(HZ),'-ac','1','-f','s16le','-'])
            data=array('h',pcm)
            end=len(data)
            while end>0 and abs(data[end-1])<70: end-=1
            if not end: raise RuntimeError(s['unitId']+' 的语音为空，请修改旁白或关闭配音。')
            pcm=data[:end+500].tobytes()
            size=round(HZ*ticks(s)/FPS)
            tempo=(len(pcm)//2)/(size-2000)
            if tempo>1.0:
                if tempo>2.0:
                    raise ValueError(s['unitId']+' 的旁白过长，请延长镜头或缩短文字。')
                (tmp/'clip.raw').write_bytes(pcm)
                pcm=run([ffmpeg,'-v','error','-f','s16le','-ar',str(HZ),'-ac','1','-i',str(tmp/'clip.raw'),
                         '-af',f'atempo={tempo:.5f}','-f','s16le','-'])
            length=round(HZ*n/FPS)*2
            wav.writeframesraw((bytes(1400)+pcm)[:length].ljust(length,b'\0'))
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
            report(14,'正在合成中文旁白')
            audio=voice_track(parts,tmp,work,ffmpeg,report)
            args += ['-i',str(audio),'-c:a','aac','-b:a','96k']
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
