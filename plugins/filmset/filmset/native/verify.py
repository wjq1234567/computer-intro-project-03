"""Run in the project's PyAV environment. Read packet payloads without transcoding."""
import bisect
import hashlib
import json
from pathlib import Path
import sys


def packets(path,table):
    import av
    rows=table['shots']
    starts=[round(r['start']*30) for r in rows]
    digests={r['n']:hashlib.sha256() for r in rows}
    total=round(table['total']*30)
    samples=round(table['total']*48000)
    pts=[]
    keys=set()
    dts=audio=None
    with av.open(str(path)) as container:
        v=container.streams.video[0]
        step=1/v.time_base/30
        if step.denominator!=1: raise ValueError('视频时基异常')
        step=int(step)
        for packet in container.demux(video=0,audio=0):
            if packet.pts is None: continue
            if packet.stream.type=='video':
                if dts is not None and packet.dts!=dts: raise ValueError('视频解码时间不连续')
                dts=packet.dts+step
                if packet.pts%step: raise ValueError('视频帧时间戳不在 30 fps 网格上')
                i=packet.pts//step
                if packet.is_keyframe: keys.add(i)
                pts.append(i)
                row=rows[bisect.bisect_right(starts,i)-1]
                digests[row['n']].update(packet)
            else:
                if ((audio is None and packet.pts>0) or (audio is not None and packet.pts!=audio)):
                    raise ValueError('音频时间不连续')
                audio=packet.pts+packet.duration
    if sorted(pts)!=list(range(total)) or not set(starts).issubset(keys):
        raise ValueError('视频缺帧或缺少分镜的起始关键帧')
    if audio!=samples: raise ValueError('音频结尾不完整')
    return {n:h.hexdigest() for n,h in digests.items()}


def run(request):
    spec=json.loads(request.read_text(encoding='utf8'))
    table=json.loads(Path(spec['table']).read_text(encoding='utf8'))
    current=packets(spec['master'],table)
    result=dict(frames=table['frames'],samples=table['samples'],reencoded=table['rendered'],
                cues=len(table['cues']),shots=len(current),verified=True)
    if spec.get('base'):
        original=packets(spec['base'],json.loads(Path(spec['timeline']).read_text(encoding='utf-8-sig')))
        unchanged=[n for n in current if n not in table['rendered']]
        diff=[n for n in unchanged if original.get(n)!=current[n]]
        if diff: raise ValueError(f'原样复用的视频包发生变化，镜号 {diff}')
        result['identical']=len(unchanged)
    result['h264']=current
    request.with_suffix('.verified').write_text(json.dumps(result,indent=2),encoding='utf8')


if __name__=='__main__':
    run(Path(sys.argv[1]))
