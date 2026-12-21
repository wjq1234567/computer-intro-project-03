"""Select immutable, already trialled drawings without moving the live cut."""
from ..project import Conflict
from ..render import digest
from . import batch,editing as ed,feedback,retime
from .timeline import FPS


def catalog(data, edit, rows):
    """Keep separate previews separate, including a solo retry of a batch item."""
    order={r['n']:i for i,r in enumerate(rows)}
    history={h['id']:h for h in data['history']}
    rounds={}
    for note in data['notes']:
        if note['example'] or not set(note['targets']).issubset(order): continue
        for offer in note['offers']:
            c=offer.get('comparison')
            if not c or not offer['key']: continue
            before=offer.get('redo',{}).get('base',c['base'])
            if any(history.get(k,{}).get('plan',{}).get('attached')!=edit['attached']
                   or retime.voice_key(history[k]['plan'])!=retime.voice_key(edit)
                   for k in (before,c['base'])):
                continue
            batch_id=c.get('batch')
            rid=digest(['rework',batch_id or offer['id'],before,c['base'],c['next']])
            item=rounds.setdefault(rid,dict(id=rid,batch=batch_id,base=before,compared=c['base'],
                next=c['next'],time=offer['time'],members={},title=history[before]['label']))
            item['members'][note['id']]=(note,offer)
    for item in rounds.values():
        members=item.pop('members')
        groups=batch.group_scopes(sorted((n for n,o in members.values()),key=lambda n:(order[n['n']],n['frame'])))
        item['groups']=[]
        for group in groups:
            notes=group['notes']
            # A user may have adopted another drawing for only part of a scene.
            # Never select that scene implicitly, even when its other notes match.
            protected=set()
            for n in notes:
                offer=members[n['id']][1]
                for shot in n['targets']:
                    key=edit['edits'].get(str(shot))
                    if (key!=offer['key'] and item['compared']!=data['current']
                            and (item['next'] in history or key!=history[item['compared']]['plan']['edits'].get(str(shot)))):
                        protected.add(shot)
            item['groups'].append(dict(id=notes[0]['id'],targets=sorted(group['targets'],key=order.get),
                notes=[n['id'] for n in notes],offers=[members[n['id']][1]['id'] for n in notes],
                protected=sorted(protected),closed=any(n['closed'] for n in notes),
                superseded=any(n['active']!=members[n['id']][1]['id'] for n in notes)))
    return sorted(rounds.values(),key=lambda r:(bool(r['batch']),r['time']),reverse=True)


def selection(media,data,payload):
    if payload.get('send') is not True: raise ValueError('请先确认重新处理的范围')
    edit=ed.entry(data)['plan']
    rows=media.src.timeline(edit)['shots']
    item=next((v for v in catalog(data,edit,rows) if v['id']==payload.get('source')),None)
    if not item or payload.get('current')!=data['current']:
        raise Conflict('所选试绘或当前剪辑已变化，请重新选择')
    ids=payload.get('groups')
    if (not isinstance(ids,list) or not ids or not all(isinstance(i,str) for i in ids)
            or len(ids)!=len(set(ids))):
        raise ValueError('请选择不重复的返工组')
    groups=[g for g in item['groups'] if g['id'] in ids]
    if len(groups)!=len(ids): raise Conflict('所选返工组已变化')
    if any(g['protected'] or g['superseded'] or g['closed'] for g in groups):
        if payload.get('includeChanged') is not True:
            raise Conflict('包含后续修改、已处理或已有新方案的组，请明确勾选后再继续')
    focus=payload.get('focus','')
    if not isinstance(focus,str) or len(focus)>500:
        raise ValueError('本轮补充要求限 500 字以内')
    if type(payload.get('references'))!=bool: raise ValueError('请先选择是否附上参考图')
    return item,groups,rows


def pairs(data,group):
    for note_id,offer_id in zip(group['notes'],group['offers']):
        n=ed.find_note(data,note_id)
        yield n,ed.candidate(n,offer_id)


def redraft(media,data,payload,stop,report):
    item,selected,rows=selection(media,data,payload)
    if any(g['closed'] for g in selected):
        raise Conflict('要重新起草已关闭的批注，请先重新打开该批注')
    if type(payload.get('frames'))!=bool: raise ValueError('请先确认是否发送改前画面')
    original=ed.entry(data,item['base'])['plan']
    members=[pair for g in selected for pair in pairs(data,g)]
    previous={n['id']:o for n,o in members}
    # Use the selected round's clean input, even if the original note was a
    # follow-up to another drawing. Store new offers on the existing notes.
    groups=batch.group_scopes([n for n,o in members])
    result=batch.generate(media,original,rows,groups,payload,stop,report,restart=True)
    message=batch.save_round(media,ed.entry(data)['plan'],result,originals=previous,
                             restart=dict(base=item['base'],source=item['id'],focus=payload.get('focus','').strip()))
    data['signoff']=None
    return message


def points(media,data,payload):
    item,groups,rows=selection(media,data,payload)
    mode=payload.get('scope')
    if mode not in ('marks','all'): raise ValueError('请选择批注所在镜头或全部涉及镜头')
    starts={r['n']:round(r['start']*FPS) for r in rows}
    shots=[]
    for group in groups:
        members=list(pairs(data,group))
        numbers=group['targets'] if mode=='all' else sorted({n['n'] for n,_ in members})
        for shot in numbers:
            choices=[(n,o) for n,o in members if shot in n['targets']]
            n,o=min(choices,key=lambda pair:abs(starts[pair[0]['n']]-starts[shot]))
            c=o['comparison']
            mark=retime.note_frame(media.src,n,ed.entry(data,item['compared'])['plan'])
            frame=mark if n['n']==shot else 0
            offset=round(c['at']*FPS)-mark+starts[shot]-starts[n['n']]+frame
            point=dict(note=n['id'],offer=o['id'],base=c['base'],next=c['next'],
                       n=shot,frame=frame,offset=offset)
            _,_,plan,_=feedback.position(media,data,dict(point,side='after'))
            if any(plan['edits'].get(str(shot))!=v['key'] for _,v in choices):
                raise Conflict('这组镜头存在不同的试绘版本，请重新选择')
            point['related']=[m['id'] for m,v in choices if m['id']!=n['id']]
            shots.append(point)
    return sorted(shots,key=lambda p:starts[p['n']])
