"""Non-destructive narration edits, indexed by original shot and cue."""
from . import pauses as gaps
from .timeline import FPS, HZ, validate
from .timewarp import convert, map_frame

FRAME=HZ//FPS


def cue_id(n,k):
    return f'{n}:{k}'


def voice_key(edit):
    """Preserve the identity of existing voice-only edits and their previews."""
    if edit.get('pauses'):return [edit.get('takes',{}),edit['pauses']]
    return edit.get('takes')


def project(base,takes,pauses=None):
    """Compile from the original every time, never from rounded prior edits.

    Audio keeps its natural rate. Insert <1 frame of silence after the last
    changed line of each shot, if necessary. Thus a cut moves by a whole number
    of frames and downstream unmodified H.264 segments can be reused verbatim.
    """
    if not takes and not pauses:return base
    if not base.get('dubbing'):raise ValueError('请先导入按镜配音工程')
    heads,tails,inside=gaps.offsets(base,pauses)
    by_shot={r['n']:[] for r in base['shots']}
    for cue in base['cues']: by_shot[cue['n']].append(cue)
    rows=[]
    cues=[]
    pieces=[]
    found=set()
    offset=0
    for row in base['shots']:
        n=row['n']
        start=round(row['start']*HZ)
        end=round(row['end']*HZ)
        origin=start+offset
        lines=by_shot[n]
        changes={}
        delta=0
        for c in lines:
            key=cue_id(n,c['k'])
            if key not in takes: continue
            if round(c['b']*HZ)>end:
                raise ValueError('这句字幕跨镜头，请先按镜头边界拆分录音')
            take=takes[key]
            samples=take['end']-take['start']
            if samples<=0: raise ValueError('请检查保留的录音范围')
            changes[c['k']]=take
            found.add(key)
            delta+=samples-(round(c['b']*HZ)-round(c['a']*HZ))
        pad=(-delta)%FRAME
        anchors=[[0,0]]
        head,tail=heads.get(n,0),tails.get(n,0)
        intervals=inside.get(n,{})
        if head:
            b=round(lines[0]['a']*HZ)
            offset+=head
            pieces.append(dict(n=n,edge='head',a=start,b=b,first=origin,last=b+offset,fill=0))
            anchors.append([b-start,b+offset-origin])
        edited=[]
        for c in lines:
            k=c['k']
            a,b=round(c['a']*HZ),round(c['b']*HZ)
            first=a+offset
            if k in changes:
                take=changes[k]
                last=first+take['end']-take['start']
                fill=pad if k==max(changes) else 0
                pieces.append(dict(n=n,k=k,a=a,b=b,first=first,last=last,fill=fill))
                if a-start!=anchors[-1][0]: anchors.append([a-start,first-origin])
                anchors.append([b-start,last+fill-origin])
                offset=last+fill-b
                line=dict(c,text=take['text'],a=first/HZ,b=last/HZ)
            else:
                line=dict(c,a=first/HZ,b=(b+offset)/HZ)
            edited.append(line)
            cues.append(line)
            if k in intervals:
                low,high,shift=intervals[k]
                if low-start!=anchors[-1][0]:anchors.append([low-start,low+offset-origin])
                pieces.append(dict(n=n,k=k,edge='inside',a=low,b=high,first=low+offset,
                                   last=high+offset+shift,fill=0))
                offset+=shift
                anchors.append([high-start,high+offset-origin])
        if tail:
            a=round(lines[-1]['b']*HZ)
            if a-start!=anchors[-1][0]:anchors.append([a-start,a+offset-origin])
            pieces.append(dict(n=n,edge='tail',a=a,b=end,first=a+offset,last=end+offset+tail,fill=0))
            offset+=tail
            anchors.append([end-start,end+offset-origin])
        limit=end+offset
        item=dict(row,start=origin/HZ,end=limit/HZ,subs=[q['a'] for q in edited])
        item['voice']=dict(row['voice'],first=origin,samples=limit-origin)
        if changes or head or tail or intervals:
            if end-start!=anchors[-1][0]:anchors.append([end-start,limit-origin])
            if any(b!=a for a,b in anchors):item['sync']=anchors
            source='逐句重配' if changes else '句间停顿' if intervals else '镜间停顿'
            item['voice'].update(source=source,peaks=None)
            if any(x['text']!=y['text'] for x,y in zip(lines,edited)):
                item['text']=' '.join(q['text'] for q in edited)
        rows.append(item)
    if found!=set(takes):raise ValueError('找不到要替换的原始旁白句子')
    total=round(base['total']*HZ)+offset
    audio=dict(base['dubbing'],samples=total)
    audio.pop('pcmSha256',None)
    validate(rows,cues,total/HZ)
    return dict(base,shots=rows,cues=cues,total=total/HZ,dubbing=audio,spans=pieces)


def mapped(rows,n,at):
    row=rows[n]
    return convert(row.get('sync'),at*HZ)/HZ


def note_frame(src,note,edit):
    base=note['base']
    if voice_key(base)==voice_key(edit):return note['frame']
    def row(plan):
        return next(r for r in src.timeline(plan)['shots'] if r['n']==note['n'])
    return map_frame(row(base),row(edit),note['frame'])


def events(source,timeline):
    """Conform the cue sheet to the same anchors as the rendered music bed."""
    rows=timeline['shots']
    result=[]
    for line in source.splitlines():
        if not line.strip():continue
        stamp,rest=line.split('\t',1)
        at=float(stamp)
        row=next((r for r in reversed(rows) if r['origin']<=at),rows[0])
        time=row['start']+convert(row.get('sync'),(at-row['origin'])*HZ)/HZ
        result.append(f'{time:08.3f}\t{rest}\n')
    return ''.join(result)
