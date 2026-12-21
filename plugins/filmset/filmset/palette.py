"""Named element colors. Literal colors stay fixed, even inside a shared asset."""
from .art import STYLES

BASIC = ('bg', 'ink', 'accent', 'gold')
PRESETS = {'lake': '暮蓝金辉', 'night': '极夜冰蓝', 'paper': '赤霞琥珀'}
# Each entry lists the group title, three material choices and role-specific colors.
GROUPS = {
    'sky': ('天空与星光', ('暮蓝', '紫夜', '赤霞'), {
        'sky': ('天顶', '#091b3d', '#110938', '#411434'),
        'horizon': ('天际', '#6482a1', '#3b9bba', '#ffae56'),
        'space': ('深空', '#030718', '#190739', '#2e0d23'),
        'spaceEdge': ('星空边缘', '#0a254b', '#463389', '#9e3d32'),
        'star': ('星光', '#c8efff', '#b3faff', '#ffe6ac'),
        'spark': ('亮星', '#fffadb', '#eadbff', '#fff8dc'),
        'dusk': ('天边霞光', '#fe8051', '#17d6cb', '#ff542a'),
        'mist': ('薄雾', '#ffb347', '#79f1f7', '#ffda74'),
    }),
    'light': ('日月与光晕', ('暖白日光', '霜蓝冷光', '琥珀金光'), {
        'sun': ('日轮', '#fffadb', '#d3ffff', '#fff1a6'),
        'sunbeam': ('日晕', '#ffac49', '#79eaff', '#ff7e14'),
        'moon': ('月面', '#091b37', '#170e39', '#320f22'),
        'rim': ('月缘', '#6490a9', '#90cfff', '#f49365'),
        'moonGlow': ('月面反光', '#365474', '#8649cb', '#ab4135'),
        'corona': ('日冕', '#a2ebff', '#64f4ff', '#ffdf82'),
        'aura': ('外层辉光', '#3aa6ff', '#755bff', '#ff5b1c'),
        'ray': ('日冕光束', '#c8efff', '#70ffff', '#ffc069'),
        'flare': ('光斑', '#ffb263', '#9db3ff', '#ffa33b'),
    }),
    'land': ('山林与水面', ('青黛山湖', '靛紫寒山', '赭石层峦'), {
        'peak': ('雪线', '#476588', '#647ab8', '#ce6952'),
        'range': ('远山', '#2a476a', '#423888', '#904049'),
        'ridge': ('山脊', '#173554', '#23175a', '#642339'),
        'slope': ('山间余晖', '#efa571', '#b5ffff', '#ffbd5e'),
        'shore': ('林岸剪影', '#07162d', '#100826', '#2a101f'),
        'water': ('水面', '#214766', '#1a426f', '#913c37'),
        'reflection': ('倒影', '#f3b377', '#41eeff', '#ffb342'),
        'ripple': ('水面碎光', '#ffcb76', '#74efff', '#ffe180'),
        'glint': ('水面高光', '#fffadb', '#deffff', '#fff8dc'),
    }),
    'subject': ('角色与道具', ('松石与金', '蓝紫与青', '朱红与橙'), {
        'body': ('主体', '#20b6ad', '#856cfe', '#ed7246'),
        'trim': ('装饰', '#ffbd51', '#66f7fb', '#ffcf67'),
        'shadow': ('暗部', '#082237', '#161037', '#461526'),
        'shine': ('高光', '#fff9e9', '#deffff', '#fff4d0'),
    }),
    'type': ('标题与标注', ('米白金线', '冷白青线', '暖白黄线'), {
        'heading': ('画面标题', '#fff7df', '#eeffff', '#fff6df'),
        'tag': ('章节与划线', '#ffcb76', '#71f6ff', '#ffdf76'),
        'guide': ('引线与标注', '#d9f6ff', '#9cffff', '#fff2bc'),
    }),
}
ROLES = {role: (group, values[0], dict(zip(PRESETS, values[1:])))
         for group, (_, _, entries) in GROUPS.items() for role, values in entries.items()}


def overrides(values):
    if not isinstance(values, dict) or any(group not in GROUPS or not isinstance(name, str)
                                           or name not in PRESETS for group, name in values.items()):
        raise ValueError('请选择有效的元素风格')
    return values


def colors(style, tones=None):
    tones = tones or {}
    result = dict(zip(BASIC, STYLES[style][1:]))
    result.update({role: choices[tones.get(group, style)] for role, (group, _, choices) in ROLES.items()})
    return result


def used(design):
    keys = set() if 'base' in design else {design.get('background', 'bg'), design.get('bottom')}
    for layer in design['layers']:
        for part in layer.get('parts', [layer]):
            keys.add(part['color'])
    return {key for key in keys if key in ROLES or key in BASIC}


def info(shots):
    counts = dict.fromkeys(GROUPS, 0)
    affected = 0
    for shot in shots:
        if shot['scene'] != 'custom':
            affected += 1
            continue
        keys = used(shot['design'])
        if keys or 'base' in shot['design']:
            affected += 1
        for group in {ROLES[key][0] for key in keys if key in ROLES}:
            counts[group] += 1
    groups = {key: dict(name=name, options=dict(zip(PRESETS, names)), count=counts[key])
              for key, (name, names, _) in GROUPS.items()}
    return dict(presets=PRESETS, groups=groups, roles=ROLES, affected=affected)
