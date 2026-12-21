"""Declarative, shot-local sound edits for the native narration adapter.

The drawing module is never executed to discover effects. A project can use
the two bounded operations below when it has separate voice and score stems.
"""
import ast
import math
from pathlib import Path
import struct
import tempfile
import wave

from ..render import digest
from .runtime import put_json
from .soundtrack import check_sound, mix_graph
from .timeline import HZ

KINDS={'double-tone':'双音提示','mute-score':'暂时静音配乐与拟音'}
AAC=1024


def read_cues(module):
    """Only a constant SOUND_CUES table is permitted. No calls or expressions."""
    declarations=[n for n in module.body if isinstance(n,(ast.Assign,ast.AnnAssign))
                  and any(isinstance(k,ast.Name) and k.id=='SOUND_CUES'
                          for k in (n.targets if isinstance(n,ast.Assign) else [n.target]))]
    if not declarations:return ()
    if len(declarations)!=1:
        raise ValueError('请只声明一次 SOUND_CUES')
    try:
        rows=ast.literal_eval(declarations[0].value)
    except (ValueError,TypeError,RecursionError) as exc:
        raise ValueError('SOUND_CUES 只接受固定的音效表') from exc
    if not isinstance(rows,(tuple,list)) or len(rows)>12:
        raise ValueError('每镜最多 12 处音效')
    result=[]
    end=0
    for event in rows:
        if not isinstance(event,(list,tuple)) or len(event)!=3:
            raise ValueError('音效需要类型、镜内起点和时长')
        kind,at,length=event
        if (type(kind)!=str or kind not in KINDS or
                any(type(v) not in (int,float) or not 0<=v<=86400 for v in (at,length)) or
                not .12<=length<=(1.2 if kind=='double-tone' else 120)):
            raise ValueError('音效类型、时间或时长不符合要求')
        first=round(at*HZ)
        if first<end:raise ValueError('请按时间排列音效，区间不可重叠')
        end=first+round(length*HZ)
        result.append((first,end,kind))
    return tuple(result)


def gather(src,segments,edit):
    rows=[]
    for ident,key in edit['edits'].items():
        for a,b,kind in segments.sound_cues(key):
            row=src.original.get(int(ident))
            if (not src.dubbing or edit['attached'] or not row or
                    src.score not in src.hashes or src.voice not in src.hashes):
                raise ValueError('该音效需要按镜配音工程、独立旁白和配乐与拟音分轨')
            start=round(row['start']*HZ)
            if b+start>round(row['end']*HZ):
                raise ValueError('候选音效超出了本镜的长度')
            rows.append((start+a,start+b,kind))
    if len(rows)>100:raise ValueError('单个剪辑的音效数量超过 100 处')
    return sorted(rows)


def tone(path,count):
    """Two quiet, softly gated descending notes. Never use an external asset."""
    samples=bytearray()
    for i in range(count):
        u=i/count
        k=int(u>=.5)
        q=(u-.5*k)*2
        hz=(523.251,391.995)[k]
        phase=math.tau*hz*q*count/(2*HZ)
        amp=min(1.,q/.10,max(0.,(.85-q)/.34))
        envelop=math.sin(math.pi*.5*amp)**2*math.exp(-1.1*q)
        value=round(1910*envelop*(math.sin(phase)+.08*math.sin(2*phase)))
        samples.extend(struct.pack('<hh',value,value))
    with wave.open(str(path),'wb') as out:
        out.setparams((2,2,HZ,0,'NONE',''))
        out.writeframes(samples)


def score_graph(folder,rows,total):
    """Split the lossless stem at sample boundaries. Only edit the requested spans."""
    filters=[]
    inputs=[]
    pieces=[]
    def part(a,b,filter_=''):
        if a>=b:return
        i=len(pieces)
        pieces.append(f'[p{i}]')
        filters.append(f'[s{i}]atrim=start_sample={a}:end_sample={b},asetpts=N/SR/TB{filter_}[p{i}]')
    cursor=0
    for a,b,kind in rows:
        part(cursor,a)
        if kind=='mute-score':
            edge=min(HZ//25,(b-a)//4)
            mid=(a+b)//2
            part(a,mid,f',afade=t=out:ss=0:ns={edge}:curve=hsin')
            part(mid,b,f',afade=t=in:ss={b-mid-edge}:ns={edge}:curve=hsin')
        else:
            i=len(inputs)+1
            file=folder/f'cue{i}.wav'
            tone(file,b-a)
            inputs.append(file)
            part(a,b,f'[base{i}];[base{i}][{i}:a]amix=inputs=2:duration=first:normalize=0')
        cursor=b
    part(cursor,total)
    split=f'[0:a]asplit={len(pieces)}'+''.join(f'[s{i}]' for i in range(len(pieces)))
    concat=''.join(pieces)+f'concat=n={len(pieces)}:v=0:a=1[stem]'
    return inputs,';'.join([split,*filters,concat])


def windows(rows,total):
    """Touch only whole AAC packets around an edit. Merge adjacent regions."""
    result=[]
    for a,b,_ in rows:
        lo=max(0,(a//AAC-4)*AAC)
        hi=min(total,((b+AAC-1)//AAC+4)*AAC)
        if result and lo<=result[-1][1]:
            result[-1]=(result[-1][0],max(hi,result[-1][1]))
        else:
            result.append((lo,hi))
    return result


def paths(audio,rows):
    key=digest(['score-v1',audio.src.identity,rows])
    return audio.audio/(key+'.flac'),audio.audio/(key+'.m4a')


def prepare(audio,rows,report):
    """Return the new stem and mix. Never modify either original file."""
    src,rt=audio.src,audio.rt
    stem,mix=paths(audio,rows)
    if stem.is_file() and mix.is_file():return stem,mix
    total=round(src.base['total']*HZ)
    src.check_inputs()
    report(71,'按批注调整音效，保持旁白原轨')
    with tempfile.TemporaryDirectory(dir=audio.audio) as tmp:
        folder=Path(tmp)
        staged=folder/'score.flac'
        output=folder/'new.m4a'
        inputs,graph=score_graph(folder,rows,total)
        args=['-i',src.score]
        for file in inputs:args.extend(['-i',file])
        rt.ffmpeg([*args,'-filter_complex',graph,'-map','[stem]','-c:a','flac',
                   '-sample_fmt','s32','-bits_per_raw_sample','24',staged])
        check_sound(rt.info(staged)['streams'][0],total,2,'flac')
        patches=[]
        for i,(a,b) in enumerate(windows(rows,total)):
            report(74,'试听混音 · '+str(i+1)+' 段')
            # Include preroll for the limiter and encoder. Leave all other
            # packets, including any custom mastering at the outro, intact.
            start=max(0,a-32*AAC)
            stop=min(total,b+18*AAC)
            before=max(0,start//HZ-1)
            region=f'atrim=start_sample={start-before*HZ}:end_sample={stop-before*HZ},asetpts=N/SR/TB'
            graph=f'[0:a]{region}[dry];[1:a]{region}[bed];'+mix_graph(stop-start).replace(
                '[0:a]','[dry]').replace('[1:a]','[bed]')
            local=folder/f'local{i}.m4a'
            rt.ffmpeg(['-ss',before,'-i',src.voice,'-ss',before,'-i',staged,
                       '-filter_complex',graph,'-map','[a]','-ar',HZ,'-c:a','aac','-b:a','256k',
                       '-movie_timescale',HZ,local])
            check_sound(rt.info(local)['streams'][0],stop-start,2,'aac')
            patches.append(dict(file=str(local),start=start,first=a,end=b))
        request=folder/'windows.json'
        put_json(request,dict(source=str(src.mix),out=str(output),total=total,patches=patches))
        rt.process([rt.python,'-B','-s',Path(__file__).with_name('aac_patch.py').resolve(),request])
        check_sound(rt.info(output)['streams'][0],total,2,'aac')
        rt.check()
        staged.replace(stem)
        output.replace(mix)
    return stem,mix


def events(original,rows):
    entries=[]
    for line in original.splitlines():
        when,rest=line.split('\t',1)
        first=round(float(when)*HZ)
        fields=rest.split('\t')
        try:end=first+round(float(fields[1])*HZ)
        except (IndexError,ValueError):end=None
        if end and any(op=='mute-score' and a<=first<end<=b for a,b,op in rows):continue
        entries.append((first,line))
    entries.extend((a,f'{a/HZ:08.3f}\t{KINDS[kind]}\t{(b-a)/HZ:.3f}') for a,b,kind in rows)
    return ''.join(line+'\n' for _,line in sorted(entries))
