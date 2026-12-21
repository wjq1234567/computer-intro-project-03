"""Data-only, layered 2D motion graphics shared by posters, scrubbing and video."""
from functools import lru_cache
import json
import math
import re

from PIL import Image, ImageDraw

from . import art, palette

CATEGORIES = {'character':'角色', 'scene':'场景', 'prop':'道具'}
SHAPES = {
    'circle': ('r',), 'ring': ('r', 'width'), 'glow': ('r',),
    'rect': ('w', 'h'), 'text': ('size', 'text'),
    'line': ('points', 'width'), 'arrow': ('points', 'width'),
    'polygon': ('points',), 'dots': ('points', 'r'),
}
SIZES = dict(r=(1, 1600), w=(1, 3000), h=(1, 3000), size=(10, 144), width=(1, 100))
RANGES = dict(x=(-3000, 3000), y=(-3000, 3000), opacity=(0, 1), scale=(0, 4),
              angle=(-1440, 1440), draw=(0, 1))
DEFAULTS = dict(x=0, y=0, opacity=1, scale=1, angle=0, draw=1)
MAX_LAYERS = 64
MAX_KEYS = 20


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def number(v, low, high, label):
    require(type(v) in (int, float) and low <= v <= high, f'{label} 需在 {low} 到 {high} 之间')


def color(v):
    require(isinstance(v, str) and (v in palette.BASIC or v in palette.ROLES or re.fullmatch(r'#[0-9a-fA-F]{6}', v)),
            '请选择有效的元素配色或使用 #RRGGBB')


def check_layer(layer, *, child=False):
    require(isinstance(layer, dict), '缺少图层对象')
    kind = layer.get('type')
    group = kind == 'group' and not child
    require(isinstance(kind, str) and (kind in SHAPES or group), '不支持的图形或嵌套元素')
    props = () if group else SHAPES[kind]
    allowed = {'name', 'type', 'keys', 'ease', *props, *RANGES}
    allowed.update(('parts', 'asset', 'category') if group else ('color',))
    require(set(layer) <= allowed, '包含无效属性')
    name = layer.get('name', '')
    require(isinstance(name, str) and len(name) <= 32, '图层名最多 32 字')
    if group:
        uid = layer.get('asset')
        require(isinstance(uid, str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,48}', uid), '元素编号无效')
        require(name.strip() and isinstance(layer.get('category'), str) and layer['category'] in CATEGORIES,
                '请填写元素名称和类别')
        parts = layer.get('parts')
        require(isinstance(parts, list) and 1 <= len(parts) <= MAX_LAYERS, '请至少选择一个组成图层')
        for part in parts:
            check_layer(part, child=True)
    else:
        color(layer.get('color'))
    for prop in props:
        val = layer.get(prop)
        if prop == 'text':
            require(isinstance(val, str) and val.strip() and len(val) <= 60 and val.isprintable(),
                    '文字需为 1 到 60 字的单行内容')
        elif prop == 'points':
            count = {'polygon': 3, 'dots': 1}.get(kind, 2)
            require(isinstance(val, list) and count <= len(val) <= 180, f'需要 {count} 到 180 个点')
            for pt in val:
                require(isinstance(pt, list) and len(pt) == 2, '每个点需为 [x,y]')
                for coord in pt:
                    number(coord, -3000, 3000, '坐标')
        else:
            number(val, *SIZES[prop], prop)
    if kind in ('dots', 'glow'):
        number(layer['r'], 1, 32 if kind == 'dots' else 900, '半径')
    require(layer.get('ease', 'smooth') in ('smooth', 'linear', 'out'), '未知的缓动方式')
    keys = layer.get('keys', [])
    require(isinstance(keys, list) and len(keys) <= MAX_KEYS, f'每层最多 {MAX_KEYS} 个关键帧')
    last = -1
    for key in keys:
        require(isinstance(key, dict) and len(key) >= 2 and set(key) <= {'t', *RANGES},
                '关键帧须包含 t 和动画属性')
        number(key.get('t'), 0, 1, '关键帧时间')
        require(key['t'] > last, '关键帧时间须严格递增')
        last = key['t']
    for item in [layer, *keys]:
        for field in RANGES.keys() & item.keys():
            require(field != 'draw' or kind in ('line', 'arrow'), '只有线条或箭头支持逐段绘制')
            require(field != 'angle' or kind != 'text', '文字不支持旋转')
            number(item[field], *RANGES[field], field)


def validate(design):
    require(isinstance(design, dict) and set(design) <= {'base', 'background', 'bottom', 'layers'},
            '画面需为包含 layers 的对象，可选 base、background、bottom')
    if 'base' in design:
        require(isinstance(design['base'], str) and design['base'] in art.SCENES, '底图模板无效')
        require('background' not in design and 'bottom' not in design, '底图模板和背景色只能选一种')
    for field in ('background', 'bottom'):
        if field in design:
            color(design[field])
    layers = design.get('layers')
    require(isinstance(layers, list) and 1 <= len(layers) <= MAX_LAYERS,
            f'每镜需有 1 到 {MAX_LAYERS} 个图层')
    for i, layer in enumerate(layers, 1):
        try:
            check_layer(layer)
        except ValueError as exc:
            raise ValueError(f'图层 {i} · {exc}') from exc
    ids = [l['asset'] for l in layers if l['type']=='group']
    require(len(ids) == len(set(ids)), '同一共享元素在本镜只能引用一次，可另存独立副本')
    require(sum(len(l.get('parts', [l])) for l in layers) <= MAX_LAYERS, '包括共享元素在内，每镜最多 64 个图形')
    require(len(json.dumps(design, ensure_ascii=False).encode()) <= 65536, '单镜画面数据不能超过 64 KB')
    return design


def sample(layer, t):
    """Interpolate each property on its own track. Missing properties keep their curves."""
    values = {}
    for prop, default in DEFAULTS.items():
        start, value = 0, layer.get(prop, default)
        for key in layer.get('keys', ()):
            if prop not in key:
                continue
            if t < key['t']:
                u = (t - start) / (key['t'] - start)
                ease = layer.get('ease', 'smooth')
                if ease == 'smooth':
                    u = u*u*(3-2*u)
                elif ease == 'out':
                    u = 1-(1-u)**3
                value += (key[prop]-value)*u
                break
            start, value = key['t'], key[prop]
        values[prop] = value
    return values


@lru_cache(maxsize=4)
def gradient(top, bottom, size):
    strip = Image.new('RGB', (1, size[1]))
    strip.putdata([art.mix(top, bottom, y/(size[1]-1)) for y in range(size[1])])
    return strip.resize(size, Image.Resampling.NEAREST)


# A soft radial falloff. Crop before resampling so even an off-screen glow has bounded cost.
_FALLOFF = Image.radial_gradient('L').point([round(255 * max(0, 1-i/180)**2.4) for i in range(256)])


def glow(im, x, y, r, rgb, alpha):
    bounds = (max(0, x-r), max(0, y-r), min(im.width, x+r), min(im.height, y+r))
    l, top, right, bottom = bounds
    if l >= right or top >= bottom:
        return
    k = 128/r
    src = (max(0, (l-x+r)*k), max(0, (top-y+r)*k),
           min(256, (right-x+r)*k), min(256, (bottom-y+r)*k))
    mask = _FALLOFF.point(lambda v: v*alpha/255).resize((right-l, bottom-top), Image.Resampling.BILINEAR, src)
    im.paste(rgb, bounds, mask)


def trace(points, fraction):
    if fraction >= 1:
        return points
    distances = [math.dist(a, b) for a, b in zip(points, points[1:])]
    remaining = sum(distances)*fraction
    out = [points[0]]
    for length, (x, y) in zip(distances, points[1:]):
        if remaining <= 0:
            break
        if remaining < length:
            a, b = out[-1]
            out.append((a+(x-a)*remaining/length, b+(y-b)*remaining/length))
            break
        out.append((x, y))
        remaining -= length
    return out


def paint(im, d, layer, shot, rgb, t, parent=None):
    p = sample(layer, t)
    if parent:
        a = math.radians(parent['angle'])
        u, v = p['x']*parent['scale'], p['y']*parent['scale']
        p['x'] = parent['x'] + u*math.cos(a) - v*math.sin(a)
        p['y'] = parent['y'] + u*math.sin(a) + v*math.cos(a)
        p['angle'] += parent['angle']
        p['opacity'] *= parent['opacity']
        p['scale'] *= parent['scale']
    ss = im.width / art.W
    scale, alpha = ss*p['scale'], round(p['opacity']*255)
    if not alpha or scale < .001:
        return
    fill = (*rgb, alpha)
    x, y = round(p['x']*ss), round(p['y']*ss)
    angle = math.radians(p['angle'])
    c, s = math.cos(angle)*scale, math.sin(angle)*scale

    def transform(pt):
        u, v = pt
        return (x+u*c-v*s, y+u*s+v*c)

    kind = layer['type']
    r = max(1, round(layer.get('r', 1)*scale))
    width = max(1, round(layer.get('width', 1)*scale))
    if kind == 'glow':
        glow(im, x, y, r, rgb, alpha)
    elif kind in ('circle', 'ring'):
        box = x-r, y-r, x+r, y+r
        if kind == 'circle':
            d.ellipse(box, fill=fill)
        else:
            d.ellipse(box, outline=fill, width=min(width, r))
    elif kind == 'text':
        text = layer['text']
        if text in ('$title', '$labelA', '$labelB', '$chapter'):
            text = shot[text[1:]]
        size = max(1, min(round(144*ss), round(layer['size']*scale)))
        # Scale long text down once instead of repeatedly loading smaller fonts.
        size = max(1, round(size*min(1, 1240*ss/max(1, art.font(size, True).getlength(text)))))
        font = art.font(size, True)
        # Drawing text on an RGB canvas can ignore the alpha channel in the fill color.
        bounds = d.textbbox((x, y), text, font=font, anchor='mm')
        l, top, right, bottom = bounds
        if right > l and bottom > top:
            mask = Image.new('L', (right-l, bottom-top))
            ImageDraw.Draw(mask).text((x-l, y-top), text, font=font, fill=alpha, anchor='mm')
            im.paste(rgb, bounds, mask)
    elif kind == 'rect':
        a, b = layer['w']/2, layer['h']/2
        d.polygon([transform(pt) for pt in ((-a,-b), (a,-b), (a,b), (-a,b))], fill=fill)
    elif kind == 'polygon':
        d.polygon([transform(pt) for pt in layer['points']], fill=fill)
    elif kind == 'dots':
        for a, b in map(transform, layer['points']):
            d.ellipse((a-r, b-r, a+r, b+r), fill=fill)
    else:
        pts = trace([transform(pt) for pt in layer['points']], p['draw'])
        if len(pts) < 2:
            return
        d.line(pts, fill, width, joint='curve')
        if kind == 'arrow':
            a, b = pts[-1]
            u, v = pts[-2]
            angle = math.atan2(b-v, a-u)
            length = min(max(width*3.5, 10*scale), math.dist(pts[0], pts[-1]))
            d.polygon([(a, b)] + [(a-length*math.cos(i), b-length*math.sin(i))
                                    for i in (angle-.44, angle+.44)], fill=fill)


def pose(shot, style, t=1, *, draft=False):
    if shot['scene'] != 'custom':
        return art.pose(shot, style, t)
    spec = shot['design']
    # Interactive scrubbing skips supersampling. Saved posters and movies always use 2×.
    size = (art.W, art.H) if draft else (art.W*2, art.H*2)
    colors = palette.colors(style, shot.get('tones'))
    if 'base' in spec:
        im = art.pose(shot | {'scene': spec['base']}, style, t).resize(size, Image.Resampling.BICUBIC)
    else:
        top = spec.get('background', 'bg')
        bottom = spec.get('bottom', top)
        im = gradient(colors.get(top, top), colors.get(bottom, bottom), size).copy()
    d = ImageDraw.Draw(im, 'RGBA')
    for layer in spec['layers']:
        parent = sample(layer, t) if layer['type']=='group' else None
        for part in layer.get('parts', [layer]):
            paint(im, d, part, shot, art.rgb(colors.get(part['color'], part['color'])), t, parent)
    return im if draft else im.resize((art.W, art.H), Image.Resampling.LANCZOS)
