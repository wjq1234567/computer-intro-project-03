"""Frame-aligned pauses between consecutive narration cues.

Shot boundaries use the preceding immutable shot ID. Pauses inside a shot
use 'shot:cue' for the preceding cue. Only the frame delta is persisted.
"""
from io import BytesIO
from pathlib import Path
import tempfile
import wave

from .timeline import FPS, HZ

FRAME=HZ//FPS
MAX_ADD=30*FPS


def room(row,edge,length,window):
    """Only cut quiet blocks next to the cut, leaving a guard at the word."""
    voice=row['voice']
    peaks=voice['peaks']
    safe=length
    if edge=='tail':
        for i in range(len(peaks)-1,-1,-1):
            distance=max(0,voice['samples']-(i+1)*window)
            if distance>=length:break
            if peaks[i]>1:
                safe=distance
                break
    else:
        for i,peak in enumerate(peaks):
            if i*window>=length:break
            if peak>1:
                safe=i*window
                break
    return max(0,(safe-FRAME)//FRAME)


def boundaries(base):
    """Never reach through a caption spanning a cut or an unvoiced shot."""
    rows=base['shots']
    lines={r['n']:[] for r in rows}
    for q in base['cues']:lines[q['n']].append(q)
    result={}
    window=base['dubbing']['window']
    for left,right in zip(rows,rows[1:]):
        n,m=left['n'],right['n']
        if not lines[n] or not lines[m]:continue
        a,b=lines[n][-1],lines[m][0]
        first,cut,last=round(a['b']*HZ),round(left['end']*HZ),round(b['a']*HZ)
        if not first<=cut<=last:continue
        tail,head=cut-first,last-cut
        out=room(left,'tail',tail,window)
        incoming=room(right,'head',head,window)
        result[n]=dict(n=n,next=m,k=a['k'],nextK=b['k'],first=first,tail=tail,head=head,
                       out=out,incoming=incoming,minFrames=-(out+incoming),maxFrames=MAX_ADD)
    return result


def quiet_run(voice,first,last,window):
    """Longest continuous quiet area strictly inside this subtitle gap."""
    origin=voice['first']
    start=first
    best=(first,first)
    for i in range((first-origin)//window,(last-origin+window-1)//window):
        if voice['peaks'][i]<=1:continue
        end=origin+i*window
        if end-start>best[1]-best[0]:best=(start,end)
        start=end+window
    if last-start>best[1]-best[0]:best=(start,last)
    return best


def sentences(base,shot=None):
    """Pair adjacent lines within a shot, excluding speech and joined words."""
    voices={r['n']:r['voice'] for r in base['shots']}
    window=base['dubbing']['window']
    result={}
    for a,b in zip(base['cues'],base['cues'][1:]):
        n=a['n']
        if n!=b['n'] or (shot is not None and n!=shot):continue
        first,last=round(a['b']*HZ),round(b['a']*HZ)
        if first>=last:continue
        voice=voices[n]
        if not voice['first']<=first<last<=voice['first']+voice['samples']:continue
        low,high=quiet_run(voice,first,last,window)
        if high-low<HZ//100:continue  # Need room for the two short fades.
        removable=max(0,(high-low-2*FRAME)//FRAME)
        result[f"{n}:{a['k']}"]=dict(n=n,next=n,k=a['k'],nextK=b['k'],first=first,
            size=last-first,low=low,high=high,minFrames=-removable,maxFrames=MAX_ADD)
    return result


def sentence_span(gap,frames):
    """Edit the quiet middle, keeping the animation near both words at 1×."""
    check(gap,frames)
    low,high=gap['low'],gap['high']
    delta=frames*FRAME
    # Leave room for fades. Centre the change to preserve any action that
    # continues just after the previous words or leads into the next words.
    width=min(high-low,max(6*FRAME,2*FRAME-delta))
    a=low+(high-low-width)//2
    return a,a+width,delta


def describe(base,before,after,saved,draft,*,inside=False):
    """Include sub-frame padding from a replacement cue in the readout."""
    def by_id(table):
        return {(q['n'],q['k']):q for q in table['cues']}
    old,new=by_id(before),by_id(after)
    items=[]
    table=sentences(base) if inside else boundaries(base)
    for key,pair in table.items():
        n=pair['n']
        a=(n,pair['k'])
        b=(pair['next'],pair['nextK'])
        frames=draft.get(str(key),0)
        original=saved.get(str(key),0)
        start,end=new[a]['b'],new[b]['a']
        samples=round(end*HZ)-round(start*HZ)
        size=pair['size'] if inside else pair['tail']+pair['head']
        pad=samples-size-frames*FRAME
        items.append(dict(n=n,next=b[0],k=a[1],nextK=b[1],samples=samples,pad=pad,
                          minFrames=pair['minFrames'],maxFrames=pair['maxFrames'],
                          savedFrames=original,frames=frames,changed=original!=frames,
                          start=start,end=end,oldStart=old[a]['b'],oldEnd=old[b]['a']))
    return items


def check(gap,frames):
    if type(frames) is not int or not gap['minFrames']<=frames<=gap['maxFrames']:
        raise ValueError('超出可调范围，缩短时须保留前后字音')


def split(gap,frames):
    """Put the change on the longer quiet side, using both if necessary."""
    check(gap,frames)
    if frames>=0:
        return (frames,0) if gap['tail']>=gap['head'] else (0,frames)
    if gap['out']>=gap['incoming']:
        left=max(frames,-gap['out'])
        return left,frames-left
    right=max(frames,-gap['incoming'])
    return frames-right,right


def offsets(base,pauses):
    if not pauses:return {},{},{}
    table=boundaries(base)
    heads,tails,within={},{},{}
    inner=None
    for key,frames in pauses.items():
        if isinstance(key,str) and ':' in key:
            if inner is None:inner=sentences(base)
            if key not in inner:raise ValueError('找不到可调整的句间停顿')
            pair=inner[key]
            span=sentence_span(pair,frames)
            if frames:within.setdefault(pair['n'],{})[pair['k']]=span
            continue
        if not isinstance(key,str) or not key.isdecimal() or key!=str(int(key)) or int(key) not in table:
            raise ValueError('找不到可调整的相邻镜头')
        pair=table[int(key)]
        left,right=split(pair,frames)
        if left:tails[pair['n']]=left*FRAME
        if right:heads[pair['next']]=right*FRAME
    return heads,tails,within


def resize(raw,width,delta,edge):
    """Keep speech-facing room tone at native speed. Fade only at the cut."""
    if not delta:return raw
    if edge=='inside':
        mid=len(raw)//(2*width)*width
        return (resize(raw[:mid],width,delta//2,'tail')+
                resize(raw[mid:],width,delta-delta//2,'head'))
    count=len(raw)//width+delta
    if count<=0:raise ValueError('没有足够的静音可供缩短')
    tail=edge=='tail'
    data=bytearray(raw[:count*width] if tail else raw[-count*width:])
    length=len(data)//width
    fade=min(HZ//200,length)
    for i in range(fade):
        pos=(length-1-i if tail else i)*width
        sample=int.from_bytes(data[pos:pos+width],'little',signed=True)
        data[pos:pos+width]=round(sample*i/fade).to_bytes(width,'little',signed=True)
    silence=bytes(max(0,delta)*width)
    return data+silence if tail else silence+data


def listen(audio,n,frames,k=None):
    """Return only the unvoiced region. Audition and export share resize()."""
    src=audio.src
    if k is None:
        gap=boundaries(src.base).get(n)
        if gap is None:raise ValueError('没有可调的镜间停顿')
        left,right=split(gap,frames)
        size=gap['tail']+gap['head']
    else:
        gap=sentences(src.base,n).get(f'{n}:{k}')
        if gap is None:raise ValueError('没有可调的句间停顿')
        a,b,delta=sentence_span(gap,frames)
        size=gap['size']
    width=src.dubbing['depth']//8
    first=gap['first']
    raw=b''
    if size:
        path=audio.audio/f'pause-{n}-{first}-{size}.pcm'
        with audio.audition_lock:
            if not path.is_file() or path.stat().st_size!=size*width:
                src.check_inputs()
                before=max(first//HZ-1,0)
                start=first-before*HZ
                with tempfile.TemporaryDirectory(dir=audio.audio) as temp:
                    output=Path(temp)/'gap.pcm'
                    audio.rt.ffmpeg(['-ss',before,'-i',src.voice,'-map','0:a:0',
                        '-af',f'atrim=start_sample={start}:end_sample={start+size}',
                        '-f',f's{width*8}le',output])
                    if output.stat().st_size!=size*width:raise ValueError('间隔音频长度有误')
                    output.replace(path)
        raw=path.read_bytes()
    if k is None:
        pos=gap['tail']*width
        data=resize(raw[:pos],width,left*FRAME,'tail')+resize(raw[pos:],width,right*FRAME,'head')
    else:
        start,end=(a-first)*width,(b-first)*width
        data=raw[:start]+resize(raw[start:end],width,delta,'inside')+raw[end:]
    out=BytesIO()
    with wave.open(out,'wb') as w:
        w.setparams((1,width,HZ,0,'NONE',''))
        w.writeframes(data)
    return out.getvalue()
