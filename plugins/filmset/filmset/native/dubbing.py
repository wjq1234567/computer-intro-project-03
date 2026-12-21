"""Read a timed, lossless voice edit without changing the original recording.

The shot identifier is editorial (e.g. '42A'). The native renderer keeps an
independent, dense integer index for filenames and routes. All cuts are tested
on the PCM clock, including silence already present in the edit.
"""
import bisect
import csv
import hashlib
import io
import re
import subprocess
import tempfile
import wave
from pathlib import Path

from .timeline import HZ, FPS, validate, validate_dubbing, text
from .runtime import put_json


def clock(value):
    bits=value.strip().replace(',','.').split(':')
    if (len(bits) not in (2,3) or any(not s.isdigit() for s in bits[:-1])
            or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',bits[-1])):
        raise ValueError('无效时码 '+value)
    sec=float(bits[-1])
    if not 0<=sec<60 or (len(bits)==3 and int(bits[-2])>=60):
        raise ValueError('无效时码 '+value)
    return round((int(bits[0])*3600 if len(bits)==3 else 0)+int(bits[-2])*60+sec,6)


def captions(source,rows):
    starts=[r['start'] for r in rows]
    cues=[]
    for chunk in re.split(r'\n[ \t]*\n',source.lstrip('\ufeff').strip().replace('\r','')):
        lines=chunk.splitlines()
        if len(lines)<3 or not lines[0].strip().isdigit() or '-->' not in lines[1]:
            raise ValueError('字幕缺少序号、时段或文字 '+chunk[:40])
        a,b=map(clock,lines[1].split('-->'))
        row=rows[bisect.bisect_right(starts,a)-1]
        cue=dict(a=a,b=b,text=' '.join(s.strip() for s in lines[2:]).strip(),
                 n=row['n'],k=len(row['subs']))
        row['subs'].append(a)
        cues.append(cue)
    return cues


def sections(source):
    """Read the shot bodies, dropping links and production-only appendices."""
    sections={}
    part=0
    chapter=''
    current=None
    for line in source.splitlines():
        if line.startswith('## '):
            if '附录' in line: break
            current=None
            if '、' in line:
                part+=1
                chapter=line[3:].split('、',1)[1].strip()
            continue
        match=re.match(r'^###\s+([0-9]+[A-Za-z]*)\s+',line)
        if match:
            code=match[1]
            if code in sections: raise ValueError('稿件镜号重复 '+code)
            current=[]
            sections[code]=(part,chapter,current)
        elif current is not None and line.strip() and not line.startswith(('>','---','*〔')):
            current.append(line.strip())
    return sections


def _audio(path):
    try:
        handle=wave.open(str(path),'rb')
    except (wave.Error,EOFError) as err:
        raise ValueError(f'{path.name} 需要有效的单声道 PCM WAV') from err
    if (handle.getnchannels()!=1 or handle.getframerate()!=HZ or
            handle.getsampwidth() not in (2,3) or handle.getcomptype()!='NONE'):
        handle.close()
        raise ValueError(f'{path.name} 应为 48 kHz 单声道 16 或 24 位 PCM WAV')
    return handle


def _peaks(pcm,width,step=960):
    """One peak per 20 ms, quantized for a browser overview, never for mixing."""
    # Keep the signed high byte. Aggregating compact blocks avoids allocating a
    # float array the length of a feature film.
    samples=pcm[width-1::width].translate(bytes(abs((i+128)%256-128) for i in range(256)))
    return [max(samples[i:i+step]) for i in range(0,len(samples),step)]


def read_pack(folder,board,script):
    folder=Path(folder)
    scenes=sections(text(Path(board)))
    voice=sections(text(Path(script)))
    reader=csv.DictReader(io.StringIO(text(folder/'剪辑对照.csv')))
    fields={'镜号','镜名','成片起','成片止','镜长秒','预剪文件'}
    missing=fields.difference(reader.fieldnames or [])
    if missing: raise ValueError('剪辑对照表缺少列 '+', '.join(sorted(missing)))
    table=list(reader)
    rows=[]
    samples=0
    captions_path=folder/'全片旁白_预剪.srt'
    track=folder/'全片旁白_预剪.wav'
    digest=hashlib.sha256()
    with _audio(track) as full:
        width=full.getsampwidth()
        for i,item in enumerate(table,1):
            if any(not (item.get(field) or '').strip() for field in fields):
                raise ValueError(f'剪辑对照表第 {i+1} 行不完整')
            code=item['镜号'].strip().removeprefix('镜')
            if not re.fullmatch(r'\d{1,5}[A-Za-z]{0,3}',code) or code not in scenes or code not in voice:
                raise ValueError('分镜与配音镜号不一致 '+code)
            part,group,notes=scenes[code]
            start,end=clock(item['成片起']),clock(item['成片止'])
            count=round(end*HZ)-samples
            if round(start*HZ)!=samples or count<1 or round(float(item['镜长秒'])*HZ)!=count:
                raise ValueError(f'{code} 镜时长与对照表不一致')
            name=item['预剪文件']
            path=(folder/'按镜预剪'/name).resolve()
            if path.parent!=(folder/'按镜预剪').resolve() or path.name!=code+'.wav':
                raise ValueError('预剪音频文件名与镜号不符 '+code)
            with _audio(path) as segment:
                if segment.getnframes()!=count or segment.getsampwidth()!=width:
                    raise ValueError(f'{code} 镜采样点数或位深异常')
                data=segment.readframes(count)
            if len(data)!=count*width or full.readframes(count)!=data:
                raise ValueError(f'{code} 镜预剪音频与全片不同，请核对接点')
            digest.update(data)
            rows.append(dict(n=i,code=code,start=start,end=end,title=item['镜名'].strip(),
                part=part,group=group,chap=group,text='\n'.join(voice[code][2]),
                shot='\n'.join(s for s in notes if not s.startswith('- **声音')),
                notes='\n'.join(s for s in notes if s.startswith('- **声音')),subs=[],
                voice=dict(source=item.get('处理后源文件',''),samples=count,
                           first=samples,peaks=_peaks(data,width))))
            samples+=count
        if not rows or full.getnframes()!=samples: raise ValueError('全片配音与各镜长度之和不同')
    if list(scenes)!=[r['code'] for r in rows] or list(scenes)!=list(voice):
        raise ValueError('分镜稿、旁白稿、对照表需包含相同的镜号且顺序一致')
    cues=captions(text(captions_path),rows)
    total=samples/HZ
    validate(rows,cues,total)
    if abs(total*FPS-round(total*FPS))>1e-5:
        raise ValueError('全片尾点必须落在视频帧边界')
    result=dict(shots=rows,cues=cues,total=total,dubbing=dict(
        rate=HZ,depth=width*8,samples=samples,window=960,pcmSha256=digest.hexdigest()))
    validate_dubbing(result)
    return result


def prepare(folder,board,script,output,ffmpeg):
    """Create a new timing table and ALAC stem; refuse to overwrite source audio."""
    folder,output=Path(folder).resolve(),Path(output).resolve()
    if output==folder or output.is_relative_to(folder):
        raise ValueError('请使用独立于配音包的制作目录')
    if not ffmpeg:
        raise ValueError('请用 --ffmpeg 指定本机的 FFmpeg 程序')
    timeline=read_pack(folder,board,script)
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as work:
        dst=Path(work)/'旁白音频.m4a'
        depth=timeline['dubbing']['depth']
        subprocess.run([str(ffmpeg),'-loglevel','error','-nostdin','-i',str(folder/'全片旁白_预剪.wav'),
                        '-c:a','alac','-sample_fmt','s16p' if depth==16 else 's32p','-movie_timescale',str(HZ),
                        '-movflags','+faststart',str(dst)],check=True)
        decoded=subprocess.check_output([str(ffmpeg),'-loglevel','error','-nostdin','-i',str(dst),
            '-c:a',f'pcm_s{depth}le','-f','hash','-hash','sha256','-'],text=True)
        if decoded.strip()!='SHA256='+timeline['dubbing']['pcmSha256']:
            raise ValueError('无损旁白解码后与原始样本不一致，未写入工程')
        dst.replace(output/dst.name)
    put_json(output/'制作工程'/'时间线.json',timeline)
    return timeline


if __name__=='__main__':
    import argparse
    from ..render import tool
    ap=argparse.ArgumentParser(description='导入片场按镜预剪配音包，核对旁白并生成无损分轨与时间线')
    ap.add_argument('folder',type=Path)
    ap.add_argument('--board',required=True,type=Path)
    ap.add_argument('--script',required=True,type=Path)
    ap.add_argument('--output',required=True,type=Path)
    ap.add_argument('--ffmpeg')
    args=ap.parse_args()
    tl=prepare(args.folder,args.board,args.script,args.output,args.ffmpeg or tool())
    print(f"已核对 {len(tl['shots'])} 镜，{len(tl['cues'])} 条字幕，{tl['dubbing']['samples']} 个采样点")
