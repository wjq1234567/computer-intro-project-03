"""Render an existing recording against a locked picture timeline, without TTS."""
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import os
import re
import subprocess
import tempfile

from PIL import Image
from . import art
from .render import FPS, FLAGS, digest, frame_at, poster, run, segments, stamp, ticks, tool

CODE = digest(Path(__file__).read_text(encoding='utf8'))
SILENT = '〔无旁白〕'


def phrases(text):
    """Prefer breathing points, and keep short formulae together."""
    if text==SILENT: return []
    out=[]
    while len(text)>30:
        cuts=[m.end() for m in re.finditer('[，。？！；：、]',text[:30]) if m.end()>=7 and len(text)-m.end()>=5]
        if not cuts:
            cuts=[i for i,c in enumerate(text[:30]) if i>=10 and '\u4e00'<=c<='\u9fff']
        if not cuts and len(text)<=48: break
        cut=min(cuts,key=lambda i:abs(20-i)) if cuts else 24
        out.append(text[:cut])
        text=text[cut:]
    out.append(text)
    return out


def display(words):
    # Some Windows Chinese typefaces do not include superscript letters.
    for a,b in [('⁻²ˣ','^(−2x)'),('²ˣ','^(2x)'),('⁻ˣ','^(−x)'),('⁻ᵗ','^(−t)'),
                ('ˣ','^x'),('ᵗ','^t'),('₀','0'),('‴','′′′')]:
        words=words.replace(a,b)
    return words


def captions(row):
    """Local, frame-based cues. Edited subtitles can fall back to new phrase lengths."""
    text=row['spoken']
    if text==SILENT: return []
    cues=row.get('cues',[])
    if cues and ''.join(c['text'] for c in cues)==text:
        last=0
        for c in cues:
            if not (isinstance(c['text'],str) and c['text'].strip() and
                    type(c['start'])==type(c['end'])==int and last<=c['start']<c['end']<=ticks(row)):
                raise ValueError('字幕时间越界或重叠')
            last=c['end']
        return cues
    items=phrases(text)
    cues=[]
    pos=start=0
    for part in items:
        pos+=len(part)
        end=round(pos*ticks(row)/len(text))
        cues.append(dict(start=start,end=end,text=part))
        start=end
    return cues


def srt(shots):
    out=[]
    offset=0
    for s in shots:
        for c in captions(s):
            out.append(f"{len(out)+1}\n{stamp(offset+c['start'])} --> {stamp(offset+c['end'])}\n{c['text'].strip()}\n\n")
        offset+=ticks(s)
    return ''.join(out)


def last_motion(s):
    if s['effect']=='still': return 0
    if s['scene']!='custom' or s['effect']=='fade': return min(round(ticks(s)*.72),58)
    if 'base' in s['design']: return ticks(s)-1
    layers=s['design']['layers']
    end=max((k['t'] for l in layers for part in [l,*l.get('parts',[])] for k in part.get('keys',[])),default=0)
    return min(ticks(s)-1,int(end*(ticks(s)-1)+.9999))


def encode(work,ffmpeg,s,style,n,cues,dst):
    """The PNG is the exact settled pose. Encode held poses only once in Python."""
    with tempfile.TemporaryDirectory(dir=work) as folder:
        out=Path(folder)/'part.mp4'
        args=[ffmpeg,'-nostdin','-v','error','-f','rawvideo','-pix_fmt','rgb24',
              '-s','1280x720','-r',str(FPS),'-i','pipe:0','-c:v','libx264','-pix_fmt','yuv420p',
              '-preset','veryfast','-crf','17','-threads','2','-bf','0','-video_track_timescale','90000',str(out)]
        with Image.open(poster(work,s,style)) as still, (Path(folder)/'errors').open('w+b') as log:
            still.load()
            hold=last_motion(s)
            proc=subprocess.Popen(args,stdin=subprocess.PIPE,stderr=log,creationflags=FLAGS)
            try:
                previous=None
                for i in range(n):
                    words=next((c['text'] for c in cues if c['start']<=i<c['end']),'')
                    key=(min(hold,i),words)
                    if previous!=key:
                        im=frame_at(s,style,i,still) if i<hold else still.copy()
                        if words: art.subtitle(im,display(words.strip()))
                        pixels=im.tobytes()
                        previous=key
                    proc.stdin.write(pixels)
                proc.stdin.close()
                if proc.wait(timeout=45): raise BrokenPipeError()
            except BrokenPipeError as exc:
                log.seek(0)
                raise RuntimeError('录音分镜合成失败 '+log.read().decode('utf8','replace')[-320:]) from exc
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if not proc.stdin.closed: proc.stdin.close()
        out.replace(dst)


def movie(work,shots,style,scope,settings,name,audio,report):
    ffmpeg=tool()
    if not ffmpeg: raise ValueError('找不到 FFmpeg')
    parts=list(segments(shots,scope))
    cache=work/'segments'
    cache.mkdir(exist_ok=True)
    lines=[]
    pending={}
    total=sum(n for _,n in parts)
    done=0
    for i,(s,n) in enumerate(parts):
        report(int(10*i/len(parts)),'核对关键帧 · '+s['unitId'])
        poster(work,s,style)
        cues=captions(s) if settings['captions'] else []
        key=digest([CODE,s['key'],n,ticks(s),s['effect'],cues])
        dst=cache/(key+'.mp4')
        if dst.exists(): done+=n
        elif dst not in pending: pending[dst]=(work,ffmpeg,s,style,n,cues,dst)
        lines.append(f"file '../segments/{key}.mp4'\n")
    # Keep only one task per worker queued so cancelling a long recording is bounded.
    if pending:
        jobs={}
        workers=min(5,max(1,(os.cpu_count() or 2)//3),len(pending))
        with ProcessPoolExecutor(max_workers=workers) as pool:
            while pending or jobs:
                while pending and len(jobs)<workers:
                    args=pending.pop(next(iter(pending)))
                    jobs[pool.submit(encode,*args)]=args[2]['unitId'],args[4]
                report(10+int(86*done/total),'合成画面 · '+next(iter(jobs.values()))[0])
                finished,_=wait(jobs,timeout=.6,return_when=FIRST_COMPLETED)
                for future in finished:
                    future.result()
                    done+=jobs.pop(future)[1]
    report(97,'按原速合入录音' if settings['voice'] else '封装画面')
    with tempfile.TemporaryDirectory(dir=work) as folder:
        tmp=Path(folder)
        (tmp/'parts.txt').write_text(''.join(lines),encoding='ascii')
        args=[ffmpeg,'-nostdin','-v','error','-f','concat','-safe','0','-i','parts.txt']
        if settings['voice']:
            # Slice once per export. Never pad or re-encode the narration shot by shot.
            args+=['-ss',str(parts[0][0]['start']),'-i',str(audio),'-map','0:v:0','-map','1:a:0',
                   '-af',f'apad,atrim=end_sample={total*48000//FPS}','-c:a','aac','-b:a','192k']
        run(args+['-c:v','copy','-movflags','+faststart','film.mp4'],240,cwd=tmp)
        report(99,'保存视频')
        (tmp/'film.mp4').replace(work/'render'/name)
