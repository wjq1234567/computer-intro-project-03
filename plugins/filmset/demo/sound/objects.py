"""Helpers shared by the original lesson and review candidates. Canvas 1920 x 1080."""
from contextlib import contextmanager
from math import pi, sin
from PIL import ImageColor
import ink

W = "#F3F5FA"
G = "#FFCA70"
C = "#61DFDC"
MUTED = "#9CB3C9"
opacity = 1.0


def clamp(t):
    return max(0, min(1, t))


def go(t, a, b):
    t = clamp((t-a)/(b-a))
    return t*t*(3-2*t)


@contextmanager
def alpha(value):
    global opacity
    before = opacity
    opacity *= clamp(value)
    try:
        yield
    finally:
        opacity = before


def tint(color, a):
    rgb = ImageColor.getrgb(color) if isinstance(color, str) else color
    return (*rgb[:3], round(255 * clamp(a*opacity)))


def T(x, y, text, size, color=W, a=1, anchor="mm"):
    s = ink.state
    s.draw.text((x*s.k, y*s.k), str(text), font=ink.font(size), fill=tint(color,a), anchor=anchor)


def line(p, q, color=C, width=3, a=1):
    s = ink.state
    s.draw.line([tuple(n*s.k for n in pt) for pt in [p,q]], tint(color,a), max(1, round(width*s.k)))


def dot(x, y, color=G, radius=6, a=1):
    s = ink.state
    s.draw.ellipse([(x-radius)*s.k, (y-radius)*s.k, (x+radius)*s.k, (y+radius)*s.k], fill=tint(color,a))


def box(x, y, w, h, color=G, a=1, progress=1):
    pts = [(x,y), (x+w,y), (x+w,y+h), (x,y+h), (x,y)]
    for i,(start,end) in enumerate(zip(pts,pts[1:])):
        u = clamp(4*progress-i)
        if u:
            line(start, tuple((1-u)*v+u*z for v,z in zip(start,end)), color, 3, a)


def meter(n, dt):
    level = (.38 if n == 1 else .38 + .46*go(dt,.65,3.9) if n == 2 else .84)
    freq = 440 + (220*go(dt,.7,3.7) if n == 3 else 0)
    return level, freq


def waveform(n, dt):
    s = ink.state
    amount, hz = meter(n, dt)
    t = (n-1)*5+dt
    # In the display only, move the phase in slow motion. One horizontal window
    # is always 10 ms, so the visible cycle count still represents frequency.
    def sample(x):
        return 540 - 258*amount*sin(2*pi*(x*.00001*hz/1.2 - .4*t))
    line((110,540),(1350,540),MUTED,1.5,.82)
    for j in range(11):
        x = 130 + 120*j
        line((x,796),(x,808),MUTED,1.5,.7)
        if j % 2 == 0:
            T(x,840,f"{j} ms" if j==10 else str(j),22,MUTED)
    pts = [((130+x)*s.k, sample(x)*s.k) for x in range(0,1201,2)]
    # Solid under-strokes avoid alpha accumulation where adjacent segments meet.
    for width,color in ((17,"#112E40"),(10,"#19505B"),(5,C)):
        s.draw.line(pts, color, max(1,round(width*s.k)), joint="curve")
    x = 1200*(.15 + .7*go(dt,.05,4.95))
    y = sample(x)
    line((130+x,540),(130+x,y),G,2,.65)
    dot(130+x,y,G,18,.2)
    dot(130+x,y,G,8)
    T(1480,315,"频率",28,G if n==3 else MUTED,anchor="lm")
    T(1476,388,str(round(hz)),86,G if n==3 else W,anchor="lm")
    T(1667,411,"Hz",30,MUTED,anchor="lm")
    line((1480,493),(1775,493),MUTED,1,.42)
    T(1480,576,"相对振幅",28,G if n==2 else MUTED,anchor="lm")
    T(1476,650,f"{amount:.2f}",76,G if n==2 else W,anchor="lm")
    for j in range(24):
        active = j < round(amount*24)
        line((1485+12*j,752),(1485+12*j,723),G if active else MUTED,6,1 if active else .2)


def panel(n, dt, title):
    T(130,94,'片场   /   声音实验室',25,C,anchor="lm")
    T(126,175,title,57,W,anchor="lm")
    T(1780,96,f"0{n}     /     03",25,MUTED,anchor="rm")
    T(1780,179,"慢放示意    ·    10 毫秒",26,MUTED,anchor="rm")
    line((130,901),(1780,901),MUTED,1,.42)
    waveform(n,dt)
