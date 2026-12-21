"""Conform lossless dialogue and score to a sentence edit, then make an AAC mix."""
import math
from pathlib import Path
import tempfile
import wave

from ..recording import sha
from ..render import digest
from . import pauses, retime, score_cues, takes
from .dubbing import _peaks
from .runtime import put_json
from .soundtrack import check_sound, mix_graph
from .timeline import HZ, read, validate_dubbing


def files(audio,edit,cues):
    key=digest(['takes-1',audio.src.identity,retime.voice_key(edit),cues])
    folder=audio.audio/'aligned'/key
    return [folder/name for name in ('voice.m4a','score.flac','mix.m4a','waveform.json')]


def with_peaks(timeline,manifest):
    """Attach measured peaks only after the decoded replacement has been verified."""
    peaks=read(manifest)
    rows=[]
    for row in timeline['shots']:
        key=str(row['n'])
        if key in peaks['shots']:
            row=dict(row,voice=dict(row['voice'],peaks=peaks['shots'][key]))
        rows.append(row)
    result=dict(timeline,shots=rows,dubbing=dict(timeline['dubbing'],pcmSha256=peaks['pcmSha256']))
    validate_dubbing(result)
    return result


def copy_exact(src,dst,size,rt):
    if size<0:raise ValueError('声音剪辑范围重叠')
    while size:
        rt.check()
        block=src.read(min(1048576,size))
        if not block:raise ValueError('分轨在预期的剪辑点之前结束')
        dst.write(block)
        size-=len(block)


def conform(src,dst,spans,count,width,replace,rt):
    """Copy untouched intervals bit for bit. Every boundary is a PCM index."""
    cursor=0
    with src.open('rb') as old,dst.open('wb') as new:
        for p in spans:
            copy_exact(old,new,(p['a']-cursor)*width,rt)
            if new.tell()!=p['first']*width:raise ValueError('声音与镜头起点不一致')
            data=old.read((p['b']-p['a'])*width)
            if len(data)!=(p['b']-p['a'])*width:raise ValueError('声音素材不完整')
            new.write(replace(p,data))
            if new.tell()!=(p['last']+p['fill'])*width:raise ValueError('对齐后句子长度有误')
            cursor=p['b']
        copy_exact(old,new,(count-cursor)*width,rt)


def tempo_chain(ratio):
    # Individual stages in [0.5,2] avoid skipping samples for large ratios.
    count=max(1,math.ceil(abs(math.log2(ratio))))
    return ','.join([f'atempo={ratio**(1/count):.12f}']*count)


def match_edges(original,warped):
    """Ease into and out of time-stretched music using 6 ms of original PCM."""
    out=bytearray(warped)
    frames=min(round(.006*HZ),len(original)//18,len(out)//18)
    for i in range(frames):
        weight=.5+.5*math.cos(math.pi*i/frames)
        for ch in (0,3):
            for edge in (False,True):
                start=(len(original)-(i+1)*6 if edge else 6*i)+ch
                dst=(len(out)-(i+1)*6 if edge else 6*i)+ch
                a=int.from_bytes(original[start:start+3],'little',signed=True)
                b=int.from_bytes(out[dst:dst+3],'little',signed=True)
                out[dst:dst+3]=round(a*weight+b*(1-weight)).to_bytes(3,'little',signed=True)
    return out


def music(rt,tmp,p,raw):
    count=p['last']+p['fill']-p['first']
    old=p['b']-p['a']
    if old==count:return raw
    if not raw.strip(b'\0'):return bytes(count*6)
    before,after=tmp/'bed.pcm',tmp/'tempo.pcm'
    before.write_bytes(raw)
    filters=tempo_chain(old/count)+f',apad=whole_len={count},atrim=end_sample={count}'
    rt.ffmpeg(['-f','s24le','-ar',HZ,'-ac',2,'-i',before,'-af',filters,'-f','s24le',after])
    return match_edges(raw,after.read_bytes())


def replacement(audio,edit,p,raw):
    if 'edge' in p:
        delta=p['last']-p['first']-(p['b']-p['a'])
        return pauses.resize(raw,audio.src.dubbing['depth']//8,delta,p['edge'])
    take=edit['takes'][takes.cue_id(p['n'],p['k'])]
    path=takes.checked(audio,take)
    with wave.open(str(path),'rb') as handle:
        handle.setpos(take['start'])
        return handle.readframes(take['end']-take['start'])+bytes(p['fill']*handle.getsampwidth())


def audition(audio,edit,timeline,rows,cues,tmp):
    """Prepare only the PCM region in a preview, without encoding a whole film."""
    src,rt=audio.src,audio.rt
    first=src.original[rows[0]['n']]['voice']['first']
    last=src.original[rows[-1]['n']]['voice']
    count=last['first']+last['samples']-first
    start=rows[0]['voice']['first']
    total=sum(r['voice']['samples'] for r in rows)
    included={r['n'] for r in rows}
    spans=[dict(p,a=p['a']-first,b=p['b']-first,first=p['first']-start,last=p['last']-start)
           for p in timeline['spans'] if p['n'] in included]
    fmt='s'+str(src.dubbing['depth'])+'le'
    old=tmp/'old.pcm'
    voice,bed=tmp/'voice.pcm',tmp/'music.pcm'
    before=max(0,first//HZ-1)
    a=first-before*HZ
    region=f'atrim=start_sample={a}:end_sample={a+count},asetpts=N/SR/TB'
    rt.ffmpeg(['-ss',before,'-i',src.voice,'-af',region,'-f',fmt,old])
    conform(old,voice,spans,count,src.dubbing['depth']//8,lambda p,v:replacement(audio,edit,p,v),rt)
    args=['-f',fmt,'-ar',HZ,'-ac',1,'-i',voice]
    if src.score in src.hashes:
        rt.ffmpeg(['-ss',before,'-i',src.score,'-af',region,'-f','s24le',old])
        effects=[(a-first,b-first,kind) for a,b,kind in cues if first<=a<first+count]
        if effects:
            inputs,graph=score_cues.score_graph(tmp,effects,count)
            filtered=tmp/'effects.pcm'
            options=['-f','s24le','-ar',HZ,'-ac',2,'-i',old]
            for path in inputs: options.extend(['-i',path])
            rt.ffmpeg([*options,'-filter_complex',graph,'-map','[stem]','-f','s24le',filtered])
            old=filtered
        conform(old,bed,spans,count,6,lambda p,v:music(rt,tmp,p,v),rt)
        args.extend(['-f','s24le','-ar',HZ,'-ac',2,'-i',bed])
    else:
        args.extend(['-f','lavfi','-i',f'anullsrc=r={HZ}:cl=stereo'])
    out=tmp/'preview.wav'
    rt.ffmpeg([*args,'-filter_complex',mix_graph(total),'-map','[a]','-c:a','pcm_s24le',out])
    check_sound(rt.info(out)['streams'][0],total,2,'pcm_s24le')
    return out


def encode_mix(rt,voice,score,output,samples,report):
    """Follow FFmpeg's audio clock even while encoding a long film."""
    log=output.with_suffix('.progress')
    duration=samples/HZ
    last=-1
    def tick():
        nonlocal last
        try:
            progress=log.read_text(encoding='ascii')
        except OSError:
            return
        for line in reversed(progress.splitlines()):
            field,_,value=line.partition('=')
            if field!='out_time_us' or not value.isdecimal():continue
            done=min(99,int(int(value)*.0001/duration))
            if done>last:
                last=done
                report(78+done*8//100,f'合成全片声音 · 已混音 {done}%')
            return
    report(78,'开始合成全片声音')
    rt.ffmpeg(['-progress',log,'-i',voice,'-i',score,'-filter_complex',mix_graph(samples),'-map','[a]',
               '-ar',HZ,'-c:a','aac','-b:a','256k','-movie_timescale',HZ,'-movflags','+faststart',output],
              timeout=None,tick=tick)
    report(86,'全片混音完成，核对音轨长度')
    check_sound(rt.info(output)['streams'][0],samples,2,'aac')


def prepare(audio,edit,timeline,cues,report,*,cached_only=False):
    voice,score,mix,manifest=files(audio,edit,cues)
    if all(p.is_file() for p in (voice,score,mix,manifest)):return score,mix
    if cached_only:raise ValueError('本版对齐的音轨缺失，请重新生成试看')
    src,rt=audio.src,audio.rt
    src.check_inputs()
    bed=score_cues.prepare(audio,cues,report)[0] if cues else src.score
    depth=src.dubbing['depth']
    width=depth//8
    count=src.dubbing['samples']
    target=timeline['dubbing']['samples']
    spans=timeline['spans']
    voice.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=voice.parent) as folder:
        tmp=Path(folder)
        old,new=tmp/'old.pcm',tmp/'new.pcm'
        voice_out,score_out,mix_out=[tmp/p.name for p in (voice,score,mix)]
        report(65,'逐句接入新录音，保留其他旁白的原始采样')
        fmt=f's{depth}le'
        rt.ffmpeg(['-i',src.voice,'-map','0:a:0','-f',fmt,old])
        if old.stat().st_size!=count*width:raise ValueError('原始旁白长度异常')
        if src.dubbing.get('pcmSha256') and sha(old)!=src.dubbing['pcmSha256']:
            raise ValueError('原始旁白与工程中的采样校验值不符')
        conform(old,new,spans,count,width,lambda p,v:replacement(audio,edit,p,v),rt)
        if new.stat().st_size!=target*width:raise ValueError('对齐后的旁白时长异常')
        peaks={}
        with new.open('rb') as pcm:
            for row in timeline['shots']:
                v=row['voice']
                if v.get('peaks') is not None:continue
                pcm.seek(v['first']*width)
                peaks[row['n']]=_peaks(pcm.read(v['samples']*width),width,src.dubbing['window'])
        pcm_hash=sha(new)
        rt.ffmpeg(['-f',fmt,'-ar',HZ,'-ac',1,'-i',new,'-c:a','alac',
                   '-sample_fmt','s16p' if depth==16 else 's32p','-movie_timescale',HZ,
                   '-movflags','+faststart',voice_out])
        check_sound(rt.info(voice_out)['streams'][0],target,1,'alac')
        rt.ffmpeg(['-i',voice_out,'-f','hash','-c:a',f'pcm_{fmt}','-hash','sha256',tmp/'pcm.sha'])
        if (tmp/'pcm.sha').read_text().strip()!='SHA256='+pcm_hash:
            raise ValueError('无损旁白分轨与裁剪后的录音不一致')
        report(72,'按相同的句子边界对齐配乐与拟音')
        pcm_args=['-f','s24le','-ar',HZ,'-ac',2]
        if bed in src.hashes or cues:
            rt.ffmpeg(['-i',bed,'-map','0:a:0','-f','s24le',old])
            if old.stat().st_size!=count*6:raise ValueError('配乐与拟音原轨的长度异常')
            conform(old,new,spans,count,6,lambda p,data:music(rt,tmp,p,data),rt)
            inp=[*pcm_args,'-i',new]
        else:
            inp=['-f','lavfi','-i',f'anullsrc=r={HZ}:cl=stereo','-af',f'atrim=end_sample={target}']
        rt.ffmpeg([*inp,'-c:a','flac','-sample_fmt','s32','-bits_per_raw_sample','24',score_out])
        check_sound(rt.info(score_out)['streams'][0],target,2,'flac')
        encode_mix(rt,voice_out,score_out,mix_out,target,report)
        rt.check()
        for source,dst in ((voice_out,voice),(score_out,score),(mix_out,mix)):
            source.replace(dst)
        put_json(manifest,dict(pcmSha256=pcm_hash,shots=peaks))
    return score,mix
