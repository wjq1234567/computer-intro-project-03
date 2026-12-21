"""Records for reversible native cuts, frame notes and proposed drawing versions."""
from datetime import datetime
from uuid import uuid4

from . import handoff,retime
from .segments import frames,plan
from .timeline import FPS,shot_code,text


def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def edition(media,edit,label):
    timeline=media.src.timeline(edit)
    return dict(id=media.key(edit),label=label,plan=edit,time=stamp(),
                shots=len(timeline['shots']),total=timeline['total'],cues=len(timeline['cues']),
                generated=media.diff(plan(),edit))


def entry(data,uid=None):
    key=uid or data['current']
    for version in data['history']:
        if version['id']==key: return version
    raise ValueError('找不到该成片版本')


def find_note(data,uid):
    for note in data['notes']:
        if note['id']==uid: return note
    raise ValueError('找不到该批注')


def add_note(media,data,n,frame,words,scope='shot',example=False,*,base=None,followup=None,reference=None,bounds=None):
    edit=base if base is not None else entry(data)['plan']
    rows=media.src.timeline(edit)['shots']
    row=next((s for s in rows if s['n']==n),None)
    if type(n)!=int or row is None: raise ValueError('当前剪辑里没有该镜头')
    if not isinstance(words,str) or not words.strip() or len(words)>2000:
        raise ValueError('请输入 1–2000 字的批注')
    if type(frame)!=int or not 0<=frame<frames(row): raise ValueError('批注帧超出镜头范围')
    scene=[s['n'] for s in rows if s['scene']==row['scene']]
    if scope=='adjacent':
        # Validate the exact neighbours the author saw, even across scene boundaries.
        order=[s['n'] for s in rows]
        i=order.index(n)
        if (not isinstance(bounds,list) or len(bounds)!=2 or not all(type(v)==int for v in bounds)
                or bounds[0] not in order[max(0,i-1):i+1] or bounds[1] not in order[i:i+2]
                or bounds==[n,n]):
            raise ValueError('请选择紧邻当前镜的上一镜或下一镜，剪辑有变化时请重新选择')
        targets=order[order.index(bounds[0]):order.index(bounds[1])+1]
    elif scope=='range' and followup:
        if (not isinstance(bounds,list) or len(bounds)!=2
                or not all(type(i)==int and i in scene for i in bounds)
                or not scene.index(bounds[0])<=scene.index(n)<=scene.index(bounds[1])):
            raise ValueError('请选择当前场景中包含批注帧的连续镜头')
        targets=scene[scene.index(bounds[0]):scene.index(bounds[1])+1]
    elif scope in ('shot','scene'):
        targets=scene if scope=='scene' else [n]
    else:
        raise ValueError('请选择有效的批注修改范围')
    note=dict(id=uuid4().hex,n=n,frame=frame,text=words.strip(),time=stamp(),scope=scope,
              targets=targets,base=edit,closed=False,example=example,offers=[],active=None)
    if followup: note['followup']=followup
    if not example: handoff.prepare(media,note,reference)
    data['notes'].append(note)
    return note


def propose(media,note,source,code,reply):
    key=media.segments.save_code(code)
    if all(note['base']['edits'].get(str(n))==key for n in note['targets']):
        raise ValueError('方案与这条批注所依据的代码相同')
    return add_offer(note,source,key,reply)


def add_offer(note,source,key,reply,**fields):
    offer=dict(id=uuid4().hex,source=source,key=key,reply=reply,time=stamp(),comparison=None,**fields)
    note['offers'].append(offer)
    note['active']=offer['id']
    return offer


def initial(media):
    origin=edition(media,plan(),'原生导入')
    data=dict(format='filmset.native.state/1',source=media.src.identity,rev=0,
              current=origin['id'],history=[origin],notes=[],signoff=None)
    example=media.src.example
    if example:
        n=example['n']
        note=add_note(media,data,n,round(example['at']*FPS),example['comment'],example=True)
        file=media.src.folder/example['file']
        propose(media,note,'示例 · 原生动画',text(file),example['reply'])
    return data


def candidate(note,uid=None):
    for item in note['offers']:
        if item['id']==(uid or note['active']): return item
    raise ValueError('请先准备绘制方案')


def applied(edit,note,offer):
    return bool(offer['key']) and all(edit['edits'].get(str(n))==offer['key'] for n in note['targets'])


def propose_edit(media,edit,note,offer):
    if not offer['key']: raise ValueError('这条回复需要确认，没有可执行的绘图方案')
    if applied(edit,note,offer): raise ValueError('该镜头已使用此方案')
    if not edit['attached'] and any(n in media.src.extra_ids for n in note['targets']):
        raise ValueError('请先补回对应的镜头')
    revisions={**edit['edits'],**{str(n):offer['key'] for n in note['targets']}}
    return dict(edit,edits=revisions)


def include_prior(media,edit,note,comparison,ids,report,*,redo=None,data=None):
    """Offer a second left-hand source at the *new* comparison's frame bounds."""
    if redo and data:
        previous=redo['base']
        if previous in (comparison['base'],comparison['next']): return
        prior=entry(data,previous)['plan']
        if prior['attached']!=edit['attached'] or retime.voice_key(prior)!=retime.voice_key(edit): return
        sample=media.preview(prior,ids[0],ids[-1],report,cached_only=True)
        if sample:
            comparison.update(prior=sample.name,priorVersion=previous)
        return
    link=note.get('followup')
    prior=note['base']
    if (not link or prior['attached']!=edit['attached'] or retime.voice_key(prior)!=retime.voice_key(edit)
            or link['version'] in (comparison['base'],comparison['next'])
            or not set(ids).intersection(media.diff(edit,prior))):
        return
    sample=media.preview(prior,ids[0],ids[-1],report,cached_only=True)
    if sample: comparison['prior']=sample.name


def compare(media,edit,note,offer,report,*,data=None):
    updated=propose_edit(media,edit,note,offer)
    affected=media.diff(edit,updated)
    visible=set(affected).union(note['targets'])
    rows=media.src.timeline(edit)['shots']
    selection=[r['n'] for r in rows if r['n'] in visible]
    start,end=selection[0],selection[-1]
    before=media.preview(edit,start,end,report)
    after=media.preview(updated,start,end,report)
    start_frame=round(next(s for s in rows if s['n']==start)['start']*FPS)
    at=round(next(s for s in rows if s['n']==note['n'])['start']*FPS)+retime.note_frame(media.src,note,edit)-start_frame
    offer['comparison']=dict(base=media.key(edit),next=media.key(updated),affected=affected,
        changes={str(n):offer['key'] for n in note['targets']},
        before=before.name,after=after.name,at=at/FPS,reused=len(rows)-len(affected))
    include_prior(media,edit,note,offer['comparison'],selection,report,redo=offer.get('redo'),data=data)


def replaced_by_followup(note,edit,data):
    """A later accepted revision can cover a mark without closing its history."""
    if not note['active'] or not data: return False
    offer=candidate(note)
    if not offer['key'] or not offer.get('comparison'): return False
    missing={n for n in note['targets'] if edit['edits'].get(str(n))!=offer['key']}
    if not missing: return False
    links={(note['id'],offer['id'])}
    # Notes are appended in review order. Only follow the exact after-view
    # lineage. A mark on an unrelated version cannot retire the old request.
    for child in data['notes']:
        link=child.get('followup')
        if (not link or link['side']!='after' or (link['note'],link['offer']) not in links):
            continue
        for revision in child['offers']:
            if not revision['key']: continue
            links.add((child['id'],revision['id']))
            for n in child['targets']:
                if edit['edits'].get(str(n))==revision['key']: missing.discard(n)
        if not missing: return True
    return False


def is_open(note,edit,data=None):
    if replaced_by_followup(note,edit,data): return False
    if not note['closed'] and not note['example'] and note['active']:
        active=candidate(note)
        if active.get('redo'): return not applied(edit,note,active)
    return (not note['closed'] and not note['example']
            and not any(applied(edit,note,o) for o in note['offers']))


def splice_plans(src,edit,saved=None):
    without=plan(False,{n:v for n,v in edit['edits'].items() if int(n) in src.original})
    extra={} if edit['attached'] else {k:v for k,v in (saved or {}).items() if int(k) in src.extra_ids}
    return without,plan(True,{**extra,**edit['edits']})


def splice_summary(media,edit,saved=None):
    src=media.src
    if not src.extra: return None
    before,after=splice_plans(src,edit,saved)
    def preview(p):
        fn=media.preview_name(p,src.after,src.next_id)
        return fn if (media.previews/fn).is_file() else None
    return dict(added=src.length,cut=src.cut,lead=src.lead,after=src.after,next=src.next_id,
                shots=src.extra['shots'],cues=src.extra['cues'],ids=src.extra_ids,
                before=preview(before),afterPreview=preview(after),affected=media.diff(before,after),
                custom=[n for n in src.extra_ids if str(n) in after['edits']])


def revision_label(note,rows=None):
    def label(n): return shot_code(rows[n]) if rows else f'{n:03}'
    if note.get('scope')=='adjacent': return f"第 {'、'.join(map(label,note['targets']))} 镜返工"
    if len(note['targets'])>1: return f"场景 {label(note['targets'][0])}–{label(note['targets'][-1])} 返工"
    return f"第 {label(note['n'])} 镜返工"
