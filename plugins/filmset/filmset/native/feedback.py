"""Bind a new review note to an exact displayed frame of an approved preview."""
import base64
import binascii
from io import BytesIO
import re

from ..project import Conflict
from ..wardrobe import MAX_BODY, read_picture
from . import editing as ed
from .retime import voice_key
from .timeline import FPS


def picture(encoded):
    if encoded is None: return None
    if not isinstance(encoded,str) or len(encoded)>MAX_BODY:
        raise ValueError('请选择 8 MB 以内的静态参考图')
    try:
        raw=base64.b64decode(encoded,validate=True)
    except (ValueError,binascii.Error) as exc:
        raise ValueError('参考图数据不完整，请重新选择') from exc
    # Preserve framing and transparent margins. Strip names, EXIF and other metadata.
    image=read_picture(raw,max_side=1600,crop=False)
    out=BytesIO()
    image.save(out,'PNG')
    return out.getvalue()


def preview_plan(media,data,parent,offer,comparison,side):
    base=ed.entry(data,comparison['base'])['plan']
    if side=='before': return base
    if side=='prior':
        if comparison.get('priorVersion'): return ed.entry(data,comparison['priorVersion'])['plan']
        return parent['base']
    key=comparison['next']
    for item in data['history']:
        if item['id']==key: return item['plan']
    changes=comparison.get('changes')
    if changes is None:
        # Older workspaces recorded only hashes and run filenames. Reconstruct
        # the candidate from that round, including neighbouring shots in the run.
        if comparison.get('batch'):
            members=[(note,o) for note in data['notes'] for o in note['offers']
                     if o.get('batch')==comparison['batch'] and o['key']]
            changes={str(n):o['key'] for note,o in members
                     if (o.get('comparison') or {}).get('next')==key for n in note['targets']}
            # A single-shot retry could have replaced a sibling's comparison
            # before changes were recorded. Accept only an exact full-cut hash.
            if media.key(dict(base,edits={**base['edits'],**changes}))!=key:
                changes={str(n):o['key'] for note,o in members for n in note['targets']}
        else:
            changes={str(n):offer['key'] for n in parent['targets']}
    result=dict(base,edits={**base['edits'],**changes})
    if media.key(result)!=key:
        raise Conflict('这份旧对比缺少对应的绘图版本，请重新试绘再批注')
    return result


def position(media,data,payload):
    parent=ed.find_note(data,payload.get('note'))
    version=payload.get('offer')
    if not isinstance(version,str) or not version: raise ValueError('请选择对比方案')
    offer=ed.candidate(parent,version)
    c=offer['comparison']
    if (not c or c['base']!=payload.get('base') or c['next']!=payload.get('next')
            or voice_key(ed.entry(data,c['base'])['plan'])!=voice_key(ed.entry(data)['plan'])
            or ed.entry(data,c['base'])['plan']['attached']!=ed.entry(data)['plan']['attached']):
        raise Conflict('剪辑或对比已变化，请先在当前版本重新试绘')
    side=payload.get('side')
    offset=payload.get('offset')
    if (side not in ('before','after','prior') or not c.get(side)
            or type(offset)!=int or offset<0):
        raise ValueError('请选择改前或改后画面，并停在要批注的帧')
    chosen=preview_plan(media,data,parent,offer,c,side)
    preview=c[side]
    match=re.fullmatch(r'([a-f0-9]{24})-([0-9]{3,5})-([0-9]{3,5})\.mp4',preview)
    if not match or match[1]!=media.key(chosen):
        raise Conflict('对比片段与剪辑版本不匹配，请重新试绘')
    rows=media.src.timeline(chosen)['shots']
    index={r['n']:i for i,r in enumerate(rows)}
    start,end=index.get(int(match[2])),index.get(int(match[3]))
    if start is None or end is None or start>end:
        raise Conflict('片段的镜头范围已变化，请重新试绘')
    # Round absolute frame boundaries, as the native encoder does. A batch
    # comparison may start before the marked shot or span several proposals.
    absolute=round(rows[start]['start']*FPS)+offset
    shot=next((r for r in rows[start:end+1] if absolute<round(r['end']*FPS)),None)
    if not shot: raise ValueError('批注帧超出了对比片段')
    frame=absolute-round(shot['start']*FPS)
    if (type(payload.get('n'))!=int or type(payload.get('frame'))!=int
            or shot['n']!=payload['n'] or frame!=payload['frame']):
        raise Conflict('画面位置已变化，请重新暂停后批注')
    link=dict(note=parent['id'],offer=offer['id'],side=side,offset=offset,
              preview=preview,version=match[1],parentShot=parent['n'])
    return parent,offer,chosen,link


def add(media,data,payload):
    _,_,chosen,link=position(media,data,payload)
    return ed.add_note(media,data,payload['n'],payload['frame'],payload['text'],payload['scope'],
                       base=chosen,followup=link,reference=picture(payload.get('reference')),
                       bounds=payload.get('bounds'))
