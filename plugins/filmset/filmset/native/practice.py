"""Generate a tiny, self-contained native project in a separate practice workspace."""
import hashlib
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np

from ..recording import sha
from ..render import ROOT, FLAGS, run, tool
from ..tools import executable
from .dubbing import _peaks
from .media import Media
from .segments import plan
from .runtime import put_json
from .soundtrack import mix_graph
from .timeline import HZ, Source, validate, validate_dubbing

PACK = ROOT / 'demo' / 'sound'
FILES = ('ink.py', 'film.py', 'render.py', 'objects.py')
TITLE = '看见声音'
DESC = '声音实验.native.json'
LINES = [
    ('纯音', '这是一个纯音。', '看，波形在不断重复。'),
    ('振幅', '保持频率不变。', '振幅越大，听起来越响。'),
    ('频率', '再让它振动得更快。', '听，音调升高了。')
]


def transcode(ff, *args):
    return run([ff, '-hide_banner', '-nostdin', '-v', 'error', '-y', *map(str, args)])


def speech(tmp, ff, timeline):
    """Use only the system voice, with empty, recordable cues when it is unavailable."""
    pcm = np.zeros(timeline['dubbing']['samples'], dtype='<i2')
    silent = '未使用系统语音。练习保留可录制的空白旁白、字幕和合成音效。'
    if os.name != 'nt':
        print(silent, flush=True)
        return pcm
    rows = [dict(text=c['text'], path=str(tmp / f'line-{i}.wav'))
            for i, c in enumerate(timeline['cues'])]
    todo = tmp / 'narration.json'
    put_json(todo, rows)
    try:
        run(['powershell.exe', '-NoProfile', '-NonInteractive', '-File',
             str(ROOT / 'filmset' / 'voice.ps1'), str(todo)], timeout=60)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        print(silent, flush=True)
        return pcm
    for line, cue in zip(rows, timeline['cues']):
        first, end = round(cue['a'] * HZ), round(cue['b'] * HZ)
        buf = transcode(ff, '-i', line['path'], '-ac', 1, '-ar', HZ, '-f', 'f32le', '-')
        x = np.frombuffer(buf, dtype='<f4')
        loud = np.flatnonzero(abs(x) > .0018)
        if not len(loud):
            continue
        x = x[max(0,loud[0]-900):loud[-1]+2600]
        if len(x) > end-first-1400:
            # Fit only the disposable computer voice. Real takes are never stretched.
            rate = len(x) / (end-first-2200)
            x.tofile(tmp/'raw.pcm')
            x = np.frombuffer(transcode(ff, '-f','f32le','-ar',HZ,'-ac',1,'-i',tmp/'raw.pcm',
                                         '-af',f'atempo={rate:.6f}','-f','f32le','-'), dtype='<f4')
        x = x[:end-first-150]
        x = x * min(.67/max(.0001,abs(x).max()), .115/max(.0001,np.mean(x*x)**.5))
        x[-min(180,len(x)):] *= np.linspace(1,0,min(180,len(x)))
        pcm[first:first+len(x)] = np.rint(x*32767).astype('<i2')
    return pcm


def timeline_for_practice():
    rows, cues = [], []
    for j,(name, a, b) in enumerate(LINES):
        start = j*5
        rows.append(dict(n=j+1, code=f'{j+1:02}', start=start, end=start+5, title=name, part=1,
                         group='声音实验室', chap='声音实验室', text=a+b,
                         shot='十毫秒波形窗口，标注频率和相对振幅。', notes='观察波形与提示音如何对应。',
                         subs=[start+.28, start+2.35]))
        for k,(left, right, line) in enumerate(((.28,2.10,a),(2.35,4.69,b))):
            cues.append(dict(n=j+1,k=k,a=start+left,b=start+right,text=line))
    duration = len(rows)*5
    validate(rows,cues,duration)
    return dict(shots=rows,cues=cues,total=duration,
                dubbing=dict(rate=HZ,depth=16,samples=duration*HZ,window=960))


def effects(total):
    """Tone bursts follow the amplitude and frequency shown in the lesson."""
    t = np.arange(total*HZ) / HZ
    def smooth(x):
        x = np.clip(x,0,1)
        return x*x*(3-2*x)
    amplitude = .38 + .46*smooth((t-5.65)/3.25)
    hz = 440 + 220*smooth((t-10.7)/3)
    gate = np.zeros(len(t))
    for center in (1.93,4.55,6.93,9.55,11.93,14.55):
        gate += smooth((.255-abs(t-center))/.12)
    y = .112*amplitude*gate*np.sin(2*math.pi*np.cumsum(hz)/HZ)
    return np.column_stack([y,y]).astype('<f4')


def music(destination):
    """Short procedural loops owned by the practice workspace, with no media downloads."""
    destination.mkdir(parents=True)
    entries = []
    presets = [('mist','远岚','柔和长音',[50,57,62,66,69,64,61,57],3.8),
               ('dew','清露','铃声点缀',[74,69,66,62,69,73,71,66],1.7),
               ('orbit','环行','低音脉冲',[45,52,57,59,60,55,50,52],2.5)]
    for j,(key,name,style,notes,length) in enumerate(presets):
        # Fold each note's decay into the next cycle so the loop is seamless.
        bed = np.zeros((12*HZ,2))
        t = np.arange(round(length*HZ)) / HZ
        env = np.sin(math.pi*t/length)**2 if j == 0 else (1-np.exp(-t*55))*np.exp(-t*3.4)*np.minimum(1,(length-t)/.15)
        for k,note in enumerate(notes):
            f = 440*2**((note-69)/12)
            pan = .24*math.sin(2*math.pi*k/len(notes))
            for side in (0,1):
                phase = 2*math.pi*f*(1+side*.0009)*t
                z = (np.sin(phase)+.16*np.sin(2*phase)+.06*np.sin(3*phase))*env
                point = round(k*1.5*HZ)
                end = min(len(z),len(bed)-point)
                z *= 1+pan*(2*side-1)
                bed[point:point+end,side] += z[:end]
                bed[:len(z)-end,side] += z[end:]
        bed *= min(.77/abs(bed).max(), .092/(np.mean(bed*bed)**.5))
        out = destination/(key+'.f32')
        bed.astype('<f4').tofile(out)
        entries.append(dict(id=key,title=name,artist='片场 · 声音实验室',style=style,
                            samples=len(bed),seconds=12,sha256=sha(out),generated=True))
    put_json(destination/'catalog.json',dict(tracks=entries))


def build_files(base, tmp, ff):
    engine = base / '制作工程'
    assets = engine / '素材'
    assets.mkdir(parents=True)
    clips = base / '.build' / 'clips'
    clips.mkdir(parents=True)
    for name in FILES:
        shutil.copyfile(PACK/name,engine/name)
    shutil.copyfile(PACK/'compare.py',base/'compare.py')
    table = timeline_for_practice()
    pcm = speech(tmp,ff,table)
    table['dubbing']['pcmSha256'] = hashlib.sha256(pcm.tobytes()).hexdigest()
    for row in table['shots']:
        first = row['start']*HZ
        chunk = pcm[first:row['end']*HZ]
        row['voice'] = dict(source='系统示例' if pcm.any() else '空白练习',
                            first=first,samples=len(chunk),peaks=_peaks(chunk.tobytes(),2))
    validate_dubbing(table)
    put_json(engine/'时间线.json',table)
    pcm.tofile(tmp/'voice.pcm')
    effects(table['total']).tofile(tmp/'tone.pcm')
    voice = base/'旁白音频.m4a'
    fx = assets/'配乐与拟音.flac'
    transcode(ff,'-f','s16le','-ac',1,'-ar',HZ,'-i',tmp/'voice.pcm','-c:a','alac',
              '-movie_timescale',HZ,voice)
    transcode(ff,'-f','f32le','-ac',2,'-ar',HZ,'-i',tmp/'tone.pcm','-c:a','flac',
              '-sample_fmt','s32','-bits_per_raw_sample',24,fx)
    transcode(ff,'-i',voice,'-i',fx,'-filter_complex',mix_graph(len(pcm)),'-map','[a]',
              '-c:a','aac','-b:a','192k','-movie_timescale',HZ,base/'.build'/'mix.m4a')
    music(base/'workspace'/'music')
    put_json(base/DESC,dict(format='filmset.native/1',adapter='skia-film/1',project='.',
                            title=TITLE,dubbing=True,proofs=[dict(n=i,at=3.1,label=LINES[i-1][0]) for i in (1,2,3)],
                            example=dict(n=2,at=3.1,file='compare.py',comment='加一条跟随波峰的振幅标记。',
                                         reply='用金色虚线和竖向标尺跟踪振幅，保持波形与声音不变。')))
    # The shipped renderer is the only code executed at creation, never a user's source.
    worker = Path(__file__).with_name('worker.py')
    env = dict(os.environ,FILMSET_FFMPEG=ff,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    render_table = dict(table, shots=[dict(row,extra=False,origin=row['start']) for row in table['shots']])
    for i in range(1,4):
        print(f'绘制原生练习 {i} / 3 · {LINES[i-1][0]}',flush=True)
        job = clips/'job.json'
        put_json(job,dict(engine=str(engine),timeline=render_table,render=[i],versions={}))
        result = subprocess.run([sys.executable,'-B',worker,job],env=env,
                                capture_output=True,creationflags=FLAGS)
        if result.returncode:
            raise RuntimeError(result.stderr.decode('utf8','replace')[-900:] or '练习镜头绘制失败')
    job.unlink()
    # Use Studio's normal assembly and checks before the atomic directory move.
    # A failed codec or an interrupted first start must leave no broken example.
    source = Source(base/DESC)
    preview = Media(base/'workspace'/'native'/source.identity, source)
    preview.assemble(plan())


def prepare(work):
    """Publish a complete practice project once. Never replace edits on reopen."""
    target = work / 'examples' / 'sound-v1'
    if not tool() or not executable('ffprobe'):
        raise ValueError('原生练习需要 FFmpeg 和 FFprobe。请先用 doctor --native 检查环境。')
    if not target.exists():
        target.parent.mkdir(parents=True,exist_ok=True)
        print('首次建立「看见声音」练习，使用本机生成的声音和画面。',flush=True)
        with TemporaryDirectory(dir=target.parent) as directory:
            tmp = Path(directory)
            stage = tmp/'project'
            build_files(stage,tmp,tool())
            stage.rename(target)
    if not (target/DESC).is_file():
        raise ValueError(f'练习目录中有其他内容，未覆盖 {target}')
    print('练习目录',target,flush=True)
    return target/DESC
