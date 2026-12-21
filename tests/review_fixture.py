"""Synthetic frame plan. No footage, prior review notes or artist files needed."""
from filmset.approval import COLORS


def sample_plan():
    boundaries = [round(i * 755 / 13) for i in range(14)]
    boundaries.extend(790 + round(i * (3903 - 790) / 91) for i in range(92))
    stages = {46: 'pond', 69: 'leverA', 70: 'leverB', 85: 'turtle', 86: 'garden', 87: 'iris'}
    props = {30: [['snail', x, 215, 50] for x in (175, 295, 440)],
             36: [['crab', x, 210, 70] for x in (272, 511)]}
    rows = []
    for j, (start, end) in enumerate(zip(boundaries, boundaries[1:]), 1):
        role = dict(x=300, y=280, turn=0, size=120, pose='stand')
        roles = {'girl': role} if j <= 43 else {'frog': role} if j <= 74 else {}
        rows.append(dict(unitId=f'EL-{j:03}', start=start, end=end, section=f'组 {(j-1)//15+1}',
                         ref=749 if j == 13 else 774 if j == 14 else (start+end)//2,
                         cut='开场' if j == 1 else '切镜', title=f'练习镜头 {j}',
                         composition='正面', motion='平移', adapt='沿用构图', keep='光线',
                         roles=roles, props=props.get(j, []), stage=stages.get(j, 'plain')))
    cast = dict(girl=dict(model='lady', detail='pin', source='女孩', name='小晴', notes='', scale=100, ref=rows[0]['ref']),
                frog=dict(model='whale', detail='fork', source='青蛙', name='海蓝', notes='', scale=100, ref=rows[47]['ref']))
    return dict(format='filmset.review/1', title='换角练习', credit='测试用几何图案',
                source=dict(file='shapes.mp4', fps=30, frames=3903, width=96, height=54, sha256='0'*64),
                cast=cast, palette=dict.fromkeys(COLORS, '#133659'), sourceColors=['#ffffff']*6, shots=rows)
