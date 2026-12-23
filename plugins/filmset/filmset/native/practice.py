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
from ..narration import catalog, demo_path
from ..render import ROOT, FLAGS, run, tool
from ..tools import executable
from .dubbing import _peaks
from .media import Media
from .segments import plan
from .runtime import put_json
from .soundtrack import mix_graph
from .timeline import HZ, Source, read, validate, validate_dubbing

PACK = ROOT / 'demo' / 'sound'
FILES = ('ink.py', 'film.py', 'render.py', 'objects.py')
TITLE = '看见声音'
DESC = '声音实验.native.json'
CHAIN = '一条链子的答案'
CHAIN_DESC = CHAIN+'.native.json'
LINES = [
    ('纯音', '这是一个纯音。', '看，波形在不断重复。'),
    ('振幅', '保持频率不变。', '振幅越大，听起来越响。'),
    ('频率', '再让它振动得更快。', '听，音调升高了。')
]


def transcode(ff, *args):
    return run([ff, '-hide_banner', '-nostdin', '-v', 'error', '-y', *map(str, args)])


def decode(ff, name, channels=1):
    path = demo_path(name)
    raw = transcode(ff, '-f', 'ogg', '-i', path, '-ac', channels, '-ar', HZ,
                    '-f', 's16le' if channels == 1 else 'f32le', '-')
    data = np.frombuffer(raw, dtype='<i2' if channels == 1 else '<f4')
    if len(data) != catalog()[name]['samples']*channels or not data.any():
        raise ValueError('示例音频时长不匹配，请检查安装包。')
    return data if channels == 1 else data.reshape(-1,channels)


def timeline_for_chain():
    lesson = [
        (6,'提起一条链子','等弧长放置链环。两端收拢，链条的总长度不变。',
         [(.20,2.96,'把一条细链的两头提起来。'),(3.16,5.82,'你觉得，它像不像一条抛物线？')]),
        (12,'叠上抛物线','两条曲线的最低点、切线和底部曲率都相同。沿两侧观察差距。',
         [(6.10,9.31,'把抛物线叠上去，底部几乎重合。'),(9.49,11.82,'可越往两边，差得越远。')]),
        (16,'悬链线','均匀柔链在重力下静止。选择最低点在 (0, 1) 的标准坐标。',
         [(12.15,15.17,'这条自然垂下的曲线，叫悬链线。')]),
        (21,'翻转与取中点','将指数曲线关于纵轴反射。相同横坐标的两点，取纵坐标的平均值。',
         [(16.13,18.69,'把一条曲线左右翻转。')]),
        (26,'中点连成的曲线','扫过同一横坐标的中点，显出双曲余弦，再回到链条。',
         [(21.14,22.78,'看，中点连起来……'),(23.20,25.87,'一根链子，竟然能把它画出来。')])
    ]
    rows, cues, start = [], [], 0
    for n,(end,title,shot,lines) in enumerate(lesson,1):
        rows.append(dict(n=n,code=f'{n:02}',start=start,end=end,title=title,part=1,
                         group='曲线实验室',chap='曲线实验室',text=''.join(q[2] for q in lines),
                         shot=shot,notes='观察两端、最低点和中点的对应关系。',subs=[q[0] for q in lines]))
        cues.extend(dict(n=n,k=k,a=a,b=b,text=text) for k,(a,b,text) in enumerate(lines))
        start=end
    validate(rows,cues,start)
    return dict(shots=rows,cues=cues,total=start,
                dubbing=dict(rate=HZ,depth=16,samples=start*HZ,window=960))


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


def build_files(base, tmp, ff, chain=False):
    engine = base / '制作工程'
    assets = engine / '素材'
    assets.mkdir(parents=True)
    clips = base / '.build' / 'clips'
    clips.mkdir(parents=True)
    scenes = PACK.parent/'chain' if chain else PACK
    for name in FILES:
        shutil.copyfile((scenes if name in ('film.py','objects.py') else PACK)/name,engine/name)
    shutil.copyfile(scenes/'compare.py',base/'compare.py')
    table = timeline_for_chain() if chain else timeline_for_practice()
    pcm = decode(ff,'chain' if chain else 'sound')
    if len(pcm)!=table['dubbing']['samples']:
        raise ValueError('示例配音与时间线不匹配。')
    table['dubbing']['pcmSha256'] = hashlib.sha256(pcm.tobytes()).hexdigest()
    for row in table['shots']:
        first = row['start']*HZ
        chunk = pcm[first:row['end']*HZ]
        row['voice'] = dict(source='片场示例 · AI 中文旁白',
                            first=first,samples=len(chunk),peaks=_peaks(chunk.tobytes(),2))
    validate_dubbing(table)
    put_json(engine/'时间线.json',table)
    pcm.tofile(tmp/'voice.pcm')
    fx_data = decode(ff,'chainfx',2) if chain else effects(table['total'])
    if len(fx_data)!=len(pcm): raise ValueError('示例音效与时间线不匹配。')
    fx_data.tofile(tmp/'tone.pcm')
    voice = base/'旁白音频.m4a'
    fx = assets/'配乐与拟音.flac'
    transcode(ff,'-f','s16le','-ac',1,'-ar',HZ,'-i',tmp/'voice.pcm','-c:a','alac',
              '-movie_timescale',HZ,voice)
    transcode(ff,'-f','f32le','-ac',2,'-ar',HZ,'-i',tmp/'tone.pcm','-c:a','flac',
              '-sample_fmt','s32','-bits_per_raw_sample',24,fx)
    transcode(ff,'-i',voice,'-i',fx,'-filter_complex',mix_graph(len(pcm)),'-map','[a]',
              '-c:a','aac','-b:a','192k','-movie_timescale',HZ,base/'.build'/'mix.m4a')
    library=base/'workspace'/'music'
    music(library)
    desc=CHAIN_DESC if chain else DESC
    if chain:
        score=decode(ff,'moonlight',2)
        if len(score)!=len(pcm): raise ValueError('示例配乐与时间线不匹配。')
        song=library/'moonlight.f32'
        score.tofile(song)
        songs=read(library/'catalog.json')
        songs['tracks'].insert(0,dict(id='moonlight',title='弧光',artist='片场 · AI 生成',
                                       style='钢琴与弦乐',samples=len(score),seconds=table['total'],
                                       sha256=sha(song),generated=True,studioScore=True))
        put_json(library/'catalog.json',songs)
        proof_times=[3.8,4.8,2.6,4.2,3.7]
        example=dict(n=2,at=4.8,file='compare.py',comment='能在两侧标出抛物线和链条相差多少吗？',
                     reply='在两端加上同一横坐标的高度差和细刻线，保留底部重合效果。')
    else:
        proof_times=[3.1]*3
        example=dict(n=2,at=3.1,file='compare.py',comment='加一条跟随波峰的振幅标记。',
                     reply='用金色虚线和竖向标尺跟踪振幅，保持波形与声音不变。')
    proofs=[dict(n=s['n'],at=t,label=s['title']) for s,t in zip(table['shots'],proof_times)]
    put_json(base/desc,dict(format='filmset.native/1',adapter='skia-film/1',project='.',
                            title=CHAIN if chain else TITLE,dubbing=True,proofs=proofs,example=example))
    # The shipped renderer is the only code executed at creation, never a user's source.
    worker = Path(__file__).with_name('worker.py')
    env = dict(os.environ,FILMSET_FFMPEG=ff,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    render_table = dict(table, shots=[dict(row,extra=False,origin=row['start']) for row in table['shots']])
    for row in table['shots']:
        i=row['n']
        print(f"绘制原生练习 {i} / {len(table['shots'])} · {row['title']}",flush=True)
        job = clips/'job.json'
        put_json(job,dict(engine=str(engine),timeline=render_table,render=[i],versions={}))
        result = subprocess.run([sys.executable,'-B',worker,job],env=env,
                                capture_output=True,creationflags=FLAGS)
        if result.returncode:
            raise RuntimeError(result.stderr.decode('utf8','replace')[-900:] or '练习镜头绘制失败')
    job.unlink()
    # Use Studio's normal assembly and checks before the atomic directory move.
    # A failed codec or an interrupted first start must leave no broken example.
    source = Source(base/desc)
    preview = Media(base/'workspace'/'native'/source.identity, source)
    preview.assemble(plan())


def prepare(work, kind='native'):
    """Publish a complete practice project once. Never replace edits on reopen."""
    if kind not in ('native','chain'): raise ValueError('未知的原生示例。')
    chain=kind=='chain'
    desc=CHAIN_DESC if chain else DESC
    target = work / 'examples' / ('chain-v1' if chain else 'sound-v2')
    if not tool() or not executable('ffprobe'):
        raise ValueError('原生练习需要 FFmpeg 和 FFprobe。请先用 doctor --native 检查环境。')
    if not target.exists():
        target.parent.mkdir(parents=True,exist_ok=True)
        print(f'首次建立「{CHAIN if chain else TITLE}」练习，使用随示例提供的中文配音。',flush=True)
        with TemporaryDirectory(dir=target.parent) as directory:
            tmp = Path(directory)
            stage = tmp/'project'
            build_files(stage,tmp,tool(),chain)
            stage.rename(target)
    if not (target/desc).is_file():
        raise ValueError(f'练习目录中有其他内容，未覆盖 {target}')
    print('练习目录',target,flush=True)
    return target/desc
